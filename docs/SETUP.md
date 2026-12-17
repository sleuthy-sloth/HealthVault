# Windows Hub — setup & runbook

Everything here runs locally on the Windows gaming laptop. No port is opened to the internet.

## 1. Prerequisites (install once)

- Python 3.11+ (from python.org or `winget install Python.Python.3.11` — check "Add to PATH")
- Node.js 20 LTS (for the local web UI)
- WSL2 only if you prefer Docker; the Hub runs natively on Windows too
- [Ollama for Windows](https://ollama.com/download) (GPU-accelerated)
- [Tailscale for Windows](https://tailscale.com/download)
- Obsidian desktop, signed in to Obsidian Sync for `HealthVault/`

> Ask before installing system-level services. `scripts/install_windows.ps1 -InstallOllama` can install Ollama via winget and pull the models from `.env`, but you can also install it by hand.

## 2. Configure

```powershell
cd HealthVault            # repo root
copy .env.example .env
notepad .env               # set model names for your VRAM; keep OLLAMA_BASE_URL local
```

Suggested models (swap freely in `.env`):
- `LLM_MODEL=qwen2.5:14b` (or `llama3.1:8b` for 8 GB VRAM)
- `VISION_MODEL=llama3.2-vision` (or `qwen2.5vl`)
- `EMBED_MODEL=nomic-embed-text`
- `WHISPER_MODEL=small` (use `large-v3` if you have the VRAM)

Pull the models once:

```powershell
ollama pull nomic-embed-text
ollama pull qwen2.5:14b
ollama pull llama3.2-vision
```

## 3. Backend (FastAPI Hub)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt -r requirements-ai.txt
copy ..\.env .env   # or set the same env vars; Settings reads .env from the working dir
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Check: <http://127.0.0.1:8000/api/health> should report `"local_only": true`, vault status, and Ollama availability.

Bind to `127.0.0.1` by default. To reach the Hub from the Mac/iPhone/iPad over Tailscale, either:

- run `uvicorn app.main:app --host 0.0.0.0 --port 8000` **and** add a Windows Firewall rule that only allows `100.64.0.0/10` (the Tailscale CGNAT range) and localhost, or
- keep `127.0.0.1` and run `tailscale serve 8000` (HTTPS on your tailnet — best for iOS Shortcuts).

Firewall rule (elevated PowerShell, opt-in):

```powershell
New-NetFirewallRule -DisplayName "HealthVault Hub (Tailscale only)" -Direction Inbound `
  -Protocol TCP -LocalPort 8000 -RemoteAddress 100.64.0.0/10 -Action Allow
```

The Hub refuses any inference URL whose host is not localhost, loopback, RFC1918, or `100.64.0.0/10` — a typo like `https://api.openai.com` makes it raise instead of leaking PHI.

## 4. Frontend (Next.js)

```powershell
cd frontend
npm install
npm run dev        # http://localhost:3000
```

For the iPad, serve it on the Hub and open `http://<windows-tailscale-ip>:3000` over the tailnet, or keep using the local Dev URL on the laptop itself. Set `NEXT_PUBLIC_API_BASE` in `frontend/.env.local` if the API is not on `http://127.0.0.1:8000` (e.g. `http://100.x.y.z:8000`).

## 5. Obsidian vault

Open the repo's `HealthVault/` folder as a vault (or point it at your synced vault and set `VAULT_PATH` in `.env`). Install/keep the core **Templates** plugin pointed at `_system/templates/` and enable **Obsidian Sync** (end-to-end encrypted) for the vault and attachments.

Optional: install the community **Advanced URI** plugin if you want the Shortcuts fallback to open directly into a vault note.

The Hub watches `00_Inbox/` automatically: drop an audio memo, photo, or `.txt`/`.md` file there and it is transcribed/described/structured into `01_Symptoms/`, with the original archived under `00_Inbox/_processed/`. Voice/photo source files are copied into `03_Media/YYYY-MM/`.

## 6. Verify everything locally

```powershell
# backend tests
cd backend
pytest

# structure check
cd ..
python scripts/verify_structure.py
```

CI (`.github/workflows/ci.yml`) runs the same checks on push: structure, pytest, and the frontend typecheck + build. Push the repo to GitHub to see them run.

## 7. Guardrails

- **Zero cloud PHI leakage** — all Ollama calls hit `OLLAMA_BASE_URL` (local); `test_no_cloud.py` records every request host during inference and report generation and fails on any non-local host.
- **Non-diagnostic** — every report is titled *"Patient-Reported Symptom Summary & Clinical Terminology Reference"* and carries *"not a medical diagnosis"*.
- **Offline exam room** — each report is saved as `.md` and `.pdf` in `06_Reports/`; if WeasyPrint is missing, the Markdown is still written and the API reports a warning.
