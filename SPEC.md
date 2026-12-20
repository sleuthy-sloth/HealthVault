# SPEC: Local-First Personal Health Knowledge & Advocacy System

> Project: **HealthVault** — a local-first, privacy-preserving Personal Health Knowledge Graph, Symptom Tracker, and Clinical Advocacy System.

## 1. Objective & Scope
Build a local-first, privacy-preserving Personal Health Knowledge Graph, Symptom Tracker, and Clinical Advocacy System. The system consolidates scattered medical research, symptom logs, body/symptom photos, and medication changelogs into an Obsidian vault, connects them via a local AI-powered interactive mind map, and generates offline-ready Provider Update Reports with clinical terminology mapping and appointment advocacy scripts.

### Target Hardware & Network Topology (Hub & Spoke)
- **Windows Gaming Laptop (Hub / Local AI Server):** Runs WSL2 + Docker (or native Python/Node), Ollama (GPU-accelerated local LLMs, vision, and Whisper), FastAPI backend, LanceDB vector store, and the local web UI.
- **MacBook (Research Workstation):** Runs a dedicated browser profile solely for medical research, plus a background ingestion daemon that syncs research to the Hub.
- **iPhone (Mobile Capture):** Runs Apple Shortcuts for low-friction voice memos, symptom photos, and web-clipping.
- **iPad (Mind Map & Exam Room Companion):** Renders the touch-friendly Mind Map UI and displays offline-synced Provider Update Reports during appointments.
- **Sync & Networking:**
  - Obsidian Sync (end-to-end encrypted) syncs the Markdown vault and attachments across all four devices.
  - Tailscale connects all four devices over a private WireGuard mesh so Apple devices can securely reach the Hub via one `tailscale serve` HTTPS origin (`https://<hub>.<tailnet>.ts.net`, proxied to loopback, token required) without exposing any ports to the public internet. The default deployment serves the built Next UI on that origin and Next proxies `/api/*` to the loopback Hub; a separate serve of the Hub port is optional for direct API access.

## 2. Core Data Layer: Obsidian Vault Schema
All persistent user data lives as plain Markdown files with YAML frontmatter inside the Obsidian vault so it remains human-readable, portable, and offline-accessible on the iPad.

```
HealthVault/
├── 00_Inbox/                  # Raw voice memos, quick photos, uncategorized dumps
├── 01_Symptoms/               # Processed symptom logs (YYYY-MM-DD-slug.md)
├── 02_Medications/            # Active meds & changelog (migrated from Notion)
├── 03_Media/                  # Symptom/body photos organized by YYYY-MM/
├── 04_Research/               # Auto-ingested browser history + bookmarks, fetched excerpts
├── 05_Providers/              # Provider profiles & appointment logs
├── 06_Reports/                # Static Markdown & PDF update reports (offline-ready)
└── _system/                   # Templates, clinical term mappings, local config
```

### Standard YAML Frontmatter Schemas

**Symptom Note** (`01_Symptoms/YYYY-MM-DD-HHMM-slug.md`)
```yaml
id: sym_20261217_01
type: symptom
date: 2026-12-17T14:30:00
severity: 6 # 1-10
body_systems: [neurological, dermatological]
raw_description: "Tingling in left fingers and flushed cheeks after lunch"
clinical_terms:
  - term: "Paresthesia of upper extremity"
    code_hint: "ICD-10: R20.2"
  - term: "Facial flushing"
    code_hint: "ICD-10: R23.2"
related_meds: ["[[02_Medications/med-name]]"]
related_media: ["[[03_Media/2026-12/flush_01.jpg]]"]
related_research: ["[[04_Research/histamine-flushing-study]]"]
status: processed
```

`related_meds` / `related_research` are populated deterministically at ingest (best-effort):
`related_meds` = medication notes with a changelog/start/stop event in the 72h **before** the
symptom (never after — a symptom cannot have followed a later change); `related_research` =
research notes sharing an allowlisted clinical term (canonical term or alias) or a tag/body-system
with the symptom. Both are capped at 10 and may be empty; they are links for review, not evidence
of causation. Research notes additionally carry `fetch_status`
(`fetched` | `fetch_failed` | `skipped`), `excerpt`, and `fetched_at` when applicable (Module 5).

