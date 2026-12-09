"""The in-app updater: only a real, safe JARVIS release is installed; anything else changes nothing."""
import io
import zipfile
from pathlib import Path

import pytest

from brain import updater
from brain.updater import UpdateError


def make_tree(root: Path, version: str, marker: str = "old") -> None:
    (root / "brain").mkdir(parents=True, exist_ok=True)
    (root / "ui" / "dist").mkdir(parents=True, exist_ok=True)
    (root / "config").mkdir(exist_ok=True)
    (root / "VERSION").write_text(version)
    (root / "pyproject.toml").write_text('[project]\nname="x"\n')
    (root / "brain" / "server.py").write_text(f"# {marker}\n")
    (root / "ui" / "dist" / "index.html").write_text(f"<html>{marker}</html>")
    (root / "config" / "tiers.yaml").write_text(f"tools: {marker}\n")


def zip_of(files: dict[str, str | bytes], prefix: str = "") -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for name, content in files.items():
            z.writestr(prefix + name, content)
    return b.getvalue()


def release(version: str, marker: str = "new", extra: dict | None = None, prefix: str = "") -> bytes:
    files = {"VERSION": version, "pyproject.toml": '[project]\nname="x"\n', "brain/server.py": f"# {marker}\n",
             "brain/extra.py": "x = 1\n", "ui/dist/index.html": f"<html>{marker}</html>",
             "config/tiers.yaml": f"tools: {marker}\n", **(extra or {})}
    return zip_of(files, prefix)


@pytest.fixture
def app(tmp_path):
    root = tmp_path / "jarvis"
    make_tree(root, "1.0.0")
    (root / ".venv").mkdir()
    (root / ".venv" / "keep.txt").write_text("mine")
    (root / "data").mkdir()
    (root / "data" / "audit.jsonl").write_text("log")
    (root / ".env").write_text("SECRET=1")
    (root / "brain" / "stale_old_file.py").write_text("gone soon")
    return root, tmp_path / "backups"


def test_good_update_installs_and_keeps_user_data(app):
    root, backups = app
    out = updater.apply(release("1.1.0"), root, backups, pip=lambda r: None)
    assert out["from"] == "1.0.0" and out["to"] == "1.1.0"
    assert (root / "VERSION").read_text() == "1.1.0"
    assert "new" in (root / "brain" / "server.py").read_text()
    assert (root / "brain" / "extra.py").exists()
    assert not (root / "brain" / "stale_old_file.py").exists()       # dirs are replaced as a whole
    assert (root / ".venv" / "keep.txt").read_text() == "mine"
    assert (root / "data" / "audit.jsonl").read_text() == "log"
    assert (root / ".env").read_text() == "SECRET=1"
    assert list(backups.glob("jarvis-1.0.0-*.zip"))                  # old version is kept


def test_zip_made_from_a_folder_with_a_prefix_works(app):
    root, backups = app
    updater.apply(release("1.2.0", prefix="jarvis/"), root, backups, pip=lambda r: None)
    assert (root / "VERSION").read_text() == "1.2.0"
    assert not (root / "jarvis").exists()


def test_the_zip_cannot_overwrite_protected_folders(app):
    root, backups = app
    updater.apply(release("1.3.0", extra={".env": "HACK=1", ".venv/keep.txt": "pwned", "data/audit.jsonl": "wiped"}),
                  root, backups, pip=lambda r: None)
    assert (root / ".env").read_text() == "SECRET=1"
    assert (root / ".venv" / "keep.txt").read_text() == "mine"
    assert (root / "data" / "audit.jsonl").read_text() == "log"


@pytest.mark.parametrize("bad", ["../evil.py", "brain/../../evil.py", "/etc/passwd", "C:/Windows/evil.py", "C:\\evil.py"])
def test_path_tricks_are_refused_and_nothing_changes(app, bad):
    root, backups = app
    with pytest.raises(UpdateError, match="unsafe path"):
        updater.apply(release("1.4.0", extra={bad: "x"}), root, backups, pip=lambda r: None)
    assert (root / "VERSION").read_text() == "1.0.0"
    assert not (root.parent / "evil.py").exists()


def test_symlinks_in_the_zip_are_refused(app):
    root, backups = app
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("VERSION", "1.5.0")
        info = zipfile.ZipInfo("brain/link")
        info.external_attr = 0o120777 << 16
        z.writestr(info, "/etc/passwd")
    with pytest.raises(UpdateError, match="link"):
        updater.apply(b.getvalue(), root, backups)


def test_not_a_zip_not_a_release_and_incomplete_release(app):
    root, backups = app
    with pytest.raises(UpdateError, match="not a zip"):
        updater.apply(b"hello", root, backups)
    with pytest.raises(UpdateError, match="no VERSION"):
        updater.apply(zip_of({"readme.txt": "hi"}), root, backups)
    with pytest.raises(UpdateError, match="missing ui/dist/index.html"):
        updater.apply(zip_of({"VERSION": "2.0.0", "pyproject.toml": "x", "brain/server.py": "x"}), root, backups)
    with pytest.raises(UpdateError, match="not valid"):
        updater.apply(release("1.0; rm -rf"), root, backups)
    assert (root / "VERSION").read_text() == "1.0.0"


def test_same_version_is_refused(app):
    root, backups = app
    with pytest.raises(UpdateError, match="already on version 1.0.0"):
        updater.apply(release("1.0.0"), root, backups)


