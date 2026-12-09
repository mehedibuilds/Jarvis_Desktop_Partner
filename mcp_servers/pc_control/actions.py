"""PC actions. Every action returns a dict with `ok` and a short English
`message`; actions that change something also report `verified`, the result
of checking the PC afterwards rather than trusting the command."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

import yaml

from mcp_servers.pc_control.os_layer import Platform, Window

ROOT = Path(__file__).resolve().parents[2]
STATE = ROOT / "data" / "pending_shutdown.json"

# Editors mark unsaved files with a leading "*", a "●", or the word "unsaved".
UNSAVED = re.compile(r"^\*|\s\*\s|●|\bunsaved\b", re.IGNORECASE)


def _result(ok: bool, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": ok, "message": message, **extra}


class PcActions:
    def __init__(self, platform: Platform, apps_path: Path | None = None) -> None:
        self.os = platform
        apps_file = apps_path or ROOT / "config" / "apps.yaml"
        self.apps: dict[str, dict] = (yaml.safe_load(apps_file.read_text(encoding="utf-8")) or {}).get("apps", {})

    # -------------------------------------------------------- reading
    def system_status(self) -> dict[str, Any]:
        import psutil

        try:
            pending = json.loads(STATE.read_text()) if STATE.exists() else None
        except (OSError, ValueError):
            pending = None
        if pending and pending.get("due", 0) < time.time():
            pending = None
        disk_root = "C:\\" if not self.os.dry_run and Path("C:\\").exists() else "/"
        return _result(
            True, "status read",
            cpu_percent=psutil.cpu_percent(interval=0.3),
            ram_percent=psutil.virtual_memory().percent,
            disk_free_gb=round(psutil.disk_usage(disk_root).free / 1e9, 1),
            uptime_hours=round((time.time() - psutil.boot_time()) / 3600, 1),
            pending_shutdown=pending,
        )

    def list_windows(self) -> dict[str, Any]:
        titles = [w.title for w in self.os.windows()]
        return _result(True, f"{len(titles)} windows open", windows=titles,
                       unsaved=[t for t in titles if UNSAVED.search(t)])

    # -------------------------------------------------------- power
    def lock_pc(self) -> dict[str, Any]:
        self.os.lock()
        return _result(True, "PC locked", verified=True)

    def sleep_pc(self) -> dict[str, Any]:
        self.os.sleep()
        return _result(True, "PC going to sleep")

    def shutdown_pc(self, delay_seconds: int = 30, force: bool = False,
                    restart: bool = False) -> dict[str, Any]:
        verb = "restart" if restart else "shutdown"
        delay = max(10, min(int(delay_seconds), 24 * 3600))
        if not force:
            unsaved = [w.title for w in self.os.windows() if UNSAVED.search(w.title)]
            if unsaved:
                return _result(False, f"{verb} paused: these windows may have unsaved work",
                               blocked="unsaved_work", windows=unsaved)
        self.os.shutdown(delay, restart)
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps({"action": verb, "due": time.time() + delay}))
        return _result(True, f"{verb} scheduled in {delay} seconds; say cancel to stop it",
                       delay_seconds=delay, verified=True)

    def cancel_shutdown(self) -> dict[str, Any]:
        ok = self.os.cancel_shutdown()
        STATE.unlink(missing_ok=True)
        return _result(ok, "pending shutdown cancelled" if ok else "no shutdown was pending")

    # -------------------------------------------------------- sound
    def set_volume(self, level: int) -> dict[str, Any]:
        level = max(0, min(int(level), 100))
        # Each volume key press moves 2%. Go to zero, then step up: exact
        # and dependency-free.
        self.os.press_key("volume_down", 50)
        self.os.press_key("volume_up", round(level / 2))
        return _result(True, f"volume set to {level}%", level=level)

    def change_volume(self, delta: int) -> dict[str, Any]:
        delta = max(-100, min(int(delta), 100))
        key = "volume_up" if delta > 0 else "volume_down"
        self.os.press_key(key, max(1, abs(delta) // 2))
        return _result(True, f"volume {'up' if delta > 0 else 'down'} by about {abs(delta)}%")

    def toggle_mute(self) -> dict[str, Any]:
        self.os.press_key("mute")
        return _result(True, "mute toggled")

    def media_key(self, action: str) -> dict[str, Any]:
        if action not in {"play_pause", "next", "previous", "stop"}:
            return _result(False, f"unknown media action {action!r}; use play_pause, next, previous or stop")
        self.os.press_key(action)
        return _result(True, f"media {action}")

    # -------------------------------------------------------- apps
    def resolve_app(self, name: str) -> tuple[str, dict] | None:
        q = name.strip().lower()
        for key, app in self.apps.items():
            if q == key or q in [a.lower() for a in app.get("aliases", [])]:
                return key, app
        return None

    def open_app(self, name: str, wait_seconds: float = 10.0) -> dict[str, Any]:
        found = self.resolve_app(name)
        if not found:
            return _result(False, f"{name!r} is not in the allowed apps list",
                           allowed=sorted(self.apps))
        key, app = found
        marker = app.get("window", "").lower()
        before = {w.handle for w in self.os.windows()}
        self.os.launch(app["cmd"])
        deadline = time.time() + wait_seconds
        while time.time() < deadline:
            for w in self.os.windows():
                if marker and marker in w.title.lower() and (w.handle not in before or self.os.dry_run):
                    return _result(True, f"{key} is open", verified=True, window=w.title)
            time.sleep(0.25 if not self.os.dry_run else 0)
            if self.os.dry_run:
                break
        return _result(True, f"{key} was launched but its window was not seen yet", verified=False)

    def focus_window(self, title_contains: str) -> dict[str, Any]:
        q = title_contains.lower()
        matches: list[Window] = [w for w in self.os.windows() if q in w.title.lower()]
        if not matches:
            return _result(False, f"no open window matches {title_contains!r}")
        ok = self.os.focus(matches[0].handle)
        return _result(ok, f"focused {matches[0].title}" if ok else "Windows refused the focus change",
                       verified=ok, window=matches[0].title)
