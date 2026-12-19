# Build Milestones

Authoritative definitions of M1–M6 from SPEC.md Section 5. Do not start a milestone
until the previous one's verification passes.

**Status:** all six milestones are implemented. GitHub Actions CI passes all three jobs
(structure, pytest, frontend typecheck/build) on `main` at `f5397ba`. Follow-up hardening
commits added token auth, upload quarantine, deterministic ingest links, backup/restore,
voice recording, corrections and bounded research fetching; the definitions below include
those final-state checks.

## M1 — Repository Scaffold, Vault Schema & CI
- Layout, git-ignored vault skeleton + templates, manifests, `.env.example`, docs
  (`SETUP.md`, `ARCHITECTURE.md`, `BACKUP.md`), CI workflow.
- Verify: `python scripts/verify_structure.py` (required files include auth/notes API,
  backup script, new tests and components; templates parse; all Python compiles); CI
  structure job; backend imports compile.

## M2 — Local AI & Indexing Engine (Backend Core)
- Vault I/O (atomic writes, id lookup, allowlisted terminology + `_system/clinical_terms.md`),
  local Ollama client + local-host guard, prompts, terminology fallback, Whisper wrapper,
  LanceDB vector store (replace + prune on rebuild), ingest pipeline (text/voice/photo/research
  with deterministic `related_meds`/`related_research` links and bounded, SSRF-guarded research
  URL fetching), watchdog watcher, ICS sync (RRULE expansion, TZID, EXDATE, cancellations,
  strict provider matching, `last_visit` never regresses).
- Verify: pytest — vault round-trip, slug/id, terminology allowlist/fallback, non-local URL
  refused, upload caps + magic-byte sniffing + quarantine, pipeline writes a complete symptom
  note and links, watcher processes inbox files, calendar updates providers
  (`test_critical_fixes.py`, `test_majors_*.py`).

## M3 — Knowledge Graph & FastAPI Backend
- SQLite graph store + vault rebuild (replace semantics with `removed_nodes`/`vectors_pruned`,
  explicit / 72h-after-temporal / semantic edges, round-robin semantic budget, semantic edges
  preserved while Ollama is down), report generator (Markdown + PDF, sanitized narrative,
  current medications + allergies rendered), all endpoints from SPEC Section 3 plus
  `PATCH /api/notes/{id}` corrections, token auth + browser session-cookie sign-in
  (`POST /api/auth/session` exchanges `HEALTHVAULT_TOKEN` for a short `HttpOnly`,
  `SameSite=Strict` cookie; `POST /api/auth/logout` clears it; loopback-only when token
  is unset), and debounced graph auto-rebuild after ingest.
- Verify: pytest API suite with a temporary vault — auth (header token still works,
  cookie sign-in / expiry / invalid / logout, `test_session_auth.py`), health, ingest,
  graph, providers, reports, notes correction, calendar, media; graph edges of all three
  kinds; disclaimer present in report; deletion propagation in rebuild.

## M4 — Interactive Frontend (Next.js + React Flow)
- Four views plus Hub token box, VoiceRecorder (upload + fallback guidance), CorrectionEditor
  (severity + allowlisted clinical terms) and SafeMarkdown (token-authenticated Hub media only).
- Verify: CI frontend job — `npm ci`, `npx tsc --noEmit`, `npm run build`.

## M5 — Companion Scripts & Integrations
- MacBook research browser daemon (history + bookmarks, batched posts, URL hygiene, domain
  denylist, local/tailnet Hub guard), Notion migration, iOS Shortcuts doc (token header,
  response-based failure detection), backup/restore/deletion runbook + `scripts/backup_vault.py`,
  install helpers, launchd plist sample.
- Verify: pytest — browser-history delta extraction on a fixture DB, Notion CSV→Markdown
  conversion into `02_Medications/`, backup/restore checks (`test_majors_data.py`); structure
  check covers `docs/BACKUP.md` and the Shortcuts/launchd files.

## M6 — Guardrails, Offline Guarantee & Hardening
- Zero-cloud transport assertion tests, offline report tests (Markdown + self-contained
  offline HTML with CSP and `<details>` scripts drawer; PDF when WeasyPrint is present),
  upload caps/quarantine, API token auth + path/length limits, same-origin Next `/api`
  proxy (no build-time API URL), encrypted + scheduled backups (`--encrypt`, verify drill,
  Windows Task Scheduler / launchd samples), real-stack smoke script and Playwright E2E
  workflow, full suite, all CI jobs green.
- Verify: complete pytest suite including the no-cloud guard, offline HTML report test,
  encrypted backup round-trip/verify/tamper tests and smoke helper tests
  (`test_offline_and_ops.py`); frontend typecheck/build; `scripts/smoke_local.py` on the
  Hub; `e2e.yml` Playwright job; setup docs cover Tailscale/proxy/token/non-diagnostic
  framing and the documented research-fetch exception.
