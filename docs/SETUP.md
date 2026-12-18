# Windows Hub — setup & runbook

Everything here runs locally on the Windows gaming laptop. No port is opened to the internet.

**Two rules before real health data goes in:** (1) keep the vault **outside this git repo** (`VAULT_PATH` in `.env`); (2) set **`HEALTHVAULT_TOKEN`** before reaching the Hub from any other device. The in-repo `HealthVault/` skeleton is git-ignored except templates as a second line of defence, but outside-the-repo is the real fix.

## 1. Prerequisites (install once)

- Python 3.11+ (from python.org or `winget install Python.Python.3.11` — check "Add to PATH")
- Node.js 20 LTS (for the local web UI)
- WSL2 only if you prefer Docker; the Hub runs natively on Windows too
- [Ollama for Windows](https://ollama.com/download) (GPU-accelerated)
- [Tailscale for Windows](https://tailscale.com/download)
- Obsidian desktop, signed in to Obsidian Sync for your vault (outside the repo; see §5)

> Ask before installing system-level services. `scripts/install_windows.ps1 -InstallOllama` can install Ollama via winget and pull the models from `.env`, but you can also install it by hand.

## 2. Configure

```powershell
cd HealthVault            # repo root
copy .env.example .env
notepad .env               # VAULT_PATH (outside repo), HEALTHVAULT_TOKEN, model names
python -c "import secrets; print(secrets.token_urlsafe(32))"   # generate the token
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

Check (with your token): `curl -H "X-HealthVault-Token: <token>" http://127.0.0.1:8000/api/health`
should report `"local_only": true` (computed from the Ollama host, not hardcoded), vault
status, and Ollama availability. Without a token configured, only loopback clients are
accepted — fine for same-machine development, **not** for exposure: `tailscale serve`
proxies requests from loopback, so it would bypass the loopback check. A token is
mandatory before any of the following.

Bind to `127.0.0.1` always. To reach the Hub from the Mac/iPhone/iPad over Tailscale:

1. Set `HEALTHVAULT_TOKEN` in `.env` and restart the Hub.
2. Run `tailscale serve 8000` (HTTPS on your tailnet — best for iOS Shortcuts).
3. Give each client the token: frontend header token box, Shortcuts header
   (`companions/ios_shortcuts.md`), Mac daemon `HEALTHVAULT_TOKEN` env.

Do **not** bind `0.0.0.0`. Tailscale is a network boundary, not authorization —
the token is the authorization. Interactive API docs (`/docs`) are disabled when a
token is configured.

The Hub refuses any inference URL whose host is not localhost, loopback, RFC1918, or `100.64.0.0/10` — a typo like `https://api.openai.com` makes it raise instead of leaking PHI.

## 4. Frontend (Next.js)

```powershell
cd frontend
npm install
npm run dev        # http://localhost:3000
```

For the iPad, serve the frontend on the Hub (e.g. `tailscale serve 3000` alongside the API) and open it over the tailnet, or keep using the local dev URL on the laptop itself. Set `NEXT_PUBLIC_API_BASE` in `frontend/.env.local` to the Hub's tailnet URL if the API is not on `http://127.0.0.1:8000`. `NEXT_PUBLIC_*` values are baked into the build — never put the token there; paste it into the header token box in the UI instead (stored in that browser's localStorage).

## 5. Obsidian vault

Create the real vault **outside the repo** (e.g. `~/HealthVault`), copy the repo skeleton's
`HealthVault/_system/` (templates + `clinical_terms.md` allowlist) into it, set `VAULT_PATH`
to it in `.env`, and open that folder in Obsidian. The Hub creates the numbered subfolders
on first run. Install/keep the core **Templates** plugin pointed at `_system/templates/`
and enable **Obsidian Sync** (end-to-end encrypted) for the vault and attachments — note
Obsidian Sync and Tailscale are cloud-coordinated services (E2EE/relayed), so "local-first"
means inference and storage are local, not that no cloud service is involved anywhere.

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

- **Local inference** — all Ollama calls hit `OLLAMA_BASE_URL` (local) and non-local URLs are refused; `test_no_cloud.py` records every request host during inference and report generation and fails on any non-local host. Exceptions to know about: faster-whisper downloads model weights from Hugging Face on first use (no audio sent; set `WHISPER_LOCAL_FILES_ONLY=true` after), and Obsidian Sync/Tailscale coordination. iOS Dictate/Siri and iCloud fallbacks are Apple-cloud — see `companions/ios_shortcuts.md`.
- **Authenticated API** — token required when `HEALTHVAULT_TOKEN` is set; loopback-only otherwise. CORS allows exact configured origins plus loopback/Tailscale-CGNAT patterns, no credentials.
- **Vault out of git** — real vault outside the repo; in-repo skeleton content git-ignored except templates/.gitkeep.
- **Clinical guardrails** — allowlisted terms only (diagnoses dropped + flagged), patient-entered severity, sanitized report narrative, current meds + allergies always rendered.
- **Non-diagnostic** — every report is titled *"Patient-Reported Symptom Summary & Clinical Terminology Reference"* and carries *"not a medical diagnosis"*.
- **Offline exam room** — each report is saved as `.md` and `.pdf` in `06_Reports/`; if WeasyPrint is missing, the Markdown is still written and the API reports a warning.
