"""ToolHub: starts the MCP tool servers listed in config/servers.yaml,
collects their tools, and calls them. It knows nothing about permissions;
the graph asks the policy engine before every call."""
from __future__ import annotations

import json
import os
import sys
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any, Protocol

import yaml
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]


class Hub(Protocol):
    """What the graph needs from a tool hub (lets tests use a fake)."""
    def schemas(self) -> list[dict[str, Any]]: ...
    async def call(self, name: str, args: dict[str, Any]) -> dict[str, Any]: ...


class ToolHub:
    def __init__(self) -> None:
        self._stack = AsyncExitStack()
        self._owner: dict[str, ClientSession] = {}
        self._tools: dict[str, Any] = {}

    async def start(self, servers_file: Path = ROOT / "config" / "servers.yaml") -> "ToolHub":
        cfg = yaml.safe_load(servers_file.read_text(encoding="utf-8")) or {}
        for srv in (cfg.get("servers") or {}).values():
            command = sys.executable if srv["command"] == "python" else srv["command"]
            params = StdioServerParameters(
                command=command, args=srv.get("args", []), cwd=str(ROOT),
                env={**os.environ, **(srv.get("env") or {})},
            )
            read, write = await self._stack.enter_async_context(stdio_client(params))
            session = await self._stack.enter_async_context(ClientSession(read, write))
            await session.initialize()
            for tool in (await session.list_tools()).tools:
                if tool.name in self._tools:
                    raise ValueError(f"tool name {tool.name!r} is offered by two servers")
                self._owner[tool.name] = session
                self._tools[tool.name] = tool
        return self

    async def close(self) -> None:
        await self._stack.aclose()

    @property
    def names(self) -> list[str]:
        return sorted(self._tools)

    def schemas(self) -> list[dict[str, Any]]:
        """Tools in the OpenAI function-calling format LiteLLM expects."""
        out = []
        for tool in self._tools.values():
            params = dict(tool.input_schema or {"type": "object", "properties": {}})
            params.pop("title", None)
            out.append({"type": "function", "function": {
                "name": tool.name,
                "description": (tool.description or "").strip(),
                "parameters": params,
            }})
        return out

    async def call(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        session = self._owner.get(name)
        if session is None:
            return {"ok": False, "message": f"no such tool {name!r}"}
        try:
            res = await session.call_tool(name, args, read_timeout_seconds=60)
        except Exception as e:  # server crashed, timeout, bad args
            return {"ok": False, "message": f"tool error: {e}"}
        if getattr(res, "structured_content", None):
            data = dict(res.structured_content)
        else:
            text = "".join(getattr(c, "text", "") for c in getattr(res, "content", []) or [])
            try:
                data = json.loads(text)
            except (json.JSONDecodeError, TypeError):
                data = {"message": text}
        if getattr(res, "is_error", False):
            data.setdefault("ok", False)
        return data
