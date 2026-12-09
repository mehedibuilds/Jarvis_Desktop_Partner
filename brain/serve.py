"""Start the brain for the desktop app.

    python -m brain.serve            # real PC control
    set JARVIS_DRY_RUN=1             # (Windows) print actions instead of doing them

Prints nothing secret. The token lives in ~/.jarvis/token (readable by you only);
the desktop app reads the same file.
"""
from __future__ import annotations

import asyncio
import os
import secrets
import stat
from pathlib import Path

import uvicorn
import yaml
from dotenv import load_dotenv

from brain.events import EventBus
from brain.graph import build_graph
from brain.llm import LLM
from brain.memory import CombinedHub, Memory, MemoryTools
from brain.policy import PolicyEngine
from brain.server import create_app
from brain.settings_service import SettingsService
from brain.sara import SaraTools
from brain.tools import ROOT, ToolHub
from brain.vault import Vault, default_store
from brain.voice import VoiceService
from mcp_servers.pc_control.actions import PcActions
from mcp_servers.pc_control.os_layer import DryRunPlatform, detect

HOST, PORT = "127.0.0.1", 8765
TOKEN_FILE = Path.home() / ".jarvis" / "token"


def load_or_create_token(path: Path = TOKEN_FILE) -> str:
    if path.exists() and path.read_text().strip():
        return path.read_text().strip()
    path.parent.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(32)
    path.write_text(token)
    try:
        path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass
    return token


def load_owner(path: Path) -> dict:
    """config/owner.yaml: who JARVIS serves. A missing or broken file just means no starting facts."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return data if isinstance(data, dict) else {}
    except (OSError, yaml.YAMLError):
        return {}


async def run() -> int:
    load_dotenv(ROOT / ".env")
    vault = Vault(default_store())
    llm = LLM(lookup=vault)
    if not llm.roles:
        print("[no LLM yet] open Settings in the app and add a key. Reflex commands work meanwhile.")

    bus = EventBus()
    memory = Memory()
    owner = load_owner(ROOT / "config" / "owner.yaml")
    memory.seed_once(owner.get("facts") or [])
    if owner.get("name"):
        os.environ.setdefault("JARVIS_USER_NAME", str(owner["name"]))
    sara_tools = SaraTools(vault, emit=bus.publish)
    hub = CombinedHub(await ToolHub().start(), MemoryTools(memory, on_change=lambda: bus.publish("memory.changed")),
                      sara_tools)
    policy = PolicyEngine.from_yaml(ROOT / "config" / "tiers.yaml")
    apps = PcActions(DryRunPlatform())
    graph = build_graph(llm, hub, policy, resolve_app=apps.resolve_app, emit=bus.publish, style=vault.voice,
                        profile=memory.core_profile)
    dry = detect().dry_run
    settings = SettingsService(vault, llm, policy.audit, dry_run=dry)
    if os.getenv("JARVIS_FAKE_VOICE"):          # tests and offline demos: no network, no keys
        from brain.voice.fake import FakeVoice
        voice = FakeVoice()
    else:
        voice = VoiceService(vault)
    holder: dict = {}

    def restart_after_update() -> None:
        """The updater replaced the code on disk: leave with code 75 so the launcher starts the new one."""
        holder["restart"] = True
        if "server" in holder:
            holder["server"].should_exit = True

    def quit_now() -> None:
        if "server" in holder:
            holder["server"].should_exit = True

    app = create_app(graph, bus, load_or_create_token(), settings=settings, voice_service=voice, memory=memory,
                     hello={"tools": sorted(hub.names), "dry_run": dry, "user": os.getenv("JARVIS_USER_NAME", "")},
                     static_dir=ROOT / "ui" / "dist", on_update=restart_after_update, on_quit=quit_now, sara=sara_tools)

    print(f"JARVIS brain on ws://{HOST}:{PORT}/ws  ({len(hub.names)} tools, roles: {', '.join(llm.roles) or 'none'})")
    print(f"Keys are kept in: {type(vault.store).__name__}" + ("" if vault.secure else "  (no OS keyring found, using a private file)"))
    print(f"Token file: {TOKEN_FILE}")
    print(f"App window: http://{HOST}:{PORT}/   (open it with JARVIS.cmd)")
    server = uvicorn.Server(uvicorn.Config(app, host=HOST, port=PORT, log_level="warning", ws_max_size=64 * 2**20))   # the update zip travels over the socket
    holder["server"] = server

    async def exit_with_parent() -> None:
        """Started by the launcher? Then do not outlive it (a closed console must not leave a brain holding the port)."""
        parent = os.getenv("JARVIS_PARENT_PID")
        if not parent or not parent.isdigit():
            return
        import psutil
        while psutil.pid_exists(int(parent)):
            await asyncio.sleep(2)
        server.should_exit = True

    watcher = asyncio.create_task(exit_with_parent())
    try:
        await server.serve()
    finally:
        watcher.cancel()
        await hub.close()
        memory.close()
    return 75 if holder.get("restart") else 0


def main() -> None:
    try:
        code = asyncio.run(run())
    except KeyboardInterrupt:
        code = 0
    raise SystemExit(code)


if __name__ == "__main__":
    main()
