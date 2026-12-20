"""Typed live boundary records. Prepared dictionaries retain schema 2.0."""

import json
import math
import re
from dataclasses import asdict, dataclass, is_dataclass
from typing import Literal

from .errors import AccessDeniedError, InputValidationError
from .config import LIVE_SCHEMA_VERSION


def require_text(value: str, name: str) -> None:
    """Require a non-blank string without altering the source spelling."""
    if not isinstance(value, str) or not value.strip():
        raise InputValidationError(f"{name} must be a non-empty string.")


def require_integer(value: int, name: str, minimum: int = 0) -> None:
    """Require a genuine integer at or above the specified boundary."""
    if type(value) is not int or value < minimum:
        raise InputValidationError(f"{name} must be an integer >= {minimum}.")


def require_number(value: int | float, name: str) -> None:
    """Reject booleans, non-numeric values and non-finite coordinates."""
    if type(value) not in (int, float) or (type(value) is float and not math.isfinite(value)):
        raise InputValidationError(f"{name} must be a finite number.")


def require_text_tuple(values: tuple[str, ...], name: str, *, unique: bool = True) -> None:
    """Validate an immutable sequence of non-empty strings and optional uniqueness."""
    if type(values) is not tuple:
        raise InputValidationError(f"{name} must be a tuple.")
    for value in values:
        require_text(value, name)
    if unique and len(set(values)) != len(values):
        raise InputValidationError(f"{name} contains duplicate entries.")


def record_dict(record: object) -> dict:
    """Convert a dataclass instance into a JSON-ready dictionary with arrays."""
    if not is_dataclass(record) or isinstance(record, type):
        raise InputValidationError("Expected a typed record instance.")
    try:
        return json.loads(json.dumps(asdict(record), ensure_ascii=False, allow_nan=False))
    except (TypeError, ValueError, OverflowError) as exc:
        raise InputValidationError("Record is not valid JSON data.") from exc


@dataclass(frozen=True, slots=True)
class PdfLocation:
    """One-based physical page and optional upright, normalized bounding box."""

    page: int
    block_id: str
    bbox: tuple[float, float, float, float] | None = None

    def __post_init__(self) -> None:
        """Validate the page, anchor and non-empty rectangle in [0, 1]."""
        require_integer(self.page, "page", 1)
        require_text(self.block_id, "block_id")
        if self.bbox is None:
            return
        if type(self.bbox) is not tuple or len(self.bbox) != 4:
            raise InputValidationError("bbox must contain four coordinates.")
        for coordinate in self.bbox:
            require_number(coordinate, "bbox coordinate")
        left, top, right, bottom = self.bbox
        if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
            raise InputValidationError("bbox must be an upright, non-empty rectangle in [0, 1].")


@dataclass(frozen=True, slots=True)
class VideoLocation:
    """Video position in absolute integer milliseconds from the source start."""

    time_ms: int
    end_ms: int | None = None

    def __post_init__(self) -> None:
        """Validate the absolute time and optional ordered end boundary."""
        require_integer(self.time_ms, "time_ms")
        if self.end_ms is not None:
            require_integer(self.end_ms, "end_ms", self.time_ms)


Location = PdfLocation | VideoLocation


@dataclass(frozen=True, slots=True)
class RequestContext:
    """Authorised scope supplied by a caller, never inferred from learner text."""

    owner_scope: str
    session_id: str
    allowed_lesson_ids: tuple[str, ...]
    language: str
    request_id: str

    def __post_init__(self) -> None:
        """Validate identity and the explicit per-request lesson allowlist."""
        for name in ("owner_scope", "session_id", "language", "request_id"):
            require_text(getattr(self, name), name)
        require_text_tuple(self.allowed_lesson_ids, "allowed_lesson_ids")

    def require_lesson(self, lesson_id: str, owner_scope: str) -> None:
        """Deny a read lacking either owner or lesson authorization."""
        require_text(lesson_id, "lesson_id")
        require_text(owner_scope, "owner_scope")
        if owner_scope != self.owner_scope or lesson_id not in self.allowed_lesson_ids:
            raise AccessDeniedError("Lesson is outside the authorised scope.")


