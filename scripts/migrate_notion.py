#!/usr/bin/env python3
"""Migrate an exported Notion Medication Database + Changelog to HealthVault medication notes.

Accepts:
  - a Notion export ZIP, or
  - a directory containing exported CSV and/or Markdown files.

CSVs whose rows have a medication name column and any of dosage/frequency/status/changelog
columns are grouped by medication into one note per medication in 02_Medications/ with clean
YAML frontmatter. Exported Markdown medication pages are also converted; other Markdown files
are attached under the matching medication's notes (or imported as a medication note if no match).

Usage:
  python scripts/migrate_notion.py <export_dir_or_zip> --vault HealthVault [--overwrite] [--dry-run]
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import re
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any

import yaml

SLUG_RE = re.compile(r"[^a-z0-9]+")
NAME_KEYS = ("name", "medication", "medication name", "drug", "title")
DOSAGE_KEYS = ("dosage", "dose", "strength", "amount")
FREQUENCY_KEYS = ("frequency", "schedule", "how often", "timing")
STATUS_KEYS = ("status", "state")
DATE_KEYS = ("date", "change date", "changed on", "started", "start date", "date started", "last updated")
CHANGE_KEYS = ("change", "changelog", "change description", "update", "adjustment")
REASON_KEYS = ("reason", "why", "notes", "note", "comment")
STARTED_KEYS = ("started", "start date", "date started", "start")

DISCLAIMER = (
    "Patient-Reported Symptom Summary & Clinical Terminology Reference — "
    "not a medical diagnosis."
)

_DATE_FORMATS = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%m/%d/%Y",
    "%m/%d/%y",
    "%d/%m/%Y",
    "%b %d, %Y",
    "%B %d, %Y",
    "%d %b %Y",
    "%d %B %Y",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d %H:%M:%S",
)


def slugify(text: str, max_len: int = 48) -> str:
    slug = SLUG_RE.sub("-", (text or "").lower()).strip("-")
    return slug[:max_len].rstrip("-") or "medication"


def normalize_key(key: str) -> str:
    return re.sub(r"\s+", " ", (key or "").strip().lower().replace("_", " "))


def normalize_row(row: dict[str, Any]) -> dict[str, str]:
    return {normalize_key(k): ("" if v is None else str(v).strip()) for k, v in row.items()}


def _first(row: dict[str, str], keys: tuple[str, ...]) -> str:
    for key in keys:
        value = row.get(key, "").strip()
        if value:
            return value
    return ""


def parse_date(value: str) -> dt.date | None:
    value = (value or "").strip()
    if not value:
        return None
    # Notion date ranges / timestamps: keep the first date-looking part
    cleaned = value.split("→")[0].split(" - ")[0].strip()
    for fmt in _DATE_FORMATS:
        try:
            return dt.datetime.strptime(cleaned, fmt).date()
        except ValueError:
            continue
    m = re.search(r"\d{4}-\d{2}-\d{2}", cleaned)
    if m:
        try:
            return dt.date.fromisoformat(m.group(0))
        except ValueError:
            return None
    return None


def map_status(value: str) -> str:
    s = (value or "").strip().lower()
    if any(k in s for k in ("discontinu", "stopped", "stop", "ended", "end", "off", "inactive", "quit")):
        return "discontinued"
    if any(k in s for k in ("paus", "hold", "break", "temporar")):
        return "paused"
    return "active"


def rows_to_medications(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group raw CSV rows by medication name into clean medication dicts."""
    grouped: dict[str, dict[str, Any]] = {}

    for raw in rows:
        row = normalize_row(raw)
        name = _first(row, NAME_KEYS)
        if not name:
            continue
        key = slugify(name)
        med = grouped.setdefault(
            key,
            {
                "id": f"med_{key.replace('-', '_')}",
                "name": name,
                "dosage": "",
                "frequency": "",
                "status": "active",
                "started": None,
                "changelog": [],
                "notes": [],
                "_latest_date": None,
                "_status_date": None,
            },
        )

        date = parse_date(_first(row, DATE_KEYS))
        change = _first(row, CHANGE_KEYS)
        reason = _first(row, REASON_KEYS)
        dosage = _first(row, DOSAGE_KEYS)
        frequency = _first(row, FREQUENCY_KEYS)
        status_raw = _first(row, STATUS_KEYS)
        started = parse_date(_first(row, STARTED_KEYS))

        # Latest known values win for the medication's current fields
        if date is not None and (med["_latest_date"] is None or date >= med["_latest_date"]):
            med["_latest_date"] = date
            if dosage:
                med["dosage"] = dosage
            if frequency:
                med["frequency"] = frequency
            if status_raw:
                med["status"] = map_status(status_raw)
                med["_status_date"] = date
        elif not med["dosage"] and dosage:
            med["dosage"] = dosage
        if not med["frequency"] and frequency:
            med["frequency"] = frequency
        if status_raw and med["_status_date"] is None:
            med["status"] = map_status(status_raw)

        candidate_started = started or date
        if candidate_started is not None and (
            med["started"] is None or candidate_started < med["started"]
        ):
            med["started"] = candidate_started

        if change or reason:
            entry_date = date or started
            med["changelog"].append(
                {
                    "date": entry_date,
                    "change": change or "Imported entry",
                    "reason": reason,
                }
            )
        elif reason:
            med["notes"].append(reason)
        if reason and change and reason not in med["notes"]:
            # keep a short note copy only when it adds context (not the change text itself)
            if reason != change:
                med["notes"].append(reason)

    medications: list[dict[str, Any]] = []
    for med in grouped.values():
        med["changelog"].sort(key=lambda e: e["date"] or dt.date.min)
        med["notes"] = list(dict.fromkeys(n for n in med["notes"] if n))
        med["started"] = med["started"].isoformat() if med["started"] else None
        med["changelog"] = [
            {
                "date": e["date"].isoformat() if e["date"] else None,
                "change": e["change"],
                "reason": e["reason"],
            }
            for e in med["changelog"]
        ]
        med.pop("_latest_date", None)
        med.pop("_status_date", None)
        medications.append(med)
    medications.sort(key=lambda m: m["name"].lower())
    return medications


