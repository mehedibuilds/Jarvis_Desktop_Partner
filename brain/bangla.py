"""Bangla support for the reflex path and for spoken replies.

Speech-to-text gives Bangla script ("ভলিউম ৩০ করো"); the reflex matcher was written for
Latin Banglish ("volume 30 koro"). `to_banglish` rewrites the first into the second so the
same patterns work. Anything it does not know stays as it is, and then the request simply
goes to the LLM instead of the reflex path.

`speech_for` builds the spoken confirmation in Bangla script, because a Bangla voice reads
Latin Banglish badly.
"""
from __future__ import annotations

import re
from typing import Any

BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
TO_BN_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")

# Multi-word phrases first (matched as plain substrings before tokenising).
PHRASES = {
    "ভিএস কোড": "vscode", "ভি এস কোড": "vscode", "ভিএসকোড": "vscode",
    "ভিজুয়াল স্টুডিও কোড": "vscode", "গুগল ক্রোম": "chrome", "ক্রোম ব্রাউজার": "chrome",
    "খুলে দাও": "khule dao", "খুলে দিন": "khule dao", "ওপেন করে দাও": "open kore dao", "চালু করে দাও": "chalu kore dao",
    "শাট ডাউন": "shutdown", "টার্ন অফ": "turn off", "ফাইল এক্সপ্লোরার": "explorer",
    "হেই জার্ভিস": "jarvis", "ও জার্ভিস": "jarvis", "হে জার্ভিস": "jarvis",
}

WORDS = {
    # actions
    "করো": "koro", "কর": "koro", "করুন": "koro", "কোরো": "koro", "করে": "kore", "দাও": "dao", "দিন": "dao",
    "খুলো": "khulo", "খোলো": "khulo", "খুলুন": "khulo", "খুল": "khulo", "ওপেন": "open", "চালু": "chalu",
    "চালাও": "chalao", "বন্ধ": "bondho", "থামো": "thamo", "থামাও": "thamao", "স্টপ": "stop",
    "বাতিল": "batil", "ক্যান্সেল": "cancel", "বাড়াও": "barao", "বাড়িয়ে": "bariye", "কমাও": "komao",
    "কমিয়ে": "komiye", "বেশি": "beshi", "পাঠাও": "pathao", "যাও": "jao",
    # system
    "পিসি": "pc", "কম্পিউটার": "computer", "ল্যাপটপ": "laptop", "সিস্টেম": "system",
    "লক": "lock", "স্লিপ": "sleep", "ঘুম": "ghum", "ঘুমাও": "ghum", "শাটডাউন": "shutdown",
    "রিস্টার্ট": "restart", "রিবুট": "restart", "ফোর্স": "force", "অফ": "off",
    # audio
    "ভলিউম": "volume", "সাউন্ড": "sound", "আওয়াজ": "awaj", "আপ": "up", "ডাউন": "down",
    "মিউট": "mute", "আনমিউট": "unmute", "গান": "gaan", "গানটা": "gaan", "পরের": "porer", "আগের": "ager",
    "পজ": "pause", "প্লে": "play", "রিজিউম": "resume", "নেক্সট": "next", "প্রিভিয়াস": "previous",
    "মিউজিক": "music", "সং": "song", "ট্র্যাক": "track",
    # apps
    "ক্রোম": "chrome", "নোটপ্যাড": "notepad", "ক্যালকুলেটর": "calculator", "স্পটিফাই": "spotify",
    "টার্মিনাল": "terminal", "এক্সপ্লোরার": "explorer", "সেটিংস": "settings", "ভিএস": "vs", "কোড": "code",
    "ব্রাউজার": "browser", "ব্রাউজারটা": "browser", "ক্রোমটা": "chrome", "নোটপ্যাডটা": "notepad",
    "ক্যালকুলেটরটা": "calculator", "সেটিং": "settings", "পাওয়ারশেল": "powershell", "ফাইলস": "files",
    # time and glue
    "মিনিট": "minute", "মিনিটে": "minute", "ঘণ্টা": "ghonta", "ঘন্টা": "ghonta", "সেকেন্ড": "second",
    "পরে": "pore", "পর": "pore", "আর": "ar", "এবং": "ar", "ও": "ar", "জার্ভিস": "jarvis", "জারভিস": "jarvis",
    "শতাংশ": "%", "পার্সেন্ট": "%", "পারসেন্ট": "%",
}

