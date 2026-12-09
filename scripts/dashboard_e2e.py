"""Dashboard behaviour in a real browser, on the in-page demo build (no brain needed).
Run from the repo root:  python scripts/dashboard_e2e.py [outdir]
It builds a temporary demo copy of the UI (VITE_ENABLE_DEMO=1) so the shipped build stays demo-free."""
import functools
import http.server
import os
import socketserver
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
out = Path(sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp())
out.mkdir(parents=True, exist_ok=True)
demo = Path(tempfile.mkdtemp())
subprocess.run(["npx", "vite", "build", "--outDir", str(demo), "--emptyOutDir"], cwd=ROOT / "ui", check=True,
               env={**os.environ, "VITE_ENABLE_DEMO": "1"}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args, **kwargs):
        pass


handler = functools.partial(Quiet, directory=str(demo))
srv = socketserver.TCPServer(("127.0.0.1", 0), handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{srv.server_address[1]}/?demo"

bad = 0
def check(ok, msg):
    global bad
    print(("ok   " if ok else "FAIL ") + msg)
    bad += 0 if ok else 1

with sync_playwright() as pw:
    b = pw.chromium.launch()
    errors: list[str] = []

    def page(w=1600, h=900, **ctx):
        c = b.new_context(viewport={"width": w, "height": h}, **ctx)
        p = c.new_page()
        p.on("pageerror", lambda e: errors.append(str(e)))
        p.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        p.goto(URL)
        p.wait_for_selector(".house .room")
        p.wait_for_timeout(1200)
        return p

    # layout at three sizes
    for w, h in [(1600, 900), (1280, 720), (420, 900)]:
        p = page(w, h)
        over = p.evaluate("document.documentElement.scrollWidth - innerWidth")
        check(over <= 1, f"no sideways scroll at {w}x{h}")
        check(p.locator(".room").count() == 4 and p.locator(".hcard").count() == 4, f"4 rooms and 4 hub cards at {w}x{h}")
        p.screenshot(path=str(out / f"dash-{w}.png"), full_page=w < 600)
        p.context.close()

    # a working room lights up, names its task, and its link carries a pulse; then it settles
    p = page()
    check(p.locator(".room.light-working").count() == 0, "no room is lit while nothing is working")
    p.fill(".convbar input", "research competitors of Mezora"); p.keyboard.press("Enter")
    p.wait_for_selector(".room.research.light-working", timeout=4000)
    check(p.locator(".room.light-working").count() == 1, "exactly the research room is lit")
    check("Researching" in p.locator(".room.research").inner_text(), "the room shows what it is doing")
    check(p.locator(".link.hot").count() >= 1, "a connection line carries a pulse")
    check(p.locator(".hcard.activity.lit-active").count() == 1, "Live Activity glows while JARVIS works")
    p.wait_for_selector(".room.light-working", state="detached", timeout=12000)
    check(True, "the room goes back to dim when the agent is done")

    # keyboard: a room opens with Enter, Escape closes, focus returns
    p.focus(".room.sara"); p.keyboard.press("Enter")
    p.wait_for_selector(".drawer")
    p.keyboard.press("Escape"); p.wait_for_selector(".drawer", state="detached")
    check(p.evaluate("document.activeElement.classList.contains('sara')"), "focus returns to the room after closing")

    # drawer keeps focus where the keyboard user put it (it used to jump back on every update)
    p.click(".hcard.system"); p.wait_for_selector(".drawer .linkbtn")
    p.focus(".drawer .linkbtn"); p.wait_for_timeout(3500)
    check(p.evaluate("document.activeElement.classList.contains('linkbtn')"), "focus stays on the control while stats update")
    check(p.evaluate("document.querySelector('.core').hasAttribute('inert')"), "the dashboard behind an open drawer is inert")
    p.mouse.click(5, 450); p.wait_for_selector(".drawer", state="detached")
    check(True, "clicking the dim backdrop closes the drawer")

    # approval overlay: safe answer is focused, background is inert, answering clears it
    p.fill(".convbar input", "ajke kaj shesh, ek ghonta pore pc ta bondho kore dio"); p.keyboard.press("Enter")
    p.wait_for_selector(".approval-layer .approval", timeout=8000)
    check(p.evaluate("document.activeElement.classList.contains('deny')"), "Deny has focus when an approval appears")
    check(p.locator(".hcard.safety.lit-alert").count() == 1, "Safety & Approvals glows amber while waiting")
    p.click(".approval .deny"); p.wait_for_selector(".approval-layer", state="detached")
    check(True, "answering closes the approval")
    p.context.close()

    # connection lines follow a scrolling column
    p = page(1440, 600)
    d0 = p.evaluate("[...document.querySelectorAll('.links .link .base')].map(n => n.getAttribute('d')).join('|')")
    p.evaluate("document.querySelector('.hub-col').scrollTop = 200"); p.wait_for_timeout(400)
    d1 = p.evaluate("[...document.querySelectorAll('.links .link .base')].map(n => n.getAttribute('d')).join('|')")
    can = p.evaluate("document.querySelector('.hub-col').scrollHeight > document.querySelector('.hub-col').clientHeight")
    check((not can) or d0 != d1, "lines are redrawn when the hub column scrolls")
    p.context.close()

    # reduced motion: the orb is still drawn and nothing animates
    p = page(reduced_motion="reduce")
    centre = p.evaluate("""() => { const c = document.querySelector('canvas.orb'); const g = c.getContext('2d');
        const d = g.getImageData(Math.floor(c.width / 2), Math.floor(c.height / 2), 1, 1).data; return d[3]; }""")
    check(centre > 0, "the orb is visible with reduced motion")
    check(p.evaluate("getComputedStyle(document.querySelector('.room .p-bob')).animationName") == "none", "room animations are off with reduced motion")
    p.context.close()

    b.close()

check(not errors, f"no console or page errors ({errors[:3]})")
print("PASS" if not bad else f"{bad} FAILED")
sys.exit(1 if bad else 0)
