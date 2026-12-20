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
2. Expose **one** HTTPS origin on the tailnet: either
   `tailscale serve --bg --https=443 http://127.0.0.1:3000` for the built Next UI
   (recommended — Next proxies `/api/*` to the Hub, so the UI, iOS Shortcuts and the Mac
   daemon all use it) or `tailscale serve --bg --https=443 http://127.0.0.1:8000` for
   direct Hub API access.
3. Give each client the token: for the frontend, click **Sign in** in the header and paste
   `HEALTHVAULT_TOKEN` (the Hub exchanges it for a short `HttpOnly`, `SameSite=Strict`
   session cookie; the token is not stored in the browser); Shortcuts header
   (`companions/ios_shortcuts.md`), Mac daemon `HEALTHVAULT_TOKEN` env.

Do **not** bind `0.0.0.0`. Tailscale is a network boundary, not authorization —
the token is the authorization. Interactive API docs (`/docs`) are disabled when a
token is configured.

The Hub refuses any inference URL whose host is not localhost, loopback, RFC1918, or `100.64.0.0/10` — a typo like `https://api.openai.com` makes it raise instead of leaking PHI.

## 4. Frontend (Next.js)

The browser calls `/api/...` on its own origin, and the Next server proxies `/api/*`
to the loopback Hub (`HUB_ORIGIN`, default `http://127.0.0.1:8000`). Nothing
device-specific is baked in: build once, and expose only the UI port over Tailscale.

```powershell
cd frontend
npm ci
npm run dev          # http://localhost:3000 — dev; /api is proxied to the Hub
```

For the iPad (or any device on the tailnet):

```powershell
cd frontend
npm ci
npm run build
npx next start -H 127.0.0.1 -p 3000
# one tailscale serve entry covers the UI *and* the /api it proxies:
tailscale serve --bg --https=443 http://127.0.0.1:3000
# iPad opens https://<your-hub>.<tailnet>.ts.net
```

Notes:

- **The token is still required** beyond loopback: click **Sign in** in the UI header and
  paste `HEALTHVAULT_TOKEN`. The Hub exchanges it for a short-lived session cookie
  (`HttpOnly`, `SameSite=Strict`, default 12 h via `SESSION_TTL_SECONDS`) that the Next
  proxy forwards to the Hub; the token is never stored in this browser and page scripts
  cannot read the cookie. The header shows **Signed in**, **Session expired** (enter the
  token again), or the no-token loopback state. Shortcuts, the Mac daemon and curl keep
  using the `X-HealthVault-Token` header. Never put the token in `NEXT_PUBLIC_*`. Set
  `SESSION_COOKIE_SECURE=true` when all browser access is HTTPS (e.g. through
  `tailscale serve`); the default works with `http://127.0.0.1:3000` development.
- The same `https://<your-hub>.<tailnet>.ts.net` origin works for iOS Shortcuts and the
  Mac daemon too (`/api/...` is proxied by Next to the Hub); a second
  `tailscale serve 8000` is optional for direct API access. The Mac daemon accepts
  `*.ts.net` hosts.
- With the default relative API base there are no CORS preflights. `CORS_ORIGINS` only
  matters if you set `NEXT_PUBLIC_API_BASE` to call the Hub on a different origin; add
  that exact origin and restart the Hub.
- `HUB_ORIGIN` is read by the Next config (only needed if the Hub is not on
  `127.0.0.1:8000`; rebuild after changing it). Next must run on the Windows Hub machine
  so it can reach the loopback Hub.
- If you do set `NEXT_PUBLIC_API_BASE`, it is **build-time** (Next inlines it into the
  bundle): rebuild/restart after changing it. The default (empty) uses the same origin.
- Offline at the appointment: the synced `.md`/`.pdf` pair and the self-contained
  **offline HTML** copy (`…-update.html`: inline CSS, no scripts, no network, scripts in
  a `<details>` drawer) live in `06_Reports/`; open the HTML from Files/Obsidian on the
  iPad with no Hub at all. The web Exam Room view also keeps a cached copy of the last
  report in the browser: by default it is unencrypted localStorage, and an optional
  passcode lock in **Cache settings** encrypts cached reports with WebCrypto AES-GCM (key
  derived from the passcode with PBKDF2-SHA256; the passcode is not stored). After a
  reload the cache starts locked, prompts to unlock, and falls back to the Hub while
  locked; locked / unlocked / unencrypted is shown on the toolbar button, and cached
  reports can be cleared from the same drawer. Encrypted cache needs a secure context
  (HTTPS/Tailscale or localhost) for WebCrypto. Provider Update Reports can embed photos
  linked from symptoms since the last visit as base64 data URIs in the PDF and offline
  HTML (no network fetch; per-image/total caps `REPORT_EMBED_MAX_IMAGE_MB` /
  `REPORT_EMBED_MAX_TOTAL_MB`; toggle on the Reports page; Markdown keeps its links;
  skipped photos are listed as not embedded in the report). Exam Room Mode also has
  touch-friendly reading controls — an **A−/A/A+** text-size scale (90%–150%, active level
  shown) and a **high-contrast** toggle — applied to the report article and the advocacy
  scripts drawer with system fonts, persisted per device in localStorage; the generated
  offline HTML/PDF are unaffected. An optional **idle auto-lock** in the same cache settings drawer (2–60 minute timeout) warns 1 minute before locking, locks the offline cache key, calls the Hub logout endpoint to clear the browser session and shows the sign-in prompt; pointer/keyboard/touch activity resets it, and it waits for an active voice recording or report generation to finish. The header **Theme** select (Light / Dark / System) is per device (`healthvault-theme` in localStorage; System follows the OS colour scheme) and switches the web UI — navigation, Mind Map, Reports, Timeline, Capture, Search, Exam Room and the wallet card — to a dark palette; the generated offline HTML/PDF and the printed wallet card stay black-on-white. The `/adherence` screen stores Taken/Skipped check-ins in each medication note's `adherence` frontmatter (one entry per day; tap the active choice again to clear it) — no extra vault files are created.
