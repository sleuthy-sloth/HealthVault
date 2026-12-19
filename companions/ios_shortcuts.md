# Apple Shortcuts recipes — iPhone (capture) & iPad (optional)

These shortcuts POST directly to the Windows Hub over Tailscale, authenticated with the
Hub token. The request itself goes only to your Hub (`tailscale serve` HTTPS URL) — but
read the Dictate/iCloud warnings below: two optional steps *can* send data to Apple.

## Setup (do once)

1. Install **Tailscale** on the iPhone/iPad, sign in to the same tailnet as the Windows Hub, and leave it on.
2. On the Hub: set **`HEALTHVAULT_TOKEN`** in `.env` and keep uvicorn bound to
   `127.0.0.1`. Expose HTTPS on your tailnet with **one** `tailscale serve`
   entry: either **`tailscale serve --bg --https=443 http://127.0.0.1:3000`**
   for the built Next UI (recommended — Next proxies `/api/*` to the Hub, so the
   UI, these shortcuts and the Mac daemon share one URL) or
   **`tailscale serve --bg --https=443 http://127.0.0.1:8000`** for the Hub API
   directly. Use the `https://<your-hub>.<tailnet>.ts.net` URL it prints. Do not
   bind `0.0.0.0` — Tailscale is a network boundary, not authorization; the
   token is. (`tailscale serve` proxies from loopback, which is exactly why the
   token is mandatory.)
3. Replace `{{HUB}}` below with that base URL (no trailing slash), and `{{TOKEN}}` with
   your `HEALTHVAULT_TOKEN` value. Every **Get Contents of URL** action below needs a
   header: tap **Headers** → add `X-HealthVault-Token` = `{{TOKEN}}`. Without it the
   Hub returns 401 and nothing is saved.

> **Cloud warnings.** (1) **Dictate Text / Siri dictation may send your voice to Apple**
> for transcription unless on-device dictation is available and enabled for your
> language/device. The voice shortcut does not need it — Record Audio + Whisper on the
> Hub transcribes locally. Skip Dictate Text, or type the note instead.
> (2) **iCloud Drive fallback = PHI in iCloud.** Saving the offline fallback into
> `iCloud Drive → Obsidian → ...` uploads the raw voice memo/photo to Apple. Prefer a
> vault location that is **On My iPhone** (Obsidian Sync then delivers it E2EE), or
> accept iCloud knowingly. The destinations below say `Obsidian → HealthVault → 00_Inbox`
> — point them at the On My iPhone copy if you have one.
>
> Fallbacks: when the Hub is offline **or returns a non-2xx error** (401 wrong token, 400/503
> processing failure), the voice/photo shortcuts save the raw file into the vault's `00_Inbox/`
> folder so the Hub's watcher processes it next time it is running (and Obsidian Sync delivers it
> to the other devices). That requires the vault to be reachable in the **Files** app.
> If your vault is app-private, use the Files app to move the file manually, or keep the Hub online.
>
> **Checking success honestly:** Shortcuts' **Get Contents of URL** does not expose the raw HTTP
> status code, and an error response still returns a JSON body (`{"detail": ...}`) — so
> "[Contents of URL] has any value" is **not** a success check; it would treat a 401 as saved and
> silently lose the capture. The recipes below instead check for a key that only a 2xx success
> body contains (`id` for voice/photo, `kind` for research) and fall back otherwise. Treat any
> response without that key as a failed upload.
>
> **Quarantined failures:** a file the Hub receives or finds in `00_Inbox/` but cannot process is
> not silently deleted — check `00_Inbox/` and, if present, its `_failed/` quarantine subfolder
> (and `_processed/` for successes). If a capture seems missing, look there before re-recording;
> fix the cause (token, Whisper/model down) and move the file back into `00_Inbox/` to retry.

---

## 1. "HealthVault — Log Symptom (Voice)"

1. New shortcut → name it **HealthVault — Log Symptom (Voice)**.
2. Add **Record Audio** (wait for you to stop; default m4a).
3. (Optional, **cloud warning above**) Add **Dictate Text** for extra context — or use **Ask for Input** (typed) to stay local. Whisper on the Hub transcribes the recording itself either way.
4. Add **Get Contents of URL**:
   - URL: `{{HUB}}/api/ingest/voice`
   - Method: **POST**
   - Headers: `X-HealthVault-Token` = `{{TOKEN}}`
   - Request Body: **Form**
   - Add field `file`: type **File** → choose the **Recorded Audio** variable.
   - Add field `note`: type **Text** → choose the **Dictated Text** / **Provided Input** variable (or leave blank).
   - If your iOS version shows **Show Error**, turn it **off** (so the shortcut can continue to the fallback).
5. Add **Get Dictionary from** → `[Contents of URL]`, then **Get Dictionary Value** → key `id`.
   Add **If** → `[Dictionary Value]` `[has any value]` (only a 2xx success body has `id`; a
   401/400/503 error body does not — see "Checking success honestly" above):
   - **If** true: **Quick Look** `[Contents of URL]` (shows the structured note summary) or **Show Notification**.
   - **Otherwise** (Hub offline or non-2xx): **Save File**:
     - File: **Recorded Audio**
     - Ask Where to Save: **Off**, destination: `Obsidian → HealthVault → 00_Inbox` (On My iPhone copy preferred — see cloud warning)
     - Name: `voice-<Current Date>`.m4a — tap the name field, insert **Current Date** formatted
       `yyyy-MM-dd-HHmmss`, then type `voice-` before it. (You can also use **Format Date** first.)
6. Optional: enable **Use with Siri** ("Hey Siri, log symptom voice") and add to the Home Screen.
7. In Settings → Shortcuts → Advanced, allow untrusted shortcuts if iOS asks.

