"""Tests must not depend on the network. The real Edge voice is reachable on a normal machine, so it is
switched off here; tests that need a working Edge voice use their own fake provider."""
import pytest

from brain.voice import providers


@pytest.fixture(autouse=True)
def _edge_voice_offline(monkeypatch):
    async def offline(self, text):
        raise providers.VoiceError("Edge voice: offline in tests")
    monkeypatch.setattr(providers.EdgeTTS, "synth", offline)
