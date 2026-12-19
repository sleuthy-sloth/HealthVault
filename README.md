# HealthVault

A local-first, privacy-preserving personal health knowledge graph, symptom tracker, and clinical advocacy system built around an Obsidian vault.

See [SPEC.md](SPEC.md) for the full specification and build milestones, and [docs/SETUP.md](docs/SETUP.md) for installation on the Windows Hub, MacBook, iPhone, and iPad.

> **Before putting real health data in:** keep the vault **outside this git repo** (`VAULT_PATH` in `.env`), and set **`HEALTHVAULT_TOKEN`** before reaching the Hub from any other device. See "Safety framing" below and [docs/SETUP.md](docs/SETUP.md).

## Layout

| Path | What it is |
| --- | --- |
| `HealthVault/` | Obsidian vault **skeleton only** (templates + term allowlist; all real vault content is git-ignored) |
| `backend/` | FastAPI Hub: vault I/O, local Ollama AI, Whisper, LanceDB, SQLite graph, report generator, token auth, corrections |
| `frontend/` | Next.js + React Flow UI: Mind Map, Quick Logger (text/voice/photo), Provider Update Reports, Exam Room Mode, corrections, header search + results, timeline, emergency wallet card |
| `companions/` | MacBook research browser daemon, iOS Shortcuts recipes, launchd plist |
| `scripts/` | Notion migration, backup/restore + scheduling, smoke test, structure verification, Windows/macOS setup helpers |
| `docs/` | Setup, architecture, milestones, backup/restore/deletion, testing |
| `.github/workflows/` | `ci.yml` (structure, pytest, frontend typecheck/build); `e2e.yml` (weekly/manual Playwright) |

## Quick start (Windows Hub)

