# Build Milestones

Authoritative definitions of M1–M6 from SPEC.md Section 5. Do not start a milestone
until the previous one's verification passes.

## M1 — Repository Scaffold, Vault Schema & CI
- Layout, vault skeleton + templates, manifests, docs, CI workflow.
- Verify: `python scripts/verify_structure.py`; CI structure job; backend imports compile.

## M2 — Local AI & Indexing Engine (Backend Core)
- Vault I/O, local Ollama client + local-host guard, prompts, terminology fallback,
  Whisper wrapper, LanceDB vector store, ingest pipeline, watchdog watcher, calendar ICS.
- Verify: pytest — vault round-trip, slug/id, terminology fallback, non-local URL refused,
  pipeline writes complete symptom note, watcher processes inbox file, ICS updates providers.

## M3 — Knowledge Graph & FastAPI Backend
- SQLite graph store + vault rebuild (explicit/temporal/semantic edges), report generator
  (.md + .pdf), all endpoints from SPEC Section 3.
- Verify: pytest API suite with temp vault — health, ingest, graph, providers, reports,
  calendar; graph edges of all three kinds; disclaimer present in report; PDF when available.

## M4 — Interactive Frontend (Next.js + React Flow)
- Four views: Mind Map Explorer, Quick Brain-Dump Logger, Provider Update Generator,
  Exam Room Mode.
- Verify: CI frontend job — `npm install`, `npx tsc --noEmit`, `npm run build`.

## M5 — Companion Scripts & Integrations
- MacBook research browser daemon, Notion migration, iOS Shortcuts doc, install helpers,
  launchd plist sample.
- Verify: pytest — browser-history delta extraction on fixture DB, Notion CSV→Markdown
  conversion into `02_Medications/`; doc lint for Shortcuts/launchd files.

## M6 — Guardrails, Offline Guarantee & Hardening
- Zero-cloud transport assertion tests, offline report tests, full suite, setup docs,
  all CI jobs green.
- Verify: complete pytest suite including no-cloud guard and offline report test; frontend
  build; setup docs cover Tailscale/firewall and non-diagnostic framing.
