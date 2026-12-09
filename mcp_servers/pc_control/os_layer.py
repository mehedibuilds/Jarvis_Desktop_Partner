"""Thin OS layer. WindowsPlatform does the real work with ctypes and
built-in commands (no extra packages). DryRunPlatform records what would
happen, so everything can be tested on Linux or with JARVIS_DRY_RUN=1."""
from __future__ import annotations

import os
import subprocess
import sys
import time
from dataclasses import dataclass, field


@dataclass
class Window:
    handle: int
    title: str


# Virtual-key codes for media and volume keys.
VK = {
    "mute": 0xAD, "volume_down": 0xAE, "volume_up": 0xAF,
    "next": 0xB0, "previous": 0xB1, "stop": 0xB2, "play_pause": 0xB3,
}


class Platform:
    dry_run = False

    def lock(self) -> None: ...
    def sleep(self) -> None: ...
    def shutdown(self, delay: int, restart: bool) -> None: ...
    def cancel_shutdown(self) -> bool: ...
    def press_key(self, key: str, times: int = 1) -> None: ...
    def windows(self) -> list[Window]: ...
    def focus(self, handle: int) -> bool: ...
    def launch(self, cmd: str) -> None: ...


class WindowsPlatform(Platform):
    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        self.ctypes, self.wintypes = ctypes, wintypes
        self.user32 = u = ctypes.WinDLL("user32", use_last_error=True)
        self.powrprof = ctypes.WinDLL("powrprof")
        # Declared signatures: without them ctypes passes every number as a 32-bit int, which can
        # mangle a 64-bit window handle and makes failures silent.
        self.enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        for name, args, res in (
            ("LockWorkStation", [], wintypes.BOOL),
            ("keybd_event", [ctypes.c_ubyte, ctypes.c_ubyte, wintypes.DWORD, ctypes.c_size_t], None),
            ("IsWindowVisible", [wintypes.HWND], wintypes.BOOL),
            ("IsIconic", [wintypes.HWND], wintypes.BOOL),
            ("GetWindowTextLengthW", [wintypes.HWND], ctypes.c_int),
            ("GetWindowTextW", [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int], ctypes.c_int),
            ("EnumWindows", [self.enum_proc, wintypes.LPARAM], wintypes.BOOL),
            ("ShowWindow", [wintypes.HWND, ctypes.c_int], wintypes.BOOL),
            ("SetForegroundWindow", [wintypes.HWND], wintypes.BOOL),
        ):
            fn = getattr(u, name)
            fn.argtypes, fn.restype = args, res
        self.powrprof.SetSuspendState.argtypes = [wintypes.BOOLEAN, wintypes.BOOLEAN, wintypes.BOOLEAN]
        self.powrprof.SetSuspendState.restype = wintypes.BOOLEAN

    def lock(self) -> None:
        if not self.user32.LockWorkStation():
            raise OSError("LockWorkStation failed")

    def sleep(self) -> None:
        # Sleeps, or hibernates if hibernation is enabled (powercfg /h off to prevent).
        self.powrprof.SetSuspendState(False, False, False)

    def shutdown(self, delay: int, restart: bool) -> None:
        flag = "/r" if restart else "/s"
        subprocess.run(["shutdown", flag, "/t", str(delay)], check=True,
                       creationflags=subprocess.CREATE_NO_WINDOW)

    def cancel_shutdown(self) -> bool:
        r = subprocess.run(["shutdown", "/a"], creationflags=subprocess.CREATE_NO_WINDOW)
        return r.returncode == 0

    def press_key(self, key: str, times: int = 1) -> None:
        vk = VK[key]
        for _ in range(times):
            self.user32.keybd_event(vk, 0, 0, 0)
            self.user32.keybd_event(vk, 0, 2, 0)  # KEYEVENTF_KEYUP
            time.sleep(0.01)

    def windows(self) -> list[Window]:
        ctypes, user32 = self.ctypes, self.user32
        found: list[Window] = []

        def callback(hwnd, _lparam):
            if user32.IsWindowVisible(hwnd):
                n = user32.GetWindowTextLengthW(hwnd)
                if n:
                    buf = ctypes.create_unicode_buffer(n + 1)
                    user32.GetWindowTextW(hwnd, buf, n + 1)
                    found.append(Window(int(hwnd or 0), buf.value))
            return True

        cb = self.enum_proc(callback)          # keep a reference while Windows calls it
        user32.EnumWindows(cb, 0)
        return found

    def focus(self, handle: int) -> bool:
        # SW_RESTORE only for a minimised window: on a maximised one it would shrink it to normal size
        self.user32.ShowWindow(handle, 9 if self.user32.IsIconic(handle) else 5)   # 5 = SW_SHOW
        # Windows refuses focus changes from background processes unless a
        # key event just happened; tapping Alt satisfies that rule.
        self.user32.keybd_event(0x12, 0, 0, 0)
        self.user32.keybd_event(0x12, 0, 2, 0)
        return bool(self.user32.SetForegroundWindow(handle))

    def launch(self, cmd: str) -> None:
        subprocess.Popen(["cmd", "/c", "start", "", cmd],
                         creationflags=subprocess.CREATE_NO_WINDOW)


@dataclass
class DryRunPlatform(Platform):
    dry_run = True
    fake_windows: list[Window] = field(default_factory=list)
    log: list[str] = field(default_factory=list)
    launch_opens: dict[str, str] = field(default_factory=dict)  # cmd -> window title it "opens"

    def lock(self) -> None: self.log.append("lock")
    def sleep(self) -> None: self.log.append("sleep")
    def shutdown(self, delay: int, restart: bool) -> None:
        self.log.append(f"{'restart' if restart else 'shutdown'} in {delay}s")
    def cancel_shutdown(self) -> bool:
        self.log.append("cancel shutdown"); return True
    def press_key(self, key: str, times: int = 1) -> None:
        self.log.append(f"key {key} x{times}")
    def windows(self) -> list[Window]: return list(self.fake_windows)
    def focus(self, handle: int) -> bool:
        self.log.append(f"focus {handle}"); return any(w.handle == handle for w in self.fake_windows)
    def launch(self, cmd: str) -> None:
        self.log.append(f"launch {cmd}")
        if cmd in self.launch_opens:
            self.fake_windows.append(Window(1000 + len(self.fake_windows), self.launch_opens[cmd]))


def detect() -> Platform:
    if os.getenv("JARVIS_DRY_RUN", "0") == "1" or sys.platform != "win32":
        return DryRunPlatform()
    return WindowsPlatform()
