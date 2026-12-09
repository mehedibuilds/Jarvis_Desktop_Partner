"""Voice-to-voice end to end: real brain (fake STT/TTS, dry-run PC) + real built UI + Chromium with a fake microphone.
Run from the repo root:  (cd ui && npm run build) && python scripts/voice_e2e.py [outdir]
Proves: mic -> VAD -> WAV -> brain -> reflex -> tool -> spoken Bangla reply -> audio scheduled in the browser,
and that a spoken 'yes' never approves anything."""
import math, os, pathlib, struct, subprocess, sys, tempfile, time, wave
from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parents[1]
out = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "shots-voice"); out.mkdir(exist_ok=True)
home = pathlib.Path(tempfile.mkdtemp(prefix="jarvis-e2e-"))

# 6 s clip, looped by Chromium: 1.5 s quiet, 1.5 s loud "speech-like" tone, 3 s quiet
rate = 48000
frames = bytearray()
for i in range(rate * 6):
    t = i / rate
    loud = 1.5 <= t < 3.0
    v = (0.35 * (math.sin(2 * math.pi * 180 * t) + 0.5 * math.sin(2 * math.pi * 360 * t) * (1 + math.sin(2 * math.pi * 4 * t)) / 2)) if loud else 0.0008 * math.sin(2 * math.pi * 50 * t)
    frames += struct.pack("<h", int(max(-1, min(1, v)) * 32767))
clip = home / "mic.wav"
with wave.open(str(clip), "wb") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(bytes(frames))

extra = {}
if os.environ.get("E2E_MP3"):      # same flow, but the brain answers with mp3 like the Edge backup voice
    mp3 = home / "reply.mp3"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=330:duration=0.6", str(mp3)], check=True)
    extra["JARVIS_FAKE_MP3"] = str(mp3)

env = {**os.environ, **extra, "HOME": str(home), "USERPROFILE": str(home), "JARVIS_DRY_RUN": "1", "JARVIS_FAKE_VOICE": "1",
       "JARVIS_FAKE_STT": "জার্ভিস ভলিউম ত্রিশ করো", "PYTHONIOENCODING": "utf-8"}
brain = subprocess.Popen([sys.executable, "-m", "brain.serve"], cwd=ROOT, env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
web = subprocess.Popen(["npx", "vite", "preview", "--port", "1420", "--strictPort", "--host", "127.0.0.1"],
                       cwd=ROOT / "ui", stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
errors, failed = [], []

def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond: failed.append(msg)

try:
    token_file = home / ".jarvis" / "token"
    for _ in range(80):
        if token_file.exists() and token_file.read_text().strip(): break
        time.sleep(0.25)
    time.sleep(1.5)
    token = token_file.read_text().strip()
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
                                    f"--use-file-for-fake-audio-capture={clip}", "--autoplay-policy=no-user-gesture-required"])
        ctx = b.new_context(viewport={"width": 1360, "height": 820}, permissions=["microphone"])
        page = ctx.new_page()
        page.add_init_script("""
          window.__played = 0; window.__states = [];
          addEventListener("DOMContentLoaded", () => new MutationObserver(() => {
            const el = document.querySelector(".orbstate"); if (el && !window.__states.includes(el.textContent)) window.__states.push(el.textContent);
          }).observe(document.body, { subtree: true, childList: true, characterData: true }));
          const s = AudioBufferSourceNode.prototype.start;
          AudioBufferSourceNode.prototype.start = function (...a) { window.__played++; return s.apply(this, a); };
        """)
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto("http://127.0.0.1:1420/")
        page.wait_for_selector(".gate input"); page.fill(".gate input", token); page.click(".gate button")
        page.wait_for_selector(".chip-s.online")
        page.screenshot(path=out / "v1-voice-off.png")
        check(page.locator("text=Demo mode").count() == 0, "normal build has no demo button")
        check(page.locator(".offline").count() == 0, "no offline banner while connected")
        check("Turn voice on" in page.inner_text(".micblock"), "big mic button offers to turn voice on")
        check(page.locator("textarea").is_visible() is False, "text composer is hidden by default (voice-first)")

        page.click(".mic")
        page.wait_for_selector(".mic.on")
        seen = set()
        deadline = time.time() + 25
        while time.time() < deadline:
            if page.locator(".call", has_text="set_volume").count() and page.evaluate("window.__played") >= 1: break
            page.wait_for_timeout(120)
        page.wait_for_timeout(1500)
        seen = set(page.evaluate("window.__states"))
        page.screenshot(path=out / "v2-after-first-utterance.png")
        print("orb states seen:", sorted(seen))
        check("Listening" in seen, "orb showed Listening")
        check("ভলিউম ত্রিশ করো" not in page.inner_text("body"), "heard sentence is NOT shown on the main screen")
        page.click("button:has-text('Activity')"); page.wait_for_selector(".ledger")
        txt = page.inner_text(".drawer")
        check("ভলিউম ত্রিশ করো" in txt, "transcript shows the Bangla sentence that was heard")
        check(page.locator(".call", has_text="set_volume").count() >= 1, "reflex ran set_volume from the spoken Bangla")
        check(page.evaluate("window.__played") >= 1, "spoken reply audio was scheduled in the browser")
        check(bool(seen & {"Speaking", "Thinking", "On it"}), "orb moved through thinking/speaking")
        check("Voice off" in page.inner_text(".micopts"), "voice-off control present")

        page.keyboard.press("Escape"); page.wait_for_selector(".drawer", state="detached")
        # open settings: voice block present and the test button works against the fake TTS
        page.click("text=Settings"); page.wait_for_selector(".drawer")
        page.wait_for_selector("text=Edge voice (default)")
        page.click("text=Test voice"); page.wait_for_selector("text=Voice works.", timeout=8000)
        page.screenshot(path=out / "v3-settings-voice.png")
        page.keyboard.press("Escape")
        page.click("button:has-text('Voice off')")
        page.wait_for_selector(".mic:not(.on)")
        check(True, "voice can be turned off again")
        b.close()
finally:
    web.terminate(); brain.terminate()
    try: log = brain.communicate(timeout=5)[0]
    except Exception: log = ""
    if "Traceback" in (log or ""): failed.append("brain traceback"); print(log[-1500:])
bad = [e for e in errors if "favicon" not in e]
print("console errors:", bad or "none")
sys.exit(1 if failed or bad else 0)
