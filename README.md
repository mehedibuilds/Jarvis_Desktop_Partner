# JARVIS Desktop Partner

**A voice-first Windows assistant whose AI model can never approve its own actions. Your voice can ask. Only your click can approve anything risky.**

![A shutdown request waits for a click: the dashboard in demo mode](docs/images/demo.gif)

<sub>Demo mode (simulated events, no keys needed): a risky request stops at an approval card and only runs after a click.</sub>

**Real run, not a simulation:** [watch the 40 second voice demo](docs/demo.mp4) (hands-free, Bangla and English, live tool calls on the dashboard).

![license](https://img.shields.io/badge/license-MIT-blue) ![python](https://img.shields.io/badge/python-3.11%2B-3776ab) ![platform](https://img.shields.io/badge/platform-Windows-0078d4) ![cost](https://img.shields.io/badge/running%20cost-%240-2ea44f)

It works in any language you give it, and ships with Bangla. Say "Jarvis, ভলিউম ত্রিশ করো" and the volume changes. Say "Jarvis, open VS Code and Chrome" and both open. Say "shut the PC down in 30 minutes" and it counts down, refuses if a window has unsaved work, and waits for you to click Allow.

I built it because voice agents have a problem text agents do not: anyone, or anything, in the room can talk. A YouTube video, a TV or a visitor can say "Hey Jarvis, shut down". So the model here only proposes. Plain Python code and your mouse click decide.

## Why it is different

- **The model cannot approve anything.** Every tool call goes through a small rules engine with five tiers, from "just do it" to "never". A tool with no tier is treated as high-risk.
- **Approvals are a click, never a voice command.** Risky actions (shutdown, restart) wait for a tap on the approval card. Nobody can approve one by speaking.
- **Outside text locks the risky tools.** After the session reads a web page, a window title or another agent's answer, high-risk actions are blocked and reversible ones need a tap. A hidden "ignore previous instructions" line cannot reach them.
- **Costs nothing to run.** A router maps roles to chains of free tiers (Groq, Cerebras, Gemini, NVIDIA NIM, OpenRouter), with an optional local Ollama model. When one is rate limited the next answers.
- **Common commands skip the model.** "Lock the PC", "volume 30", "next song" are matched exactly and run in milliseconds, with no API call.
- **Windows native.** 13 PC-control tools over MCP, an unsaved-work check before shutdown, and keys kept in Windows Credential Manager. The app can add or remove a key but never read one back.

Read what it does **not** protect against in [THREAT_MODEL.md](THREAT_MODEL.md). Low-risk actions such as volume, lock and opening an allowed app still run on voice alone, which is why owner voice authentication is on the roadmap.

## Quick start

You need Windows 10 or 11, Python 3.11+, and one free API key (Gemini or Groq is enough to start).

```powershell
git clone https://github.com/mehedibuilds/Jarvis_Desktop_Partner.git
cd Jarvis_Desktop_Partner
cd ui; npm install; npm run build; cd ..     # builds the screen once (Node 20+)
.\JARVIS-Setup.cmd                           # creates a private venv and a Desktop shortcut
```

Then open **JARVIS** from the Desktop, go to Settings, paste a key, and press Test. It starts in **dry run**, which only prints what it would do. Use **JARVIS (live)** when you trust it.

No Node installed? Use a release zip instead, where the screen is already built. The full manual is in [docs/guide.md](docs/guide.md).

## How it works

```mermaid
flowchart LR
    V[Voice or text] --> R{Reflex match?}
    R -- yes --> G
    R -- no --> P[Plan with an LLM]
    P --> G[Policy gate<br/>tiers T0 to T4]
    G -- allowed --> E[Run tool over MCP]
    G -- needs a tap --> A[Approval card<br/>click Allow]
    A --> E
    G -- forbidden --> X[Blocked and logged]
    E --> O[Events to the dashboard]
```

The brain is a LangGraph (`reflex → plan → gate → approve → execute`) behind a local WebSocket. The dashboard is React and shows only what the brain really reports. More in [docs/architecture.md](docs/architecture.md).

## The agents

![Dashboard in demo mode, with the Research agent working](docs/images/dashboard-working.png)

| Agent | Status |
| --- | --- |
| PC control (volume, lock, apps, windows, shutdown) | Working, 13 tools |
| Sara (a LangGraph companion agent on a server) | Connected through a small authenticated API |
| Research and Intelligence | Planned |
| SEO and Growth | Planned |
| AI Engineering and Model Intelligence | Planned |

A room on the dashboard lights up only when its agent publishes a real `agent.state` event. Anything not built says "Planned". No fake activity.

## Safety model

| Tier | Meaning | Example |
| --- | --- | --- |
| T0 | Read only, runs automatically | system status |
| T1 | Reversible, runs and is logged | volume, open an app |
| T2 | Consequential, needs a tap | shutdown with a countdown |
| T3 | High risk, needs a tap and a typed `yes`, blocked after reading web or email content | forced shutdown |
| T4 | Forbidden, always denied | exporting secrets |

The server listens on `127.0.0.1` only, checks the Origin header, and expects a token that is never put in a URL. Every decision is written to an audit log with the arguments hashed.

## Honest status

Version 0.11. The brain, policy engine, voice pipeline and dashboard have 349 Python tests and 48 UI tests, plus browser end-to-end checks on a demo build. Real behaviour on a Windows PC is only partly verified: volume, lock, app launch, microphone permission and echo with loud speakers need more time on real machines. Free tiers change their limits often, so check each provider's console. Details are in the guide.

## Roadmap

- [ ] Voice authentication, so only the owner's voice can act (speaker verification, run in shadow mode first)
- [ ] Browser control for the Research and SEO agents
- [ ] Android companion and a phone relay
- [ ] Faster first response (streaming plan, warm connections)

## Project layout

```
brain/                 LangGraph, policy engine, LLM router, voice, local server
mcp_servers/pc_control/  the PC actions, exposed over MCP
config/                models, tool tiers, allowed apps
ui/                    React dashboard and the Tauri shell
tests/  scripts/       unit tests and end-to-end checks
docs/                  guide and architecture
```

## Contributing

Issues and pull requests are welcome. To add a tool, put it in an MCP server, give it a tier in `config/tiers.yaml`, and add a test. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT. See [LICENSE](LICENSE).
