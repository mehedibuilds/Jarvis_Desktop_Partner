# Contributing

Thanks for looking. A few things that keep the project safe and easy to work on.

## Setup

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
python -m pytest -q
cd ui; npm install; npm test
```

The tests need no API keys.

## Rules of thumb

- **A new tool needs a tier.** Add it to `config/tiers.yaml`. A tool without one is treated as high-risk, so it will ask for a tap every time.
- **Text that came from outside is untrusted.** If a tool returns content JARVIS did not write (web pages, files, another agent), mark it `taints: true` so risky actions are blocked afterwards.
- **No secrets in events, logs or settings files.** Keys go through `brain/vault.py` only.
- **The dashboard shows real state only.** If something has no data, it says "No data".
- Keep pull requests small and add a test with the change.
