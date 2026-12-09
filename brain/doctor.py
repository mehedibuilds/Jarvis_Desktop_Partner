"""JARVIS Doctor: checks this PC and says exactly what is wrong. Standard library only, so it runs
even when the JARVIS environment itself is broken.

    python -m brain.doctor            report (also saved to ~/.jarvis/doctor.txt)
    python -m brain.doctor --repair   also try older versions of packages Windows blocked

Why it exists: Windows Application Control can block one compiled file (a .pyd) in a fresh install
while the same package works in an older install. The error names one file at a time, so the
Doctor tries every compiled package on its own and lists all of them at once."""
from __future__ import annotations

import json
import os
import platform
import re
import socket
import subprocess
import sys
import urllib.request
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOME = Path(os.environ.get("JARVIS_HOME", Path.home() / ".jarvis"))

# import name -> pip distribution name, for every compiled package JARVIS pulls in
NATIVE: dict[str, str] = {
    "pydantic_core": "pydantic-core", "uuid_utils": "uuid-utils", "orjson": "orjson", "rpds": "rpds-py",
    "ormsgpack": "ormsgpack", "jiter": "jiter", "tiktoken": "tiktoken", "tokenizers": "tokenizers",
    "regex": "regex", "yaml": "pyyaml", "psutil": "psutil", "websockets": "websockets",
    "multidict": "multidict", "yarl": "yarl", "frozenlist": "frozenlist", "propcache": "propcache",
    "aiohttp": "aiohttp", "cryptography": "cryptography", "cffi": "cffi", "markupsafe": "markupsafe",
    "zstandard": "zstandard", "xxhash": "xxhash", "fastuuid": "fastuuid", "charset_normalizer": "charset-normalizer",
}
STACK = ["brain.graph", "brain.server", "brain.serve", "mcp_servers.pc_control.server", "edge_tts"]
HOSTS = {"Gemini": "generativelanguage.googleapis.com", "Groq": "api.groq.com", "Edge voice": "speech.platform.bing.com"}

BLOCK_HINTS = ("application control", "blocked this file", "winerror 4551", "4551", "smart app control")


@dataclass
class Check:
    name: str
    status: str      # ok | warn | fail
    detail: str = ""


def classify(output: str, code: int) -> tuple[str, str]:
    """Turn the result of `python -c "import x"` into (status, detail)."""
    if code == 0:
        return "ok", ""
    low = output.lower()
    if any(h in low for h in BLOCK_HINTS):
        return "blocked", "Windows Application Control blocked this file"
    if "no module named" in low:
        return "missing", "not installed"
    last = [ln for ln in output.strip().splitlines() if ln.strip()]
    return "error", (last[-1] if last else f"exit code {code}")[:200]


def try_import(py: str, module: str, cwd: Path = ROOT) -> tuple[str, str]:
    try:
        p = subprocess.run([py, "-I", "-c", f"import {module}"], cwd=cwd, capture_output=True, text=True,
                           timeout=90, check=False, env={**os.environ, "PYTHONPATH": str(cwd)})
    except (OSError, subprocess.TimeoutExpired) as e:
        return "error", type(e).__name__
    return classify(p.stderr + p.stdout, p.returncode)


def venv_python() -> str:
    for rel in (".venv/Scripts/python.exe", ".venv/bin/python"):
        p = ROOT / rel
        if p.exists():
            return str(p)
    return sys.executable


def check_native(py: str) -> list[Check]:
    out = []
    for mod in NATIVE:
        status, detail = try_import(py, mod)
        if status != "ok":
            out.append(Check(f"package {mod}", "fail", f"{status}: {detail}"))
    if not out:
        out.append(Check("compiled packages", "ok", f"all {len(NATIVE)} load"))
    return out


def check_stack(py: str) -> list[Check]:
    out = []
    for mod in STACK:
        status, detail = try_import(py, mod)
        out.append(Check(f"import {mod}", "ok" if status == "ok" else "fail", "" if status == "ok" else f"{status}: {detail}"))
    return out


def check_files() -> list[Check]:
    out = []
    for rel, need in (("ui/dist/index.html", "the app page (rebuild or re-unzip)"), ("config/models.yaml", "model list"),
                      ("config/servers.yaml", "tool servers"), ("VERSION", "version marker")):
        out.append(Check(f"file {rel}", "ok" if (ROOT / rel).exists() else "fail", "" if (ROOT / rel).exists() else f"missing: {need}"))
    out.append(Check("version", "ok", (ROOT / "VERSION").read_text().strip() if (ROOT / "VERSION").exists() else "unknown"))
    return out


def check_settings() -> list[Check]:
    f = HOME / "settings.json"
    keys: list[str] = []
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
        keys = sorted(k for k, v in (data.get("keys") or {}).items() if v)
    except (OSError, ValueError):
        pass
    env = ROOT / ".env"
    if env.exists():
        for ln in env.read_text(encoding="utf-8", errors="ignore").splitlines():
            m = re.match(r"\s*([A-Z0-9_]+_API_KEY)\s*=\s*\S+", ln)
            if m:
                keys.append(m.group(1))
    if keys:
        return [Check("API keys", "ok", "found for: " + ", ".join(sorted(set(keys))))]
    return [Check("API keys", "warn", "none found yet; add them in Settings")]


