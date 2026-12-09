"""Regression tests for bugs found in the independent code review (each one failed before its fix)."""
from __future__ import annotations

import asyncio

import pytest

from brain import updater, wake
from brain.events import EventBus
from brain.voice.fake import FakeVoice
from brain.voice.providers import Audio, TTSCache, echoes_prompt
from brain.voice.session import VoiceSession
from tests.test_server import ORIGIN, client, connect, make_app, read_until
from tests.test_voice import _turn, say_audio, voice_app


# ---- voice session
def test_a_clip_right_after_the_bare_name_is_not_dropped(tmp_path):
    """"Jarvis" ... "volume 30": the second clip must start a turn while "Yes, sir?" is still playing."""
    app, hub, fake = voice_app(tmp_path)
    with client(app) as c:
        ws = connect(c)
        assert _turn(ws, "জার্ভিস").get("called") is True
        say_audio(ws, "ভলিউম ত্রিশ করো", ptt=False)           # sent straight away, no pause
        d = read_until(ws, "voice.heard", limit=200)[0]["data"]
        assert d["text"] == "ভলিউম ত্রিশ করো"
        read_until(ws, "turn.end", limit=300)
        assert hub.called and hub.called[0][0] == "set_volume"


class BrokenSTT(FakeVoice):
    async def transcribe(self, wav: bytes) -> str:
        raise RuntimeError("provider returned something odd")


def test_unexpected_stt_failure_does_not_leave_the_orb_on_transcribing():
    async def go():
        bus = EventBus()
        vs = VoiceSession(BrokenSTT(), bus, runner=type("R", (), {"busy": False})())
        vs.enabled = True
        await vs._hear(b"x" * 3000, ptt=True)
        return vs.current, [e["type"] for e in bus.since(0)]
    current, types = asyncio.run(go())
    assert current == "idle" and "voice.error" in types


def test_clip_while_voice_is_off_is_dropped():
    bus = EventBus()
    vs = VoiceSession(FakeVoice(), bus, runner=type("R", (), {"busy": False})())
    vs.muted = True
    assert vs.hear(b"x" * 3000, ptt=True) is True and vs.task is None


def test_a_muted_session_does_not_speak():
    async def go():
        bus = EventBus()
        vs = VoiceSession(FakeVoice(), bus, runner=type("R", (), {"busy": False})())
        vs.muted = True
        await vs.say("hello")
        return [e["type"] for e in bus.since(0)]
    assert asyncio.run(go()) == []


# ---- wake name
def test_jar_visit_is_not_the_name():
    assert wake.find_name("I put it in a jar visit")[0] is False
    assert wake.find_name("jar vis open chrome") == (True, "open chrome")      # a real two-word spelling still works
    assert wake.find_name("জার ভিস ক্রোম খোলো") == (True, "ক্রোম খোলো")


def test_a_two_word_echo_of_the_stt_prompt_is_noise():
    from brain.voice.providers import STT_HINT, _HINT_WORDS
    assert echoes_prompt(", ".join(_HINT_WORDS[:2]))
    assert not echoes_prompt("জার্ভিস ক্রোম খোলো")
    assert STT_HINT


# ---- tts cache
def test_corrupt_cache_entry_is_dropped_and_rebuilt(tmp_path):
    cache = TTSCache(tmp_path, 10**6)
    cache.put("edge", "v", "hi", Audio(b"\x00\x01", "audio/pcm"))
    path = cache._key("edge", "v", "hi")
    path.write_bytes(b"\xff\xfe\xfa")                       # a truncated / garbage file
    assert cache.get("edge", "v", "hi") is None
    assert not path.exists()


# ---- updater
@pytest.mark.parametrize("rel", [".ENV", ".Env", "Data/audit.jsonl", "DATA/x", "Node_Modules/x"])
def test_protected_paths_ignore_case(rel):
    assert updater._protected(rel)


# ---- server
def test_non_ascii_token_is_refused_not_a_crash(tmp_path):
    from starlette.websockets import WebSocketDisconnect
    app, _ = make_app(tmp_path)
    with client(app) as c:
        with pytest.raises(WebSocketDisconnect):
            with c.websocket_connect("/ws", headers=ORIGIN) as ws:
                ws.send_json({"type": "auth", "token": "é" * 5})
                ws.receive_json()                            # closed with 4401, no server error


def test_relay_connection_can_refuse_but_never_approve(tmp_path):
    app, hub = make_app(tmp_path, relay_token="R" * 20)
    with client(app) as c:
        with c.websocket_connect("/ws", headers=ORIGIN) as relay:
            relay.send_json({"type": "auth", "token": "R" * 20})
            relay.send_json({"type": "approve", "approval_id": "nope", "answers": {"0": True}, "confirm": "yes"})
            relay.send_json({"type": "ping"})
            read_until(relay, "pong", limit=100)
    assert not hub.called


def test_slow_client_queue_is_bounded():
    bus = EventBus()
    q = bus.subscribe()
    for i in range(5000):
        bus.publish("stats", replay=False, n=i)
    assert q.qsize() <= 2000 and getattr(q, "dropped", False) and bus.subscribers == 0


# ---- policy: reading window titles tightens that request only
def test_taint_does_not_carry_over_to_the_next_request():
    from brain.graph import new_turn
    assert new_turn("hi", "s", 2)["tainted"] is False


def test_zip_with_an_ntfs_stream_name_is_refused():
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("jarvis/VERSION", "9.9.9")
        z.writestr("jarvis/brain/server.py:evil", "x")
    with pytest.raises(updater.UpdateError):
        updater.inspect(buf.getvalue())
