# Threat model

JARVIS controls a real PC, so it is worth being exact about what it defends against and what it does not. This is the honest version.

## The rule

The language model proposes actions. A rules engine written in plain Python (`brain/policy/engine.py`, tiers in `config/tiers.yaml`) decides what is allowed. The model never sees the rules as something it can edit or argue with, and it has no tool that approves anything.

| Tier | Meaning | What happens |
| --- | --- | --- |
| T0 | Read only | Runs automatically |
| T1 | Reversible | Runs and is logged. Needs a tap if the session read outside content |
| T2 | Consequential | Needs a tap |
| T3 | High risk | Needs a tap and a typed `yes`. Blocked if the session read outside content |
| T4 | Forbidden | Always denied |

A tool that is missing from `tiers.yaml` is treated as T3. Arguments can raise a tier (a forced shutdown becomes T3).

## What it defends against

| Threat | Defence |
| --- | --- |
| The model is tricked into a dangerous action by text in a web page, file or another agent | Tools that return outside text are marked `taints: true`. After one runs, T3 is blocked and T1 needs a tap for the rest of that request |
| Someone speaks an approval ("yes, shut down") | Approvals are only accepted from the UI as a click. A high-risk one also needs `yes` typed. Voice cannot approve |
| An approval is reused or answered late | Approvals expire after 120 seconds and belong to one request |
| A website in the browser talks to the local server | The server listens on `127.0.0.1` only, checks the Origin header, and needs a token that is sent in the first message and never put in a URL |
| A remote client (planned phone relay) changes settings or approves | Remote scope cannot open Settings and cannot approve. This is enforced in the server and covered by tests |
| A secret leaks to the screen, logs or events | Keys and the Sara token live in the OS credential store. The UI only sees the last four characters. The audit log stores hashed arguments |
| The model saves a secret into memory | The memory store refuses keys, passwords and card numbers (pattern and Luhn check) |
| The model opens any program | Only apps listed in `config/apps.yaml` can be launched |

## What it does not defend against

- **Anyone who can speak to the PC.** T1 actions (volume, lock, open an allowed app, media keys) run without a tap. A voice from a TV, a video or a person in the room can trigger them if the wake name is recognised. Owner voice authentication is planned. Until it ships, treat voice as unauthenticated.
- **Speech recognition mistakes.** A misheard command is still a command, and it goes through the same tiers.
- **A compromised PC or user account.** If malware already runs as you, it can read the token file and talk to the local server.
- **A malicious MCP server you install yourself.** Servers listed in `config/servers.yaml` run with your rights. The tiers apply to tool names, so a new server must be reviewed and its tools added to `tiers.yaml`.
- **You approving a bad action.** The approval card shows the action. If you click Allow, it runs.
- **Model providers.** Free-tier providers receive what you say to the model. The `private` role is local only (Ollama) for that reason.
- **Not yet verified on real Windows machines.** Volume, lock, app launch and microphone behaviour need more testing on real hardware.

## Reporting a problem

Open a GitHub issue for ordinary bugs. For anything that lets the model approve an action or bypass the tiers, please open a private security advisory on the repository instead of a public issue.
