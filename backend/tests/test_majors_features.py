"""Majors workstream B: research fetch/SSRF, related_*, graph debounce,
calendar RRULE/TZID/cancelled/ambiguity/no-regress, Mac daemon hygiene."""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
import time

import pytest

from app.services import calendar_sync, pipeline
from app.services import vault as v


@pytest.fixture(autouse=True)
def _no_graph_timer():
    yield
    pipeline.cancel_pending_graph_rebuild()


# ---------------------------------------------------------------- research

HTML = """<html><head><title>Histamine &amp; Flushing Study</title>
<meta name="description" content="A study of flushing and headache.">
<script>var secret = 1;</script></head>
<body><nav>Menu links</nav><article><p>Flushing episodes were recorded
daily.</p><p>Headache co-occurred in many participants.</p></article>
</body></html>"""


def test_research_fetch_stores_excerpt_with_mocked_fetcher(settings):
    seen = []

    def fake_fetch(url):
        seen.append(url)
        return HTML

    result = pipeline.ingest_research(
        settings, ["https://example.org/study"], fetcher=fake_fetch
    )
    assert seen == ["https://example.org/study"]
    created = result["created"][0]
    assert created["fetch_status"] == "fetched"
    assert created["title"] == "Histamine & Flushing Study"
    meta, body = v.read_note(settings.vault / created["path"])
    assert meta["fetch_status"] == "fetched"
    assert meta["summary"] == "A study of flushing and headache."
    assert "Flushing episodes were recorded" in meta["excerpt"]
    assert "Menu links" not in meta["excerpt"]  # nav skipped
    assert "secret" not in meta["excerpt"]  # script skipped
    assert "## Excerpt (fetched from source)" in body


def test_research_fetch_offline_still_creates_note_marked_failed(settings):
    def offline(url):
        raise OSError("network unreachable")

    result = pipeline.ingest_research(
        settings, sources=[{"url": "https://example.org/x", "title": "Saved title"}],
        fetcher=offline,
    )
    created = result["created"][0]
    assert created["fetch_status"] == "fetch_failed"
    assert created["title"] == "Saved title"
    meta, body = v.read_note(settings.vault / created["path"])
    assert meta["fetch_status"] == "fetch_failed"
    assert "fetch_error" in meta
    assert "could not be fetched" in body


def test_research_fetch_can_be_disabled(settings):
    result = pipeline.ingest_research(
        settings, ["https://example.org/y"], fetch=False,
        fetcher=lambda url: pytest.fail("must not fetch"),
    )
    assert result["created"][0]["fetch_status"] == "skipped"


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8000/api/health",
        "http://10.0.0.5/admin",
        "http://192.168.1.1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://100.64.0.10:8000/",  # Tailscale CGNAT
        "http://[::1]/",
        "http://localhost:11434/api/tags",
        "https://hub.tailnet.ts.net/",
        "http://printer.local/",
        "ftp://example.org/file",
        "https://user:pass@example.org/",
        "http://intranet/",
    ],
)
def test_ssrf_guard_blocks_non_public(url):
    with pytest.raises(pipeline.ResearchFetchError):
        pipeline.assert_public_http_url(
            url, resolver=lambda *a, **k: [(2, 1, 6, "", ("93.184.216.34", 443))]
        )


def test_ssrf_guard_blocks_hostname_resolving_to_private():
    def evil_resolver(host, port, proto=0):
        return [(2, 1, 6, "", ("192.168.1.50", port))]

    with pytest.raises(pipeline.ResearchFetchError, match="non-public"):
        pipeline.assert_public_http_url("https://evil.example.org/", resolver=evil_resolver)


def test_ssrf_guard_allows_public():
    def ok_resolver(host, port, proto=0):
        return [(2, 1, 6, "", ("93.184.216.34", port))]

    assert pipeline.assert_public_http_url("https://example.org/a", resolver=ok_resolver)


def test_fetch_research_url_size_cap_and_content_type():
    class Resp:
        status = 200
        url = "https://example.org/big"
        headers = {"Content-Type": "text/html; charset=utf-8"}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, n=-1):
            return (b"<html><title>T</title><body>" + b"x" * 10000)[:n]

    class Opener:
        def open(self, req, timeout=None):
            return Resp()

    out = pipeline.fetch_research_url(
        "https://example.org/big", max_bytes=200, opener=Opener(),
        resolver=lambda host, port, proto=0: [(2, 1, 6, "", ("93.184.216.34", port))],
    )
    assert out["title"] == "T"
    assert len(out["excerpt"]) <= pipeline.RESEARCH_EXCERPT_CHARS


# ---------------------------------------------------------------- related_*


