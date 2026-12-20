"""Gemini estimate of natural pauses in a YouTube clip's speech, with what is on screen during each (EstimatedGapPort).

Only the public YouTube URL and clip offsets are sent. Gemini listens to the clip and returns the stretches of at
least 1.5 s without speech, and a description of what is on screen during each. These are model estimates
(owner probe on 2026-12-20: about 1 s off at each end on a 25 s pause), never verified silence. Each on-screen text
is checked against scheduling constraints before narration.
"""

from __future__ import annotations

import json
import logging
import time
from hashlib import sha256
from pathlib import Path

from ..errors import ConfigurationError, OutputValidationError, ProviderError
from ..live.video_records import EstimatedGap, VideoRef, Window
from ..ports import SourceRequest
from .credentials import require_secret
from .gemini_video import _TRANSIENT, TOLERANCE_MS, VideoCallRecord, timestamp_ms

logger = logging.getLogger("pipeline.adapters.gemini_pauses")
MIN_GAP_MS = 1_500

INSTRUCTION = """You are timing the soundtrack of an educational video clip so that short spoken descriptions
of the visuals can be played in natural pauses without talking over anyone.

Listen to the audio carefully. Report:
- speech: every stretch where a person is speaking, as start and end times.
- gaps: every stretch of at least 1.5 seconds with no speech (silence, music or sound effects only).
  For each gap give: start, end, what fills it ("silence", "music", "sound effects" or a mix), and
  on_screen: what is shown or happens on screen during the gap, written so it can be read aloud to a learner
  who cannot see the screen. State only what is visible; copy any text, numbers or maths exactly, in plain words
  (no LaTeX). Use an empty string if nothing on screen matters for learning.
All times are "MM:SS.s" measured from the start of the FULL video, not the clip. Be as precise as you can."""

SCHEMA = {"type": "object", "properties": {
    "speech": {"type": "array", "items": {"type": "object", "properties": {
        "start": {"type": "string"}, "end": {"type": "string"}}, "required": ["start", "end"]}},
    "gaps": {"type": "array", "items": {"type": "object", "properties": {
        "start": {"type": "string"}, "end": {"type": "string"}, "audio": {"type": "string"},
        "on_screen": {"type": "string"}}, "required": ["start", "end", "audio", "on_screen"]}}},
    "required": ["speech", "gaps"]}


