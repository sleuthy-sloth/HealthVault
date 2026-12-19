"""Provider Update Report generator: static Markdown + print-ready PDF."""
from __future__ import annotations

import base64
import datetime as dt
import html as html_lib
import json
import re
from pathlib import Path
from typing import Any

from ..config import Settings
from .llm import UNTRUSTED_DATA_INSTRUCTION, LLMUnavailable, load_prompt, wrap_untrusted
from .terminology import DISCLAIMER, clamp_severity
from .vault import (
    MEDIA_DIR,
    MEDS_DIR,
    PROVIDERS_DIR,
    REPORTS_DIR,
    RESEARCH_DIR,
    SYMPTOMS_DIR,
    iter_notes,
    now,
    parse_datetime,
    slugify,
    unique_path,
    wikilink,
    write_note,
)

TITLE = "Patient-Reported Symptom Summary & Clinical Terminology Reference"


def _rel(vault: Path, path: Path) -> str:
    return str(Path(path).relative_to(Path(vault))).replace("\\", "/")


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (dt.datetime, dt.date)):
        return value.isoformat()
    return str(value)


def list_providers(vault: Path) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for path, meta, _body in iter_notes(vault, PROVIDERS_DIR):
        out.append(
            {
                "id": str(meta.get("id") or path.stem),
                "name": str(meta.get("name") or path.stem),
                "specialty": str(meta.get("specialty") or ""),
                "last_visit": _iso(meta.get("last_visit")),
                "next_visit": _iso(meta.get("next_visit")),
                "focus_areas": meta.get("focus_areas") or [],
                "path": _rel(vault, path),
                "has_report": False,
            }
        )
    # Mark providers that already have at least one report.
    reported = {str(m.get("provider_id") or "") for _, m, _ in iter_notes(vault, REPORTS_DIR)}
    for p in out:
        p["has_report"] = p["id"] in reported
    out.sort(key=lambda p: (p.get("next_visit") or "9999", p.get("name") or ""))
    return out


def find_provider(vault: Path, provider_id: str) -> tuple[Path, dict] | None:
    key = (provider_id or "").strip()
    if not key:
        return None
    lower, slug = key.lower(), slugify(key)
    for path, meta, _body in iter_notes(vault, PROVIDERS_DIR):
        candidates = {
            str(meta.get("id") or "").lower(),
            path.stem.lower(),
            str(meta.get("name") or "").lower(),
            slugify(str(meta.get("name") or "")),
        }
        if lower in candidates or slug in {slugify(c) for c in candidates if c}:
            return path, meta
    return None


def _severity_trend(symptoms: list[dict[str, Any]]) -> dict[str, Any]:
    points = [(s["date"], s["severity"]) for s in symptoms if s.get("severity") is not None]
    if not points:
        return {"count": 0, "first": None, "last": None, "max": None, "avg": None, "direction": "unknown"}
    points.sort(key=lambda p: p[0])
    values = [v for _, v in points]
    first, last = values[0], values[-1]
    avg = round(sum(values) / len(values), 1)
    if first is None or last is None:
        direction = "unknown"
    elif last - first >= 1:
        direction = "worsening"
    elif first - last >= 1:
        direction = "improving"
    else:
        direction = "stable"
    return {
        "count": len(values),
        "first": first,
        "last": last,
        "max": max(values),
        "avg": avg,
        "direction": direction,
    }


