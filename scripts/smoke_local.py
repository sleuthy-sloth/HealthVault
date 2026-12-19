#!/usr/bin/env python3
"""End-to-end smoke test of the REAL local stack (opt-in, manual/nightly).

The pytest suite mocks Ollama, Whisper, LanceDB and WeasyPrint so CI stays fast.
This script exercises the real paths: it starts a throwaway Hub on a free loopback
port with a temporary vault, then runs

  health + token auth -> text ingest -> photo ingest -> optional voice ingest
  -> graph rebuild -> report generation (Markdown + offline HTML + PDF if present)

Ollama is used for real if it is reachable (LLM/vision), otherwise the
deterministic fallback is exercised and the script says so. No research URLs are
fetched (local-only). Your real vault is never touched. Requires the backend
dependencies in the Python that runs it (or pass --python).

Run from the repo root:

    python scripts/smoke_local.py
    python scripts/smoke_local.py --audio ~/memo.m4a --keep
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
import zlib
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from backup_vault import verify as verify_archive  # noqa: E402  (stdlib-only module)


class SmokeError(RuntimeError):
    pass


def _minimal_png() -> bytes:
    """A valid 1x1 red PNG, built with the standard library only."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(kind + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", crc)

    signature = b"\x89PNG\r\n\x1a\n"
    ihdr = chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
    idat = chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00"))
    return signature + ihdr + idat + chunk(b"IEND", b"")


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _decode(raw: bytes) -> Any:
    try:
        return json.loads(raw.decode("utf-8") or "{}")
    except (ValueError, UnicodeDecodeError):
        return {"raw": raw[:400].decode("utf-8", errors="replace")}