def _write_med(settings, slug, name, changelog_dates, started=None):
    meta = {
        "id": f"med_{slug}", "type": "medication", "name": name,
        "status": "active",
        "changelog": [{"date": d, "change": "Changed"} for d in changelog_dates],
    }
    if started:
        meta["started"] = started
    v.write_note(settings.vault / "02_Medications" / f"{slug}.md", meta, "Notes")


def test_related_meds_only_within_72h_before_symptom(settings):
    now = dt.datetime.now().replace(microsecond=0)
    _write_med(settings, "recent-med", "RecentMed", [now - dt.timedelta(hours=2)])
    _write_med(settings, "future-med", "FutureMed", [now + dt.timedelta(hours=2)])
    _write_med(settings, "old-med", "OldMed", [now - dt.timedelta(hours=100)])
    _write_med(settings, "started-med", "StartedMed", [], started=now - dt.timedelta(hours=71))

    result = pipeline.ingest_text(settings, "Headache and dizziness today, severity 5/10")
    meta, _ = v.read_note(settings.vault / result["path"])
    assert meta["related_meds"] == [
        "[[02_Medications/recent-med]]",
        "[[02_Medications/started-med]]",
    ]


def test_related_research_shared_allowlisted_terms_and_tags(settings):
    v.write_note(
        settings.vault / "04_Research" / "headache-study.md",
        {"id": "res_1", "type": "research", "url": "https://example.org/h",
         "title": "Headache mechanisms", "summary": "About headache.",
         "tags": ["neurological"]},
        "Body",
    )
    v.write_note(
        settings.vault / "04_Research" / "unrelated.md",
        {"id": "res_2", "type": "research", "url": "https://example.org/u",
         "title": "Gardening tips", "summary": "Tomatoes."},
        "Body",
    )
    result = pipeline.ingest_text(settings, "Bad headache since morning")
    meta, _ = v.read_note(settings.vault / result["path"])
    assert meta["related_research"] == ["[[04_Research/headache-study]]"]


def test_graph_rebuild_debounce_coalesces(settings):
    calls = []
    for _ in range(3):
        assert pipeline.schedule_graph_rebuild(
            settings, delay=0.05, rebuild_fn=lambda s: calls.append(s)
        )
    time.sleep(0.3)
    assert len(calls) == 1


def test_graph_rebuild_failure_is_not_fatal(settings):
    def boom(_settings):
        raise RuntimeError("graph exploded")

    assert pipeline.schedule_graph_rebuild(settings, delay=0.01, rebuild_fn=boom)
    time.sleep(0.15)  # must not raise / crash the timer thread visibly


# ---------------------------------------------------------------- calendar


def _provider(settings, slug, name, last=None, nxt=None):
    path = settings.vault / "05_Providers" / f"{slug}.md"
    v.write_note(
        path,
        {"id": f"prov_{slug}", "type": "provider", "name": name,
         "last_visit": last, "next_visit": nxt},
        "Notes",
    )
    return path


def _ics(*events: str) -> str:
    return "BEGIN:VCALENDAR\r\n" + "".join(events) + "END:VCALENDAR\r\n"


def _event(uid, summary, dtstart, extra=""):
    return (
        f"BEGIN:VEVENT\r\nUID:{uid}\r\nSUMMARY:{summary}\r\n"
        f"DTSTART{dtstart}\r\n{extra}END:VEVENT\r\n"
    )


def test_calendar_weekly_rrule_byday_expansion():
    # Mondays+Wednesdays, 6 occurrences, starting Mon 2026-12-07 09:00.
    ics = _ics(_event(
        "1", "Dr. Jane Smith", ":20261207T090000",
        "RRULE:FREQ=WEEKLY;BYDAY=MO,WE;COUNT=6\r\n",
    ))
    events = calendar_sync.parse_ics(ics, now_dt=dt.datetime(2026, 12, 1))
    assert [e["start"].date().isoformat() for e in events] == [
        "2026-12-07", "2026-12-09", "2026-12-14",
        "2026-12-16", "2026-12-21", "2026-12-23",
    ]


def test_calendar_daily_interval_until_and_monthly():
    daily = _ics(_event(
        "1", "X", ":20261201T090000", "RRULE:FREQ=DAILY;INTERVAL=2;UNTIL=20261207\r\n"))
    assert [e["start"].day for e in calendar_sync.parse_ics(daily, now_dt=dt.datetime(2026, 12, 1))] == [1, 3, 5, 7]
    monthly = _ics(_event(
        "2", "X", ":20260131T090000", "RRULE:FREQ=MONTHLY;COUNT=3\r\n"))
    got = calendar_sync.parse_ics(monthly, now_dt=dt.datetime(2026, 1, 1))
    assert [e["start"].date().isoformat() for e in got] == [
        "2026-01-31", "2026-03-31", "2026-05-31",
    ]


