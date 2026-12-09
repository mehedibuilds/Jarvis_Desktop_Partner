"""Role-based access to the free LLM providers through LiteLLM's Router.
Callers ask for a role ("fast", "smart"); the router picks the first
deployment in that role that is configured and not cooling down.

Keys and model IDs come from a `lookup` (the Vault, or plain environment
variables), so changing a key in Settings takes effect through reload()."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Protocol

import yaml

ROOT = Path(__file__).resolve().parents[1]
ENV_REF = re.compile(r"env:([A-Z0-9_]+)")
PROVIDER_ALIASES = {"ollama_chat": "ollama"}


class NoModelError(RuntimeError):
    pass


class ChatModel(Protocol):
    """What the graph needs from an LLM (lets tests use a fake)."""
    async def chat(self, role: str, messages: list[dict], tools: list[dict] | None = None) -> dict: ...


class Lookup(Protocol):
    def value(self, name: str) -> str: ...
    def keys(self, env_name: str) -> list[str]: ...


class EnvLookup:
    """Plain environment variables (what .env fills in)."""
    def value(self, name: str) -> str:
        return os.getenv(name, "").strip()

    def keys(self, env_name: str) -> list[str]:
        v = self.value(env_name)
        return [v] if v else []


def provider_of(model: str) -> str:
    head = model.split("/", 1)[0]
    return PROVIDER_ALIASES.get(head, head)


def _resolve(value: str, lookup: Lookup) -> str | None:
    """Replace env:NAME with its value; None if any referenced name is empty."""
    missing = False

    def sub(m: re.Match) -> str:
        nonlocal missing
        v = lookup.value(m.group(1))
        missing = missing or not v
        return v

    out = ENV_REF.sub(sub, value)
    return None if missing else out


def build_model_list(cfg: dict, lookup: Lookup | None = None) -> tuple[list[dict], dict[str, list[str]]]:
    lookup = lookup or EnvLookup()
    model_list: list[dict] = []
    for role, deployments in (cfg.get("roles") or {}).items():
        rank = 0
        for d in deployments:
            base: dict[str, Any] = {}
            key_names: list[str] = []
            ok = True
            for k, v in d.items():
                if k == "api_key" and isinstance(v, str) and (m := ENV_REF.fullmatch(v)):
                    key_names = lookup.keys(m.group(1))
                    if not key_names:
                        ok = False
                    continue
                resolved = _resolve(v, lookup) if isinstance(v, str) else v
                if resolved is None:
                    ok = False
                    break
                base[k] = resolved
            if not ok or not base.get("model"):
                continue
            # The list in models.yaml is a priority list. Without `order` the router spreads requests at
            # random, so a quick model and a slow free one were picked equally often (uneven voice delay).
            rank += 1
            for key in key_names or [None]:   # one deployment per key; local models have none
                params = dict(base)
                params.setdefault("order", rank)
                if key:
                    params["api_key"] = key
                model_list.append({"model_name": role, "litellm_params": params})
    roles = {m["model_name"] for m in model_list}
    fallbacks = {
        role: [t for t in targets if t in roles]
        for role, targets in (cfg.get("fallbacks") or {}).items()
        if role in roles
    }
    return model_list, {k: v for k, v in fallbacks.items() if v}


def model_slots(cfg: dict) -> list[dict]:
    """The model-ID slots Settings can fill: [{name, provider, roles}]."""
    slots: dict[str, dict] = {}
    for role, deployments in (cfg.get("roles") or {}).items():
        for d in deployments:
            m = ENV_REF.search(str(d.get("model", "")))
            if not m:
                continue
            s = slots.setdefault(m.group(1), {"name": m.group(1), "provider": provider_of(d["model"]), "roles": []})
            if role not in s["roles"]:
                s["roles"].append(role)
    return list(slots.values())


class LLM:
    def __init__(self, config_path: Path = ROOT / "config" / "models.yaml", lookup: Lookup | None = None) -> None:
        import logging

        import litellm

        litellm.suppress_debug_info = True
        for name in ("LiteLLM", "LiteLLM Router", "LiteLLM Proxy"):
            logging.getLogger(name).setLevel(logging.CRITICAL)

        self.config_path = config_path
        self.lookup = lookup or EnvLookup()
        self.cfg: dict = {}
        self.router = None
        self.roles: list[str] = []
        self.fallback_map: dict[str, list[str]] = {}
        self.reload()

    def reload(self) -> None:
        """Rebuild the router from current keys and model IDs (called after Settings change)."""
        from litellm import Router

        self.cfg = yaml.safe_load(self.config_path.read_text(encoding="utf-8")) or {}
        model_list, fallbacks = build_model_list(self.cfg, self.lookup)
        self.roles = sorted({m["model_name"] for m in model_list})
        self.fallback_map = fallbacks
        if not model_list:
            self.router = None
            return
        r = self.cfg.get("router") or {}
        self.router = Router(
            model_list=model_list,
            fallbacks=[{k: v} for k, v in fallbacks.items()],
            num_retries=r.get("num_retries", 1),
            allowed_fails=r.get("allowed_fails", 1),
            cooldown_time=r.get("cooldown_time", 60),
            timeout=r.get("timeout", 45),
        )

    @property
    def providers(self) -> list[str]:
        """Providers that currently have at least one usable deployment."""
        if not self.router:
            return []
        seen = {provider_of(m["litellm_params"]["model"]) for m in self.router.model_list}
        return sorted(seen)

    def _pick(self, role: str) -> str:
        if role in self.roles:
            return role
        for alt in self.fallback_map.get(role, []) + ["fast", "smart"]:
            if alt in self.roles:
                return alt
        raise NoModelError(f"no provider configured for role {role!r}")

    async def chat(self, role: str, messages: list[dict], tools: list[dict] | None = None) -> dict:
        if not self.router:
            raise NoModelError("no provider is configured: add a key in Settings (or fill .env)")
        kwargs: dict[str, Any] = {"model": self._pick(role), "messages": messages, "temperature": 0.2}
        if tools:
            kwargs["tools"] = tools
        resp = await self.router.acompletion(**kwargs)
        msg = resp.choices[0].message
        out: dict[str, Any] = {"role": "assistant", "content": msg.content or ""}
        calls = getattr(msg, "tool_calls", None) or []
        if calls:
            out["tool_calls"] = [{
                "id": c.id,
                "type": "function",
                "function": {"name": c.function.name, "arguments": c.function.arguments or "{}"},
            } for c in calls]
        out["_model"] = getattr(resp, "model", "")
        hidden = getattr(resp, "_hidden_params", None) or {}
        out["_provider"] = PROVIDER_ALIASES.get(str(hidden.get("custom_llm_provider", "")), hidden.get("custom_llm_provider", ""))
        return out


def parse_args(raw: str | dict | None) -> tuple[dict, str | None]:
    """Tool-call arguments as a dict, or an error message to send back."""
    if isinstance(raw, dict):
        return raw, None
    try:
        val = json.loads(raw or "{}")
    except json.JSONDecodeError as e:
        return {}, f"arguments were not valid JSON: {e}"
    if not isinstance(val, dict):
        return {}, "arguments must be a JSON object"
    return val, None
