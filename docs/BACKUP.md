# Backup, restore, and permanent deletion

## What is the source of truth?

The **vault** (`HealthVault/` by default: Markdown notes in
`00_Inbox`…`06_Reports`, media in `03_Media`, system files in `_system`)
is the only irreplaceable data. Everything else is derived and
rebuildable from the vault:

| Store | Location (default) | Rebuild |
|---|---|---|
| Knowledge graph (SQLite) | `_data/graph.db` | `POST /api/graph/rebuild` |
| Vectors (LanceDB) | `_data/lancedb/` | same rebuild (needs Ollama for embeddings) |
| Processed-hash ledger | `HealthVault/_system/.processed_hashes.json` | in the vault; backed up with it |

Back up the vault. Derived stores only need backing up if you want to
avoid one rebuild after a restore.

## Making a backup

```bash
# From the repo root. Writes backups/healthvault-YYYYMMDD-HHMMSS.tar.gz
python scripts/backup_vault.py backup

# Smaller archive without derived _data/ (rebuild after restore):
python scripts/backup_vault.py backup --exclude-derived --out-dir ~/backups

# Encrypted (recommended): writes healthvault-<stamp>.tar.gz.enc
# (AES-256-GCM + PBKDF2-SHA256; needs the `cryptography` package from
# backend/requirements.txt)
python scripts/backup_vault.py backup --exclude-derived --encrypt \
  --password-file ~/.healthvault-backup-pass
```

Equivalent plain-tar commands, if you prefer:

```bash
tar -czf "healthvault-$(date +%Y%m%d-%H%M%S).tar.gz" HealthVault
tar -tzf healthvault-YYYYMMDD-HHMMSS.tar.gz | head   # list contents
```

**Unencrypted by default.** Plain `.tar.gz` archives contain your full health
notes — store them only on an encrypted disk / encrypted backup service, never
in a public or synced-unencrypted folder. With `--encrypt` the archive is
AES-256-GCM encrypted (`.tar.gz.enc`); the password comes from
`--password-file` (first line), the `HEALTHVAULT_BACKUP_PASSWORD` environment
variable, or an interactive prompt. A wrong password or a modified archive fails
authentication on `list` / `verify` / `restore`. **Keep the password somewhere
recoverable and separate from the backups** — losing it means losing the backups.

## Cadence and retention (suggested)

- **Daily** automatic backup (cron / Task Scheduler / launchd) to a
  second disk or encrypted backup target, `--exclude-derived` is fine.
- Keep **7 daily + 4 weekly + 6 monthly** archives; delete older ones.
  Example pruning of dailies older than 30 days (check the path first!):

  ```bash
  find ~/backups -name 'healthvault-*.tar.gz' -mtime +30 -print
  # rerun with -delete once the list looks right
  ```

- At least one copy should leave the Hub machine (encrypted external
  drive or encrypted cloud backup), or a disk failure takes both.

## Scheduling automatic backups

**Windows (Hub):** register a daily user-level Task Scheduler job (no admin
rights needed). The script does not install anything by itself — you run it once:

```powershell
# Password file: first line is the backup password. Keep it OFF the backup disk.
.\scripts\backup_task.ps1 -PasswordFile "$env:USERPROFILE\.healthvault-backup-pass" `
  -OutDir "D:\HealthVaultBackups" -ExcludeDerived
