"""Regenerates the README screenshots from the demo build: python scripts/screenshots.py (needs: pip install playwright, npm install in ui/)."""
import functools, http.server, os, socketserver, subprocess, sys, tempfile, threading
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT = Path(__file__).resolve().parent.parent; out = ROOT / "docs" / "images"
demo = Path(tempfile.mkdtemp())
subprocess.run(["npx", "vite", "build", "--outDir", str(demo), "--emptyOutDir"], cwd=ROOT / "ui", check=True,
               env={**os.environ, "VITE_ENABLE_DEMO": "1"}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
class Q(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
srv = socketserver.TCPServer(("127.0.0.1", 0), functools.partial(Q, directory=str(demo)))
threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{srv.server_address[1]}/?demo"
with sync_playwright() as pw:
    b = pw.chromium.launch()
    p = b.new_context(viewport={"width": 1600, "height": 900}, device_scale_factor=1).new_page()
    p.goto(URL); p.wait_for_selector(".house .room"); p.wait_for_timeout(1500)
    p.screenshot(path=str(out / "dashboard-idle.png"))
    p.fill(".convbar input", "research competitors of Mezora"); p.keyboard.press("Enter")
    p.wait_for_selector(".room.research.light-working", timeout=5000); p.wait_for_timeout(1200)
    p.screenshot(path=str(out / "dashboard-working.png"))
    b.close()