def http_request(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    data: bytes | None = None,
    timeout: float = 180.0,
) -> tuple[int, Any]:
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, _decode(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, _decode(exc.read() or b"")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise SmokeError(f"Could not reach {url}: {exc}") from exc


def http_json(
    url: str,
    *,
    token: str | None = None,
    method: str = "GET",
    body: dict | None = None,
    timeout: float = 180.0,
) -> tuple[int, Any]:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-HealthVault-Token"] = token
    data = json.dumps(body).encode("utf-8") if body is not None else None
    return http_request(url, method=method, headers=headers, data=data, timeout=timeout)


def http_upload(
    url: str,
    *,
    token: str,
    filename: str,
    content: bytes,
    content_type: str,
    note: str = "",
    timeout: float = 300.0,
) -> tuple[int, Any]:
    boundary = "----healthvault" + uuid.uuid4().hex
    parts: list[bytes] = []
    if note:
        parts.append(
            (
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"note\"\r\n\r\n"
                f"{note}\r\n"
            ).encode("utf-8")
        )
    parts.append(
        (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
            f"filename=\"{filename}\"\r\nContent-Type: {content_type}\r\n\r\n"
        ).encode("utf-8")
        + content
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    headers = {
        "Content-Type": f"multipart/form-data; boundary={boundary}",
        "X-HealthVault-Token": token,
    }
    return http_request(
        url, method="POST", headers=headers, data=b"".join(parts), timeout=timeout
    )


def _wait_for_hub(
    base: str, token: str, proc: subprocess.Popen, log_path: Path, timeout: float
) -> dict:
    deadline = time.time() + timeout
    last_error = "no response"
    while time.time() < deadline:
        if proc.poll() is not None:
            raise SmokeError(
                f"Hub exited early with code {proc.returncode}.\n{_tail(log_path)}"
            )
        try:
            status, data = http_json(f"{base}/api/health", token=token, timeout=5.0)
            if status == 200 and isinstance(data, dict):
                return data
            last_error = f"HTTP {status}"
        except SmokeError as exc:
            last_error = str(exc)
        time.sleep(0.5)
    raise SmokeError(f"Hub did not become ready in {timeout:.0f}s ({last_error}).\n{_tail(log_path)}")


def _tail(path: Path, limit: int = 4000) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "(no log)"
    return text[-limit:] if len(text) > limit else text


def run_smoke(args: argparse.Namespace) -> int:
    python = args.python or sys.executable
    port = args.port or _free_port()
    base = f"http://127.0.0.1:{port}"
    token = secrets.token_urlsafe(24)
    tmpdir = Path(tempfile.mkdtemp(prefix="healthvault-smoke-"))
    vault = tmpdir / "SmokeVault"
    log_path = tmpdir / "hub.log"
    proc: subprocess.Popen | None = None
    log = None
    results: list[tuple[str, str, str]] = []

    def record(name: str, status: str, detail: str = "") -> None:
        results.append((name, status, detail))
        print(f"[{status}] {name}" + (f": {detail}" if detail else ""))

    try:
        env = os.environ.copy()
        env.update(
            {
                "VAULT_PATH": str(vault),
                "LANCEDB_PATH": str(tmpdir / "_data" / "lancedb"),
                "GRAPH_DB_PATH": str(tmpdir / "_data" / "graph.db"),
                "API_HOST": "127.0.0.1",
                "API_PORT": str(port),
                "HEALTHVAULT_TOKEN": token,
                "WATCHER_ENABLED": "false",
                "HEALTHVAULT_GRAPH_AUTOREBUILD": "0",
                "HEALTHVAULT_RESEARCH_FETCH": "0",
                "PYTHONUNBUFFERED": "1",
            }
        )
        log = log_path.open("wb")
        proc = subprocess.Popen(
            [
                python,
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
            ],
            cwd=str(REPO_ROOT / "backend"),
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )

        health = _wait_for_hub(base, token, proc, log_path, args.timeout)
        record("hub health", "PASS", f"{base} (temp vault: {vault})")
        if health.get("local_only") is not True:
            record("local_only flag", "FAIL", f"expected true, got {health.get('local_only')!r}")
        else:
            record("local_only flag", "PASS", "health reports local_only=true")

        status, _ = http_json(f"{base}/api/health")  # no token
        if status in (401, 403):
            record("token auth", "PASS", f"request without token -> HTTP {status}")
        else:
            record("token auth", "FAIL", f"expected 401/403 without token, got HTTP {status}")

        ollama_ok = bool((health.get("ollama") or {}).get("available"))

        # --- text ingest ----------------------------------------------------
        status, ingest = http_json(
            f"{base}/api/ingest/text",
            token=token,
            method="POST",
            body={
                "text": "Smoke test: tingling in left fingers and flushed cheeks after lunch."
            },
        )
        if status != 200 or not isinstance(ingest, dict) or not ingest.get("id"):
            record("text ingest", "FAIL", f"HTTP {status}: {ingest}")
            return 1
        note_file = vault / str(ingest.get("path", ""))
        if not note_file.is_file():
            record("text ingest", "FAIL", f"note not found at {note_file}")
        elif not ingest.get("clinical_terms"):
            record("text ingest", "FAIL", "note created but no clinical terms (fallback failed)")
        else:
            record(
                "text ingest",
                "PASS",
                f"{ingest['path']} · terms: {len(ingest['clinical_terms'])} · "
                f"source: {ingest.get('clinical_source')}",
            )

        if ollama_ok:
            if ingest.get("clinical_source") == "llm":
                record("LLM extraction (Ollama)", "PASS", "terms came from the local LLM")
            else:
                record(
                    "LLM extraction (Ollama)",
                    "WARN",
                    "Ollama is up but the deterministic fallback was used (model missing/error?)",
                )
        else:
            record("LLM extraction (Ollama)", "SKIP", "Ollama not reachable; fallback used")

        # --- photo ingest (real magic-byte sniffing + vision if available) ---
        status, photo = http_upload(
            f"{base}/api/ingest/photo",
            token=token,
            filename="smoke.png",
            content=_minimal_png(),
            content_type="image/png",
            note="smoke test photo of a red patch",
        )
        if status != 200 or not isinstance(photo, dict) or not photo.get("id"):
            record("photo ingest", "FAIL", f"HTTP {status}: {photo}")
        elif not (vault / str(photo.get("media", ""))).is_file():
            record("photo ingest", "FAIL", "media copy missing from 03_Media/")
        else:
            uses_vision = "vision" in str(photo.get("clinical_source", "")) or (
                photo.get("description")
                and "Photo saved:" not in str(photo.get("description"))
            )
            record(
                "photo ingest",
                "PASS",
                f"{photo['path']} · media: {photo.get('media')} · "
                f"{'vision description' if uses_vision and ollama_ok else 'fallback description'}",
            )
        if not ollama_ok:
            record("vision description (Ollama)", "SKIP", "Ollama not reachable; fallback used")

        # --- optional voice ingest (real faster-whisper) --------------------
        if args.audio:
            audio = Path(args.audio).expanduser()
            if not audio.is_file():
                record("voice ingest", "FAIL", f"audio file not found: {audio}")
            else:
                status, voice = http_upload(
                    f"{base}/api/ingest/voice",
                    token=token,
                    filename=audio.name,
                    content=audio.read_bytes(),
                    content_type="application/octet-stream",
                )
                if status == 200 and isinstance(voice, dict) and voice.get("id"):
                    record("voice ingest", "PASS", f"{voice['path']} · transcript length {len(str(voice.get('transcript') or ''))}")
                elif status == 503:
                    record("voice ingest", "FAIL", f"HTTP 503 (faster-whisper missing?): {voice}")
                else:
                    record("voice ingest", "FAIL", f"HTTP {status}: {voice}")
        else:
            record("voice ingest", "SKIP", "pass --audio <file> to exercise faster-whisper")

        # --- graph rebuild --------------------------------------------------
        status, rebuild = http_json(
            f"{base}/api/graph/rebuild", token=token, method="POST", body={}
        )
        if status != 200 or int((rebuild or {}).get("nodes") or 0) < 1:
            record("graph rebuild", "FAIL", f"HTTP {status}: {rebuild}")
        else:
            record(
                "graph rebuild",
                "PASS",
                f"nodes={rebuild.get('nodes')} explicit={rebuild.get('explicit')} "
                f"temporal={rebuild.get('temporal')} semantic={rebuild.get('semantic')}",
            )

        # --- provider report (Markdown + offline HTML + PDF if WeasyPrint) ---
        provider_dir = vault / "05_Providers"
        provider_dir.mkdir(parents=True, exist_ok=True)
        (provider_dir / "dr-smoke-test.md").write_text(
            "---\n"
            "id: prov_smoke\n"
            "type: provider\n"
            'name: "Dr. Smoke Test"\n'
            'specialty: "Neurology"\n'
            "last_visit: 2020-01-01\n"
            "next_visit: 2030-01-01\n"
            "focus_areas: []\n"
            "---\n\nSmoke test provider.\n",
            encoding="utf-8",
        )
        status, report = http_json(
            f"{base}/api/reports/generate/prov_smoke", token=token, method="POST", body={}
        )
        if status != 200 or not isinstance(report, dict):
            record("report generate", "FAIL", f"HTTP {status}: {report}")
            return 1
        md_file = vault / str(report.get("markdown_path", ""))
        html_file = vault / str(report.get("html_path") or "")
        md_ok = md_file.is_file() and "not a medical diagnosis" in md_file.read_text(
            encoding="utf-8", errors="replace"
        )
        record(
            "report Markdown",
            "PASS" if md_ok else "FAIL",
            str(report.get("markdown_path")),
        )
        if report.get("html_path") and html_file.is_file():
            html_text = html_file.read_text(encoding="utf-8", errors="replace")
            html_ok = (
                "Content-Security-Policy" in html_text
                and "<details" in html_text
                and "<script" not in html_text.lower()
            )
            record(
                "report offline HTML",
                "PASS" if html_ok else "FAIL",
                str(report.get("html_path")),
            )
        else:
            record("report offline HTML", "FAIL", "html_path missing or file not written")

        if report.get("pdf_path") and (vault / str(report["pdf_path"])).is_file():
            record("report PDF", "PASS", str(report["pdf_path"]))
        elif "WeasyPrint" in str(report.get("warning") or ""):
            record("report PDF", "SKIP", "WeasyPrint not installed on this Python")
        else:
            record("report PDF", "FAIL", f"no PDF: {report.get('warning')}")

        failed = [r for r in results if r[1] == "FAIL"]
        print()
        print(
            f"Smoke summary: {len([r for r in results if r[1] == 'PASS'])} passed, "
            f"{len(failed)} failed, {len([r for r in results if r[1] == 'SKIP'])} skipped, "
            f"{len([r for r in results if r[1] == 'WARN'])} warnings"
        )
        if args.keep:
            print(f"Kept temp dir: {tmpdir}")
        return 1 if failed else 0
    except SmokeError as exc:
        print(f"SMOKE ERROR: {exc}", file=sys.stderr)
        if args.keep:
            print(f"Kept temp dir: {tmpdir}")
        return 1
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
        if log is not None:
            log.close()
        if not args.keep:
            shutil.rmtree(tmpdir, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Real-stack smoke test for HealthVault.")
    parser.add_argument("--audio", default=None, help="Optional audio file for the voice path")
    parser.add_argument("--keep", action="store_true", help="Keep the temp vault and Hub log")
    parser.add_argument("--python", default=None, help="Python used to start uvicorn (default: this one)")
    parser.add_argument("--port", type=int, default=0, help="Hub port (default: a free loopback port)")
    parser.add_argument("--timeout", type=float, default=60.0, help="Seconds to wait for Hub health")
    args = parser.parse_args(argv)
    _ = verify_archive  # re-exported helper; keeps docs/BACKUP.md verify one import away
    return run_smoke(args)


if __name__ == "__main__":
    sys.exit(main())
