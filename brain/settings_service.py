"""What the Settings screen can do. Every method returns data that is safe to
show: no secret ever leaves this module toward a UI.

Keys:        add / remove / test / list models for a provider
Model slots: which model ID goes where (fast, smart, long, private)
Accounts:    Codex (ChatGPT plan) and Antigravity (Google AI Pro plan) are signed in
             through their own CLI in your browser. JARVIS never reads those tokens;
             it only checks that the CLI is installed and, where possible, signed in.
"""
from __future__ import annotations

import asyncio
import re
import shutil
import subprocess
import sys
from typing import Any, Awaitable, Callable

import httpx

from brain.llm import LLM, model_slots
from brain.policy.audit import AuditLog
from brain.vault import PROVIDERS, Vault, VaultError

ACCOUNTS: dict[str, dict[str, Any]] = {
    "codex": {
        "label": "ChatGPT plan (Codex CLI)",
        "cmd": "codex", "version": ["--version"], "status": ["login", "status"], "signin": ["login"],
        "install": "npm install -g @openai/codex",
    },
    "antigravity": {
        "label": "Google AI Pro plan (Antigravity CLI)",
        "cmd": "agy", "version": ["--version"], "status": None, "signin": [],
        "install": "install Antigravity CLI from Google, then run: agy",
    },
}

# When a key is added and a model slot is still empty, JARVIS picks a sensible model from the
# provider's own live list: first pattern that matches wins. (name -> (patterns, never-pick))
_NOT_CHAT = r"whisper|guard|safeguard|tts|orpheus|playai|embed|image|imagen|live|audio|veo|robotics|computer-use|moderation|rerank"
MODEL_PREFS: dict[str, tuple[list[str], str]] = {
    "GROQ_FAST_MODEL": ([r"llama-3\.3-70b-versatile", r"gpt-oss-20b", r"llama-3\.1-8b-instant", r"llama|gpt-oss|qwen"], _NOT_CHAT),
    "CEREBRAS_FAST_MODEL": ([r"gpt-oss-120b", r"llama-3\.3-70b", r"zai-glm", r"llama|qwen|gemma"], _NOT_CHAT),
    "CEREBRAS_SMART_MODEL": ([r"gpt-oss-120b", r"zai-glm", r"qwen.*235b|qwen", r"llama"], _NOT_CHAT),
    "GEMINI_FAST_MODEL": ([r"^gemini-flash-lite-latest$", r"flash-lite", r"flash"], _NOT_CHAT + r"|thinking"),
    "GEMINI_LONG_MODEL": ([r"^gemini-flash-latest$", r"flash(?!-lite)", r"flash"], _NOT_CHAT + r"|thinking"),
    "NIM_SMART_MODEL": ([r"llama-3\.3-70b-instruct", r"qwen.*instruct", r"deepseek", r"llama"], _NOT_CHAT + r"|vision|vl\b|nemoguard|reward"),
    "OPENROUTER_FREE_MODEL": ([r"llama.*70b", r"gpt-oss", r"gemma", r"qwen", r":free"], _NOT_CHAT),
}


def pick_model(slot: str, ids: list[str]) -> str:
    """Best match for `slot` among `ids`, or '' when nothing fits."""
    prefs = MODEL_PREFS.get(slot)
    if not prefs:
        return ""
    patterns, never = prefs
    usable = [i for i in ids if not re.search(never, i, re.I)]
    for pat in patterns:
        hits = [i for i in usable if re.search(pat, i, re.I)]
        if hits:
            return max(hits, key=lambda i: ("latest" in i, "preview" not in i, i))
    return ""


HttpGet = Callable[[str, dict, dict], Awaitable[Any]]


async def _httpx_get(url: str, headers: dict, params: dict) -> Any:
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.get(url, headers=headers, params=params)
        r.raise_for_status()
        return r.json()


def parse_model_ids(provider: str, body: Any) -> list[str]:
    if isinstance(body, list):
        items = body
    elif isinstance(body, dict):
        items = body.get("data") or body.get("models") or []
    else:
        items = []
    ids: list[str] = []
    for m in items:
        if not isinstance(m, dict):
            continue
        mid = str(m.get("id") or m.get("name") or "")
        if provider == "gemini":
            mid = mid.removeprefix("models/")
            if "generateContent" not in m.get("supportedGenerationMethods", []):
                continue
        if provider == "openrouter" and not mid.endswith(":free"):
            continue
        if mid:
            ids.append(mid)
    return sorted(set(ids))