**Provider & Appointment Note** (`05_Providers/dr-smith-neurology.md`)
```yaml
id: prov_dr_smith
type: provider
name: "Dr. Jane Smith"
specialty: "Neurology"
last_visit: 2026-09-14
next_visit: 2026-12-22
focus_areas: [neurological, autonomic, medications]
```

**Medication Changelog Note** (`02_Medications/med-name.md`)
```yaml
id: med_001
type: medication
name: "Medication Name"
dosage: "25mg"
frequency: "Daily AM"
status: active # active | paused | discontinued
started: 2026-06-01
changelog:
  - date: 2026-10-05
    change: "Increased from 10mg to 25mg"
    reason: "Partial symptom relief"
```

## 3. System Architecture & Modules to Build

### Module 1: Local AI & Indexing Engine (Windows Hub)
- **Runtime:** Ollama running on the Windows laptop GPU. Configure models in a central `.env` file so they can be swapped easily based on VRAM:
  - Reasoning / Clinical Mapping LLM: Local 8B–14B+ instruct model (e.g. `qwen2.5:14b` or `llama3.1:8b` / latest equivalent on Ollama).
  - Vision Model: Local VLM (e.g. `llama3.2-vision` or `qwen2.5vl`) to generate objective visual descriptions and tags for uploaded symptom photos.
  - Audio Transcription: `faster-whisper` (local GPU) for transcribing voice brain-dumps.
  - Embeddings: `nomic-embed-text` (via Ollama) stored in LanceDB (embedded, zero-server vector database).
- **Vault Watcher Daemon** (`backend/app/services/watcher.py`): Uses Python `watchdog` to monitor `HealthVault/`. When a new audio file, photo, or raw note lands in `00_Inbox/`, automatically transcribes/describes it, extracts structured symptom fields, suggests clinical terminology, links relevant existing notes (deterministic `related_meds`/`related_research`, see §2), writes the structured Markdown note to `01_Symptoms/`, and updates the LanceDB index. After any successful ingest (watcher or API) a **debounced graph rebuild** is scheduled (5s, coalesced across bursts; `HEALTHVAULT_GRAPH_AUTOREBUILD=0` disables); rebuild failures are logged, never fatal to ingest. Semantic edges regenerate when Ollama is reachable at rebuild time; a rebuild while Ollama is down preserves the previous semantic edges (for notes that still exist) instead of unlinking them.

### Module 2: Knowledge Graph & Mind Map Engine
- **Graph Builder** (`backend/app/services/graph_store.py`): Maintains a lightweight SQLite graph index (nodes and edges tables) synced from the Obsidian vault.
  - Node types: `symptom`, `medication`, `research`, `media`, `provider` (body systems are symptom frontmatter, not graph nodes).
  - Edge types:
    - Explicit links: Obsidian `[[wikilinks]]` and YAML `related_*` fields.
    - Temporal links: Symptoms occurring within 72 hours **after** a medication changelog entry (after-only).
    - Semantic links: High cosine-similarity matches between a symptom note and a research article (with an AI-generated 1-sentence "Why this is relevant" edge label so she never has to re-read whole articles to remember why she saved them). Semantic generation is capped per rebuild (`max_semantic`, default 25) and the budget is distributed round-robin — every symptom's best match first — so early symptoms cannot starve later ones; explicit/temporal links are unaffected.