def test_a_failed_install_puts_the_old_version_back(app):
    root, backups = app
    (root / "pyproject.toml").write_text('[project]\nname="x"\ndependencies=[]\n')   # so new deps differ

    def broken_pip(_):
        raise RuntimeError("no internet")
    with pytest.raises(UpdateError, match="put back"):
        updater.apply(release("1.6.0"), root, backups, pip=broken_pip)
    assert (root / "VERSION").read_text() == "1.0.0"
    assert "old" in (root / "brain" / "server.py").read_text()
    assert "old" in (root / "ui" / "dist" / "index.html").read_text()


def test_deps_are_only_installed_when_pyproject_changed(app):
    root, backups = app
    calls = []
    updater.apply(release("1.7.0"), root, backups, pip=lambda r: calls.append(r))
    assert calls == []
    updater.apply(release("1.8.0", extra={"pyproject.toml": '[project]\nname="x"\ndependencies=["a"]\n'}),
                  root, backups, pip=lambda r: calls.append(r))
    assert len(calls) == 1


def test_only_the_five_newest_backups_are_kept(app):
    root, backups = app
    for i in range(1, 8):
        updater.apply(release(f"2.{i}.0"), root, backups, pip=lambda r: None)
        import time; time.sleep(1.05)          # backup names carry a to-the-second timestamp
    assert len(list(backups.glob("jarvis-*.zip"))) == 5


# ---- regressions from the independent code review ----
def test_backup_pruning_sorts_by_time_not_by_name(tmp_path):
    import os
    root = tmp_path / "j"
    make_tree(root, "0.10.0")
    backups = tmp_path / "b"
    backups.mkdir()
    for i in range(5):                                           # five older "0.9.x" backups
        f = backups / f"jarvis-0.9.{i}-2026010{i}-000000.zip"
        f.write_bytes(b"x")
        os.utime(f, (1000 + i, 1000 + i))
    out = updater._backup(root, backups, "0.10.0")
    assert out.exists(), "the backup just made must survive pruning"
    assert len(list(backups.glob("jarvis-*.zip"))) == 5
    assert not (backups / "jarvis-0.9.0-20260100-000000.zip").exists()   # the oldest one went


def test_failed_pip_after_a_double_digit_version_still_rolls_back(app):
    root, backups = app
    (root / "VERSION").write_text("0.9.0")
    backups.mkdir()
    import os
    for i in range(5):
        f = backups / f"jarvis-0.9.{i}-x.zip"
        f.write_bytes(b"x")
        os.utime(f, (1000 + i, 1000 + i))
    def boom(_):
        raise RuntimeError("pip exploded")
    with pytest.raises(UpdateError, match="put back"):
        updater.apply(release("0.10.0", extra={"pyproject.toml": '[project]\nname="y"\n'}), root, backups, pip=boom)
    assert "old" in (root / "brain" / "server.py").read_text() and (root / "VERSION").read_text() == "0.9.0"


def test_restore_failure_is_reported_not_raised_raw(app, monkeypatch):
    root, backups = app
    monkeypatch.setattr(updater, "_restore", lambda *a: (_ for _ in ()).throw(FileNotFoundError("gone")))
    with pytest.raises(UpdateError, match="Your backup is"):
        updater.apply(release("1.1.0", extra={"pyproject.toml": '[project]\nname="y"\n'}), root, backups,
                      pip=lambda r: (_ for _ in ()).throw(RuntimeError("x")))


def test_a_corrupt_member_is_a_clean_error_and_changes_nothing(app):
    root, backups = app
    good = bytearray(release("1.1.0"))
    i = good.find(b"# new")                        # flip stored bytes of a member: CRC check fails on read
    good[i + 2] ^= 0xFF
    with pytest.raises(UpdateError):
        updater.apply(bytes(good), root, backups, pip=lambda r: None)
    assert (root / "VERSION").read_text() == "1.0.0" and "old" in (root / "brain" / "server.py").read_text()


def test_downgrade_is_refused(app):
    root, backups = app
    with pytest.raises(UpdateError, match="older version"):
        updater.apply(release("0.9.0"), root, backups, pip=lambda r: None)
    updater.apply(release("1.0.1"), root, backups, pip=lambda r: None)       # newer is fine
    assert updater._vkey("0.10.0") > updater._vkey("0.9.9")


def test_edited_config_files_survive_an_update_but_missing_ones_are_added(app):
    root, backups = app
    (root / "config" / "apps.yaml").write_text("mine: true")
    updater.apply(release("1.1.0", extra={"config/apps.yaml": "default: 1", "config/owner.yaml": "name: X"}), root, backups, pip=lambda r: None)
    assert (root / "config" / "apps.yaml").read_text() == "mine: true"
    assert (root / "config" / "owner.yaml").read_text() == "name: X"
    assert "new" in (root / "config" / "tiers.yaml").read_text()          # ordinary config is replaced


def test_new_files_inside_brain_named_like_protected_dirs_are_kept(app):
    root, backups = app
    updater.apply(release("1.1.0", extra={"brain/data/table.json": "{}", "brain/target/x.py": "1", "brain/__pycache__/x.pyc": "no"}),
                  root, backups, pip=lambda r: None)
    assert (root / "brain" / "data" / "table.json").exists() and (root / "brain" / "target" / "x.py").exists()
    assert not (root / "brain" / "__pycache__").exists()
    assert (root / "data" / "audit.jsonl").read_text() == "log"            # the real data folder is still untouched


def test_two_updates_cannot_run_at_once(app):
    root, backups = app
    assert updater._LOCK.acquire(blocking=False)
    try:
        with pytest.raises(UpdateError, match="already running"):
            updater.apply(release("1.1.0"), root, backups, pip=lambda r: None)
    finally:
        updater._LOCK.release()
