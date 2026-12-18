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
  - Tailscale connects all four devices over a private WireGuard mesh so Apple devices can securely reach the Windows Hub API (`http://<windows-tailscale-ip>:8000`) without exposing any ports to the public internet.

## 2. Core Data Layer: Obsidian Vault Schema
All persistent user data lives as plain Markdown files with YAML frontmatter inside the Obsidian vault so it remains human-readable, portable, and offline-accessible on the iPad.

```
HealthVault/
├── 00_Inbox/                  # Raw voice memos, quick photos, uncategorized dumps
├── 01_Symptoms/               # Processed symptom logs (YYYY-MM-DD-slug.md)
├── 02_Medications/            # Active meds & changelog (migrated from Notion)
├── 03_Media/                  # Symptom/body photos organized by YYYY-MM/
├── 04_Research/               # Auto-ingested browser history, bookmarks, summaries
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
related_meds: ["[[Med-Name]]"]
related_media: ["[[03_Media/2026-12/flush_01.jpg]]"]
related_research: ["[[04_Research/histamine-flushing-study]]"]
status: processed
```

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
- **Vault Watcher Daemon** (`backend/app/services/watcher.py`): Uses Python `watchdog` to monitor `HealthVault/`. When a new audio file, photo, or raw note lands in `00_Inbox/`, automatically transcribes/describes it, extracts structured symptom fields, suggests clinical terminology, links relevant existing notes via vector similarity, writes the structured Markdown note to `01_Symptoms/`, and updates the LanceDB index and knowledge graph SQLite table.

### Module 2: Knowledge Graph & Mind Map Engine
- **Graph Builder** (`backend/app/services/graph_store.py`): Maintains a lightweight SQLite graph index (nodes and edges tables) synced from the Obsidian vault.
  - Node types: `symptom`, `medication`, `research`, `media`, `provider`, `body_system`.
  - Edge types:
    - Explicit links: Obsidian `[[wikilinks]]` and YAML `related_*` fields.
    - Temporal links: Symptoms occurring within 72 hours of a medication changelog entry.
    - Semantic links: High cosine-similarity matches between a symptom note and a research article (with an AI-generated 1-sentence "Why this is relevant" edge label so she never has to re-read whole articles to remember why she saved them).

### Module 3: FastAPI Backend (`backend/app/main.py`)
Expose the following endpoints bound to `127.0.0.1:8000`, reached from other devices via `tailscale serve 8000`. Every `/api/*` request requires the `HEALTHVAULT_TOKEN` shared secret (`X-HealthVault-Token` header or Bearer); with no token configured the API accepts loopback clients only. Never bind `0.0.0.0`:

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/health` | Hub, Ollama, vault, and index status |
| POST | `/api/ingest/text` | Quick symptom brain-dump |
| POST | `/api/ingest/voice` | Audio file → Whisper → symptom note |
| POST | `/api/ingest/photo` | Photo → vision description → symptom note |
| POST | `/api/ingest/research` | URL batch → research note (from Mac daemon / Shortcuts) |
| GET | `/api/graph` | Nodes + edges for the Mind Map |
| GET | `/api/graph/node/{id}` | Note body, media, relevance explanations |
| POST | `/api/graph/rebuild` | Re-index vault into graph + vectors |
| GET | `/api/providers` | Providers with last/next visit |
| POST | `/api/reports/generate/{provider_id}` | Build Provider Update Report (`.md` + `.pdf`) |
| GET | `/api/reports` | List generated reports |
| POST | `/api/calendar/import` | Import read-only ICS and sync provider dates |

### Module 4: Interactive Frontend (`frontend/`)
- **Stack:** Next.js (App Router) + TypeScript + Tailwind CSS + React Flow (`@xyflow/react`) for touch-friendly zoom/pan on iPad.
- **Views:**
  1. **Mind Map Explorer (Home):** Interactive node graph color-coded by type (Symptoms, Meds, Research, Photos). Tapping a node opens a side drawer showing the note, embedded photos, and AI-generated relevance explanations.
  2. **Quick Brain-Dump Logger:** Low-friction chat/voice UI designed for executive dysfunction—no giant checkbox grids required; accepts "I feel weird and dizzy when I stand up" and handles structuring automatically.
  3. **Provider Update Generator:** Displays upcoming providers (synced from `05_Providers/` or optional ICS/CalDAV calendar feed). One-click "Generate Update Report" button that builds a concise summary of every new symptom, severity trend, med change, and relevant photo since the last visit with that specific provider.
  4. **Exam Room Mode (iPad View):** Clean, high-contrast reader for generated reports with a toggleable "Advocacy & Charting Scripts" drawer (pre-written verbiage so she doesn't have to formulate responses live during a stressful appointment).

### Module 5: Companion Scripts & Integrations
1. **MacBook Research Browser Daemon** (`companions/mac_browser_sync.py`):
   - Runs via `launchd` every 15 minutes on the MacBook.
   - Reads the SQLite database of a dedicated browser profile (e.g. a separate Firefox profile `places.sqlite` or Chromium profile `History`/`Bookmarks`—never her general browsing).
   - Copies the SQLite file to a temp path (avoiding browser lock errors), extracts new URLs since the last run, and POSTs them to the Windows Hub's `/api/ingest/research` endpoint.
2. **Notion-to-Obsidian Migration Script** (`scripts/migrate_notion.py`):
   - Parses exported Notion CSV + Markdown zips of her existing Medication Database and Changelog and converts them into clean `02_Medications/` Markdown files with YAML frontmatter.
3. **Apple Shortcuts Specs** (`companions/ios_shortcuts.md`):
   - Provide exact step-by-step Shortcut recipes for iPhone/iPad:
     - Log Symptom (Voice): Record Audio → POST to `http://<tailscale-ip>:8000/api/ingest/voice` (fallback: save audio to Obsidian `00_Inbox/` if Hub is offline).
     - Log Symptom (Photo): Take/Select Photo + Prompt for quick note → POST to `/api/ingest/photo` (fallback: save to `00_Inbox/`).
     - Save Medical Research: Share Sheet URL → POST to `/api/ingest/research`.
