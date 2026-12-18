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
                 ├─ services/calendar_sync.py     read-only ICS -> provider dates
                 ├─ services/pipeline.py     ingest text/voice/photo/research
                 ├─ services/watcher.py      watchdog on 00_Inbox/
                 └─ api/*                    health, ingest, graph, reports, media, calendar
```

## Data flow

1. **Capture** — text/voice/photo via the UI, iPhone Shortcuts (`/api/ingest/*`), or a file dropped into `00_Inbox/` (watcher). Nothing is fetched from the internet.
2. **Structure** — Whisper → transcript; vision model → objective description; LLM → JSON symptom fields with clinical terminology hints; deterministic fallback if Ollama or an extra is missing. The result is a Markdown note in `01_Symptoms/` with YAML frontmatter, and the source media is copied to `03_Media/YYYY-MM/`.
3. **Index** — each symptom/research note is embedded (`nomic-embed-text`) and stored in the LanceDB table `notes`.
4. **Graph rebuild** (`POST /api/graph/rebuild`) — rebuilds the SQLite graph from the vault:
   - `explicit` edges from `related_meds` / `related_research` and body `[[wikilinks]]`;
   - `temporal` edges for symptoms within 72 h of a medication changelog entry;
   - `semantic` edges for symptoms ↔ research above a cosine-similarity threshold, labeled with a one-sentence LLM "why relevant" (fallback: similarity score);
   - `media` edges for linked photos.
5. **Generate report** (`POST /api/reports/generate/{provider_id}`) — collects symptoms, severity trend, medication changes, photos, and relevant research since the provider's `last_visit`; writes `06_Reports/YYYY-MM-DD-<provider>-update.md` and a print-ready `.pdf` (WeasyPrint, if installed) with the disclaimer. Obsidian Sync delivers both to the iPad before the appointment.
6. **Exam Room Mode** (`/exam?path=...`) — renders the cached Markdown in high-contrast format with a toggleable Advocacy & Charting Scripts drawer.

## Local-inference guard + auth

`backend/app/config.py` defines `is_local_host` / `assert_local_url`: only `localhost`, loopback, RFC1918/link-local, and Tailscale `100.64.0.0/10` are allowed. `OllamaClient` validates its base URL at construction and re-checks every request URL through the injected `httpx.Client` before sending. Tests use a recording `httpx.MockTransport` to assert the report-generation inference path touches only local hosts.

API auth (`backend/app/api/auth.py`): with `HEALTHVAULT_TOKEN` set, every `/api/*` request must present it (constant-time compare); unset means loopback-only. CORS allows exact configured origins plus loopback/Tailscale-CGNAT patterns, no credentials. The Mac daemon refuses non-local/non-tailnet Hub URLs. Frontend Markdown rendering blocks remote images (Hub media only, fetched with the token header). Known non-local exceptions: Obsidian Sync/Tailscale coordination, first-use Whisper model download, optional iOS dictation/iCloud fallbacks.

## Storage

| Store | Location | Notes |
| --- | --- | --- |
| Vault | `VAULT_PATH` (outside repo) | Plain Markdown + YAML; editable in Obsidian; in-repo skeleton is templates only, content git-ignored |
| Graph | `<GRAPH_DB_PATH>` | SQLite, rebuilt from the vault |
| Vectors | `<LANCEDB_PATH>` | Embedded LanceDB table `notes` |
| Reports | `<vault>/06_Reports/` | `.md` + `.pdf`, synced to the iPad |
| Config | `.env` | Model names, paths, watcher toggle, `HEALTHVAULT_TOKEN` |
