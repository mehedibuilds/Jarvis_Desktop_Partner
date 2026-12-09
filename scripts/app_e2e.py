"""The app end to end, including an in-app update.
Starts the launcher (brain only, no browser window), opens the app page in Chromium exactly like the
launcher does (/#t=TOKEN), uploads a newer release zip in Settings, and checks that the brain restarts
on the new code and the page reloads itself to the new version.
Run from the repo root:  (cd ui && npm run build) && python scripts/app_e2e.py"""
import os, pathlib, shutil, subprocess, sys, tempfile, time, zipfile
from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parents[1]
work = pathlib.Path(tempfile.mkdtemp(prefix="jarvis-app-e2e-"))
SKIP = shutil.ignore_patterns("node_modules", ".venv", "data", "__pycache__", "shots*", ".pytest_cache", "target", ".ruff_cache", ".mypy_cache")
failed = []

def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond: failed.append(msg)

installed = work / "installed"            # what the user has: version 0.3.0
shutil.copytree(ROOT, installed, ignore=SKIP)
old_version = (installed / "VERSION").read_text().strip()
new_version = "9.9.9"

release = work / "release"                # what the user is handed: a newer zip
shutil.copytree(ROOT, release, ignore=SKIP)
(release / "VERSION").write_text(new_version)
(release / "ui" / "node_modules").symlink_to(ROOT / "ui" / "node_modules")
subprocess.run(["npm", "run", "build", "--silent"], cwd=release / "ui", check=True, stdout=subprocess.DEVNULL)
(release / "ui" / "node_modules").unlink()
zip_path = work / "jarvis-new.zip"
with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
    for f in release.rglob("*"):
        if f.is_file():
            z.write(f, f.relative_to(release).as_posix())

home = work / "home"; home.mkdir()
env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home), "JARVIS_FAKE_VOICE": "1", "PYTHONIOENCODING": "utf-8"}
launcher = subprocess.Popen([sys.executable, "-m", "brain.app", "--no-window"], cwd=installed, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
try:
    token_file = home / ".jarvis" / "token"
    for _ in range(120):
        if token_file.exists() and token_file.read_text().strip(): break
        time.sleep(0.25)
    time.sleep(2)
    token = token_file.read_text().strip()
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_context(viewport={"width": 1360, "height": 820}).new_page()
        page.goto(f"http://127.0.0.1:8765/#t={token}")
        page.wait_for_selector(".chip-s.online", timeout=15000)
        check(page.locator(".gate").count() == 0, "app opens already signed in (no token box)")
        check("#t=" not in page.url, "token is removed from the address after use")
        page.click("text=Settings")
        page.wait_for_selector("text=App update")
        check(old_version in page.locator(".drawer").inner_text(), f"Settings shows current version {old_version}")
        page.locator('.filebtn input[type=file]').set_input_files(str(zip_path))
        page.wait_for_selector("text=Updated from", timeout=30000)
        check(True, "brain installed the update and said so")
        # the brain restarts on its own, the page reloads itself once it sees the new version
        for _ in range(120):
            time.sleep(0.5)
            try:
                if page.locator(".chip-s.online").count() and page.evaluate("typeof __x === 'undefined'"):
                    page.click("text=Settings", timeout=1500)
                    if new_version in page.locator(".drawer").inner_text(timeout=1500):
                        break
            except Exception:
                pass
        else:
            pass
        page.wait_for_selector("text=App update", timeout=5000)
        check(new_version in page.locator(".drawer").inner_text(), f"after restart the app reports version {new_version}")
        check(page.locator(".chip-s.online").count() == 1, "app is connected again after the restart")
        b.close()
    check((installed / "VERSION").read_text().strip() == new_version, "files on disk are the new version")
    check(any((home / ".jarvis" / "backups").glob("jarvis-*.zip")), "a backup of the old version was kept")
    log = (home / ".jarvis" / "jarvis.log").read_text(errors="replace")
    check(log.count("start (") >= 2, "launcher started the brain twice (initial + after update)")
finally:
    launcher.terminate()
    try: launcher.wait(10)
    except Exception: launcher.kill()
    out = launcher.stdout.read() if launcher.stdout else ""
    import urllib.request
    gone = False
    for _ in range(20):               # the brain must not outlive the launcher (it would hold the port)
        time.sleep(0.5)
        try: urllib.request.urlopen("http://127.0.0.1:8765/health", timeout=1)
        except OSError: gone = True; break
    check(gone, "brain exits when the launcher is gone (no orphan holding the port)")
    if failed: print(out)
sys.exit(1 if failed else 0)