@dataclass(frozen=True, slots=True)
class Focus:
    """Immutable selection captured before a learner question begins."""

    lesson_id: str
    revision: str
    item_id: str
    location: Location
    selection_epoch: int
    visual_id: str | None = None
    cursor_x: float | None = None

    def __post_init__(self) -> None:
        """Validate selection identifiers and preserve a cursor at x=0."""
        for name in ("lesson_id", "revision", "item_id"):
            require_text(getattr(self, name), name)
        if not isinstance(self.location, (PdfLocation, VideoLocation)):
            raise InputValidationError("Focus requires a source location.")
        if isinstance(self.location, PdfLocation) and self.location.block_id != self.item_id:
            raise InputValidationError("Focus item does not match the PDF block.")
        require_integer(self.selection_epoch, "selection_epoch")
        if self.visual_id is not None:
            require_text(self.visual_id, "visual_id")
        if self.cursor_x is not None:
            require_number(self.cursor_x, "cursor_x")


@dataclass(frozen=True, slots=True)
class Evidence:
    """A traceable source region with method, model and review provenance."""

    id: str
    location: Location
    source_revision: str
    extraction_method: str
    model_version: str
    review_state: Literal["proposed", "accepted", "disputed", "rejected"]
    raw_text: str | None = None
    crop_ref: str | None = None
    timing_basis: str | None = None
    modality: Literal["spoken", "visible", "derived"] | None = None

    def __post_init__(self) -> None:
        """Require real evidence content, known review state and video provenance."""
        for name in ("id", "source_revision", "extraction_method", "model_version"):
            require_text(getattr(self, name), name)
        if not isinstance(self.location, (PdfLocation, VideoLocation)):
            raise InputValidationError("Evidence requires a source location.")
        if self.review_state not in ("proposed", "accepted", "disputed", "rejected"):
            raise InputValidationError("Invalid evidence review state.")
        if self.raw_text is None and self.crop_ref is None:
            raise InputValidationError("Evidence requires raw text or a crop reference.")
        for name in ("raw_text", "crop_ref"):
            value = getattr(self, name)
            if value is not None:
                require_text(value, name)
        if isinstance(self.location, VideoLocation):
            require_text(self.timing_basis, "timing_basis")
            if self.modality not in ("spoken", "visible", "derived"):
                raise InputValidationError("Video evidence requires a known modality.")
        elif self.timing_basis is not None or self.modality is not None:
            raise InputValidationError("Video provenance belongs to video evidence.")


@dataclass(frozen=True, slots=True)
class Claim:
    """Typed evidence-linked candidate relation or literal, with explicit review status."""

    id: str
    subject: str
    predicate: str
    object: str | int | float | bool
    evidence_ids: tuple[str, ...]
    status: Literal["proposed", "accepted", "disputed", "rejected"]
    qualifiers: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """Validate claim shape; graph-level review and references are Phase 2 duties."""
        for name in ("id", "subject", "predicate"):
            require_text(getattr(self, name), name)
        if isinstance(self.object, str):
            require_text(self.object, "object")
        elif type(self.object) is not bool:
            require_number(self.object, "object")
        require_text_tuple(self.evidence_ids, "evidence_ids")
        if not self.evidence_ids:
            raise InputValidationError("A claim requires supporting evidence IDs.")
        if self.status not in ("proposed", "accepted", "disputed", "rejected"):
            raise InputValidationError("Invalid claim status.")
        require_text_tuple(self.qualifiers, "qualifiers", unique=False)


@dataclass(frozen=True, slots=True)
class EvidenceLink:
    """A citation pointing to a source region in a pinned revision."""

    evidence_id: str
    location: Location
    source_revision: str

    def __post_init__(self) -> None:
        """Validate a source-specific citation with an explicit revision."""
        require_text(self.evidence_id, "evidence_id")
        require_text(self.source_revision, "source_revision")
        if not isinstance(self.location, (PdfLocation, VideoLocation)):
            raise InputValidationError("Citation requires a source location.")


@dataclass(frozen=True, slots=True)
class Answer:
    """Typed question result; only a grounded answered status is certain."""

    turn_id: str
    status: Literal["answered", "clarify", "insufficient", "cancelled", "failed"]
    answer: str | None
    spoken_text: str | None
    uncertain: bool
    citations: tuple[EvidenceLink, ...]
    derivation: tuple[str, ...]
    revision: str
    clarification: str | None = None

    def __post_init__(self) -> None:
        """Validate status semantics, evidence shape and pinned citation revisions."""
        require_text(self.turn_id, "turn_id")
        require_text(self.revision, "revision")
        if self.status not in ("answered", "clarify", "insufficient", "cancelled", "failed"):
            raise InputValidationError("Invalid answer status.")
        if type(self.uncertain) is not bool or self.uncertain != (self.status != "answered"):
            raise InputValidationError("Only answered results are certain.")
        for name in ("answer", "spoken_text", "clarification"):
            value = getattr(self, name)
            if value is not None:
                require_text(value, name)
        if type(self.citations) is not tuple or any(not isinstance(link, EvidenceLink) for link in self.citations):
            raise InputValidationError("Answer citations must be EvidenceLinks.")
        if any(link.source_revision != self.revision for link in self.citations):
            raise InputValidationError("Answer citations must use the pinned revision.")
        require_text_tuple(self.derivation, "derivation", unique=False)
        if self.status == "answered" and (self.answer is None or self.spoken_text is None or not self.citations):
            raise InputValidationError("Answered results require text, spoken text and evidence.")
        if (self.status == "clarify") != (self.clarification is not None):
            raise InputValidationError("Clarification text is required only for clarify status.")