_ONES = ["শূন্য", "এক", "দুই", "তিন", "চার", "পাঁচ", "ছয়", "সাত", "আট", "নয়", "দশ", "এগারো", "বারো", "তেরো",
         "চৌদ্দ", "পনেরো", "ষোলো", "সতেরো", "আঠারো", "উনিশ", "বিশ"]
NUMBERS: dict[str, str] = {w: str(i) for i, w in enumerate(_ONES)}
NUMBERS.update({
    "পাঁচিশ": "25", "পঁচিশ": "25", "ত্রিশ": "30", "চল্লিশ": "40", "পঞ্চাশ": "50", "ষাট": "60", "সত্তর": "70",
    "আশি": "80", "নব্বই": "90", "একশো": "100", "একশ": "100", "একশত": "100", "ষোল": "16", "আঠার": "18",
    "দুই": "2", "দু": "2", "পনের": "15", "পনেরো": "15",
})
NUMBERS.update({"১০": "10"})  # harmless duplicate, digits are converted earlier anyway

_PUNCT = "।,.!?;:\"'()[]"


def has_bangla(text: str) -> bool:
    return any("ঀ" <= c <= "৿" for c in text)


def to_banglish(text: str) -> str:
    """Bangla script -> the Latin Banglish the reflex patterns expect (unknown words stay)."""
    t = text.translate(BN_DIGITS).replace("‌", "").replace("‍", "")
    for src, dst in sorted(PHRASES.items(), key=lambda kv: -len(kv[0])):
        t = t.replace(src, f" {dst} ")
    out = []
    for tok in t.split():
        core = tok.strip(_PUNCT)
        out.append(NUMBERS.get(core) or WORDS.get(core) or core)
    return " ".join(out)


# ------------------------------------------------------------------ spoken replies
APP_BN = {"vscode": "ভিএস কোড", "chrome": "ক্রোম", "explorer": "ফাইল এক্সপ্লোরার", "notepad": "নোটপ্যাড",
          "terminal": "টার্মিনাল", "calculator": "ক্যালকুলেটর", "spotify": "স্পটিফাই", "settings": "সেটিংস",
          "browser": "ব্রাউজার", "files": "ফাইল এক্সপ্লোরার", "powershell": "পাওয়ারশেল", "code": "ভিএস কোড"}


def bn_num(n: int | str) -> str:
    return str(n).translate(TO_BN_DIGITS)


def _delay_words(seconds: int | None) -> str:
    if not seconds:
        return ""
    if seconds % 3600 == 0:
        return f"{bn_num(seconds // 3600)} ঘণ্টা"
    if seconds % 60 == 0:
        return f"{bn_num(seconds // 60)} মিনিট"
    return f"{bn_num(seconds)} সেকেন্ড"


REPLIES_BN = {
    "lock_pc": "পিসি লক করে দিলাম।",
    "sleep_pc": "পিসি ঘুমাতে পাঠাচ্ছি।",
    "cancel_shutdown": "শাটডাউন বাতিল করে দিলাম।",
    "toggle_mute": "মিউট বদলে দিলাম।",
}