- `npx next start -H 0.0.0.0 -p 3000` also works and exposes the UI to the whole LAN,
  not just the tailnet — the API token still gates data, but loopback + `tailscale serve`
  above is the recommended setup.

## 5. Obsidian vault

Create the real vault **outside the repo** (e.g. `~/HealthVault`), copy the repo skeleton's
`HealthVault/_system/` (templates + `clinical_terms.md` allowlist) into it, set `VAULT_PATH`
to it in `.env`, and open that folder in Obsidian. The Hub creates the numbered subfolders
on first run. Install/keep the core **Templates** plugin pointed at `_system/templates/`
and enable **Obsidian Sync** (end-to-end encrypted) for the vault and attachments — note
Obsidian Sync and Tailscale are cloud-coordinated services (E2EE/relayed), so "local-first"
means inference and storage are local, not that no cloud service is involved anywhere.

Optional: install the community **Advanced URI** plugin if you want the Shortcuts fallback to open directly into a vault note.

For the `/card` emergency wallet card, copy `_system/templates/emergency_contacts.md` to `_system/emergency_contacts.md` and fill in each contact's name/relation/phone, and set `phone` in each provider note in `05_Providers/` (allergies come from the `allergies` lists in provider and medication notes). The Hub watches `00_Inbox/` automatically: drop an audio memo, photo, or `.txt`/`.md` file there and it is transcribed/described/structured into `01_Symptoms/`, with the original archived under `00_Inbox/_processed/`. Voice/photo source files are copied into `03_Media/YYYY-MM/`.

## 6. Verify everything locally

```powershell
# backend tests
cd backend
pytest

# structure check
cd ..
python scripts/verify_structure.py

# real-stack smoke test: starts a throwaway Hub on a free loopback port with a
# temp vault and exercises Ollama/Whisper/WeasyPrint if installed; never touches
# your real vault
python scripts/smoke_local.py
# optional: python scripts/smoke_local.py --audio ~/voice-memo.m4a
```

CI (`.github/workflows/ci.yml`) runs structure, pytest, and the frontend typecheck +
build on every push. The Playwright browser tests (mocked API) run weekly or on manual
dispatch via `.github/workflows/e2e.yml` — see [docs/TESTING.md](TESTING.md) for how
to run the smoke test and E2E suite locally.

## 7. Guardrails

- **Local inference** — all Ollama calls hit `OLLAMA_BASE_URL` (local) and non-local URLs are refused; `test_no_cloud.py` records every request host during inference and report generation and fails on any non-local host. Exceptions to know about: faster-whisper downloads model weights from Hugging Face on first use (no audio sent; set `WHISPER_LOCAL_FILES_ONLY=true` after), Obsidian Sync/Tailscale coordination, and **research ingest fetches each saved URL once** (bounded 8s/512KB, http/https public hosts only — private/loopback/tailnet targets and redirects to them are refused; the site sees the Hub's IP and the URL). Set `HEALTHVAULT_RESEARCH_FETCH=0` in the backend environment to disable fetching entirely (notes are still saved from URL/title). iOS Dictate/Siri and iCloud fallbacks are Apple-cloud — see `companions/ios_shortcuts.md`.
- **CalDAV (optional, read-only)** — when `CALDAV_URL`, `CALDAV_USERNAME` and `CALDAV_PASSWORD` (an app-specific password) are set in the git-ignored `.env`, Reports → **Import from calendar** sends one read-only CalDAV `REPORT` (HTTP Basic auth over `https://`, or a local address) to that calendar host and updates provider dates with the same strict matcher as ICS import. The password is only sent to that host (same-host redirects only; errors never echo it; request headers are not logged), nothing is written to the calendar, and it is a documented outbound exception to local-only — leave `CALDAV_*` unset to stay offline. **Import ICS file** (`POST /api/calendar/import`) remains the offline fallback. **Export visits (.ics)** (`GET /api/calendar/export/visits.ics`) builds a read-only all-day `.ics` from each provider's `last_visit`/`next_visit` locally — no calendar server is contacted — and downloads it in the browser.
- **Authenticated API** — token required when `HEALTHVAULT_TOKEN` is set; loopback-only otherwise. CORS allows exact configured origins plus loopback/Tailscale-CGNAT patterns, no credentials.
- **Vault out of git** — real vault outside the repo; in-repo skeleton content git-ignored except templates/.gitkeep.
- **Clinical guardrails** — allowlisted terms only (diagnoses dropped + flagged), patient-entered severity, sanitized report narrative, current meds + allergies always rendered.
- **Non-diagnostic** — every report is titled *"Patient-Reported Symptom Summary & Clinical Terminology Reference"* and carries *"not a medical diagnosis"*.
- **Offline exam room** — each report is saved as `.md` and `.pdf` in `06_Reports/`; if WeasyPrint is missing, the Markdown is still written and the API reports a warning.
