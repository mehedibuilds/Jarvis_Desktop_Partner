"""The voice turn: audio in -> transcript -> brain turn -> spoken reply, all on the event bus.

Approvals are never given by voice. The brain only *tells* you one is waiting; the answer is a
click (and typed "yes" for high-risk), because a TV or a passer-by must not be able to approve.
"""
from __future__ import annotations

import asyncio
import base64
import time
from contextlib import aclosing, suppress

from brain import persona, wake
from brain.events import EventBus
from brain.voice.providers import VoiceError, looks_like_noise

MAX_WAV = 6 * 2**20          # ~3 minutes of 16 kHz mono; longer is almost certainly a mistake


class VoiceSession:
    def __init__(self, service, bus: EventBus, runner) -> None:
        self.service, self.bus, self.runner = service, bus, runner
        self.task: asyncio.Task | None = None       # current listen->think or speak job
        self.speaking: asyncio.Task | None = None
        self.enabled = False
        self.current = "idle"
        self.awake_until = 0.0       # after JARVIS is called, follow-ups need no name until this time
        self.calls = 0
        self.muted = False           # set when the person switches voice off; replies still being prepared stay silent

    def cfg(self) -> dict:
        vault = getattr(self.service, "vault", None)
        return vault.voice() if vault else dict(persona.DEFAULTS)

    # ---- state
    def state(self, name: str, **extra) -> None:
        self.current = name
        self.bus.publish("voice.state", enabled=self.enabled, state=name,
                         available=bool(self.service.status()["ready"]), **extra)

    def prewarm(self) -> None:
        cfg = self.cfg()
        # the greeting is not here: it is being spoken right now, and that fills the cache anyway
        lines = [persona.listening(cfg, i) for i in range(3)] + [persona.line("busy", cfg), persona.line("heard_nothing", cfg)]
        warm = getattr(self.service, "prewarm", None)
        if warm:
            self._warm = asyncio.create_task(warm(lines))

    # ---- speaking
    async def say(self, text: str, turn: int = 0) -> None:
        """Speak `text` sentence by sentence. Cancelled by interrupt()."""
        if self.muted:
            return
        self.state("speaking")
        seq = 0
        try:
            # aclosing: a barge-in also stops the sentence that was being made ahead
            async with aclosing(self.service.speak(text)) as clips:
                async for audio in clips:
                    seq += 1
                    self.bus.publish("voice.audio", replay=False, turn=turn, seq=seq, last=False, rate=audio.rate,
                                     mime=audio.mime.split(";")[0], pcm=base64.b64encode(audio.data).decode())
        except VoiceError as e:
            self.bus.publish("voice.error", message=str(e))
        finally:
            self.bus.publish("voice.audio", replay=False, turn=turn, seq=seq + 1, last=True, rate=24000, mime="", pcm="")
            if self.is_awake():
                self.stay_awake()        # the follow-up window counts from when JARVIS stops talking
            if self.enabled:
                self.state("idle")

    def speak_bg(self, text: str, turn: int = 0) -> None:
        if self.muted:
            return
        self.cancel_speaking()
        self.speaking = asyncio.create_task(self.say(text, turn))

    def cancel_speaking(self) -> None:
        if self.speaking and not self.speaking.done():
            self.speaking.cancel()
        self.speaking = None

    def interrupt(self) -> None:
        """Barge-in: the user started talking over JARVIS."""
        self.cancel_speaking()
        self.bus.publish("voice.stop", replay=False)
        if self.enabled:
            self.state("idle")

    # ---- listening
    def hear(self, wav: bytes, ptt: bool = False) -> bool:
        if self.muted:
            return True              # voice was switched off: a clip still in flight is dropped, not acted on
        if self.task and not self.task.done():
            return False
        # Cutting JARVIS off is only right when you are really talking to it; with the name rule on,
        # a TV or a chat in the room must not silence it, so a hands-free clip is checked first.
        if ptt or not self.cfg().get("wake", True) or self.is_awake():
            self.cancel_speaking()
        self.task = asyncio.create_task(self._hear(wav, ptt))
        return True

    def is_awake(self) -> bool:
        return time.monotonic() < self.awake_until

    def stay_awake(self) -> None:
        self.awake_until = time.monotonic() + max(0, int(self.cfg().get("wake_window", 25)))

    async def _hear(self, wav: bytes, ptt: bool = False) -> None:
        try:
            await self._hear_inner(wav, ptt)
        except asyncio.CancelledError:
            raise
        except Exception as e:   # noqa: BLE001  (an unexpected failure must not leave the orb on "transcribing")
            self.bus.publish("voice.error", message=f"{type(e).__name__}: {e}")
            if self.enabled and not self._talking():
                self.state("idle")

    def _talking(self) -> bool:
        return bool(self.speaking and not self.speaking.done())

    async def _hear_inner(self, wav: bytes, ptt: bool = False) -> None:
        if len(wav) < 2000 or len(wav) > MAX_WAV:
            if not self._talking():
                self.state("idle")
            return
        cfg = self.cfg()
        gated = bool(cfg.get("wake", True)) and not ptt      # holding the mic button is itself a call
        t0 = time.monotonic()
        if not self._talking():
            self.state("transcribing")
        try:
            text = await self.service.transcribe(wav)
        except VoiceError as e:
            self.bus.publish("voice.error", message=str(e))
            if not gated or self.is_awake():
                self.speak_bg(persona.line("stt_down", cfg))
            else:
                if not self._talking():
                    self.state("idle")
            return
        stt_ms = round((time.monotonic() - t0) * 1000)
        if looks_like_noise(text):
            self.bus.publish("voice.heard", text="", noise=True)
            if not gated or self.is_awake():
                self.speak_bg(persona.line("heard_nothing", cfg))
            else:
                if not self._talking():
                    self.state("idle")            # room noise while waiting for the name: stay silent
            return
        if gated:
            called, rest = wake.find_name(text)
            if not called and not self.is_awake():
                self.bus.publish("voice.heard", text=text, ignored=True)
                if not self._talking():
                    self.state("idle")
                return
            if called:
                text = rest
                if not text:
                    self.calls += 1
                    self.bus.publish("voice.heard", text="Jarvis", called=True)
                    self.stay_awake()
                    self.speak_bg(persona.listening(cfg, self.calls))
                    return
        self.bus.publish("voice.heard", text=text, stt_ms=stt_ms)
        if self.runner.busy:
            self.speak_bg(persona.line("busy", cfg))
            return
        self.stay_awake()
        self.state("thinking")
        self.runner.start(text, voice=True)
        with suppress(asyncio.CancelledError):
            if self.runner.task:
                await self.runner.task
        self.stay_awake()                # the follow-up window starts when JARVIS finishes, not when you began
        if self.enabled and not (self.speaking and not self.speaking.done()):
            self.state("idle")           # a failed turn must not leave the orb on "thinking"

    async def test(self) -> dict:
        """Settings 'Test voice': one short sentence through the real TTS chain."""
        try:
            audio = await self.service.synth(persona.line("test", self.cfg()))
        except VoiceError as e:
            return {"ok": False, "message": str(e)}
        return {"ok": True, "message": "voice works", "rate": audio.rate,
                "pcm": base64.b64encode(audio.data).decode()}
