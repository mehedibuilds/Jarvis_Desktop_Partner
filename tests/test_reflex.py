import pytest

from brain.reflex import match, reply_for
from mcp_servers.pc_control.actions import PcActions
from mcp_servers.pc_control.os_layer import DryRunPlatform

resolve = PcActions(DryRunPlatform()).resolve_app


@pytest.mark.parametrize("text,tool,args", [
    ("PC lock koro", "lock_pc", {}),
    ("lock", "lock_pc", {}),
    ("Jarvis, pc sleep e dao", "sleep_pc", {}),
    ("volume 30 koro", "set_volume", {"level": 30}),
    ("set volume to 75", "set_volume", {"level": 75}),
    ("volume barao", "change_volume", {"delta": 10}),
    ("awaj komao", "change_volume", {"delta": -10}),
    ("porer gaan", "media_key", {"action": "next"}),
    ("gaan thamao", "media_key", {"action": "play_pause"}),
    ("shutdown koro", "shutdown_pc", {}),
    ("30 minute pore pc off koro", "shutdown_pc", {"delay_seconds": 1800}),
    ("force shutdown", "shutdown_pc", {"force": True}),
    ("restart pc", "restart_pc", {}),
    ("cancel", "cancel_shutdown", {}),
    ("shutdown cancel koro", "cancel_shutdown", {}),
])
def test_single_commands(text, tool, args):
    plan = match(text, resolve)
    assert plan and plan.calls == [(tool, args)]


def test_open_two_apps():
    plan = match("vs code ar chrome khulo", resolve)
    assert plan.calls == [("open_app", {"name": "vs code"}), ("open_app", {"name": "chrome"})]


@pytest.mark.parametrize("text", [
    "how much should I sleep before an exam",
    "open the file I was editing yesterday",       # needs the LLM, not an allowlisted app
    "regedit khulo",                               # not allowlisted
    "turn off the bedroom light please now",
    "what is the volume of a sphere with radius 3",
])
def test_ambiguous_text_goes_to_llm(text):
    assert match(text, resolve) is None


def test_reply_mentions_unsaved_windows():
    text = reply_for([("shutdown_pc", {}, {"ok": False, "blocked": "unsaved_work", "windows": ["*a.txt"]})])
    assert "*a.txt" in text


# ---- Bangla script (what speech-to-text actually returns) ----
import pytest as _pytest

from brain.bangla import clean_for_speech, sentences, speech_for, to_banglish


@_pytest.mark.parametrize("spoken,tool,args", [
    ("ভলিউম ৩০ করো", "set_volume", {"level": 30}),
    ("ভলিউম ত্রিশ করো", "set_volume", {"level": 30}),
    ("সাউন্ড পঞ্চাশ শতাংশ করো।", "set_volume", {"level": 50}),
    ("পিসি লক করো", "lock_pc", {}),
    ("জার্ভিস, পিসি লক করে দাও", "lock_pc", {}),
    ("পরের গান", "media_key", {"action": "next"}),
    ("মিউট করো", "toggle_mute", {}),
    ("এক ঘণ্টা পর পিসি বন্ধ করো", "shutdown_pc", {"delay_seconds": 3600}),
    ("৩০ মিনিট পরে পিসি বন্ধ করো", "shutdown_pc", {"delay_seconds": 1800}),
    ("বাতিল করো", "cancel_shutdown", {}),
])
def test_bangla_commands_hit_reflex(spoken, tool, args):
    plan = match(spoken)
    assert plan is not None and plan.calls == [(tool, args)]


def test_bangla_open_apps():
    resolve = lambda name: name in {"vs code", "vscode", "chrome", "vs", "code"}  # noqa: E731
    plan = match("ভিএস কোড আর ক্রোম খুলো", resolve)
    assert plan is not None and [c[1]["name"] for c in plan.calls] == ["vscode", "chrome"]


def test_unknown_bangla_goes_to_the_llm():
    assert match("আজকের আবহাওয়া কেমন থাকবে বলো তো একটু") is None


def test_to_banglish_keeps_unknown_words():
    assert to_banglish("ভলিউম ৩০ করো") == "volume 30 koro"
    assert "আবহাওয়া" in to_banglish("আবহাওয়া কেমন")