def render_medication_note(med: dict[str, Any]) -> str:
    meta = {
        "id": med["id"],
        "type": "medication",
        "name": med["name"],
        "dosage": med.get("dosage") or "",
        "frequency": med.get("frequency") or "",
        "status": med.get("status") or "active",
        "started": med.get("started"),
        "changelog": med.get("changelog") or [],
    }
    frontmatter = yaml.safe_dump(meta, sort_keys=False, allow_unicode=True)
    lines = [f"# {med['name']}", ""]
    if med.get("dosage") or med.get("frequency"):
        lines.append(
            f"Current record: **{med.get('dosage') or '—'}** — {med.get('frequency') or '—'} "
            f"(status: {med.get('status') or 'active'})"
        )
        lines.append("")
    notes = med.get("notes") or []
    if notes:
        lines.append("## Notes from the Notion import")
        lines.append("")
        for note in notes:
            lines.append(f"- {note}")
        lines.append("")
    lines.append("## Changelog")
    lines.append("")
    changes = med.get("changelog") or []
    if changes:
        for entry in changes:
            line = f"- **{entry.get('date') or 'date unknown'}** — {entry.get('change') or 'Imported entry'}"
            if entry.get("reason"):
                line += f" (reason noted: {entry['reason']})"
            lines.append(line)
    else:
        lines.append("- No changelog entries were present in the import.")
    lines.append("")
    lines.append(f"> {DISCLAIMER}")
    lines.append("")
    return f"---\n{frontmatter}---\n\n" + "\n".join(lines)


def _parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text
    try:
        meta = yaml.safe_load(parts[1]) or {}
    except yaml.YAMLError:
        meta = {}
    if not isinstance(meta, dict):
        meta = {}
    return meta, parts[2].lstrip("\n")


