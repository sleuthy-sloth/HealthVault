# HealthVault

A local-first, privacy-preserving personal health knowledge graph, symptom tracker, and clinical advocacy system built around an Obsidian vault.

See [SPEC.md](SPEC.md) for the full specification and build milestones, and [docs/SETUP.md](docs/SETUP.md) for installation on the Windows Hub, MacBook, iPhone, and iPad.

> **Before putting real health data in:** keep the vault **outside this git repo** (`VAULT_PATH` in `.env`), and set **`HEALTHVAULT_TOKEN`** before reaching the Hub from any other device. See "Safety framing" below and [docs/SETUP.md](docs/SETUP.md).

## Layout

| Path | What it is |
| --- | --- |
| `HealthVault/` | Obsidian vault **skeleton only** (templates + term allowlist; all real vault content is git-ignored) |
| `backend/` | FastAPI Hub: vault I/O, local Ollama AI, Whisper, LanceDB, SQLite graph, report generator |
| `frontend/` | Next.js + React Flow UI: Mind Map, Quick Logger, Provider Update Reports, Exam Room Mode |
| `companions/` | MacBook research browser daemon, iOS Shortcuts recipes, launchd plist |
| `scripts/` | Notion migration, structure verification, Windows install helper |
| `docs/` | Setup, architecture, milestones |
| `.github/workflows/ci.yml` | Backend tests, frontend typecheck/build, structure checks |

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

Frontend (dev): `cd frontend; npm install; npm run dev` → http://localhost:3000 (talks to the Hub via `NEXT_PUBLIC_API_BASE`; paste the Hub token into the header token box — it is stored in the browser only, never in the build). `NEXT_PUBLIC_API_BASE` is **build-time**: for the iPad, build with the Hub's Tailscale serve URL and rebuild whenever it changes — see [docs/SETUP.md](docs/SETUP.md) §4.

To reach the Hub from the Mac/iPhone/iPad: keep it bound to `127.0.0.1`, set `HEALTHVAULT_TOKEN`, and run `tailscale serve 8000`. Do not bind `0.0.0.0`.

## Safety framing

- **Vault never enters git:** keep the real vault outside the repo (`VAULT_PATH`). As a second line of defence, `.gitignore` ignores everything under the in-repo `HealthVault/` skeleton except `.gitkeep` files, templates, and the clinical-terms reference — symptom/medication/provider notes, photos, audio, reports, and `.ics` files cannot be committed by a stray `git add .`.
- **Authenticated API:** with `HEALTHVAULT_TOKEN` set, every `/api/*` request must present it (`X-HealthVault-Token` header or Bearer). With no token set, the API accepts **loopback clients only** — note `tailscale serve` proxies from loopback, so a token is mandatory before using it. Interactive API docs are disabled when a token is configured.
- **Local inference, honestly scoped:** every LLM/vision/embedding call is hard-checked to a local host (`localhost`, loopback, RFC1918, Tailscale `100.64.0.0/10`); otherwise the call is refused. Known exceptions to "everything local": Obsidian Sync and Tailscale are cloud-coordinated sync/transport services (E2EE/relayed); faster-whisper downloads model weights from Hugging Face on first use (no audio sent — set `WHISPER_LOCAL_FILES_ONLY=true` afterwards); iOS Dictate/Siri and iCloud Drive fallbacks can send data to Apple unless you avoid them (see `companions/ios_shortcuts.md`); and **research ingest fetches each newly saved URL once** (8s/512KB cap, public http/https hosts only, private/tailnet targets and redirects to them refused) to store a title/description/excerpt — the site sees the Hub's IP and the URL; set `HEALTHVAULT_RESEARCH_FETCH=0` to disable. The Mac daemon strips query strings/fragments, denylists banking/patient-portal/mail/password-manager domains by default, syncs bookmarks as well as history, posts in batches without skipping backlog, and refuses to post browsing history to a non-local/non-tailnet Hub URL.
- **Clinical guardrails in code, not just prompts:** LLM-suggested terms are accepted only from the allowlist in `_system/clinical_terms.md` (anything else, including a diagnosis, is dropped and flagged on the note); severity is patient-entered only and clamped 1–10; report narratives are sanitized and discarded if they contain diagnostic/treatment phrasing; reports always render current medications and recorded allergies.
- **Not a diagnosis:** generated reports are labeled *"Patient-Reported Symptom Summary & Clinical Terminology Reference"*.
- **Offline in the exam room:** reports are saved as `.md` and `.pdf` in the vault's `06_Reports/` so Obsidian Sync delivers them to the iPad — that file pair is the offline path; the web Exam Room view needs the Hub reachable.
- **Links are deterministic, not diagnostic:** new symptom notes get `related_meds` (med changes in the 72h before the symptom) and `related_research` (shared allowlisted terms/tags) populated at ingest, and the graph auto-rebuilds (debounced, coalesced) after ingest. Calendar import expands basic RRULEs, honours TZID/cancellations, matches providers strictly (ambiguous matches skipped), and never regresses `last_visit`.