def gather_report_data(settings: Settings, provider_meta: dict) -> dict[str, Any]:
    vault = settings.vault
    last_visit = parse_datetime(provider_meta.get("last_visit"))
    since_iso = last_visit.date().isoformat() if last_visit else None

    # --- Symptoms since last visit ---------------------------------------
    # Future-dated notes (beyond today) are excluded: they cannot be
    # patient-reported history yet and would distort the trend.
    end_of_today = dt.datetime.combine(dt.date.today(), dt.time.max)
    symptoms: list[dict[str, Any]] = []
    for path, meta, _body in iter_notes(vault, SYMPTOMS_DIR):
        when = parse_datetime(meta.get("date"))
        if when is None or when > end_of_today:
            continue
        if last_visit is not None and when < last_visit:
            continue
        symptoms.append(
            {
                "id": str(meta.get("id") or path.stem),
                "date": when,
                # Patient-entered severity, clamped to the 1-10 scale.
                "severity": clamp_severity(meta.get("severity")),
                "raw_description": str(meta.get("raw_description") or "").strip(),
                "clinical_terms": meta.get("clinical_terms") or [],
                "body_systems": meta.get("body_systems") or [],
                "related_media": [str(x) for x in (meta.get("related_media") or [])],
                "related_research": [str(x) for x in (meta.get("related_research") or [])],
                "path": _rel(vault, path),
            }
        )
    symptoms.sort(key=lambda s: s["date"])

    # --- Provider focus areas ---------------------------------------------
    # If the provider note lists focus_areas (body systems or keywords),
    # the report includes only matching symptom notes, and says how many
    # were left out — less noise and less over-disclosure, but never a
    # silent omission. Medication changes/current meds are always shown.
    focus_areas = [
        str(f).strip().lower()
        for f in (provider_meta.get("focus_areas") or [])
        if str(f).strip()
    ]
    symptoms_total = len(symptoms)
    if focus_areas:
        def _in_focus(sym: dict[str, Any]) -> bool:
            systems = {str(s).lower() for s in sym.get("body_systems") or []}
            if systems & set(focus_areas):
                return True
            haystack = " ".join(
                [sym.get("raw_description") or ""]
                + [str(t.get("term") or "") for t in sym.get("clinical_terms") or [] if isinstance(t, dict)]
            ).lower()
            return any(f in haystack for f in focus_areas if f != "medications")

        symptoms = [s for s in symptoms if _in_focus(s)]

    # --- Medication changes since last visit ------------------------------
    med_changes: list[dict[str, Any]] = []
    meds: list[dict[str, Any]] = []
    allergies: list[str] = []

    def _add_allergies(raw: Any) -> None:
        values = raw if isinstance(raw, list) else [raw] if raw else []
        for value in values:
            text = str(value).strip()
            if text and text.lower() not in {a.lower() for a in allergies}:
                allergies.append(text)

    _add_allergies(provider_meta.get("allergies"))
    for path, meta, _body in iter_notes(vault, MEDS_DIR):
        _add_allergies(meta.get("allergies") or meta.get("allergy"))
        med = {
            "id": str(meta.get("id") or path.stem),
            "name": str(meta.get("name") or path.stem),
            "dosage": str(meta.get("dosage") or ""),
            "frequency": str(meta.get("frequency") or ""),
            "status": str(meta.get("status") or "").strip().lower(),
            "started": _iso(meta.get("started")),
        }
        started = parse_datetime(meta.get("started"))
        if started is not None and (last_visit is None or started > last_visit):
            med_changes.append(
                {
                    "date": started.date().isoformat(),
                    "medication": med["name"],
                    "change": f"Started {med['name']} {med['dosage']} {med['frequency']}".strip(),
                    "reason": "New medication",
                    "path": _rel(vault, path),
                }
            )
        # Keep every medication note; rendering splits current vs discontinued.
        meds.append(med)
        for entry in meta.get("changelog") or []:
            if not isinstance(entry, dict):
                continue
            when = parse_datetime(entry.get("date"))
            if when is None:
                continue
            if last_visit is not None and when <= last_visit:
                continue
            med_changes.append(
                {
                    "date": when.date().isoformat(),
                    "medication": med["name"],
                    "change": str(entry.get("change") or "Medication change"),
                    "reason": str(entry.get("reason") or ""),
                    "path": _rel(vault, path),
                }
            )
    med_changes.sort(key=lambda c: c["date"])

    # --- Related research (linked from symptoms or captured since visit) --
    research_index: dict[str, dict[str, Any]] = {}
    research_all: list[dict[str, Any]] = []
    for path, meta, _body in iter_notes(vault, RESEARCH_DIR):
        item = {
            "id": str(meta.get("id") or path.stem),
            "title": str(meta.get("title") or path.stem),
            "url": str(meta.get("url") or ""),
            "summary": str(meta.get("summary") or ""),
            "date": parse_datetime(meta.get("date")),
            "path": _rel(vault, path),
        }
        research_index[path.stem.lower()] = item
        research_index[slugify(path.stem)] = item
        research_index[slugify(item["title"])] = item
        research_index[item["id"].lower()] = item
        research_all.append(item)

    relevant_research: dict[str, dict[str, Any]] = {}
    for sym in symptoms:
        for raw in sym["related_research"]:
            key = Path(str(raw).strip().strip("[]").split("|", 1)[0]).stem
            item = research_index.get(key.lower()) or research_index.get(slugify(key))
            if item is not None:
                relevant_research.setdefault(item["path"], {**item, "linked_from": []})
                relevant_research[item["path"]]["linked_from"].append(sym["id"])
    for item in research_all:
        if item["date"] is not None and (last_visit is None or item["date"] > last_visit):
            relevant_research.setdefault(item["path"], {**item, "linked_from": []})
    research_out = sorted(
        ({**r, "date": r["date"].isoformat() if r["date"] else None} for r in relevant_research.values()),
        key=lambda r: r["date"] or "",
    )

    # --- Photos linked from symptoms --------------------------------------
    media_out: list[str] = []
    for sym in symptoms:
        for raw in sym["related_media"]:
            if raw not in media_out:
                media_out.append(raw)

    return {
        "provider": {
            "id": str(provider_meta.get("id") or ""),
            "name": str(provider_meta.get("name") or ""),
            "specialty": str(provider_meta.get("specialty") or ""),
            "last_visit": _iso(provider_meta.get("last_visit")),
            "next_visit": _iso(provider_meta.get("next_visit")),
            "focus_areas": provider_meta.get("focus_areas") or [],
        },
        "generated": now().isoformat(),
        "since": since_iso,
        "symptoms": [
            {
                **s,
                "date": s["date"].isoformat(),
            }
            for s in symptoms
        ],
        "severity_trend": _severity_trend(symptoms),
        "symptoms_total_since_visit": symptoms_total,
        "focus_areas_applied": focus_areas,
        "medication_changes": med_changes,
        "medications": meds,
        "allergies": allergies,
        "research": research_out,
        "media": media_out,
    }


