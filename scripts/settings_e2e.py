"""Settings end to end: real brain + real built UI + Chromium.
Regression for the bug where the key box lost focus every 2 seconds (the drawer re-grabbed focus
on each stats update), so keys could not be typed or pasted.
Run from the repo root:  (cd ui && npm run build) && python scripts/settings_e2e.py"""
import os, pathlib, subprocess, sys, tempfile, time
from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parents[1]
home = pathlib.Path(tempfile.mkdtemp(prefix="jarvis-e2e-settings-"))
env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home), "JARVIS_DRY_RUN": "1",
       "JARVIS_FAKE_VOICE": "1", "PYTHONIOENCODING": "utf-8"}
brain = subprocess.Popen([sys.executable, "-m", "brain.serve"], cwd=ROOT, env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
web = subprocess.Popen(["npx", "vite", "preview", "--port", "1420", "--strictPort", "--host", "127.0.0.1"],
                       cwd=ROOT / "ui", stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
failed = []

def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond: failed.append(msg)

KEY = "gsk_TestKeyForTypingCheck1234"
try:
    token_file = home / ".jarvis" / "token"
    for _ in range(80):
        if token_file.exists() and token_file.read_text().strip(): break
        time.sleep(0.25)
    time.sleep(1.5)
    token = token_file.read_text().strip()
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_context(viewport={"width": 1360, "height": 820}).new_page()
        page.goto("http://127.0.0.1:1420/")
        page.wait_for_selector(".gate input"); page.fill(".gate input", token); page.click(".gate button")
        page.wait_for_selector(".chip-s.online")
        page.click("text=Settings")
        box = page.locator('input[aria-label="groq API key"]')
        box.wait_for()
        box.click()
        for ch in KEY:                       # about 5 s: spans two stats updates and one settings refresh
            page.keyboard.type(ch); time.sleep(0.18)
        check(box.input_value() == KEY, "all typed characters stay in the key box (focus is not stolen)")
        check(page.evaluate("document.activeElement && document.activeElement.getAttribute('aria-label')") == "groq API key",
              "key box still has focus after 5 seconds")
        page.click("form.addkey >> nth=0 >> button")
        page.wait_for_selector("text=1 key")
        check(page.locator(".kmask").first.inner_text().endswith("1234"), "key is stored and shown only as last 4 characters")
        check(KEY not in page.content(), "the key text is nowhere in the page")
        # memory: add, see, refuse a secret, delete, and it survives reopening Settings
        mem = page.locator('input[aria-label="New memory"]')
        base = page.locator(".memlist li").count()      # the owner profile is seeded on first start
        check(base >= 1, f"owner profile is already known ({base} facts)")
        mem.scroll_into_view_if_needed(); mem.fill("Name is Mehedi")
        page.click(".memadd button")
        page.wait_for_selector(".memlist li")
        check("Name is Mehedi" in page.locator(".memlist").inner_text(), "memory added from Settings shows in the list")
        mem.fill("my password is hunter2"); page.click(".memadd button")
        page.wait_for_selector("text=I do not store those")
        check(page.locator(".memlist li").count() == base + 1, "a password-like memory is refused and not listed")
        page.keyboard.press("Escape"); page.wait_for_selector(".drawer", state="detached")
        page.click("text=Settings"); page.wait_for_selector(".memlist li")
        check(page.locator(".memlist li").count() == base + 1, "memory is still there after reopening Settings")
        page.locator(".memlist li:has-text('Name is Mehedi') button").click()
        page.wait_for_function(f"document.querySelectorAll('.memlist li').length === {base}")
        check(True, "memory can be deleted")
        # spoken language switch is saved
        sel = page.locator("label.field:has-text('JARVIS speaks') select")
        sel.select_option("en"); page.wait_for_timeout(600)
        check(sel.input_value() == "en", "spoken language can be switched to English")
        page.screenshot(path=str(ROOT / "shots-settings.png"))
        # Esc closes, and the page still works afterwards
        page.keyboard.press("Escape")
        page.wait_for_selector(".drawer", state="detached")
        check(True, "Esc closes Settings")
        b.close()
finally:
    brain.terminate(); web.terminate()
sys.exit(1 if failed else 0)
