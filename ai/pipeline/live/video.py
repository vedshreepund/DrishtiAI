"""Live YouTube analysis, conservative narration and scoped graph integration."""

import re
from dataclasses import replace
from math import ceil

from ..contracts import VideoLocation, require_integer
from ..errors import AccessDeniedError, FeatureUnavailableError, InputValidationError, OutputValidationError
from ..graph.schema import normalize_label
from ..ports import SourceRequest
from .video_records import (EstimatedGap, GapPolicy, DescriptionCue, GapDecision, Observation, ValidatedFact, SilenceInterval,
                            VideoMetadata, VideoObservationPort, VideoPolicy, VideoRef,
                            Window, WindowObservation)


def resolve_video(video_id: str, request: SourceRequest, provider: VideoObservationPort) -> VideoRef:
    """Resolve a canonical ID and verify explicit provider public playback permission."""
    if not isinstance(video_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        raise InputValidationError("Expected a canonical YouTube ID.")
    request.context.require_lesson(request.lesson_id, request.context.owner_scope)
    result = provider.resolve_video(video_id, request)
    if not isinstance(result, VideoMetadata) or result.video_id != video_id:
        raise OutputValidationError("Metadata does not match the requested YouTube video.")
    if not result.available or not result.public or not result.permitted:
        raise AccessDeniedError("Video is unavailable, non-public or outside permitted provider use.")
    if result.duration_ms > request.config.max_video_ms:
        raise InputValidationError("Video exceeds the configured duration limit.")
    return VideoRef(result)


def plan_windows(ref: VideoRef, policy: VideoPolicy) -> tuple[Window, ...]:
    """Plan overlapping bounded clips, counting repeated context against the budget."""
    duration = ref.metadata.duration_ms
    if not ref.metadata.supports_clipping:
        if duration > policy.max_analysis_ms:
            raise FeatureUnavailableError("Provider cannot clip this video within the analysis budget.")
        return (Window(0, duration),)
    windows = []
    start = 0
    budget = policy.max_analysis_ms
    while start < duration and len(windows) < policy.max_windows and budget > 0:
        end = min(duration, start + policy.window_ms, start + budget)
        # Avoid buying a trailing clip consisting solely of already-analysed overlap.
        if windows and end <= windows[-1].end_ms:
            break
        windows.append(Window(start, end))
        budget -= end - start
        if end == duration or budget <= policy.overlap_ms or end - start <= policy.overlap_ms:
            break
        start = end - policy.overlap_ms
    return tuple(windows)


def observe_window(ref: VideoRef, window: Window, request: SourceRequest, provider: VideoObservationPort,
                   policy: VideoPolicy) -> tuple[WindowObservation, ...]:
    """Call the injected provider and reject malformed, excessive or out-of-window observations."""
    if window.end_ms > ref.metadata.duration_ms or (not ref.metadata.supports_clipping and
            (window.start_ms != 0 or window.end_ms != ref.metadata.duration_ms)):
        raise InputValidationError("Requested observation window is unsupported by the resolved source.")
    response = provider.observe_window(ref, window, request)
    if type(response) is not tuple or len(response) > policy.max_observations_per_window:
        raise OutputValidationError("Provider exceeded the bounded observation response contract.")
    if any(not isinstance(item, WindowObservation) or item.end_ms > window.duration_ms for item in response):
        raise OutputValidationError("Observation must be typed and relative to the requested window.")
    return response


def _identity(item: Observation) -> tuple:
    """Only identical state content and provenance can be deduplicated."""
    return (item.track_id, item.state_id, tuple(sorted(item.visible)), tuple(sorted(item.spoken)),
            item.uncertain, item.relevance, item.timing_basis)


def align_observations(windows: tuple[tuple[Window, tuple[WindowObservation, ...]], ...], duration_ms: int) -> tuple[Observation, ...]:
    """Translate relative times once and merge overlapping, identical state observations."""
    absolute = []
    for window, proposals in windows:
        if window.end_ms > duration_ms:
            raise OutputValidationError("Analysis window exceeds resolved source duration.")
        for item in proposals:
            if not isinstance(item, WindowObservation) or item.end_ms > window.duration_ms:
                raise OutputValidationError("Relative observation exceeds analysis window.")
            absolute.append(Observation(VideoLocation(window.start_ms + item.start_ms, window.start_ms + item.end_ms),
                                        item.track_id, item.state_id, item.visible, item.spoken, item.uncertain, item.relevance))
    groups = {}
    for item in sorted(absolute, key=lambda value: (value.location.time_ms, value.location.end_ms)):
        group = groups.setdefault(_identity(item), [])
        if group and item.location.time_ms < group[-1].location.end_ms:
            previous = group[-1]
            group[-1] = replace(previous, location=VideoLocation(previous.location.time_ms,
                                                                 max(previous.location.end_ms, item.location.end_ms)))
        else:
            group.append(item)
    return tuple(sorted((item for group in groups.values() for item in group),
                        key=lambda value: (value.location.time_ms, value.location.end_ms, value.track_id, value.state_id)))


def validate_observation(observation: Observation) -> tuple[ValidatedFact, ...]:
    facts = []
    for modality, proposals in (("visible", observation.visible), ("spoken", observation.spoken)):
        for text in proposals:
            state = "disputed" if observation.uncertain or observation.relevance != "relevant" else "accepted"
            facts.append(ValidatedFact(text, modality, state))
    return tuple(facts)


def classify_gap(observation: Observation, facts: tuple[ValidatedFact, ...],
                 speech_context: tuple[ValidatedFact, ...] = ()) -> GapDecision:
    """Identify exact validated visible facts absent from validated speech; keep uncertainty explicit."""
    visible = tuple(fact.text for fact in facts if fact.modality == "visible" and fact.review_state == "accepted")
    if observation.uncertain or observation.relevance == "unclear" or any(
            fact.modality == "visible" and fact.review_state != "accepted" for fact in facts):
        return GapDecision("unclear", "Visible evidence is incomplete, uncertain or unsupported.")
    if not visible:
        return GapDecision("irrelevant", "No validated visual content requires narration.")
    if observation.relevance == "irrelevant":
        return GapDecision("unclear", "Visual relevance is uncertain.")
    if any(fact.modality == "spoken" and fact.review_state in ("proposed", "disputed")
           for fact in (*facts, *speech_context)):
        return GapDecision("unclear", "Spoken coverage is uncertain.")
    spoken = {normalize_label(fact.text) for fact in (*facts, *speech_context)
              if fact.modality == "spoken" and fact.review_state == "accepted"}
    missing = tuple(text for text in visible if normalize_label(text) not in spoken)
    if not missing:
        return GapDecision("already_explained", "Validated speech already expresses the validated visible facts.")
    if len(missing) < len(visible):
        return GapDecision("partial", "Validated speech covers only some visible facts.", missing)
    return GapDecision("essential", "Validated visible facts are absent from the validated speech.", missing)


def schedule_gap(gap: EstimatedGap, text: str, policy: GapPolicy) -> tuple[int, int, int, bool] | None:
    """Place narration in an estimated gap: (play_at, pause_at, estimated speech ms, fits), or None if too short.

    Wide margins absorb timing error; the player pauses the video at pause_at if the narration is still running.
    """
    if gap.end_ms - gap.start_ms < policy.min_gap_ms or not text.strip():
        return None
    play_at, pause_at = gap.start_ms + policy.margin_ms, gap.end_ms - policy.margin_ms
    speech = max(1, ceil(len(text.split()) * 60_000 / policy.words_per_minute))
    return play_at, pause_at, speech, play_at + speech <= pause_at


def merge_window_gaps(per_window: tuple[tuple[EstimatedGap, ...], ...]) -> tuple[EstimatedGap, ...]:
    """Combine gaps from overlapping windows: a gap overlapping an earlier-kept one is a duplicate report."""
    kept: list[EstimatedGap] = []
    for gap in sorted((gap for gaps in per_window for gap in gaps), key=lambda item: (item.start_ms, -item.end_ms)):
        if kept and gap.start_ms < kept[-1].end_ms:
            continue
        kept.append(gap)
    return tuple(kept)


def schedule_description(decision: GapDecision, observed_ms: int, policy: VideoPolicy,
                         pauses: tuple[SilenceInterval, ...] = (), *, duration_ms: int | None = None) -> DescriptionCue | None:
    """Default to pause; schedule automatic narration only in a separately verified safe gap."""
    require_integer(observed_ms, "observed_ms")
    if duration_ms is not None:
        require_integer(duration_ms, "duration_ms", observed_ms + 1)
    if type(pauses) is not tuple or any(not isinstance(pause, SilenceInterval) for pause in pauses):
        raise OutputValidationError("Verified silence must contain typed intervals.")
    if any(duration_ms is None or pause.end_ms > duration_ms for pause in pauses):
        raise OutputValidationError("Verified silence exceeds the resolved duration.")
    if decision.kind not in ("partial", "essential") or not decision.missing:
        return None
    description = ". ".join(text.rstrip(". ") for text in decision.missing) + "."
    elapsed = max(1, ceil(len(description.split()) * 60_000 / policy.words_per_minute))
    for pause in sorted(pauses, key=lambda item: item.start_ms):
        start = max(observed_ms, pause.start_ms) + policy.silence_margin_ms
        if start + elapsed + policy.silence_margin_ms <= pause.end_ms:
            return DescriptionCue(description, "verified_silence", start, elapsed, pause.end_ms)
    return DescriptionCue(description, "pause_video", observed_ms, elapsed)