class GeminiGapFinder:
    """EstimatedGapPort backed by one Gemini call per analysis window, cached by version, video and window."""

    def __init__(self, model: str, *, api_key: str | None = None, client: object | None = None, fps: float = 1.0,
                 cache_dir: str | Path | None = None, max_calls: int = 40, timeout_seconds: int = 300) -> None:
        if not isinstance(model, str) or not model.strip():
            raise ConfigurationError("Set DRISHTIAI_VIDEO_MODEL to a Gemini video-capable model identifier.")
        self.model = model.strip()
        self.fps = fps
        self.max_calls = max_calls
        self.calls: list[VideoCallRecord] = []
        self.errors: list[str] = []
        self.cache_dir = Path(cache_dir) if cache_dir is not None else None
        if self.cache_dir is not None:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
        if client is None:
            key = api_key or require_secret("GEMINI_API_KEY")
            try:
                from google import genai
            except ImportError as exc:
                raise ConfigurationError("Install google-genai to use the Gemini gap finder.") from exc
            client = genai.Client(api_key=key, http_options={"timeout": timeout_seconds * 1000})
        if not callable(getattr(getattr(client, "models", None), "generate_content", None)):
            raise ConfigurationError("Gemini client must expose models.generate_content.")
        self._client = client

    @property
    def version(self) -> str:
        recipe = json.dumps([INSTRUCTION, SCHEMA, self.fps, TOLERANCE_MS, MIN_GAP_MS], sort_keys=True)
        return f"gemini-gaps-{sha256(recipe.encode()).hexdigest()[:10]}:{self.model}"

    def _contents(self, ref: VideoRef, window: Window):
        start, end = f"{window.start_ms / 1000:g}s", f"{window.end_ms / 1000:g}s"
        prompt = (f"This clip runs from {window.start_ms // 60000:02d}:{window.start_ms // 1000 % 60:02d} to "
                  f"{window.end_ms // 60000:02d}:{window.end_ms // 1000 % 60:02d} of the full video.")
        try:
            from google.genai import types
            part = types.Part(file_data=types.FileData(file_uri=ref.url, mime_type="video/*"),
                              video_metadata=types.VideoMetadata(start_offset=start, end_offset=end, fps=self.fps))
        except ImportError:  # fake clients in provider-independent tests
            part = {"file_data": {"file_uri": ref.url, "mime_type": "video/*"},
                    "video_metadata": {"start_offset": start, "end_offset": end, "fps": self.fps}}
        return [part, prompt]

    def _payload(self, ref: VideoRef, window: Window) -> tuple[dict, bool, object]:
        cache = None
        if self.cache_dir is not None:
            key = sha256(json.dumps([self.version, ref.metadata.video_id, ref.metadata.source_version,
                                     window.start_ms, window.end_ms]).encode()).hexdigest()[:32]
            cache = self.cache_dir / f"gaps-{key}.json"
            if cache.is_file():
                return json.loads(cache.read_text(encoding="utf-8")), True, None
        if sum(not call.cached for call in self.calls) >= self.max_calls:
            raise ProviderError("Gap finder call budget for this process is exhausted.")
        config = {"system_instruction": INSTRUCTION, "response_mime_type": "application/json",
                  "response_json_schema": SCHEMA, "temperature": 0, "max_output_tokens": 16384}
        attempts = 0
        while True:
            attempts += 1
            try:
                response = self._client.models.generate_content(model=self.model, contents=self._contents(ref, window),
                                                                config=config)
                break
            except Exception as exc:
                status = getattr(exc, "code", None)
                self.errors.append(f"{type(exc).__name__} {status} {str(getattr(exc, 'message', '') or '')[:300]}".strip())
                if attempts == 1 and status in _TRANSIENT:
                    time.sleep(2.0)
                    continue
                if status in (401, 403):
                    raise ProviderError("Gemini rejected the API key, model access or this video.") from exc
                raise
        try:
            payload = json.loads(response.text or "")
        except (TypeError, ValueError) as exc:
            raise OutputValidationError("Gap finder returned malformed JSON.") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("gaps"), list):
            raise OutputValidationError("Gap finder returned no gap list.")
        if cache is not None:
            cache.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return payload, False, response

    def estimated_gaps(self, ref: VideoRef, window: Window, request: SourceRequest) -> tuple[EstimatedGap, ...]:
        """Absolute-time gaps inside the window, at least MIN_GAP_MS long, sorted and non-overlapping."""
        started = time.monotonic()
        payload, cached, response = self._payload(ref, window)
        gaps, dropped = [], 0
        for raw in payload["gaps"]:
            try:
                start, end = timestamp_ms(str(raw.get("start", ""))), timestamp_ms(str(raw.get("end", "")))
            except OutputValidationError:
                dropped += 1
                continue
            if start < window.start_ms - TOLERANCE_MS or end > window.end_ms + TOLERANCE_MS or end <= start:
                dropped += 1
                continue
            start, end = max(start, window.start_ms), min(end, window.end_ms)
            if end - start < MIN_GAP_MS:
                dropped += 1
                continue
            audio = str(raw.get("audio") or "unknown").strip()[:60] or "unknown"
            gaps.append(EstimatedGap(start, end, audio, " ".join(str(raw.get("on_screen") or "").split())[:600]))
        gaps.sort(key=lambda gap: gap.start_ms)
        kept = []
        for gap in gaps:  # overlapping reports: keep the earlier one
            if kept and gap.start_ms < kept[-1].end_ms:
                dropped += 1
                continue
            kept.append(gap)
        usage = getattr(response, "usage_metadata", None)
        self.calls.append(VideoCallRecord(window.start_ms, window.end_ms, int((time.monotonic() - started) * 1000),
                                          getattr(usage, "prompt_token_count", None), getattr(usage, "candidates_token_count", None),
                                          len(kept), dropped, cached))
        return tuple(kept)
