"""Non-diagnostic clinical terminology hints + deterministic offline fallback.

Guardrails (enforced in code, not just in the prompt):

- LLM-suggested terms are accepted ONLY if they match the allowlist
  (the canonical terms below, mirrored in ``_system/clinical_terms.md`` in
  the vault, plus any extra rows parsed from that file). Anything else —
  including an actual diagnosis — is dropped and reported in
  ``dropped_terms`` so the note can flag it. Code hints always come from
  the allowlist, never from the model.
- Severity is patient-entered only: it is parsed from the patient's own
  words ("6/10", "severity 6", ...) and clamped to 1-10. The LLM's
  severity value is ignored; unstated severity stays null.
- The deterministic fallback is negation-aware ("no headache" yields no
  Headache term) and word-boundary matched ("photo" does not match "hot",
  "hotel" does not match "hot" either).
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .llm import (
    UNTRUSTED_DATA_INSTRUCTION,
    LLMUnavailable,
    OllamaClient,
    load_prompt,
    wrap_untrusted,
)

DISCLAIMER = (
    "Patient-Reported Symptom Summary & Clinical Terminology Reference — "
    "not a medical diagnosis."
)

# (keywords, term, code_hint, body_system)
# This table IS the term allowlist. Keep it in sync with the vault's
# _system/clinical_terms.md (rows there are merged in at runtime).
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

# Accepted LLM phrasings mapped to the canonical allowlist term.
_TERM_ALIASES: dict[str, str] = {
    "paresthesia of upper extremity": "Paresthesia of skin",
    "paresthesia of lower extremity": "Paresthesia of skin",
    "facial flushing": "Flushing",
    "skin flushing": "Flushing",
    "dizziness": "Dizziness and giddiness",
    "vertigo": "Dizziness and giddiness",
    "fatigue": "Malaise and fatigue",
    "tiredness": "Malaise and fatigue",
    "heart palpitations": "Palpitations",
    "chest pain": "Chest pain, unspecified",
    "rash": "Rash and other nonspecific skin eruption",
    "skin rash": "Rash and other nonspecific skin eruption",
    "swelling": "Localized swelling",
    "edema": "Localized swelling",
    "brain fog": "Disturbance of attention and concentration",
    "blurred vision": "Disturbance of vision",
    "fever": "Fever / chills / sweating",
    "joint pain": "Pain in joint / myalgia",
    "muscle pain": "Pain in joint / myalgia",
    "myalgia": "Pain in joint / myalgia",
}

_SYSTEM_HINTS: dict[str, tuple[str, ...]] = {
    "neurological": ("tingl", "numb", "dizz", "headache", "migraine", "brain fog", "vision", "blurred", "weak", "seizure", "tremor", "memory", "concentrat"),
    "dermatological": ("rash", "flush", "redness", "skin", "itch", "hives", "bruis", "swelling", "swollen", "puff"),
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

# Keywords that are stems: match as a word prefix (tingl -> tingling).
_STEMS = {"tingl", "dizz", "flush", "exhaust", "concentrat", "palpitat", "palpit", "bruis"}

_NEGATION_CUES = {
    "no", "not", "never", "without", "none", "denies", "denied", "deny",
    "absent", "isn't", "wasn't", "aren't", "weren't", "don't", "doesn't",
    "didn't", "haven't", "hasn't", "hadn't", "free",
}


def _normalize_term(term: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 /-]", "", (term or "").lower())).strip()


def canonical_allowlist(extra_terms: dict[str, str] | None = None) -> dict[str, tuple[str, str]]:
    """Map normalized term/alias -> (canonical term, code hint)."""
    allow: dict[str, tuple[str, str]] = {}
    for _keys, term, code_hint, _sys in _FALLBACK_TERMS:
        allow[_normalize_term(term)] = (term, code_hint)
    by_term = {term: hint for _k, term, hint, _s in _FALLBACK_TERMS}
    for alias, canonical in _TERM_ALIASES.items():
        allow[_normalize_term(alias)] = (canonical, by_term.get(canonical, ""))
    for term, hint in (extra_terms or {}).items():
        # Vault-file rows may add terms, but cannot override canonical hints.
        allow.setdefault(_normalize_term(term), (term, hint))
    return allow


def load_term_allowlist(path: Path | str | None) -> dict[str, str]:
    """Parse extra allowlist rows from a vault clinical_terms.md table.

    Expected columns: | patient wording | reference term | code hint |.
    Returns {term: code_hint}. Missing/unreadable file -> {} (the built-in
    allowlist still applies).
    """
    if not path:
        return {}
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    out: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("|") or "---" in line:
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 3:
            continue
        term, hint = cells[1], cells[2]
        if not term or term.lower() in {"reference term", "term"}:
            continue
        out[term] = hint
    return out


def _keyword_pattern(keyword: str) -> re.Pattern[str]:
    kw = keyword.lower()
    if kw in _STEMS:
        return re.compile(r"\b" + re.escape(kw) + r"\w*")
    # Whole word/phrase, allowing simple inflections (itch -> itching,
    # numb -> numbness, rash -> rashes). "hot" therefore matches "hot"
    # but not "photo" or "hotel".
    return re.compile(r"\b" + re.escape(kw) + r"(?:s|es|ed|ing|ness|ly)?\b")


def _is_negated(low_text: str, start: int, end: int) -> bool:
    """True if this match is negated in its clause ("no headache, ...")."""
    # Post-negation: "headache-free", "headache: none"
    after = low_text[end : end + 16]
    if re.match(r"\s*[-:]\s*(free|none|absent)\b", after) or re.match(r"-free\b", after):
        return True
    # Look back to the start of the clause (sentence/comma/conjunction).
    clause_start = 0
    for sep in (".", ";", ",", "!", "?", "\n"):
        idx = low_text.rfind(sep, 0, start)
        clause_start = max(clause_start, idx + 1)
    for conj in (" but ", " and ", " however "):
        idx = low_text.rfind(conj, clause_start, start)
        if idx != -1:
            clause_start = max(clause_start, idx + len(conj))
    before_words = re.findall(r"[a-z']+", low_text[clause_start:start])
    window = before_words[-6:]
    if any(w in _NEGATION_CUES for w in window):
        # "free" only negates in "free of X"
        if window == ["free"] or (set(window) & (_NEGATION_CUES - {"free"})):
            return True
        if "free" in window and window[-1] == "of":
            return True
        return bool(set(window) & (_NEGATION_CUES - {"free"}))
    # "no longer dizzy" / "not anymore"
    tail = " ".join(before_words[-3:])
    return "no longer" in tail or "not anymore" in tail


def _keyword_present(low_text: str, keyword: str) -> bool:
    for match in _keyword_pattern(keyword).finditer(low_text):
        if not _is_negated(low_text, match.start(), match.end()):
            return True
    return False


def _fallback_body_systems(text: str) -> list[str]:
    low = text.lower()
    found = [
        sys
        for sys, keys in _SYSTEM_HINTS.items()
        if any(_keyword_present(low, k) for k in keys)
    ]
    order = list(_SYSTEM_HINTS)
    found.sort(key=order.index)
    return found[:4]


def _fallback_terms(text: str) -> list[dict[str, str]]:
    low = text.lower()
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for keys, term, code_hint, _sys in _FALLBACK_TERMS:
        if any(_keyword_present(low, k) for k in keys) and term not in seen:
            out.append({"term": term, "code_hint": code_hint})
            seen.add(term)
        if len(out) >= 4:
            break
    return out


_SEVERITY_PATTERNS = [
    re.compile(r"\bseverity\s*(?:is|of|:|=)?\s*(\d{1,2})\s*(?:/\s*10|out of\s*10)?\b", re.I),
    re.compile(r"\b(\d{1,2})\s*/\s*10\b"),
    re.compile(r"\b(\d{1,2})\s+out of\s+10\b", re.I),
    re.compile(r"\b(?:rated|rate|rating|pain(?:\s+level)?|score)\s*(?:it\s*)?(?:is|of|:|=)?\s*(\d{1,2})\b", re.I),
]


def clamp_severity(value: Any) -> int | None:
    """Clamp a numeric severity to 1-10; non-numeric/bool -> None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return max(1, min(10, int(round(value))))