@dataclass(frozen=True, slots=True)
class AudioSpec:
    """The initial transport format for raw audio frames."""

    encoding: str = "pcm_s16le"
    channels: int = 1
    sample_rate_hz: int = 16_000
    frame_ms: int = 100

    def __post_init__(self) -> None:
        """Reject formats outside the initial agreed PCM contract."""
        if (self.encoding, self.channels, self.sample_rate_hz, self.frame_ms) != ("pcm_s16le", 1, 16_000, 100):
            raise InputValidationError("Expected 16 kHz mono pcm_s16le with 100 ms frames.")
        for name in ("channels", "sample_rate_hz", "frame_ms"):
            require_integer(getattr(self, name), name, 1)

    @property
    def frame_bytes(self) -> int:
        """Return the size of a full frame of two-byte PCM samples."""
        return self.sample_rate_hz * self.frame_ms // 1000 * self.channels * 2


@dataclass(frozen=True, slots=True)
class TurnMemory:
    """Short-lived resolved semantics, scoped to a single lesson revision."""

    session_id: str
    lesson_id: str
    revision: str
    previous_resolved_entities: tuple[str, ...]
    previous_operation: str
    last_x: float | None
    expires_at: float

    def __post_init__(self) -> None:
        """Validate bindings and finite expiry expressed as Unix seconds."""
        for name in ("session_id", "lesson_id", "revision", "previous_operation"):
            require_text(getattr(self, name), name)
        require_text_tuple(self.previous_resolved_entities, "previous_resolved_entities")
        if self.last_x is not None:
            require_number(self.last_x, "last_x")
        require_number(self.expires_at, "expires_at")
        if self.expires_at <= 0:
            raise InputValidationError("Memory expiry must be positive Unix seconds.")


@dataclass(frozen=True, slots=True)
class QuadraticCoefficients:
    """Numeric visual parameters in vertex form, retained for renderer compatibility."""

    a: float
    h: float
    k: float

    def __post_init__(self) -> None:
        """Ensure the parameters can be serialized and represent a quadratic."""
        for name in ("a", "h", "k"):
            require_number(getattr(self, name), name)
        if self.a == 0:
            raise InputValidationError("A quadratic coefficient a cannot be zero.")


@dataclass(frozen=True, slots=True)
class Visual:
    """A navigable visual with references to the graph's source evidence."""

    id: str
    kind: str
    review_status: Literal["verified", "automatic", "unclear"]
    evidence_ids: tuple[str, ...]
    expression: str | None = None
    coefficients: QuadraticCoefficients | None = None
    x_range: tuple[float, float] | None = None
    step: float | None = None

    def __post_init__(self) -> None:
        """Validate visual identifiers, evidence links and optional graph parameters."""
        require_text(self.id, "visual ID")
        require_text(self.kind, "visual kind")
        require_text_tuple(self.evidence_ids, "visual evidence_ids")
        if self.review_status not in ("verified", "automatic", "unclear"):
            raise InputValidationError("Invalid visual review status.")
        if self.review_status != "unclear" and not self.evidence_ids:
            raise InputValidationError("Verified visuals require evidence references.")
        if self.expression is not None:
            require_text(self.expression, "expression")
        if self.coefficients is not None and not isinstance(self.coefficients, QuadraticCoefficients):
            raise InputValidationError("Expected typed quadratic coefficients.")
        if self.x_range is not None:
            if type(self.x_range) is not tuple or len(self.x_range) != 2:
                raise InputValidationError("x_range must contain two coordinates.")
            for x in self.x_range:
                require_number(x, "x_range")
            if self.x_range[0] >= self.x_range[1]:
                raise InputValidationError("x_range must be ordered and non-empty.")
        if self.step is not None:
            require_number(self.step, "step")
            if self.step <= 0:
                raise InputValidationError("step must be positive.")