def test_calendar_tzid_conversion():
    # 09:00 America/New_York in December = 14:00 UTC; compare via UTC instant.
    ics = _ics(_event("1", "Dr. Jane Smith", ";TZID=America/New_York:20261215T090000"))
    (event,) = calendar_sync.parse_ics(ics)
    expected = dt.datetime(2026, 12, 15, 14, 0, tzinfo=dt.timezone.utc).astimezone().replace(tzinfo=None)
    assert event["start"] == expected
    # Floating time stays as-is (local).
    floating = _ics(_event("2", "X", ":20261215T090000"))
    assert calendar_sync.parse_ics(floating)[0]["start"] == dt.datetime(2026, 12, 15, 9, 0)


def test_calendar_cancelled_ignored_and_exdate():
    ics = _ics(
        _event("1", "Dr. Jane Smith", ":20261210T090000", "STATUS:CANCELLED\r\n"),
        _event("2", "Dr. Jane Smith", ":20261207T090000",
               "RRULE:FREQ=WEEKLY;COUNT=3\r\nEXDATE:20261214T090000\r\n"),
    )
    events = calendar_sync.parse_ics(ics, now_dt=dt.datetime(2026, 12, 1))
    assert [e["start"].day for e in events] == [7, 21]


def test_calendar_ambiguous_provider_skipped(settings):
    jane = _provider(settings, "jane-smith", "Dr. Jane Smith")
    john = _provider(settings, "john-smith", "Dr. John Smith")
    now = dt.datetime.now().replace(microsecond=0)
    future = now + dt.timedelta(days=7)
    ics = _ics(
        _event("1", "Appointment with Dr Smith", f":{future:%Y%m%dT%H%M%S}"),
        _event("2", "Smith checkup", f":{future:%Y%m%dT%H%M%S}"),  # last-name only
    )
    result = calendar_sync.apply_calendar(settings, ics, now_dt=now)
    assert result["skipped_ambiguous"] == 1
    assert result["providers_updated"] == 0
    for path in (jane, john):
        meta, _ = v.read_note(path)
        assert not meta.get("next_visit")


def test_calendar_title_plus_last_and_full_name_match(settings):
    path = _provider(settings, "jane-smith", "Dr. Jane Smith")
    now = dt.datetime.now().replace(microsecond=0)
    future = now + dt.timedelta(days=3)
    ics = _ics(_event("1", "Follow-up with Dr Smith", f":{future:%Y%m%dT%H%M%S}"))
    result = calendar_sync.apply_calendar(settings, ics, now_dt=now)
    assert result["providers_updated"] == 1
    meta, _ = v.read_note(path)
    assert str(meta["next_visit"])[:10] == future.date().isoformat()


def test_calendar_last_visit_no_regress_and_next_cleared_when_past(settings):
    now = dt.datetime.now().replace(microsecond=0)
    recent_last = (now - dt.timedelta(days=5)).date()
    path = _provider(
        settings, "jane-smith", "Dr. Jane Smith",
        last=recent_last, nxt=(now - dt.timedelta(days=1)).date(),
    )
    stale_past = now - dt.timedelta(days=60)
    ics = _ics(_event("1", "Dr. Jane Smith visit", f":{stale_past:%Y%m%dT%H%M%S}"))
    calendar_sync.apply_calendar(settings, ics, now_dt=now)
    meta, _ = v.read_note(path)
    assert str(meta["last_visit"])[:10] == recent_last.isoformat()  # not regressed
    assert not meta.get("next_visit")  # past next_visit cleared


def test_calendar_next_visit_replaced_by_earliest_future(settings):
    now = dt.datetime.now().replace(microsecond=0)
    path = _provider(settings, "jane-smith", "Dr. Jane Smith",
                     nxt=(now + dt.timedelta(days=90)).date())
    sooner, later = now + dt.timedelta(days=10), now + dt.timedelta(days=20)
    ics = _ics(
        _event("1", "Jane Smith", f":{later:%Y%m%dT%H%M%S}"),
        _event("2", "Jane Smith", f":{sooner:%Y%m%dT%H%M%S}"),
    )
    calendar_sync.apply_calendar(settings, ics, now_dt=now)
    meta, _ = v.read_note(path)
    assert str(meta["next_visit"])[:10] == sooner.date().isoformat()


# ---------------------------------------------------------------- daemon


def test_daemon_clean_url_strips_query_fragment_credentials(browser_sync):
    assert browser_sync.clean_url(
        "https://example.org/study?id=42&token=secret#section"
    ) == "https://example.org/study"
    assert browser_sync.clean_url("https://user:pass@example.org/a?b=1") == "https://example.org/a"
    assert browser_sync.clean_url("about:config") == ""


