"""Optional read-only CalDAV sync: app-password auth, strict matching, errors."""
from __future__ import annotations

import base64
import datetime as dt
from xml.sax.saxutils import escape

import httpx
import pytest

from app.api import calendar as calendar_api
from app.config import get_settings
from app.services import caldav_sync
from app.services import vault as v

USERNAME = "user@example.com"
PASSWORD = "app-pass-123"
CALDAV_URL = "https://caldav.example.test/123/calendars/home/"


def _set_env(monkeypatch, *, url: str = CALDAV_URL) -> None:
    monkeypatch.setenv("CALDAV_URL", url)
    monkeypatch.setenv("CALDAV_USERNAME", USERNAME)
    monkeypatch.setenv("CALDAV_PASSWORD", PASSWORD)


def _event(summary: str, start: dt.datetime, uid: str) -> str:
    return (
        "BEGIN:VEVENT\r\n"
        f"UID:{uid}\r\n"
        f"SUMMARY:{summary}\r\n"
        f"DTSTART:{start:%Y%m%dT%H%M%S}\r\n"
        "END:VEVENT\r\n"
    )


def _ics(events: list[str]) -> str:
    return "BEGIN:VCALENDAR\r\n" + "".join(events) + "END:VCALENDAR\r\n"


def _multistatus(ics: str) -> bytes:
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<d:multistatus xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">'
        "<d:response><d:href>/cal/x.ics</d:href><d:propstat><d:prop>"
        f"<c:calendar-data>{escape(ics)}</c:calendar-data>"
        "</d:prop></d:propstat></d:response></d:multistatus>"
    ).encode("utf-8")


def _seed_providers(settings) -> None:
    v.write_note(
        settings.vault / "05_Providers" / "dr-jane-smith.md",
        {
            "id": "prov_001",
            "type": "provider",
            "name": "Dr. Jane Smith",
            "specialty": "Neurology",
            "last_visit": dt.date(2020, 1, 1),
            "next_visit": None,
            "focus_areas": ["neurological"],
        },
        "Notes",
    )
    v.write_note(
        settings.vault / "05_Providers" / "dr-alex-smith.md",
        {
            "id": "prov_002",
            "type": "provider",
            "name": "Dr. Alex Smith",
            "specialty": "Cardiology",
            "last_visit": dt.date(2020, 1, 1),
            "next_visit": None,
            "focus_areas": ["cardiovascular"],
        },
        "Notes",
    )


def test_caldav_uses_app_password_and_updates_visits_with_strict_matcher(
    monkeypatch, settings
):
    _seed_providers(settings)
    _set_env(monkeypatch)
    now = dt.datetime(2026, 12, 17, 12, 0)
    past = now - dt.timedelta(days=30)
    future = now + dt.timedelta(days=30)
    dentist = now + dt.timedelta(days=10)
    ics = _ics(
        [
            _event("Neurology follow-up with Dr. Jane Smith", future, "e1"),
            _event("Neurology visit with Dr. Jane Smith", past, "e2"),
            _event("Dentist cleaning", dentist, "e3"),
            _event("Dr. Smith follow-up", now + dt.timedelta(days=20), "e4"),
        ]
    )
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["method"] = request.method
        seen["url"] = str(request.url)
        seen["depth"] = request.headers.get("depth")
        seen["auth"] = request.headers.get("authorization")
        seen["ct"] = request.headers.get("content-type")
        seen["body"] = request.content.decode("utf-8")
        return httpx.Response(
            207, content=_multistatus(ics), headers={"content-type": "application/xml"}
        )

    cfg = get_settings()
    result = caldav_sync.sync_caldav(
        cfg,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        now_dt=now,
    )

    assert seen["method"] == "REPORT"
    assert seen["url"] == CALDAV_URL
    assert seen["depth"] == "1"
    assert str(seen["ct"]).startswith("application/xml")
    expected_auth = "Basic " + base64.b64encode(
        f"{USERNAME}:{PASSWORD}".encode()
    ).decode()
    assert seen["auth"] == expected_auth
    assert "calendar-query" in str(seen["body"])
    assert "<c:time-range" in str(seen["body"])
    assert "2025" in str(seen["body"]) and "2028" in str(seen["body"])

    assert result["events"] == 4
    assert result["providers_updated"] == 1
    assert result["skipped_ambiguous"] == 1
    assert PASSWORD not in str(result)

    jane, _ = v.read_note(settings.vault / "05_Providers" / "dr-jane-smith.md")
    alex, _ = v.read_note(settings.vault / "05_Providers" / "dr-alex-smith.md")
    assert str(jane["last_visit"])[:10] == past.date().isoformat()
    assert str(jane["next_visit"])[:10] == future.date().isoformat()
    assert str(alex["last_visit"])[:10] == "2020-01-01"
    assert alex.get("next_visit") is None


