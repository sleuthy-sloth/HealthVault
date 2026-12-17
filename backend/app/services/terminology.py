"""Non-diagnostic clinical terminology hints + deterministic offline fallback."""
from __future__ import annotations

import re
from typing import Any

from .llm import LLMUnavailable, OllamaClient, load_prompt

DISCLAIMER = (
    "Patient-Reported Symptom Summary & Clinical Terminology Reference — "
    "not a medical diagnosis."
)

# (keywords, term, code_hint, body_system)
_FALLBACK_TERMS: list[tuple[tuple[str, ...], str, str, str]] = [
    (("tingl", "pins and needles", "paresthesia", "numb"), "Paresthesia of skin", "ICD-10: R20.2", "neurological"),
    (("flush", "red cheek", "redness", "ruddy"), "Flushing", "ICD-10: R23.2", "dermatological"),
    (("rash", "hives", "itch", "skin spot"), "Rash and other nonspecific skin eruption", "ICD-10: R21", "dermatological"),
    (("swelling", "swollen", "puff", "edema"), "Localized swelling", "ICD-10: R60.0", "dermatological"),
    (("dizz", "lightheaded", "light-headed", "vertigo", "spinning"), "Dizziness and giddiness", "ICD-10: R42", "neurological"),
    (("headache", "migraine"), "Headache", "ICD-10: R51", "neurological"),
    (("fatigue", "tired", "exhaust"), "Malaise and fatigue", "ICD-10: R53", "constitutional"),
    (("nausea", "queasy", "sick to my stomach"), "Nausea", "ICD-10: R11.0", "gastrointestinal"),
    (("vomit", "throwing up"), "Vomiting", "ICD-10: R11.2", "gastrointestinal"),
    (("heart", "palpitat", "racing heart", "pounding"), "Palpitations", "ICD-10: R00.2", "cardiovascular"),
    (("short of breath", "breathless", "dyspnea", "can't breathe"), "Shortness of breath", "ICD-10: R06.02", "respiratory"),
    (("faint", "passed out", "syncope", "blacked out"), "Syncope and collapse", "ICD-10: R55", "cardiovascular"),
    (("joint", "muscle", "myalgia", "stiff"), "Pain in joint / myalgia", "ICD-10: M25.5 / M79.1", "musculoskeletal"),
    (("brain fog", "can't focus", "concentrat", "memory"), "Disturbance of attention and concentration", "ICD-10: R41.840", "neurological"),
    (("chest", "pressure in chest"), "Chest pain, unspecified", "ICD-10: R07.9", "cardiovascular"),
    (("blurred vision", "vision", "sensitive to light"), "Disturbance of vision", "ICD-10: H53.8", "neurological"),
    (("anxiety", "panic", "nervous"), "Anxiety and nervousness", "ICD-10: R45.0", "psychiatric"),
    (("sweat", "chills", "fever", "hot"), "Fever / chills / sweating", "ICD-10: R50.9 / R61", "constitutional"),
    (("weight", "appetite", "thirst"), "Change in appetite / weight", "ICD-10: R63.4 / R63.0", "endocrine"),
    (("cramp", "spasm", "twitch", "tremor"), "Cramp / spasm / tremor", "ICD-10: R25.2 / R25.1", "neurological"),
]

_SYSTEM_HINTS: dict[str, tuple[str, ...]] = {
    "neurological": ("tingl", "numb", "dizz", "headache", "migraine", "brain fog", "vision", "blurred", "weak", "seizure", "tremor", "memory", "concentrat"),
    "dermatological": ("rash", "flush", "redness", "skin", "itch", "hives", "bruise", "swelling", "swollen", "puff"),
    "cardiovascular": ("heart", "palpit", "chest", "blood pressure", "racing", "pounding", "faint", "syncope", "blacked out"),
    "respiratory": ("breath", "cough", "wheeze", "shortness"),
    "gastrointestinal": ("nausea", "vomit", "stomach", "digest", "bowel", "bloat", "reflux", "appetite"),
    "musculoskeletal": ("joint", "muscle", "back", "neck", "stiff", "cramp", "spasm", "sprain"),
    "autonomic": ("stand", "standing", "orthostatic", "sweat", "temperature", "flushing", "dizz"),
    "psychiatric": ("anxiety", "mood", "panic", "sad", "irritable", "nervous"),
    "immunological": ("allergy", "allergic", "infection", "swollen gland", "lymph"),
    "endocrine": ("thyroid", "sugar", "glucose", "thirst", "weight", "appetite"),
    "constitutional": ("fatigue", "tired", "exhaust", "fever", "chills", "weight loss", "malaise"),
    "genitourinary": ("urine", "bladder", "kidney", "urinary"),
    "hematological": ("bruis", "bleed", "anemia", "pale"),
    "ophthalmological": ("eye", "vision", "blurred vision", "light"),
    "ear_nose_throat": ("ear", "throat", "sinus", "swallow"),
}

