#!/usr/bin/env python3
"""MacBook research browser daemon.

Every 15 minutes (via launchd): reads a DEDICATED research browser profile's
history SQLite database and bookmarks (Chrome ``Bookmarks`` JSON / Firefox
``moz_bookmarks``; never general browsing), copies the database to a temp path
to avoid lock errors, extracts URLs visited/bookmarked since the last run,
and POSTs them to the Windows Hub's /api/ingest/research endpoint over
Tailscale, in batches, advancing the state file after each successful batch
(never jumping it to "now" past unprocessed items).

URL hygiene before anything is sent: query strings and fragments are
stripped (they routinely carry session/search tokens), and a default
denylist drops banking, patient-portal, mail, and password-manager domains.
Override with --allow-domain/--deny-domain (repeatable) or the
HEALTHVAULT_ALLOW_DOMAINS / HEALTHVAULT_DENY_DOMAINS env vars
(comma-separated); --no-default-denylist turns the defaults off.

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
from urllib.parse import urlparse, urlunparse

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


# --------------------------------------------------------------------------
# URL hygiene: strip query/fragment, denylist sensitive domains
# --------------------------------------------------------------------------

#: Hostname keywords dropped by default (banking, patient portals, mail,
#: password managers, identity/login). Substring match on the hostname;
#: an --allow-domain match overrides the denylist.
DEFAULT_DENY_KEYWORDS = (
    # banking / finance
    "bank", "banking", "creditunion", "chase.com", "wellsfargo", "bankofamerica",
    "citi.com", "capitalone", "paypal", "venmo", "fidelity", "schwab",
    "vanguard", "coinbase", "robinhood", "americanexpress", "discover.com",
    # patient portals / health accounts
    "mychart", "patientportal", "patient-portal", "myhealth", "healthportal",
    "followmyhealth", "athenahealth", "epic.com", "optum", "cigna", "aetna",
    "anthem", "kaiserpermanente", "bcbs", "uhc.com", "unitedhealthcare",
    # mail
    "mail.", "gmail", "outlook", "protonmail", "proton.me", "icloud.com",
    "yahoo.com", "fastmail", "zoho.com",
    # password managers / identity / login
    "1password", "lastpass", "bitwarden", "dashlane", "keepass", "okta",
    "auth0", "accounts.google", "appleid", "login.", "signin", "sign-in",
    "sso.", "auth.",
)


def clean_url(url: str) -> str:
    """Strip query string, fragment, and any embedded credentials."""
    parsed = urlparse((url or "").strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return ""
    host = parsed.hostname
    netloc = f"[{host}]" if ":" in host and not host.startswith("[") else host
    if parsed.port:
        netloc = f"{netloc}:{parsed.port}"
    return urlunparse((parsed.scheme, netloc, parsed.path or "/", "", "", ""))


def _domain_matches(host: str, patterns) -> bool:
    host = (host or "").lower()
    for pattern in patterns or ():
        pat = str(pattern).strip().lower().lstrip(".")
        if pat and (host == pat or host.endswith("." + pat) or pat in host):
            return True
    return False


def is_denied_url(url: str, *, allow=(), deny=(), use_default_denylist: bool = True) -> bool:
    host = (urlparse(url or "").hostname or "").lower()
    if not host:
        return True
    if _domain_matches(host, allow):
        return False
    if _domain_matches(host, deny):
        return True
    if use_default_denylist and any(keyword in host for keyword in DEFAULT_DENY_KEYWORDS):
        return True
    return False


def filter_items(items, *, allow=(), deny=(), use_default_denylist: bool = True):
    """Clean + denylist-filter + dedupe items. Returns (kept, dropped_count).

    Every input item is considered processed by the caller (state may
    advance past dropped items — they were deliberately not sent).
    """
    kept: list[dict] = []
    seen: set[str] = set()
    dropped = 0
    for item in items:
        cleaned = clean_url(str(item.get("url") or ""))
        if not cleaned or cleaned in seen or is_denied_url(
            cleaned, allow=allow, deny=deny, use_default_denylist=use_default_denylist
        ):
            dropped += 1
            continue
        seen.add(cleaned)
        kept.append({**item, "url": cleaned})
    return kept, dropped


# --------------------------------------------------------------------------
# Bookmarks (Chrome Bookmarks JSON / Firefox moz_bookmarks), stdlib only
# --------------------------------------------------------------------------


def _chrome_bookmark_items(node, out: list[dict]) -> None:
    if isinstance(node, dict):
        if node.get("type") == "url" and node.get("url"):
            date_added = node.get("date_added")
            try:
                ts = float(date_added) / 1_000_000.0 - CHROMIUM_EPOCH_OFFSET if date_added else None
            except (TypeError, ValueError):
                ts = None
            out.append(
                {
                    "url": str(node["url"]),
                    "title": str(node.get("name") or node["url"]).strip(),
                    "last_visit": ts,
                }
            )
        for child in node.get("children") or []:
            _chrome_bookmark_items(child, out)
        for value in node.values():
            if isinstance(value, dict) and value is not node:
                _chrome_bookmark_items(value, out)


def extract_chrome_bookmarks(bookmarks_file: Path, since_unix: float, limit: int = 500) -> list[dict]:
    try:
        data = json.loads(Path(bookmarks_file).read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return []
    items: list[dict] = []
    _chrome_bookmark_items(data.get("roots") or data, items)
    items = [
        i for i in items
        if _is_web_url(i["url"]) and i["last_visit"] is not None and i["last_visit"] > since_unix
    ]
    items.sort(key=lambda i: i["last_visit"])
    return items[:limit]


def extract_firefox_bookmarks(dest: Path, since_unix: float, limit: int = 500) -> list[dict]:
    """Bookmarks from a copied places.sqlite (moz_bookmarks joined to places)."""
    since_us = int(since_unix * 1_000_000)
    conn = sqlite3.connect(str(dest))
    try:
        tables = {row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )}
        if "moz_bookmarks" not in tables or "moz_places" not in tables:
            return []
        rows = conn.execute(
            """SELECT p.url, COALESCE(b.title, p.title), b.dateAdded
               FROM moz_bookmarks b JOIN moz_places p ON p.id = b.fk
               WHERE b.type = 1 AND b.dateAdded IS NOT NULL AND b.dateAdded > ?
               ORDER BY b.dateAdded ASC LIMIT ?""",
            (since_us, limit),
        ).fetchall()
    except sqlite3.Error:
        return []
    finally:
        conn.close()
    return [
        {
            "url": url,
            "title": (title or url).strip(),
            "last_visit": float(date_added) / 1_000_000.0 if date_added else None,
        }
        for url, title, date_added in rows
        if url and _is_web_url(url)
    ]


def find_bookmarks_file(profile_dir: Path, history_db: Path) -> Path | None:
    """Locate the Chrome ``Bookmarks`` JSON near the profile/history file."""
    candidates = [
        Path(profile_dir).expanduser() / "Bookmarks",
        Path(history_db).parent / "Bookmarks",
    ]
    candidates += sorted(Path(profile_dir).expanduser().glob("*/Bookmarks"))
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def extract_bookmarks(
    profile_dir: Path,
    history_db: Path,
    copied_db: Path,
    kind: str,
    since_unix: float,
    limit: int = 500,
) -> list[dict]:
    if kind == "firefox":
        return extract_firefox_bookmarks(copied_db, since_unix, limit)
    bookmarks_file = find_bookmarks_file(profile_dir, history_db)
    if bookmarks_file is None:
        return []
    return extract_chrome_bookmarks(bookmarks_file, since_unix, limit)


# --------------------------------------------------------------------------
# Batched posting with per-batch state advancement
# --------------------------------------------------------------------------


def process_batches(
    items: list[dict],
    post_fn,
    state_file: Path,
    *,
    batch_size: int = 100,
    allow=(),
    deny=(),
    use_default_denylist: bool = True,
) -> dict:
    """Post items in batches, advancing state after each successful batch.

    State advances to the newest ``last_visit`` in the batch just processed
    (including denylist-dropped items) — never to "now", so items beyond
    the per-run cap or visited during the run are picked up next run. If a
    batch fails, the exception propagates with state left at the last
    successful batch, so the remainder is retried next run.
    """
    batch_size = max(1, int(batch_size))
    totals = {"posted": 0, "created": 0, "skipped": 0, "dropped": 0, "batches": 0}
    for start in range(0, len(items), batch_size):
        batch = items[start : start + batch_size]
        kept, dropped = filter_items(
            batch, allow=allow, deny=deny, use_default_denylist=use_default_denylist
        )
        totals["dropped"] += dropped
        if kept:
            result = post_fn(kept)
            totals["posted"] += len(kept)
            totals["created"] += len(result.get("created") or [])
            totals["skipped"] += len(result.get("skipped") or [])
        totals["batches"] += 1
        stamps = [float(i["last_visit"]) for i in batch if i.get("last_visit")]
        if stamps:
            save_state(state_file, max(stamps))
    return totals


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
    timeout: float = 120.0,  # Hub fetches each new URL (bounded, concurrent)
    *,
    token: str | None = None,
    allow_remote: bool = False,
    allow=(),
    deny=(),
    use_default_denylist: bool = True,
) -> dict:
    assert_local_hub_url(hub_url, allow_remote=allow_remote)
    # Defence in depth: strip query/fragment + denylist again at send time,
    # even if the caller already filtered.
    items, _dropped = filter_items(
        items, allow=allow, deny=deny, use_default_denylist=use_default_denylist
    )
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
    parser.add_argument(
        "--limit", type=int, default=500,
        help="Max items processed per run (backlog continues next run; state only "
        "advances past processed batches).",
    )
    parser.add_argument("--batch-size", type=int, default=100, help="Items per POST batch (default 100).")
    parser.add_argument(
        "--include-bookmarks", action=argparse.BooleanOptionalAction, default=True,
        help="Also sync new bookmarks (Chrome Bookmarks JSON / Firefox moz_bookmarks). Default on; --no-include-bookmarks to disable.",
    )
    parser.add_argument(
        "--allow-domain", action="append", default=[],
        help="Domain/keyword always allowed (overrides denylist). Repeatable; or HEALTHVAULT_ALLOW_DOMAINS=a.com,b.com.",
    )
    parser.add_argument(
        "--deny-domain", action="append", default=[],
        help="Extra domain/keyword to drop. Repeatable; or HEALTHVAULT_DENY_DOMAINS=a.com,b.com.",
    )
    parser.add_argument(
        "--no-default-denylist", action="store_true",
        help="Disable the default banking/portal/mail/password-manager denylist.",
    )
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

    allow = list(args.allow_domain) + [
        d.strip() for d in os.environ.get("HEALTHVAULT_ALLOW_DOMAINS", "").split(",") if d.strip()
    ]
    deny = list(args.deny_domain) + [
        d.strip() for d in os.environ.get("HEALTHVAULT_DENY_DOMAINS", "").split(",") if d.strip()
    ]
    use_default_denylist = not args.no_default_denylist

    tmpdir: Path | None = None
    try:
        tmpdir, copied = copy_db(db_path)
        items = extract_urls(copied, kind, since, limit=args.limit)
        if args.include_bookmarks:
            items += extract_bookmarks(
                Path(args.profile_dir), db_path, copied, kind, since, limit=args.limit
            )
    except sqlite3.Error as exc:
        print(f"ERROR: could not read browser history: {exc}", file=sys.stderr)
        return 1
    finally:
        if tmpdir is not None:
            shutil.rmtree(tmpdir, ignore_errors=True)

    # Oldest first, deduped by raw URL, capped per run: the remainder is a
    # backlog for the next run because state only advances per batch.
    items.sort(key=lambda i: i.get("last_visit") or 0.0)
    seen: set[str] = set()
    unique: list[dict] = []
    for item in items:
        if item["url"] in seen:
            continue
        seen.add(item["url"])
        unique.append(item)
    items = unique[: max(0, args.limit)]

    if args.verbose:
        print(f"Found {len(items)} new research URL(s) since {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(since))}")
    if not items:
        # Do not advance state to "now": an item visited during this run
        # must not be skipped. Re-querying the same window is harmless.
        print("No new research URLs.")
        return 0

    if args.dry_run:
        kept, dropped = filter_items(
            items, allow=allow, deny=deny, use_default_denylist=use_default_denylist
        )
        for item in kept:
            print(f"{item['url']}\t{item.get('title', '')}")
        if dropped:
            print(f"({dropped} URL(s) dropped by denylist / cleaning)", file=sys.stderr)
        return 0

    def _post(batch: list[dict]) -> dict:
        return post_urls(
            args.hub,
            batch,
            token=args.token or None,
            allow_remote=args.allow_remote,
            allow=allow,
            deny=deny,
            use_default_denylist=use_default_denylist,
        )

    try:
        totals = process_batches(
            items,
            _post,
            state_file,
            batch_size=args.batch_size,
            allow=allow,
            deny=deny,
            use_default_denylist=use_default_denylist,
        )
    except (urlerror.URLError, TimeoutError, OSError, ValueError) as exc:
        print(
            f"ERROR: could not reach Hub at {args.hub}: {exc} "
            "(state left at last successful batch; remainder retries next run)",
            file=sys.stderr,
        )
        return 1

    print(
        f"Synced {totals['posted']} URL(s) in {totals['batches']} batch(es): "
        f"{totals['created']} new note(s), {totals['skipped']} already saved, "
        f"{totals['dropped']} dropped by denylist/cleaning."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
