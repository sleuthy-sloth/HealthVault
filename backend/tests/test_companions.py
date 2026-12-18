"""MacBook research browser daemon: history extraction, delta state, and posting."""
from __future__ import annotations

import sqlite3
import time

import pytest


def _make_firefox_db(path):
    conn = sqlite3.connect(str(path))
    conn.execute(
        "CREATE TABLE moz_places (id INTEGER PRIMARY KEY, url TEXT, title TEXT, last_visit_date INTEGER)"
    )
    now_us = int(time.time() * 1_000_000)
    conn.execute(
        "INSERT INTO moz_places(url, title, last_visit_date) VALUES(?,?,?)",
        ("https://example.org/old", "Old study", now_us - 48 * 3600 * 1_000_000),
    )
    conn.execute(
        "INSERT INTO moz_places(url, title, last_visit_date) VALUES(?,?,?)",
        ("https://example.org/new", "New study", now_us - 60 * 1_000_000),
    )
    conn.execute(
        "INSERT INTO moz_places(url, title, last_visit_date) VALUES(?,?,?)",
        ("about:preferences", "Prefs", now_us),
    )
    conn.execute(
        "INSERT INTO moz_places(url, title, last_visit_date) VALUES(?,?,?)",
        ("https://example.org/nodate", "No date", None),
    )
    conn.commit()
    conn.close()


def _make_chromium_db(path):
    conn = sqlite3.connect(str(path))
    conn.execute(
        "CREATE TABLE urls (id INTEGER PRIMARY KEY, url TEXT, title TEXT, last_visit_time INTEGER, hidden INTEGER DEFAULT 0)"
    )
    offset = 11644473600
    now_us = int((time.time() + offset) * 1_000_000)
    conn.execute(
        "INSERT INTO urls(url, title, last_visit_time, hidden) VALUES(?,?,?,?)",
        ("https://example.org/chrome-new", "Chrome new", now_us - 60 * 1_000_000, 0),
    )
    conn.execute(
        "INSERT INTO urls(url, title, last_visit_time, hidden) VALUES(?,?,?,?)",
        ("https://example.org/chrome-hidden", "Hidden", now_us, 1),
    )
    conn.commit()
    conn.close()


def test_find_history_db_and_firefox_extract(tmp_path, browser_sync):
    profile = tmp_path / "profile"
    profile.mkdir()
    db = profile / "places.sqlite"
    _make_firefox_db(db)

    found, kind = browser_sync.find_history_db(profile)
    assert found == db and kind == "firefox"

    tmpdir, copied = browser_sync.copy_db(db)
    try:
        items = browser_sync.extract_urls(copied, "firefox", time.time() - 3600)
    finally:
        import shutil

        shutil.rmtree(tmpdir, ignore_errors=True)

    assert [i["url"] for i in items] == ["https://example.org/new"]
    assert items[0]["title"] == "New study"


def test_chromium_extract_delta_and_hidden(tmp_path, browser_sync):
    profile = tmp_path / "chromium-profile"
    profile.mkdir()
    db = profile / "History"
    _make_chromium_db(db)

    found, kind = browser_sync.find_history_db(profile)
    assert found == db and kind == "chromium"

    tmpdir, copied = browser_sync.copy_db(db)
    try:
        items = browser_sync.extract_urls(copied, "chromium", time.time() - 3600)
    finally:
        import shutil

        shutil.rmtree(tmpdir, ignore_errors=True)

    assert [i["url"] for i in items] == ["https://example.org/chrome-new"]


def test_missing_profile_raises(tmp_path, browser_sync):
    with pytest.raises(FileNotFoundError):
        browser_sync.find_history_db(tmp_path / "nope")


def test_state_roundtrip(tmp_path, browser_sync):
    state = tmp_path / "state.json"
    assert browser_sync.load_state(state) == 0.0
    browser_sync.save_state(state, 1234.5)
    assert browser_sync.load_state(state) == 1234.5


def test_main_posts_and_saves_state(tmp_path, browser_sync):
    profile = tmp_path / "profile"
    profile.mkdir()
    _make_firefox_db(profile / "places.sqlite")
    state = tmp_path / "state.json"
    posted = []

    def fake_post(hub, items, **kwargs):
        posted.append((hub, list(items)))
        return {"created": [{"url": i["url"]} for i in items], "skipped": []}

    browser_sync.post_urls = fake_post
    rc = browser_sync.main(
        [
            "--profile-dir",
            str(profile),
            "--hub",
            "http://100.64.0.10:8000",
            "--state",
            str(state),
        ]
    )
    assert rc == 0
    assert posted and posted[0][0] == "http://100.64.0.10:8000"
    assert [i["url"] for i in posted[0][1]] == ["https://example.org/new"]
    assert state.exists() and browser_sync.load_state(state) > 0


def test_dry_run_does_not_post_or_save_state(tmp_path, browser_sync):
    profile = tmp_path / "profile"
    profile.mkdir()
    _make_firefox_db(profile / "places.sqlite")
    state = tmp_path / "state.json"
    posted = []
    browser_sync.post_urls = lambda hub, items, **kwargs: posted.append(items) or {"created": []}

    rc = browser_sync.main(
        [
            "--profile-dir",
            str(profile),
            "--hub",
            "http://127.0.0.1:8000",
            "--state",
            str(state),
            "--dry-run",
        ]
    )
    assert rc == 0
    assert posted == []
    assert not state.exists()