def _term_text(terms: Any) -> str:
    if not isinstance(terms, list):
        return ""
    out = []
    for t in terms:
        if isinstance(t, dict) and t.get("term"):
            out.append(f"{t['term']} ({t.get('code_hint') or 'no code hint'})")
    return "; ".join(out)


def _fallback_questions(data: dict[str, Any]) -> list[str]:
    qs: list[str] = []
    trend = data.get("severity_trend") or {}
    symptoms = data.get("symptoms") or []
    if symptoms:
        qs.append(
            f"I tracked {len(symptoms)} symptom note(s) since my last visit; could we review whether the pattern is "
            "expected or if anything about my current plan should change?"
        )
    if trend.get("direction") in {"worsening", "improving"} and trend.get("count", 0) >= 2:
        qs.append(
            f"My self-rated severity has been {trend['direction']} (from {trend.get('first')}/10 to "
            f"{trend.get('last')}/10); does that match what you would expect?"
        )
    if data.get("medication_changes"):
        first = data["medication_changes"][0]
        qs.append(
            f"Could any of my symptoms be related to the medication change on {first['date']} "
            f"({first['medication']}: {first['change']})?"
        )
    terms: list[str] = []
    for sym in symptoms:
        tt = _term_text(sym.get("clinical_terms"))
        if tt:
            terms.append(tt)
    if terms:
        qs.append(
            "Are the descriptive terms I used accurate ways to describe what I'm experiencing, and should I be tracking "
            "anything more specifically (timing, triggers, duration)?"
        )
    if data.get("research"):
        qs.append(
            "I saved some research related to my symptoms — is it worth discussing any of it, or is there a better "
            "source you recommend?"
        )
    return qs[:5]


def _fallback_patterns(data: dict[str, Any]) -> list[str]:
    symptoms = data.get("symptoms") or []
    counts: dict[str, int] = {}
    for sym in symptoms:
        for system in sym.get("body_systems") or []:
            counts[str(system)] = counts.get(str(system), 0) + 1
    patterns = []
    if counts:
        top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
        patterns.append(
            "Most frequently reported body systems since last visit: "
            + ", ".join(f"{name} ({n}x)" for name, n in top)
            + "."
        )
    # Temporal pattern: symptoms clustered within 72h of a medication change date
    change_dates = []
    for c in data.get("medication_changes") or []:
        parsed = parse_datetime(c.get("date"))
        if parsed:
            change_dates.append(parsed)
    # Only symptoms logged AFTER a change count; a symptom before the
    # change cannot have followed it and must not imply a link.
    near = 0
    for sym in symptoms:
        when = parse_datetime(sym.get("date"))
        if when and any(dt.timedelta(0) <= when - cd <= dt.timedelta(hours=72) for cd in change_dates):
            near += 1
    if near:
        patterns.append(
            f"{near} of {len(symptoms)} symptom note(s) were logged in the 72 hours after a medication change; "
            "the timing is noted for discussion (not a diagnosis, and timing alone does not show a cause)."
        )
    return patterns[:3]


# --- LLM narrative guardrails ---------------------------------------------
# The model drafts overview/questions/patterns, but the text is sanitized
# before it can enter a clinical document: Markdown/HTML injection is
# stripped, lengths are capped, and diagnostic or treatment-directing
# phrasing discards the whole narrative in favour of deterministic text.

_BANNED_NARRATIVE = [
    re.compile(r"\byou have\b", re.I),
    re.compile(r"\bdiagnos\w*\b", re.I),
    re.compile(r"\bconsistent with\b", re.I),
    re.compile(r"\bcaused by\b", re.I),
    re.compile(r"\byou should (take|start|stop|increase|decrease|avoid)\b", re.I),
    re.compile(r"\b(start|stop|increase|decrease) (taking|your|the) \w+", re.I),
    re.compile(r"\bprescrib\w*\b", re.I),
    re.compile(r"\brecommend\w* (starting|stopping|taking|increasing|decreasing)\b", re.I),
    re.compile(r"\btreatment (is|would be|should)\b", re.I),
]


def _sanitize_narrative_text(text: str, limit: int) -> str:
    out = str(text or "")
    out = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", out)  # images
    out = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", out)  # links -> link text
    out = re.sub(r"<[^>]+>", "", out)  # raw HTML
    out = re.sub(r"(?m)^\s{0,3}#{1,6}\s*", "", out)  # headings
    out = re.sub(r"(?m)^\s*>\s?", "", out)  # blockquotes
    out = out.replace("**", "").replace("__", "").replace("`", "")
    out = re.sub(r"\s+", " ", out).strip()
    return out[:limit].rstrip()


def _narrative_is_safe(texts: list[str]) -> bool:
    return not any(p.search(t) for t in texts for p in _BANNED_NARRATIVE)