def test_spoken_confirmations_are_bangla_script():
    out = speech_for([("set_volume", {"level": 30}, {"ok": True, "level": 30})])
    assert out == "ভলিউম ৩০ শতাংশ করে দিলাম।"
    out = speech_for([("shutdown_pc", {}, {"ok": True, "delay_seconds": 1800})])
    assert "৩০ মিনিট পর" in out and "বাতিল" in out
    assert speech_for([("shutdown_pc", {}, {"ok": False, "message": "user declined"})]) == "ঠিক আছে, করলাম না।"
    assert not any(c.isascii() and c.isalpha() for c in speech_for([("lock_pc", {}, {"ok": True})]))


def test_clean_for_speech_and_sentence_split():
    txt = "**ঠিক আছে** 😀। দেখো [লিংক](https://x.y) আর `code` — শেষ?  আরেকটা।"
    assert "http" not in clean_for_speech(txt) and "*" not in clean_for_speech(txt)
    parts = sentences(txt)
    assert len(parts) >= 2 and all(p for p in parts)
    long = " ".join(["শব্দ"] * 120)
    assert all(len(p) <= 220 for p in sentences(long))


def test_bare_turn_off_words_are_not_a_shutdown():
    # "bondho koro" alone could mean "stop the music"; shutdown needs the PC, the word, or a delay
    assert match("bondho koro") is None
    assert match("বন্ধ করো") is None
    assert match("shutdown").calls[0][0] == "shutdown_pc"
    assert match("pc bondho koro").calls[0][0] == "shutdown_pc"
    assert match("30 minute pore bondho koro").calls[0] == ("shutdown_pc", {"delay_seconds": 1800})


# ---- regressions from the independent code review ----
@pytest.mark.parametrize("text,delay", [
    ("shutdown in 5 minutes", 300), ("shutdown pc in 10 minutes", 600), ("shut down in 30 seconds", 30),
    ("restart in 2 hours", 7200), ("shutdown in 1 minute", 60), ("30 mins pore pc bondho koro", 1800),
])
def test_plural_delays_are_not_dropped(text, delay):
    plan = match(text, resolve)
    assert plan and plan.calls[0][1]["delay_seconds"] == delay


@pytest.mark.parametrize("text", [
    "cancel the shutdown", "don't shutdown", "what does shutdown do", "restart chrome", "restart the server",
    "gaan bondho koro 5 minute pore", "গান ৫ মিনিট বন্ধ করো", "wifi off koro 5 min", "shutdown the music",
    "sleep", "ঘুম", "stop", "থামো", "volume 300",
])
def test_sentences_that_only_mention_power_words_go_to_the_llm(text):
    plan = match(text, resolve)
    assert plan is None or plan.calls[0][0] not in ("shutdown_pc", "restart_pc", "sleep_pc", "cancel_shutdown", "set_volume"), plan


def test_power_commands_that_must_still_work():
    for text, tool in [("shutdown", "shutdown_pc"), ("restart", "restart_pc"), ("turn off the pc", "shutdown_pc"),
                       ("pc ekhoni bondho koro", "shutdown_pc"), ("pc sleep koro", "sleep_pc"), ("lock", "lock_pc")]:
        assert match(text, resolve).calls[0][0] == tool, text


def test_the_speech_hint_never_contains_a_power_word():
    from brain.voice.providers import STT_HINT
    words = {w.strip() for w in STT_HINT.split(",")}
    assert not words & {"লক", "শাটডাউন", "রিস্টার্ট", "বাতিল", "পিসি"}


@pytest.mark.parametrize("text,names", [
    ("ব্রাউজার খোলো", ["browser"]), ("ব্রাউজারটা খোলো", ["browser"]), ("ক্রোম ব্রাউজার খুলে দাও", ["chrome"]),
    ("গুগল ক্রোম খোলো", ["chrome"]), ("browser ta kholo", ["browser"]), ("chrome ta open koro", ["chrome"]),
    ("ক্রোম আর নোটপ্যাড খোলো", ["chrome", "notepad"]), ("নোটপ্যাড খুলে দাও", ["notepad"]),
])
def test_spoken_open_requests_take_the_fast_path(text, names):
    from mcp_servers.pc_control.actions import PcActions
    from mcp_servers.pc_control.os_layer import DryRunPlatform
    plan = match(text, PcActions(DryRunPlatform()).resolve_app)
    assert plan and [a["name"] for _, a in plan.calls] == names


def test_browser_is_spoken_in_bangla():
    from brain.bangla import speech_for
    out = speech_for([("open_app", {"name": "browser"}, {"ok": True, "verified": True})], "স্যার")
    assert out == "ব্রাউজার খুললাম, স্যার।"
