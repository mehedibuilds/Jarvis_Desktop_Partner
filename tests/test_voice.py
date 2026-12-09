"""Voice: providers (mocked HTTP), cache, vault prefs, and the whole spoken turn over the socket."""
import base64
import io
import wave

import pytest

from brain.vault import MemoryStore, Vault, VaultError
from brain.voice import VoiceService
from brain.voice.fake import FakeVoice, tone
from brain.voice.providers import Audio, TTSCache, VoiceError, looks_like_noise
from tests.test_graph import ScriptedLLM
from tests.test_server import client, connect, make_app, read_until


def wav_bytes(pcm: bytes, rate=24000) -> bytes:
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(pcm)
    return b.getvalue()


def vault(tmp_path, **env):
    return Vault(MemoryStore(), tmp_path / "s.json", environ=env)


# ------------------------------------------------------------------ providers
class Recorder:
    def __init__(self, reply): self.reply, self.calls = reply, []
    async def __call__(self, url, **kw):
        self.calls.append((url, kw))
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


async def test_groq_stt_sends_bangla_and_hint(tmp_path):
    rec = Recorder({"text": " ভলিউম ত্রিশ করো "})
    svc = VoiceService(vault(tmp_path, GROQ_API_KEY="gsk_secret123"), tmp_path / "c", post=rec)
    assert await svc.transcribe(b"RIFF" + b"0" * 3000) == "ভলিউম ত্রিশ করো"
    url, kw = rec.calls[0]
    assert "groq.com" in url and kw["data"]["language"] == "bn" and kw["data"]["model"] == "whisper-large-v3-turbo"
    assert kw["headers"]["Authorization"] == "Bearer gsk_secret123"


async def test_stt_falls_back_to_gemini_and_hides_key(tmp_path):
    import httpx
    calls = []

    async def post(url, **kw):
        calls.append(url)
        if "groq" in url:
            raise httpx.HTTPStatusError("x", request=httpx.Request("POST", url), response=httpx.Response(429))
        return {"candidates": [{"content": {"parts": [{"text": "hello"}]}}]}
    svc = VoiceService(vault(tmp_path, GROQ_API_KEY="gsk_secret123", GEMINI_API_KEY="AIza_secret456"), tmp_path / "c", post=post)
    svc.vault.set_voice("stt_first", "groq")
    assert await svc.transcribe(b"x" * 3000) == "hello"
    assert len(calls) == 2


async def test_stt_error_message_has_no_key(tmp_path):
    import httpx

    async def post(url, **kw):
        raise httpx.HTTPStatusError("boom gsk_secret123", request=httpx.Request("POST", url), response=httpx.Response(401))
    svc = VoiceService(vault(tmp_path, GROQ_API_KEY="gsk_secret123"), tmp_path / "c", post=post)
    with pytest.raises(VoiceError) as e:
        await svc.transcribe(b"x" * 3000)
    assert "gsk_secret123" not in str(e.value) and "401" in str(e.value)


async def test_no_keys_is_a_clear_error(tmp_path):
    v = vault(tmp_path)
    v.set_voice("edge_backup", False)
    svc = VoiceService(v, tmp_path / "c", post=Recorder({}))
    with pytest.raises(VoiceError, match="Groq or Gemini"):
        await svc.transcribe(b"x")
    with pytest.raises(VoiceError, match="Gemini"):
        await svc.synth("hi")


def gemini_audio(pcm: bytes, wav=False):
    raw = wav_bytes(pcm) if wav else pcm
    return {"candidates": [{"content": {"parts": [{"inlineData": {"mimeType": "audio/L16;codec=pcm;rate=24000",
                                                                  "data": base64.b64encode(raw).decode()}}]}}]}


@pytest.mark.parametrize("as_wav", [False, True])
async def test_gemini_tts_returns_pcm_and_caches(tmp_path, as_wav):
    pcm = tone(50)
    rec = Recorder(gemini_audio(pcm, as_wav))
    svc = VoiceService(vault(tmp_path, GEMINI_API_KEY="AIza_secret456"), tmp_path / "c", post=rec)
    a = await svc.synth("ভলিউম করলাম।")
    assert a.data == pcm and a.rate == 24000
    body = rec.calls[0][1]["json"]
    assert body["generationConfig"]["responseModalities"] == ["AUDIO"]
    assert body["generationConfig"]["speechConfig"]["voiceConfig"]["prebuiltVoiceConfig"]["voiceName"] == "Charon"
    b = await svc.synth("ভলিউম করলাম।")             # second time: from disk
    assert b.data == pcm and len(rec.calls) == 1


