# Apple Shortcuts recipes — iPhone (capture) & iPad (optional)

These shortcuts POST directly to the Windows Hub over Tailscale. They never send health data to a
cloud service — the request goes only to your Hub's Tailscale IP (or `tailscale serve` HTTPS URL).

## Setup (do once)

1. Install **Tailscale** on the iPhone/iPad, sign in to the same tailnet as the Windows Hub, and leave it on.
2. On the Hub, make sure port 8000 is reachable from the tailnet. Easiest and most reliable for
   Shortcuts: run **`tailscale serve 8000`** on Windows and use the HTTPS URL it prints
   (`https://<your-hub>.<tailnet>.ts.net`). Otherwise use `http://100.x.y.z:8000` (your Hub's
   Tailscale IP, from `tailscale ip -4`) with `uvicorn app.main:app --host 0.0.0.0 --port 8000` and
   the firewall rule limited to `100.64.0.0/10` (see `docs/SETUP.md`).
3. In Safari, open `https://<your-hub>.../api/health` (or the http URL) once to confirm the Hub is
   reachable from the phone. If `http://` is blocked by an app, use the `tailscale serve` HTTPS URL.
4. Replace `{{HUB}}` below with that base URL (no trailing slash).

> Fallbacks: when the Hub is offline, the voice/photo shortcuts save the raw file into the vault's
> `00_Inbox/` folder so the Hub's watcher processes it next time it is running (and Obsidian Sync
> delivers it to the other devices). That requires the vault to be reachable in the **Files** app
> (in Obsidian: Settings → Vault → "Store in iCloud", or keep the vault in iCloud Drive / On My iPhone
> → Obsidian). If your vault is app-private, use the Files app to move the file manually, or keep the
> Hub online.

---

## 1. "HealthVault — Log Symptom (Voice)"

1. New shortcut → name it **HealthVault — Log Symptom (Voice)**.
2. Add **Record Audio** (wait for you to stop; default m4a).
3. (Optional) Add **Dictate Text** → "Dictate Text" (for extra context; stop on silence).
4. Add **Get Contents of URL**:
   - URL: `{{HUB}}/api/ingest/voice`
   - Method: **POST**
   - Request Body: **Form**
   - Add field `file`: type **File** → choose the **Recorded Audio** variable.
   - Add field `note`: type **Text** → choose the **Dictated Text** variable (or leave blank).
   - If your iOS version shows **Show Error**, turn it **off** (so the shortcut can continue to the fallback).
5. Add **If** → `[Contents of URL]` `[has any value]`:
   - **If** true: **Quick Look** `[Contents of URL]` (shows the structured note summary) or **Show Notification**.
   - **Otherwise**: **Save File**:
     - File: **Recorded Audio**
     - Ask Where to Save: **Off**, destination: `iCloud Drive → Obsidian → HealthVault → 00_Inbox`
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
   - Request Body: **Form**
   - Field `file`: type **File** → **Photo** variable.
   - Field `note`: type **Text** → **Provided Input** variable.
   - Turn off **Show Error** if available.
5. Add **If** → `[Contents of URL]` `[has any value]`:
   - **If** true: **Quick Look** `[Contents of URL]`.
   - **Otherwise**: **Save File** — File: **Photo**; destination `iCloud Drive → Obsidian → HealthVault → 00_Inbox`;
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
   - Request Body: **JSON**
   - Field `urls` (Array): choose the **Share Sheet Input** (Shortcuts sends the shared URLs as an array).
   - Field `source` (Text): `ios-share-sheet`.
4. Add **If** → `[Contents of URL]` `[has any value]`:
   - **If** true: **Show Notification** — "Saved to HealthVault research".
   - **Otherwise** (Hub offline): **Open URLs** with an Obsidian `obsidian://new` link to a note in `00_Inbox`:
     - Use **URL Encode** on the shared URL/text, then build:
       `obsidian://new?vault=HealthVault&file=00_Inbox/research-<encoded date>&content=<encoded shared URL>`
     - Add **Open URLs** (`obsidian://new?...`). This creates an inbox note in Obsidian; the Hub saves it as research when you paste it into `/api/ingest/research` or move it to `00_Inbox` (the watcher processes text files automatically).
5. Optional: show it on the Share Sheet only (turn off Home Screen).

Result: the Hub saves a research note in `04_Research/` with the URL and title; after
**Rebuild graph** it is linked semantically to related symptoms.

---

## Notes & troubleshooting

- **Shortcuts cannot reach the Hub**: open the Hub URL in Safari on the phone first; verify Tailscale is
  connected and the Hub is listening on a non-loopback interface (or use `tailscale serve 8000`).
- **http vs https**: if your network blocks plain HTTP for Shortcuts, use `tailscale serve 8000` and use
  the printed `https://...ts.net` base URL in every shortcut above.
- **Fallback folder**: `Save File` destinations are chosen once in the shortcut editor and stored as a
  bookmark; they do not sync across devices automatically — set them on each iPhone/iPad.
- **Offline at the appointment**: run **Reports → Generate Update Report** before you leave Wi-Fi; the
  `.md` and `.pdf` land in `06_Reports/` and Obsidian Sync pushes them to the iPad for Exam Room Mode.
- **No diagnosis**: every generated note and report says "Patient-Reported Symptom Summary & Clinical
  Terminology Reference — not a medical diagnosis." Use it as a memory aid, not as a diagnosis.