def patient_reported_severity(raw_text: str) -> int | None:
    """Severity ONLY from the patient's own words; never inferred."""
    text = raw_text or ""
    for pattern in _SEVERITY_PATTERNS:
        match = pattern.search(text)
        if match:
            return clamp_severity(int(match.group(1)))
    return None


def _one_line(text: str, limit: int = 140) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())[:limit]


def _sanitize(
    data: dict[str, Any],
    raw_text: str,
    *,
    extra_terms: dict[str, str] | None = None,
) -> dict[str, Any]:
    summary = _one_line(str(data.get("summary") or ""), 140) or _one_line(raw_text, 100)

    # Patient-entered only. The LLM's severity value is deliberately ignored.
    severity = patient_reported_severity(raw_text)

    systems: list[str] = []
    raw_systems = data.get("body_systems")
    if isinstance(raw_systems, list):
        for item in raw_systems:
            name = re.sub(r"[^a-z]+", "_", str(item).lower()).strip("_")
            if name in _SYSTEM_NAMES and name not in systems:
                systems.append(name)
    if not systems:
        systems = _fallback_body_systems(raw_text)

    allow = canonical_allowlist(extra_terms)
    terms: list[dict[str, str]] = []
    dropped: list[str] = []
    raw_terms = data.get("clinical_terms")
    if isinstance(raw_terms, list):
        for item in raw_terms:
            if isinstance(item, dict):
                proposed = _one_line(str(item.get("term") or ""), 80)
            elif isinstance(item, str):
                proposed = _one_line(item, 80)
            else:
                continue
            if not proposed:
                continue
            hit = allow.get(_normalize_term(proposed))
            if hit is None:
                # Not on the allowlist (e.g. a diagnosis): drop + flag.
                if proposed not in dropped:
                    dropped.append(proposed)
                continue
            canonical, code_hint = hit
            if all(canonical != t["term"] for t in terms):
                terms.append({"term": canonical, "code_hint": code_hint})
            if len(terms) >= 4:
                break
    used_llm_terms = bool(terms)
    if not terms:
        terms = _fallback_terms(raw_text)

    return {
        "summary": summary,
        "severity": severity,
        "body_systems": systems,
        "clinical_terms": terms,
        "dropped_terms": dropped,
        "disclaimer": DISCLAIMER,
        "source": "llm" if used_llm_terms else "fallback",
    }


