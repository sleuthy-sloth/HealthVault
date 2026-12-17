# HealthVault

A 100% local, privacy-preserving personal health knowledge graph, symptom tracker, and clinical advocacy system built around an Obsidian vault.

See [SPEC.md](SPEC.md) for the full specification and build milestones, and [docs/SETUP.md](docs/SETUP.md) for installation on the Windows Hub, MacBook, iPhone, and iPad.

## Layout

| Path | What it is |
| --- | --- |
| `HealthVault/` | Obsidian vault skeleton (schemas in `_system/templates/`) |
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
copy .env.example .env                        # edit model names / vault path
cd backend
python -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt -r requirements-ai.txt
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Frontend (dev): `cd frontend; npm install; npm run dev` → http://localhost:3000 (proxies to the Hub via `NEXT_PUBLIC_API_BASE`).

## Safety framing

- **Zero cloud PHI leakage:** every LLM/vision/embedding/transcription call is hard-checked to a local host (`localhost`, loopback, RFC1918, Tailscale `100.64.0.0/10`); otherwise the call is refused.
- **Not a diagnosis:** generated reports are labeled *"Patient-Reported Symptom Summary & Clinical Terminology Reference"*.
- **Offline in the exam room:** reports are saved as `.md` and `.pdf` in `HealthVault/06_Reports/` so Obsidian Sync delivers them to the iPad.
