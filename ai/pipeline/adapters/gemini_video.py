"""Gemini multimodal observation of public YouTube clips (design §5 observe_window), VideoObservationPort.

Only the public YouTube URL and clip offsets are sent. Gemini returns proposals, separated into what is visible
on screen and what is spoken. The pipeline validates observations before use.
Timestamps are model estimates (timing_basis="estimate").

Gemini is asked for timestamps from the start of the full video; they are converted to the clip-relative
milliseconds the pipeline expects. Observations outside the clip are clamped when within a small tolerance and
otherwise dropped and counted.
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from ..errors import ConfigurationError, OutputValidationError, ProviderError
from ..live.video_records import VideoMetadata, VideoRef, Window, WindowObservation
from ..ports import SourceRequest
from .credentials import require_secret

logger = logging.getLogger("pipeline.adapters.gemini_video")
_TRANSIENT = {429, 500, 502, 503, 504}
TOLERANCE_MS = 3_000

INSTRUCTION = """You watch one clip of an educational video and record what a blind student would need.
Return JSON {"observations": [...]}. Each observation covers one span of time in which one on-screen item
(a graph, equation, diagram, table, slide or written text) is in one state, or one span of explanation.
Fields:
- start, end: timestamps "MM:SS" measured from the start of the FULL video (not the clip). Estimates are fine.
- track_id: a short stable name for the on-screen item, reused while the same item stays on screen
  (e.g. "graph_main", "equation_1", "slide"). Use "narration" for speech-only spans.
- state_id: a short name for the item's current state; change it whenever the item visibly changes
  (e.g. "graph_main_axes", "graph_main_curve_drawn").
- visible: short facts that are visibly on screen in this state, copied exactly where text or maths is shown
  (e.g. "y = x^2 - 4", "x-axis labelled time (s)", "curve crosses the x-axis at -2 and 2"). Plain text, no LaTeX.