@dataclass(frozen=True, slots=True)
class PdfBlock:
    """A navigable PDF block, retaining text and graph evidence references."""

    id: str
    kind: str
    evidence_ids: tuple[str, ...] = ()
    text: str | None = None
    description: str | None = None
    visual_id: str | None = None

    def __post_init__(self) -> None:
        """Require readable content or a visible fallback for unavailable regions."""
        require_text(self.id, "block ID")
        require_text(self.kind, "block kind")
        require_text_tuple(self.evidence_ids, "block evidence_ids")
        if self.text is None and self.description is None:
            raise InputValidationError("PDF blocks require text or a description.")
        for name in ("text", "description", "visual_id"):
            value = getattr(self, name)
            if value is not None:
                require_text(value, name)


@dataclass(frozen=True, slots=True)
class PdfPage:
    """Physical page and its ordered navigation blocks."""

    page: int
    blocks: tuple[PdfBlock, ...]

    def __post_init__(self) -> None:
        """Ensure page numbers are one-based and blocks are typed and non-empty."""
        require_integer(self.page, "page", 1)
        if type(self.blocks) is not tuple or not self.blocks or any(not isinstance(block, PdfBlock) for block in self.blocks):
            raise InputValidationError("A page requires at least one typed block.")


@dataclass(frozen=True, slots=True)
class VideoMoment:
    """An evidence-linked narration at an observed time, with optional verified gap."""

    id: str
    observed_ms: int
    timing_basis: str
    description: str
    evidence_ids: tuple[str, ...]
    visual_id: str | None = None
    end_ms: int | None = None
    schedule_policy: Literal["pause_video", "on_demand", "verified_silence"] = "pause_video"
    schedule_start_ms: int | None = None
    gap_end_ms: int | None = None
    estimated_speech_ms: int | None = None

    def __post_init__(self) -> None:
        """Require an ordered observation, evidence and explicit timing provenance."""
        require_text(self.id, "moment ID")
        VideoLocation(self.observed_ms, self.end_ms)
        require_text(self.timing_basis, "timing_basis")
        require_text(self.description, "description")
        require_text_tuple(self.evidence_ids, "moment evidence_ids")
        if not self.evidence_ids:
            raise InputValidationError("Video moments require evidence references.")
        if self.visual_id is not None:
            require_text(self.visual_id, "visual_id")
        if self.schedule_policy not in ("pause_video", "on_demand", "verified_silence"):
            raise InputValidationError("Unsupported narration schedule policy.")
        if self.estimated_speech_ms is not None:
            require_integer(self.estimated_speech_ms, "estimated speech duration", 1)
        if self.schedule_policy == "verified_silence":
            require_integer(self.schedule_start_ms, "schedule start", self.observed_ms)
            require_integer(self.gap_end_ms, "gap end", self.schedule_start_ms + 1)
            require_integer(self.estimated_speech_ms, "estimated speech duration", 1)
            if self.gap_end_ms <= self.schedule_start_ms + self.estimated_speech_ms:
                raise InputValidationError("Automatic narration requires a verified gap with a safety margin.")
        elif self.gap_end_ms is not None or (self.schedule_start_ms is not None
                                             and self.schedule_start_ms != self.observed_ms):
            raise InputValidationError("Pause and on-demand narration are anchored to the observation.")
        elif self.schedule_start_ms is not None:
            require_integer(self.schedule_start_ms, "schedule start")


@dataclass(frozen=True, slots=True)
class GapCue:
    """Narration for a model-estimated pause in the video's speech (never a verified silence).

    The player starts speaking at play_at_ms and, if the narration is still running at pause_at_ms,
    pauses the video until it finishes. fits says whether the estimated speaking time fits before pause_at_ms.
    """

    id: str
    gap_start_ms: int
    gap_end_ms: int
    play_at_ms: int
    pause_at_ms: int
    text: str
    estimated_speech_ms: int
    fits: bool
    audio: str
    evidence_ids: tuple[str, ...]
    timing_basis: str = "estimate"
    policy: Literal["estimated_gap"] = "estimated_gap"

    def __post_init__(self) -> None:
        require_text(self.id, "gap cue ID")
        require_text(self.text, "gap narration")
        require_text(self.audio, "gap audio")
        require_integer(self.gap_start_ms, "gap start")
        require_integer(self.play_at_ms, "gap play time", self.gap_start_ms)
        require_integer(self.pause_at_ms, "gap pause time", self.play_at_ms + 1)
        require_integer(self.gap_end_ms, "gap end", self.pause_at_ms)
        require_integer(self.estimated_speech_ms, "estimated speech duration", 1)
        require_text_tuple(self.evidence_ids, "gap cue evidence_ids")
        if not self.evidence_ids or type(self.fits) is not bool:
            raise InputValidationError("Gap narration requires evidence and an explicit fit flag.")
        if self.timing_basis != "estimate" or self.policy != "estimated_gap":
            raise InputValidationError("Gap narration timing is a model estimate and must be labelled so.")
        if self.fits != (self.play_at_ms + self.estimated_speech_ms <= self.pause_at_ms):
            raise InputValidationError("Gap narration fit flag disagrees with its timing.")


