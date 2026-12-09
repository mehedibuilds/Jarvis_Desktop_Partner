# JARVIS user guide

The full manual: commands, voice, memory, safety, testing. The short version is in the main README.

A personal voice assistant for my Windows PC. I talk to it in Bangla, it opens apps, changes
the volume, locks or shuts down the PC, and shows what its agents are doing on screen. It runs
on free LLM tiers, and a plain-code permission engine (not a model) decides what is allowed.

Status: working in tests on Linux. Not yet run on a real Windows PC. See "Not verified yet" below.

## What it does

- **Reflex commands, no AI call:** `PC lock koro`, `volume 30 koro`, `porer gaan`,
  `vs code ar chrome khulo`, `30 minute pore pc off koro`, `cancel`. The same works in spoken
  Bangla ("ভলিউম ত্রিশ করো").
- **Anything else** goes to an LLM, which calls the same tools.
- **13 PC tools** over MCP: lock, sleep, shutdown and restart with a countdown, cancel, volume,
  mute, media keys, open allowed apps, focus a window, list windows, system status.
- **Safe shutdown:** it refuses if a window looks unsaved, then gives a countdown you can cancel.
- **Permission tiers T0 to T4** in `config/tiers.yaml`. Unknown tools are treated as high-risk.
  Every decision goes to `data/audit.jsonl` with the arguments hashed.
- **Free-tier router:** roles (`fast`, `smart`, `long`, `private`) map to chains of providers.
  If one is rate-limited, the next one answers.
- **Desktop app** (Tauri + React): an orb, a live map of the agents, tool-call strips, an
  approval card, Settings for keys and models, and a demo mode for screen recordings.

## The interface

All on-screen text is English; JARVIS speaks to you in Bangla. The dashboard has three columns: **Agents House** on the left (Research & Intelligence, SEO & Growth, Sara, AI Engineering), the orb with the mic and live PC gauges (CPU, GPU, RAM, storage) in the middle, and the **Intelligence Hub** on the right (Mission Control, Live Activity, Safety & Approvals, System Health & AI Providers). Click any room or card for details. The bar at the bottom ("One Conversation") takes typed messages and toggles voice. Approvals pop up in the middle of the screen.

The dashboard moves, and every movement means something. When the brain connects, the orb and the small brain icon above it grow brighter. Each room shows a person at work; the room of an agent that is working turns bright, shows a WORKING tag and its task, and a pulse of light travels along the line from the orb to that room. The Hub cards glow for real activity only: Live Activity while JARVIS works, Safety & Approvals in amber while an approval waits, Mission Control while a request runs. With reduced motion switched on in Windows everything holds still.

Honest status: the four agents are not built yet and say "Planned" or "Not connected". A backend lights a room by publishing `{"type": "agent.state", "data": {"id": "sara", "state": "working", "task": "..."}}` (and `state: "idle"` when done, or lists `agents` in `hello`); the demo mode simulates it. Hub cards and gauges show real data (requests, tool calls, approvals, providers, PC load); where a reading does not exist they say "No data".

## Character, voice and checks

JARVIS speaks as a calm, formal butler and calls you "sir" (change it in Settings: "Call me"). Spoken language is Bangla or British English (Settings: "JARVIS speaks"); everything on screen is English. A short greeting plays when voice turns on.

- `JARVIS-Doctor.cmd` checks this PC and names exactly what is wrong (it tests every compiled package one by one, so Windows Application Control blocks are listed all at once). `JARVIS-Doctor.cmd repair` tries older versions of blocked packages. The report is saved to `%USERPROFILE%\.jarvis\doctor.txt`.
- `JARVIS-Autostart.cmd` starts JARVIS when you sign in to Windows (`off` to undo).

## Memory

On first start JARVIS is told who built it from `config/owner.yaml` (edit that file to describe yourself before the first start; it is read once, and what you delete in Settings stays deleted). JARVIS saves lasting things you tell it (name, how to address you, projects, preferences) in a small SQLite file at `%USERPROFILE%\.jarvis\memory.db`. About 200 tokens of it ride along with each request; the rest is found with the `search_memory` tool. You can add, delete or clear everything in Settings, Memory. Only things you said are saved; passwords, keys and card numbers are refused. Search uses SQLite FTS5 and falls back to basic search if your Python lacks it (JARVIS-Doctor tells you which).

## Voice

JARVIS answers only when you call it, like Hey Siri: say "Jarvis, open Chrome", "open Chrome, Jarvis" or just "Jarvis" (it replies "Yes, sir?"). After a reply it keeps listening for 25 seconds so follow-ups need no name. Holding Space always counts as calling it. Both are in Settings. The name is found in the transcript, so every sentence you say still goes to speech recognition (it is only ignored afterwards); hold Space if you want to save free-tier quota.

Voice is the main way to use it. A text box exists, but it is hidden by default.

- **Hearing:** Gemini audio first (it reads Bangla far better), Groq Whisper as the backup.
  Plain Whisper is weak at Bangla. If one says "rate limit" it is skipped for 10 minutes.
  Settings has a switch if you want to compare. Needs a Gemini or a Groq key.
- **Speaking:** Edge voice first (free, no quota, `bn-BD`), Gemini TTS as the backup (its free tier
  is only a few requests a day, so it is kept in reserve and gets the whole reply in one request).
  Replies are cached in `~/.jarvis/tts_cache` so a repeated reply costs nothing.
