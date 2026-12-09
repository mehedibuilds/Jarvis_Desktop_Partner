"""Print the models each free provider currently offers, so you can fill
the *_MODEL variables in .env with real IDs.

    python scripts/list_models.py            # all providers with a key
    python scripts/list_models.py groq       # one provider
"""
from __future__ import annotations

import os
import sys

import httpx
from dotenv import load_dotenv

load_dotenv()

PROVIDERS = {
    "groq": ("GROQ_API_KEY", "https://api.groq.com/openai/v1/models", "bearer"),
    "nim": ("NVIDIA_NIM_API_KEY", "https://integrate.api.nvidia.com/v1/models", "bearer"),
    "openrouter": ("OPENROUTER_API_KEY", "https://openrouter.ai/api/v1/models", "bearer"),
    "gemini": ("GEMINI_API_KEY", "https://generativelanguage.googleapis.com/v1beta/models", "query"),
}


def fetch(name: str) -> list[str]:
    env, url, auth = PROVIDERS[name]
    key = os.getenv(env, "").strip()
    if not key:
        return [f"(skipped: {env} is empty)"]
    headers, params = {}, {}
    if auth == "bearer":
        headers["Authorization"] = f"Bearer {key}"
    else:
        params["key"] = key
    r = httpx.get(url, headers=headers, params=params, timeout=20)
    r.raise_for_status()
    body = r.json()
    items = body if isinstance(body, list) else (body.get("data") or body.get("models") or [])
    ids = []
    for m in items:
        if not isinstance(m, dict):
            continue
        mid = m.get("id") or m.get("name", "")
        if name == "gemini":
            mid = mid.removeprefix("models/")
            if "generateContent" not in m.get("supportedGenerationMethods", []):
                continue
        if name == "openrouter" and not mid.endswith(":free"):
            continue
        ids.append(mid)
    return sorted(ids)


def main() -> None:
    wanted = sys.argv[1:] or list(PROVIDERS)
    for name in wanted:
        print(f"\n== {name} ==")
        try:
            for mid in fetch(name):
                print("  ", mid)
        except httpx.HTTPError as e:
            print("   error:", e)


if __name__ == "__main__":
    main()
