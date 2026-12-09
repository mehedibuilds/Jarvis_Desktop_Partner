"""API keys and model choices, kept on this PC only.

* Secrets live in the OS credential store (Windows Credential Manager) when one
  exists. If not, a file only you can read is used and the UI says so.
* settings.json holds only harmless facts: key ids, labels, the last 4 characters,
  and which model ID goes in which slot. It never holds a secret.
* The UI can add or remove a key but can never read one back.
"""
from __future__ import annotations

import json
import os
import re
import secrets as _secrets
import stat
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

SETTINGS_DIR = Path.home() / ".jarvis"


@dataclass(frozen=True)
class Provider:
    label: str
    env: str | None            # env var that can also hold this provider's key
    models_url: str | None
    auth: str = "bearer"       # bearer | query
    needs_key: bool = True


PROVIDERS: dict[str, Provider] = {
    "groq": Provider("Groq", "GROQ_API_KEY", "https://api.groq.com/openai/v1/models"),
    "cerebras": Provider("Cerebras", "CEREBRAS_API_KEY", "https://api.cerebras.ai/v1/models"),
    "nvidia_nim": Provider("NVIDIA NIM", "NVIDIA_NIM_API_KEY", "https://integrate.api.nvidia.com/v1/models"),
    "gemini": Provider("Google AI Studio (Gemini)", "GEMINI_API_KEY",
                       "https://generativelanguage.googleapis.com/v1beta/models", "query"),
    "openrouter": Provider("OpenRouter", "OPENROUTER_API_KEY", "https://openrouter.ai/api/v1/models"),
    "ollama": Provider("Ollama (local)", None, None, needs_key=False),
}
ENV_TO_PROVIDER = {p.env: k for k, p in PROVIDERS.items() if p.env}


class VaultError(ValueError):
    """Bad input from the UI; the message is safe to show."""


# ------------------------------------------------------------------ secret stores
class MemoryStore:
    secure = True

    def __init__(self) -> None:
        self._d: dict[str, str] = {}

    def get(self, name: str) -> str | None:
        return self._d.get(name)

    def set(self, name: str, value: str) -> None:
        self._d[name] = value

    def delete(self, name: str) -> None:
        self._d.pop(name, None)


class FileStore:
    """Fallback when no OS keyring exists: a JSON file readable only by you."""
    secure = False

    def __init__(self, path: Path) -> None:
        self.path = path

    def _read(self) -> dict[str, str]:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _write(self, data: dict[str, str]) -> None:
        _atomic_write(self.path, json.dumps(data))

    def get(self, name: str) -> str | None:
        return self._read().get(name)

    def set(self, name: str, value: str) -> None:
        d = self._read()
        d[name] = value
        self._write(d)

    def delete(self, name: str) -> None:
        d = self._read()
        d.pop(name, None)
        self._write(d)


class KeyringStore:
    secure = True
    SERVICE = "jarvis"

    def __init__(self) -> None:
        import keyring
        self._k = keyring
        self._k.get_password(self.SERVICE, "__probe__")   # raises if no usable backend

    def get(self, name: str) -> str | None:
        return self._k.get_password(self.SERVICE, name)

    def set(self, name: str, value: str) -> None:
        self._k.set_password(self.SERVICE, name, value)

    def delete(self, name: str) -> None:
        try:
            self._k.delete_password(self.SERVICE, name)
        except Exception:
            pass


