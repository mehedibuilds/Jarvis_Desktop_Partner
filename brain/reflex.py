"""Reflex mode: exact commands handled with no LLM call.

Only short, unambiguous phrases match; anything else goes to the LLM.
Works for English and Banglish ("volume 30 koro", "vs code ar chrome khulo").
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable

from brain.bangla import has_bangla, to_banglish

MAX_WORDS = 8
PC = r"(?:pc|computer|laptop|system)"


@dataclass
class ReflexPlan:
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)


def _norm(text: str) -> str:
    t = to_banglish(text) if has_bangla(text) else text
    t = t.lower().strip()
    t = re.sub(r"[!?.,।]+$", "", t)
    t = re.sub(r"^(jarvis|hey jarvis|ok jarvis)[, ]*", "", t)
    t = re.sub(r"\b(please|plz|pls|ektu|ekto)\b", " ", t)
    return re.sub(r"\s+", " ", t).strip()


DELAY = re.compile(r"\b(\d{1,4})\s*(seconds?|secs?|s|minutes?|mins?|m|ghontay|ghonta|hours?|hrs?|hr|h)\b")
# Every word a power command may contain. Anything else ("chrome", "cancel the", "gaan", "wifi") means this
# is not a plain power command, so it goes to the LLM instead of risking a shutdown from a misheard sentence.
POWER_VOCAB = {"pc", "computer", "laptop", "system", "ta", "ke", "e", "the", "my", "now", "ekhon", "ekhoni", "zor",
               "force", "in", "after", "pore", "por", "koro", "kor", "kore", "dao", "dio", "den", "jao",
               "shutdown", "shut", "down", "turn", "off", "restart", "reboot", "bondho", "bondo"}


def _delay_seconds(t: str) -> int | None:
    m = DELAY.search(t)
    if not m:
        return None
    n, unit = int(m.group(1)), m.group(2)
    if unit.startswith(("s",)):
        return n
    if unit.startswith(("h", "g")):
        return n * 3600
    return n * 60


def _power(t: str) -> tuple[str, dict[str, Any]] | None:
    """shutdown / restart, only for a sentence made entirely of power words."""
    delay = _delay_seconds(t)
    toks = DELAY.sub(" ", t).split()
    if not toks or any(w not in POWER_VOCAB for w in toks):
        return None
    words = set(toks)
    has_pc = bool(words & {"pc", "computer", "laptop", "system"})
    restart = bool(words & {"restart", "reboot"})
    shut = "shutdown" in words or {"shut", "down"} <= words
    turn_off = ("turn" in words and "off" in words) or bool(words & {"off", "bondho", "bondo"})
    if not (restart or shut or (turn_off and (has_pc or delay is not None))):
        return None
    args: dict[str, Any] = {}
    if delay is not None:
        args["delay_seconds"] = delay
    if "force" in words:
        args["force"] = True   # policy raises this to fingerprint
    return ("restart_pc" if restart else "shutdown_pc", args)


def match(text: str, resolve_app: Callable[[str], Any] | None = None, turn: int = 0) -> ReflexPlan | None:
    t = _norm(text)
    if not t or len(t.split()) > MAX_WORDS:
        return None

    # cancel a pending shutdown. Bare "stop"/"thamo" is NOT here: it is what you say to interrupt JARVIS or the music.
    if re.fullmatch(r"(cancel|batil)( koro| kor)?", t) \
            or re.fullmatch(r"(shutdown|restart)( ta)? (cancel|batil)( koro| kor)?", t):
        return ReflexPlan([("cancel_shutdown", {})])

    # lock: needs the PC, or a command verb, so a stray word is not enough
    if re.fullmatch(rf"({PC} )?lock( {PC})?( koro| kore dao| dao| it)?", t) and (re.search(PC, t) or "lock" == t or "koro" in t or "dao" in t):
        return ReflexPlan([("lock_pc", {})])

    # sleep
    if re.fullmatch(rf"({PC} )?(sleep|ghum)( {PC})?( e| mode e)?( dao| koro| pathao| jao)?", t) and (re.search(PC, t) or re.search(r"koro|dao|pathao|jao", t)):
        return ReflexPlan([("sleep_pc", {})])

    power = _power(t)
    if power:
        return ReflexPlan([power])

    # volume
    m = re.fullmatch(r"(?:volume|sound|awaj)\s*(\d{1,3})\s*%?( koro| kore dao| dao| e dao| set koro)?", t) \
        or re.fullmatch(r"(?:set )?volume (?:to )?(\d{1,3})\s*%?", t)
    if m and int(m.group(1)) <= 100:                     # "volume 300" is not a command: let the LLM ask what was meant
        return ReflexPlan([("set_volume", {"level": int(m.group(1))})])
    if re.fullmatch(r"(volume|sound|awaj) (up|baro|barao|baraw|bariye dao|beshi koro)", t):
        return ReflexPlan([("change_volume", {"delta": 10})])
    if re.fullmatch(r"(volume|sound|awaj) (down|komao|kom koro|komiye dao)", t):
        return ReflexPlan([("change_volume", {"delta": -10})])
    if re.fullmatch(r"(mute|unmute)( koro| kore dao)?", t):
        return ReflexPlan([("toggle_mute", {})])

    # media
    if re.fullmatch(r"(next|porer) (song|gaan|track)( dao| chalao)?", t):
        return ReflexPlan([("media_key", {"action": "next"})])
    if re.fullmatch(r"(previous|prev|ager) (song|gaan|track)( dao| chalao)?", t):
        return ReflexPlan([("media_key", {"action": "previous"})])
    if re.fullmatch(r"(pause|play|resume)( (song|gaan|music))?|gaan (thamao|chalao|bondho koro|pause koro)", t):
        return ReflexPlan([("media_key", {"action": "play_pause"})])

    # open apps: "open vs code and chrome", "vs code ar chrome khulo"
    if resolve_app is not None:
        names = None
        m = re.fullmatch(r"(?:open|start|launch) (.+)", t)
        if m:
            names = m.group(1)
        m = m or re.fullmatch(r"(.+?) (?:khulo|kholo|khule dao|open kore dao|chalu kore dao|open koro|chalu koro|chalao|open)", t)
        if m and names is None:
            names = m.group(1)
        if names:
            parts = [re.sub(r" ?(ta|ti|take)$", "", p.strip()) for p in re.split(r",| ar | and | aar ", names) if p.strip()]
            parts = [p for p in parts if p]
            if parts and all(resolve_app(p) for p in parts):
                return ReflexPlan([("open_app", {"name": p}) for p in parts])
    return None


REPLIES = {
    "lock_pc": "PC locked.",
    "sleep_pc": "Putting the PC to sleep.",
    "cancel_shutdown": "Shutdown cancelled.",
    "toggle_mute": "Mute toggled.",
}


def reply_for(results: list[tuple[str, dict, dict]]) -> str:
    """Short Banglish confirmation built from tool results (no LLM)."""
    lines = []
    for tool, args, res in results:
        if not res.get("ok"):
            if res.get("blocked") == "unsaved_work":
                wins = ", ".join(res.get("windows", []))
                lines.append(f"Stopped: these windows look unsaved: {wins}. "
                             "Save them and ask again, or say 'force shutdown'.")
            elif res.get("message") == "user declined":
                lines.append("Okay, I did not do it.")
            else:
                lines.append(f"Failed: {res.get('message', 'unknown error')}")
            continue
        if tool in REPLIES:
            lines.append(REPLIES[tool])
        elif tool in ("shutdown_pc", "restart_pc"):
            word = "Restart" if tool == "restart_pc" else "Shutdown"
            lines.append(f"{word} in {res.get('delay_seconds')} seconds. Say 'cancel' to stop it.")
        elif tool == "set_volume":
            lines.append(f"Volume set to {res.get('level')}%.")
        elif tool == "change_volume":
            lines.append("Volume up." if args.get("delta", 0) > 0 else "Volume down.")
        elif tool == "media_key":
            lines.append({"next": "Next track.", "previous": "Previous track."}.get(args.get("action"), "Done."))
        elif tool == "open_app":
            name = args.get("name")
            lines.append(f"Opened {name}." if res.get("verified") else
                         f"Started {name}, but its window has not appeared yet.")
        else:
            lines.append(res.get("message", "Done."))
    return " ".join(lines)