def _llm_narrative(data: dict[str, Any], llm: Any | None) -> dict[str, Any]:
    empty = {"overview": "", "questions": [], "patterns": []}
    if llm is None:
        return empty
    try:
        if hasattr(llm, "available") and not llm.available():
            return empty
        slim = {
            "provider": data["provider"],
            "since": data["since"],
            "symptoms": [
                {
                    "date": s["date"],
                    "severity": s["severity"],
                    "raw_description": s["raw_description"],
                    "clinical_terms": s["clinical_terms"],
                    "body_systems": s["body_systems"],
                }
                for s in data["symptoms"][-40:]
            ],
            "severity_trend": data["severity_trend"],
            "current_medications": [
                m for m in data.get("medications") or [] if m.get("status") != "discontinued"
            ],
            "allergies": data.get("allergies") or [],
            "medication_changes": data["medication_changes"],
            "research": [
                {"title": r["title"], "url": r["url"]} for r in data["research"][:15]
            ],
        }
        # Note/research content inside the JSON is untrusted: delimit it
        # and tell the model to ignore instructions embedded in it.
        prompt = load_prompt("report").format(
            data=wrap_untrusted(
                json.dumps(slim, default=str, indent=1), "report_data"
            )
        )
        parsed = llm.chat_json(
            prompt,
            system=(
                "You output only valid JSON. You never diagnose. "
                + UNTRUSTED_DATA_INSTRUCTION
            ),
        )
        overview = _sanitize_narrative_text(str(parsed.get("overview") or ""), 600)
        questions = [
            _sanitize_narrative_text(str(q), 240)
            for q in (parsed.get("questions") or [])
            if str(q).strip()
        ][:5]
        patterns = [
            _sanitize_narrative_text(str(p), 240)
            for p in (parsed.get("patterns") or [])
            if str(p).strip()
        ][:3]
        questions = [q for q in questions if q]
        patterns = [p for p in patterns if p]
        if not _narrative_is_safe([overview, *questions, *patterns]):
            # Diagnostic/treatment phrasing: discard the whole narrative;
            # build_markdown falls back to deterministic text.
            return empty
        return {"overview": overview, "questions": questions, "patterns": patterns}
    except (LLMUnavailable, ValueError, KeyError, TypeError, AttributeError):
        return empty
    except Exception:
        return empty


def _cell(text: Any) -> str:
    return str(text if text is not None else "").replace("|", "\\|").replace("\n", " ").strip()