def speech_for(results: list[tuple[str, dict, dict]], address: str = "") -> str:
    """Spoken confirmation in Bangla script for reflex results. `address` adds an honorific ("স্যার")."""
    lines: list[str] = []
    for tool, args, res in results:
        if not res.get("ok"):
            if res.get("blocked") == "unsaved_work":
                wins = ", ".join(res.get("windows", []))
                lines.append(f"থামলাম। এই উইন্ডোগুলোতে সেভ করা নেই মনে হচ্ছে: {wins}। সেভ করে আবার বলুন, অথবা জোর করে বন্ধ করতে বলুন।")
            elif res.get("message") == "user declined":
                lines.append("ঠিক আছে, করলাম না।")
            else:
                lines.append("এটা করা গেল না।")
            continue
        if tool in REPLIES_BN:
            lines.append(REPLIES_BN[tool])
        elif tool in ("shutdown_pc", "restart_pc"):
            word = "রিস্টার্ট" if tool == "restart_pc" else "শাটডাউন"
            when = _delay_words(res.get("delay_seconds"))
            lines.append(f"{when} পর {word} হবে। থামাতে বাতিল বলুন।" if when else f"{word} হচ্ছে।")
        elif tool == "set_volume":
            lines.append(f"ভলিউম {bn_num(res.get('level', ''))} শতাংশ করে দিলাম।")
        elif tool == "change_volume":
            lines.append("ভলিউম বাড়ালাম।" if args.get("delta", 0) > 0 else "ভলিউম কমালাম।")
        elif tool == "media_key":
            lines.append({"next": "পরের গান।", "previous": "আগের গান।"}.get(args.get("action"), "হয়ে গেছে।"))
        elif tool == "open_app":
            name = APP_BN.get(str(args.get("name")), str(args.get("name")))
            lines.append(f"{name} খুললাম।" if res.get("verified") else f"{name} চালু করেছি, কিন্তু জানালাটা এখনো দেখতে পাচ্ছি না।")
        else:
            lines.append("হয়ে গেছে।")
    text = " ".join(lines)
    if address and text:
        text = (text[:-1] if text[-1] in "।.!?" else text) + f", {address}।"
    return text


# Spoken versions of the brain's own messages (the LLM never writes these)
SPEECH_NO_MODEL = "এখনো কোনো মডেল চালু নেই। সেটিংসে একটা কী যোগ করুন।"
SPEECH_BUSY = "এখন সব ফ্রি সার্ভিস ব্যস্ত। একটু পরে আবার বলুন।"
SPEECH_ROUNDS = "চার ধাপ পর থামলাম, কাজটা শেষ হয়নি। ভেঙে বলবেন?"
SPEECH_APPROVAL = "এটা করতে আপনার অনুমতি লাগবে। স্ক্রিনে অ্যালাউ বাটনে চাপুন।"
SPEECH_APPROVAL_HIGH = "এটা ঝুঁকির কাজ। স্ক্রিনে ইয়েস লিখে অনুমতি দিতে হবে।"
SPEECH_APPROVAL_EXPIRED = "সময় শেষ, তাই করলাম না।"
SPEECH_HEARD_NOTHING = "ঠিক বুঝতে পারিনি, আবার বলবেন?"
SPEECH_STT_DOWN = "কথা বুঝতে পারছি না। সেটিংসে Groq বা Gemini কী ঠিক আছে কি না দেখুন।"


def clean_for_speech(text: str) -> str:
    """Strip what a voice would read out loud badly: markdown, links, emoji, code fences."""
    t = re.sub(r"```.*?```", " ", text, flags=re.S)
    t = re.sub(r"`([^`]*)`", r"\1", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", t)
    t = re.sub(r"https?://\S+", " ", t)
    t = re.sub(r"[*_#>~|]+", " ", t)
    t = re.sub(r"^[\-•]\s+", "", t, flags=re.M)
    t = re.sub(r"[\U0001F300-\U0001FAFF☀-➿]", "", t)
    t = re.sub(r"\s+", " ", t)
    return re.sub(r"\s+([,।.!?;:])", r"\1", t).strip()


_SENT = re.compile(r"(?<=[।.!?])\s+")


def sentences(text: str, max_len: int = 220) -> list[str]:
    """Split for streaming TTS: first sentence goes out while the rest is still being made."""
    out: list[str] = []
    for part in _SENT.split(clean_for_speech(text)):
        part = part.strip()
        while len(part) > max_len:
            cut = part.rfind(" ", 0, max_len)
            cut = cut if cut > 40 else max_len
            out.append(part[:cut].strip())
            part = part[cut:].strip()
        if part:
            out.append(part)
    return out


def as_dict(x: Any) -> dict:
    return x if isinstance(x, dict) else {}