### Module 3: FastAPI Backend (`backend/app/main.py`)
Expose the following endpoints bound to `127.0.0.1:8000`, reached from other devices via one `tailscale serve` HTTPS origin (the built Next UI proxies `/api/*` to the loopback Hub by default; serving port 8000 directly is optional). Every protected `/api/*` request requires either the `HEALTHVAULT_TOKEN` shared secret (`X-HealthVault-Token` header or Bearer, for Shortcuts/daemon/curl) or a short-lived browser session cookie: `POST /api/auth/session` exchanges the token for an `HttpOnly`, `SameSite=Strict` cookie (default 12 h) and `POST /api/auth/logout` clears it; the token is never stored in the browser. With no token configured the API accepts loopback clients only. Never bind `0.0.0.0`:

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/health` | Hub, Ollama, vault, and index status |
| POST | `/api/ingest/text` | Quick symptom brain-dump |
| POST | `/api/ingest/voice` | Audio file → Whisper → symptom note |
| POST | `/api/ingest/photo` | Photo → vision description → symptom note |
| POST | `/api/ingest/research` | URL batch → research note (from Mac daemon / Shortcuts) |
| GET | `/api/graph` | Nodes + edges for the Mind Map |
| GET | `/api/graph/node/{id}` | Note body, media, relevance explanations |
| GET | `/api/search?q=` | Local vault text search across symptoms, medications, providers and research; returns highlighted snippets (`snippet` + `highlights` spans) and result ids matching Mind Map nodes |
| GET | `/api/timeline?months=3\|6\|12` | Local vault timeline for `/timeline`: chronological symptoms + medication changes, severity points (1–10) and medication-change markers; no network/AI, same token/session auth |
| GET | `/api/card` | Local vault emergency wallet card data: active medications, recorded allergies, emergency contacts (`_system/emergency_contacts.md`), provider names/phones, missing-field warnings and edit paths; same token/session auth |
| GET | `/api/adherence?period=week\|month` | Local vault adherence data for `/adherence`: active medications with today's Taken/Skipped state, week or month calendar strip, 30-day adherence chart and per-medication percentages; no network/AI, same token/session auth |
| POST | `/api/adherence/checkin` | Record (or clear with `status: null`) one medication's Taken/Skipped check-in for a day in the medication note's `adherence` frontmatter; same token/session auth |
| POST | `/api/graph/rebuild` | Re-index vault into graph + vectors |
| GET | `/api/providers` | Providers with last/next visit |
| POST | `/api/reports/generate/{provider_id}` | Build Provider Update Report (`.md` + `.pdf` + self-contained offline `.html`); optional body `{"embed_images": bool}` (default true) embeds photos linked from symptoms since the last visit as base64 data URIs in the PDF/offline HTML (size caps + toggle; Markdown keeps its links) |
| GET | `/api/reports` | List generated reports (with `.md` / `.pdf` / `.html` paths) |
| GET | `/api/reports/{content,pdf,html}` | Read a report's Markdown, PDF, or offline HTML (`.html` served with a no-network CSP) |
| PATCH | `/api/notes/{id}` | Patient corrections (severity 1–10 / allowlisted terms) |
| GET | `/api/auth/session` | Sign-in state for the UI (signed in / expired / loopback / not configured) |
| POST | `/api/auth/session` | Exchange `HEALTHVAULT_TOKEN` for a short `HttpOnly`, `SameSite=Strict` session cookie |
| POST | `/api/auth/logout` | Clear the session cookie |
| POST | `/api/calendar/import` | Import read-only ICS and sync provider dates (offline fallback) |
| POST | `/api/calendar/caldav/import` | Optional read-only CalDAV fetch using the app password in `.env` (same strict matcher; ICS import stays the offline fallback) |
| GET | `/api/calendar/export/visits.ics` | Read-only, local all-day `.ics` export of each provider's `last_visit`/`next_visit` (no calendar server contacted) |

### Module 4: Interactive Frontend (`frontend/`)
- **Stack:** Next.js (App Router) + TypeScript + Tailwind CSS + React Flow (`@xyflow/react`) for touch-friendly zoom/pan on iPad.
- **Views:**
  1. **Mind Map Explorer (Home):** Interactive node graph color-coded by type (Symptoms, Meds, Research, Photos). Tapping a node opens a side drawer showing the note, embedded photos, and AI-generated relevance explanations.
  2. **Quick Brain-Dump Logger:** Low-friction chat/voice UI designed for executive dysfunction—no giant checkbox grids required; accepts "I feel weird and dizzy when I stand up" and handles structuring automatically.
  3. **Provider Update Generator:** Displays upcoming providers (synced from `05_Providers/`, dates optionally updated by ICS import or optional read-only CalDAV; **Export visits (.ics)** downloads a local read-only all-day `.ics` of provider `last_visit`/`next_visit`). One-click "Generate Update Report" button that builds a concise summary of every new symptom, severity trend, med change, and relevant photo since the last visit with that specific provider. A per-report toggle (default on) embeds photos linked from those symptoms as base64 data URIs in the PDF and self-contained offline HTML (no network fetch), subject to per-image and total size caps (`REPORT_EMBED_MAX_IMAGE_MB`, `REPORT_EMBED_MAX_TOTAL_MB`); over-cap, missing or unsupported photos are skipped and listed as not embedded, and the Markdown keeps its existing links.
  4. **Exam Room Mode (iPad View):** Clean, high-contrast reader for generated reports with a toggleable "Advocacy & Charting Scripts" drawer (pre-written verbiage so she doesn't have to formulate responses live during a stressful appointment). Every report also has a self-contained offline `.html` copy in `06_Reports/` (inline CSS, no scripts/network, scripts drawer in `<details>`) that opens from Files/Obsidian with no Hub; the web view caches its last loaded report in browser storage and falls back to it when the Hub is unreachable. Web-only reading controls — an A−/A/A+ text-size scale (five steps, active percentage shown) and a high-contrast toggle, touch-friendly (≥44 px), system fonts only — are persisted per device in localStorage and applied to the report article and the advocacy scripts drawer; the generated offline HTML/PDF stay unchanged. An optional idle auto-lock (configured in the cache settings drawer, 2–60 minutes) resets on pointer/keyboard/touch activity, warns 1 minute before locking, locks the offline cache key, calls the Hub logout endpoint to clear the browser session and shows the sign-in prompt; it defers while a voice recording or report generation is active.
  5. **Search (Header + Results):** A search box in the header submits to a results page backed by `GET /api/search?q=` (local vault scan only — no AI/embeddings/network, same token/session auth). Multi-term queries use AND semantics; results cover symptoms, medications, providers and research with a highlighted snippet (`snippet` + highlight spans), and each links to the matching node in the Mind Map node drawer (`/?node=<id>`).
  6. **Timeline (`/timeline`):** Single-page slate-on-white layout with a top bar of 3/6/12-month range chips and an “Open in search” link; a chart panel showing a soft red severity band, labeled severity points (1–10) and blue medication-change markers (horizontal scroll on narrow screens); below it a chronological list of symptom/medication rows with 44 px Details (expandable snippet) and Open in Mind Map actions, opening the matching note in the Mind Map node drawer. Backed by `GET /api/timeline?months=3|6|12` over vault data only (no network/AI, token/session auth) with loading, empty and error states; note text and charts are rendered from vault data only and no files are modified.
  7. **Emergency wallet card (`/card`):** A business-card-sized card centered on a light slate page with black-on-white high-contrast typography and a thin red medical-cross header, two columns (current active medications + recorded allergies on the left; emergency contacts + provider names/phones on the right) and the footer “Patient-reported — not a medical diagnosis”; a responsive stacked layout on phones and a large-text 8.5×11 print layout. Built from the local vault only (`GET /api/card`, no network/AI, token/session auth): allergies come from provider/medication `allergies` lists, contacts from `_system/emergency_contacts.md`, provider phones from `05_Providers/` `phone`; missing fields are warned above the card; **Print / Save PDF** calls the browser print dialog; **Edit … in Obsidian** links open the relevant notes for editing.
  8. **Theme (per-device light / dark / follow system):** A theme select in the header persists in localStorage (`healthvault-theme`, applied as `data-theme` on `<html>` before first paint) and switches the web UI to a dark palette — navigation, Mind Map surfaces/panels/nodes, Reports, Timeline chart, Capture, Search, Exam Room and the wallet card on screen — with touch-friendly targets. `System` follows `prefers-color-scheme`; the generated offline HTML/PDF and the printed wallet card stay black-on-white, and Exam Room high-contrast mode is preserved.
  9. **Medication adherence (`/adherence`):** A slate-on-white tracking screen for active medications from `02_Medications/`: a top bar with Week / Month chips (the calendar strip range) and an “Open card” link to `/card`; today's medication rows with a time-of-day label and large 44 px pill-shaped Taken / Skipped toggle buttons; a calendar strip where completed days are solid blue and missed days outlined red; a simple blue 30-day adherence bar chart with percentage labels; and per-medication 30-day percentage summaries. Check-ins are written locally to each medication note's `adherence` frontmatter (`{date, status, at}`, one entry per day; tapping the active choice clears it) through `GET /api/adherence?period=week|month` and `POST /api/adherence/checkin` over vault data only (no network/AI, token/session auth), with loading, error and empty states prompting to log the first dose.

### Module 5: Companion Scripts & Integrations
1. **MacBook Research Browser Daemon** (`companions/mac_browser_sync.py`):
   - Runs via `launchd` every 15 minutes on the MacBook.
   - Reads the SQLite database of a dedicated browser profile (e.g. a separate Firefox profile `places.sqlite` or Chromium profile `History`—never her general browsing), plus bookmarks (Chrome `Bookmarks` JSON / Firefox `moz_bookmarks`; `--no-include-bookmarks` to disable).
   - Copies the SQLite file to a temp path (avoiding browser lock errors), extracts new URLs since the last run, and POSTs them to the Windows Hub's `/api/ingest/research` endpoint **in batches**, advancing its state file after each successful batch (never jumping to "now" past unprocessed items; per-run `--limit` backlog continues next run).
   - URL hygiene before sending: query strings/fragments/credentials stripped; a default denylist drops banking, patient-portal, mail, and password-manager domains (`--allow-domain`/`--deny-domain` or env vars override; `--no-default-denylist` disables defaults). It also refuses non-local/non-tailnet Hub URLs unless `--allow-remote`.
   - **Research ingest fetch:** the Hub attempts one bounded fetch of each newly saved URL (8s timeout, 512KB cap, http/https only, public hosts only — private/loopback/link-local/tailnet addresses, hostnames resolving to them, and redirects to them are refused) and stores title/meta-description/short excerpt on the note (`fetch_status: fetched`). Offline/blocked/non-HTML still creates the note from URL/title (`fetch_status: fetch_failed`). This is a deliberate outbound exception: the site sees the Hub's IP and the URL. `HEALTHVAULT_RESEARCH_FETCH=0` disables it. Residual risk: DNS is re-resolved at connect time (rebinding TOCTOU), mitigated but not eliminated by redirect re-validation.
2. **Notion-to-Obsidian Migration Script** (`scripts/migrate_notion.py`):
   - Parses exported Notion CSV + Markdown zips of her existing Medication Database and Changelog and converts them into clean `02_Medications/` Markdown files with YAML frontmatter.
3. **Apple Shortcuts Specs** (`companions/ios_shortcuts.md`):
   - Provide exact step-by-step Shortcut recipes for iPhone/iPad:
     - Log Symptom (Voice): Record Audio → POST to `https://<hub>.<tailnet>.ts.net/api/ingest/voice` with the Hub token (fallback: save audio to Obsidian `00_Inbox/` if the Hub is offline or returns non-2xx — success is checked via the response `id` key, since Shortcuts does not expose the raw status code).
     - Log Symptom (Photo): Take/Select Photo + Prompt for quick note → POST to `/api/ingest/photo` (fallback: save to `00_Inbox/`).
     - Save Medical Research: Share Sheet URL → POST to `/api/ingest/research`.
