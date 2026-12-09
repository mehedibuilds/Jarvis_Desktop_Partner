"""Talks to Sara, the LangGraph agent on your server, through her small HTTPS API.

JARVIS only ever sends the words you asked her, with the token from the vault.
Her answer is text JARVIS did not write, so the tool is marked `taints` in tiers.yaml.
While a question is running the Sara room lights up (`agent.state`).
"""
from __future__ import annotations

from typing import Any, Awaitable, Callable

import httpx

from brain.vault import Vault

TOOL = {"type": "function", "function": {
    "name": "ask_sara",
    "description": ("Ask Sara, the user's other AI agent (companion, search, code, YouTube, SEO, images), and get her "
                    "answer. Use it when the user says to ask Sara or to pass something to Sara. Send the question as "
                    "the user meant it, in their language."),
    "parameters": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}}}
TOOL_NAMES = {"ask_sara"}
MAX_REPLY = 3000
Post = Callable[[str, dict, dict, float], Awaitable[tuple[int, Any]]]


async def _httpx_get_json(url: str, headers: dict, timeout: float) -> tuple[int, Any]:
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as c:
        r = await c.get(url, headers=headers)
        try:
            return r.status_code, r.json()
        except ValueError:
            return r.status_code, None


async def _httpx_post(url: str, headers: dict, body: dict, timeout: float) -> tuple[int, Any]:
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as c:
        r = await c.post(url, headers=headers, json=body)
        try:
            return r.status_code, r.json()
        except ValueError:
            return r.status_code, None


class SaraTools:
    """Shaped like a tool hub, so the graph and the policy treat ask_sara like any other tool."""

    TOOL_NAMES = TOOL_NAMES

    def __init__(self, vault: Vault, emit: Callable[..., Any] | None = None, post: Post = _httpx_post,
                 get=_httpx_get_json, timeout: float = 100.0) -> None:
        self.vault, self.emit, self._post, self._get, self.timeout = vault, emit, post, get, timeout

    def schemas(self) -> list[dict[str, Any]]:
        return [TOOL] if all(self.vault.sara()) else []     # offered only once Sara is set up

    def _state(self, state: str, task: str = "") -> None:
        if self.emit:
            self.emit("agent.state", id="sara", state=state, **({"task": task} if task else {}))

    async def check(self) -> dict[str, Any]:
        """Is Sara reachable and does she accept the token? Safe to show in the UI."""
        url, token = self.vault.sara()
        if not (url and token):
            return {"ok": False, "message": "Add Sara's address and token first."}
        try:
            code, data = await self._get(f"{url}/health", {"Authorization": f"Bearer {token}"}, 15)
        except httpx.HTTPError:
            return {"ok": False, "message": "Could not reach Sara. Check the address and that her server is running."}
        if code == 401:
            return {"ok": False, "message": "Sara refused the token."}
        if code == 200 and isinstance(data, dict) and data.get("ok"):
            return {"ok": True, "message": "Sara is online." if data.get("ready", True) else "Sara is starting up."}
        return {"ok": False, "message": f"Unexpected answer from the server (HTTP {code})."}

    async def call(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name != "ask_sara":
            return {"ok": False, "message": f"no such tool {name!r}"}
        url, token = self.vault.sara()
        if not (url and token):
            return {"ok": False, "message": "Sara is not set up yet. Add her address and token in Settings."}
        text = str(args.get("text", "")).strip()
        if not text or len(text) > 4000:
            return {"ok": False, "message": "ask Sara something (up to 4000 characters)"}
        self._state("working", "Sara is thinking")
        try:
            code, data = await self._post(f"{url}/ask", {"Authorization": f"Bearer {token}"}, {"text": text}, self.timeout)
        except httpx.HTTPError:
            return {"ok": False, "message": "I could not reach Sara. Her server may be down."}
        finally:
            self._state("idle")
        if code == 401:
            return {"ok": False, "message": "Sara refused the token. Check it in Settings."}
        if code in (502, 503, 504):
            return {"ok": False, "message": "Sara is not answering right now."}
        if code != 200 or not isinstance(data, dict) or not data.get("ok") or not str(data.get("reply", "")).strip():
            return {"ok": False, "message": "Sara could not answer that."}
        return {"ok": True, "message": str(data["reply"]).strip()[:MAX_REPLY], "from": "sara"}
