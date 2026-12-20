"""Run the pipeline branch's video algorithms on a privately uploaded file instead of a YouTube link.

What is reused unchanged from pipeline/ (the AI branch):
  * GeminiVideoObserver: the observation prompt, response schema, timestamp parsing, retry and cache.
  * pipeline.live.video: plan_windows, observe_window, align_observations, validate_observation,
    classify_gap and schedule_description.

What this module adds, because the pipeline is YouTube-only by design:
  * UploadedVideoRef: the same shape as VideoRef, pointing at a Gemini Files API upload.
  * GeminiUploadedVideoObserver: overrides only how the clip is attached to the request.
  * Transcript-based coverage: a visible fact quoted verbatim in the ASR transcript near the moment
    is treated as already spoken, and gaps of 1.5 s or more between transcript segments count as
    verified silences (the ASR timing is independent of the vision model).
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path

from pipeline.adapters.gemini_video import GeminiVideoObserver
from pipeline.graph.schema import normalize_label
from pipeline.live.video import (align_observations, classify_gap, observe_window, plan_windows,
                                 validate_observation, schedule_description)
from pipeline.live.video_records import GapDecision, Observation, ValidatedFact, SilenceInterval, VideoPolicy

from .errors import ServiceError

GAP_IMPORTANCE = {"essential": 1.0, "partial": 0.6}
FACTS_PER_VERBOSITY = {"concise": 2, "standard": 4, "detailed": 12}
MIN_SILENCE_MS = 1_500
CONTEXT_MS = 3_000
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")

VISUAL_KEYWORDS = (
    ("equation", "equation"), ("formula", "equation"), ("graph", "graph"), ("plot", "graph"),
    ("chart", "graph"), ("table", "table"), ("code", "code"), ("diagram", "diagram"), ("circuit", "diagram"),
    ("flow", "diagram"), ("map", "diagram"), ("slide", "slide_text"), ("text", "slide_text"),
    ("board", "slide_text"), ("animation", "animation"), ("demo", "demonstration"), ("experiment", "demonstration"),
)


@dataclass(frozen=True, slots=True)
class UploadedVideoMetadata:
    """Duck-typed stand-in for VideoMetadata, whose validator only accepts YouTube IDs."""

    video_id: str
    duration_ms: int
    source_version: str
    supports_clipping: bool = True
    available: bool = True
    public: bool = False
    permitted: bool = True


@dataclass(frozen=True, slots=True)
class UploadedVideoRef:
    metadata: UploadedVideoMetadata
    url: str
    mime_type: str


class _NoMetadata:
    def resolve(self, video_id):  # pragma: no cover - uploads are never resolved through YouTube
        raise ServiceError("NOT_SUPPORTED", "Uploaded videos are not resolved through YouTube.", 400, retryable=False)


class GeminiUploadedVideoObserver(GeminiVideoObserver):
    """The pipeline observer with the clip attached as a Files API upload instead of a YouTube URL."""

    def __init__(self, model: str, *, client=None, api_key: str | None = None, cache_dir: str | Path | None = None,
                 max_calls: int = 40, fps: float = 1.0, timeout_seconds: int = 300) -> None:
        super().__init__(model, _NoMetadata(), api_key=api_key, client=client, fps=fps, cache_dir=cache_dir,
                         max_calls=max_calls, timeout_seconds=timeout_seconds)

    @property
    def client(self):
        return self._client

    def _contents(self, ref, window, prompt):
        start, end = f"{window.start_ms / 1000:g}s", f"{window.end_ms / 1000:g}s"
        try:
            from google.genai import types
            part = types.Part(file_data=types.FileData(file_uri=ref.url, mime_type=ref.mime_type),
                              video_metadata=types.VideoMetadata(start_offset=start, end_offset=end, fps=self.fps))
        except ImportError:  # provider-independent tests use plain dictionaries
            part = {"file_data": {"file_uri": ref.url, "mime_type": ref.mime_type},
                    "video_metadata": {"start_offset": start, "end_offset": end, "fps": self.fps}}
        return [part, prompt]


def upload_to_gemini(client, path: Path, mime_type: str, *, poll_seconds: float = 2.0,
                     timeout_seconds: float = 600, sleep=time.sleep) -> tuple[str, str]:
    """Upload the private file to the Gemini Files API and wait until it can be referenced."""
    try:
        uploaded = client.files.upload(file=str(path), config={"mime_type": mime_type})
    except Exception as exc:
        raise ServiceError("AI_PROVIDER_UPLOAD_FAILED", "The video could not be sent to the AI provider.", 502) from exc
    deadline = time.monotonic() + timeout_seconds
    while True:
        state = str(getattr(getattr(uploaded, "state", None), "name", getattr(uploaded, "state", ""))).upper()
        if state.endswith("ACTIVE"):
            return uploaded.name, uploaded.uri
        if state.endswith("FAILED"):
            raise ServiceError("AI_PROVIDER_REJECTED_VIDEO", "The AI provider could not process this video.", 422,
                               retryable=False)
        if time.monotonic() > deadline:
            raise ServiceError("AI_PROVIDER_TIMEOUT", "The AI provider took too long to accept the video.", 504)
        sleep(poll_seconds)
        uploaded = client.files.get(name=uploaded.name)


def delete_from_gemini(client, name: str) -> None:
    try:
        client.files.delete(name=name)
    except Exception:  # files also expire on the provider side; never fail a finished job on cleanup
        pass


def visual_type(observation: Observation) -> str:
    label = f"{observation.track_id} {observation.state_id}".lower()
    for keyword, kind in VISUAL_KEYWORDS:
        if keyword in label:
            return kind
    return "other"


def transcript_silences(segments: list[dict], duration_ms: int) -> tuple[SilenceInterval, ...]:
    """Gaps of at least MIN_SILENCE_MS between ASR segments, as absolute intervals."""
    # ASR timings can run past the probed duration; clamp before building validated intervals.
    spans = sorted((min(int(float(s["startTime"]) * 1000), duration_ms), min(int(float(s["endTime"]) * 1000),
                    duration_ms)) for s in segments if float(s.get("endTime", 0)) > float(s.get("startTime", 0)))
    gaps, cursor = [], 0
    for start, end in spans:
        if start - cursor >= MIN_SILENCE_MS:
            gaps.append(SilenceInterval(cursor, start))
        cursor = max(cursor, end)
    if duration_ms - cursor >= MIN_SILENCE_MS:
        gaps.append(SilenceInterval(cursor, duration_ms))
    return tuple(gaps)


def nearby_text(segments: list[dict], start_ms: int, end_ms: int) -> tuple[str, float, float]:
    near = [s for s in segments if float(s["endTime"]) * 1000 >= start_ms - CONTEXT_MS
            and float(s["startTime"]) * 1000 <= end_ms + CONTEXT_MS]
    if not near:
        return "", start_ms / 1000, end_ms / 1000
    return (" ".join(str(s.get("text", "")) for s in near).strip(), float(near[0]["startTime"]),
            float(near[-1]["endTime"]))


def without_spoken(decision: GapDecision, spoken_text: str) -> GapDecision:
    """Drop missing facts that the transcript says verbatim (case and spacing ignored)."""
    if decision.kind not in ("partial", "essential") or not spoken_text:
        return decision
    heard = normalize_label(spoken_text)
    missing = tuple(fact for fact in decision.missing if normalize_label(fact) not in heard)
    if missing == decision.missing:
        return decision
    if not missing:
        return GapDecision("already_explained", "The transcript states the visible facts verbatim.")
    return GapDecision("partial", "The transcript states some visible facts verbatim.", missing)


def clean(text: str, limit: int) -> str:
    return _CONTROL.sub(" ", text).strip()[:limit]


def nearest_frame(frames: list[dict], seconds: float) -> str:
    if not frames:
        return ""
    return min(frames, key=lambda f: abs(float(f["timestamp"]) - seconds))["objectKey"]


@dataclass(frozen=True)
class AnalysisResult:
    descriptions: list[dict]
    status: str
    windows: int
    analysed_ms: int
    gaps: int
    rejected: int


def analyse(ref: UploadedVideoRef, observer, *, segments: list[dict], frames: list[dict], verbosity: str,
            max_descriptions: int, policy: VideoPolicy) -> AnalysisResult:
    duration = ref.metadata.duration_ms
    windows = plan_windows(ref, policy)
    observed = tuple((window, observe_window(ref, window, None, observer, policy)) for window in windows)
    observations = align_observations(observed, duration)
    silences = transcript_silences(segments, duration)
    per_cue = FACTS_PER_VERBOSITY.get(verbosity, 4)

    descriptions, seen_states, gaps, rejected = [], set(), 0, 0
    for observation in observations:
        state = (observation.track_id, observation.state_id)
        if observation.track_id == "narration" or state in seen_states:
            continue  # speech-only spans need no description; unchanged states are described once
        seen_states.add(state)
        facts = validate_observation(observation)
        start, end = observation.location.time_ms, observation.location.end_ms
        excerpt, t_start, t_end = nearby_text(segments, start, end)
        speech = tuple(ValidatedFact(clean(s["text"], 500), "spoken", "accepted") for s in segments
                       if str(s.get("text", "")).strip()
                       and float(s["endTime"]) * 1000 >= start - CONTEXT_MS
                       and float(s["startTime"]) * 1000 <= end + CONTEXT_MS)
        decision = without_spoken(classify_gap(observation, facts, speech), excerpt)
        if decision.kind in ("unclear", "irrelevant"):
            rejected += decision.kind == "unclear"
            continue
        if decision.kind in ("partial", "essential"):
            gaps += 1
            decision = replace(decision, missing=decision.missing[:per_cue])
            cue = schedule_description(decision, start, policy, silences, duration_ms=duration)
        else:
            cue = None
        text = cue.description if cue else ". ".join(
            f.text.rstrip(". ") for f in facts if f.modality == "visible" and f.review_state == "accepted") + "."
        cue_start = cue.start_ms if cue else start
        descriptions.append({
            "timestamp": round(cue_start / 1000, 3),
            "endTimestamp": round(max(end, cue_start + 1) / 1000, 3),
            "visualType": visual_type(observation),
            "description": clean(text, 4000),
            "confidence": None,  # Gemini returns no calibrated confidence; never invented
            "importance": GAP_IMPORTANCE.get(decision.kind, 0.0),
            "requiresDescription": cue is not None,
            "reason": clean(decision.reason + " Timing is a model estimate.", 1000),
            "evidence": {"frameObjectKey": nearest_frame(frames, start / 1000), "transcriptStart": round(t_start, 3),
                         "transcriptEnd": round(max(t_end, t_start), 3), "transcriptExcerpt": clean(excerpt, 500)},
            "playbackPolicy": cue.policy if cue else "pause_video",
            "reviewState": "automatic",
        })

    required = [d for d in descriptions if d["requiresDescription"]][:max_descriptions]
    skipped = [d for d in descriptions if not d["requiresDescription"]][:max(0, max_descriptions - len(required))]
    ordered = sorted(required + skipped, key=lambda d: d["timestamp"])
    for index, item in enumerate(ordered, 1):
        item["id"] = f"desc_{index:03d}"
    analysed = sum(w.duration_ms for w in windows)
    covered_to = windows[-1].end_ms if windows else 0
    return AnalysisResult(ordered, "completed" if covered_to >= duration else "partial", len(windows), analysed,
                          gaps, rejected)


def policy_for(duration_ms: int, max_analysis_ms: int) -> VideoPolicy:
    """The pipeline's default 60 s windows with 5 s overlap, sized to the whole video up to the budget."""
    budget = min(duration_ms + 60_000, max_analysis_ms)
    windows = max(1, min(60, -(-budget // 55_000) + 1))
    return VideoPolicy(max_windows=windows, max_analysis_ms=max(budget, 1))


def file_version(path: Path) -> str:
    digest = sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