def extract_clinical_terms(
    raw_text: str,
    *,
    llm: OllamaClient | Any | None = None,
    extra_terms: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Extract structured fields. Falls back deterministically when LLM is unavailable."""
    raw_text = (raw_text or "").strip()
    if not raw_text:
        raise ValueError("raw_text is required")

    if llm is not None:
        try:
            if not hasattr(llm, "available") or llm.available():
                prompt = load_prompt("symptom_extract").format(
                    raw_text=wrap_untrusted(raw_text, "patient_note")
                )
                data = llm.chat_json(
                    prompt,
                    system=(
                        "You output only valid JSON. You never diagnose. "
                        + UNTRUSTED_DATA_INSTRUCTION
                    ),
                )
                if isinstance(data, dict):
                    result = _sanitize(data, raw_text, extra_terms=extra_terms)
                    if result["clinical_terms"]:
                        return result
        except (LLMUnavailable, ValueError, KeyError, TypeError):
            pass
        except Exception:
            pass

    return _sanitize(
        {"summary": "", "severity": None, "body_systems": [], "clinical_terms": []},
        raw_text,
        extra_terms=extra_terms,
    )


def filter_clinical_terms(
    proposed: list[str],
    *,
    extra_terms: dict[str, str] | None = None,
) -> tuple[list[dict[str, str]], list[str]]:
    """Filter user/LLM-proposed term names through the allowlist.

    Returns ``(accepted, dropped)`` where accepted entries are canonical
    ``{"term", "code_hint"}`` dicts (deduped, order preserved) and dropped
    is the list of proposed names that are not on the allowlist.
    """
    allow = canonical_allowlist(extra_terms)
    accepted: list[dict[str, str]] = []
    dropped: list[str] = []
    for item in proposed or []:
        name = _one_line(str(item or ""), 80)
        if not name:
            continue
        hit = allow.get(_normalize_term(name))
        if hit is None:
            if name not in dropped:
                dropped.append(name)
            continue
        canonical, code_hint = hit
        if all(canonical != t["term"] for t in accepted):
            accepted.append({"term": canonical, "code_hint": code_hint})
    return accepted, dropped