def markdown_to_medication(text: str, fallback_name: str) -> dict[str, Any] | None:
    """Convert a Notion-exported Markdown page into a medication dict."""
    meta, body = _parse_frontmatter(text)
    name = str(meta.get("name") or "").strip()
    if not name:
        heading = re.search(r"^#\s+(.+)$", body, flags=re.MULTILINE)
        if heading:
            name = heading.group(1).strip()
    if not name:
        name = fallback_name.strip()
    if not name:
        return None

    status = map_status(str(meta.get("status") or "active"))
    started = parse_date(str(meta.get("started") or ""))
    changelog_raw = meta.get("changelog")
    changelog: list[dict[str, Any]] = []
    if isinstance(changelog_raw, list):
        for entry in changelog_raw:
            if not isinstance(entry, dict):
                continue
            entry_date = parse_date(str(entry.get("date") or ""))
            changelog.append(
                {
                    "date": entry_date.isoformat() if entry_date else None,
                    "change": str(entry.get("change") or "Imported entry").strip(),
                    "reason": str(entry.get("reason") or "").strip(),
                }
            )

    notes = [ln.strip() for ln in body.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    safe_notes = [n for n in notes if "not a medical diagnosis" not in n.lower()][:40]

    key = slugify(name)
    return {
        "id": f"med_{key.replace('-', '_')}",
        "name": name,
        "dosage": str(meta.get("dosage") or "").strip(),
        "frequency": str(meta.get("frequency") or "").strip(),
        "status": status,
        "started": started.isoformat() if started else None,
        "changelog": changelog,
        "notes": safe_notes,
    }


def _iter_export_files(export_path: Path) -> tuple[list[Path], Path | None]:
    """Return (files, tmpdir_to_cleanup) for a zip or directory export."""
    export_path = Path(export_path)
    if export_path.is_file() and export_path.suffix.lower() == ".zip":
        tmpdir = Path(tempfile.mkdtemp(prefix="hv-notion-"))
        with zipfile.ZipFile(export_path) as zf:
            for member in zf.namelist():
                # Zip-slip guard
                target = (tmpdir / member).resolve()
                if tmpdir.resolve() not in target.parents:
                    continue
                zf.extract(member, tmpdir)
        return [p for p in tmpdir.rglob("*") if p.is_file()], tmpdir
    if export_path.is_dir():
        return [p for p in export_path.rglob("*") if p.is_file()], None
    raise FileNotFoundError(f"Export path not found or not a zip/directory: {export_path}")


def collect_rows(files: list[Path]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for path in files:
        if path.suffix.lower() != ".csv":
            continue
        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        try:
            reader = csv.DictReader(io.StringIO(text))
            if not reader.fieldnames:
                continue
            norm_fields = {normalize_key(f) for f in reader.fieldnames if f}
            if not any(k in norm_fields for k in NAME_KEYS):
                continue
            if not any(
                k in norm_fields
                for k in DOSAGE_KEYS + FREQUENCY_KEYS + STATUS_KEYS + CHANGE_KEYS + DATE_KEYS
            ):
                continue
            for row in reader:
                if row:
                    rows.append(row)
        except csv.Error:
            continue
    return rows


def migrate(export_path: Path, vault: Path, *, overwrite: bool = False, dry_run: bool = False) -> dict[str, Any]:
    files, tmpdir = _iter_export_files(Path(export_path))
    try:
        csv_rows = collect_rows(files)
        meds: dict[str, dict[str, Any]] = {}

        for med in rows_to_medications(csv_rows):
            meds[med["id"]] = med

        # Markdown pages: merge notes into a matching CSV med, or create a new one
        for path in files:
            if path.suffix.lower() != ".md":
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            md_med = markdown_to_medication(text, path.stem.replace("-", " "))
            if md_med is None:
                continue
            existing = meds.get(md_med["id"])
            if existing is None:
                meds[md_med["id"]] = md_med
                continue
            # Merge: append non-duplicate notes and changelog entries
            for note in md_med.get("notes") or []:
                if note not in existing["notes"]:
                    existing["notes"].append(note)
            existing_changes = {
                (c.get("date"), c.get("change")) for c in existing.get("changelog") or []
            }
            for entry in md_med.get("changelog") or []:
                key = (entry.get("date"), entry.get("change"))
                if key not in existing_changes:
                    existing["changelog"].append(entry)
                    existing_changes.add(key)
            for field in ("dosage", "frequency"):
                if not existing.get(field) and md_med.get(field):
                    existing[field] = md_med[field]

        out_dir = Path(vault) / "02_Medications"
        created: list[str] = []
        skipped: list[str] = []
        if not dry_run:
            out_dir.mkdir(parents=True, exist_ok=True)

        for med in sorted(meds.values(), key=lambda m: m["name"].lower()):
            target = out_dir / f"{slugify(med['name'])}.md"
            if target.exists() and not overwrite:
                skipped.append(str(target))
                continue
            if not dry_run:
                target.write_text(render_medication_note(med), encoding="utf-8")
            created.append(str(target))

        return {
            "medications": len(meds),
            "created": created,
            "skipped": skipped,
            "dry_run": dry_run,
        }
    finally:
        if tmpdir is not None:
            import shutil

            shutil.rmtree(tmpdir, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Migrate Notion medication export to HealthVault notes.")
    parser.add_argument("export_path", help="Notion export ZIP or directory")
    parser.add_argument("--vault", default="HealthVault", help="Path to the Obsidian vault")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing medication notes")
    parser.add_argument("--dry-run", action="store_true", help="Report what would be written")
    args = parser.parse_args(argv)

    try:
        result = migrate(
            Path(args.export_path),
            Path(args.vault),
            overwrite=args.overwrite,
            dry_run=args.dry_run,
        )
    except (FileNotFoundError, zipfile.BadZipFile) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    print(
        f"Found {result['medications']} medication note(s): "
        f"{len(result['created'])} written, {len(result['skipped'])} skipped."
        + (" (dry run)" if result["dry_run"] else "")
    )
    for path in result["created"]:
        print(f"  wrote {path}")
    for path in result["skipped"]:
        print(f"  skipped existing {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
