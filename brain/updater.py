"""Update JARVIS from a zip you pick in Settings.

The zip is a release of this same project. Before anything is written it is checked (no path tricks,
sane size, really a JARVIS release); the current code is backed up first; if installing the new
dependencies fails, the backup is put back. Your keys (Windows Credential Manager), settings, audit
log, `.venv`, `data` and `.env` are never touched.
"""
from __future__ import annotations

import io
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
import zlib
from collections.abc import Callable
from pathlib import Path, PurePosixPath

from brain import version as ver

MAX_ZIP = 60 * 2**20             # 60 MB compressed
MAX_UNPACKED = 250 * 2**20       # zip-bomb guard
MAX_FILES = 6000
MARKERS = ("VERSION", "pyproject.toml", "brain/server.py", "ui/dist/index.html")
# never taken from a zip, never deleted
PROTECTED_TOP = {".venv", "venv", "data", ".env", "node_modules", ".git", "target"}       # only at the top of the project
PROTECTED_ANYWHERE = {"__pycache__", ".git", "node_modules"}
PROTECTED_PREFIX = ("ui/src-tauri/target",)
# files you may have edited: an update fills them in when missing but never overwrites them
USER_FILES = {"config/apps.yaml", "config/owner.yaml"}
_LOCK = threading.Lock()
# replaced as a whole (old files that no longer exist go away, stale .pyc go away)
REPLACE_DIRS = ("brain", "mcp_servers", "ui/dist")
BACKUP_PATHS = ("brain", "mcp_servers", "config", "scripts", "ui/dist", "pyproject.toml", "VERSION")


class UpdateError(ValueError):
    """Safe to show to the user."""


def _vkey(v: str) -> tuple:
    return tuple(int(p) if p.isdigit() else 0 for p in v.replace("-", ".").split("."))


def inspect(data: bytes) -> tuple[zipfile.ZipFile, str, str]:
    """Validate the zip. Returns (zip, prefix inside the zip, version)."""
    if len(data) > MAX_ZIP:
        raise UpdateError("that file is too big to be a JARVIS update")
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise UpdateError("that is not a zip file") from None
    infos = zf.infolist()
    if len(infos) > MAX_FILES or sum(i.file_size for i in infos) > MAX_UNPACKED:
        raise UpdateError("that zip is too large to be a JARVIS update")
    names = []
    for i in infos:
        p = PurePosixPath(i.filename.replace("\\", "/"))
        if p.is_absolute() or ".." in p.parts or any(":" in part for part in p.parts):
            raise UpdateError("the zip has an unsafe path, so it was not installed")
        if (i.external_attr >> 16) & 0o170000 == 0o120000:
            raise UpdateError("the zip has a link inside, so it was not installed")
        names.append(p.as_posix())
    # an update zipped as a folder ("jarvis/...") works too: find where VERSION sits
    cands = [n for n in names if n == "VERSION" or n.endswith("/VERSION")]
    if not cands:
        raise UpdateError("this is not a JARVIS release (no VERSION file)")
    top = min(cands, key=lambda n: n.count("/"))
    prefix = top[: -len("VERSION")]
    for m in MARKERS:
        if prefix + m not in names:
            raise UpdateError(f"this is not a complete JARVIS release (missing {m})")
    try:
        new = zf.read(prefix + "VERSION").decode("utf-8", "replace").strip()
    except (zipfile.BadZipFile, zlib.error, RuntimeError, EOFError):
        raise UpdateError("the zip is damaged") from None
    if not new or len(new) > 20 or not new.replace(".", "").replace("-", "").isalnum():
        raise UpdateError("the VERSION file in the zip is not valid")
    return zf, prefix, new


