"""Optional read-only CalDAV fetch for provider visit dates.

Signs in with an app password from .env (CALDAV_URL, CALDAV_USERNAME,
CALDAV_PASSWORD), sends a single read-only CalDAV REPORT (calendar-query) for
VEVENTs in a bounded window around today, and applies the result through the
same strict provider matcher as the ICS import (calendar_sync.apply_events).

Security / credential handling:

- The app password is read from the git-ignored .env (or environment) and is
  sent only as HTTP Basic auth to the configured host (https://, or a local
  address); credentials must not be embedded in CALDAV_URL.
- Redirects are followed only to the same host (credentials are never
  forwarded to another host), at most 3 hops.
- Read-only: only REPORT is sent; nothing is written to the calendar.
  Response size is capped, errors never echo the password, and request
  headers are never logged.
- CalDAV is a documented outbound exception to local-only (like the research
  URL fetch): leave CALDAV_URL unset to keep the Hub fully offline. The
  existing ICS file import (/api/calendar/import) remains the offline fallback.
"""
from __future__ import annotations

import datetime as dt
import logging
from typing import Any
from urllib.parse import urljoin, urlparse
from xml.etree import ElementTree as ET

import httpx

from ..config import Settings, is_local_host
from .calendar_sync import apply_events, parse_ics

log = logging.getLogger(__name__)

MAX_RESPONSE_BYTES = 5 * 1024 * 1024
LOOKBACK_DAYS = 366
LOOKAHEAD_DAYS = 2 * 366
MAX_REDIRECTS = 3
_CALDAV_NS = "{urn:ietf:params:xml:ns:caldav}"


class CalDavError(RuntimeError):
    """CalDAV request failed (auth, network or response)."""


class CalDavNotConfigured(CalDavError):
    """CALDAV_URL / CALDAV_USERNAME / CALDAV_PASSWORD are missing or invalid."""


def _validate_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise CalDavNotConfigured(
            "CALDAV_URL must be an http(s) calendar collection URL."
        )
    if parsed.username or parsed.password:
        raise CalDavNotConfigured(
            "Put the app password in CALDAV_PASSWORD, not in CALDAV_URL."
        )
    if parsed.scheme == "http" and not is_local_host(parsed.hostname):
        raise CalDavNotConfigured(
            "CALDAV_URL must use https:// (or a local address) so the app password "
            "is not sent in clear text."
        )


def _config(settings: Settings) -> tuple[str, str, str]:
    url = (settings.caldav_url or "").strip()
    username = (settings.caldav_username or "").strip()
    password = settings.caldav_password or ""
    missing = [
        name
        for name, value in (
            ("CALDAV_URL", url),
            ("CALDAV_USERNAME", username),
            ("CALDAV_PASSWORD", password),
        )
        if not value
    ]
    if missing:
        raise CalDavNotConfigured(
            "CalDAV is not configured. Set " + ", ".join(missing) + " in the Hub's "
            ".env (use an app-specific password)."
        )
    _validate_url(url)
    return url, username, password


def _query_xml(now_dt: dt.datetime) -> bytes:
    start = (now_dt - dt.timedelta(days=LOOKBACK_DAYS)).strftime("%Y%m%dT%H%M%SZ")
    end = (now_dt + dt.timedelta(days=LOOKAHEAD_DAYS)).strftime("%Y%m%dT%H%M%SZ")
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<c:calendar-query xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">'
        "<d:prop><c:calendar-data/></d:prop>"
        '<c:filter><c:comp-filter name="VCALENDAR"><c:comp-filter name="VEVENT">'
        f'<c:time-range start="{start}" end="{end}"/>'
        "</c:comp-filter></c:comp-filter></c:filter>"
        "</c:calendar-query>"
    ).encode("utf-8")


def _extract_calendar_data(raw: bytes) -> list[str]:
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise CalDavError("CalDAV server returned invalid XML.") from exc
    blocks: list[str] = []
    for element in root.iter(f"{_CALDAV_NS}calendar-data"):
        if element.text and element.text.strip():
            blocks.append(element.text)
    return blocks


def fetch_calendar_ics(
    settings: Settings,
    *,
    client: httpx.Client | None = None,
    now_dt: dt.datetime | None = None,
) -> str:
    """Run one read-only CalDAV REPORT and return the combined VEVENT ICS text."""
    url, username, password = _config(settings)
    now_dt = now_dt or dt.datetime.now()
    body = _query_xml(now_dt)
    headers = {
        "Depth": "1",
        "Content-Type": "application/xml; charset=utf-8",
        "Accept": "application/xml, text/xml",
        "User-Agent": "HealthVault-Hub-Caldav/0.1",
    }
    auth = httpx.BasicAuth(username, password)
    owns_client = client is None
    http = client or httpx.Client(follow_redirects=False)
    try:
        current = url
        response: httpx.Response | None = None
        for hop in range(MAX_REDIRECTS + 1):
            try:
                response = http.request(
                    "REPORT",
                    current,
                    headers=headers,
                    content=body,
                    auth=auth,
                    timeout=settings.caldav_timeout_seconds,
                )
            except httpx.HTTPError as exc:
                log.warning("CalDAV request failed (%s)", type(exc).__name__)
                raise CalDavError(
                    "Could not reach the CalDAV server. Check CALDAV_URL and network."
                ) from exc
            if response.status_code in {301, 302, 303, 307, 308}:
                location = response.headers.get("location")
                if not location:
                    raise CalDavError("CalDAV server redirected without a Location header.")
                target = urljoin(current, location)
                if urlparse(target).hostname != urlparse(current).hostname:
                    raise CalDavError(
                        "CalDAV server redirected to a different host; refusing to "
                        "forward credentials."
                    )
                _validate_url(target)
                if hop == MAX_REDIRECTS:
                    raise CalDavError("Too many CalDAV redirects.")
                current = target
                continue
            break
        if response is None:
            raise CalDavError("CalDAV server returned no response.")
        if response.status_code in {401, 403}:
            raise CalDavError(
                "CalDAV sign-in failed. Check CALDAV_USERNAME and the app password in .env."
            )
        if response.status_code == 404:
            raise CalDavError(
                "CalDAV calendar not found. CALDAV_URL should be the calendar collection URL."
            )
        if response.status_code not in {200, 207}:
            raise CalDavError(f"CalDAV server returned HTTP {response.status_code}.")
        raw = response.content
        if len(raw) > MAX_RESPONSE_BYTES:
            raise CalDavError("CalDAV response is too large.")
        blocks = _extract_calendar_data(raw)
        if not blocks:
            raise CalDavError(
                "CalDAV response contained no calendar data. Check that CALDAV_URL "
                "is a calendar collection URL."
            )
        return "\n".join(block.strip() for block in blocks) + "\n"
    finally:
        if owns_client:
            http.close()


def sync_caldav(
    settings: Settings,
    *,
    client: httpx.Client | None = None,
    now_dt: dt.datetime | None = None,
) -> dict[str, Any]:
    """Fetch a bounded read-only CalDAV window and update provider visit dates."""
    today = now_dt or dt.datetime.now()
    ics_text = fetch_calendar_ics(settings, client=client, now_dt=today)
    events = parse_ics(ics_text, now_dt=today)
    return apply_events(settings, events, now_dt=today)
