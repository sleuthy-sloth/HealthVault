# Architecture (Hub & Spoke, local-first)

```
iPhone (Shortcuts) ─┐                         ┌─ Obsidian Sync (E2EE) ── all devices
MacBook (daemon)   ──┼── Tailscale (WireGuard) ┤
iPad (Mind Map /   ──┘        │                └─ HealthVault/ vault (Markdown + YAML)
  Exam Room Mode)             ▼
                 Windows Hub: FastAPI :8000
                 ├─ services/vault.py        Markdown + frontmatter I/O, slugs, ids
                 ├─ services/llm.py          Ollama client + local-host guard
                 ├─ services/terminology.py  non-diagnostic term hints + offline fallback
                 ├─ services/whisper_svc.py  faster-whisper transcription (lazy)
                 ├─ services/vector_store.py LanceDB embeddings (lazy)
                 ├─ services/graph_store.py  SQLite graph: explicit/temporal/semantic edges
                 ├─ services/report_generator.py  .md + PDF Provider Update Reports
                 ├─ services/calendar_sync.py     read-only ICS (RRULE/TZID) -> provider dates
                 ├─ services/caldav_sync.py   optional read-only CalDAV fetch (app password in .env)
                 ├─ services/pipeline.py     ingest text/voice/photo/research + deterministic links
                 ├─ services/watcher.py      watchdog on 00_Inbox/
                 ├─ services/search.py       local vault text search (snippets + highlight spans)
                 ├─ services/timeline.py     local vault timeline (severity points + med markers)
                 ├─ services/wallet_card.py  local emergency card data (active meds, allergies, contacts, providers)
                 ├─ services/adherence.py    local medication adherence check-ins in med frontmatter
                 ├─ api/*                    health, ingest, graph, notes, reports, media, calendar, auth, search, timeline, card, adherence
                 └─ scripts/backup_vault.py  vault backup / restore / list (docs/BACKUP.md)
```

## Data flow

1. **Capture** — text/voice/photo via the UI, iPhone Shortcuts (`/api/ingest/*`), or a file dropped into `00_Inbox/` (watcher). Uploads are size-capped, magic-byte sniffed, and quarantined under `00_Inbox/_failed/` if ingest fails, so an accepted recording/photo is never deleted. The only outbound call is the bounded, SSRF-guarded research-URL fetch described in SPEC §4 (disable with `HEALTHVAULT_RESEARCH_FETCH=0`).
2. **Structure** — Whisper → transcript; vision model → objective description; LLM → JSON symptom fields with allowlisted clinical terminology hints; deterministic fallback if Ollama or an extra is missing. The result is a Markdown note in `01_Symptoms/` with YAML frontmatter, deterministic `related_meds`/`related_research` links, and the source media copied to `03_Media/YYYY-MM/`. Severity and terms can be corrected later via `PATCH /api/notes/{id}`.
3. **Index** — each symptom/research note is embedded (`nomic-embed-text`) and stored in the LanceDB table `notes`.
4. **Graph rebuild** (`POST /api/graph/rebuild`, also auto-triggered debounced after ingest) — rebuilds the SQLite graph from the vault with replace semantics (deleted notes/vectors are pruned):
   - `explicit` edges from `related_meds` / `related_research` and body `[[wikilinks]]`;
   - `temporal` edges for symptoms within 72 h **after** a medication changelog entry;
   - `semantic` edges for symptoms ↔ research above a cosine-similarity threshold, labeled with a one-sentence LLM "why relevant" (fallback: similarity score), capped per rebuild round-robin;
   - `media` edges for linked photos.
5. **Generate report** (`POST /api/reports/generate/{provider_id}`) — collects symptoms, severity trend, medication changes, photos, and relevant research since the provider's `last_visit`; writes `06_Reports/YYYY-MM-DD-<provider>-update.md`, a print-ready `.pdf` (WeasyPrint, if installed), and a self-contained offline `.html` (inline CSS, no scripts/network, CSP meta allowing only inline styles and `data:` images, scripts drawer in `<details>`) with the disclaimer. With the per-report embed toggle on (default), photos linked from symptoms since the last visit that live inside `03_Media/` are read and embedded as base64 data URIs (JPEG/PNG/WebP/GIF/BMP; per-image and total raw-byte caps from `REPORT_EMBED_MAX_IMAGE_MB` / `REPORT_EMBED_MAX_TOTAL_MB`; over-cap, missing or unsupported photos are listed as not embedded) in both the PDF and the offline HTML — no network fetch; the Markdown keeps its existing links. Obsidian Sync delivers all three to the iPad before the appointment.
6. **Exam Room Mode** (`/exam?path=...`) — renders the report in high-contrast format with a toggleable Advocacy & Charting Scripts drawer (and an "Open offline HTML" action). The offline guarantee is the synced file triple — open the `.html` from Files/Obsidian with no Hub at all; the web view also keeps the last loaded report cached in browser localStorage and falls back to it when the Hub is unreachable. The browser cache has an optional passcode lock: cached reports are encrypted with WebCrypto AES-GCM (PBKDF2-SHA256 key derivation, random salt/IV, key kept in memory only), a locked cache prompts to unlock on load, falls back to the Hub while locked, and can be cleared from the cache settings drawer. Without a passcode the cache stays plaintext. Web-only reading controls (five-step A−/A/A+ text-size scale with the active percentage shown, and a high-contrast toggle) are stored per device in localStorage, applied to the report article and advocacy scripts drawer with a system font stack, and never touch the generated offline HTML or PDF. An optional global idle auto-lock (settings in localStorage, configured in the cache settings drawer) warns 1 minute before locking, clears the offline cache key, calls POST /api/auth/logout to clear the session cookie and reloads to show the sign-in prompt; activity resets the timer, and inhibition counters from the voice recorder and report generation defer the lock until they finish. The web UI also has a per-device theme select in the header (light / dark / follow system, stored in localStorage `healthvault-theme` and applied as `data-theme` on `<html>` before first paint): the dark palette lives in `app/globals.css`, Mind Map nodes use CSS classes and Timeline chart strokes use CSS variables, and the generated offline HTML/PDF and printed wallet card stay black-on-white while Exam Room high-contrast mode still forces black-on-white.