def test_caldav_not_configured_and_url_validation(monkeypatch, settings):
    for key in ("CALDAV_URL", "CALDAV_USERNAME", "CALDAV_PASSWORD"):
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(caldav_sync.CalDavNotConfigured) as excinfo:
        caldav_sync.sync_caldav(get_settings())
    assert "CALDAV_URL" in str(excinfo.value)

    monkeypatch.setenv("CALDAV_URL", "https://caldav.example.test/cal/")
    monkeypatch.setenv("CALDAV_USERNAME", "user")
    with pytest.raises(caldav_sync.CalDavNotConfigured) as excinfo:
        caldav_sync.sync_caldav(get_settings())
    assert "CALDAV_PASSWORD" in str(excinfo.value)

    # Cleartext http to a public host would expose the app password.
    _set_env(monkeypatch, url="http://caldav.example.test/cal/")
    with pytest.raises(caldav_sync.CalDavNotConfigured) as excinfo:
        caldav_sync.fetch_calendar_ics(get_settings())
    assert "https" in str(excinfo.value)

    _set_env(monkeypatch, url="https://user:secret@caldav.example.test/cal/")
    with pytest.raises(caldav_sync.CalDavNotConfigured) as excinfo:
        caldav_sync.fetch_calendar_ics(get_settings())
    assert "CALDAV_PASSWORD" in str(excinfo.value)
    assert "secret" not in str(excinfo.value)

    # Local http address is allowed.
    _seed_providers(settings)
    _set_env(monkeypatch, url="http://127.0.0.1:5232/cal/")
    now = dt.datetime(2026, 12, 17, 12, 0)
    ics = _ics([_event("Dr. Jane Smith follow-up", now + dt.timedelta(days=5), "x1")])
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(207, content=_multistatus(ics))
        )
    )
    result = caldav_sync.sync_caldav(get_settings(), client=client, now_dt=now)
    assert result["providers_updated"] == 1
    assert result["skipped_ambiguous"] == 0


def test_caldav_errors_and_same_host_redirect(monkeypatch, settings):
    _set_env(monkeypatch)
    cfg = get_settings()
    now = dt.datetime(2026, 12, 17, 12, 0)

    def sync_with(handler):
        client = httpx.Client(transport=httpx.MockTransport(handler))
        return caldav_sync.sync_caldav(cfg, client=client, now_dt=now)

    with pytest.raises(caldav_sync.CalDavError) as excinfo:
        sync_with(lambda request: httpx.Response(401))
    assert "sign-in" in str(excinfo.value)
    assert PASSWORD not in str(excinfo.value)

    with pytest.raises(caldav_sync.CalDavError) as excinfo:
        sync_with(lambda request: httpx.Response(404))
    assert "not found" in str(excinfo.value)

    with pytest.raises(caldav_sync.CalDavError) as excinfo:
        sync_with(lambda request: httpx.Response(207, content=b"not xml"))
    assert "invalid XML" in str(excinfo.value)

    with pytest.raises(caldav_sync.CalDavError) as excinfo:
        sync_with(
            lambda request: httpx.Response(
                207, content=b'<d:multistatus xmlns:d="DAV:"/>'
            )
        )
    assert "no calendar data" in str(excinfo.value)

    # Cross-host redirect must not receive the app password.
    with pytest.raises(caldav_sync.CalDavError) as excinfo:
        sync_with(
            lambda request: httpx.Response(
                302, headers={"location": "https://other.example.test/cal/"}
            )
        )
    assert "different host" in str(excinfo.value)

    # Same-host redirect is followed.
    seen_urls: list[str] = []
    ics = _ics([_event("Dr. Jane Smith follow-up", now + dt.timedelta(days=5), "r1")])

    def redirect_handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        if len(seen_urls) == 1:
            return httpx.Response(302, headers={"location": "/123/calendars/home/next/"})
        return httpx.Response(207, content=_multistatus(ics))

    result = sync_with(redirect_handler)
    assert len(seen_urls) == 2
    assert seen_urls[1] == "https://caldav.example.test/123/calendars/home/next/"
    assert result["events"] == 1


def test_caldav_api_endpoint_and_ics_fallback(monkeypatch, settings, api_client):
    _seed_providers(settings)
    for key in ("CALDAV_URL", "CALDAV_USERNAME", "CALDAV_PASSWORD"):
        monkeypatch.delenv(key, raising=False)

    resp = api_client.post("/api/calendar/caldav/import")
    assert resp.status_code == 400
    assert "CALDAV_URL" in resp.json()["detail"]

    monkeypatch.setattr(
        calendar_api,
        "sync_caldav",
        lambda cfg: {
            "events": 2,
            "providers_updated": 1,
            "updated": [],
            "skipped_ambiguous": 0,
        },
    )
    ok = api_client.post("/api/calendar/caldav/import")
    assert ok.status_code == 200 and ok.json()["providers_updated"] == 1

    def failing_sync(cfg):
        raise caldav_sync.CalDavError(
            "CalDAV sign-in failed. Check CALDAV_USERNAME and the app password in .env."
        )

    monkeypatch.setattr(calendar_api, "sync_caldav", failing_sync)
    failed = api_client.post("/api/calendar/caldav/import")
    assert failed.status_code == 502
    assert "app password" in failed.json()["detail"]

    # ICS file import stays working as the offline fallback.
    now = dt.datetime.now().replace(microsecond=0)
    future = now + dt.timedelta(days=20)
    ics = _ics([_event("Neurology follow-up with Dr. Jane Smith", future, "api-1")])
    fallback = api_client.post("/api/calendar/import", json={"ics": ics})
    assert fallback.status_code == 200
    data = fallback.json()
    assert data["providers_updated"] == 1
    jane, _ = v.read_note(settings.vault / "05_Providers" / "dr-jane-smith.md")
    assert str(jane["next_visit"])[:10] == future.date().isoformat()