Result: the Hub transcribes locally with Whisper, structures it, and writes a note to
`01_Symptoms/`, copying the audio to `03_Media/YYYY-MM/`.

---

## 2. "HealthVault — Log Symptom (Photo)"

1. New shortcut → **HealthVault — Log Symptom (Photo)**.
2. Add **Take Photo** (or **Select Photos**; turn off "Select Multiple").
3. Add **Ask for Input**: prompt "Quick note (optional)" — type Text.
4. Add **Get Contents of URL**:
   - URL: `{{HUB}}/api/ingest/photo`
   - Method: **POST**
   - Headers: `X-HealthVault-Token` = `{{TOKEN}}`
   - Request Body: **Form**
   - Field `file`: type **File** → **Photo** variable.
   - Field `note`: type **Text** → **Provided Input** variable.
   - Turn off **Show Error** if available.
5. Add **Get Dictionary from** → `[Contents of URL]`, then **Get Dictionary Value** → key `id`.
   Add **If** → `[Dictionary Value]` `[has any value]` (2xx-only key; error bodies lack it):
   - **If** true: **Quick Look** `[Contents of URL]`.
   - **Otherwise** (Hub offline or non-2xx): **Save File** — File: **Photo**; destination `Obsidian → HealthVault → 00_Inbox` (On My iPhone preferred);
     Name: `photo-<Current Date>.jpg` (format `yyyy-MM-dd-HHmmss`). 
6. Enable **Use with Siri** ("Hey Siri, log symptom photo").

Result: the Hub's vision model writes an objective visual description, the terminology extractor
structures the note, and the photo is copied to `03_Media/YYYY-MM/`.

---

## 3. "HealthVault — Save Medical Research"

1. New shortcut → **HealthVault — Save Medical Research**.
2. Shortcut Details (ⓘ) → enable **Show in Share Sheet**; accept **URLs**, **Safari web pages**, and **Text**.
3. Add **Get Contents of URL**:
   - URL: `{{HUB}}/api/ingest/research`
   - Method: **POST**
   - Headers: `X-HealthVault-Token` = `{{TOKEN}}`
   - Request Body: **JSON**
   - Field `urls` (Array): choose the **Share Sheet Input** (Shortcuts sends the shared URLs as an array).
   - Field `source` (Text): `ios-share-sheet`.
   - If your iOS version shows **Show Error**, turn it **off** (so the shortcut can continue to the fallback).
4. Add **Get Dictionary from** → `[Contents of URL]`, then **Get Dictionary Value** → key `kind`.
   Add **If** → `[Dictionary Value]` `[is]` `research` (a duplicate URL still returns 2xx with
   `kind: research` and an empty `created` list — that counts as saved; error bodies have no `kind`):
   - **If** true: **Show Notification** — "Saved to HealthVault research".
   - **Otherwise** (Hub offline or non-2xx): **Save File** the shared URL/text to
     `Obsidian → HealthVault → 00_Inbox` (On My iPhone preferred) as `research-<Current Date>.txt`
     containing the shared URL, **or** **Open URLs** with an Obsidian `obsidian://new` link to a note in `00_Inbox`:
     - Use **URL Encode** on the shared URL/text, then build:
       `obsidian://new?vault=HealthVault&file=00_Inbox/research-<encoded date>&content=<encoded shared URL>`
     - Add **Open URLs** (`obsidian://new?...`). This creates an inbox note in Obsidian; the Hub saves it as research when you paste it into `/api/ingest/research` or move it to `00_Inbox` (the watcher processes text files automatically).
5. Optional: show it on the Share Sheet only (turn off Home Screen).

Result: the Hub saves a research note in `04_Research/` with the URL and title, and attempts one
bounded fetch of the page (title/description/excerpt stored on the note; `fetch_status:
fetch_failed` if offline/blocked — the note is still saved). The graph auto-rebuilds (debounced)
after ingest; semantic links regenerate when Ollama is reachable.

---

## Notes & troubleshooting

- **Shortcuts cannot reach the Hub / 401**: verify Tailscale is connected, your
  `tailscale serve` HTTPS URL is running on the Hub (either the Next UI on :3000, which
  proxies `/api/*`, or the Hub directly on :8000), and every Get Contents of URL action
  has the `X-HealthVault-Token` header matching `HEALTHVAULT_TOKEN` in the Hub's `.env`.
  A 401 triggers the Files/`00_Inbox` fallback instead of looking like success — if
  captures keep landing in the inbox, the token (or Hub availability) is the first thing
  to check. Also check `00_Inbox/_failed/` (quarantined failures, if present) before
  assuming a capture was lost.
- **http vs https**: always use the `tailscale serve` printed `https://...ts.net` base URL
  in every shortcut above; do not expose the Hub on a LAN/Tailscale IP with `0.0.0.0`.
- **Fallback folder**: `Save File` destinations are chosen once in the shortcut editor and stored as a
  bookmark; they do not sync across devices automatically — set them on each iPhone/iPad.
- **Offline at the appointment**: run **Reports → Generate Update Report** before you leave Wi-Fi; the
  `.md`, `.pdf` and self-contained offline `.html` land in `06_Reports/` and Obsidian Sync
  pushes them to the iPad. Open the `.html` from Files/Obsidian in Exam Room Mode with no
  Hub at all — it needs no network (the web Exam Room view keeps its own cached copy too).
- **No diagnosis**: every generated note and report says "Patient-Reported Symptom Summary & Clinical
  Terminology Reference — not a medical diagnosis." Use it as a memory aid, not as a diagnosis.
