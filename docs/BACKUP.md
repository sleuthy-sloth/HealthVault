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
```

Equivalent plain-tar commands, if you prefer:

```bash
tar -czf "healthvault-$(date +%Y%m%d-%H%M%S).tar.gz" HealthVault
tar -tzf healthvault-YYYYMMDD-HHMMSS.tar.gz | head   # list contents
```

**Archives are not encrypted.** They contain your full health notes.
Store them only on an encrypted disk / encrypted backup service, never
in a public or synced-unencrypted folder.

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

## Restore drill (do this once before you need it, then quarterly)

1. List archives and pick one:

   ```bash
   python scripts/backup_vault.py list --out-dir ~/backups
   python scripts/backup_vault.py list --archive ~/backups/healthvault-YYYYMMDD-HHMMSS.tar.gz
   ```

2. Restore into a scratch folder (never straight over the live vault):

   ```bash
   python scripts/backup_vault.py restore \
     --archive ~/backups/healthvault-YYYYMMDD-HHMMSS.tar.gz \
     --dest /tmp/healthvault-restore-drill
   ```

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