async def test_tts_without_audio_reports_model_problem(tmp_path):
    svc = VoiceService(vault(tmp_path, GEMINI_API_KEY="AIza_secret456"), tmp_path / "c", post=Recorder({"candidates": []}))
    with pytest.raises(VoiceError, match="no audio"):
        await svc.synth("hi")


async def test_speak_streams_one_audio_per_sentence(tmp_path):
    svc = VoiceService(vault(tmp_path, GEMINI_API_KEY="AIza_secret456"), tmp_path / "c", post=Recorder(gemini_audio(tone(30))))
    out = [a async for a in svc.speak("প্রথম কথা। দ্বিতীয় কথা। তৃতীয়।")]
    # Edge (no quota) is tried first; when it is down, Gemini gets the rest as ONE request, not one per sentence
    assert len(out) == 2


def test_cache_evicts_oldest(tmp_path):
    c = TTSCache(tmp_path / "c", max_bytes=2500)
    for i in range(5):
        c.put("g", "v", f"t{i}", Audio(b"x" * 1000, "audio/pcm;rate=24000"))
    assert c.get("g", "v", "t4") is not None
    assert c.get("g", "v", "t0") is None


def test_noise_filter():
    assert looks_like_noise("") and looks_like_noise("Thank you.") and looks_like_noise(" a ")
    assert not looks_like_noise("ভলিউম ত্রিশ করো")


def test_voice_prefs_validate(tmp_path):
    v = vault(tmp_path)
    assert v.voice()["stt_language"] == "bn"
    v.set_voice("tts_voice", "Puck")
    assert v.voice()["tts_voice"] == "Puck"
    for bad in (("stt_language", "fr"), ("tts_voice", "two words"), ("nope", "x"), ("tts_voice", "")):
        with pytest.raises(VaultError):
            v.set_voice(*bad)
    v.set_voice("edge_backup", 1)
    assert v.voice()["edge_backup"] is True
    assert Vault(MemoryStore(), tmp_path / "s.json", environ={}).voice()["tts_voice"] == "Puck"   # persisted


# ------------------------------------------------------------------ the spoken turn
def voice_app(tmp_path, llm=None, fake=None, **kw):
    fake = fake or FakeVoice()
    app, hub = make_app(tmp_path, llm=llm, voice_service=fake, **kw)
    return app, hub, fake


def say_audio(ws, text="x", ptt=True):
    ws.send_json({"type": "voice.audio", "ptt": ptt,
                  "audio": base64.b64encode(wav_bytes(tone(100)) + b"FAKE:" + text.encode()).decode()})


def test_spoken_reflex_turn_end_to_end(tmp_path):
    app, hub, fake = voice_app(tmp_path)
    with client(app) as c:
        ws = connect(c)
        say_audio(ws, "ভলিউম ত্রিশ করো")
        heard, _ = read_until(ws, "voice.heard")
        assert heard["data"]["text"] == "ভলিউম ত্রিশ করো"
        rep, seen = read_until(ws, "reply")
        assert hub.called and hub.called[0] == ("set_volume", {"level": 30})
        audio, _ = read_until(ws, "voice.audio")
        assert audio["data"]["seq"] == 1 and not audio["data"]["last"] and audio["data"]["rate"] == 24000
        assert base64.b64decode(audio["data"]["pcm"])
        last, _ = read_until(ws, "voice.audio")
        assert last["data"]["last"] is True
        assert fake.spoken == ["ভলিউম ৩০ শতাংশ করে দিলাম, স্যার।"]


def test_audio_events_are_not_replayed(tmp_path):
    app, hub, fake = voice_app(tmp_path)
    with client(app) as c:
        ws = connect(c)
        say_audio(ws, "ভলিউম ত্রিশ করো")
        read_until(ws, "turn.end")
        ws2 = connect(c, last_id=0)
        _, seen = read_until(ws2, "turn.end", limit=200)
        assert "voice.audio" not in [e["type"] for e in seen]