# remove the task again with:
.\scripts\backup_task.ps1 -Unregister
```

**macOS (launchd):** copy `companions/launchd/com.healthvault.backup.plist` and
replace the `__PLACEHOLDERS__` (`__REPO_ROOT__`, `__PYTHON_BIN__`, `__BACKUP_DIR__`,
`__PASSWORD_FILE__`, `__HOME__`), then:

```bash
cp companions/launchd/com.healthvault.backup.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.healthvault.backup.plist
launchctl list | grep healthvault.backup
```

Both run `backup --exclude-derived --encrypt --password-file ...` daily at 02:00
local time. Keep the password file separate from the backup destination.
`scripts/backup_vault.py backup --encrypt` also works in cron (`cron` on the Hub
under WSL2 is an option). After changing anything, run a backup by hand and
`verify` the result (below).

## Verify / restore drill (do this once before you need it, then quarterly)

1. List archives and pick one:

   ```bash
   python scripts/backup_vault.py list --out-dir ~/backups
   python scripts/backup_vault.py list --archive ~/backups/healthvault-YYYYMMDD-HHMMSS.tar.gz
   ```

   Then verify the archive without touching the live vault (extracts to a temp
   dir; decrypts if needed; checks it is readable, has one top-level vault
   folder, and has the expected numbered folders; non-zero exit on failure):

   ```bash
   python scripts/backup_vault.py verify \
     --archive ~/backups/healthvault-YYYYMMDD-HHMMSS.tar.gz.enc \
     --password-file ~/.healthvault-backup-pass
   ```

2. Restore into a scratch folder (never straight over the live vault):

   ```bash
   python scripts/backup_vault.py restore \
     --archive ~/backups/healthvault-YYYYMMDD-HHMMSS.tar.gz \
     --dest /tmp/healthvault-restore-drill
   ```

   Add `--password-file ~/.healthvault-backup-pass` when restoring a
   `.tar.gz.enc` archive.

3. Verify: spot-check that recent notes exist under
   `/tmp/healthvault-restore-drill/HealthVault/01_Symptoms/` and media
   under `03_Media/`, and that a note opens as readable Markdown.
4. For a real restore: stop the Hub, move the damaged vault aside
   (don't delete it yet), copy the restored `HealthVault/` into place
   (or point `VAULT_PATH` at it), start the Hub, then rebuild the
   derived stores:

   ```bash
   curl -X POST http://127.0.0.1:8000/api/graph/rebuild \
     -H 'Content-Type: application/json' -d '{}'
   # add -H "X-HealthVault-Token: <token>" if HEALTHVAULT_TOKEN is set
   ```

5. Confirm the graph repopulates (`GET /api/graph`) before deleting the
   damaged vault copy.

Restore refuses to extract over a non-empty destination unless you pass
`--force`, and extraction rejects absolute/`../` paths in the archive.

## Permanently deleting a note (delete propagation)

Derived stores forget on rebuild; backups forget only when purged.
Full procedure:

1. **Delete the source**: remove the note file from the vault (and any
   media file under `03_Media/` that only it referenced, plus any copy
   in `00_Inbox/_processed/` or `00_Inbox/_failed/`).
2. **Rebuild derived stores**:

   ```bash
   curl -X POST http://127.0.0.1:8000/api/graph/rebuild \
     -H 'Content-Type: application/json' -d '{}'
   ```

   Rebuild has replace semantics: graph nodes/edges for notes that no
   longer exist are deleted, and vectors for deleted symptom/research
   notes are pruned (and the vector table is replaced with exactly the
   current note set when embeddings run). The response reports
   `removed_nodes` and `vectors_pruned`. This works even if Ollama is
   down — graph deletion and vector pruning do not need the LLM.
   (For a targeted cleanup without a rebuild, code can call
   `graph_store.delete_node(conn, id)` + `VectorStore.delete([id])`.)
3. **Verify**: `GET /api/graph` no longer lists the note, and searching
   the vault for a distinctive phrase from it returns nothing.
4. **Purge backups**: every archive made before the deletion still
   contains the note. Either delete those archives, or accept that the
   note survives in backups until retention pruning removes them, and
   record the date they will age out. There is no way to scrub one note
   out of an existing tar.gz — replace the archive set with a fresh
   backup taken after the deletion if you need it gone now.
5. Also check generated reports in `06_Reports/` (Markdown + PDF) —
   a report generated while the note existed may quote it; delete or
   regenerate those too.
