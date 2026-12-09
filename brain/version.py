"""The app version lives in one file, VERSION, so the brain, the UI build and the updater agree."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def current(root: Path = ROOT) -> str:
    try:
        return (root / "VERSION").read_text(encoding="utf-8").strip() or "0.0.0"
    except OSError:
        return "0.0.0"
