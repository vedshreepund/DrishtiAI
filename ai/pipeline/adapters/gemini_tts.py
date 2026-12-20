"""Gemini text-to-speech (SpeechSynthesisPort): reads already-checked text aloud.

Only the text to be spoken is sent: an answer's spoken_text, a validated pause narration, a practice prompt or
feedback. Never the student's audio. Gemini returns 16-bit mono PCM; it is wrapped in a WAV header so browsers and
phones can play it directly. Results are cached by model, voice and text, so repeated narrations cost nothing.
"""

from __future__ import annotations

import asyncio
import io
import json
import re
import time
import wave
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from ..config import PipelineConfig
from ..contracts import RequestContext
from ..errors import ConfigurationError, OutputValidationError, ProviderError
from .credentials import require_secret

_TRANSIENT = {429, 500, 502, 503, 504}
DEFAULT_VOICE = "Kore"


@dataclass(frozen=True, slots=True)
class SpeechCallRecord:
    """Operational metadata only (never the text)."""

    characters: int
    latency_ms: int
    audio_ms: int
    cached: bool


def pcm_to_wav(pcm: bytes, rate: int = 24_000) -> bytes:
    """Wrap 16-bit little-endian mono PCM in a WAV container."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(pcm)
    return buffer.getvalue()


def _rate(mime_type: str | None) -> int:
    match = re.search(r"rate=(\d+)", mime_type or "")
    return int(match.group(1)) if match else 24_000


class GeminiSpeechSynthesis:
    """SpeechSynthesisPort backed by a Gemini TTS model; one call per text, cached as WAV."""

    def __init__(self, model: str, *, api_key: str | None = None, client: object | None = None,
                 cache_dir: str | Path | None = None, max_calls: int = 500, timeout_seconds: int = 60) -> None:
        if not isinstance(model, str) or not model.strip():
            raise ConfigurationError("Set DRISHTIAI_TTS_MODEL to a Gemini TTS model identifier.")
        self.model = model.strip()
        self.max_calls = max_calls
        self.calls: list[SpeechCallRecord] = []
        self.errors: list[str] = []
        self.cache_dir = Path(cache_dir) if cache_dir is not None else None
        if self.cache_dir is not None:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
        if client is None:
            key = api_key or require_secret("GEMINI_API_KEY")
            try:
                from google import genai
            except ImportError as exc:
                raise ConfigurationError("Install google-genai to use Gemini speech synthesis.") from exc
            client = genai.Client(api_key=key, http_options={"timeout": timeout_seconds * 1000})
        if not callable(getattr(getattr(client, "models", None), "generate_content", None)):
            raise ConfigurationError("Gemini client must expose models.generate_content.")
        self._client = client

    @classmethod
    def from_config(cls, config: PipelineConfig, **kwargs) -> "GeminiSpeechSynthesis":
        return cls(config.tts_model or "", timeout_seconds=config.provider_timeout_seconds, **kwargs)

    def _config(self, voice: str) -> dict:
        return {"response_modalities": ["AUDIO"], "temperature": 0,
                "speech_config": {"voice_config": {"prebuilt_voice_config": {"voice_name": voice}}}}

    def wav(self, text: str, voice: str = DEFAULT_VOICE) -> bytes:
        """Synchronous synthesis: WAV bytes for the text (cached)."""
        voice = voice or DEFAULT_VOICE
        cache = None
        if self.cache_dir is not None:
            key = sha256(json.dumps([self.model, voice, text]).encode()).hexdigest()[:32]
            cache = self.cache_dir / f"tts-{key}.wav"
            if cache.is_file():
                data = cache.read_bytes()
                self.calls.append(SpeechCallRecord(len(text), 0, _wav_ms(data), True))
                return data
        if sum(not call.cached for call in self.calls) >= self.max_calls:
            raise ProviderError("Speech synthesis call budget for this process is exhausted.")
        started, attempts = time.monotonic(), 0
        while True:
            attempts += 1
            try:
                response = self._client.models.generate_content(model=self.model, contents=text, config=self._config(voice))
                break
            except Exception as exc:
                status = getattr(exc, "code", None)
                self.errors.append(f"{type(exc).__name__} {status} {str(getattr(exc, 'message', '') or '')[:300]}".strip())
                if attempts == 1 and status in _TRANSIENT:
                    time.sleep(1.0)
                    continue
                if status in (401, 403):
                    raise ProviderError("Gemini rejected the API key or TTS model access.") from exc
                raise
        try:
            part = response.candidates[0].content.parts[0].inline_data
            pcm, mime = part.data, part.mime_type
        except (AttributeError, IndexError, TypeError) as exc:
            raise OutputValidationError("Speech model returned no audio.") from exc
        if not isinstance(pcm, bytes) or not pcm:
            raise OutputValidationError("Speech model returned empty audio.")
        data = pcm_to_wav(pcm, _rate(mime))
        if cache is not None:
            cache.write_bytes(data)
        self.calls.append(SpeechCallRecord(len(text), int((time.monotonic() - started) * 1000), _wav_ms(data), False))
        return data

    async def synthesise(self, text: str, voice: str, context: RequestContext, config: PipelineConfig):
        """SpeechSynthesisPort: yields one WAV payload (the provider call runs off the event loop)."""
        yield await asyncio.to_thread(self.wav, text, voice)


def _wav_ms(data: bytes) -> int:
    with wave.open(io.BytesIO(data), "rb") as audio:
        return int(audio.getnframes() * 1000 / audio.getframerate())