def test_daemon_denylist_defaults_and_overrides(browser_sync):
    for url in [
        "https://www.chase.com/accounts",
        "https://mychart.hospital.org/visits",
        "https://mail.google.com/inbox",
        "https://my.1password.com/vaults",
        "https://login.example.org/",
    ]:
        assert browser_sync.is_denied_url(url), url
    assert not browser_sync.is_denied_url("https://pubmed.ncbi.nlm.nih.gov/123/")
    # allow overrides denylist; custom deny adds; defaults can be turned off
    assert not browser_sync.is_denied_url(
        "https://mail.example.org/", allow=["mail.example.org"])
    assert browser_sync.is_denied_url("https://example.org/", deny=["example.org"])
    assert not browser_sync.is_denied_url(
        "https://www.chase.com/", use_default_denylist=False)


def test_daemon_filter_items_cleans_dedupes_drops(browser_sync):
    items = [
        {"url": "https://example.org/a?x=1", "title": "A", "last_visit": 1.0},
        {"url": "https://example.org/a?y=2", "title": "A again", "last_visit": 2.0},
        {"url": "https://www.chase.com/", "title": "Bank", "last_visit": 3.0},
    ]
    kept, dropped = browser_sync.filter_items(items)
    assert [i["url"] for i in kept] == ["https://example.org/a"]
    assert dropped == 2


def test_daemon_backlog_batches_advance_state_per_batch(tmp_path, browser_sync):
    state = tmp_path / "state.json"
    items = [
        {"url": f"https://example.org/{i}", "title": str(i), "last_visit": 1000.0 + i}
        for i in range(5)
    ]
    posted_batches = []

    def post(batch):
        posted_batches.append([i["url"] for i in batch])
        return {"created": batch, "skipped": []}

    totals = browser_sync.process_batches(items, post, state, batch_size=2)
    assert [len(b) for b in posted_batches] == [2, 2, 1]
    assert totals["posted"] == 5 and totals["batches"] == 3
    # State = last processed item, NOT "now" (which would skip the backlog
    # beyond the per-run cap / items visited during the run).
    assert browser_sync.load_state(state) == 1004.0


def test_daemon_batch_failure_leaves_state_at_last_success(tmp_path, browser_sync):
    state = tmp_path / "state.json"
    items = [
        {"url": f"https://example.org/{i}", "title": str(i), "last_visit": 2000.0 + i}
        for i in range(4)
    ]
    calls = {"n": 0}

    def flaky(batch):
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError("hub down")
        return {"created": batch, "skipped": []}

    with pytest.raises(OSError):
        browser_sync.process_batches(items, flaky, state, batch_size=2)
    assert browser_sync.load_state(state) == 2001.0  # first batch only


def test_daemon_chrome_bookmarks(tmp_path, browser_sync):
    offset = 11644473600
    now_chrome_us = int((time.time() + offset) * 1_000_000)
    bookmarks = {
        "roots": {
            "bookmark_bar": {
                "type": "folder", "name": "Bar",
                "children": [
                    {"type": "url", "name": "New study",
                     "url": "https://example.org/bookmarked?x=1",
                     "date_added": str(now_chrome_us - 60_000_000)},
                    {"type": "url", "name": "Old study",
                     "url": "https://example.org/old",
                     "date_added": str(now_chrome_us - 48 * 3600 * 1_000_000)},
                ],
            },
            "other": {"type": "folder", "name": "Other", "children": []},
        }
    }
    path = tmp_path / "Bookmarks"
    path.write_text(json.dumps(bookmarks), encoding="utf-8")
    items = browser_sync.extract_chrome_bookmarks(path, time.time() - 3600)
    assert [i["url"] for i in items] == ["https://example.org/bookmarked?x=1"]
    assert items[0]["title"] == "New study"


def test_daemon_firefox_bookmarks(tmp_path, browser_sync):
    db = tmp_path / "places.sqlite"
    conn = sqlite3.connect(str(db))
    conn.execute("CREATE TABLE moz_places (id INTEGER PRIMARY KEY, url TEXT, title TEXT, last_visit_date INTEGER)")
    conn.execute("CREATE TABLE moz_bookmarks (id INTEGER PRIMARY KEY, type INTEGER, fk INTEGER, title TEXT, dateAdded INTEGER)")
    now_us = int(time.time() * 1_000_000)
    conn.execute("INSERT INTO moz_places VALUES (1, 'https://example.org/bm', 'BM', ?)", (now_us,))
    conn.execute("INSERT INTO moz_bookmarks VALUES (1, 1, 1, 'My bookmark', ?)", (now_us - 60_000_000,))
    conn.execute("INSERT INTO moz_bookmarks VALUES (2, 2, NULL, 'Folder', ?)", (now_us,))
    conn.commit()
    conn.close()
    items = browser_sync.extract_firefox_bookmarks(db, time.time() - 3600)
    assert [i["url"] for i in items] == ["https://example.org/bm"]
    assert items[0]["title"] == "My bookmark"