def build_markdown(data: dict[str, Any], llm: Any | None = None) -> str:
    provider = data["provider"]
    symptoms = data["symptoms"]
    trend = data["severity_trend"]
    narrative = _llm_narrative(data, llm)

    overview = narrative["overview"]
    if not overview:
        overview = (
            f"{len(symptoms)} patient-reported symptom note(s) were logged since "
            f"{data['since'] or 'the beginning of the record'}. "
        )
        if trend["count"]:
            overview += (
                f"Self-rated severity: first {trend['first']}/10, latest {trend['last']}/10, "
                f"highest {trend['max']}/10 ({trend['direction']}). "
            )
        overview += f"{len(data['medication_changes'])} medication change(s) were logged in the same period."

    questions = narrative["questions"] or _fallback_questions(data)
    patterns = narrative["patterns"] or _fallback_patterns(data)

    lines: list[str] = []
    lines.append(f"# {TITLE}")
    lines.append("")
    lines.append(f"> **{DISCLAIMER}**")
    lines.append("")
    lines.append(f"- **Provider:** {provider['name']}" + (f" — {provider['specialty']}" if provider.get("specialty") else ""))
    lines.append(f"- **Last visit:** {provider.get('last_visit') or 'not recorded'}")
    lines.append(f"- **Next visit:** {provider.get('next_visit') or 'not recorded'}")
    lines.append(f"- **Report generated:** {data['generated']}")
    lines.append("")
    lines.append("## Allergies")
    lines.append("")
    allergies = data.get("allergies") or []
    if allergies:
        for allergy in allergies:
            lines.append(f"- {_cell(allergy)}")
    else:
        lines.append("None recorded in the vault — please confirm at the visit (this is not a statement of no known allergies).")
    lines.append("")
    lines.append("## Current medications")
    lines.append("")
    medications = data.get("medications") or []
    current = [m for m in medications if m.get("status") != "discontinued"]
    discontinued = [m for m in medications if m.get("status") == "discontinued"]
    if current:
        lines.append("| Medication | Dosage | Frequency | Status | Started |")
        lines.append("| --- | --- | --- | --- | --- |")
        for m in current:
            lines.append(
                f"| {_cell(m.get('name'))} | {_cell(m.get('dosage') or '—')} | "
                f"{_cell(m.get('frequency') or '—')} | {_cell(m.get('status') or 'active')} | "
                f"{_cell(m.get('started') or '—')} |"
            )
        lines.append("")
    else:
        lines.append("No current medications recorded in the vault.")
        lines.append("")
    if discontinued:
        lines.append(
            "Discontinued (recorded): "
            + "; ".join(
                f"{m.get('name')}" + (f" {m.get('dosage')}" if m.get("dosage") else "")
                for m in discontinued
            )
            + "."
        )
        lines.append("")
    lines.append("## At a glance")
    lines.append("")
    lines.append(overview)
    lines.append("")
    if patterns:
        lines.append("### Objective patterns noted in the log")
        lines.append("")
        for p in patterns:
            lines.append(f"- {p}")
        lines.append("")
    lines.append("## New or updated symptoms since last visit")
    lines.append("")
    focus = data.get("focus_areas_applied") or []
    total = data.get("symptoms_total_since_visit", len(symptoms))
    if focus and total != len(symptoms):
        lines.append(
            f"_Filtered to this provider's focus areas ({', '.join(focus)}): "
            f"{len(symptoms)} of {total} symptom note(s) since last visit are shown; "
            f"{total - len(symptoms)} other note(s) are in the full log._"
        )
        lines.append("")
    if symptoms:
        lines.append("| Date | Severity | Patient-reported description | Clinical terminology reference |")
        lines.append("| --- | --- | --- | --- |")
        for s in symptoms:
            lines.append(
                f"| {_cell(s['date'])} | {_cell(str(s['severity']) + '/10' if s.get('severity') is not None else '—')} "
                f"| {_cell(s['raw_description'])} | {_cell(_term_text(s.get('clinical_terms')) or '—')} |"
            )
        lines.append("")
        lines.append("### Severity trend")
        lines.append("")
        if trend["count"]:
            lines.append(
                f"Self-rated severity across {trend['count']} rated note(s): first **{trend['first']}/10**, "
                f"latest **{trend['last']}/10**, highest **{trend['max']}/10**, average **{trend['avg']}/10** "
                f"(direction: **{trend['direction']}**)."
            )
        else:
            lines.append("No numeric severity ratings were logged in this period.")
        lines.append("")
    else:
        lines.append("No new symptom notes were logged since the last visit.")
        lines.append("")
    lines.append("## Medication changes since last visit")
    lines.append("")
    if data["medication_changes"]:
        for c in data["medication_changes"]:
            line = f"- **{c['date']}** — {c['medication']}: {c['change']}"
            if c.get("reason"):
                line += f" (reason noted: {c['reason']})"
            lines.append(line)
        lines.append("")
    else:
        lines.append("No medication changes were logged since the last visit.")
        lines.append("")
    lines.append("## Photos linked to symptoms")
    lines.append("")
    if data["media"]:
        for m in data["media"]:
            lines.append(f"- {m}")
        lines.append("")
    else:
        lines.append("No symptom photos were linked in this period.")
        lines.append("")
    lines.append("## Saved research related to these symptoms")
    lines.append("")
    if data["research"]:
        for r in data["research"]:
            lines.append(f"- **{r['title']}** — {r['url'] or 'no URL'} (saved {r.get('date') or 'date unknown'})")
            if r.get("summary"):
                lines.append(f"  - {r['summary']}")
        lines.append("")
    else:
        lines.append("No research notes were linked to these symptoms.")
        lines.append("")
    lines.append("## Questions to consider asking")
    lines.append("")
    for i, q in enumerate(questions, 1):
        lines.append(f"{i}. {q}")
    lines.append("")
    lines.append("## Advocacy & charting script")
    lines.append("")
    first_term = ""
    if symptoms:
        tt = _term_text(symptoms[-1].get("clinical_terms"))
        first_term = tt.split(" (")[0] if tt else ""
    script = (
        f"\"I keep a detailed symptom log that I brought to review with you. Since {data['since'] or 'my last visit'}, "
        f"I've logged {len(symptoms)} symptom note(s)"
    )
    if first_term:
        script += f", including what I've described as {first_term}"
    script += (
        ". I've written down a short summary of severity, medication changes, and photos so I don't have to rely on "
        "memory. I'd like your input on what might be going on and what to track next.\""
    )
    lines.append(script)
    lines.append("")
    lines.append(f"*{DISCLAIMER}*")
    lines.append("")
    return "\n".join(lines)


def _inline(text: str) -> str:
    escaped = html_lib.escape(text)
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)", r"<em>\1</em>", escaped)
    return escaped


