"""MCP server exposing PC control tools over stdio.

    python -m mcp_servers.pc_control.server

Tool descriptions are written for the LLM; permission tiers live in
config/tiers.yaml and are enforced by the brain, not here."""
from __future__ import annotations

from typing import Any, Literal

from mcp.server.mcpserver import MCPServer

from mcp_servers.pc_control.actions import PcActions
from mcp_servers.pc_control.os_layer import detect

pc = PcActions(detect())
mcp = MCPServer("jarvis-pc-control", instructions="Control the user's Windows PC.")


@mcp.tool()
def system_status() -> dict[str, Any]:
    """CPU, RAM and disk use, uptime, and any pending shutdown."""
    return pc.system_status()


@mcp.tool()
def list_windows() -> dict[str, Any]:
    """Titles of all open windows, plus which ones look unsaved."""
    return pc.list_windows()


@mcp.tool()
def lock_pc() -> dict[str, Any]:
    """Lock the PC (Windows lock screen)."""
    return pc.lock_pc()


@mcp.tool()
def sleep_pc() -> dict[str, Any]:
    """Put the PC to sleep."""
    return pc.sleep_pc()


@mcp.tool()
def shutdown_pc(delay_seconds: int = 30, force: bool = False) -> dict[str, Any]:
    """Shut the PC down after a countdown (minimum 10 s). Refuses if a window
    looks unsaved unless force=true; ask the user before using force."""
    return pc.shutdown_pc(delay_seconds, force, restart=False)


@mcp.tool()
def restart_pc(delay_seconds: int = 30, force: bool = False) -> dict[str, Any]:
    """Restart the PC after a countdown. Same unsaved-work check as shutdown."""
    return pc.shutdown_pc(delay_seconds, force, restart=True)


@mcp.tool()
def cancel_shutdown() -> dict[str, Any]:
    """Cancel a scheduled shutdown or restart."""
    return pc.cancel_shutdown()


@mcp.tool()
def set_volume(level: int) -> dict[str, Any]:
    """Set system volume to an exact percentage, 0-100."""
    return pc.set_volume(level)


@mcp.tool()
def change_volume(delta: int) -> dict[str, Any]:
    """Raise (positive) or lower (negative) volume by about this many percent."""
    return pc.change_volume(delta)


@mcp.tool()
def toggle_mute() -> dict[str, Any]:
    """Mute or unmute system sound."""
    return pc.toggle_mute()


@mcp.tool()
def media_key(action: Literal["play_pause", "next", "previous", "stop"]) -> dict[str, Any]:
    """Send a media key to whatever is playing (Spotify, YouTube, etc.)."""
    return pc.media_key(action)


@mcp.tool()
def open_app(name: str) -> dict[str, Any]:
    """Open an app from the allowed list (e.g. vscode, chrome, explorer,
    notepad, terminal, spotify) and check that its window appeared."""
    return pc.open_app(name)


@mcp.tool()
def focus_window(title_contains: str) -> dict[str, Any]:
    """Bring the first window whose title contains this text to the front."""
    return pc.focus_window(title_contains)


if __name__ == "__main__":
    mcp.run("stdio")
