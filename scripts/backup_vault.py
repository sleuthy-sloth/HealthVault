#!/usr/bin/env python3
"""Back up / list / restore / verify the HealthVault vault as a timestamped tar.gz.

The vault (Markdown notes + media) is the source of truth. The graph DB
and LanceDB vectors under ``_data/`` are derived and can be rebuilt with
``POST /api/graph/rebuild``, so ``--exclude-derived`` skips any ``_data``
directory inside the vault to keep archives small.

Examples (from the repo root):

    python scripts/backup_vault.py backup
    python scripts/backup_vault.py backup --exclude-derived --out-dir ~/backups
    python scripts/backup_vault.py backup --encrypt --password-file ~/.healthvault-backup-pass
    python scripts/backup_vault.py list --out-dir ~/backups
    python scripts/backup_vault.py list --archive ~/backups/healthvault-20261217-120000.tar.gz.enc
    python scripts/backup_vault.py verify --archive ~/backups/healthvault-20261217-120000.tar.gz.enc
    python scripts/backup_vault.py restore --archive ~/backups/healthvault-....tar.gz --dest /tmp/restore-drill

Encryption (--encrypt): writes ``healthvault-<stamp>.tar.gz.enc`` using
AES-256-GCM with a PBKDF2-HMAC-SHA256 derived key (requires the
``cryptography`` package; it is in backend/requirements.txt). The password
comes from ``--password-file`` (first line), the ``HEALTHVAULT_BACKUP_PASSWORD``
environment variable, or an interactive prompt. A wrong password or a
modified archive fails authentication on list/verify/restore. Keep the
password somewhere recoverable and separate from the archives; losing it
means losing the backups. Unencrypted archives are still supported: store
them on an encrypted disk. See docs/BACKUP.md for cadence, retention, the
restore drill, and permanent deletion.
"""
from __future__ import annotations

import argparse
import datetime as dt
import getpass
import os
import sys
import tarfile
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_VAULT = REPO_ROOT / "HealthVault"
DEFAULT_OUT_DIR = REPO_ROOT / "backups"
DERIVED_DIR_NAMES = {"_data"}

ENCRYPTED_SUFFIX = ".tar.gz.enc"
MAGIC = b"HVENC1\n"
SALT_LEN = 16
NONCE_LEN = 12
TAG_LEN = 16
HEADER_LEN = len(MAGIC) + SALT_LEN + NONCE_LEN
PBKDF2_ITERATIONS = 600_000
CHUNK = 1024 * 1024
EXPECTED_FOLDERS = (
    "00_Inbox",
    "01_Symptoms",
    "02_Medications",
    "03_Media",
    "04_Research",
    "05_Providers",
    "06_Reports",
)


def _exclude_derived(tarinfo: tarfile.TarInfo) -> tarfile.TarInfo | None:
    parts = Path(tarinfo.name).parts
    if any(part in DERIVED_DIR_NAMES for part in parts):
        return None
    return tarinfo


def is_encrypted(archive: Path) -> bool:
    return Path(archive).name.endswith(ENCRYPTED_SUFFIX)


# --- optional AES-256-GCM encryption -----------------------------------------
def _crypto():
    try:
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    except ImportError as exc:  # pragma: no cover - depends on environment
        raise SystemExit(
            "Encrypted backups need the 'cryptography' package: pip install cryptography"
        ) from exc
    return hashes, Cipher, algorithms, modes, PBKDF2HMAC


def _derive_key(password: str, salt: bytes) -> bytes:
    hashes, _Cipher, _algorithms, _modes, PBKDF2HMAC = _crypto()
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=PBKDF2_ITERATIONS,
    )
    return kdf.derive(password.encode("utf-8"))


