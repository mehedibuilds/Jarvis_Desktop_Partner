"""The launcher: finds Edge/Chrome, builds an app-window command, and keeps the version in one place."""
from pathlib import Path

from brain import app, version


def test_window_command_is_an_app_window_with_its_own_profile():
    cmd = app.window_command("C:/Edge/msedge.exe", "http://127.0.0.1:8765/#t=abc")
    assert cmd[0] == "C:/Edge/msedge.exe"
    assert "--app=http://127.0.0.1:8765/#t=abc" in cmd
    assert any(c.startswith("--user-data-dir=") and c.endswith("window") for c in cmd)


def test_find_browser_prefers_edge_then_chrome(tmp_path, monkeypatch):
    edge = tmp_path / "Microsoft" / "Edge" / "Application"
    chrome = tmp_path / "Google" / "Chrome" / "Application"
    chrome.mkdir(parents=True)
    (chrome / "chrome.exe").write_text("")
    monkeypatch.setenv("ProgramFiles", str(tmp_path))
    monkeypatch.delenv("ProgramFiles(x86)", raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    assert app.find_browser().endswith("chrome.exe")
    edge.mkdir(parents=True)
    (edge / "msedge.exe").write_text("")
    assert app.find_browser().endswith("msedge.exe")


def test_version_file_matches_every_place_that_states_it():
    root = version.ROOT
    v = version.current()
    assert v and v != "0.0.0"
    assert f'version = "{v}"' in (root / "pyproject.toml").read_text()
    assert f'"version": "{v}"' in (root / "ui" / "package.json").read_text()
    assert f'"version": "{v}"' in (root / "ui" / "src-tauri" / "tauri.conf.json").read_text()


def test_missing_version_file_is_not_a_crash(tmp_path):
    assert version.current(tmp_path) == "0.0.0"
    (tmp_path / "VERSION").write_text("1.2.3\n")
    assert version.current(Path(tmp_path)) == "1.2.3"


def test_autostart_shortcut_script_quotes_paths(tmp_path):
    from pathlib import Path

    from brain import app
    ps = app.shortcut_script(Path("C:/Users/O'Neil/s/JARVIS.lnk"), Path("C:/j/JARVIS.cmd"), Path("C:/j/a.ico"), Path("C:/j"))
    assert "O''Neil" in ps and "TargetPath='C:/j/JARVIS.cmd'" in ps and "WindowStyle=7" in ps


def test_autostart_off_removes_the_shortcut(tmp_path, monkeypatch):
    from brain import app
    monkeypatch.setenv("APPDATA", str(tmp_path))
    link = app.startup_dir() / "JARVIS.lnk"
    link.parent.mkdir(parents=True)
    link.write_text("x")
    assert "no longer" in app.set_autostart(False) and not link.exists()
    assert "no longer" in app.set_autostart(False)          # already off: still fine


def test_autostart_can_start_live(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(app, "startup_dir", lambda: tmp_path)
    monkeypatch.setattr(app.os, "name", "nt")

    def fake_run(cmd, **kw):
        calls.append(cmd[-1])
        (tmp_path / "JARVIS.lnk").write_text("x")
        return type("R", (), {"returncode": 0, "stderr": ""})()
    monkeypatch.setattr(app.subprocess, "run", fake_run)
    assert "real PC control" in app.set_autostart(True, live=True) and "JARVIS-live.cmd" in calls[-1]
    assert "dry-run" in app.set_autostart(True) and "JARVIS-live.cmd" not in calls[-1]


def test_launcher_spots_the_wrong_brain():
    root = str(app.ROOT)
    assert app.wrong_brain({"ok": True, "version": "0.8.0"}, live=True) == "an older JARVIS"
    assert "C:" in app.wrong_brain({"root": "C:/old/V9", "dry_run": False}, live=True)
    assert app.wrong_brain({"root": root, "dry_run": True}, live=True) == "JARVIS in dry-run mode"
    assert app.wrong_brain({"root": root, "dry_run": False}, live=False) == "JARVIS (live)"
    assert app.wrong_brain({"root": root, "dry_run": False}, live=True) == ""


def test_quit_needs_the_token(tmp_path):
    from tests.test_server import TOKEN, client, make_app
    quit_calls = []
    a, _ = make_app(tmp_path, hello={"dry_run": True}, on_quit=lambda: quit_calls.append(1))
    with client(a) as c:
        h = c.get("/health").json()
        assert h["dry_run"] is True and h["root"] == str(app.ROOT)
        assert c.post("/quit").status_code == 403
        assert c.post("/quit", headers={"x-jarvis-token": "wrong"}).status_code == 403
        assert c.post("/quit", headers={"x-jarvis-token": TOKEN}).json() == {"ok": True}
        import time
        time.sleep(0.5)
    assert quit_calls == [1]