class SettingsService:
    def __init__(self, vault: Vault, llm: LLM, audit: AuditLog | None = None, *, dry_run: bool = False,
                 http_get: HttpGet = _httpx_get, which=shutil.which, run=subprocess.run,
                 popen=subprocess.Popen) -> None:
        self.vault, self.llm, self.audit, self.dry_run = vault, llm, audit, dry_run
        self._get, self._which, self._run, self._popen = http_get, which, run, popen

    # ---- snapshot
    def overview(self) -> dict:
        """Non-sensitive facts every connected window may see."""
        return {"roles": self.llm.roles, "active": self.llm.providers}

    def snapshot(self) -> dict:
        pub = self.vault.public()
        slots = [{**s, "value": self.vault.value(s["name"])} for s in model_slots(self.llm.cfg)]
        return {**pub, "slots": slots, "dry_run": self.dry_run, "voice": self.vault.voice(), **self.overview()}

    def _audit(self, action: str, **fields: Any) -> None:
        if self.audit:
            self.audit.write("settings", action=action, **fields)

    def _changed(self) -> None:
        self.llm.reload()

    # ---- keys and models
    def add_key(self, provider: str, key: str, label: str = "") -> str:
        kid = self.vault.add_key(provider, key, label)
        self._changed()
        self._audit("key_added", provider=provider, key_id=kid)
        return kid

    def remove_key(self, provider: str, key_id: str) -> None:
        self.vault.remove_key(provider, key_id)
        self._changed()
        self._audit("key_removed", provider=provider, key_id=key_id)

    def set_model(self, name: str, value: str) -> None:
        if name not in {s["name"] for s in model_slots(self.llm.cfg)}:
            raise VaultError("unknown model slot")
        self.vault.set_model(name, value)
        self._changed()
        self._audit("model_set", slot=name)

    async def _fetch_ids(self, provider: str, key_id: str) -> list[str]:
        prov = PROVIDERS.get(provider)
        if not prov or not prov.models_url:
            raise VaultError("this provider has no model list to fetch")
        key = self.vault.secret(provider, key_id)
        if not key:
            raise VaultError("no such key")
        headers = {"Authorization": f"Bearer {key}"} if prov.auth == "bearer" else {}
        params = {"key": key} if prov.auth == "query" else {}
        try:
            body = await self._get(prov.models_url, headers, params)
        except httpx.HTTPStatusError as e:
            raise VaultError(f"{provider} said HTTP {e.response.status_code}") from None
        except httpx.HTTPError as e:
            raise VaultError(f"could not reach {provider}: {type(e).__name__}") from None
        return parse_model_ids(provider, body)

    async def test_key(self, provider: str, key_id: str) -> dict:
        try:
            ids = await self._fetch_ids(provider, key_id)
        except VaultError as e:
            return {"provider": provider, "key_id": key_id, "ok": False, "message": str(e)}
        return {"provider": provider, "key_id": key_id, "ok": True, "message": f"works, {len(ids)} models visible"}

    async def list_models(self, provider: str) -> dict:
        entries = self.vault.key_entries(provider)
        if not entries:
            return {"provider": provider, "ok": False, "models": [], "message": "add a key first"}
        try:
            ids = await self._fetch_ids(provider, entries[0]["id"])
        except VaultError as e:
            return {"provider": provider, "ok": False, "models": [], "message": str(e)}
        return {"provider": provider, "ok": True, "models": ids, "message": ""}

    async def autofill_models(self, provider: str) -> list[str]:
        """Fill the empty model slots of `provider` from its live list. Returns the slots it filled.
        Never overwrites a model the user chose, and never raises: a miss just leaves the slot empty."""
        empty = [x["name"] for x in model_slots(self.llm.cfg)
                 if x["provider"] == provider and not self.vault.value(x["name"]) and x["name"] in MODEL_PREFS]
        if not empty:
            return []
        listed = await self.list_models(provider)
        if not listed["ok"]:
            return []
        filled: list[str] = []
        for slot in empty:
            choice = pick_model(slot, listed["models"])
            if choice:
                self.vault.set_model(slot, choice)
                filled.append(slot)
        if filled:
            self._changed()
            self._audit("models_autofilled", provider=provider, slots=filled)
        return filled

    # ---- subscription accounts (CLI sign-in)
    def _cli(self, name: str, args: list[str], timeout: float = 8) -> subprocess.CompletedProcess | None:
        spec = ACCOUNTS[name]
        exe = self._which(spec["cmd"])
        if not exe:
            return None
        try:
            return self._run([exe, *args], capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.SubprocessError):
            return None

    def _account_status_sync(self, name: str) -> dict:
        spec = ACCOUNTS[name]
        out = {"name": name, "label": spec["label"], "installed": bool(self._which(spec["cmd"])),
               "version": "", "signed_in": None, "install": spec["install"]}
        if not out["installed"]:
            return out
        v = self._cli(name, spec["version"])
        if v and v.returncode == 0:
            out["version"] = (v.stdout or v.stderr).strip().splitlines()[0][:60] if (v.stdout or v.stderr).strip() else ""
        if spec["status"]:
            s = self._cli(name, spec["status"])
            if s is not None:
                out["signed_in"] = s.returncode == 0
        return out

    async def accounts(self) -> list[dict]:
        return list(await asyncio.gather(*[asyncio.to_thread(self._account_status_sync, n) for n in ACCOUNTS]))

    def sign_in(self, name: str) -> dict:
        spec = ACCOUNTS.get(name)
        if not spec:
            raise VaultError("unknown account")
        exe = self._which(spec["cmd"])
        if not exe:
            raise VaultError(f"{spec['cmd']} is not installed. {spec['install']}")
        kwargs: dict[str, Any] = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.CREATE_NEW_CONSOLE
        self._popen([exe, *spec["signin"]], **kwargs)   # fixed command, no user-supplied arguments
        self._audit("account_signin_opened", account=name)
        return {"name": name, "message": "A sign-in window opened. Finish in your browser, then press Recheck."}
