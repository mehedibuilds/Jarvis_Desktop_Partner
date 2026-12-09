"""Things that only break after `pip install .` on another machine."""
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_every_python_package_is_listed_for_install():
    listed = set(tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["setuptools"]["packages"])
    found = {
        ".".join(p.parent.relative_to(ROOT).parts)
        for top in ("brain", "mcp_servers")
        for p in (ROOT / top).rglob("__init__.py")
    }
    assert found <= listed, f"missing from pyproject packages: {sorted(found - listed)}"


def test_audit_log_lives_in_the_repo_not_in_the_launch_folder(tmp_path, monkeypatch):
    from brain.policy.audit import DEFAULT_PATH
    monkeypatch.chdir(tmp_path)
    assert DEFAULT_PATH.is_absolute() and DEFAULT_PATH.parts[-2:] == ("data", "audit.jsonl")


def test_windows_scripts_use_crlf_line_endings():
    """cmd.exe can misread labels and goto in files with Unix line endings."""
    root = Path(__file__).resolve().parents[1]
    for f in root.glob("*.cmd"):
        raw = f.read_bytes()
        assert b"\n" not in raw.replace(b"\r\n", b""), f.name