def encrypt_archive(src: Path, dest: Path, password: str) -> None:
    """Encrypt ``src`` to ``dest``: MAGIC + salt + nonce + ciphertext + GCM tag."""
    if not password:
        raise SystemExit("Refusing to encrypt with an empty password.")
    _hashes, Cipher, algorithms, modes, _PBKDF2HMAC = _crypto()
    salt = os.urandom(SALT_LEN)
    nonce = os.urandom(NONCE_LEN)
    key = _derive_key(password, salt)
    encryptor = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
    with src.open("rb") as fin, dest.open("wb") as fout:
        fout.write(MAGIC + salt + nonce)
        while True:
            chunk = fin.read(CHUNK)
            if not chunk:
                break
            fout.write(encryptor.update(chunk))
        fout.write(encryptor.finalize())
        fout.write(encryptor.tag)


def decrypt_archive(src: Path, dest: Path, password: str) -> None:
    """Decrypt ``src`` to ``dest``; raises SystemExit on wrong password/tampering."""
    _hashes, Cipher, algorithms, modes, _PBKDF2HMAC = _crypto()
    from cryptography.exceptions import InvalidTag

    size = src.stat().st_size
    if size < HEADER_LEN + TAG_LEN:
        raise SystemExit(f"Encrypted archive is truncated: {src}")
    with src.open("rb") as fin:
        header = fin.read(HEADER_LEN)
        if header[: len(MAGIC)] != MAGIC:
            raise SystemExit(f"Not a HealthVault encrypted archive: {src}")
        salt = header[len(MAGIC) : len(MAGIC) + SALT_LEN]
        nonce = header[len(MAGIC) + SALT_LEN : HEADER_LEN]
        fin.seek(size - TAG_LEN)
        tag = fin.read(TAG_LEN)
        fin.seek(HEADER_LEN)
        remaining = size - HEADER_LEN - TAG_LEN
        key = _derive_key(password, salt)
        decryptor = Cipher(algorithms.AES(key), modes.GCM(nonce, tag)).decryptor()
        try:
            with dest.open("wb") as fout:
                while remaining > 0:
                    chunk = fin.read(min(CHUNK, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
                    fout.write(decryptor.update(chunk))
                fout.write(decryptor.finalize())
        except InvalidTag as exc:
            dest.unlink(missing_ok=True)
            raise SystemExit(
                f"Wrong password or corrupted encrypted archive: {src}"
            ) from exc


def resolve_password(password_file: Path | None, *, confirm: bool = False) -> str:
    env = os.environ.get("HEALTHVAULT_BACKUP_PASSWORD", "")
    if env:
        return env
    if password_file is not None:
        path = Path(password_file).expanduser()
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError as exc:
            raise SystemExit(f"Could not read password file {path}: {exc}") from exc
        value = lines[0].strip() if lines else ""
        if not value:
            raise SystemExit(f"Password file is empty: {path}")
        return value
    if sys.stdin.isatty():
        first = getpass.getpass("Backup password: ")
        if not first:
            raise SystemExit("Empty password; refusing to continue.")
        if confirm and getpass.getpass("Confirm password: ") != first:
            raise SystemExit("Passwords did not match.")
        return first
    raise SystemExit(
        "No backup password provided. Set HEALTHVAULT_BACKUP_PASSWORD, pass "
        "--password-file, or run interactively."
    )


@contextmanager
def _plain_archive(archive: Path, password: str | None) -> Iterator[Path]:
    """Yield a readable .tar.gz path: the archive itself, or a temp decryption."""
    archive = Path(archive).expanduser().resolve()
    if not archive.is_file():
        raise SystemExit(f"Archive not found: {archive}")
    if not is_encrypted(archive):
        yield archive
        return
    if password is None:
        raise SystemExit(
            "This archive is encrypted: provide --password-file, set "
            "HEALTHVAULT_BACKUP_PASSWORD, or run interactively."
        )
    fd, name = tempfile.mkstemp(prefix="healthvault-decrypt-", suffix=".tar.gz")
    os.close(fd)
    tmp = Path(name)
    try:
        decrypt_archive(archive, tmp, password)
        yield tmp
    finally:
        tmp.unlink(missing_ok=True)


# --- backup / list / restore / verify ---------------------------------------
def _write_tar(vault: Path, archive: Path, exclude_derived: bool) -> None:
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(
            vault,
            arcname=vault.name,
            filter=_exclude_derived if exclude_derived else None,
        )


def backup(
    vault: Path,
    out_dir: Path,
    *,
    exclude_derived: bool = False,
    encrypt: bool = False,
    password: str | None = None,
) -> Path:
    vault = vault.expanduser().resolve()
    if not vault.is_dir():
        raise SystemExit(f"Vault not found: {vault}")
    out_dir = out_dir.expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    ext = ENCRYPTED_SUFFIX if encrypt else ".tar.gz"
    archive = out_dir / f"healthvault-{stamp}{ext}"
    # Never overwrite an existing archive (same-second rerun).
    counter = 2
    while archive.exists():
        archive = out_dir / f"healthvault-{stamp}-{counter}{ext}"
        counter += 1

    if encrypt:
        if not password:
            raise SystemExit("Encryption requested but no password was provided.")
        fd, name = tempfile.mkstemp(prefix="healthvault-plain-", suffix=".tar.gz")
        os.close(fd)
        plain = Path(name)
        try:
            _write_tar(vault, plain, exclude_derived)
            encrypt_archive(plain, archive, password)
        except BaseException:
            archive.unlink(missing_ok=True)
            raise
        finally:
            plain.unlink(missing_ok=True)
    else:
        try:
            _write_tar(vault, archive, exclude_derived)
        except BaseException:
            archive.unlink(missing_ok=True)
            raise
    return archive


def list_archives(out_dir: Path) -> list[Path]:
    out_dir = out_dir.expanduser()
    if not out_dir.is_dir():
        return []
    archives = list(out_dir.glob("healthvault-*.tar.gz")) + list(
        out_dir.glob(f"healthvault-*{ENCRYPTED_SUFFIX}")
    )
    return sorted(set(archives))


def list_contents(archive: Path, *, password: str | None = None) -> list[str]:
    with _plain_archive(Path(archive), password) as plain:
        with tarfile.open(plain, "r:gz") as tar:
            return tar.getnames()


def restore(
    archive: Path,
    dest: Path,
    *,
    force: bool = False,
    password: str | None = None,
) -> Path:
    archive_path = Path(archive).expanduser().resolve()
    if not archive_path.is_file():
        raise SystemExit(f"Archive not found: {archive_path}")
    dest = dest.expanduser().resolve()
    if dest.exists() and any(dest.iterdir()) and not force:
        raise SystemExit(
            f"Destination {dest} is not empty; pass --force to extract over it "
            "(existing files with the same names will be overwritten)."
        )
    with _plain_archive(archive_path, password) as plain:
        dest.mkdir(parents=True, exist_ok=True)
        with tarfile.open(plain, "r:gz") as tar:
            # filter="data" rejects absolute paths, ../ traversal, and
            # dangerous links/permissions in a crafted archive.
            tar.extractall(dest, filter="data")
    return dest


def verify(archive: Path, *, password: str | None = None) -> dict:
    """Restore-drill check in a temp dir: archive readable, one vault folder,
    expected folders present. Never touches the live vault."""
    archive_path = Path(archive).expanduser().resolve()
    if not archive_path.is_file():
        raise SystemExit(f"Archive not found: {archive_path}")
    with _plain_archive(archive_path, password) as plain:
        with tempfile.TemporaryDirectory(prefix="healthvault-verify-") as tmpdir:
            dest = Path(tmpdir)
            try:
                with tarfile.open(plain, "r:gz") as tar:
                    members = tar.getmembers()
                    tar.extractall(dest, filter="data")
            except (tarfile.TarError, OSError) as exc:
                raise SystemExit(f"Archive could not be read: {exc}") from exc

            top = [p for p in dest.iterdir() if p.is_dir()]
            if len(top) != 1:
                raise SystemExit(
                    "Archive does not contain exactly one top-level vault folder"
                )
            vault_dir = top[0]
            missing = [name for name in EXPECTED_FOLDERS if not (vault_dir / name).is_dir()]
            media_dir = vault_dir / "03_Media"
            media_files = (
                [p for p in media_dir.rglob("*") if p.is_file()]
                if media_dir.is_dir()
                else []
            )
            return {
                "archive": str(archive_path),
                "encrypted": is_encrypted(archive_path),
                "vault_folder": vault_dir.name,
                "files": sum(1 for m in members if m.isfile()),
                "markdown_files": len(list(vault_dir.rglob("*.md"))),
                "media_files": len(media_files),
                "missing_folders": missing,
                "ok": not missing,
            }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    password_help = (
        "File whose first line is the backup password (default: "
        "HEALTHVAULT_BACKUP_PASSWORD env var, or an interactive prompt)."
    )

    p_backup = sub.add_parser("backup", help="Create a timestamped tar.gz of the vault")
    p_backup.add_argument("--vault", type=Path, default=DEFAULT_VAULT)
    p_backup.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    p_backup.add_argument(
        "--exclude-derived",
        action="store_true",
        help="Exclude _data/ (derived graph/vector stores; rebuildable)",
    )
    p_backup.add_argument(
        "--encrypt",
        action="store_true",
        help="Encrypt the archive (AES-256-GCM) as healthvault-<stamp>.tar.gz.enc",
    )
    p_backup.add_argument("--password-file", type=Path, default=None, help=password_help)

    p_list = sub.add_parser("list", help="List archives, or one archive's contents")
    p_list.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    p_list.add_argument("--archive", type=Path, default=None)
    p_list.add_argument("--password-file", type=Path, default=None, help=password_help)

    p_restore = sub.add_parser("restore", help="Extract an archive to a destination")
    p_restore.add_argument("--archive", type=Path, required=True)
    p_restore.add_argument("--dest", type=Path, required=True)
    p_restore.add_argument("--force", action="store_true")
    p_restore.add_argument("--password-file", type=Path, default=None, help=password_help)

    p_verify = sub.add_parser(
        "verify", help="Restore drill in a temp dir: check the archive is readable and complete"
    )
    p_verify.add_argument("--archive", type=Path, required=True)
    p_verify.add_argument("--password-file", type=Path, default=None, help=password_help)

    args = parser.parse_args(argv)
    if args.command == "backup":
        password = None
        if args.encrypt:
            password = resolve_password(args.password_file, confirm=True)
        archive = backup(
            args.vault,
            args.out_dir,
            exclude_derived=args.exclude_derived,
            encrypt=args.encrypt,
            password=password,
        )
        print(
            f"Backup written: {archive} ({archive.stat().st_size} bytes, "
            f"{'encrypted' if args.encrypt else 'NOT encrypted'})"
        )
        if args.encrypt:
            print("Keep the password somewhere recoverable and separate from the archives.")
    elif args.command == "list":
        if args.archive is not None:
            archive_arg = args.archive.expanduser()
            password = (
                resolve_password(args.password_file)
                if is_encrypted(archive_arg)
                else None
            )
            for name in list_contents(archive_arg, password=password):
                print(name)
        else:
            archives = list_archives(args.out_dir)
            if not archives:
                print(f"No healthvault-* archives in {args.out_dir}")
            for archive in archives:
                print(f"{archive}  {archive.stat().st_size} bytes")
    elif args.command == "restore":
        password = (
            resolve_password(args.password_file)
            if is_encrypted(args.archive)
            else None
        )
        dest = restore(args.archive, args.dest, force=args.force, password=password)
        print(f"Restored {args.archive} -> {dest}")
        print("Next: point VAULT_PATH at the restored vault and POST /api/graph/rebuild")
    elif args.command == "verify":
        password = (
            resolve_password(args.password_file)
            if is_encrypted(args.archive)
            else None
        )
        report = verify(args.archive, password=password)
        print(
            f"Archive: {report['archive']} "
            f"({'encrypted' if report['encrypted'] else 'unencrypted'})"
        )
        print(
            f"Vault folder: {report['vault_folder']} — "
            f"{report['markdown_files']} Markdown, {report['media_files']} media files"
        )
        if report["missing_folders"]:
            print("Missing folders: " + ", ".join(report["missing_folders"]))
            return 1
        print("Verify OK (archive readable, one vault folder, expected folders present)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