4. **Calendar Integration** (`backend/app/services/calendar_sync.py`):
   - Optional read-only ICS parser (import an `.ics` export/feed file; offline fallback) plus an optional read-only CalDAV client (`backend/app/services/caldav_sync.py`: `CALDAV_URL` + `CALDAV_USERNAME` + app password `CALDAV_PASSWORD` in `.env`, a single read-only REPORT over HTTPS with HTTP Basic auth, bounded past-year/next-two-years window, same strict provider matching, no writes; plus a read-only local all-day `.ics` export of `last_visit`/`next_visit` for any calendar app) that detects appointments matching provider names in `05_Providers/` and updates `last_visit`/`next_visit`. Basic RRULE expansion (DAILY/WEEKLY/MONTHLY, INTERVAL, COUNT, UNTIL, BYDAY for weekly, EXDATE, bounded), `TZID` conversion via zoneinfo (floating times are local), `STATUS:CANCELLED` ignored, strict provider matching (full name or title+last-name; ambiguous matches skipped and logged), `last_visit` never regresses on a stale ICS, and a past `next_visit` is cleared or replaced by the earliest future appointment.

## 4. Clinical Framing & Safety Guardrails
- **Local inference:** All LLM, vision, and embedding calls must hit local endpoints (`localhost:11434`); non-local URLs are refused. Transcription is local Python (faster-whisper; model weights download from Hugging Face on first use unless `WHISPER_LOCAL_FILES_ONLY` is set — no audio is sent). An automated test asserts no outbound external HTTP calls occur during inference or report generation. Documented exceptions: Obsidian Sync / Tailscale coordination, optional iOS dictation/iCloud fallbacks (warned against in `companions/ios_shortcuts.md`), and the bounded research-URL fetch at ingest (Module 5; disable with `HEALTHVAULT_RESEARCH_FETCH=0`), and the optional read-only CalDAV fetch when configured (`CALDAV_URL`; Module 5). "Local-first" therefore means inference and storage are local, not that the Hub makes zero outbound calls ever.
- **Authenticated API + vault out of git:** `HEALTHVAULT_TOKEN` required for non-loopback access; real vault lives outside the repo (`VAULT_PATH`), in-repo skeleton content git-ignored.
- **Clinical guardrails in code:** allowlisted terminology only (diagnoses dropped/flagged), patient-entered severity, sanitized report narrative, current medications + allergies always rendered.
- **Non-Diagnostic Framing:** All clinical terminology suggestions (ICD-10 / SNOMED / CPT-style framing) must be labeled clearly as "Patient-Reported Symptom Summary & Clinical Terminology Reference"—bridging communication without claiming a formal medical diagnosis.
- **Offline Exam-Room Guarantee:** Every generated Provider Update Report must be saved as a static `.md` file, a print-ready `.pdf` (via WeasyPrint or Playwright), and a self-contained offline `.html` (inline CSS, no scripts or network, CSP meta, scripts drawer in `<details>`) inside `06_Reports/` so Obsidian Sync pushes them to the iPad before the appointment. The `.html` opens with no Hub at all; the web Exam Room view also caches its last loaded report in the browser. The web cache supports an optional passcode lock: cached reports are encrypted with WebCrypto AES-GCM (PBKDF2-derived key), the cache prompts to unlock on load, falls back to the Hub while locked, shows locked / unlocked / unencrypted state, and offers a clear-cached-reports action. The web view otherwise needs the Hub reachable over Tailscale.

