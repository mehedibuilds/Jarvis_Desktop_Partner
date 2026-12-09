from datetime import datetime

import pytest

from brain import persona
from brain.vault import MemoryStore, Vault, VaultError

BN = {"speech_lang": "bn", "address": "স্যার"}
EN = {"speech_lang": "en", "address": "স্যার"}


def test_honorific_goes_before_the_final_stop():
    assert persona.addressed("হয়ে গেছে।", BN) == "হয়ে গেছে, স্যার।"
    assert persona.addressed("Done.", EN) == "Done, sir."
    assert persona.addressed("Done", EN) == "Done, sir."
    assert persona.addressed("", EN) == ""


def test_custom_address_is_used_in_both_languages():
    assert persona.addressed("Done.", {"speech_lang": "en", "address": "boss"}) == "Done, boss."
    assert persona.addressed("হয়ে গেছে।", {"speech_lang": "bn", "address": "বস"}) == "হয়ে গেছে, বস।"


def test_every_fixed_line_exists_in_both_languages_and_bangla_is_bangla():
    assert set(persona._BN) == set(persona._EN)
    for key in persona._BN:
        assert any("ঀ" <= c <= "৿" for c in persona.line(key, BN)), key
        assert not any("ঀ" <= c <= "৿" for c in persona.line(key, EN)), key


def test_greeting_follows_the_time_of_day():
    assert persona.greeting(BN, datetime(2026, 1, 1, 9)).startswith("শুভ সকাল, স্যার")
    assert persona.greeting(BN, datetime(2026, 1, 1, 22)).startswith("শুভ রাত")
    assert persona.greeting(EN, datetime(2026, 1, 1, 9)) == "Good morning. All systems are online, sir."
    assert "evening" in persona.greeting(EN, datetime(2026, 1, 1, 19))


def test_character_prompt_has_the_butler_and_the_honesty_rules():
    p = persona.character("Mehedi", "Monday", BN)
    assert "J.A.R.V.I.S." in p and 'sir' in p and "Never say something is done unless" in p
    assert "Bangla script" in persona.voice_rules(BN) and "British English" in persona.voice_rules(EN)


def test_settings_validate_language_and_english_voice(tmp_path):
    v = Vault(MemoryStore(), tmp_path / "s.json", environ={})
    assert v.voice()["speech_lang"] == "bn" and v.voice()["edge_voice_en"] == "en-GB-RyanNeural"
    v.set_voice("speech_lang", "en")
    v.set_voice("edge_voice_en", "en-GB-ThomasNeural")
    v.set_voice("greeting", False)
    with pytest.raises(VaultError):
        v.set_voice("speech_lang", "fr")
    with pytest.raises(VaultError):
        v.set_voice("edge_voice_en", "bn-BD-PradeepNeural")


def test_english_mode_picks_the_english_edge_voice(tmp_path):
    from brain.voice import VoiceService
    v = Vault(MemoryStore(), tmp_path / "s.json", environ={})
    svc = VoiceService(v, tmp_path / "c")
    assert svc.tts_chain()[0].voice == "bn-BD-PradeepNeural"
    v.set_voice("speech_lang", "en")
    assert svc.tts_chain()[0].voice == "en-GB-RyanNeural"


def test_custom_address_reaches_the_prompt_in_english_mode():
    p = persona.character("Mehedi", "now", {"speech_lang": "en", "address": "boss"})
    assert "boss" in p