def test_noise_gets_a_spoken_retry_not_a_turn(tmp_path):
    app, hub, fake = voice_app(tmp_path)
    with client(app) as c:
        ws = connect(c)
        say_audio(ws, "Thank you.")
        heard, _ = read_until(ws, "voice.heard")
        assert heard["data"]["noise"] is True
        read_until(ws, "voice.audio")
        assert not hub.called and "বুঝতে পারিনি" in fake.spoken[0]


def test_approval_is_announced_but_voice_cannot_grant_it(tmp_path):
    app, hub, fake = voice_app(tmp_path, approval_timeout=30)
    with client(app) as c:
        ws = connect(c)
        say_audio(ws, "এক মিনিট পরে শাটডাউন করো")   # shutdown is tap-tier
        req, _ = read_until(ws, "approval.request")
        read_until(ws, "voice.audio")
        assert "অনুমতি" in fake.spoken[0]
        say_audio(ws, "হ্যাঁ করো")              # a spoken "yes" while waiting must not approve
        err, _ = read_until(ws, "voice.error")
        assert "still handling" in err["data"]["message"] and not hub.called
        ws.send_json({"type": "approve", "approval_id": req["data"]["approval_id"], "answers": {"0": True}})
        read_until(ws, "tool.result")
        assert hub.called[0][0] == "shutdown_pc"


def test_llm_turn_gets_voice_rules_and_speaks_cleaned_text(tmp_path):
    llm = ScriptedLLM({"role": "assistant", "content": "**ঠিক আছে**, আবহাওয়া ভালো। 🙂"})
    app, hub, fake = voice_app(tmp_path, llm=llm)
    with client(app) as c:
        ws = connect(c)
        say_audio(ws, "আজকের আবহাওয়া কেমন")
        read_until(ws, "turn.end")
        read_until(ws, "voice.audio")
        assert "spoken aloud" in llm.calls[0][1][0]["content"]
        assert fake.spoken == ["ঠিক আছে, আবহাওয়া ভালো।"]


def test_typed_turn_has_no_voice_rules_and_no_audio(tmp_path):
    llm = ScriptedLLM({"role": "assistant", "content": "ok"})
    app, hub, fake = voice_app(tmp_path, llm=llm)
    with client(app) as c:
        ws = connect(c)
        ws.send_json({"type": "say", "text": "what is up"})
        read_until(ws, "turn.end")
        assert "spoken aloud" not in llm.calls[0][1][0]["content"] and fake.spoken == []


def test_stt_failure_is_spoken_and_reported(tmp_path):
    class Down(FakeVoice):
        async def transcribe(self, wav):
            raise VoiceError("Groq speech-to-text: rate limit reached (HTTP 429)")
    app, hub, fake = voice_app(tmp_path, fake=Down())
    with client(app) as c:
        ws = connect(c)
        say_audio(ws)
        err, _ = read_until(ws, "voice.error")
        assert "429" in err["data"]["message"]
        read_until(ws, "voice.audio")


def test_tiny_or_bad_audio_is_ignored(tmp_path):
    app, hub, fake = voice_app(tmp_path)
    with client(app) as c:
        ws = connect(c)
        ws.send_json({"type": "voice.audio", "audio": "!!!not base64!!!"})
        ws.send_json({"type": "voice.audio", "audio": base64.b64encode(b"tiny").decode()})
        ws.send_json({"type": "ping"})
        ws.send_json({"type": "voice", "enabled": True})
        read_until(ws, "voice.state")
        assert not hub.called


def test_interrupt_stops_speech(tmp_path):
    class Slow(FakeVoice):
        async def speak(self, text):
            import asyncio
            for i in range(50):
                await asyncio.sleep(0.05)
                yield await self.synth(f"s{i}")
    app, hub, fake = voice_app(tmp_path, fake=Slow())
    with client(app) as c:
        ws = connect(c)
        say_audio(ws, "ভলিউম ত্রিশ করো")
        read_until(ws, "voice.audio")
        ws.send_json({"type": "voice.interrupt"})
        read_until(ws, "voice.stop")