def default_store(directory: Path = SETTINGS_DIR):
    try:
        return KeyringStore()
    except Exception:
        return FileStore(directory / "secrets.json")


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        try:
            os.chmod(tmp, stat.S_IRUSR | stat.S_IWUSR)
        except OSError:
            pass
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# ------------------------------------------------------------------ the vault
class Vault:
    """Also the `lookup` the LLM router reads: value(name) and keys(env_name)."""

    def __init__(self, store, path: Path = SETTINGS_DIR / "settings.json",
                 environ: Mapping[str, str] | None = None) -> None:
        self.store = store
        self.path = path
        self.environ = os.environ if environ is None else environ
        self.data: dict = {"keys": {}, "models": {}, "voice": {}, "sara": {}}
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                self.data["keys"] = loaded.get("keys") or {}
                self.data["models"] = loaded.get("models") or {}
                self.data["voice"] = loaded.get("voice") or {}
                self.data["sara"] = loaded.get("sara") or {}
        except (OSError, ValueError):
            pass

    @property
    def secure(self) -> bool:
        return bool(getattr(self.store, "secure", False))

    def _save(self) -> None:
        _atomic_write(self.path, json.dumps(self.data, indent=2, ensure_ascii=False))

    # ---- keys
    def add_key(self, provider: str, secret: str, label: str = "") -> str:
        prov = PROVIDERS.get(provider)
        if not prov or not prov.needs_key:
            raise VaultError("unknown provider")
        secret = (secret or "").strip()
        if not 8 <= len(secret) <= 512 or re.search(r"\s", secret):
            raise VaultError("that does not look like an API key (8-512 characters, no spaces)")
        key_id = _secrets.token_hex(4)
        self.store.set(f"{provider}:{key_id}", secret)
        self.data["keys"].setdefault(provider, []).append({
            "id": key_id, "label": (label or "").strip()[:40] or f"key {len(self.data['keys'].get(provider, [])) + 1}",
            "last4": secret[-4:], "added": int(time.time()),
        })
        self._save()
        return key_id

    def remove_key(self, provider: str, key_id: str) -> None:
        entries = self.data["keys"].get(provider, [])
        if not any(e["id"] == key_id for e in entries):
            raise VaultError("no such key")
        self.store.delete(f"{provider}:{key_id}")
        self.data["keys"][provider] = [e for e in entries if e["id"] != key_id]
        self._save()

    def secret(self, provider: str, key_id: str) -> str | None:
        """Used only inside the brain (tests, model lists). Never sent to a UI."""
        if key_id == "env":
            env = PROVIDERS[provider].env
            return (self.environ.get(env, "").strip() if env else "") or None
        return self.store.get(f"{provider}:{key_id}")

    def key_entries(self, provider: str) -> list[dict]:
        out = list(self.data["keys"].get(provider, []))
        env = PROVIDERS[provider].env
        if env and self.environ.get(env, "").strip():
            out.append({"id": "env", "label": f"{env} (.env)", "last4": self.environ[env].strip()[-4:], "added": 0})
        return out

    def keys_for_env(self, env_name: str) -> list[str]:
        provider = ENV_TO_PROVIDER.get(env_name)
        if not provider:
            v = self.environ.get(env_name, "").strip()
            return [v] if v else []
        vals = [s for e in self.key_entries(provider) if (s := self.secret(provider, e["id"]))]
        return vals

    # ---- model slots
    def value(self, name: str) -> str:
        return (self.data["models"].get(name) or self.environ.get(name, "") or "").strip()

    def set_model(self, name: str, value: str) -> None:
        value = (value or "").strip()
        if len(value) > 200 or re.search(r"[\s]", value):
            raise VaultError("model IDs have no spaces")
        if value:
            self.data["models"][name] = value
        else:
            self.data["models"].pop(name, None)
        self._save()

    def keys(self, env_name: str) -> list[str]:   # lookup interface used by llm.build_model_list
        return self.keys_for_env(env_name)

    # ---- voice preferences (not secrets)
    EDGE_VOICES = ("bn-BD-PradeepNeural", "bn-IN-BashkarNeural", "bn-BD-NabanitaNeural", "bn-IN-TanishaaNeural")
    EDGE_VOICES_EN = ("en-GB-RyanNeural", "en-GB-ThomasNeural", "en-US-GuyNeural", "en-US-ChristopherNeural")
    VOICE_DEFAULTS = {
        "stt_language": "bn", "stt_first": "gemini", "groq_stt_model": "whisper-large-v3-turbo",
        "gemini_stt_model": "gemini-flash-lite-latest", "gemini_tts_model": "gemini-3.8-flash-lite-tts",
        "tts_voice": "Charon", "edge_backup": True, "edge_first": True, "edge_voice": "bn-BD-PradeepNeural",
        "edge_voice_en": "en-GB-RyanNeural", "speech_lang": "bn", "address": "স্যার", "greeting": True,
        "wake": True, "wake_window": 25,
    }

    def voice(self) -> dict:
        return {**self.VOICE_DEFAULTS, **self.data.get("voice", {})}

    def set_voice(self, key: str, value) -> None:
        default = self.VOICE_DEFAULTS.get(key)
        if default is None:
            raise VaultError("unknown voice setting")
        if isinstance(default, bool):
            value = bool(value)
        elif isinstance(default, int):
            try:
                value = max(0, min(120, int(value)))
            except (TypeError, ValueError):
                raise VaultError("that must be a number of seconds") from None
        else:
            value = str(value or "").strip()
            if len(value) > 120 or re.search(r"\s", value):
                raise VaultError("that value has no spaces and is short")
            if key == "stt_language" and value not in ("", "bn", "en"):
                raise VaultError("language must be bn, en, or empty for auto")
            if key == "edge_voice" and value not in self.EDGE_VOICES:
                raise VaultError("pick one of the listed Edge voices")
            if key == "edge_voice_en" and value not in self.EDGE_VOICES_EN:
                raise VaultError("pick one of the listed Edge voices")
            if key == "speech_lang" and value not in ("bn", "en"):
                raise VaultError("spoken language must be bn or en")
            if key == "stt_first" and value not in ("gemini", "groq"):
                raise VaultError("stt_first must be gemini or groq")
            if not value and key != "stt_language":
                raise VaultError("this setting cannot be empty")
        self.data["voice"][key] = value
        self._save()

    # ---- Sara (a separate agent on your server): address is plain, token is a secret
    def set_sara(self, url: str, token: str) -> None:
        url = (url or "").strip().rstrip("/")
        token = (token or "").strip()
        m = re.fullmatch(r"(https?)://([A-Za-z0-9.\-]+|\[[0-9a-fA-F:]+\])(:\d{1,5})?(/[A-Za-z0-9._~/\-]*)?", url)
        if not m or len(url) > 200:
            raise VaultError("that is not a valid address (example: https://sara.example.com)")
        local = m.group(2) in ("localhost", "127.0.0.1", "[::1]")
        if m.group(1) == "http" and not local:
            raise VaultError("use https:// (plain http is only allowed for localhost)")
        if not 24 <= len(token) <= 256 or re.search(r"\s", token):
            raise VaultError("the token must be 24-256 characters with no spaces")
        self.store.set("sara:token", token)
        self.data["sara"] = {"url": url, "last4": token[-4:]}
        self._save()

    def clear_sara(self) -> None:
        self.store.delete("sara:token")
        self.data["sara"] = {}
        self._save()

    def sara(self) -> tuple[str, str]:
        """(url, token) for the brain only; empty strings when not set. .env can supply both."""
        url = self.data.get("sara", {}).get("url") or self.environ.get("SARA_URL", "").strip()
        token = (self.store.get("sara:token") if self.data.get("sara") else None) or self.environ.get("SARA_TOKEN", "").strip()
        return (url or "").rstrip("/"), token or ""

    # ---- what a UI may see
    def public(self) -> dict:
        provs = {}
        for pid, p in PROVIDERS.items():
            keys = self.key_entries(pid) if p.needs_key else []
            provs[pid] = {"label": p.label, "needs_key": p.needs_key, "keys": keys,
                          "configured": bool(keys) or not p.needs_key}
        url, token = self.sara()
        return {"providers": provs, "secure_store": self.secure,
                "sara": {"configured": bool(url and token), "url": url, "last4": token[-4:] if token else ""},
                "store_kind": type(self.store).__name__}
