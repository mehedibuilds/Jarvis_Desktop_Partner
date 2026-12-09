"""The Windows layer cannot run here, but its logic can: ctypes' WinDLL is replaced by a recorder."""
import ctypes

import pytest

from mcp_servers.pc_control import os_layer


class Fn:
    def __init__(self, name, log, result=1):
        self.name, self.log, self.result = name, log, result
        self.argtypes, self.restype = None, None

    def __call__(self, *args):
        self.log.append((self.name, args))
        return self.result(*args) if callable(self.result) else self.result


class Dll:
    def __init__(self, log, results):
        self._log, self._results = log, results

    def __getattr__(self, name):
        fn = Fn(name, self._log, self._results.get(name, 1))
        setattr(self, name, fn)
        return fn


@pytest.fixture
def win(monkeypatch):
    log = []
    titles = {11: "Notes - Notepad", 12: ""}

    def enum(cb, _):
        for h in titles:
            cb(h, 0)
        return 1

    def text(h, buf, n):
        buf.value = titles[h]
        return len(titles[h])

    results = {"EnumWindows": enum, "GetWindowTextLengthW": lambda h: len(titles[h]),
               "GetWindowTextW": text, "IsIconic": lambda h: 0}
    monkeypatch.setattr(ctypes, "WinDLL", lambda *a, **k: Dll(log, results), raising=False)
    monkeypatch.setattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE, raising=False)
    w = os_layer.WindowsPlatform()
    return w, log


def test_every_call_has_a_declared_signature(win):
    w, _ = win
    for name in ("LockWorkStation", "keybd_event", "EnumWindows", "ShowWindow", "SetForegroundWindow", "IsIconic"):
        assert getattr(w.user32, name).argtypes is not None


def test_windows_lists_only_titled_windows(win):
    w, _ = win
    assert [(x.handle, x.title) for x in w.windows()] == [(11, "Notes - Notepad")]


def test_focus_does_not_un_maximise_a_window(win):
    w, log = win
    assert w.focus(11)
    assert ("ShowWindow", (11, 5)) in log


def test_volume_key_codes_fit_one_byte(win):
    w, log = win
    w.press_key("volume_up", 2)
    downs = [a for n, a in log if n == "keybd_event" and a[2] == 0]
    assert downs == [(0xAF, 0, 0, 0)] * 2