- spoken: short summaries of what the speaker says in this span.
- uncertain: true if anything you report is hard to read or hear.
- relevance: "relevant" for teaching content, "irrelevant" for intros, adverts or channel promotion, "unclear" otherwise.
Rules: report only what is in this clip. Never add facts from subject knowledge. Never describe something before it
appears. Prefer several short facts over one long one."""

SCHEMA = {"type": "object", "properties": {"observations": {"type": "array", "items": {"type": "object", "properties": {
    "start": {"type": "string"}, "end": {"type": "string"}, "track_id": {"type": "string"}, "state_id": {"type": "string"},
    "visible": {"type": "array", "items": {"type": "string"}}, "spoken": {"type": "array", "items": {"type": "string"}},
    "uncertain": {"type": "boolean"}, "relevance": {"type": "string", "enum": ["relevant", "irrelevant", "unclear"]}},
    "required": ["start", "end", "track_id", "state_id", "visible", "spoken", "uncertain", "relevance"]}}},
    "required": ["observations"]}


@dataclass(frozen=True, slots=True)
class VideoCallRecord:
    """Operational metadata only."""

    window_start_ms: int
    window_end_ms: int
    latency_ms: int
    input_tokens: int | None
    output_tokens: int | None
    observations: int
    dropped: int
    cached: bool


def timestamp_ms(value: str) -> int:
    """Parse "MM:SS", "H:MM:SS" or plain seconds into milliseconds."""
    text = (value or "").strip()
    match = re.fullmatch(r"(?:(\d+):)?(\d+):(\d{1,2})(?:\.(\d+))?", text)
    if match:
        hours, minutes, seconds, fraction = match.groups()
        whole = (int(hours or 0) * 60 + int(minutes)) * 60 + int(seconds)
        return whole * 1000 + (int((fraction or "0")[:3].ljust(3, "0")) if fraction else 0)
    if re.fullmatch(r"\d+(?:\.\d+)?s?", text):
        return int(float(text.rstrip("s")) * 1000)
    raise OutputValidationError("Video model returned an unreadable timestamp.")


def _clean_list(values: object, limit: int = 12) -> tuple[str, ...]:
    result = []
    for value in values if isinstance(values, list) else []:
        if isinstance(value, str) and value.strip():
            result.append(value.strip()[:500])
    return tuple(dict.fromkeys(result))[:limit]


def _slug(value: object, fallback: str) -> str:
    text = re.sub(r"[^A-Za-z0-9_.:-]+", "_", value.strip())[:120] if isinstance(value, str) else ""
    return text.strip("_") or fallback


class GeminiVideoObserver:
    """VideoObservationPort: metadata from an injected resolver, observations from Gemini."""

    def __init__(self, model: str, metadata, *, api_key: str | None = None, client: object | None = None,
                 fps: float = 1.0, cache_only: bool = False, cache_dir: str | Path | None = None, max_calls: int = 40,
                 timeout_seconds: int = 300) -> None:
        if not isinstance(model, str) or not model.strip():
            raise ConfigurationError("Set DRISHTIAI_VIDEO_MODEL to a Gemini video-capable model identifier.")
        if not callable(getattr(metadata, "resolve", None)):
            raise ConfigurationError("A video metadata resolver is required.")
        self.model = model.strip()
        self.metadata = metadata
        self.fps = fps
        self.max_calls = max_calls
        self.calls: list[VideoCallRecord] = []
        self.errors: list[str] = []
        self.cache_dir = Path(cache_dir) if cache_dir is not None else None
        if self.cache_dir is not None:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.cache_only = cache_only
        if cache_only:
            return
        if client is None:
            key = api_key or require_secret("GEMINI_API_KEY")
            try:
                from google import genai
            except ImportError as exc:
                raise ConfigurationError("Install google-genai to use the Gemini video adapter.") from exc
            client = genai.Client(api_key=key, http_options={"timeout": timeout_seconds * 1000})
        if not callable(getattr(getattr(client, "models", None), "generate_content", None)):
            raise ConfigurationError("Gemini client must expose models.generate_content.")
        self._client = client

    @property
    def version(self) -> str:
        recipe = json.dumps([INSTRUCTION, SCHEMA, self.fps, TOLERANCE_MS], sort_keys=True)
        return f"gemini-video-{sha256(recipe.encode()).hexdigest()[:10]}:{self.model}"

    def resolve_video(self, video_id: str, request: SourceRequest) -> VideoMetadata:
        return self.metadata.resolve(video_id)

    def _contents(self, ref: VideoRef, window: Window, prompt: str):
        start, end = f"{window.start_ms / 1000:g}s", f"{window.end_ms / 1000:g}s"
        try:
            from google.genai import types
            part = types.Part(file_data=types.FileData(file_uri=ref.url, mime_type="video/*"),
                              video_metadata=types.VideoMetadata(start_offset=start, end_offset=end, fps=self.fps))
        except ImportError:  # fake clients in provider-independent tests
            part = {"file_data": {"file_uri": ref.url, "mime_type": "video/*"},
                    "video_metadata": {"start_offset": start, "end_offset": end, "fps": self.fps}}
        return [part, prompt]

    def _payload(self, ref: VideoRef, window: Window) -> tuple[dict, bool, object]:
        prompt = (f"This clip runs from {window.start_ms // 60000:02d}:{window.start_ms // 1000 % 60:02d} to "
                  f"{window.end_ms // 60000:02d}:{window.end_ms // 1000 % 60:02d} of the full video.")
        cache = None
        if self.cache_dir is not None:
            key = sha256(json.dumps([self.version, ref.metadata.video_id, ref.metadata.source_version,
                                     window.start_ms, window.end_ms]).encode()).hexdigest()[:32]
            cache = self.cache_dir / f"video-{key}.json"
            if cache.is_file():
                return json.loads(cache.read_text(encoding="utf-8")), True, None
        if self.cache_only:
            raise ConfigurationError("Missing cached lesson reading.")
        if sum(not call.cached for call in self.calls) >= self.max_calls:
            raise ProviderError("Video adapter call budget for this process is exhausted.")
        config = {"system_instruction": INSTRUCTION, "response_mime_type": "application/json",
                  "response_json_schema": SCHEMA, "temperature": 0, "max_output_tokens": 16384}
        attempts, response = 0, None
        while True:
            attempts += 1
            try:
                response = self._client.models.generate_content(model=self.model, contents=self._contents(ref, window, prompt),
                                                                config=config)
                break
            except Exception as exc:
                status = getattr(exc, "code", None)
                self.errors.append(f"{type(exc).__name__} {status} {getattr(exc, 'status', '')} "
                                   f"{str(getattr(exc, 'message', '') or '')[:300]}".strip())
                if attempts == 1 and status in _TRANSIENT:
                    time.sleep(2.0)
                    continue
                if status in (401, 403):
                    raise ProviderError("Gemini rejected the API key, model access or this video.") from exc
                raise
        try:
            payload = json.loads(response.text or "")
        except (TypeError, ValueError) as exc:
            raise OutputValidationError("Video model returned malformed JSON.") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("observations"), list):
            raise OutputValidationError("Video model returned no observation list.")
        if cache is not None:
            cache.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return payload, False, response

    def observe_window(self, ref: VideoRef, window: Window, request: SourceRequest) -> tuple[WindowObservation, ...]:
        started = time.monotonic()
        payload, cached, response = self._payload(ref, window)
        observations, dropped = [], 0
        for index, raw in enumerate(payload["observations"][:128]):
            try:
                start = timestamp_ms(raw.get("start")) - window.start_ms
                end = timestamp_ms(raw.get("end")) - window.start_ms
                if start < -TOLERANCE_MS or end > window.duration_ms + TOLERANCE_MS or end <= start:
                    raise OutputValidationError("observation outside the clip")
                start, end = max(0, start), min(window.duration_ms, end)
                if end <= start:
                    raise OutputValidationError("observation collapsed after clamping")
                observations.append(WindowObservation(
                    start, end, _slug(raw.get("track_id"), f"item_{index}"), _slug(raw.get("state_id"), f"state_{index}"),
                    _clean_list(raw.get("visible")), _clean_list(raw.get("spoken")), bool(raw.get("uncertain")),
                    raw.get("relevance") if raw.get("relevance") in ("relevant", "irrelevant", "unclear") else "unclear"))
            except Exception:
                dropped += 1
        usage = getattr(response, "usage_metadata", None)
        self.calls.append(VideoCallRecord(window.start_ms, window.end_ms, int((time.monotonic() - started) * 1000),
                                          getattr(usage, "prompt_token_count", None),
                                          None if usage is None else (getattr(usage, "candidates_token_count", None) or 0)
                                          + (getattr(usage, "thoughts_token_count", None) or 0),
                                          len(observations), dropped, cached))
        logger.info("video window=%d-%d observations=%d dropped=%d cached=%s",
                    window.start_ms, window.end_ms, len(observations), dropped, cached)
        return tuple(observations)