- **Hands-free** (it notices when you talk; you can interrupt it) or **hold Space** to talk.
- **Approvals are never given by voice.** JARVIS tells you one is waiting and you click Allow.
  A high-risk one also needs `yes` typed. A TV or someone nearby cannot approve anything.
- Settings, Voice section: language, voice name, models, backup voice, and a Test voice button.

## Run it on Windows (as an app)

Install Python 3.11 or newer once (`winget install -e --id Python.Python.3.13`). A release zip already contains the built screen, so that is all you need. If you cloned this repository instead, build the screen once first (needs Node 20+): `cd ui; npm install; npm run build`.

1. Unzip (or clone) into a normal folder such as `C:\Users\<you>\Desktop\Jarvis\V4` (never System32).
2. Double-click `JARVIS-Setup.cmd`. It installs what JARVIS needs and puts **JARVIS** on your Desktop.
3. Double-click **JARVIS** on the Desktop. It opens in its own window (Edge, no tabs) and is already signed in.
   It starts in dry run: actions are only printed. **JARVIS (live)** does real actions.
4. Close the window and JARVIS stops. Logs are in `%USERPROFILE%\.jarvis\jarvis.log`.

**Updating:** when you get a new `jarvis-....zip`, open Settings, "App update", choose the zip. JARVIS checks it,
backs up the old version (`%USERPROFILE%\.jarvis\backups`), installs, restarts and reloads by itself. Your keys,
settings and logs stay. If something fails it puts the old version back.

For developers (browser or Tauri shell instead of the app window):

```powershell
cd $HOME\jarvis
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
python -m pytest -q
python -m brain.serve                 # terminal 1
cd ui; npm install; npm run dev       # terminal 2, http://127.0.0.1:1420/ ; token: Get-Content "$HOME\.jarvis\token"
```

In the app, open Settings and add your keys (Gemini, Groq, Cerebras help most). JARVIS picks a model
for each key by itself; you can change it later. Press Test on each key, then Test voice.
Turn voice on and say "ভলিউম ত্রিশ করো". When dry-run looks right, remove `JARVIS_DRY_RUN`.

Keys go to Windows Credential Manager. The app can add or remove a key but never read one back;
it only sees the last 4 characters. A `.env` file still works (see `.env.example`).

For a portfolio video without keys there is a demo mode that replays the same events locally.
It is left out of the normal build on purpose (so it cannot be mistaken for the real thing):
`cd ui; $env:VITE_ENABLE_DEMO="1"; npm run build; npm run preview`, then open `/?demo`.

Start with Windows: `JARVIS-Autostart.cmd` (real PC control, like JARVIS (live)), `JARVIS-Autostart.cmd dry` (safe dry run) or `JARVIS-Autostart.cmd off`.

## How it stays safe

- The server listens on 127.0.0.1 only.
- A web page on another site is refused (Origin check). Any other program needs the token in
  `~/.jarvis/token`, which is sent in the first message and never in the URL.
- Approvals expire after 120 seconds and belong to one request.
- Settings work only for the local app. A future phone relay gets a separate token that cannot
  open Settings.

## Testing

```bash
python -m pytest                       # the brain tests, no API key needed
cd ui && npm test                      # UI tests
npm run build
python scripts/dashboard_e2e.py        # the dashboard in Chromium: lights, keyboard, approval, reduced motion
python scripts/voice_e2e.py            # real brain + real UI + a fake microphone (needs: pip install playwright)
```

`JARVIS_FAKE_VOICE=1 python -m brain.serve` swaps the speech services for offline fakes.

## Not verified yet

- Running on a real Windows PC: volume, lock, app launch, the Tauri shell build, WebView2
  microphone permission, and echo when the speakers are loud.
- Real Gemini, Groq and Edge calls from this code. How well Gemini hears your Bangla, and how the
  Edge voice sounds, is only known after you try it. Check Test voice and say a few commands.
- Free-tier limits change, so check each provider's console.

Still to build: browser control, research and developer agents, the Android app and a
VPS relay for the phone.

## Layout

```
brain/
  graph.py            LangGraph: reflex, plan, gate, approve, execute
  reflex.py, bangla.py   exact commands without an LLM, and Bangla text handling
  policy/             tier decisions and the audit log (no LLM involved)
  llm.py              role-based LiteLLM router over the free providers
  vault.py            keys (OS keyring) and model IDs
  settings_service.py Settings actions: test key, list models, CLI sign-in status
  server.py, serve.py local WebSocket server for the app
  voice/              speech-to-text, text-to-speech, cache, voice turn
  events.py           the event stream every front end listens to
mcp_servers/pc_control/   the PC actions: ctypes layer, actions, MCP server
config/               models.yaml, tiers.yaml, apps.yaml, servers.yaml
ui/                   desktop app (src), Tauri shell (src-tauri), scripts
scripts/list_models.py   prints current model IDs from each provider
```

## Adding a tool

1. Add the function to an MCP server, or add a new server in `config/servers.yaml`.
2. Add its tier to `config/tiers.yaml`. A tool without a tier is treated as high-risk.
3. Add a test.


## Connecting Sara

Sara (your LangGraph agent on the server) can answer JARVIS. On the server, set `SARA_API_TOKEN` (24+ characters) in Sara's `.env`; Sara then listens on `127.0.0.1:8770`. Put nginx with HTTPS in front of it, then open Settings > Sara in JARVIS and enter the address and token. Say "Jarvis, ask Sara ..." and her answer comes back. While she works, her room in Agents House lights up. The token is kept in the Windows credential store, never in `settings.json`, logs or events.
