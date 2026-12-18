"""Ingest pipeline: text/voice/photo/research -> structured Obsidian notes.

Research ingest is the one deliberate outbound exception to local-only
inference: saving a URL attempts one bounded fetch of that URL (title /
meta description / short excerpt) so the note is useful offline. The fetch
is SSRF-guarded (http/https only, public addresses only — see
``assert_public_http_url``), capped in time and size, and can be disabled
with ``HEALTHVAULT_RESEARCH_FETCH=0``. Inference itself stays local.
"""
from __future__ import annotations

import datetime as dt
import ipaddress
import logging
import os
import re
import shutil
import socket
import threading
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable
from urllib import error as urlerror
from urllib import request as urlrequest
from urllib.parse import urlparse

from ..config import Settings
from . import terminology, vault as v
from .llm import OllamaClient, LLMUnavailable
from .vector_store import VectorStore
from .whisper_svc import transcribe

AUDIO_EXTS = {".m4a", ".mp3", ".wav", ".webm", ".ogg", ".flac", ".mp4", ".aac"}
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".heic", ".webp", ".bmp", ".tiff"}
TEXT_EXTS = {".md", ".txt"}

log = logging.getLogger(__name__)

RESEARCH_FETCH_TIMEOUT = 8.0
RESEARCH_FETCH_MAX_BYTES = 512 * 1024
RESEARCH_EXCERPT_CHARS = 1200
GRAPH_REBUILD_DELAY = 5.0


def _env_disabled(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"0", "false", "no", "off"}


# --------------------------------------------------------------------------
# Research fetch (bounded, SSRF-guarded, stdlib only)
# --------------------------------------------------------------------------


class ResearchFetchError(RuntimeError):
    """A research URL could not be fetched (note is still created)."""


_BLOCKED_HOST_SUFFIXES = (
    ".localhost",
    ".local",
    ".internal",
    ".lan",
    ".home",
    ".home.arpa",
    ".ts.net",  # tailnet names resolve inside the tailnet
    ".onion",
)