Backups and permanent deletion are documented in [docs/BACKUP.md](BACKUP.md) (`scripts/backup_vault.py`).

## Local-inference guard + auth

`backend/app/config.py` defines `is_local_host` / `assert_local_url`: only `localhost`, loopback, RFC1918/link-local, and Tailscale `100.64.0.0/10` are allowed. `OllamaClient` validates its base URL at construction and re-checks every request URL through the injected `httpx.Client` before sending. Tests use a recording `httpx.MockTransport` to assert the report-generation inference path touches only local hosts.

API auth (`backend/app/api/auth.py`): with `HEALTHVAULT_TOKEN` set, every protected `/api/*` request must present the token (`X-HealthVault-Token` header / Bearer, constant-time compare) or a valid browser session cookie. `POST /api/auth/session` exchanges the token for a short-lived (default 12 h, `SESSION_TTL_SECONDS`) stateless HMAC-signed cookie that is `HttpOnly`, `SameSite=Strict`, `Path=/`; `POST /api/auth/logout` clears it; `GET /api/auth/session` reports the sign-in state (signed in / expired / invalid / missing / loopback). The cookie never contains the token, page scripts cannot read it, and rotating `HEALTHVAULT_TOKEN` invalidates all sessions. The auth endpoints are reachable without a session so the UI can sign in and show clear states. Unset token means loopback-only. The frontend calls `/api` on its own origin by default; the Next server proxies `/api/*` to the loopback Hub (`frontend/next.config.mjs`, `HUB_ORIGIN`), forwarding the cookie, so only the UI port needs `tailscale serve` and `CORS_ORIGINS` is normally unused (it only matters with a cross-origin `NEXT_PUBLIC_API_BASE`). CORS allows exact configured origins plus loopback/Tailscale-CGNAT patterns, no credentials. The Mac daemon refuses non-local/non-tailnet Hub URLs. Frontend Markdown rendering blocks remote images (Hub media only, fetched with the session cookie). Known non-local exceptions: Obsidian Sync/Tailscale coordination, first-use Whisper model download, optional iOS dictation/iCloud fallbacks, and the bounded research-URL fetch at ingest.

## Calendar sync (read-only)

Two paths update provider `last_visit` / `next_visit` through the same strict matcher in `services/calendar_sync.py` (`apply_events`): the offline ICS import (`POST /api/calendar/import`, also a file input on the Reports page) and the optional read-only CalDAV fetch (`POST /api/calendar/caldav/import`, "Import from calendar"). CalDAV uses `CALDAV_URL`, `CALDAV_USERNAME` and an app-specific `CALDAV_PASSWORD` from the git-ignored `.env`; the Hub sends a single read-only `REPORT` calendar-query over HTTPS (or a local address) with HTTP Basic auth, follows only same-host redirects, caps the response size, never logs headers or echoes the password, and applies a bounded window (past year through next two years). It is an explicit outbound exception to local-only; leaving `CALDAV_*` unset keeps the Hub fully offline. Nothing is written to the calendar. `GET /api/calendar/export/visits.ics` is the reverse path, entirely local: it builds one all-day `VEVENT` for each provider's `next_visit` and `last_visit` from `05_Providers/` and downloads it from the Reports page ("Export visits (.ics)") without contacting any server.

## Medication adherence (`/adherence`)

`/adherence` ([`frontend/components/AdherenceView.tsx`](../frontend/components/AdherenceView.tsx))
calls `GET /api/adherence?period=week|month` and `POST /api/adherence/checkin`
(`backend/app/services/adherence.py`). Active medications are read from
`02_Medications/`, and each Taken/Skipped check-in is stored in that medication
note's `adherence` frontmatter as `{date, status, at}` entries (one per day,
sorted, capped at 400; sending `status: null`, or tapping the active choice
again, removes the day's entry and drops the key when it becomes empty) through
the same atomic `update_note` write path. The calendar strip, 30-day bar chart
and per-medication percentages are computed on the Hub from those entries — no
network, no AI, no extra vault files — and follow the same token/session auth as
every `/api/*` route.

## Storage

| Store | Location | Notes |
| --- | --- | --- |
| Vault | `VAULT_PATH` (outside repo) | Plain Markdown + YAML; editable in Obsidian; in-repo skeleton is templates only, content git-ignored |
| Graph | `<GRAPH_DB_PATH>` | SQLite, rebuilt from the vault |
| Vectors | `<LANCEDB_PATH>` | Embedded LanceDB table `notes` |
| Reports | `<vault>/06_Reports/` | `.md` + `.pdf` + self-contained offline `.html`, synced to the iPad |
| Backups | `backups/healthvault-*.tar.gz` | `scripts/backup_vault.py`; **unencrypted** — see `docs/BACKUP.md` |
| Config | `.env` | Model names, paths, watcher toggle, `HEALTHVAULT_TOKEN` |
