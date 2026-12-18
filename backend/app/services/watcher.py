"""Watchdog daemon for HealthVault/00_Inbox: auto-process new dumps.

Data-loss guards:

- **Initial scan**: files already sitting in the inbox at startup are
  processed, not just files that arrive while the watcher is running.
- **Write stability**: a file is only processed once its size+mtime are
  unchanged across two checks ``stability_interval`` seconds apart, so a
  half-copied voice memo is never transcribed/truncated.
- **Retry with backoff**: transient failures are retried (default 3
  attempts); a file that still fails is left in the inbox, never deleted.
- **Content-hash idempotency**: a SHA-256 ledger
  (``_system/.processed_hashes.json``) records processed content, so the
  same bytes dropped twice — under any name, or re-reported by duplicate
  filesystem events — are processed once. Duplicates are archived to
  ``00_Inbox/_processed/`` and logged, not re-ingested and not deleted.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Callable, Sequence

from ..config import Settings
from .pipeline import AUDIO_EXTS, IMAGE_EXTS, TEXT_EXTS, process_inbox_file
from .vault import INBOX_DIR, SYSTEM_DIR, atomic_write_text, unique_path

log = logging.getLogger("healthvault.watcher")
SUPPORTED = AUDIO_EXTS | IMAGE_EXTS | TEXT_EXTS

LEDGER_NAME = ".processed_hashes.json"


def content_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class InboxWatcher:
    """Processes file drop-in events in 00_Inbox with a small debounce."""

    def __init__(
        self,
        settings: Settings,
        *,
        llm: Any | None = None,
        process_fn: Callable[..., dict] | None = None,
        retry_delays: Sequence[float] = (2.0, 5.0),
        stability_interval: float = 0.5,
        stability_checks: int = 20,
        debounce: float = 1.5,
        sleep_fn: Callable[[float], None] = time.sleep,
        ledger_path: Path | None = None,
        initial_scan: bool = True,
    ) -> None:
        self.settings = settings
        self.llm = llm
        self.inbox = Path(settings.vault) / INBOX_DIR
        self._process_fn = process_fn or process_inbox_file
        # len(retry_delays) + 1 attempts total (default: 3).
        self.retry_delays = tuple(retry_delays)
        self.stability_interval = stability_interval
        self.stability_checks = max(1, stability_checks)
        self.debounce = debounce
        self._sleep = sleep_fn
        self.ledger_path = ledger_path or (
            Path(settings.vault) / SYSTEM_DIR / LEDGER_NAME
        )
        self.initial_scan = initial_scan
        self._observer: Any | None = None
        self._pending: dict[str, threading.Timer] = {}
        self._lock = threading.Lock()
        self._process_lock = threading.Lock()
        self._ledger_lock = threading.Lock()

    @property
    def running(self) -> bool:
        return self._observer is not None and self._observer.is_alive()

    def start(self) -> None:
        if self.running:
            return
        self.inbox.mkdir(parents=True, exist_ok=True)
        try:
            from watchdog.events import FileSystemEventHandler
            from watchdog.observers import Observer
        except ImportError:
            log.warning(
                "watchdog is not installed; running one initial inbox scan only"
            )
            if self.initial_scan:
                self.scan_existing()
            return

        watcher = self

        class Handler(FileSystemEventHandler):
            def on_any_event(self, event):  # noqa: D401
                if getattr(event, "is_directory", False) or getattr(event, "event_type", "") == "deleted":
                    return
                src = getattr(event, "dest_path", None) or getattr(event, "src_path", None)
                if src:
                    watcher._schedule(Path(src))

        observer = Observer()
        observer.daemon = True
        observer.schedule(Handler(), str(self.inbox), recursive=False)
        observer.start()
        self._observer = observer
        log.info("Watching %s for new health notes", self.inbox)
        if self.initial_scan:
            self.scan_existing()

    def stop(self) -> None:
        with self._lock:
            for timer in self._pending.values():
                timer.cancel()
            self._pending.clear()
        if self._observer is not None:
            self._observer.stop()
            try:
                self._observer.join(timeout=2)
            except RuntimeError:
                pass
            self._observer = None

    def scan_existing(self) -> list[Path]:
        """Schedule every supported file already in the inbox (startup)."""
        self.inbox.mkdir(parents=True, exist_ok=True)
        scheduled: list[Path] = []
        for path in sorted(self.inbox.iterdir()):
            if path.is_file() and self._supported(path):
                self._schedule(path)
                scheduled.append(path)
        if scheduled:
            log.info("Initial inbox scan scheduled %d file(s)", len(scheduled))
        return scheduled

    def _supported(self, path: Path) -> bool:
        return (
            not path.name.startswith(".")
            and path.suffix.lower() in SUPPORTED
            and path.parent == self.inbox
        )

    def _schedule(self, path: Path) -> None:
        if not self._supported(path):
            return
        key = str(path)
        with self._lock:
            old = self._pending.pop(key, None)
            if old is not None:
                old.cancel()
            timer = threading.Timer(self.debounce, self._process, args=(path,))
            timer.daemon = True
            self._pending[key] = timer
        timer.start()

    # --- hash ledger --------------------------------------------------------
    def _load_ledger(self) -> dict[str, dict]:
        try:
            data = json.loads(self.ledger_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _ledger_seen(self, digest: str) -> bool:
        with self._ledger_lock:
            return digest in self._load_ledger()

    def _ledger_record(self, digest: str, path: Path, result: dict) -> None:
        with self._ledger_lock:
            ledger = self._load_ledger()
            ledger[digest] = {
                "name": path.name,
                "processed_at": dt.datetime.now().replace(microsecond=0).isoformat(),
                "result_path": result.get("path") if isinstance(result, dict) else None,
            }
            try:
                atomic_write_text(
                    self.ledger_path,
                    json.dumps(ledger, indent=1, sort_keys=True) + "\n",
                )
            except OSError:
                log.exception("Could not write processed-hash ledger %s", self.ledger_path)

    # --- processing ---------------------------------------------------------
    def _wait_stable(self, path: Path) -> bool:
        """True once size+mtime are unchanged across two checks."""
        try:
            stat = path.stat()
        except OSError:
            return False
        previous = (stat.st_size, stat.st_mtime_ns)
        for _ in range(self.stability_checks):
            self._sleep(self.stability_interval)
            try:
                stat = path.stat()
            except OSError:
                return False
            current = (stat.st_size, stat.st_mtime_ns)
            if current == previous:
                return True
            previous = current
        log.warning("Inbox file %s still changing; leaving it for a later event", path)
        return False

    def _archive_duplicate(self, path: Path) -> None:
        processed = self.inbox / "_processed"
        processed.mkdir(parents=True, exist_ok=True)
        try:
            shutil.move(str(path), str(unique_path(processed / path.name)))
        except OSError:
            log.exception("Could not archive duplicate inbox file %s", path)

    def _process(self, path: Path) -> str:
        """Process one inbox file. Returns a status string (for tests/logs)."""
        with self._lock:
            self._pending.pop(str(path), None)
        # Serialize processing so duplicate events for the same content
        # cannot race past the ledger check.
        with self._process_lock:
            if not path.exists() or not path.is_file():
                return "missing"
            if not self._wait_stable(path):
                return "unstable" if path.exists() else "missing"
            try:
                digest = content_hash(path)
            except OSError:
                log.exception("Could not hash inbox file %s", path)
                return "failed"
            if self._ledger_seen(digest):
                log.info(
                    "Skipping duplicate inbox file %s (content already processed)",
                    path.name,
                )
                self._archive_duplicate(path)
                return "duplicate"

            attempts = len(self.retry_delays) + 1
            for attempt in range(1, attempts + 1):
                try:
                    result = self._process_fn(self.settings, path, llm=self.llm)
                except Exception:
                    if attempt < attempts:
                        delay = self.retry_delays[attempt - 1]
                        log.warning(
                            "Processing %s failed (attempt %d/%d); retrying in %ss",
                            path.name,
                            attempt,
                            attempts,
                            delay,
                            exc_info=True,
                        )
                        self._sleep(delay)
                        continue
                    # Never delete: leave the file in the inbox so a later
                    # event/restart (or manual fix) can retry it.
                    log.exception(
                        "Failed to process inbox file %s after %d attempts; "
                        "leaving it in the inbox",
                        path,
                        attempts,
                    )
                    return "failed"
                self._ledger_record(digest, path, result or {})
                log.info(
                    "Processed inbox file %s -> %s",
                    path.name,
                    (result or {}).get("path"),
                )
                return "processed"
            return "failed"  # pragma: no cover - loop always returns