_SYSTEM_NAMES = set(_SYSTEM_HINTS)


def _fallback_body_systems(text: str) -> list[str]:
    low = text.lower()
    found = [sys for sys, keys in _SYSTEM_HINTS.items() if any(k in low for k in keys)]
    # keep the plural symptom list small and ordered deterministically
    order = list(_SYSTEM_HINTS)
    found.sort(key=order.index)
    return found[:4]


def _fallback_terms(text: str) -> list[dict[str, str]]:
    low = text.lower()
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for keys, term, code_hint, _sys in _FALLBACK_TERMS:
        if any(k in low for k in keys) and term not in seen:
            out.append({"term": term, "code_hint": code_hint})
            seen.add(term)
        if len(out) >= 4:
            break
    return out


def _one_line(text: str, limit: int = 140) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())[:limit]


def _sanitize(data: dict[str, Any], raw_text: str) -> dict[str, Any]:
    summary = _one_line(str(data.get("summary") or ""), 140) or _one_line(raw_text, 100)

    severity = data.get("severity")
    if isinstance(severity, bool):
        severity = None
    if isinstance(severity, (int, float)):
        severity = max(1, min(10, int(round(severity))))
    else:
        severity = None

    systems: list[str] = []
    raw_systems = data.get("body_systems")
    if isinstance(raw_systems, list):
        for item in raw_systems:
            name = re.sub(r"[^a-z]+", "_", str(item).lower()).strip("_")
            if name in _SYSTEM_NAMES and name not in systems:
                systems.append(name)
    if not systems:
        systems = _fallback_body_systems(raw_text)

    terms: list[dict[str, str]] = []
    raw_terms = data.get("clinical_terms")
    if isinstance(raw_terms, list):
        for item in raw_terms:
            if isinstance(item, dict):
                term = _one_line(str(item.get("term") or ""), 80)
                hint = _one_line(str(item.get("code_hint") or ""), 40)
            elif isinstance(item, str):
                term, hint = _one_line(item, 80), ""
            else:
                continue
            if term and all(term != t["term"] for t in terms):
                terms.append({"term": term, "code_hint": hint})
            if len(terms) >= 4:
                break
    if not terms:
        terms = _fallback_terms(raw_text)

    return {
        "summary": summary,
        "severity": severity,
        "body_systems": systems,
        "clinical_terms": terms,
        "disclaimer": DISCLAIMER,
        "source": "llm" if terms and data.get("clinical_terms") else "fallback",
    }


def extract_clinical_terms(
    raw_text: str,
    *,
    llm: OllamaClient | Any | None = None,
) -> dict[str, Any]:
    """Extract structured fields. Falls back deterministically when LLM is unavailable."""
    raw_text = (raw_text or "").strip()
    if not raw_text:
        raise ValueError("raw_text is required")

    if llm is not None:
        try:
            if not hasattr(llm, "available") or llm.available():
                prompt = load_prompt("symptom_extract").format(raw_text=raw_text)
                data = llm.chat_json(
                    prompt,
                    system="You output only valid JSON. You never diagnose.",
                )
                if isinstance(data, dict):
                    result = _sanitize(data, raw_text)
                    if result["clinical_terms"]:
                        return result
        except (LLMUnavailable, ValueError, KeyError, TypeError):
            pass
        except Exception:
            pass

    return _sanitize({"summary": "", "severity": None, "body_systems": [], "clinical_terms": []}, raw_text)