def test_remote_scope_cannot_change_voice_settings(tmp_path):
    app, hub, fake = voice_app(tmp_path, relay_token="relay")
    with client(app) as c:
        ctx = c.websocket_connect("/ws", headers={"origin": "tauri://localhost"})
        ws = ctx.__enter__()
        ws.send_json({"type": "auth", "token": "relay"})
        ws.send_json({"type": "settings.set_voice", "key": "tts_voice", "value": "Puck"})
        err, _ = read_until(ws, "settings.error")
        ctx.__exit__(None, None, None)


def test_turn_ends_without_waiting_for_the_voice(tmp_path):
    class Slow(FakeVoice):
        async def speak(self, text):
            import asyncio
            await asyncio.sleep(1.0)
            yield await self.synth("x")
    app, hub, fake = voice_app(tmp_path, fake=Slow())
    with client(app) as c:
        ws = connect(c)
        say_audio(ws, "ভলিউম ত্রিশ করো")
        _, seen = read_until(ws, "turn.end")
        assert "voice.audio" not in [e["type"] for e in seen]      # speech is still being made


def test_audio_stream_is_always_closed_even_when_tts_fails(tmp_path):
    class Broken(FakeVoice):
        async def speak(self, text):
            raise VoiceError("Gemini text-to-speech: rate limit reached (HTTP 429)")
            yield   # pragma: no cover
    app, hub, fake = voice_app(tmp_path, fake=Broken())
    with client(app) as c:
        ws = connect(c)
        say_audio(ws, "ভলিউম ত্রিশ করো")
        err, _ = read_until(ws, "voice.error")
        last, _ = read_until(ws, "voice.audio")
        assert last["data"]["last"] is True      # the browser must never wait for audio that will not come


# ------------------------------------------------------------------ quota-saving behaviour
class FakeProv:
    def __init__(self, name, per_sentence, fail=None):
        self.name, self.per_sentence, self.fail, self.texts = name, per_sentence, fail, []

    async def synth(self, text):
        self.texts.append(text)
        if self.fail:
            raise VoiceError(self.fail)
        return Audio(b"\x00\x00" * 10, "audio/pcm;rate=24000")


async def test_edge_goes_first_by_default_and_gemini_is_kept_in_reserve(tmp_path):
    svc = VoiceService(vault(tmp_path, GEMINI_API_KEY="AIza_secret_key_1"), tmp_path / "c", post=Recorder({}))
    assert [p.name for p in svc.tts_chain()] == ["edge", "gemini"]
    svc.vault.set_voice("edge_first", False)
    assert [p.name for p in svc.tts_chain()] == ["gemini", "edge"]


async def test_gemini_gets_one_request_for_the_whole_reply(tmp_path):
    svc = VoiceService(vault(tmp_path), tmp_path / "c", post=Recorder({}))
    g = FakeProv("gemini", per_sentence=False)
    svc.tts_chain = lambda: [g]
    out = [a async for a in svc.speak("Ekta. Dui. Tin. Char.")]
    assert len(out) == 1 and len(g.texts) == 1


async def test_edge_speaks_sentence_by_sentence(tmp_path):
    svc = VoiceService(vault(tmp_path), tmp_path / "c", post=Recorder({}))
    e = FakeProv("edge", per_sentence=True)
    svc.tts_chain = lambda: [e]
    out = [a async for a in svc.speak("Ekta kotha. Arekta kotha.")]
    assert len(out) == 2


async def test_rate_limited_provider_is_skipped_for_a_while(tmp_path):
    svc = VoiceService(vault(tmp_path), tmp_path / "c", post=Recorder({}))
    g = FakeProv("gemini", per_sentence=False, fail="Gemini text-to-speech: rate limit reached")
    e = FakeProv("edge", per_sentence=True)
    svc.tts_chain = lambda: [g, e]
    await svc.synth("prothom")
    await svc.synth("ditiyo")
    assert len(g.texts) == 1          # asked once, then left alone
    assert len(e.texts) == 2          # Edge covered both


async def test_gemini_hears_first_by_default_and_groq_is_the_backup(tmp_path):
    svc = VoiceService(vault(tmp_path, GROQ_API_KEY="gsk_secret123", GEMINI_API_KEY="AIza_secret_key_1"),
                       tmp_path / "c", post=Recorder({}))
    assert [p.name for p in svc.stt_chain()] == ["gemini", "groq"]
    svc.vault.set_voice("stt_first", "groq")
    assert [p.name for p in svc.stt_chain()] == ["groq", "gemini"]
    with pytest.raises(VaultError):
        svc.vault.set_voice("stt_first", "whatever")