def check_memory() -> list[Check]:
    """Does this Python's SQLite have FTS5, and does it find Bengali words? (memory search relies on it)"""
    import sqlite3
    try:
        import tempfile

        from brain.memory import Memory
        with tempfile.TemporaryDirectory() as d:
            m = Memory(Path(d) / "t.db")
            m.add("আমার নাম মেহেদী")
            found = bool(m.search("মেহেদী"))
            fts = m.fts
            m.close()
    except Exception as e:  # noqa: BLE001
        return [Check("memory", "fail", f"{type(e).__name__}: {e}")]
    detail = f"SQLite {sqlite3.sqlite_version}, " + ("full-text search on" if fts else "no FTS5, using basic search")
    if not found:
        return [Check("memory", "fail", detail + "; Bengali search found nothing")]
    return [Check("memory", "ok" if fts else "warn", detail)]


def check_port() -> list[Check]:
    with socket.socket() as s:
        s.settimeout(0.5)
        busy = s.connect_ex(("127.0.0.1", 8765)) == 0
    if not busy:
        return [Check("port 8765", "ok", "free")]
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open("http://127.0.0.1:8765/health", timeout=2) as r:
            return [Check("port 8765", "ok", f"JARVIS is running (HTTP {r.status})")]
    except OSError:
        return [Check("port 8765", "fail", "something else is using it; close old JARVIS windows")]


def check_network() -> list[Check]:
    out = []
    for name, host in HOSTS.items():
        try:
            socket.create_connection((host, 443), timeout=4).close()
            out.append(Check(f"network {name}", "ok", host))
        except OSError as e:
            out.append(Check(f"network {name}", "fail", f"{host}: {type(e).__name__}"))
    return out


def check_browser() -> list[Check]:
    from brain.app import find_browser  # stdlib-only module part; safe to import here
    b = find_browser()
    return [Check("app window browser", "ok" if b else "fail", b or "Edge or Chrome not found")]


def check_system() -> list[Check]:
    ok = sys.version_info >= (3, 11)
    return [Check("python", "ok" if ok else "fail", f"{platform.python_version()} ({sys.executable})"),
            Check("windows", "ok", platform.platform()),
            Check("install folder", "ok", str(ROOT))]


def dist_versions(py: str, dist: str, limit: int = 8) -> list[str]:
    p = subprocess.run([py, "-m", "pip", "index", "versions", dist], capture_output=True, text=True,
                       timeout=120, check=False)
    m = re.search(r"Available versions:\s*(.+)", p.stdout)
    return [v.strip() for v in m.group(1).split(",")][:limit] if m else []


# Packages other packages are built against a specific version of: swapping them breaks the app, so never auto-repair.
UNREPAIRABLE = {"pydantic_core", "cryptography", "cffi", "tokenizers"}
# What must still import after the swap (the package that actually uses it), so "the .pyd loads" is not mistaken for "the app works".
VERIFY = {"uuid_utils": "langchain_core.utils.uuid", "orjson": "langsmith", "rpds": "jsonschema", "jiter": "pydantic"}


def repair(py: str, blocked: list[str], log=print) -> list[str]:
    """For each blocked module, install the newest older version that Windows lets load AND that the app still accepts."""
    fixed = []
    for mod in blocked:
        dist = NATIVE[mod]
        if mod in UNREPAIRABLE:
            log(f"  {dist}: cannot be swapped safely (other packages need this exact version). Ask Windows to allow it, or use the older install.")
            continue
        log(f"  repairing {dist} ...")
        for ver in dist_versions(py, dist)[1:]:         # [0] is the newest, the one that is blocked
            r = subprocess.run([py, "-m", "pip", "install", "--no-deps", "--force-reinstall", f"{dist}=={ver}"],
                               capture_output=True, text=True, timeout=300, check=False)
            if r.returncode == 0 and try_import(py, mod)[0] == "ok" and try_import(py, VERIFY.get(mod, mod))[0] == "ok":
                log(f"    {dist} {ver} loads")
                fixed.append(f"{dist}=={ver}")
                break
        else:
            log(f"    no older {dist} version works either")
    return fixed


def render(checks: list[Check]) -> str:
    mark = {"ok": "OK  ", "warn": "WARN", "fail": "FAIL"}
    lines = [f"[{mark[c.status]}] {c.name}" + (f": {c.detail}" if c.detail else "") for c in checks]
    bad = [c for c in checks if c.status == "fail"]
    lines.append("")
    lines.append("All good." if not bad and not any(c.status == "warn" for c in checks)
                 else f"{len(bad)} problem(s)." if bad else "Works, with warnings.")
    if any("blocked" in c.detail for c in bad):
        lines.append("Windows Application Control is blocking compiled files. Run:  python -m brain.doctor --repair")
    return "\n".join(lines)


def run(do_repair: bool = False, log=print) -> int:
    py = venv_python()
    checks = check_system() + check_files() + check_native(py)
    blocked = [m for m in NATIVE if any(c.name == f"package {m}" and "blocked" in c.detail for c in checks)]
    if do_repair and blocked:
        log("Trying older versions of blocked packages...")
        repair(py, blocked, log)
        checks = check_system() + check_files() + check_native(py)
    checks += check_stack(py) + check_settings() + check_memory() + check_port() + check_network()
    try:
        checks += check_browser()
    except Exception as e:  # noqa: BLE001  (a report must never crash)
        checks.append(Check("app window browser", "warn", type(e).__name__))
    text = render(checks)
    log(text)
    try:
        HOME.mkdir(parents=True, exist_ok=True)
        (HOME / "doctor.txt").write_text(text, encoding="utf-8")
        log(f"\nSaved to {HOME / 'doctor.txt'}")
    except OSError:
        pass
    return 1 if any(c.status == "fail" for c in checks) else 0


def main() -> None:
    sys.exit(run("--repair" in sys.argv))


if __name__ == "__main__":
    main()
