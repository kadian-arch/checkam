"""Copies of everything CheckAm keeps, made every day, locked, and opened again at once to prove they work.

  what     the case database, the archive of old checks, the analyst memory, the campaign graph and the key that signs answers
  locked   AES-256-GCM with a key made from CHECKAM_SECRET: a stolen copy is unreadable, and one changed byte makes it refuse to open
  proven   right after writing, the copy is read back, opened, and the database inside is checked by SQLite itself. A copy that does not
           pass is thrown away and the administrator is told
  kept     14 days beside the database, and in a cloud store as well when one is set (storage.py). A deleted check is therefore gone from
           the copies within 14 days

The disk of the server is one place: download a copy from Administration now and then, or set a cloud store. CHECKAM_SECRET must be kept
in a password manager, because without it no copy can be opened."""
import io
import json
import os
import re
import sqlite3
import tempfile
import threading
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from . import config, store

MARK = b"CHECKAM-BACKUP-1\n"
NAME = re.compile(r"checkam-\d{8}-\d{4}\.backup")
KEEP, EVERY_HOURS, MOST = 14, 20, 400_000_000
_lock = threading.Lock()


def folder() -> Path:
    return config.DB_PATH.parent / "backups"


def _cipher(salt: bytes, secret: str = "") -> AESGCM:
    return AESGCM(HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=b"checkam backup").derive((secret or config.SECRET).encode()))


def lock(data: bytes, secret: str = "") -> bytes:
    salt, nonce = os.urandom(16), os.urandom(12)
    return MARK + salt + nonce + _cipher(salt, secret).encrypt(nonce, data, MARK)


def unlock(blob: bytes, secret: str = "") -> bytes:
    if not blob.startswith(MARK):
        raise ValueError("not a CheckAm backup")
    at = len(MARK)
    try:
        return _cipher(blob[at:at + 16], secret).decrypt(blob[at + 16:at + 28], blob[at + 28:], MARK)
    except InvalidTag:
        raise ValueError("wrong CHECKAM_SECRET, or the file was changed") from None


def pack() -> bytes:
    """Everything in one zip. The database is copied by SQLite's own backup call, so it is whole even while the service writes."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z, tempfile.TemporaryDirectory() as tmp:
        if not config.DATABASE_URL and config.DB_PATH.exists():
            snap = Path(tmp) / "checkam.db"
            src, dst = sqlite3.connect(config.DB_PATH), sqlite3.connect(snap)
            try:
                src.backup(dst)
            finally:
                src.close()
                dst.close()
            z.write(snap, "checkam.db")
        for where, label in ((config.ARCHIVE_DIR, "archive"), (config.DATA_DIR / "hmem", "hmem")):
            for f in (where.rglob("*") if where.exists() else ()):
                if f.is_file():
                    z.write(f, f"{label}/{f.relative_to(where).as_posix()}")
        for name in ("signing_key", "world.json"):
            if (config.DATA_DIR / name).exists():
                z.write(config.DATA_DIR / name, name)
    return out.getvalue()


def prove(blob: bytes, secret: str = "") -> dict:
    """Open a copy and look inside: {"files", "checks"}. Raises ValueError when it would not bring the data back."""
    with zipfile.ZipFile(io.BytesIO(unlock(blob, secret))) as z:
        bad = z.testzip()
        if bad:
            raise ValueError(f"{bad} is damaged")
        names, checks = z.namelist(), None
        if "checkam.db" in names:
            with tempfile.TemporaryDirectory() as tmp:
                c = sqlite3.connect(z.extract("checkam.db", tmp))
                try:
                    if c.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                        raise ValueError("the database inside is damaged")
                    checks = c.execute("SELECT count(*) FROM checks").fetchone()[0]
                except sqlite3.DatabaseError as e:
                    raise ValueError(f"the database inside does not open: {e}") from None
                finally:
                    c.close()
    return {"files": len(names), "checks": checks}


def copies() -> list[dict]:
    return [{"name": f.name, "bytes": f.stat().st_size} for f in sorted(folder().glob("checkam-*.backup"), reverse=True)] if folder().exists() else []


def last() -> dict | None:
    raw = store.get_setting("last_backup")
    return json.loads(raw) if raw else None


def make(where: Path | None = None, keep: int = KEEP) -> dict:
    """Write one copy, prove it, drop the oldest."""
    where = where or folder()
    with _lock:
        where.mkdir(parents=True, exist_ok=True)
        path = where / f"checkam-{datetime.now(timezone.utc):%Y%m%d-%H%M}.backup"
        half = path.with_suffix(".part")
        try:
            half.write_bytes(lock(pack()))
            found = prove(half.read_bytes())
        except Exception:
            half.unlink(missing_ok=True)
            raise
        half.replace(path)
        for old in sorted(where.glob("checkam-*.backup"))[:-keep]:
            old.unlink()
        out = {"at": store.now(), "name": path.name, "bytes": path.stat().st_size, **found, "cloud": ""}
        from . import storage
        cloud = storage.cloud_store()
        if cloud:
            cloud.put_file(f"backups/{path.name}", path)
            for old in cloud.list("backups/checkam-")[:-keep]:
                cloud.delete(old)
            out["cloud"] = cloud.where
        store.set_setting("last_backup", json.dumps(out))
        return out


def due() -> bool:
    was = last()
    return not was or not copies() or (datetime.now(timezone.utc) - datetime.fromisoformat(was["at"])).total_seconds() > EVERY_HOURS * 3600


def daily() -> dict | None:
    """Called by the service once a day. A failure is said to the administrator, never raised."""
    if not due() or (config.DB_PATH.exists() and config.DB_PATH.stat().st_size > MOST):
        return None
    try:
        return make()
    except Exception as e:
        store.notify("admin", f"The daily backup failed: {type(e).__name__}. The service itself is fine. Try again from Administration.", "")
        return None
