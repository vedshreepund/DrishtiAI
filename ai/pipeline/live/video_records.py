"""Typed boundary for authorised, YouTube-only video analysis."""

import re
from dataclasses import dataclass
from typing import Literal, Protocol

from ..contracts import VideoLocation, require_integer, require_text, require_text_tuple
from ..errors import InputValidationError
from ..ports import SourceRequest


@dataclass(frozen=True, slots=True)
class VideoPolicy:
    """Bound provider calls and analysed milliseconds; overlap counts toward the budget."""

    window_ms: int = 60_000
    overlap_ms: int = 5_000
    max_windows: int = 6
    max_analysis_ms: int = 360_000
    max_observations_per_window: int = 128
    words_per_minute: int = 160
    silence_margin_ms: int = 300

    def __post_init__(self) -> None:
        for key in ("window_ms", "max_windows", "max_analysis_ms", "max_observations_per_window", "words_per_minute", "silence_margin_ms"):
            require_integer(getattr(self, key), key, 1)
        require_integer(self.overlap_ms, "overlap_ms")
        if self.overlap_ms >= self.window_ms or self.max_windows > 60 or self.max_observations_per_window > 256:
            raise InputValidationError("Invalid video window policy or observation budget.")


@dataclass(frozen=True, slots=True)
class VideoMetadata:
    """Provider metadata confirming public, permitted playback and stable content version."""

    video_id: str
    duration_ms: int
    source_version: str
    available: bool
    public: bool
    permitted: bool
    supports_clipping: bool

    def __post_init__(self) -> None:
        if not isinstance(self.video_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", self.video_id):
            raise InputValidationError("Metadata requires a canonical YouTube ID.")
        require_integer(self.duration_ms, "duration_ms", 1)
        require_text(self.source_version, "source version")
        if any(type(getattr(self, name)) is not bool for name in ("available", "public", "permitted", "supports_clipping")):
            raise InputValidationError("Metadata flags must be explicit booleans.")


@dataclass(frozen=True, slots=True)
class VideoRef:
    """Resolved public video with content identity; never accepts local paths or arbitrary URLs."""

    metadata: VideoMetadata

    def __post_init__(self) -> None:
        if not isinstance(self.metadata, VideoMetadata):
            raise InputValidationError("Resolved video requires typed metadata.")

    @property
    def url(self) -> str:
        return "https://www.youtube.com/watch?v=" + self.metadata.video_id


@dataclass(frozen=True, slots=True)
class Window:
    start_ms: int
    end_ms: int

    def __post_init__(self) -> None:
        require_integer(self.start_ms, "start_ms")
        require_integer(self.end_ms, "end_ms", self.start_ms + 1)

    @property
    def duration_ms(self) -> int:
        return self.end_ms - self.start_ms


@dataclass(frozen=True, slots=True)
class WindowObservation:
    """Provider proposal relative to window start, with estimated timing only."""

    start_ms: int
    end_ms: int
    track_id: str
    state_id: str
    visible: tuple[str, ...] = ()
    spoken: tuple[str, ...] = ()
    uncertain: bool = False
    relevance: Literal["relevant", "irrelevant", "unclear"] = "relevant"

    def __post_init__(self) -> None:
        require_integer(self.start_ms, "start_ms")
        require_integer(self.end_ms, "end_ms", self.start_ms + 1)
        for key in ("track_id", "state_id"):
            require_text(getattr(self, key), key)
            if len(getattr(self, key)) > 120:
                raise InputValidationError("Observation identifier is too long.")
        for name in ("visible", "spoken"):
            values = getattr(self, name)
            require_text_tuple(values, name)
            if len(values) > 12 or any(len(value) > 500 for value in values):
                raise InputValidationError("Observation fact budget exceeded.")
        if not self.visible and not self.spoken:
            raise InputValidationError("Observation requires at least one visible or spoken proposal.")
        if type(self.uncertain) is not bool or self.relevance not in ("relevant", "irrelevant", "unclear"):
            raise InputValidationError("Invalid observation uncertainty or relevance.")


@dataclass(frozen=True, slots=True)
class Observation:
    """Absolute source-time observation after window alignment and duplicate suppression."""

    location: VideoLocation
    track_id: str
    state_id: str
    visible: tuple[str, ...]
    spoken: tuple[str, ...]
    uncertain: bool
    relevance: str
    timing_basis: str = "estimate"

    def __post_init__(self) -> None:
        if not isinstance(self.location, VideoLocation) or self.location.end_ms is None:
            raise InputValidationError("An aligned observation requires an absolute video interval.")
        WindowObservation(self.location.time_ms, self.location.end_ms, self.track_id, self.state_id,
                          self.visible, self.spoken, self.uncertain, self.relevance)
        if self.timing_basis != "estimate":
            raise InputValidationError("Window observations cannot assert frame-accurate timing.")


@dataclass(frozen=True, slots=True)
class ValidatedFact:
    text: str
    modality: Literal["visible", "spoken"]
    review_state: Literal["proposed", "accepted", "disputed", "rejected"]

    def __post_init__(self) -> None:
        require_text(self.text, "validated fact text")
        if self.modality not in ("visible", "spoken") or self.review_state not in ("proposed", "accepted", "disputed", "rejected"):
            raise InputValidationError("Invalid validated fact modality or state.")


@dataclass(frozen=True, slots=True)
class GapDecision:
    kind: Literal["already_explained", "partial", "essential", "irrelevant", "unclear"]
    reason: str
    missing: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.kind not in ("already_explained", "partial", "essential", "irrelevant", "unclear"):
            raise InputValidationError("Invalid visual gap decision.")
        require_text(self.reason, "gap reason")
        require_text_tuple(self.missing, "missing facts")
        if bool(self.missing) != (self.kind in ("partial", "essential")):
            raise InputValidationError("Narration gaps require validated missing facts.")


@dataclass(frozen=True, slots=True)
class SilenceInterval:
    """Interval from an independently verified silence adapter, in absolute source time."""

    start_ms: int
    end_ms: int

    def __post_init__(self) -> None:
        Window(self.start_ms, self.end_ms)


@dataclass(frozen=True, slots=True)
class EstimatedGap:
    """A model-estimated stretch without speech, in absolute source time, with what is on screen during it.

    This is an estimate, not a verified silence: it never satisfies SilenceVerificationPort.
    """

    start_ms: int
    end_ms: int
    audio: str
    on_screen: str

    def __post_init__(self) -> None:
        Window(self.start_ms, self.end_ms)
        require_text(self.audio, "gap audio")
        if not isinstance(self.on_screen, str):
            raise InputValidationError("Gap on-screen text must be a string.")


@dataclass(frozen=True, slots=True)
class GapPolicy:
    """Margins for narrating in estimated gaps; wider than for verified silence because timings are estimates."""

    margin_ms: int = 1_000
    min_gap_ms: int = 2_500
    words_per_minute: int = 160

    def __post_init__(self) -> None:
        for key in ("margin_ms", "min_gap_ms", "words_per_minute"):
            require_integer(getattr(self, key), key, 1)
        if self.min_gap_ms <= 2 * self.margin_ms:
            raise InputValidationError("A narratable gap must be longer than both safety margins.")


@dataclass(frozen=True, slots=True)
class DescriptionCue:
    description: str
    policy: Literal["pause_video", "verified_silence"]
    start_ms: int
    estimated_speech_ms: int
    gap_end_ms: int | None = None

    def __post_init__(self) -> None:
        require_text(self.description, "description")
        require_integer(self.start_ms, "cue start")
        require_integer(self.estimated_speech_ms, "estimated speech", 1)
        if self.policy not in ("pause_video", "verified_silence"):
            raise InputValidationError("Invalid description policy.")
        if self.policy == "verified_silence":
            require_integer(self.gap_end_ms, "verified gap end", self.start_ms + self.estimated_speech_ms + 1)
        elif self.gap_end_ms is not None:
            raise InputValidationError("Pause narration cannot claim a verified gap.")


class VideoObservationPort(Protocol):
    """Adapter for supported public YouTube metadata and relative multimodal window proposals."""

    def resolve_video(self, video_id: str, request: SourceRequest) -> VideoMetadata: ...

    def observe_window(self, ref: VideoRef, window: Window, request: SourceRequest) -> tuple[WindowObservation, ...]: ...


class EstimatedGapPort(Protocol):
    """Model estimate of pauses in speech for one window; labelled as an estimate everywhere downstream."""

    def estimated_gaps(self, ref: VideoRef, window: Window, request: SourceRequest) -> tuple[EstimatedGap, ...]: ...


class SilenceVerificationPort(Protocol):
    """Separate, trusted timing source for opt-in automatic narration."""

    def verified_silences(self, ref: VideoRef, windows: tuple[Window, ...], request: SourceRequest) -> tuple[SilenceInterval, ...]: ...
