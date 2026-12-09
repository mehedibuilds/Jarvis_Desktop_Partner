"""Offline stand-in for the speech providers (tests, demos, CI). No network, no keys."""
from __future__ import annotations

import math
import os
import struct

from brain.voice.providers import Audio


def tone(ms: int = 120, rate: int = 24000, hz: int = 440) -> bytes:
    n = rate * ms // 1000
    return b"".join(struct.pack("<h", int(6000 * math.sin(2 * math.pi * hz * i / rate))) for i in range(n))


class FakeVoice:
    """`FAKE:<text>` inside the audio payload is returned as the transcript."""

    def __init__(self, transcript: str | None = None) -> None:
        self.transcript = transcript if transcript is not None else os.getenv("JARVIS_FAKE_STT", "ভলিউম ত্রিশ করো")
        self.spoken: list[str] = []

    def status(self) -> dict:
        return {"stt": ["fake"], "tts": ["fake"], "ready": True}

    async def transcribe(self, wav: bytes) -> str:
        i = wav.find(b"FAKE:")
        return wav[i + 5:].decode("utf-8", "ignore").strip() if i >= 0 else self.transcript

    async def synth(self, text: str) -> Audio:
        self.spoken.append(text)
        mp3 = os.getenv("JARVIS_FAKE_MP3")          # exercise the encoded-audio path (the Edge backup voice)
        if mp3:
            return Audio(open(mp3, "rb").read(), "audio/mpeg")
        return Audio(tone(), "audio/pcm;rate=24000")

    async def speak(self, text: str):
        from brain.bangla import sentences
        for s in sentences(text):
            yield await self.synth(s)