def _ip_is_public(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    # is_global is False for loopback/private/link-local/CGNAT (100.64/10,
    # i.e. Tailscale)/multicast/reserved/unspecified — exactly the ranges a
    # saved URL must never make the Hub connect to.
    return bool(ip.is_global)


def assert_public_http_url(url: str, *, resolver: Callable | None = None) -> str:
    """Validate a research URL is http/https to a public host; return it.

    Blocks literal private/loopback/link-local/CGNAT IPs, localhost and
    intranet/tailnet hostnames, URLs with embedded credentials, and any
    hostname that resolves (via ``resolver``, default ``socket.getaddrinfo``)
    to a non-public address. Residual risk: DNS is re-resolved by urllib at
    connect time, so a hostile resolver could rebind between check and
    connect (TOCTOU); redirect targets are re-validated, which closes the
    common redirect-to-LAN path. Raises ResearchFetchError on any problem.
    """
    parsed = urlparse((url or "").strip())
    if parsed.scheme not in {"http", "https"}:
        raise ResearchFetchError(f"only http/https URLs are fetched: {parsed.scheme or 'no scheme'}")
    if parsed.username or parsed.password:
        raise ResearchFetchError("URLs with embedded credentials are not fetched")
    host = (parsed.hostname or "").strip().strip("[]").lower().rstrip(".")
    if not host:
        raise ResearchFetchError("URL has no host")
    if host == "localhost" or host.endswith(_BLOCKED_HOST_SUFFIXES):
        raise ResearchFetchError(f"refusing to fetch local/tailnet host: {host}")
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        if not _ip_is_public(literal):
            raise ResearchFetchError(f"refusing to fetch non-public address: {host}")
        return url
    if "." not in host:
        raise ResearchFetchError(f"refusing to fetch intranet hostname: {host}")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        if resolver is not None:
            infos = resolver(host, port, proto=socket.IPPROTO_TCP)
        else:
            # getaddrinfo has no timeout of its own; bound it so a hung
            # resolver cannot defeat the fetch timeout.
            result: dict[str, Any] = {}

            def _resolve() -> None:
                try:
                    result["infos"] = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
                except Exception as exc:  # noqa: BLE001 - re-raised below
                    result["error"] = exc

            thread = threading.Thread(target=_resolve, daemon=True)
            thread.start()
            thread.join(timeout=3.0)
            if thread.is_alive():
                raise ResearchFetchError(f"DNS resolution timed out for {host}")
            if "error" in result:
                raise result["error"]
            infos = result.get("infos")
    except ResearchFetchError:
        raise
    except Exception as exc:
        raise ResearchFetchError(f"DNS resolution failed for {host}: {exc}") from exc
    if not infos:
        raise ResearchFetchError(f"DNS resolution returned nothing for {host}")
    for info in infos:
        sockaddr = info[4]
        try:
            ip = ipaddress.ip_address(str(sockaddr[0]))
        except ValueError as exc:
            raise ResearchFetchError(f"unparseable resolved address for {host}") from exc
        if not _ip_is_public(ip):
            raise ResearchFetchError(f"{host} resolves to non-public address {ip}; refusing to fetch")
    return url


class _SafeRedirectHandler(urlrequest.HTTPRedirectHandler):
    """Re-validate every redirect target (redirect-to-LAN is classic SSRF)."""

    def __init__(self, resolver: Callable | None = None):
        super().__init__()
        self._resolver = resolver

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D102
        assert_public_http_url(newurl, resolver=self._resolver)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class _ExcerptParser(HTMLParser):
    _SKIP = {"script", "style", "noscript", "svg", "nav", "header", "footer", "aside", "form"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self.description = ""
        self.text_parts: list[str] = []
        self._in_title = False
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag == "title":
            self._in_title = True
        elif tag in self._SKIP:
            self._skip_depth += 1
        elif tag == "meta" and not self.description:
            attr = {k.lower(): (val or "") for k, val in attrs}
            if attr.get("name", "").lower() == "description" or attr.get("property", "").lower() == "og:description":
                self.description = attr.get("content", "").strip()

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag == "title":
            self._in_title = False
        elif tag in self._SKIP and self._skip_depth:
            self._skip_depth -= 1

    def handle_data(self, data):
        if self._in_title:
            self.title_parts.append(data)
        elif not self._skip_depth and data.strip():
            self.text_parts.append(data.strip())


def _collapse(text: str, limit: int) -> str:
    return re.sub(r"\s+", " ", text or "").strip()[:limit].strip()


def parse_html_excerpt(html: str) -> dict[str, str]:
    """Extract {title, description, excerpt} from HTML with stdlib only."""
    parser = _ExcerptParser()
    try:
        parser.feed(html or "")
    except Exception:
        pass
    excerpt = _collapse(" ".join(parser.text_parts), RESEARCH_EXCERPT_CHARS)
    return {
        "title": _collapse(" ".join(parser.title_parts), 300),
        "description": _collapse(parser.description, 500),
        "excerpt": excerpt,
    }


def fetch_research_url(
    url: str,
    *,
    timeout: float = RESEARCH_FETCH_TIMEOUT,
    max_bytes: int = RESEARCH_FETCH_MAX_BYTES,
    resolver: Callable | None = None,
    opener: Any | None = None,
) -> dict[str, str]:
    """Fetch one public URL (bounded) and return title/description/excerpt.

    Injectable for tests via ``ingest_research(..., fetcher=...)``; the
    ``resolver``/``opener`` seams exist for unit tests of the SSRF guard.
    """
    assert_public_http_url(url, resolver=resolver)
    req = urlrequest.Request(
        url,
        headers={
            "User-Agent": "HealthVault/1.0 (personal research capture)",
            "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9",
        },
    )
    open_fn = opener.open if opener is not None else urlrequest.build_opener(_SafeRedirectHandler(resolver)).open
    try:
        with open_fn(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200) or 200
            if not 200 <= int(status) < 300:
                raise ResearchFetchError(f"HTTP {status}")
            headers = getattr(resp, "headers", {}) or {}
            content_type = ""
            try:
                content_type = str(headers.get("Content-Type") or "")
            except Exception:
                content_type = ""
            mime = content_type.split(";", 1)[0].strip().lower()
            if mime and mime not in {"text/html", "application/xhtml+xml", "text/plain"}:
                raise ResearchFetchError(f"unsupported content type: {mime}")
            raw = resp.read(max_bytes + 1)[:max_bytes]
            final_url = str(getattr(resp, "url", url) or url)
    except ResearchFetchError:
        raise
    except (urlerror.URLError, TimeoutError, OSError, ValueError) as exc:
        raise ResearchFetchError(str(exc)[:200]) from exc
    charset = "utf-8"
    m = re.search(r"charset=([\w.-]+)", content_type, re.I)
    if m:
        charset = m.group(1)
    try:
        text = raw.decode(charset, errors="replace")
    except (LookupError, ValueError):
        text = raw.decode("utf-8", errors="replace")
    if mime == "text/plain":
        result = {"title": "", "description": "", "excerpt": _collapse(text, RESEARCH_EXCERPT_CHARS)}
    else:
        result = parse_html_excerpt(text)
    result["final_url"] = final_url
    return result


def _normalize_fetch_result(result: Any) -> dict[str, str]:
    if isinstance(result, dict):
        return {
            "title": _collapse(str(result.get("title") or ""), 300),
            "description": _collapse(str(result.get("description") or ""), 500),
            "excerpt": _collapse(str(result.get("excerpt") or ""), RESEARCH_EXCERPT_CHARS),
            "final_url": str(result.get("final_url") or ""),
        }
    if isinstance(result, (bytes, bytearray)):
        return {**parse_html_excerpt(bytes(result).decode("utf-8", errors="replace")), "final_url": ""}
    if isinstance(result, str):
        return {**parse_html_excerpt(result), "final_url": ""}
    raise ResearchFetchError(f"fetcher returned unsupported type: {type(result).__name__}")


# --------------------------------------------------------------------------
# Deterministic related_meds / related_research for symptom notes
# --------------------------------------------------------------------------


def _note_link(vault: Path, path: Path) -> str:
    rel = str(Path(path).relative_to(Path(vault))).replace("\\", "/").removesuffix(".md")
    return v.wikilink(rel)


def compute_related(
    settings: Settings,
    clinical: dict,
    *,
    when: dt.datetime | None = None,
) -> tuple[list[str], list[str]]:
    """Best-effort deterministic links for a new symptom note.

    related_meds: medication notes with a changelog/start/stop event in the
    72h *before* the symptom (after-only, matching the graph temporal edge:
    a symptom logged before a change cannot have followed it).
    related_research: research notes sharing an allowlisted clinical term
    (canonical term or alias) or a tag/body-system with the symptom.
    Any vault read failure yields empty lists — ingest never breaks on this.
    """
    when = when or v.now()
    related_meds: list[tuple[dt.datetime, str]] = []
    try:
        for path, meta, _body in v.iter_notes(settings.vault, v.MEDS_DIR):
            events: list[dt.datetime] = []
            for entry in meta.get("changelog") or []:
                if isinstance(entry, dict):
                    parsed = v.parse_datetime(entry.get("date"))
                    if parsed:
                        events.append(parsed)
            for key in ("started", "stopped", "discontinued", "ended", "stop_date", "start_date"):
                parsed = v.parse_datetime(meta.get(key))
                if parsed:
                    events.append(parsed)
            recent = [e for e in events if dt.timedelta(0) <= when - e <= dt.timedelta(hours=72)]
            if recent:
                related_meds.append((max(recent), _note_link(settings.vault, path)))
    except Exception:
        log.exception("related_meds computation failed; continuing without links")
        related_meds = []
    med_links = [link for _when, link in sorted(related_meds, reverse=True)][:10]

    research_links: list[str] = []
    try:
        symptom_terms = {
            str(t.get("term")).strip()
            for t in clinical.get("clinical_terms") or []
            if isinstance(t, dict) and t.get("term")
        }
        # Phrases that count as sharing a term: canonical terms + aliases.
        phrases: set[str] = set()
        for alias_norm, (canonical, _hint) in terminology.canonical_allowlist().items():
            if canonical in symptom_terms:
                phrases.add(alias_norm)
        symptom_tags = {
            re.sub(r"[^a-z0-9]+", "-", str(s).lower()).strip("-")
            for s in (clinical.get("body_systems") or [])
        } | {v.slugify(t) for t in symptom_terms}
        scored: list[tuple[int, str, str]] = []
        for path, meta, body in v.iter_notes(settings.vault, v.RESEARCH_DIR):
            haystack = " " + re.sub(
                r"\s+",
                " ",
                re.sub(
                    r"[^a-z0-9 /-]",
                    " ",
                    " ".join(
                        str(meta.get(k) or "") for k in ("title", "summary", "excerpt")
                    ).lower()
                    + " "
                    + (body or "").lower(),
                ),
            ).strip() + " "
            score = sum(1 for p in phrases if p and f" {p} " in haystack)
            tags = meta.get("tags") or []
            if isinstance(tags, str):
                tags = [tags]
            tag_set = {
                re.sub(r"[^a-z0-9]+", "-", str(t).lower()).strip("-")
                for t in tags
                if isinstance(t, (str, int, float))
            }
            score += len(symptom_tags & tag_set)
            if score:
                scored.append((score, str(meta.get("title") or path.stem), _note_link(settings.vault, path)))
        scored.sort(key=lambda item: (-item[0], item[1].lower()))
        research_links = [link for _score, _title, link in scored][:10]
    except Exception:
        log.exception("related_research computation failed; continuing without links")
        research_links = []
    return med_links, research_links


# --------------------------------------------------------------------------
# Debounced graph rebuild after ingest
# --------------------------------------------------------------------------

_graph_lock = threading.Lock()
_graph_timer: threading.Timer | None = None
_graph_pending: tuple[Settings, Callable[[Settings], Any] | None] | None = None


def _default_graph_rebuild(settings: Settings) -> Any:
    from .graph_store import rebuild_graph

    client = _client_or_none(settings, None)
    llm = client if _available(client) else None
    try:
        return rebuild_graph(settings, llm=llm, vector_store=VectorStore(settings.lancedb))
    finally:
        if client is not None and hasattr(client, "close"):
            try:
                client.close()
            except Exception:
                pass


def _run_pending_graph_rebuild() -> None:
    global _graph_timer, _graph_pending
    with _graph_lock:
        pending, _graph_pending, _graph_timer = _graph_pending, None, None
    if pending is None:
        return
    settings, rebuild_fn = pending
    try:
        (rebuild_fn or _default_graph_rebuild)(settings)
    except Exception:
        log.exception("debounced graph rebuild failed (ingest already succeeded)")


def schedule_graph_rebuild(
    settings: Settings,
    *,
    delay: float = GRAPH_REBUILD_DELAY,
    rebuild_fn: Callable[[Settings], Any] | None = None,
) -> bool:
    """Schedule a coalesced graph rebuild ``delay``s after the last ingest.

    Repeated ingests reset the timer, so a burst produces one rebuild.
    Disable with ``HEALTHVAULT_GRAPH_AUTOREBUILD=0``. Failures are logged,
    never fatal to ingest. Note: semantic edges are regenerated only when
    Ollama is reachable at rebuild time (graph_store behaviour); explicit
    and temporal edges always refresh.
    """
    global _graph_timer, _graph_pending
    if _env_disabled("HEALTHVAULT_GRAPH_AUTOREBUILD"):
        return False
    with _graph_lock:
        _graph_pending = (settings, rebuild_fn)
        if _graph_timer is not None:
            _graph_timer.cancel()
        _graph_timer = threading.Timer(delay, _run_pending_graph_rebuild)
        _graph_timer.daemon = True
        timer = _graph_timer
    # Start outside the lock: the callback acquires it, and a synchronous
    # Timer (tests) would otherwise deadlock.
    timer.start()
    return True


def cancel_pending_graph_rebuild() -> None:
    """Cancel any pending debounced rebuild (tests / shutdown)."""
    global _graph_timer, _graph_pending
    with _graph_lock:
        if _graph_timer is not None:
            _graph_timer.cancel()
        _graph_timer, _graph_pending = None, None


def _rel(vault: Path, path: Path) -> str:
    return str(Path(path).relative_to(Path(vault))).replace("\\", "/")


def _client_or_none(settings: Settings, llm: Any | None) -> Any | None:
    if llm is not None:
        return llm
    try:
        return OllamaClient(settings)
    except Exception:
        return None


def _available(client: Any | None) -> bool:
    try:
        return client is not None and client.available()
    except Exception:
        return False


def _terms_text(terms: Any) -> str:
    if not isinstance(terms, list):
        return ""
    return " ".join(str(t.get("term") or "") for t in terms if isinstance(t, dict) and t.get("term"))


def _index_note(settings: Settings, note_id: str, text: str, client: Any | None, meta: dict | None = None) -> None:
    """Best-effort vector indexing; never breaks ingest."""
    if not text.strip() or not _available(client):
        return
    try:
        store = VectorStore(settings.lancedb)
        vector = client.embed_one(text[:1200])
        store.add([{"id": note_id, "text": text[:1200], "vector": vector, "meta": meta or {}}])
    except Exception:
        pass


def _extract(settings: Settings, raw: str, client: Any | None) -> dict:
    # Merge any extra allowlist rows from the vault's clinical_terms.md.
    extra = terminology.load_term_allowlist(settings.vault / v.SYSTEM_DIR / "clinical_terms.md")
    return terminology.extract_clinical_terms(
        raw, llm=client if _available(client) else None, extra_terms=extra
    )


def _copy_to_media(settings: Settings, source: Path, prefix: str = "") -> tuple[Path, str]:
    month_dir = v.media_month_dir(settings.vault)
    base = f"{prefix}{v.now().strftime('%Y-%m-%d-%H%M')}-{v.slugify(source.stem, 40)}{source.suffix.lower()}"
    dest = v.unique_path(month_dir / base)
    shutil.copy2(source, dest)
    return dest, _rel(settings.vault, dest)


def ingest_text(settings: Settings, text: str, *, llm: Any | None = None) -> dict[str, Any]:
    raw = (text or "").strip()
    if not raw:
        raise ValueError("text is required")
    client = _client_or_none(settings, llm)
    clinical = _extract(settings, raw, client)
    related_meds, related_research = compute_related(settings, clinical)
    path, meta = v.write_symptom(
        settings.vault, raw, clinical, source="text",
        related_meds=related_meds, related_research=related_research,
    )
    _index_note(
        settings,
        meta["id"],
        f"{raw} {_terms_text(meta.get('clinical_terms'))}",
        client,
        {"type": "symptom"},
    )
    schedule_graph_rebuild(settings)
    return {
        "kind": "text",
        "id": meta["id"],
        "note": path.name,
        "path": _rel(settings.vault, path),
        "severity": meta.get("severity"),
        "clinical_terms": meta.get("clinical_terms"),
        "summary": clinical.get("summary"),
        "clinical_source": clinical.get("source"),
        "dropped_terms": clinical.get("dropped_terms") or [],
        "related_meds": meta.get("related_meds") or [],
        "related_research": meta.get("related_research") or [],
        "disclaimer": terminology.DISCLAIMER,
    }


def ingest_voice(
    settings: Settings,
    audio_path: Path | str,
    *,
    note: str = "",
    llm: Any | None = None,
) -> dict[str, Any]:
    source = Path(audio_path)
    if not source.exists():
        raise FileNotFoundError(f"Audio file not found: {source}")
    transcript = transcribe(source, settings)
    raw = transcript + (f"\n\nPatient note: {note.strip()}" if (note or "").strip() else "")
    client = _client_or_none(settings, llm)
    clinical = _extract(settings, raw, client)

    media_path, media_rel = _copy_to_media(settings, source, prefix="voice-")
    body = (
        f"## Transcript\n\n{transcript}\n\n"
        + (f"## Patient note\n\n{note.strip()}\n\n" if (note or "").strip() else "")
        + f"## Audio\n\n[[{media_rel}]]\n\n"
        + f"> {terminology.DISCLAIMER}\n"
    )
    related_meds, related_research = compute_related(settings, clinical)
    path, meta = v.write_symptom(
        settings.vault,
        raw,
        clinical,
        related_meds=related_meds,
        related_research=related_research,
        related_media=[v.wikilink(media_rel)],
        source="voice",
        body=body,
    )
    _index_note(
        settings,
        meta["id"],
        f"{raw} {_terms_text(meta.get('clinical_terms'))}",
        client,
        {"type": "symptom"},
    )
    schedule_graph_rebuild(settings)
    return {
        "kind": "voice",
        "id": meta["id"],
        "note": path.name,
        "path": _rel(settings.vault, path),
        "media": media_rel,
        "trigger_media_file": media_path.name,
        "transcript": transcript,
        "severity": meta.get("severity"),
        "clinical_terms": meta.get("clinical_terms"),
        "summary": clinical.get("summary"),
        "clinical_source": clinical.get("source"),
        "dropped_terms": clinical.get("dropped_terms") or [],
        "related_meds": meta.get("related_meds") or [],
        "related_research": meta.get("related_research") or [],
        "disclaimer": terminology.DISCLAIMER,
    }


def ingest_photo(
    settings: Settings,
    image_path: Path | str,
    *,
    note: str = "",
    llm: Any | None = None,
) -> dict[str, Any]:
    source = Path(image_path)
    if not source.exists():
        raise FileNotFoundError(f"Photo not found: {source}")
    client = _client_or_none(settings, llm)

    media_path, media_rel = _copy_to_media(settings, source, prefix="photo-")
    description = ""
    if _available(client):
        try:
            from .llm import UNTRUSTED_DATA_INSTRUCTION, load_prompt, wrap_untrusted

            prompt = load_prompt("vision_describe").format(filename=media_path.name)
            if (note or "").strip():
                prompt += (
                    "\n\n" + UNTRUSTED_DATA_INSTRUCTION
                    + "\nPatient note context: "
                    + wrap_untrusted(note.strip(), "patient_note")
                )
            description = client.describe_image(media_path, prompt=prompt).strip()
        except (LLMUnavailable, Exception):
            description = ""
    if not description:
        description = (note or "").strip() or f"Photo saved: {source.name}"

    raw = description + (f"\n\nPatient note: {note.strip()}" if (note or "").strip() else "")
    clinical = _extract(settings, raw, client)

    body = (
        f"![[{media_rel}]]\n\n"
        f"## Visual description\n\n{description}\n\n"
        + (f"## Patient note\n\n{note.strip()}\n\n" if (note or "").strip() else "")
        + f"> {terminology.DISCLAIMER}\n"
    )
    related_meds, related_research = compute_related(settings, clinical)
    path, meta = v.write_symptom(
        settings.vault,
        raw,
        clinical,
        related_meds=related_meds,
        related_research=related_research,
        related_media=[v.wikilink(media_rel)],
        source="photo",
        body=body,
    )
    _index_note(
        settings,
        meta["id"],
        f"{raw} {_terms_text(meta.get('clinical_terms'))}",
        client,
        {"type": "symptom"},
    )
    schedule_graph_rebuild(settings)
    return {
        "kind": "photo",
        "id": meta["id"],
        "note": path.name,
        "path": _rel(settings.vault, path),
        "media": media_rel,
        "trigger_media_file": media_path.name,
        "description": description,
        "severity": meta.get("severity"),
        "clinical_terms": meta.get("clinical_terms"),
        "summary": clinical.get("summary"),
        "clinical_source": clinical.get("source"),
        "dropped_terms": clinical.get("dropped_terms") or [],
        "related_meds": meta.get("related_meds") or [],
        "related_research": meta.get("related_research") or [],
        "disclaimer": terminology.DISCLAIMER,
    }


def _sanitize_excerpt_for_body(excerpt: str) -> str:
    # Fetched text is untrusted Markdown: neutralise wikilinks/code fences so
    # a page cannot inject graph links or break the note structure.
    return excerpt.replace("[[", "[ [").replace("]]", "] ]").replace("```", "` ` `")


def ingest_research(
    settings: Settings,
    urls: list[str] | None = None,
    *,
    sources: list[dict[str, Any]] | None = None,
    source: str = "manual",
    llm: Any | None = None,
    fetcher: Callable[[str], Any] | None = None,
    fetch: bool = True,
) -> dict[str, Any]:
    """Save research URLs, attempting one bounded SSRF-guarded fetch each.

    On success the note gains the page title (if none supplied), meta
    description as summary, and a short text excerpt (frontmatter
    ``excerpt`` + body section, ``fetch_status: fetched``). Offline /
    blocked / non-HTML: the note is still created from URL/title with
    ``fetch_status: fetch_failed`` and a short ``fetch_error``. Set
    ``fetch=False`` or ``HEALTHVAULT_RESEARCH_FETCH=0`` to never fetch
    (``fetch_status: skipped``). Duplicates are skipped without fetching.
    ``fetcher`` is injectable for tests.
    """
    client = _client_or_none(settings, llm)
    entries: list[dict[str, Any]] = []
    if sources:
        entries.extend(sources)
    for url in urls or []:
        entries.append({"url": url})

    fetch_enabled = fetch and not _env_disabled("HEALTHVAULT_RESEARCH_FETCH")
    try:
        existing_urls = {
            str(meta.get("url", "")).strip()
            for _path, meta, _body in v.iter_notes(settings.vault, v.RESEARCH_DIR)
        }
    except Exception:
        existing_urls = set()

    # Prefetch new URLs concurrently (bounded) so a daemon batch of slow
    # sites cannot serialise into minutes; note creation stays in order.
    prefetched: dict[str, tuple[dict[str, str], str, str]] = {}
    if fetch_enabled:
        to_fetch = []
        seen_fetch: set[str] = set()
        for entry in entries:
            candidate = str(entry.get("url") or "").strip()
            if candidate and candidate not in existing_urls and candidate not in seen_fetch:
                seen_fetch.add(candidate)
                to_fetch.append(candidate)

        def _fetch_one(candidate: str) -> tuple[dict[str, str], str, str]:
            try:
                return (
                    _normalize_fetch_result((fetcher or fetch_research_url)(candidate)),
                    "fetched",
                    "",
                )
            except Exception as exc:  # offline/blocked/parse: note still created
                error = f"{type(exc).__name__}: {exc}"[:200]
                log.info("research fetch failed for %s: %s", candidate, error)
                return (
                    {"title": "", "description": "", "excerpt": "", "final_url": ""},
                    "fetch_failed",
                    error,
                )

        if to_fetch:
            with ThreadPoolExecutor(max_workers=min(8, len(to_fetch))) as pool:
                for candidate, outcome in zip(to_fetch, pool.map(_fetch_one, to_fetch)):
                    prefetched[candidate] = outcome

    created: list[dict[str, Any]] = []
    skipped: list[str] = []
    for entry in entries:
        url = str(entry.get("url") or "").strip()
        if not url:
            continue
        if url in existing_urls:
            skipped.append(url)
            continue
        fetched, fetch_status, fetch_error = prefetched.get(
            url,
            ({"title": "", "description": "", "excerpt": "", "final_url": ""}, "skipped", ""),
        )
        supplied_title = str(entry.get("title") or "").strip()
        title = supplied_title if supplied_title and supplied_title != url else (fetched["title"] or supplied_title or url)
        summary = fetched["description"] or fetched["excerpt"][:280]
        path, meta, was_created = v.write_research_note(
            settings.vault, url, title=title, source=source, summary=summary
        )
        if not was_created:
            skipped.append(url)
            existing_urls.add(url)
            continue
        existing_urls.add(url)
        updates: dict[str, Any] = {
            "fetch_status": fetch_status,
            "excerpt": fetched["excerpt"],
        }
        if fetch_status == "fetched":
            updates["fetched_at"] = v.now()
            if fetched["final_url"] and fetched["final_url"] != url:
                updates["final_url"] = fetched["final_url"]
        if fetch_error:
            updates["fetch_error"] = fetch_error
        _meta, body = v.read_note(path)
        if fetched["excerpt"]:
            body = (
                body.rstrip()
                + "\n\n## Excerpt (fetched from source)\n\n"
                + _sanitize_excerpt_for_body(fetched["excerpt"])
                + "\n"
            )
        elif fetch_status == "fetch_failed":
            body = (
                body.rstrip()
                + "\n\n_(Page could not be fetched when saved — offline, blocked, or "
                "non-HTML. The URL above is the record; re-save it later to retry.)_\n"
            )
        v.update_note(path, updates, body=body)
        meta.update(updates)
        _index_note(
            settings,
            meta["id"],
            f"{meta.get('title')} {url} {fetched['excerpt']}",
            client,
            {"type": "research"},
        )
        created.append(
            {
                "id": meta["id"],
                "url": url,
                "title": meta.get("title"),
                "path": _rel(settings.vault, path),
                "fetch_status": fetch_status,
                "excerpt": fetched["excerpt"],
            }
        )
    if created:
        schedule_graph_rebuild(settings)
    return {"kind": "research", "created": created, "skipped": skipped}


def process_inbox_file(
    settings: Settings, file_path: Path | str, *, llm: Any | None = None
) -> dict[str, Any]:
    """Process one 00_Inbox file, then archive the original under 00_Inbox/_processed/."""
    path = Path(file_path)
    if not path.exists() or not path.is_file():
        raise FileNotFoundError(f"Inbox file not found: {path}")
    suffix = path.suffix.lower()

    if suffix in IMAGE_EXTS:
        result = ingest_photo(settings, path, llm=llm)
    elif suffix in AUDIO_EXTS:
        result = ingest_voice(settings, path, llm=llm)
    elif suffix in TEXT_EXTS:
        text = path.read_text(encoding="utf-8", errors="replace")
        result = ingest_text(settings, text, llm=llm)
    else:
        raise ValueError(f"Unsupported inbox file type: {path.suffix}")

    processed = settings.vault / v.INBOX_DIR / "_processed"
    processed.mkdir(parents=True, exist_ok=True)
    try:
        shutil.move(str(path), str(v.unique_path(processed / path.name)))
    except Exception:
        pass
    return result