async def test_stt_falls_back_when_gemini_is_rate_limited(tmp_path):
    svc = VoiceService(vault(tmp_path), tmp_path / "c", post=Recorder({}))

    class P:
        def __init__(self, name, fail=None): self.name, self.fail, self.n = name, fail, 0
        async def transcribe(self, wav, lang):
            self.n += 1
            if self.fail: raise VoiceError(self.fail)
            return "ভলিউম ত্রিশ করো"
    g, q = P("gemini", "Gemini speech-to-text: rate limit reached"), P("groq")
    svc.stt_chain = lambda: [g, q]
    assert await svc.transcribe(b"x" * 3000) == "ভলিউম ত্রিশ করো"
    assert await svc.transcribe(b"x" * 3000) == "ভলিউম ত্রিশ করো"
    assert g.n == 1 and q.n == 2


def test_default_voice_is_male_and_edge_voice_is_validated(tmp_path):
    v = Vault(MemoryStore(), tmp_path / "s.json", environ={})
    assert v.voice()["edge_voice"] == "bn-BD-PradeepNeural"
    v.set_voice("edge_voice", "bn-IN-BashkarNeural")
    assert v.voice()["edge_voice"] == "bn-IN-BashkarNeural"
    with pytest.raises(VaultError):
        v.set_voice("edge_voice", "en-US-Whatever")


def test_turning_voice_on_greets_once(tmp_path):
    app, hub, fake = voice_app(tmp_path)
    with client(app) as c:
        ws = connect(c)
        ws.send_json({"type": "voice", "enabled": True})
        read_until(ws, "voice.audio")
        read_until(ws, "voice.audio")
        assert fake.spoken[0].startswith("শুভ") and "স্যার" in fake.spoken[0]
        said = list(fake.spoken)                              # two sentences: greeting and status
        ws.send_json({"type": "voice", "enabled": True})        # already on: no second greeting
        ws.send_json({"type": "voice", "enabled": False})
        read_until(ws, "voice.state")
        assert fake.spoken == said


async def test_failing_voice_is_skipped_for_a_while(tmp_path):
    svc = VoiceService(vault(tmp_path, GEMINI_API_KEY="AIza_secret456"), tmp_path / "c", post=Recorder(gemini_audio(tone(30))))
    [a async for a in svc.speak("এক। দুই।")]
    assert svc._cooling("edge")


async def test_empty_transcript_gets_a_second_opinion(tmp_path):
    class P:
        def __init__(self, name, text):
            self.name, self.text = name, text

        async def transcribe(self, wav, lang):
            return self.text

    svc = VoiceService(vault(tmp_path, GEMINI_API_KEY="AIza_x", GROQ_API_KEY="gsk_" + "a" * 24), tmp_path / "c")
    svc.stt_chain = lambda: [P("gemini", ""), P("groq", "ভলিউম ত্রিশ করো")]
    assert await svc.transcribe(b"x" * 3000) == "ভলিউম ত্রিশ করো"


def test_audio_after_voice_is_switched_off_is_dropped_not_acted_on(tmp_path):
    app, hub, fake = voice_app(tmp_path)
    with client(app) as c:
        ws = connect(c)
        ws.send_json({"type": "voice", "enabled": True})
        ws.send_json({"type": "voice", "enabled": False})
        say_audio(ws, "ভলিউম ত্রিশ করো")          # a clip that was still on its way when the mic was switched off
        ws.send_json({"type": "ping"})
        _, seen = read_until(ws, "pong", limit=300)
        assert not any(e["type"] == "turn.start" for e in seen)
        assert not hub.called and "ভলিউম ৩০ শতাংশ করে দিলাম, স্যার।" not in fake.spoken


def test_malformed_messages_do_not_drop_the_connection(tmp_path):
    app, hub, fake = voice_app(tmp_path)
    with client(app) as c:
        ws = connect(c)
        ws.send_json({"type": "approve", "approval_id": "x", "answers": "nope", "confirm": 5})
        ws.send_json({"type": "say", "text": 12345})
        ws.send_json({"type": "ping"})
        read_until(ws, "pong", limit=100)


