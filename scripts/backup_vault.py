#!/usr/bin/env python3
"""Back up / list / restore the HealthVault vault as a timestamped tar.gz.

The vault (Markdown notes + media) is the source of truth. The graph DB
and LanceDB vectors under ``_data/`` are derived and can be rebuilt with
``POST /api/graph/rebuild``, so ``--exclude-derived`` skips any ``_data``
directory inside the vault to keep archives small.

Examples (from the repo root):

    python scripts/backup_vault.py backup
    python scripts/backup_vault.py backup --exclude-derived --out-dir ~/backups
    python scripts/backup_vault.py list --out-dir ~/backups
    python scripts/backup_vault.py list --archive ~/backups/healthvault-20261217-120000.tar.gz
    python scripts/backup_vault.py restore --archive ~/backups/healthvault-....tar.gz --dest /tmp/restore-drill

Archives are NOT encrypted: store them on an encrypted disk / encrypted
backup target. See docs/BACKUP.md for cadence, retention, the restore
drill, and how to permanently delete a note (including purging backups).
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
import tarfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_VAULT = REPO_ROOT / "HealthVault"
DEFAULT_OUT_DIR = REPO_ROOT / "backups"
DERIVED_DIR_NAMES = {"_data"}


def _exclude_derived(tarinfo: tarfile.TarInfo) -> tarfile.TarInfo | None:
    parts = Path(tarinfo.name).parts
    if any(part in DERIVED_DIR_NAMES for part in parts):
        return None
    return tarinfo


def backup(vault: Path, out_dir: Path, *, exclude_derived: bool = False) -> Path:
    vault = vault.expanduser().resolve()
    if not vault.is_dir():
        raise SystemExit(f"Vault not found: {vault}")
    out_dir = out_dir.expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    archive = out_dir / f"healthvault-{stamp}.tar.gz"
    # Never overwrite an existing archive (same-second rerun).
    counter = 2
    while archive.exists():
        archive = out_dir / f"healthvault-{stamp}-{counter}.tar.gz"
        counter += 1
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(
            vault,
            arcname=vault.name,
            filter=_exclude_derived if exclude_derived else None,
        )
    return archive


def list_archives(out_dir: Path) -> list[Path]:
    out_dir = out_dir.expanduser()
    if not out_dir.is_dir():
        return []
    return sorted(out_dir.glob("healthvault-*.tar.gz"))


def list_contents(archive: Path) -> list[str]:
    with tarfile.open(archive.expanduser(), "r:gz") as tar:
        return tar.getnames()


def restore(archive: Path, dest: Path, *, force: bool = False) -> Path:
    archive = archive.expanduser().resolve()
    if not archive.is_file():
        raise SystemExit(f"Archive not found: {archive}")
    dest = dest.expanduser().resolve()
    if dest.exists() and any(dest.iterdir()) and not force:
        raise SystemExit(
            f"Destination {dest} is not empty; pass --force to extract over it "
            "(existing files with the same names will be overwritten)."
        )
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "r:gz") as tar:
        # filter="data" rejects absolute paths, ../ traversal, and
        # dangerous links/permissions in a crafted archive.
        tar.extractall(dest, filter="data")
    return dest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    p_backup = sub.add_parser("backup", help="Create a timestamped tar.gz of the vault")
    p_backup.add_argument("--vault", type=Path, default=DEFAULT_VAULT)
    p_backup.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    p_backup.add_argument(
        "--exclude-derived",
        action="store_true",
        help="Exclude _data/ (derived graph/vector stores; rebuildable)",
    )

    p_list = sub.add_parser("list", help="List archives, or one archive's contents")
    p_list.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    p_list.add_argument("--archive", type=Path, default=None)

    p_restore = sub.add_parser("restore", help="Extract an archive to a destination")
    p_restore.add_argument("--archive", type=Path, required=True)
    p_restore.add_argument("--dest", type=Path, required=True)
    p_restore.add_argument("--force", action="store_true")

    args = parser.parse_args(argv)
    if args.command == "backup":
        archive = backup(args.vault, args.out_dir, exclude_derived=args.exclude_derived)
        print(f"Backup written: {archive} ({archive.stat().st_size} bytes)")
    elif args.command == "list":
        if args.archive is not None:
            for name in list_contents(args.archive):
                print(name)
        else:
            archives = list_archives(args.out_dir)
            if not archives:
                print(f"No healthvault-*.tar.gz archives in {args.out_dir}")
            for archive in archives:
                print(f"{archive}  {archive.stat().st_size} bytes")
    elif args.command == "restore":
        dest = restore(args.archive, args.dest, force=args.force)
        print(f"Restored {args.archive} -> {dest}")
        print("Next: point VAULT_PATH at the restored vault and POST /api/graph/rebuild")
    return 0


if __name__ == "__main__":
    sys.exit(main())