## 5. Step-by-Step Build Milestones for the Agent

> The original request names "Milestones M1 through M6"; they are fixed below as the authoritative definitions. Execute them in order. Do not proceed to the next milestone until the verification criteria pass.

### M1 — Repository Scaffold, Vault Schema & CI
Create the repository layout, Obsidian vault skeleton and templates (`_system/templates/`), `.env.example`, `.gitignore`, dependency manifests, `SPEC.md`, `README.md`, docs, and GitHub Actions CI.
**Verify:** `scripts/verify_structure.py` passes (required files/folders exist, `manifest`-style YAML in vault templates parses); structure job in CI is green; `py_compile` on backend skeleton succeeds.

### M2 — Local AI & Indexing Engine (Backend Core)
Implement vault I/O (frontmatter read/write/update, slug + id generation), Ollama client with a hard local-host guard (localhost/loopback/RFC1918/Tailscale CGNAT only), prompts, terminology extraction with deterministic keyword fallback, Whisper wrapper, LanceDB vector store (lazy import), the ingest pipeline (text/voice/photo/research), the watchdog watcher daemon, and the calendar ICS sync.
**Verify:** pytest passes: vault note round-trip, slug/id uniqueness, terminology fallback terms, Ollama client refuses non-local base URLs, pipeline writes a complete symptom note with correct frontmatter and source links, watcher processes a dropped inbox file, ICS parse updates provider visit dates.