@dataclass(frozen=True, slots=True)
class SkippedObservation:
    """A source observation for which narration was intentionally withheld."""

    id: str
    reason: str

    def __post_init__(self) -> None:
        """Require a stable ID and an explanatory reason."""
        require_text(self.id, "skipped observation ID")
        require_text(self.reason, "skipped observation reason")


@dataclass(frozen=True, slots=True, kw_only=True)
class Lesson:
    """Validated schema 2.1 manifest returned by an injected live source adapter."""

    lesson_id: str
    owner_scope: str
    revision: str
    graph_revision: str
    analysis_version: str
    language: str
    source_type: Literal["pdf", "youtube"]
    visuals: tuple[Visual, ...]
    capabilities: tuple[str, ...]
    warnings: tuple[str, ...]
    coverage: float
    pages: tuple[PdfPage, ...] | None = None
    video_id: str | None = None
    duration_ms: int | None = None
    moments: tuple[VideoMoment, ...] | None = None
    skipped: tuple[SkippedObservation, ...] = ()
    notice: str = ""
    gap_cues: tuple[GapCue, ...] = ()

    def __post_init__(self) -> None:
        """Validate source-specific payloads, ordered locations and unique references."""
        for name in ("lesson_id", "owner_scope", "revision", "graph_revision", "analysis_version", "language"):
            require_text(getattr(self, name), name)
        require_text_tuple(self.capabilities, "capabilities")
        require_text_tuple(self.warnings, "warnings", unique=False)
        require_number(self.coverage, "coverage")
        if not 0 <= self.coverage <= 1:
            raise InputValidationError("coverage must be between 0 and 1.")
        if not isinstance(self.notice, str):
            raise InputValidationError("notice must be a string.")
        if type(self.visuals) is not tuple or any(not isinstance(visual, Visual) for visual in self.visuals):
            raise InputValidationError("visuals must contain typed visuals.")
        if type(self.skipped) is not tuple or any(not isinstance(item, SkippedObservation) for item in self.skipped):
            raise InputValidationError("skipped must contain typed skipped observations.")
        if type(self.gap_cues) is not tuple or any(not isinstance(item, GapCue) for item in self.gap_cues):
            raise InputValidationError("gap_cues must contain typed gap cues.")
        if self.gap_cues and self.source_type != "youtube":
            raise InputValidationError("Only video lessons carry gap narration.")
        if self.source_type == "pdf":
            if self.video_id is not None or self.duration_ms is not None or self.moments is not None or self.skipped:
                raise InputValidationError("PDF lessons cannot contain a video timeline.")
            if type(self.pages) is not tuple or not self.pages or any(not isinstance(page, PdfPage) for page in self.pages):
                raise InputValidationError("PDF lessons require typed pages.")
            if [page.page for page in self.pages] != list(range(1, len(self.pages) + 1)):
                raise InputValidationError("PDF pages must be consecutive and one-based.")
            records = [block for page in self.pages for block in page.blocks]
        elif self.source_type == "youtube":
            if self.pages is not None or type(self.moments) is not tuple or any(not isinstance(moment, VideoMoment) for moment in self.moments):
                raise InputValidationError("Video lessons require a typed timeline and no PDF pages.")
            if not isinstance(self.video_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{11}", self.video_id):
                raise InputValidationError("Video lessons require a canonical YouTube ID.")
            require_integer(self.duration_ms, "duration_ms", 1)
            times = [moment.observed_ms for moment in self.moments]
            if times != sorted(times) or any(moment.observed_ms >= self.duration_ms or (moment.end_ms is not None and moment.end_ms > self.duration_ms) for moment in self.moments):
                raise InputValidationError("Video moments must be ordered and within duration.")
            if any(moment.gap_end_ms is not None and moment.gap_end_ms > self.duration_ms for moment in self.moments):
                raise InputValidationError("Narration gap exceeds video duration.")
            starts = [cue.gap_start_ms for cue in self.gap_cues]
            if starts != sorted(starts) or any(cue.gap_end_ms > self.duration_ms for cue in self.gap_cues) or any(
                    later.gap_start_ms < earlier.gap_end_ms for earlier, later in zip(self.gap_cues, self.gap_cues[1:])):
                raise InputValidationError("Gap narration must be ordered, non-overlapping and within duration.")
            records = self.moments
        else:
            raise InputValidationError("Unsupported lesson source type.")
        item_ids = [record.id for record in records] + [item.id for item in self.skipped] + [cue.id for cue in self.gap_cues]
        require_text_tuple(tuple(item_ids), "lesson item IDs")
        visual_ids = tuple(visual.id for visual in self.visuals)
        require_text_tuple(visual_ids, "visual IDs")
        visual_id_set = set(visual_ids)
        if any(record.visual_id is not None and record.visual_id not in visual_id_set for record in records):
            raise InputValidationError("A lesson item references an unknown visual.")

    def to_dict(self) -> dict:
        """Serialize the typed manifest using a source-specific, compatible lesson shape."""
        result = record_dict(self)
        result["schema_version"] = LIVE_SCHEMA_VERSION
        result["mode"] = "live"
        result["visuals"] = [{key: value for key, value in visual.items() if value is not None}
                             for visual in result["visuals"]]
        if self.source_type == "pdf":
            result["page_count"] = len(self.pages)
            for page in result["pages"]:
                page["blocks"] = [{key: value for key, value in block.items() if value is not None}
                                  for block in page["blocks"]]
            for name in ("video_id", "duration_ms", "moments", "skipped", "gap_cues"):
                result.pop(name)
        else:
            result.pop("pages")
            for moment in result["moments"]:
                for name in ("visual_id", "end_ms"):
                    if moment[name] is None:
                        moment.pop(name)
                policy = moment.pop("schedule_policy")
                start = moment.pop("schedule_start_ms")
                gap_end = moment.pop("gap_end_ms")
                speech_ms = moment.pop("estimated_speech_ms")
                moment.update(
                    observation_id=moment["id"], decision="automatic" if policy == "verified_silence" else "on_demand",
                    category="graph" if "visual_id" in moment else "text",
                    schedule={"start_ms": moment["observed_ms"] if start is None else start, "policy": policy,
                              "gap_end_ms": gap_end, "estimated_speech_ms": speech_ms},
                )
        return result

    @classmethod
    def from_record(cls, value: dict) -> "Lesson":
        """Restore the typed internal representation produced by record_dict."""
        if not isinstance(value, dict):
            raise InputValidationError("Stored lesson must contain a record.")
        try:
            fields = dict(value)
            for name in ("capabilities", "warnings"):
                fields[name] = tuple(fields[name])
            visuals = []
            for item in fields["visuals"]:
                visual = dict(item)
                visual["evidence_ids"] = tuple(visual["evidence_ids"])
                if visual["coefficients"] is not None:
                    visual["coefficients"] = QuadraticCoefficients(**visual["coefficients"])
                if visual["x_range"] is not None:
                    visual["x_range"] = tuple(visual["x_range"])
                visuals.append(Visual(**visual))
            fields["visuals"] = tuple(visuals)
            if fields["pages"] is not None:
                fields["pages"] = tuple(
                    PdfPage(page["page"], tuple(PdfBlock(**(block | {"evidence_ids": tuple(block["evidence_ids"])}))
                                                for block in page["blocks"]))
                    for page in fields["pages"]
                )
            if fields["moments"] is not None:
                fields["moments"] = tuple(
                    VideoMoment(**(moment | {"evidence_ids": tuple(moment["evidence_ids"])}))
                    for moment in fields["moments"]
                )
            fields["skipped"] = tuple(SkippedObservation(**item) for item in fields["skipped"])
            if "gap_cues" in fields:  # absent in lessons stored before gap narration existed
                fields["gap_cues"] = tuple(GapCue(**(cue | {"evidence_ids": tuple(cue["evidence_ids"])}))
                                           for cue in fields["gap_cues"])
            return cls(**fields)
        except (KeyError, TypeError, ValueError) as exc:
            if isinstance(exc, InputValidationError):
                raise
            raise InputValidationError("Invalid stored lesson record.") from exc
