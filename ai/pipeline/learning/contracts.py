"""Public learning records that never include a private practice rubric."""

from dataclasses import dataclass
from typing import Literal

from ..contracts import EvidenceLink, Focus, PdfLocation, VideoLocation, require_integer, require_text, require_text_tuple
from ..errors import InputValidationError
from ..graph.search import EvidenceBundle

ExplanationStyle = Literal["auto", "brief", "guided"]
AttemptStatus = Literal["correct", "incorrect", "clarify"]


@dataclass(frozen=True, slots=True)
class ConceptSelection:
    focus: Focus
    node_id: str
    label: str
    kind: str

    def __post_init__(self) -> None:
        if not isinstance(self.focus, Focus):
            raise InputValidationError("A learning concept requires a pinned focus.")
        for name in ("node_id", "label", "kind"):
            require_text(getattr(self, name), name)


@dataclass(frozen=True, slots=True)
class PracticeItem:
    item_id: str
    version: str
    concept: ConceptSelection
    prompt: str
    citations: tuple[EvidenceLink, ...]

    def __post_init__(self) -> None:
        for name in ("item_id", "version", "prompt"):
            require_text(getattr(self, name), name)
        if not isinstance(self.concept, ConceptSelection) or not self.citations or type(self.citations) is not tuple:
            raise InputValidationError("Practice requires a concept and validated source references.")
        if any(not isinstance(link, EvidenceLink) or link.source_revision != self.concept.focus.revision
               for link in self.citations):
            raise InputValidationError("Practice citations must refer to its pinned source.")


@dataclass(frozen=True, slots=True)
class AttemptResult:
    attempt_id: str
    item_id: str
    version: str
    status: AttemptStatus
    clarification: str | None = None

    def __post_init__(self) -> None:
        for name in ("attempt_id", "item_id", "version"):
            require_text(getattr(self, name), name)
        if self.status not in ("correct", "incorrect", "clarify"):
            raise InputValidationError("Unknown attempt result.")
        if self.status == "clarify":
            require_text(self.clarification, "clarification")
        elif self.clarification is not None:
            raise InputValidationError("Only unresolved responses require clarification.")


@dataclass(frozen=True, slots=True)
class LearningProgress:
    concept: ConceptSelection
    graded_attempts: int = 0
    correct_attempts: int = 0
    last_status: Literal["correct", "incorrect"] | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.concept, ConceptSelection):
            raise InputValidationError("Progress requires a scoped concept.")
        require_integer(self.graded_attempts, "graded attempts")
        require_integer(self.correct_attempts, "correct attempts")
        if self.correct_attempts > self.graded_attempts or self.last_status not in (None, "correct", "incorrect"):
            raise InputValidationError("Invalid learning progress.")


@dataclass(frozen=True, slots=True)
class Feedback:
    result: AttemptResult
    explanation: str
    derivation: tuple[str, ...]
    citations: tuple[EvidenceLink, ...]
    revisit: Focus
    style: Literal["brief", "guided"]

    def __post_init__(self) -> None:
        require_text(self.explanation, "feedback")
        require_text_tuple(self.derivation, "feedback derivation", unique=False)
        if not isinstance(self.result, AttemptResult) or not isinstance(self.revisit, Focus):
            raise InputValidationError("Feedback requires a graded activity and source location.")
        if self.style not in ("brief", "guided"):
            raise InputValidationError("Unknown explanation style.")
        if type(self.citations) is not tuple or any(not isinstance(link, EvidenceLink)
               or link.source_revision != self.revisit.revision for link in self.citations):
            raise InputValidationError("Feedback citations must match the revisit source.")
        if self.result.status == "clarify" and (self.derivation or self.citations):
            raise InputValidationError("Unresolved answers cannot reveal practice verification.")
        if self.result.status != "clarify" and not self.citations:
            raise InputValidationError("Graded feedback requires validated source references.")


@dataclass(frozen=True, slots=True)
class SourcePair:
    """An explicit pairing of two authorised and independently pinned sources."""

    pair_id: str
    pdf: Focus
    video: Focus

    def __post_init__(self) -> None:
        require_text(self.pair_id, "pair ID")
        if (not isinstance(self.pdf, Focus) or not isinstance(self.video, Focus)
                or not isinstance(self.pdf.location, PdfLocation) or not isinstance(self.video.location, VideoLocation)
                or self.pdf.lesson_id == self.video.lesson_id):
            raise InputValidationError("A pair requires distinct PDF and YouTube lesson selections.")


@dataclass(frozen=True, slots=True)
class PairedRetrieval:
    pair: SourcePair
    pdf: EvidenceBundle
    video: EvidenceBundle

    def __post_init__(self) -> None:
        if not isinstance(self.pair, SourcePair):
            raise InputValidationError("Paired retrieval requires an explicit source pair.")
        for bundle, focus in ((self.pdf, self.pair.pdf), (self.video, self.pair.video)):
            if not isinstance(bundle, EvidenceBundle) or (bundle.ref.scope.lesson_id, bundle.ref.scope.revision) != (
                    focus.lesson_id, focus.revision):
                raise InputValidationError("Paired retrieval must preserve each source revision.")


@dataclass(frozen=True, slots=True)
class SourceReading:
    focus: Focus
    text: str
    citations: tuple[EvidenceLink, ...]

    def __post_init__(self) -> None:
        require_text(self.text, "validated reading")
        if not isinstance(self.focus, Focus) or not self.citations or type(self.citations) is not tuple:
            raise InputValidationError("Source reading requires validated evidence.")
        if any(not isinstance(link, EvidenceLink) or link.source_revision != self.focus.revision
               or type(link.location) is not type(self.focus.location) for link in self.citations):
            raise InputValidationError("Source reading citations must match its pinned source.")


@dataclass(frozen=True, slots=True)
class PairedComparison:
    pair: SourcePair
    pdf: SourceReading | None
    video: SourceReading | None
    status: Literal["answered", "insufficient"]
    summary: str
    shared_facts: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        require_text(self.summary, "paired comparison")
        require_text_tuple(self.shared_facts, "shared validated facts")
        if not isinstance(self.pair, SourcePair) or self.status not in ("answered", "insufficient"):
            raise InputValidationError("A comparison requires an explicit pair and status.")
        for reading, focus in ((self.pdf, self.pair.pdf), (self.video, self.pair.video)):
            if reading is not None and (not isinstance(reading, SourceReading) or reading.focus != focus):
                raise InputValidationError("A comparison must keep each source citation separate.")
        if self.status == "answered" and (self.pdf is None or self.video is None):
            raise InputValidationError("An answered comparison requires support from both sources.")
        if self.status == "insufficient" and self.shared_facts:
            raise InputValidationError("An insufficient comparison cannot establish shared facts.")