### M3 — Knowledge Graph & FastAPI Backend
Implement the SQLite graph store and vault rebuild (explicit wikilinks/frontmatter edges, temporal 72h medication-change edges, semantic edges above a similarity threshold), the report generator (Markdown + PDF with deterministic fallback and disclaimer), and all FastAPI endpoints in Section 3, wired to the settings and vault.
**Verify:** pytest API suite with a temporary vault: health, text ingest, graph query/node, provider list, report generate + list, calendar import; graph contains explicit, temporal and (mocked) semantic edges; report `.md` contains disclaimer and provider/symptom sections; PDF is produced when WeasyPrint is available.

### M4 — Interactive Frontend (Next.js + React Flow)
Build the four views: Mind Map Explorer with typed/color-coded nodes and side drawer, Quick Brain-Dump Logger (text + audio upload), Provider Update Generator with one-click report creation + report list (including the offline HTML copy), and Exam Room Mode with report reader, offline cache fallback, "Open offline HTML", and advocacy drawer; the browser calls `/api` on its own origin via the Next proxy (no build-time API URL).
**Verify:** CI frontend job: `npm ci`, `npx tsc --noEmit`, `npm run build` all pass; the Playwright E2E workflow covers capture, report generation, Exam Room scripts drawer and the offline cache fallback.