4. **Calendar Integration** (`backend/app/services/calendar_sync.py`):
   - Optional read-only ICS / CalDAV parser that detects appointments matching provider names in `05_Providers/` and automatically updates `last_visit` and `next_visit` dates.

## 4. Clinical Framing & Safety Guardrails
- **Local inference:** All LLM, vision, and embedding calls must hit local endpoints (`localhost:11434`); non-local URLs are refused. Transcription is local Python (faster-whisper; model weights download from Hugging Face on first use unless `WHISPER_LOCAL_FILES_ONLY` is set — no audio is sent). Add an automated test asserting no outbound external HTTP calls occur during inference or report generation. Documented exceptions: Obsidian Sync / Tailscale coordination, optional iOS dictation/iCloud fallbacks (warned against in `companions/ios_shortcuts.md`).
- **Authenticated API + vault out of git:** `HEALTHVAULT_TOKEN` required for non-loopback access; real vault lives outside the repo (`VAULT_PATH`), in-repo skeleton content git-ignored.
- **Clinical guardrails in code:** allowlisted terminology only (diagnoses dropped/flagged), patient-entered severity, sanitized report narrative, current medications + allergies always rendered.
- **Non-Diagnostic Framing:** All clinical terminology suggestions (ICD-10 / SNOMED / CPT-style framing) must be labeled clearly as "Patient-Reported Symptom Summary & Clinical Terminology Reference"—bridging communication without claiming a formal medical diagnosis.
- **Offline Exam-Room Guarantee:** Every generated Provider Update Report must be saved as both a static `.md` file and a print-ready `.pdf` (via WeasyPrint or Playwright) inside `06_Reports/` so Obsidian Sync pushes it to the iPad before the appointment.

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
Build the four views: Mind Map Explorer with typed/color-coded nodes and side drawer, Quick Brain-Dump Logger (text + audio upload), Provider Update Generator with one-click report creation + report list, and Exam Room Mode with report reader and advocacy drawer.
**Verify:** CI frontend job: `npm install`, `npx tsc --noEmit`, `npm run build` all pass.

### M5 — Companion Scripts & Integrations
Implement the MacBook research browser daemon (Firefox `places.sqlite` / Chromium `History` copy + delta extraction + POST to Hub), the Notion-to-Obsidian medication migration script, the Apple Shortcuts recipes document, Windows/macOS install helpers, and the launchd plist sample.
**Verify:** pytest covers browser-history delta extraction against a fake SQLite fixture and Notion CSV→Markdown conversion producing valid `02_Medications/` notes; docs lint checks shortcuts/launchd docs exist and reference the Tailscale Hub URL pattern.

### M6 — Guardrails, Offline Guarantee & Hardening
Add local-inference automated tests (transport-level assertion that every request made during inference/report generation targets a local host), offline report tests (`.md` always, `.pdf` when WeasyPrint exists), full end-to-end API + guardrail suite, setup/troubleshooting docs, and confirm all CI jobs are green.
**Verify:** entire pytest suite passes (including the no-cloud guard and the exam-room offline report test); frontend build passes; README/SETUP contain the Tailscale + localhost firewall guidance and the explicit "patient-reported summary, not a diagnosis" framing.

## 6. Non-Goals
- No cloud LLM/vision/transcription providers by default; the local-host guard is a hard requirement.
- No public port exposure; Tailscale mesh is the intended transport.
- No formal diagnosis engine or treatment recommendation system.
- No general-purpose browsing history capture on the MacBook (dedicated research profile only).
