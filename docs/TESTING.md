# Testing

Three layers, each for a different kind of confidence:

| Layer | What it runs | When | Command |
| --- | --- | --- | --- |
| pytest (default CI) | Backend logic, API, guardrails, backup/encrypt, constructed vaults; Ollama/Whisper/LanceDB/WeasyPrint mocked or skipped | Every push / PR (`.github/workflows/ci.yml`) | `cd backend && pytest` |
| Real-stack smoke | A throwaway Hub on a free loopback port with the **real** Ollama/Whisper/LanceDB/WeasyPrint paths that are installed; temp vault only | Manual, when you want to verify the actual Hub | `python scripts/smoke_local.py` |
| Playwright E2E | The built frontend against a mocked API: capture, report generation, Exam Room scripts drawer, offline cache fallback | Manual or weekly (`.github/workflows/e2e.yml`) | see below |

## 1. pytest (what CI runs)

```bash
cd backend
pytest
```

Covers vault I/O, terminology allowlist/fallback, upload caps + magic-byte sniffing,
quarantine, deterministic ingest links, graph rebuild (explicit/temporal/semantic,
replace/prune), calendar RRULE/TZID, optional read-only CalDAV sync with app-password
Basic auth, strict matching, redirect/error handling and the ICS fallback (`test_caldav.py`),
read-only all-day `.ics` visit export and round-trip through the import matcher
(`test_ics_export.py`), report generation (Markdown, offline HTML, PDF when
WeasyPrint is present, linked-photo embedding with caps/toggle in `test_report_images.py`),
local vault search with highlighted snippets and node-id linkage (`test_search.py`),
local timeline ranges, severity points, medication markers and node-id linkage
(`test_timeline.py`), emergency wallet card fields/contact parsing/warnings/auth
(`test_wallet_card.py`), token + session-cookie auth, zero-cloud transport guard, Notion
migration, the Mac browser daemon, and backup/restore/encryption.

What CI does **not** exercise: real Ollama models, faster-whisper audio, the LanceDB
binary, WeasyPrint PDF rendering, and a real browser.

## 2. Real-stack smoke test (opt-in)

Starts `uvicorn app.main:app` with a **temporary** vault and a random token on a free
loopback port, then checks:

- `/api/health` is reachable and reports `local_only: true`;
- a request without the token is rejected (401/403);
- text ingest writes a symptom note with clinical terms (LLM via local Ollama if it is
  reachable at `OLLAMA_BASE_URL`, otherwise the deterministic fallback — the script says
  which one ran);
- photo ingest accepts a generated valid PNG, sniffs it, copies it to `03_Media/`, and
  describes it (vision model if Ollama is up, fallback otherwise);
- optional voice ingest (`--audio`) exercises faster-whisper;
- graph rebuild succeeds;
- a provider report is generated with Markdown, the self-contained offline HTML (CSP meta,
  `<details>` scripts drawer, no `<script>`), and a PDF if WeasyPrint is installed.

```bash
# from the repo root, using a Python that has backend/requirements*.txt installed
python scripts/smoke_local.py
python scripts/smoke_local.py --audio ~/voice-memo.m4a
python scripts/smoke_local.py --keep        # keep the temp vault + Hub log to inspect
```

It never touches your real vault, never fetches research URLs, and stops its Hub
subprocess when finished. Exit code is 0 only if no check failed (as in the script); `SKIP`
lines mean an optional component (Ollama, faster-whisper, WeasyPrint, or `--audio`) was
not available.

## 3. Playwright E2E (mocked API, mocked Hub)

The tests intercept every `/api` call with `page.route`, so no Hub is needed. They verify
the UI flows and the same-origin wiring:

- **Capture** — posts to `/api/ingest/text` on the page's own origin (no token
  header and no token in localStorage; auth is the session cookie flow), and
  shows the structured result.
- **Sign-in** — shows the expired-session state, exchanges the token via
  `POST /api/auth/session` (asserting the token is not put in localStorage), shows
  the signed-in state + expiry, and clears it with sign out.
- **Reports** — lists providers, generates a report (asserting the linked-photo embedding
  toggle defaults on and sends `embed_images` false when switched off), shows the offline
  HTML copy and embedded-photo count, and links to Exam Room Mode.
- **Calendar import** — the Reports page's “Import from calendar” button posts to
  `/api/calendar/caldav/import`; the ICS file fallback sends the selected file's text to
  `/api/calendar/import`; “Export visits (.ics)” downloads `healthvault-visits.ics` and
  shows the exported visit-date count.
- **Exam Room** — renders the report, opens/closes (Esc) the Advocacy & Charting Scripts
  dialog, shows the "Open offline HTML" button.
- **Reading controls** — the A−/A/A+ scale shows the active percentage, caps at 90%/150%,
  resets to 100%, and scales the report article and scripts drawer; the high-contrast
  toggle switches the article to black-on-white and exposes `aria-pressed`; both persist
  in localStorage across reload.
- **Search** — the header search box navigates to `/search?q=`, mocks
  `GET /api/search`, checks the highlighted `<mark>` snippet and result link, then
  opens the result in the Mind Map node drawer (`/?node=...`).
- **Timeline** — mocks `GET /api/timeline`, checks the 3/6/12-month chips, chart markers
  and labeled points, expandable snippet, the 3-month empty state, the 12-month error
  state with retry, and opening an entry in the Mind Map node drawer.
- **Emergency wallet card** — mocks `GET /api/card`, checks medications, allergies,
  emergency contacts, provider phones and warnings, the medical-cross card layout, the
  Obsidian edit links, the print stub and the print-media two-column layout.
- **Offline cache** — after one successful load, reloading with the API unreachable shows
  the cached report and the offline banner.
- **Passcode-locked cache** — enables the passcode from the cache settings drawer, asserts
  stored reports are AES-GCM ciphertext (not plaintext Markdown), reloads to see the locked
  prompt and Hub fallback while online, then offline with a wrong and correct passcode,
  and finally clears cached reports and removes the passcode.

`@playwright/test` is intentionally not in `package.json` (so `tsc` and the default CI job
stay light and `package-lock.json` stays in sync); install it without saving:

```bash
cd frontend
npm ci
npm install --no-save --package-lock=false @playwright/test@1.49.1
npx playwright install chromium
npm run build
npx playwright test
```

The e2e files live in `frontend/e2e/` and are excluded from `frontend/tsconfig.json`.
The workflow `.github/workflows/e2e.yml` runs the same steps weekly (`schedule`) and on
manual dispatch, and is the right place to watch if Playwright updates break selectors.

## What still needs a human or real device

- **Real Ollama quality** (does the local model produce sensible terms/vision descriptions)
  — run the smoke script on the Windows Hub with Ollama running.
- **iOS Shortcuts, Tailscale Serve, Obsidian Sync** on the iPhone/iPad — follow
  `companions/ios_shortcuts.md` and `docs/SETUP.md`; verify on the device.
- **PDF layout** on the iPad — open a generated PDF and the offline HTML from
  `06_Reports/` in Files/Obsidian.