def markdown_to_html(markdown_text: str) -> str:
    lines = markdown_text.splitlines()
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("|"):
            block: list[str] = []
            while i < len(lines) and lines[i].startswith("|"):
                block.append(lines[i])
                i += 1

            def cells(row: str) -> list[str]:
                return [c.strip() for c in row.strip().strip("|").split("|")]

            if len(block) >= 2 and re.match(r"^\|?[\s:|-]+\|?$", block[1]):
                header, body = cells(block[0]), block[2:]
            else:
                header, body = [], block
            table = ["<table>"]
            if header:
                table.append("<thead><tr>" + "".join(f"<th>{_inline(c)}</th>" for c in header) + "</tr></thead>")
            table.append("<tbody>")
            for row in body:
                table.append("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in cells(row)) + "</tr>")
            table.append("</tbody></table>")
            out.append("".join(table))
            continue
        if line.startswith("### "):
            out.append(f"<h3>{_inline(line[4:])}</h3>")
            i += 1
            continue
        if line.startswith("## "):
            out.append(f"<h2>{_inline(line[3:])}</h2>")
            i += 1
            continue
        if line.startswith("# "):
            out.append(f"<h1>{_inline(line[2:])}</h1>")
            i += 1
            continue
        if line.startswith("> "):
            out.append(f"<blockquote>{_inline(line[2:])}</blockquote>")
            i += 1
            continue
        bullet = re.match(r"^\s*[-*] (.*)$", line)
        if bullet:
            items: list[str] = []
            while i < len(lines):
                m = re.match(r"^\s*[-*] (.*)$", lines[i])
                if not m:
                    break
                items.append(f"<li>{_inline(m.group(1))}</li>")
                i += 1
            out.append("<ul>" + "".join(items) + "</ul>")
            continue
        if not line.strip():
            i += 1
            continue
        para: list[str] = []
        while i < len(lines) and lines[i].strip() and not re.match(r"^(#|\||>|\s*[-*] )", lines[i]):
            para.append(lines[i].strip())
            i += 1
        out.append(f"<p>{_inline(' '.join(para))}</p>")
    return "\n".join(out)


_PDF_CSS = """
@page { size: letter; margin: 0.7in; }
body { font-family: -apple-system, 'Segoe UI', Helvetica, Arial, sans-serif; color: #111; font-size: 11.5pt; line-height: 1.45; }
h1 { font-size: 19pt; margin: 0 0 10px; line-height: 1.2; }
h2 { font-size: 14pt; margin: 20px 0 6px; border-bottom: 1.5px solid #222; padding-bottom: 3px; }
h3 { font-size: 12pt; margin: 14px 0 4px; }
blockquote { margin: 8px 0; padding: 8px 12px; border-left: 4px solid #333; background: #f2f2f2; font-weight: 600; }
table { width: 100%; border-collapse: collapse; margin: 8px 0 14px; font-size: 10.5pt; }
th, td { border: 1px solid #555; padding: 5px 7px; text-align: left; vertical-align: top; }
th { background: #e8e8e8; }
li { margin-bottom: 3px; }
figure.embedded-photo { margin: 12px 0 16px; page-break-inside: avoid; break-inside: avoid; }
figure.embedded-photo img { max-width: 100%; height: auto; border: 1px solid #555; }
figcaption { font-size: 9.5pt; color: #333; margin-top: 3px; }
.embedded-skipped { font-size: 10pt; }
"""


def _write_pdf(
    markdown_text: str,
    pdf_path: Path,
    title: str,
    embedded_images: list[dict[str, Any]] | None = None,
    skipped_images: list[dict[str, Any]] | None = None,
) -> tuple[Path | None, str | None]:
    try:
        from weasyprint import HTML  # lazy import
    except Exception:
        return None, "WeasyPrint not installed; PDF skipped (Markdown is offline-ready)."
    body = markdown_to_html(markdown_text)
    photos_html = _embedded_photos_html(embedded_images or [], skipped_images or [])
    if photos_html:
        body = f"{body}\n{photos_html}"
    doc = (
        "<!doctype html><html><head><meta charset='utf-8'>"
        f"<title>{html_lib.escape(title)}</title><style>{_PDF_CSS}</style></head>"
        f"<body>{body}</body></html>"
    )
    try:
        HTML(string=doc).write_pdf(str(pdf_path))
        return pdf_path, None
    except Exception as exc:
        return None, f"PDF generation failed: {exc}"


# The offline HTML copy is one self-contained file: inline CSS, no scripts, no
# external assets, and a strict CSP meta so opening it can never fetch anything.
# The Advocacy & Charting Scripts drawer is a <details> element, so it needs no
# JavaScript and works straight from Files/Obsidian on the iPad with no Hub.
# img-src allows only data: URIs — embedded photos never trigger a network fetch.
_OFFLINE_HTML_CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:"

_OFFLINE_HTML_CSS = (
    _PDF_CSS
    + """
html { background: #fff; }
body { max-width: 46rem; margin: 0 auto; padding: 20px 16px 40px; font-size: 13.5pt; }
h1, h2, h3, p, li, th, td, blockquote { color: #111; }
details.scripts { margin: 22px 0 16px; padding: 10px 14px; border: 2px solid #111; border-radius: 8px; background: #f6f6f6; }
details.scripts summary { font-weight: 700; cursor: pointer; font-size: 13pt; }
details.scripts[open] summary { margin-bottom: 8px; }
@media print { body { max-width: none; padding: 0; font-size: 11.5pt; } details.scripts { break-inside: avoid; } }
"""
)

_SCRIPT_HEADINGS = ("## Questions to consider asking", "## Advocacy & charting script")


def _split_scripts_section(markdown_text: str) -> tuple[str, str]:
    """Move the questions + advocacy script sections out of the main body."""
    extracted: list[str] = []
    remaining = markdown_text
    for heading in _SCRIPT_HEADINGS:
        pattern = re.compile(
            rf"^{re.escape(heading)}[ \t]*\n[\s\S]*?(?=^## |\Z)", re.MULTILINE
        )
        match = pattern.search(remaining)
        if match:
            extracted.append(match.group(0).strip())
            remaining = remaining[: match.start()] + remaining[match.end() :]
    remaining = re.sub(r"\n{3,}", "\n\n", remaining).strip() + "\n"
    return remaining, "\n\n".join(extracted)


_EMBED_IMAGE_MIME = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
}