def _backup(root: Path, backups: Path, old: str) -> Path:
    backups.mkdir(parents=True, exist_ok=True)
    out = backups / f"jarvis-{old}-{time.strftime('%Y%m%d-%H%M%S')}.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in BACKUP_PATHS:
            src = root / rel
            if src.is_file():
                z.write(src, rel)
            elif src.is_dir():
                for f in src.rglob("*"):
                    if f.is_file() and "__pycache__" not in f.parts:
                        z.write(f, f.relative_to(root).as_posix())
    # keep the 5 newest backups (by time: "0.10.0" sorts before "0.9.0" by name), and never the one just made
    others = sorted((b for b in backups.glob("jarvis-*.zip") if b != out), key=lambda b: b.stat().st_mtime, reverse=True)
    for old_zip in others[4:]:
        old_zip.unlink(missing_ok=True)
    return out


def _restore(root: Path, backup: Path) -> None:
    with zipfile.ZipFile(backup) as z:
        for rel in REPLACE_DIRS:
            shutil.rmtree(root / rel, ignore_errors=True)
        z.extractall(root)


def _protected(rel: str) -> bool:
    rel = rel.casefold()                      # NTFS ignores case: ".ENV" is ".env"
    parts = PurePosixPath(rel).parts
    return (not parts or parts[0] in PROTECTED_TOP or any(p in PROTECTED_ANYWHERE for p in parts)
            or any(rel == p or rel.startswith(p + "/") for p in PROTECTED_PREFIX))


def apply(data: bytes, root: Path = ver.ROOT, backups: Path | None = None,
          pip: Callable[[Path], None] | None = None) -> dict:
    """Install the update zip over `root`. Raises UpdateError (nothing changed, or rolled back)."""
    if not _LOCK.acquire(blocking=False):
        raise UpdateError("another update is already running")
    try:
        return _apply(data, root, backups, pip)
    finally:
        _LOCK.release()


def _apply(data: bytes, root: Path, backups: Path | None, pip: Callable[[Path], None] | None) -> dict:
    backups = backups or (Path.home() / ".jarvis" / "backups")
    zf, prefix, new = inspect(data)
    old = ver.current(root)
    if new == old:
        raise UpdateError(f"already on version {old}")
    if _vkey(new) < _vkey(old):
        raise UpdateError(f"that is an older version ({new}) than the one you have ({old}); older versions are kept in {backups}")
    old_deps = (root / "pyproject.toml").read_bytes() if (root / "pyproject.toml").exists() else b""
    backup = _backup(root, backups, old)

    stage = Path(tempfile.mkdtemp(prefix="jarvis-update-"))
    try:
        for i in zf.infolist():
            if i.is_dir():
                continue
            rel = PurePosixPath(i.filename.replace("\\", "/")).as_posix()
            if not rel.startswith(prefix):
                continue
            rel = rel[len(prefix):]
            if _protected(rel):
                continue
            target = stage / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                target.write_bytes(zf.read(i))
            except (zipfile.BadZipFile, zlib.error, RuntimeError, EOFError) as e:
                raise UpdateError(f"the zip is damaged ({type(e).__name__}); nothing was changed") from None
        try:
            for rel in REPLACE_DIRS:
                if (stage / rel).is_dir():
                    shutil.rmtree(root / rel, ignore_errors=True)
            for f in stage.rglob("*"):
                if f.is_file():
                    dest = root / f.relative_to(stage)
                    if f.relative_to(stage).as_posix() in USER_FILES and dest.exists():
                        continue                         # your edited copy stays
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(f, dest)
            new_deps = (root / "pyproject.toml").read_bytes()
            if new_deps != old_deps:
                (pip or _pip_install)(root)
        except Exception as e:
            try:
                _restore(root, backup)
            except Exception as e2:
                raise UpdateError(f"the update failed ({type(e).__name__}) and putting the old version back also failed "
                                  f"({type(e2).__name__}). Your backup is {backup}; unzip it over the JARVIS folder.") from None
            raise UpdateError(f"the update failed and your old version was put back ({type(e).__name__}: {e})") from None
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    return {"from": old, "to": new, "backup": backup.name}


def _pip_install(root: Path) -> None:
    r = subprocess.run([sys.executable, "-m", "pip", "install", "-e", str(root), "--quiet", "--disable-pip-version-check"],
                       capture_output=True, text=True, timeout=900)
    if r.returncode != 0:
        raise RuntimeError("pip could not install the new requirements: " + (r.stderr or r.stdout).strip()[-300:])