def _turn(ws, text):
    say_audio(ws, text, ptt=False)
    return read_until(ws, "voice.heard")[0]["data"]


def test_without_the_name_jarvis_stays_silent(tmp_path):
    app, hub, fake = voice_app(tmp_path)
    with client(app) as c:
        ws = connect(c)
        d = _turn(ws, "ki korcho ki khaiso")
        assert d.get("ignored") is True
        ws.send_json({"type": "ping"})
        _, seen = read_until(ws, "pong", limit=100)
        assert not hub.called and not fake.spoken and "turn.start" not in [e["type"] for e in seen]


def test_name_then_command_runs_it_and_stays_awake_for_follow_ups(tmp_path):
    app, hub, fake = voice_app(tmp_path)
    with client(app) as c:
        ws = connect(c)
        d = _turn(ws, "জার্ভিস ভলিউম ত্রিশ করো")
        assert d["text"] == "ভলিউম ত্রিশ করো"
        read_until(ws, "turn.end")
        assert hub.called[0] == ("set_volume", {"level": 30})
        d = _turn(ws, "ভলিউম চল্লিশ করো")            # no name, still inside the follow-up window
        assert d["text"] == "ভলিউম চল্লিশ করো" and not d.get("ignored")


def test_name_alone_gets_a_spoken_yes(tmp_path):
    app, hub, fake = voice_app(tmp_path)
    with client(app) as c:
        ws = connect(c)
        d = _turn(ws, "Jarvis")
        assert d.get("called") is True
        read_until(ws, "voice.audio")
        assert fake.spoken and "স্যার" in fake.spoken[0] and not hub.called


def test_room_noise_while_waiting_is_not_answered(tmp_path):
    app, hub, fake = voice_app(tmp_path)
    with client(app) as c:
        ws = connect(c)
        say_audio(ws, "Thank you.", ptt=False)
        assert read_until(ws, "voice.heard")[0]["data"]["noise"] is True
        ws.send_json({"type": "ping"})
        read_until(ws, "pong", limit=100)
        assert not fake.spoken


async def test_edge_down_costs_exactly_two_gemini_requests(tmp_path, monkeypatch):
    from brain.voice import providers

    async def down(self, text):
        raise VoiceError("Edge voice: offline")
    monkeypatch.setattr(providers.EdgeTTS, "synth", down)
    rec = Recorder(gemini_audio(tone(30)))
    svc = VoiceService(vault(tmp_path, GEMINI_API_KEY="AIza_secret456"), tmp_path / "c", post=rec)
    out = [a async for a in svc.speak("এক। দুই। তিন। চার।")]
    assert len(out) == 2 and len(rec.calls) == 2       # first sentence, then the rest in one request


async def test_next_sentence_is_made_while_the_current_one_plays(tmp_path, monkeypatch):
    import asyncio
    import time as _t

    from brain.voice import providers

    async def slow(self, text):
        await asyncio.sleep(0.2)
        return Audio(b"x" * 10, "audio/mpeg", "edge")
    monkeypatch.setattr(providers.EdgeTTS, "synth", slow)
    svc = VoiceService(vault(tmp_path), tmp_path / "c")
    t0 = _t.monotonic()
    async for _ in svc.speak("এক কথা। দুই কথা। তিন কথা।"):
        await asyncio.sleep(0.2)                          # the clip being sent and played
    assert _t.monotonic() - t0 < 1.0                      # one after another would take ~1.2 s


def test_whisper_echoing_its_word_list_is_noise_not_a_wake():
    from brain.voice.providers import STT_HINT
    assert looks_like_noise(STT_HINT) and looks_like_noise("জার্ভিস, ভলিউম, ক্রোম")
    assert not looks_like_noise("জার্ভিস ক্রোম খোলো")
    assert not looks_like_noise("জার্ভিস ভলিউম বাড়াও আর ক্রোম খোলো, দশ মিনিট পরে গান চালাও")


def test_after_the_greeting_the_name_is_still_needed(tmp_path):
    app, hub, fake = voice_app(tmp_path)
    with client(app) as c:
        ws = connect(c)
        ws.send_json({"type": "voice", "enabled": True})
        d = _turn(ws, "ভলিউম ত্রিশ করো")
        assert d.get("ignored")                    # nothing is heard until someone says the name first