def _media_rel_path(raw: str) -> str:
    """Normalise a related_media entry (wikilink or path) to a vault-relative path."""
    text = (raw or "").strip()
    if text.startswith("[[") and text.endswith("]]"):
        text = text[2:-2]
    if "|" in text:
        text = text.split("|", 1)[0]
    if "#" in text:
        text = text.split("#", 1)[0]
    text = text.strip().replace("\\", "/").lstrip("/")
    parts = [p for p in text.split("/") if p]
    if not parts:
        return ""
    return "/".join(parts)


def load_embedded_images(
    settings: Settings, media_links: list[str]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Read linked 03_Media photos as base64 data URIs, enforcing size caps.

    Only files inside the vault's 03_Media/ folder are read (no network), only
    JPEG/PNG/WebP/GIF/BMP are embedded, per-image and total raw-byte caps apply,
    and every skipped link is reported with a reason instead of failing.
    """
    vault = settings.vault.resolve()
    media_root = (vault / MEDIA_DIR).resolve()
    max_image = settings.report_embed_max_image_bytes
    max_total = settings.report_embed_max_total_bytes
    max_image_mb = max_image / (1024 * 1024)
    max_total_mb = max_total / (1024 * 1024)

    embedded: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    seen: set[Path] = set()
    total = 0

    for raw in media_links:
        rel = _media_rel_path(str(raw))
        if not rel:
            skipped.append({"filename": str(raw), "reason": "missing media link"})
            continue
        target = (vault / rel).resolve()
        if media_root not in target.parents:
            skipped.append({"filename": target.name, "reason": "outside 03_Media/"})
            continue
        if target in seen:
            continue
        seen.add(target)
        if not target.is_file():
            skipped.append({"filename": target.name, "reason": "file not found"})
            continue
        suffix = target.suffix.lower()
        mime = _EMBED_IMAGE_MIME.get(suffix)
        if mime is None:
            skipped.append(
                {
                    "filename": target.name,
                    "reason": (
                        f"format {suffix or '?'} is not embedded "
                        "(JPEG, PNG, WebP, GIF, BMP only)"
                    ),
                }
            )
            continue
        try:
            size = target.stat().st_size
        except OSError:
            skipped.append({"filename": target.name, "reason": "could not be read"})
            continue
        if size > max_image:
            skipped.append(
                {
                    "filename": target.name,
                    "reason": f"larger than the {max_image_mb:g} MB per-image cap",
                }
            )
            continue
        if total + size > max_total:
            skipped.append(
                {
                    "filename": target.name,
                    "reason": f"total embedded size cap of {max_total_mb:g} MB reached",
                }
            )
            continue
        try:
            data = target.read_bytes()
        except OSError:
            skipped.append({"filename": target.name, "reason": "could not be read"})
            continue
        if len(data) > max_image:
            skipped.append(
                {
                    "filename": target.name,
                    "reason": f"larger than the {max_image_mb:g} MB per-image cap",
                }
            )
            continue
        if total + len(data) > max_total:
            skipped.append(
                {
                    "filename": target.name,
                    "reason": f"total embedded size cap of {max_total_mb:g} MB reached",
                }
            )
            continue
        total += len(data)
        encoded = base64.b64encode(data).decode("ascii")
        try:
            media_path = str(target.relative_to(vault)).replace("\\", "/")
        except ValueError:
            media_path = rel
        embedded.append(
            {
                "filename": target.name,
                "media_path": media_path,
                "mime": mime,
                "bytes": len(data),
                "data_uri": f"data:{mime};base64,{encoded}",
            }
        )
    return embedded, skipped


def _embedded_photos_html(
    embedded_images: list[dict[str, Any]], skipped_images: list[dict[str, Any]]
) -> str:
    if not embedded_images and not skipped_images:
        return ""
    parts = ['<section class="embedded-photos">', "<h2>Embedded photos</h2>"]
    if embedded_images:
        n = len(embedded_images)
        parts.append(
            f"<p>{n} photo{'s' if n != 1 else ''} from symptoms since the last visit "
            f"{'are' if n != 1 else 'is'} embedded below (base64 data URIs; no network needed).</p>"
        )
    for image in embedded_images:
        filename = html_lib.escape(str(image.get("filename") or "Vault photo"))
        parts.append(
            '<figure class="embedded-photo">'
            f'<img src="{image["data_uri"]}" alt="{filename}">'
            f"<figcaption>{filename}</figcaption>"
            "</figure>"
        )
    if skipped_images:
        parts.append('<p class="embedded-skipped">Not embedded:</p>')
        parts.append("<ul>")
        for item in skipped_images:
            filename = html_lib.escape(str(item.get("filename") or "photo"))
            reason = html_lib.escape(str(item.get("reason") or "skipped"))
            parts.append(f"<li>{filename} — {reason}</li>")
        parts.append("</ul>")
    parts.append("</section>")
    return "\n".join(parts)


def build_offline_html(
    markdown_text: str,
    title: str,
    embedded_images: list[dict[str, Any]] | None = None,
    skipped_images: list[dict[str, Any]] | None = None,
) -> str:
    """Return one self-contained HTML document for offline exam-room reading.

    Inline CSS only, no scripts, no external URLs; embedded photos are base64
    data URIs, the scripts live in a <details> block, and a CSP meta tag allows
    only inline styles and data: images (no network fetch).
    """
    main_md, scripts_md = _split_scripts_section(markdown_text)
    body_html = markdown_to_html(main_md)
    photos_html = _embedded_photos_html(embedded_images or [], skipped_images or [])
    scripts_html = markdown_to_html(scripts_md) if scripts_md else ""
    scripts_block = ""
    if scripts_html:
        scripts_block = (
            '<details class="scripts"><summary>Advocacy &amp; Charting Scripts</summary>'
            f"{scripts_html}</details>"
        )
    return (
        "<!doctype html>\n"
        '<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<meta http-equiv="Content-Security-Policy" content="{_OFFLINE_HTML_CSP}">'
        f"<title>{html_lib.escape(title)}</title>"
        f"<style>{_OFFLINE_HTML_CSS}</style></head>\n"
        f"<body>\n{body_html}\n{photos_html}\n{scripts_block}\n</body></html>\n"
    )


def _write_html(
    markdown_text: str,
    html_path: Path,
    title: str,
    embedded_images: list[dict[str, Any]] | None = None,
    skipped_images: list[dict[str, Any]] | None = None,
) -> tuple[Path | None, str | None]:
    try:
        html_path.write_text(
            build_offline_html(markdown_text, title, embedded_images, skipped_images),
            encoding="utf-8",
        )
        return html_path, None
    except OSError as exc:
        return None, f"Offline HTML could not be written: {exc}"


def generate_report(
    settings: Settings,
    provider_id: str,
    *,
    llm: Any | None = None,
    embed_images: bool = True,
) -> dict[str, Any]:
    vault = settings.vault
    found = find_provider(vault, provider_id)
    if found is None:
        raise LookupError(f"Provider not found: {provider_id}")
    path, meta = found
    provider_name = str(meta.get("name") or path.stem)

    data = gather_report_data(settings, {**meta, "id": str(meta.get("id") or path.stem)})
    markdown_text = build_markdown(data, llm=llm)
    embedded_images: list[dict[str, Any]] = []
    skipped_images: list[dict[str, Any]] = []
    if embed_images:
        embedded_images, skipped_images = load_embedded_images(settings, data["media"])

    reports_dir = vault / REPORTS_DIR
    reports_dir.mkdir(parents=True, exist_ok=True)
    slug = slugify(provider_name)[:48]
    md_path = unique_path(reports_dir / f"{now():%Y-%m-%d}-{slug}-update.md")
    frontmatter = {
        "type": "report",
        "title": TITLE,
        "provider": provider_name,
        "provider_id": str(meta.get("id") or path.stem),
        "generated": now(),
        "last_visit": _iso(meta.get("last_visit")),
        "symptom_count": len(data["symptoms"]),
        "severity_trend": data["severity_trend"]["direction"],
        "disclaimer": DISCLAIMER,
        "status": "ready",
        "embedded_images": len(embedded_images),
        "embedded_skipped": len(skipped_images),
    }
    write_note(md_path, frontmatter, markdown_text)

    pdf_path, pdf_warning = _write_pdf(
        markdown_text, md_path.with_suffix(".pdf"), TITLE, embedded_images, skipped_images
    )
    html_path, html_warning = _write_html(
        markdown_text, md_path.with_suffix(".html"), TITLE, embedded_images, skipped_images
    )
    warning = "; ".join(w for w in (pdf_warning, html_warning) if w) or None

    return {
        "provider": {"id": frontmatter["provider_id"], "name": provider_name},
        "markdown_path": _rel(vault, md_path),
        "pdf_path": _rel(vault, pdf_path) if pdf_path else None,
        "html_path": _rel(vault, html_path) if html_path else None,
        "warning": warning,
        "embedded_images": len(embedded_images),
        "skipped_images": skipped_images,
        "symptom_count": len(data["symptoms"]),
        "generated": frontmatter["generated"].isoformat(),
        "title": TITLE,
        "disclaimer": DISCLAIMER,
    }


def list_reports(vault: Path) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for path, meta, _body in iter_notes(vault, REPORTS_DIR):
        if meta.get("type") not in (None, "report"):
            continue
        out.append(
            {
                "markdown_path": _rel(vault, path),
                "pdf_path": _rel(vault, path.with_suffix(".pdf")) if path.with_suffix(".pdf").exists() else None,
                "html_path": _rel(vault, path.with_suffix(".html")) if path.with_suffix(".html").exists() else None,
                "provider": str(meta.get("provider") or ""),
                "provider_id": str(meta.get("provider_id") or ""),
                "generated": _iso(meta.get("generated")),
                "symptom_count": meta.get("symptom_count"),
                "embedded_images": meta.get("embedded_images") or 0,
                "embedded_skipped": meta.get("embedded_skipped") or 0,
                "title": str(meta.get("title") or TITLE),
                "disclaimer": str(meta.get("disclaimer") or DISCLAIMER),
            }
        )
    out.sort(key=lambda r: r.get("generated") or "", reverse=True)
    return out
