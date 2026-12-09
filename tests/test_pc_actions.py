import pytest

from mcp_servers.pc_control import actions as actions_mod
from mcp_servers.pc_control.actions import PcActions
from mcp_servers.pc_control.os_layer import DryRunPlatform, Window


@pytest.fixture
def pc(tmp_path, monkeypatch):
    monkeypatch.setattr(actions_mod, "STATE", tmp_path / "pending.json")
    os_ = DryRunPlatform(launch_opens={"code": "Welcome - Visual Studio Code"})
    return PcActions(os_)


def test_shutdown_blocks_on_unsaved_window(pc):
    pc.os.fake_windows = [Window(1, "*notes.txt - Notepad"), Window(2, "Inbox - Chrome")]
    r = pc.shutdown_pc(30)
    assert not r["ok"] and r["blocked"] == "unsaved_work"
    assert r["windows"] == ["*notes.txt - Notepad"]
    assert not any("shutdown" in line for line in pc.os.log)


def test_shutdown_schedules_and_cancel_clears(pc):
    r = pc.shutdown_pc(5)
    assert r["ok"] and r["delay_seconds"] == 10          # clamped to the 10 s minimum
    assert actions_mod.STATE.exists()
    assert pc.cancel_shutdown()["ok"] and not actions_mod.STATE.exists()


def test_force_skips_unsaved_check(pc):
    pc.os.fake_windows = [Window(1, "report.docx ● Word")]
    assert pc.shutdown_pc(30, force=True)["ok"]


def test_set_volume_goes_to_zero_then_up(pc):
    pc.set_volume(40)
    assert pc.os.log == ["key volume_down x50", "key volume_up x20"]


def test_open_app_by_alias_is_verified(pc):
    r = pc.open_app("vs code")
    assert r["ok"] and r["verified"] and "Visual Studio Code" in r["window"]


def test_open_app_refuses_unlisted(pc):
    r = pc.open_app("regedit")
    assert not r["ok"] and "vscode" in r["allowed"]


def test_media_key_rejects_unknown(pc):
    assert not pc.media_key("rewind")["ok"]