```powershell
# from an elevated PowerShell in the repo root
.\scripts\install_windows.ps1 -InstallOllama   # installs Python deps + optional Ollama models
copy .env.example .env                        # set VAULT_PATH (outside repo) + HEALTHVAULT_TOKEN
cd backend
python -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt -r requirements-ai.txt
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Frontend (dev): `cd frontend; npm ci; npm run dev` → http://localhost:3000. The browser calls `/api` on its own origin and the Next server proxies `/api/*` to the loopback Hub (`HUB_ORIGIN`, default `http://127.0.0.1:8000`), so nothing URL-specific is baked into the build; click **Sign in** in the header and paste the Hub token — it is exchanged for a short HttpOnly session cookie and never stored in the browser or the build — see [docs/SETUP.md](docs/SETUP.md) §4.

To reach the Hub from the Mac/iPhone/iPad: keep it bound to `127.0.0.1`, set `HEALTHVAULT_TOKEN`, build the UI once, serve it with `next start` on `127.0.0.1:3000`, and run `tailscale serve --bg --https=443 http://127.0.0.1:3000` (the API is proxied through Next; a second `tailscale serve 8000` is optional for direct API access). Do not bind `0.0.0.0`.

Backups: `python scripts/backup_vault.py backup --encrypt --password-file <file>` writes an encrypted vault archive (plain `.tar.gz` is also supported but unencrypted); see [docs/BACKUP.md](docs/BACKUP.md) for scheduling, restore drills (`verify`), retention, and permanent deletion across derived stores and backups. [docs/TESTING.md](docs/TESTING.md) covers the real-stack smoke test (`scripts/smoke_local.py`) and the Playwright E2E suite.

## Safety framing

- **Vault never enters git:** keep the real vault outside the repo (`VAULT_PATH`). As a second line of defence, `.gitignore` ignores everything under the in-repo `HealthVault/` skeleton except `.gitkeep` files, templates, and the clinical-terms reference — symptom/medication/provider notes, photos, audio, reports, and `.ics` files cannot be committed by a stray `git add .`.
- **Authenticated API:** with `HEALTHVAULT_TOKEN` set, protected `/api/*` requests need either a short-lived browser **session cookie** (the header **Sign in** exchanges the token for an `HttpOnly`, `SameSite=Strict` cookie; `POST /api/auth/logout` clears it; default 12 h, `SESSION_TTL_SECONDS`) or the token as `X-HealthVault-Token` / Bearer for Shortcuts, the Mac daemon and curl. The token is never stored in the browser. With no token set, the API accepts **loopback clients only** — note `tailscale serve` proxies from loopback, so a token is mandatory before using it. Interactive API docs are disabled when a token is configured. Set `SESSION_COOKIE_SECURE=true` when all browser access is HTTPS.
- **Local inference, honestly scoped:** every LLM/vision/embedding call is hard-checked to a local host (`localhost`, loopback, RFC1918, Tailscale `100.64.0.0/10`); otherwise the call is refused. Known exceptions to "everything local": Obsidian Sync and Tailscale are cloud-coordinated sync/transport services (E2EE/relayed); faster-whisper downloads model weights from Hugging Face on first use (no audio sent — set `WHISPER_LOCAL_FILES_ONLY=true` afterwards); iOS Dictate/Siri and iCloud Drive fallbacks can send data to Apple unless you avoid them (see `companions/ios_shortcuts.md`); and **research ingest fetches each newly saved URL once** (8s/512KB cap, public http/https hosts only, private/tailnet targets and redirects to them refused) to store a title/description/excerpt — the site sees the Hub's IP and the URL; set `HEALTHVAULT_RESEARCH_FETCH=0` to disable. The Mac daemon strips query strings/fragments, denylists banking/patient-portal/mail/password-manager domains by default, syncs bookmarks as well as history, posts in batches without skipping backlog, and refuses to post browsing history to a non-local/non-tailnet Hub URL.
- **Local search:** the header search box and `GET /api/search?q=` scan the vault (symptoms, medications, providers and research) directly on the Hub — no embeddings, no AI, no network calls — and follow the same token/session auth as every `/api/*` route. Results show highlighted snippets and open the matching note in the Mind Map node drawer.
- **Timeline view:** `/timeline` (nav link “Timeline”) charts symptoms, severity (1–10) and medication changes from the vault for 3, 6 or 12 months via `GET /api/timeline` — a local vault scan with no network or AI calls, behind the same token/session auth. The chart uses a soft red severity band, labeled severity points and blue medication-change markers; entries are chronological with 44 px Details/Open in Mind Map actions, and each opens its note in the Mind Map node drawer.
- **Emergency wallet card:** `/card` (nav link “Card”) builds a compact, print-ready card from the vault via `GET /api/card` (local vault scan only, token/session auth): current (active) medications with dosage/frequency, recorded allergies from provider and medication notes, emergency contacts from `_system/emergency_contacts.md`, and provider names/phones from `05_Providers/`. Missing-field warnings are shown above the card; **Print / Save PDF** uses an 8.5×11 large-text print layout with a red medical-cross header and two columns; **Edit … in Obsidian** links open the relevant notes for editing.
- **Optional read-only CalDAV sync:** when `CALDAV_URL`, `CALDAV_USERNAME` and `CALDAV_PASSWORD` (an app-specific password) are set in the git-ignored `.env`, **Reports → Import from calendar** sends one read-only CalDAV `REPORT` (HTTP Basic auth over HTTPS, or a local address) to that calendar host and updates provider `last_visit`/`next_visit` through the same strict matcher as the ICS import. Credentials are sent only to the configured host (same-host redirects only, never logged or echoed in errors), nothing is written to the calendar, and leaving `CALDAV_*` unset keeps the Hub fully offline. The **Import ICS file** control and `POST /api/calendar/import` remain the offline fallback. **Export visits (.ics)** builds a read-only all-day `.ics` from each provider's `last_visit`/`next_visit` entirely locally (no calendar server contacted) and downloads it for import into any calendar app — the reverse of the ICS import.
- **Clinical guardrails in code, not just prompts:** LLM-suggested terms are accepted only from the allowlist in `_system/clinical_terms.md` (anything else, including a diagnosis, is dropped and flagged on the note); severity is patient-entered only and clamped 1–10; report narratives are sanitized and discarded if they contain diagnostic/treatment phrasing; reports always render current medications and recorded allergies.
- **Not a diagnosis:** generated reports are labeled *"Patient-Reported Symptom Summary & Clinical Terminology Reference"*.
- **Offline in the exam room:** reports are saved as `.md`, `.pdf` and a self-contained **offline `.html`** (inline CSS, no scripts/network, scripts drawer in `<details>`) in the vault's `06_Reports/` so Obsidian Sync delivers them to the iPad; open the HTML from Files/Obsidian with no Hub at all. The web Exam Room view caches its last report in the browser, otherwise needs the Hub reachable, and offers an optional **passcode lock** for that browser cache (WebCrypto AES-GCM with a PBKDF2-derived key): a locked cache prompts to unlock on load, falls back to the Hub while locked, and can be cleared from the cache settings drawer. Generated reports can embed photos linked from symptoms since the last visit as base64 data URIs in the PDF and offline HTML (no network fetch; `REPORT_EMBED_MAX_IMAGE_MB` / `REPORT_EMBED_MAX_TOTAL_MB` caps; over-cap, missing or unsupported photos are listed as not embedded; per-report toggle on the Reports page) — the Markdown keeps its links. Exam Room Mode adds touch-friendly reading controls: an **A−/A/A+** text-size scale (90%–150%, active percentage shown) and a **high-contrast** toggle, applied to the report article and advocacy scripts drawer with system fonts and persisted per device in localStorage; the generated offline HTML/PDF are unchanged.
- **Links are deterministic, not diagnostic:** new symptom notes get `related_meds` (med changes in the 72h before the symptom) and `related_research` (shared allowlisted terms/tags) populated at ingest, and the graph auto-rebuilds (debounced, coalesced) after ingest. Calendar import expands basic RRULEs, honours TZID/cancellations, matches providers strictly (ambiguous matches skipped), and never regresses `last_visit`.
