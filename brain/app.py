"""JARVIS as an app: starts the brain, opens it in its own window (Edge or Chrome app mode, no tabs,
no address bar), and stops the brain when the window is closed.

    python -m brain.app          dry run (nothing on the PC is changed)
    python -m brain.app --live   real actions

If an update was installed the brain exits with code 75; this restarts it and the window reloads itself.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

from brain.serve import HOST, PORT, TOKEN_FILE
from brain.version import ROOT

HOME = Path.home() / ".jarvis"
LOG = HOME / "jarvis.log"
RESTART_CODE = 75


def find_browser() -> str | None:
    """Edge ships with Windows 10/11; Chrome is the second choice."""
    roots = [os.environ.get(k, "") for k in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
    for sub in (("Microsoft", "Edge", "Application", "msedge.exe"), ("Google", "Chrome", "Application", "chrome.exe")):
        for r in roots:
            if r and Path(r, *sub).exists():
                return str(Path(r, *sub))
    return shutil.which("msedge") or shutil.which("chrome") or shutil.which("google-chrome") or shutil.which("chromium")


_LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # a system proxy or VPN must not sit between JARVIS and its own brain


def health_info(timeout: float = 1.0) -> dict | None:
    try:
        with _LOCAL.open(f"http://{HOST}:{PORT}/health", timeout=timeout) as r:
            if r.status != 200:
                return None
            try:
                return json.loads(r.read().decode() or "{}") or {"ok": True}
            except ValueError:
                return {"ok": True}
    except OSError:
        return None


def healthy(timeout: float = 1.0) -> bool:
    return health_info(timeout) is not None


def wrong_brain(info: dict, live: bool) -> str:
    """Why the brain already running is not the one this launcher wants ('' if it is fine)."""
    root = info.get("root")
    if root is None:
        return "an older JARVIS"
    if os.path.normcase(os.path.abspath(root)) != os.path.normcase(str(ROOT)):
        return f"the JARVIS in {root}"
    if bool(info.get("dry_run")) == live:
        return "JARVIS in dry-run mode" if live else "JARVIS (live)"
    return ""


def ask_to_quit(token: str, seconds: float = 12) -> bool:
    req = urllib.request.Request(f"http://{HOST}:{PORT}/quit", method="POST", headers={"x-jarvis-token": token}, data=b"")
    try:
        with _LOCAL.open(req, timeout=3) as r:
            if r.status != 200:
                return False
    except OSError:
        return False
    end = time.time() + seconds
    while time.time() < end:
        if not healthy(0.5):
            time.sleep(0.5)           # let the port be released
            return True
        time.sleep(0.3)
    return False


def wait_ready(proc: subprocess.Popen | None, seconds: float = 40) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        if healthy():
            return True
        if proc is not None and proc.poll() is not None:
            return False
        time.sleep(0.3)
    return False


def start_brain(live: bool) -> subprocess.Popen:
    HOME.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "JARVIS_DRY_RUN": "0" if live else "1", "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1",
           "JARVIS_PARENT_PID": str(os.getpid())}
    log = open(LOG, "ab")   # noqa: SIM115  (kept open for the life of the brain process)
    log.write(f"\n--- {time.strftime('%Y-%m-%d %H:%M:%S')} start ({'live' if live else 'dry run'}) ---\n".encode())
    log.flush()
    return subprocess.Popen([sys.executable, "-m", "brain.serve"], cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)


def window_command(browser: str, url: str) -> list[str]:
    return [browser, f"--app={url}", f"--user-data-dir={HOME / 'window'}", "--window-size=1360,860",
            "--no-first-run", "--no-default-browser-check", "--disable-features=Translate"]


def startup_dir() -> Path:
    return Path(os.environ.get("APPDATA", str(Path.home()))) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def shortcut_script(link: Path, target: Path, icon: Path, workdir: Path) -> str:
    """PowerShell that creates a .lnk (a Windows shortcut needs COM; there is no pure-Python way)."""
    q = lambda p: str(p).replace("'", "''")   # noqa: E731  (single quotes are doubled inside PowerShell strings)
    return ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%s'); $s.TargetPath='%s'; $s.WorkingDirectory='%s'; "
            "$s.IconLocation='%s'; $s.WindowStyle=7; $s.Save()" % (q(link), q(target), q(workdir), q(icon)))


def set_autostart(on: bool, live: bool = False) -> str:
    link = startup_dir() / "JARVIS.lnk"
    if not on:
        link.unlink(missing_ok=True)
        return "JARVIS will no longer start with Windows."
    if os.name != "nt":
        return "Autostart is only available on Windows."
    link.parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(["powershell", "-NoProfile", "-Command", shortcut_script(link, ROOT / ("JARVIS-live.cmd" if live else "JARVIS.cmd"), ROOT / "assets" / "jarvis.ico", ROOT)],
                       capture_output=True, text=True, check=False)
    mode = "with real PC control" if live else "in safe dry-run mode"
    return f"JARVIS will start with Windows, {mode}." if r.returncode == 0 and link.exists() else f"Could not create the shortcut: {r.stderr.strip()[:200]}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--autostart", choices=["on", "live", "off"], help="start JARVIS when you sign in to Windows")
    ap.add_argument("--live", action="store_true", help="real PC actions (default is a safe dry run)")
    ap.add_argument("--no-window", action="store_true", help="only run the brain")
    args = ap.parse_args(argv)
    if args.autostart:
        print(set_autostart(args.autostart != "off", live=args.autostart == "live" or args.live))
        return 0

    info = health_info()
    other = wrong_brain(info, args.live) if info else ""
    if other:
        # a V9 left running while V10 starts, or "JARVIS" vs "JARVIS (live)": the wrong one would answer silently
        print(f"Closing {other} that is still running...")
        token = TOKEN_FILE.read_text().strip() if TOKEN_FILE.exists() else ""
        if not ask_to_quit(token):
            print(f"{other[0].upper() + other[1:]} is still running. Close its window (or end python.exe in Task Manager), then start again.")
            return 1
        info = None
    already = info is not None
    brain = None if already else start_brain(args.live)
    if not wait_ready(brain):
        print(f"JARVIS brain did not start. Details: {LOG}")
        return 1
    token = TOKEN_FILE.read_text().strip() if TOKEN_FILE.exists() else ""
    url = f"http://{HOST}:{PORT}/#t={token}"
    print(f"JARVIS is running ({'already running' if already else 'dry run' if not args.live else 'LIVE'}). Log: {LOG}")

    stop = threading.Event()
    win = None
    browser = None if args.no_window else find_browser()
    if browser:
        win = subprocess.Popen(window_command(browser, url))
    elif not args.no_window:
        import webbrowser
        print("Edge/Chrome not found, opening your default browser instead.")
        webbrowser.open(url)

    if win is not None:
        started = time.time()

        def watch() -> None:
            win.wait()
            if time.time() - started > 5:      # a real close, not Edge handing over to another window
                stop.set()
        threading.Thread(target=watch, daemon=True).start()

    if brain is None:
        return 0
    try:
        while not stop.is_set():
            code = brain.poll()
            if code is None:
                time.sleep(0.5)
                continue
            if code == RESTART_CODE:               # an update was installed
                print("Update installed, restarting…")
                brain = start_brain(args.live)
                if not wait_ready(brain):
                    print(f"The new version did not start. Details: {LOG}")
                    return 1
                continue
            print(f"The brain stopped (code {code}). Details: {LOG}")
            return code or 0
    except KeyboardInterrupt:
        pass
    brain.terminate()
    try:
        brain.wait(8)
    except subprocess.TimeoutExpired:
        brain.kill()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
