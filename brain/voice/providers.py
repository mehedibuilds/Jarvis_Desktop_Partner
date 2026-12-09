"""Speech providers. Keys come from the Vault and are sent only to the provider that owns them.

STT  Groq Whisper (primary, `bn`), then Gemini audio input as a backup.
TTS  Gemini TTS (Bangla), then optionally Edge's online voice (unofficial, off by default).
Every synthesised sentence is cached on disk, so a repeated reply costs no API call.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import os
import re
import time
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any, AsyncIterator, Awaitable, Callable

import httpx

from brain.bangla import sentences

GROQ_STT_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
# Names and units only. Never the power words (lock, shutdown, restart, cancel): a model that echoes its prompt must not hear a command.
STT_HINT = "জার্ভিস, ভলিউম, ক্রোম, ভিএস কোড, নোটপ্যাড, ক্যালকুলেটর, গান, মিনিট, ঘণ্টা"
HALLUCINATIONS = {"thank you", "thanks for watching", "thank you.", "you", "bye", "ধন্যবাদ", "ধন্যবাদ।",
                  "subtitles by the amara.org community", "ok", "okay"}

Post = Callable[..., Awaitable[Any]]


class VoiceError(RuntimeError):
    """A failure whose message is safe to show (never contains a key)."""


@dataclass
class Audio:
    data: bytes
    mime: str            # "audio/pcm;rate=24000" (s16le mono) or "audio/mpeg"
    source: str = ""     # which voice made it ("edge", "gemini", ...)

    @property
    def rate(self) -> int:
        if "rate=" in self.mime:
            try:
                return int(self.mime.split("rate=")[1].split(";")[0])
            except ValueError:
                pass
        return 24000


_CLIENT: tuple[Any, httpx.AsyncClient] | None = None


def _client() -> httpx.AsyncClient:
    """One kept-alive connection pool per event loop: a new TLS handshake for every sentence you say
    costs a few hundred milliseconds on a slow line, which is most of what 'voice feels slow' is."""
    global _CLIENT
    loop = asyncio.get_running_loop()
    if _CLIENT is None or _CLIENT[0] is not loop or _CLIENT[1].is_closed:
        _CLIENT = (loop, httpx.AsyncClient(timeout=httpx.Timeout(25, connect=8),
                                           limits=httpx.Limits(max_keepalive_connections=4, keepalive_expiry=120)))
    return _CLIENT[1]


async def _httpx_post(url: str, *, headers: dict, json: Any = None, data: dict | None = None,
                      files: dict | None = None) -> Any:
    r = await _client().post(url, headers=headers, json=json, data=data, files=files)
    r.raise_for_status()
    return r.json()


def _http_message(provider: str, e: Exception) -> str:
    if isinstance(e, httpx.HTTPStatusError):
        code = e.response.status_code
        hint = {401: "key rejected", 403: "key not allowed for this", 429: "rate limit reached", 400: "request refused"}.get(code, "error")
        return f"{provider}: {hint} (HTTP {code})"
    return f"{provider}: could not connect ({type(e).__name__})"


_HINT_WORDS = [w.strip() for w in STT_HINT.split(",")]


def echoes_prompt(text: str) -> bool:
    """Whisper sometimes "hears" its own word list in silence. That list holds the name JARVIS, so an
    echo would wake it for nothing; two or more listed words in one short clip is an echo, not speech."""
    if "transcribe this audio" in text.lower():
        return True
    if sum(w in text for w in _HINT_WORDS) < 2:
        return False
    left = text
    for w in _HINT_WORDS:
        left = left.replace(w, "")
    left = re.sub(r"[\s,।.!?]+", "", left)
    return len(left) < 0.25 * len(re.sub(r"[\s,।.!?]+", "", text))     # almost nothing but the list itself


def looks_like_noise(text: str) -> bool:
    t = text.strip().lower()
    return len(t) < 2 or t in HALLUCINATIONS or echoes_prompt(text)


# ------------------------------------------------------------------ STT
class GroqSTT:
    name = "groq"

    def __init__(self, key: str, model: str, post: Post) -> None:
        self.key, self.model, self.post = key, model, post

    async def transcribe(self, wav: bytes, language: str) -> str:
        data = {"model": self.model, "response_format": "json", "temperature": "0", "prompt": STT_HINT}
        if language:
            data["language"] = language
        try:
            body = await self.post(GROQ_STT_URL, headers={"Authorization": f"Bearer {self.key}"}, data=data,
                                   files={"file": ("speech.wav", wav, "audio/wav")})
        except Exception as e:
            raise VoiceError(_http_message("Groq speech-to-text", e)) from None
        return str((body or {}).get("text", "")).strip()


class GeminiSTT:
    name = "gemini"

    def __init__(self, key: str, model: str, post: Post) -> None:
        self.key, self.model, self.post = key, model, post

    async def transcribe(self, wav: bytes, language: str) -> str:
        instruction = ("Transcribe this audio exactly as spoken. The speaker uses Bangla, English or a mix. "
                       "Write Bangla in Bangla script and English words in English. Do not translate and do not answer; "
                       "output only the transcript. The speaker is giving short commands to a PC assistant, so words "
                       f"like these are likely: {STT_HINT}. If there is no speech, output nothing.")
        body = {"contents": [{"parts": [{"text": instruction},
                                         {"inline_data": {"mime_type": "audio/wav", "data": base64.b64encode(wav).decode()}}]}]}
        try:
            r = await self.post(GEMINI_URL.format(model=self.model), headers={"x-goog-api-key": self.key}, json=body)
            return str(r["candidates"][0]["content"]["parts"][0].get("text", "")).strip()
        except (KeyError, IndexError, TypeError):
            return ""
        except Exception as e:
            raise VoiceError(_http_message("Gemini speech-to-text", e)) from None


# ------------------------------------------------------------------ TTS
def _wav_to_pcm(raw: bytes) -> tuple[bytes, int]:
    with wave.open(io.BytesIO(raw)) as w:
        return w.readframes(w.getnframes()), w.getframerate()


class GeminiTTS:
    name = "gemini"
    per_sentence = False   # free quota is counted per request: send the whole reply in one

    def __init__(self, key: str, model: str, voice: str, post: Post) -> None:
        self.key, self.model, self.voice, self.post = key, model, voice, post

    async def synth(self, text: str) -> Audio:
        body = {"contents": [{"parts": [{"text": text}]}],
                "generationConfig": {"responseModalities": ["AUDIO"],
                                     "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": self.voice}}}}}
        try:
            r = await self.post(GEMINI_URL.format(model=self.model), headers={"x-goog-api-key": self.key}, json=body)
            part = r["candidates"][0]["content"]["parts"][0]
            inline = part.get("inlineData") or part.get("inline_data")
            raw = base64.b64decode(inline["data"])
            mime = inline.get("mimeType") or inline.get("mime_type") or ""
        except (KeyError, IndexError, TypeError, ValueError):
            raise VoiceError("Gemini text-to-speech: no audio in the reply (check the TTS model in Settings)") from None
        except Exception as e:
            raise VoiceError(_http_message("Gemini text-to-speech", e)) from None
        if raw[:4] == b"RIFF":
            raw, rate = _wav_to_pcm(raw)
        else:
            rate = 24000
            if "rate=" in mime:
                try:
                    rate = int(mime.split("rate=")[1].split(";")[0])
                except ValueError:
                    pass
        return Audio(raw, f"audio/pcm;rate={rate}", "gemini")


class EdgeTTS:
    """Edge's online read-aloud voice through the `edge-tts` package. Unofficial and keyless, so it
    can break or change; that is why it is a backup that Settings turns on explicitly."""
    name = "edge"
    per_sentence = True    # no quota, so short pieces start playing sooner

    def __init__(self, voice: str) -> None:
        self.voice = voice

    async def synth(self, text: str) -> Audio:
        try:
            import edge_tts
        except ImportError:
            raise VoiceError("Edge voice: run `pip install edge-tts` first") from None
        chunks = bytearray()
        try:
            async for ch in edge_tts.Communicate(text, self.voice, rate="-4%", pitch="-6Hz").stream():   # a little lower and calmer: butler, not announcer
                if ch["type"] == "audio":
                    chunks += ch["data"]
        except Exception as e:
            raise VoiceError(f"Edge voice: {type(e).__name__}") from None
        if not chunks:
            raise VoiceError("Edge voice: no audio returned")
        return Audio(bytes(chunks), "audio/mpeg", "edge")


# ------------------------------------------------------------------ cache
class TTSCache:
    def __init__(self, directory: Path, max_bytes: int = 150 * 2**20) -> None:
        self.dir, self.max = directory, max_bytes

    def _key(self, provider: str, voice: str, text: str) -> Path:
        return self.dir / (hashlib.sha1(f"{provider}|{voice}|{text}".encode()).hexdigest() + ".bin")

    def get(self, provider: str, voice: str, text: str) -> Audio | None:
        p = self._key(provider, voice, text)
        try:
            raw = p.read_bytes()
            mime, _, data = raw.partition(b"\n")
            os.utime(p)
            return Audio(data, mime.decode())
        except OSError:
            return None
        except ValueError:                      # a half-written entry: drop it so the sentence can be made again
            p.unlink(missing_ok=True)
            return None

    def put(self, provider: str, voice: str, text: str, audio: Audio) -> None:
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            target = self._key(provider, voice, text)
            tmp = target.with_suffix(".tmp")
            tmp.write_bytes(audio.mime.encode() + b"\n" + audio.data)
            os.replace(tmp, target)                # atomic: a crash never leaves a truncated entry
            self._evict()
        except OSError:
            pass

    def _evict(self) -> None:
        files = sorted(self.dir.glob("*.bin"), key=lambda f: f.stat().st_mtime)
        total = sum(f.stat().st_size for f in files)
        while files and total > self.max:
            f = files.pop(0)
            total -= f.stat().st_size
            f.unlink(missing_ok=True)


# ------------------------------------------------------------------ the service
class VoiceService:
    """Builds the provider chains from the Vault on every call, so a new key works at once."""

    def __init__(self, vault, cache_dir: Path | None = None, post: Post = _httpx_post) -> None:
        self.vault = vault
        self.post = post
        self.cache = TTSCache(cache_dir or (Path.home() / ".jarvis" / "tts_cache"))
        self._cool: dict[str, float] = {}      # provider name -> time it may be tried again
        self._last_tts = ""                    # name of the provider that made the latest clip

    # ---- chains
    def stt_chain(self) -> list:
        cfg = self.vault.voice()
        chain: list = []
        for k in self.vault.keys_for_env("GROQ_API_KEY")[:1]:
            chain.append(GroqSTT(k, cfg["groq_stt_model"], self.post))
        for k in self.vault.keys_for_env("GEMINI_API_KEY")[:1]:
            chain.append(GeminiSTT(k, cfg["gemini_stt_model"], self.post))
        # Plain Whisper (what Groq serves) is weak at Bangla; Gemini reads it far better, so it goes first.
        if cfg["stt_first"] == "gemini":
            chain.sort(key=lambda p: p.name != "gemini")
        return chain

    def tts_chain(self) -> list:
        cfg = self.vault.voice()
        chain: list = []
        for k in self.vault.keys_for_env("GEMINI_API_KEY")[:1]:
            chain.append(GeminiTTS(k, cfg["gemini_tts_model"], cfg["tts_voice"], self.post))
        if cfg["edge_backup"]:
            edge = EdgeTTS(cfg["edge_voice_en"] if cfg.get("speech_lang") == "en" else cfg["edge_voice"])
            # Edge has no quota, so by default it goes first and Gemini's few free requests are kept in reserve.
            chain.insert(0, edge) if cfg["edge_first"] else chain.append(edge)
        return chain

    def _cooling(self, name: str) -> bool:
        return self._cool.get(name, 0) > time.monotonic()

    def _cool_down(self, name: str, message: str) -> None:
        """A provider that said 'rate limit' is skipped for a while instead of being asked again every sentence."""
        if "rate limit" in message:
            self._cool[name] = time.monotonic() + 180

    def status(self) -> dict:
        return {"stt": [p.name for p in self.stt_chain()], "tts": [p.name for p in self.tts_chain()],
                "ready": bool(self.stt_chain())}

    # ---- speech to text
    async def transcribe(self, wav: bytes) -> str:
        chain = self.stt_chain()
        if not chain:
            raise VoiceError("no speech-to-text key: add a Groq or Gemini key in Settings")
        lang = self.vault.voice()["stt_language"]
        errors: list[str] = []
        text = ""
        for p in [p for p in chain if not self._cooling("stt-" + p.name)] or chain:
            try:
                text = await p.transcribe(wav, lang)
            except VoiceError as e:
                errors.append(str(e))
                self._cool_down("stt-" + p.name, str(e))
                continue
            if not looks_like_noise(text):
                return text                 # an empty answer from one provider is worth a second opinion
        if text or not errors:
            return text
        raise VoiceError("; ".join(errors))

    # ---- text to speech
    async def synth(self, text: str) -> Audio:
        chain = self.tts_chain()
        if not chain:
            raise VoiceError("no text-to-speech key: add a Gemini key in Settings")
        cfg = self.vault.voice()
        errors: list[str] = []
        live = [p for p in chain if not self._cooling(p.name)] or chain
        for p in live:
            voice = cfg["tts_voice"] if p.name == "gemini" else (cfg["edge_voice_en"] if cfg.get("speech_lang") == "en" else cfg["edge_voice"])
            hit = self.cache.get(p.name, voice, text)
            if hit:
                self._last_tts = p.name
                hit.source = p.name
                return hit
            try:
                audio = await p.synth(text)
            except VoiceError as e:
                errors.append(str(e))
                self._cool_down(p.name, str(e) if p.name == "gemini" else "rate limit")   # a failing voice is skipped for a while
                continue
            self.cache.put(p.name, voice, text, audio)
            self._last_tts = p.name
            return audio
        raise VoiceError("; ".join(errors))

    async def speak(self, text: str) -> AsyncIterator[Audio]:
        """One Audio per sentence when the provider has no quota (first words play sooner);
        one Audio for the whole reply when requests are what is limited (Gemini free tier)."""
        chain = [p for p in self.tts_chain() if not self._cooling(p.name)]
        if chain and not getattr(chain[0], "per_sentence", True):
            whole = " ".join(sentences(text))
            if whole:
                yield await self.synth(whole)
            return
        parts = sentences(text)
        if not parts:
            return
        cur = await self.synth(parts[0])
        for i in range(len(parts)):
            rest = parts[i + 1:]
            if rest and cur.source == "gemini":       # fell back to a request-limited voice: the rest goes as ONE request
                yield cur
                yield await self.synth(" ".join(rest))
                return
            # start making the next sentence before this one is sent, so there is no gap between them
            nxt = asyncio.ensure_future(self.synth(rest[0])) if rest else None
            try:
                yield cur
                if nxt is None:
                    return
                cur = await nxt
            finally:
                if nxt is not None and not nxt.done():
                    nxt.cancel()

    async def prewarm(self, texts: list[str]) -> None:
        """Make the short fixed lines (greeting, 'Yes, sir?') ahead of time, so they play with no wait.
        Only for a voice with no quota; Gemini's few free requests are never spent on this."""
        chain = self.tts_chain()
        if not chain or not getattr(chain[0], "per_sentence", False):
            return
        for t in texts:
            for piece in sentences(t):
                try:
                    await self.synth(piece)
                except VoiceError:
                    return
