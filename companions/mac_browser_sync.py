#!/usr/bin/env python3
"""MacBook research browser daemon.

Every 15 minutes (via launchd): reads a DEDICATED research browser profile's
history SQLite database (never general browsing), copies it to a temp path to avoid
lock errors, extracts URLs visited since the last run, and POSTs them to the Windows
Hub's /api/ingest/research endpoint over Tailscale.

Standard library only — no third-party dependencies.

Privacy guard: the Hub URL must be loopback, a private/LAN address, a
Tailscale CGNAT address (100.64.0.0/10), or a *.ts.net tailnet hostname.
Anything else is refused (browsing history must not leak to a public
endpoint because of a typo) unless --allow-remote is passed explicitly.
Set HEALTHVAULT_TOKEN (or --token) to authenticate to the Hub.
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path
from urllib import error as urlerror
from urllib import request as urlrequest
from urllib.parse import urlparse

CHROMIUM_EPOCH_OFFSET = 11644473600  # seconds between 1601-01-01 and 1970-01-01


def find_history_db(profile_dir: Path, browser: str = "auto") -> tuple[Path, str]:
    """Locate places.sqlite (Firefox) or History (Chromium) for the dedicated profile."""
    profile_dir = Path(profile_dir).expanduser()
    if profile_dir.is_file():
        name = profile_dir.name.lower()
        if name.startswith("places") or profile_dir.suffix == ".sqlite":
            return profile_dir, "firefox"
        return profile_dir, "chromium"

    candidates: list[tuple[Path, str]] = []
    if browser in ("auto", "firefox"):
        candidates.append((profile_dir / "places.sqlite", "firefox"))
        for p in sorted(profile_dir.glob("*/places.sqlite")):
            candidates.append((p, "firefox"))
    if browser in ("auto", "chromium", "chrome"):
        candidates.append((profile_dir / "History", "chromium"))
        for p in sorted(profile_dir.glob("*/History")):
            candidates.append((p, "chromium"))

    for path, kind in candidates:
        if path.is_file():
            return path, kind
    raise FileNotFoundError(
        f"No browser history database found under {profile_dir}. "
        "Pass --profile-dir pointing at your dedicated Firefox/Chromium profile folder."
    )


def copy_db(db_path: Path) -> tuple[Path, Path]:
    """Copy the SQLite db (+ WAL/SHM sidecars) into a temp dir. Returns (tmpdir, copy)."""
    db_path = Path(db_path)
    tmpdir = Path(tempfile.mkdtemp(prefix="hv-browser-"))
    dest = tmpdir / db_path.name
    shutil.copy2(db_path, dest)
    for suffix in ("-wal", "-shm", "-journal"):
        side = Path(str(db_path) + suffix)
        if side.exists():
            try:
                shutil.copy2(side, Path(str(dest) + suffix))
            except OSError:
                pass
    return tmpdir, dest


def load_state(state_file: Path) -> float:
    try:
        data = json.loads(Path(state_file).read_text(encoding="utf-8"))
        return float(data.get("last_run", 0.0))
    except (OSError, ValueError, TypeError):
        return 0.0


def save_state(state_file: Path, last_run: float) -> None:
    state_file = Path(state_file)
    state_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = state_file.with_suffix(state_file.suffix + ".tmp")
    tmp.write_text(json.dumps({"last_run": float(last_run)}, indent=2), encoding="utf-8")
    tmp.replace(state_file)


def _is_web_url(url: str) -> bool:
    return url.startswith("http://") or url.startswith("https://")


def _extract_firefox(dest: Path, since_unix: float, limit: int) -> list[dict]:
    since_us = int(since_unix * 1_000_000)
    conn = sqlite3.connect(str(dest))
    try:
        rows = conn.execute(
            """SELECT url, title, last_visit_date FROM moz_places
               WHERE last_visit_date IS NOT NULL AND last_visit_date > ?
               ORDER BY last_visit_date ASC LIMIT ?""",
            (since_us, limit),
        ).fetchall()
    finally:
        conn.close()
    out = []
    for url, title, last_visit in rows:
        if not url or not _is_web_url(url):
            continue
        out.append(
            {
                "url": url,
                "title": (title or url).strip(),
                "last_visit": float(last_visit) / 1_000_000.0 if last_visit else None,
            }
        )
    return out


def _extract_chromium(dest: Path, since_unix: float, limit: int) -> list[dict]:
    since_chromium_us = int((since_unix + CHROMIUM_EPOCH_OFFSET) * 1_000_000)
    conn = sqlite3.connect(str(dest))
    try:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(urls)")}
        if not cols:
            return []
        where_hidden = "AND hidden = 0" if "hidden" in cols else ""
        rows = conn.execute(
            f"""SELECT url, title, last_visit_time FROM urls
                WHERE last_visit_time > ? {where_hidden}
                ORDER BY last_visit_time ASC LIMIT ?""",
            (since_chromium_us, limit),
        ).fetchall()
    finally:
        conn.close()
    out = []
    for url, title, last_visit in rows:
        if not url or not _is_web_url(url):
            continue
        out.append(
            {
                "url": url,
                "title": (title or url).strip(),
                "last_visit": (float(last_visit) / 1_000_000.0 - CHROMIUM_EPOCH_OFFSET) if last_visit else None,
            }
        )
    return out


def extract_urls(db_path: Path, browser: str, since_unix: float, limit: int = 500) -> list[dict]:
    """Return web URLs visited after since_unix (oldest first), deduped by URL."""
    dest = Path(db_path)
    if browser == "firefox":
        items = _extract_firefox(dest, since_unix, limit)
    elif browser == "chromium":
        items = _extract_chromium(dest, since_unix, limit)
    else:
        raise ValueError(f"Unsupported browser kind: {browser}")
    seen: set[str] = set()
    deduped: list[dict] = []
    for item in items:
        if item["url"] in seen:
            continue
        seen.add(item["url"])
        deduped.append(item)
    return deduped



_TAILSCALE_CGNAT = ipaddress.ip_network("100.64.0.0/10")


def is_local_hub_url(url: str) -> bool:
    """True for loopback / private / link-local / Tailscale hub URLs only.

    Hostnames are rejected (DNS could resolve anywhere) except localhost
    and *.ts.net (Tailscale Serve names, resolved inside the tailnet).
    """
    parsed = urlparse(url or "")
    if parsed.scheme not in {"http", "https"}:
        return False
    host = (parsed.hostname or "").strip().strip("[]").lower()
    if host in {"localhost", "host.docker.internal"} or host.endswith(".ts.net"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    if ip.is_loopback or ip.is_private or ip.is_link_local:
        return True
    return isinstance(ip, ipaddress.IPv4Address) and ip in _TAILSCALE_CGNAT


def assert_local_hub_url(url: str, *, allow_remote: bool = False) -> None:
    if allow_remote:
        return
    if not is_local_hub_url(url):
        raise ValueError(
            f"Refusing to send browsing history to non-local Hub URL: {url!r}. "
            "Use the Hub's loopback, LAN, or Tailscale address (100.64.0.0/10 "
            "or *.ts.net), or pass --allow-remote if you really mean it."
        )


def post_urls(
    hub_url: str,
    items: list[dict],
    timeout: float = 30.0,
    *,
    token: str | None = None,
    allow_remote: bool = False,
) -> dict:
    assert_local_hub_url(hub_url, allow_remote=allow_remote)
    payload = {
        "sources": [{"url": i["url"], "title": i.get("title") or i["url"]} for i in items],
        "source": "mac-browser",
    }
    body = json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-HealthVault-Token"] = token
    req = urlrequest.Request(
        hub_url.rstrip("/") + "/api/ingest/research",
        data=body,
        headers=headers,
        method="POST",
    )
    with urlrequest.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8") or "{}")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Sync new URLs from a dedicated research browser profile to the HealthVault Hub."
    )
    parser.add_argument(
        "--profile-dir",
        default=os.environ.get("BROWSER_PROFILE_DIR", ""),
        help="Dedicated browser profile directory (or direct path to places.sqlite / History).",
    )
    parser.add_argument(
        "--hub",
        default=os.environ.get("HUB_URL", "http://127.0.0.1:8000"),
        help="HealthVault Hub base URL (Windows Tailscale IP or tailscale serve URL).",
    )
    parser.add_argument(
        "--state",
        default=str(Path.home() / ".healthvault" / "browser_sync_state.json"),
        help="State file remembering the last successful sync time.",
    )
    parser.add_argument("--browser", choices=["auto", "firefox", "chromium", "chrome"], default="auto")
    parser.add_argument("--limit", type=int, default=500)
    parser.add_argument(
        "--first-run-hours",
        type=float,
        default=24.0,
        help="When no state exists yet, only send URLs visited in the last N hours (default 24).",
    )
    parser.add_argument(
        "--token",
        default=os.environ.get("HEALTHVAULT_TOKEN", ""),
        help="HealthVault Hub token (or set HEALTHVAULT_TOKEN). Required when the Hub has a token configured.",
    )
    parser.add_argument(
        "--allow-remote",
        action="store_true",
        help="Allow posting browsing history to a non-local/non-tailnet Hub URL. Off by default; think twice.",
    )
    parser.add_argument("--dry-run", action="store_true", help="Print URLs without posting or updating state.")
    parser.add_argument("--verbose", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not args.profile_dir:
        print("ERROR: --profile-dir (or BROWSER_PROFILE_DIR) is required.", file=sys.stderr)
        return 2

    # Validate the Hub URL before reading any history.
    try:
        assert_local_hub_url(args.hub, allow_remote=args.allow_remote)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    browser = args.browser  # "chrome" is a Chromium profile, handled downstream
    try:
        db_path, kind = find_history_db(Path(args.profile_dir), browser)
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    state_file = Path(args.state).expanduser()
    since = load_state(state_file)
    if since <= 0:
        since = time.time() - args.first_run_hours * 3600.0

    tmpdir: Path | None = None
    try:
        tmpdir, copied = copy_db(db_path)
        items = extract_urls(copied, kind, since, limit=args.limit)
    except sqlite3.Error as exc:
        print(f"ERROR: could not read browser history: {exc}", file=sys.stderr)
        return 1
    finally:
        if tmpdir is not None:
            shutil.rmtree(tmpdir, ignore_errors=True)

    if args.verbose:
        print(f"Found {len(items)} new research URL(s) since {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(since))}")
    if not items:
        if not args.dry_run:
            save_state(state_file, time.time())
        print("No new research URLs.")
        return 0

    if args.dry_run:
        for item in items:
            print(f"{item['url']}\t{item.get('title', '')}")
        return 0

    try:
        result = post_urls(
            args.hub, items, token=args.token or None, allow_remote=args.allow_remote
        )
    except (urlerror.URLError, TimeoutError, OSError, ValueError) as exc:
        print(f"ERROR: could not reach Hub at {args.hub}: {exc}", file=sys.stderr)
        return 1

    created = result.get("created") or []
    skipped = result.get("skipped") or []
    save_state(state_file, time.time())
    print(f"Synced {len(items)} URL(s): {len(created)} new note(s), {len(skipped)} already saved.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
