"""Local emergency wallet card data for /card.

Reads the vault only (no network, no AI, no writes):
- current medications (status active)
- recorded allergies (from provider and medication notes, deduped)
- emergency contacts from _system/emergency_contacts.md
- provider names and phone numbers from 05_Providers/

Missing fields are reported in ``warnings``; each item carries an ``edit_path``
so the UI can offer an Obsidian edit link to the relevant note.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Any

from ..config import Settings
from .vault import (
    MEDS_DIR,
    PROVIDERS_DIR,
    SYSTEM_DIR,
    iter_notes,
    now,
    read_note,
)

EMERGENCY_CONTACTS_FILE = "emergency_contacts.md"
CONTACTS_PATH = f"{SYSTEM_DIR}/{EMERGENCY_CONTACTS_FILE}"
DISCLAIMER = "Patient-reported — not a medical diagnosis."


def _text(value: Any, limit: int | None = None) -> str:
    text = "" if value is None else str(value)
    text = re.sub(r"\s+", " ", text).strip()
    if limit and len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return text


def _rel(vault, path) -> str:
    return str(path.relative_to(vault)).replace("\\", "/")


def _add_allergies(raw: Any, seen: set[str], out: list[str]) -> None:
    values = raw if isinstance(raw, list) else [raw] if raw else []
    for value in values:
        text = _text(value)
        if text and text.lower() not in seen:
            seen.add(text.lower())
            out.append(text)


def build_wallet_card(
    settings: Settings, *, now_dt: dt.datetime | None = None
) -> dict[str, Any]:
    vault = settings.vault
    warnings: list[str] = []
    medications: list[dict[str, Any]] = []
    providers: list[dict[str, Any]] = []
    allergies: list[str] = []
    allergy_seen: set[str] = set()
    contacts: list[dict[str, Any]] = []

    # --- Emergency contacts (_system/emergency_contacts.md) -----------------
    contacts_file = vault / SYSTEM_DIR / EMERGENCY_CONTACTS_FILE
    contacts_exists = contacts_file.is_file()
    if not contacts_exists:
        warnings.append(
            "No emergency contacts note found at _system/emergency_contacts.md."
        )
    else:
        meta: dict[str, Any] = {}
        try:
            meta, _body = read_note(contacts_file)
        except Exception:
            warnings.append("Emergency contacts note could not be read.")
        raw_contacts = meta.get("contacts") if isinstance(meta, dict) else None
        if isinstance(raw_contacts, list):
            for item in raw_contacts:
                if not isinstance(item, dict):
                    continue
                name = _text(item.get("name"), 80)
                relation = _text(item.get("relation"), 60)
                phone = _text(item.get("phone"), 60)
                if not name and not phone:
                    continue
                if not name:
                    warnings.append("An emergency contact is missing a name.")
                if not phone:
                    warnings.append(
                        f"Emergency contact missing phone: {name or 'unnamed contact'}."
                    )
                contacts.append(
                    {
                        "name": name or "Unnamed contact",
                        "relation": relation,
                        "phone": phone,
                        "edit_path": CONTACTS_PATH,
                    }
                )
        if not contacts:
            warnings.append(
                "No emergency contacts recorded in _system/emergency_contacts.md."
            )

    # --- Medications + allergies from medication notes ----------------------
    for path, meta, _body in iter_notes(vault, MEDS_DIR):
        rel = _rel(vault, path)
        name = _text(meta.get("name") or path.stem, 100)
        status = _text(meta.get("status") or "active").lower()
        _add_allergies(meta.get("allergies") or meta.get("allergy"), allergy_seen, allergies)
        if status != "active":
            continue
        dosage = _text(meta.get("dosage"), 60)
        frequency = _text(meta.get("frequency"), 60)
        medications.append(
            {
                "id": str(meta.get("id") or path.stem),
                "name": name,
                "dosage": dosage,
                "frequency": frequency,
                "edit_path": rel,
            }
        )
        if not dosage:
            warnings.append(f"Medication missing dosage: {name}.")
        if not frequency:
            warnings.append(f"Medication missing frequency: {name}.")

    # --- Providers + allergies from provider notes --------------------------
    for path, meta, _body in iter_notes(vault, PROVIDERS_DIR):
        rel = _rel(vault, path)
        name = _text(meta.get("name") or path.stem, 100)
        phone = _text(meta.get("phone"), 60)
        _add_allergies(meta.get("allergies"), allergy_seen, allergies)
        providers.append(
            {
                "id": str(meta.get("id") or path.stem),
                "name": name,
                "phone": phone,
                "edit_path": rel,
            }
        )
        if not phone:
            warnings.append(f"Provider phone missing: {name}.")

    if not medications:
        warnings.append("No active medications recorded.")
    if not allergies:
        warnings.append(
            "No allergies recorded — confirm at the visit (not a statement of no known allergies)."
        )
    if not providers:
        warnings.append("No provider notes found in 05_Providers/.")

    medications.sort(key=lambda m: m["name"].lower())
    providers.sort(key=lambda p: p["name"].lower())

    return {
        "generated_at": (now_dt or now()).isoformat(),
        "vault_name": vault.name,
        "medications": medications,
        "allergies": allergies,
        "emergency_contacts": contacts,
        "contacts_exists": contacts_exists,
        "contacts_path": CONTACTS_PATH,
        "providers": providers,
        "warnings": warnings,
        "disclaimer": DISCLAIMER,
    }