### M5 — Companion Scripts & Integrations
Implement the MacBook research browser daemon (Firefox `places.sqlite` / Chromium `History` copy + delta extraction + POST to Hub), the Notion-to-Obsidian medication migration script, the Apple Shortcuts recipes document, Windows/macOS install helpers, the launchd plist samples, and the backup/restore tooling (`scripts/backup_vault.py` with optional AES-256-GCM encryption and `verify`, plus scheduled-task examples for Windows and launchd).
**Verify:** pytest covers browser-history delta extraction against a fake SQLite fixture, Notion CSV→Markdown conversion producing valid `02_Medications/` notes, and backup encryption/verify/tamper detection; docs lint checks shortcuts/launchd docs exist and reference the Tailscale Hub URL pattern.

### M6 — Guardrails, Offline Guarantee & Hardening
Add local-inference automated tests (transport-level assertion that every request made during inference/report generation targets a local host), offline report tests (`.md` always, self-contained offline `.html` always, `.pdf` when WeasyPrint exists), upload caps/quarantine, token auth + path/length limits, backup/restore/verify hardening, a real-stack smoke script (`scripts/smoke_local.py`), Playwright E2E tests for the core UI flows, full end-to-end API + guardrail suite, setup/troubleshooting docs, and confirm all CI jobs are green.
**Verify:** entire pytest suite passes (including the no-cloud guard, the exam-room offline report/HTML tests, and `test_offline_and_ops.py`); frontend build passes; `scripts/smoke_local.py` passes on the Hub with Ollama/Whisper/WeasyPrint available; README/SETUP cover the Tailscale + same-origin proxy/token guidance and the explicit "patient-reported summary, not a diagnosis" framing.

## 6. Non-Goals
- No cloud LLM/vision/transcription providers by default; the local-host guard is a hard requirement.
- No public port exposure; Tailscale mesh is the intended transport.
- No formal diagnosis engine or treatment recommendation system.
- No general-purpose browsing history capture on the MacBook (dedicated research profile only).
