"""Watchdog daemon for HealthVault/00_Inbox: auto-process new dumps."""
from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any

from ..config import Settings
from .pipeline import AUDIO_EXTS, IMAGE_EXTS, TEXT_EXTS, process_inbox_file
from .vault import INBOX_DIR

log = logging.getLogger("healthvault.watcher")
SUPPORTED = AUDIO_EXTS | IMAGE_EXTS | TEXT_EXTS


class InboxWatcher:
    """Processes file drop-in events in 00_Inbox with a small debounce."""

    def __init__(self, settings: Settings, *, llm: Any | None = None) -> None:
        self.settings = settings
        self.llm = llm
        self.inbox = Path(settings.vault) / INBOX_DIR
        self._observer: Any | None = None
        self._pending: dict[str, threading.Timer] = {}
        self._lock = threading.Lock()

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
            log.warning("watchdog is not installed; inbox watcher disabled")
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

    def _schedule(self, path: Path) -> None:
        if path.name.startswith(".") or path.suffix.lower() not in SUPPORTED:
            return
        if path.parent.name == "_processed" or path.parent != self.inbox:
            return
        key = str(path)
        with self._lock:
            old = self._pending.pop(key, None)
            if old is not None:
                old.cancel()
            timer = threading.Timer(1.5, self._process, args=(path,))
            timer.daemon = True
            self._pending[key] = timer
        timer.start()

    def _process(self, path: Path) -> None:
        with self._lock:
            self._pending.pop(str(path), None)
        try:
            if not path.exists() or not path.is_file():
                return
            result = process_inbox_file(self.settings, path, llm=self.llm)
            log.info("Processed inbox file %s -> %s", path.name, result.get("path"))
        except Exception:
            log.exception("Failed to process inbox file %s", path)
