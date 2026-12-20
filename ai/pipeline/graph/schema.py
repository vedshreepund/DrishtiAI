"""Immutable, revision-scoped graph records used by storage, review and retrieval."""

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

from ..contracts import Evidence, Lesson, Location, PdfLocation, VideoLocation, require_integer, require_number, require_text, require_text_tuple
from ..errors import InputValidationError, PipelineError

EvidenceState = Literal["proposed", "accepted", "disputed", "rejected"]
LiteralValue = str | int | float | bool
EVIDENCE_STATES = ("proposed", "accepted", "disputed", "rejected")
NODE_KINDS = frozenset({"document", "page", "section", "example", "block", "figure", "curve", "equation", "point",
                        "table", "row", "column", "cell", "unit", "label", "condition", "diagram_component",
                        "caption", "footnote", "observation", "visual_state", "concept"})


class GraphError(PipelineError):
    """Base error for graph storage and validation."""


class GraphConflictError(GraphError):
    """Conflicting identities, stale builds or concurrently active revisions."""


class GraphNotFoundError(GraphError):
    """An authorised revision or record is unavailable."""


class GraphIntegrityError(GraphError):
    """Graph references or validated facts violate graph invariants."""


def canonical_json(value: object) -> str:
    """Encode JSON deterministically while rejecting non-finite and unsupported data."""
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError, OverflowError) as exc:
        raise InputValidationError("Graph data must be valid JSON.") from exc


def stable_id(*parts: object) -> str:
    """Derive an unambiguous deterministic ID from typed JSON identity components."""
    return hashlib.sha256(canonical_json(parts).encode("utf-8")).hexdigest()


def normalize_label(value: str) -> str:
    """Normalize case and whitespace while preserving mathematical signs and superscripts."""
    require_text(value, "label")
    return " ".join(unicodedata.normalize("NFC", value).casefold().split())


def location_from_dict(value: dict) -> Location:
    """Decode a source location, enforcing one and only one location shape."""
    if not isinstance(value, dict):
        raise InputValidationError("Expected a source location object.")
    if set(value) <= {"page", "block_id", "bbox"} and {"page", "block_id"} <= value.keys():
        bbox = value.get("bbox")
        if bbox is not None and not isinstance(bbox, (list, tuple)):
            raise InputValidationError("PDF bounding box must be an array.")
        return PdfLocation(value["page"], value["block_id"], tuple(bbox) if bbox is not None else None)
    if set(value) <= {"time_ms", "end_ms"} and "time_ms" in value:
        return VideoLocation(value["time_ms"], value.get("end_ms"))
    raise InputValidationError("Location must be exclusively PDF or video.")


@dataclass(frozen=True, slots=True)
class RevisionScope:
    """Composite key for every revision-scoped graph row."""

    owner_scope: str
    lesson_id: str
    revision: str

    def __post_init__(self) -> None:
        for name in ("owner_scope", "lesson_id", "revision"):
            require_text(getattr(self, name), name)

    @property
    def key(self) -> tuple[str, str, str]:
        """Return parameters in database composite-key order."""
        return self.owner_scope, self.lesson_id, self.revision


@dataclass(frozen=True, slots=True)
class RevisionSpec:
    """Source digest, provenance, version tuple and physical source limits."""

    source_digest: str
    source_type: Literal["pdf", "youtube"]
    mode: Literal["prepared", "live"]
    language: str
    analysis_version: str
    parser_version: str
    model_version: str
    prompt_version: str
    rule_version: str
    page_count: int | None = None
    duration_ms: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.source_digest, str) or not re.fullmatch(r"[0-9a-f]{64}", self.source_digest):
            raise InputValidationError("Source digest must be a lowercase SHA-256 hex value.")
        if self.mode not in ("prepared", "live"):
            raise InputValidationError("Invalid graph analysis mode.")
        for name in ("language", "analysis_version", "parser_version", "model_version", "prompt_version", "rule_version"):
            require_text(getattr(self, name), name)
        if self.source_type == "pdf" and self.duration_ms is None:
            require_integer(self.page_count, "page_count", 1)
        elif self.source_type == "youtube" and self.page_count is None:
            require_integer(self.duration_ms, "duration_ms", 1)
        else:
            raise InputValidationError("Graph revision requires source-specific physical bounds.")

    @property
    def fingerprint(self) -> str:
        """Return the cache identity including every version and mode field."""
        return stable_id(*(getattr(self, name) for name in self.__dataclass_fields__))


def validate_location(spec: RevisionSpec, location: Location) -> None:
    """Check a typed location against the revision's source type and physical bounds."""
    if spec.source_type == "pdf" and isinstance(location, PdfLocation) and location.page <= spec.page_count:
        return
    if spec.source_type == "youtube" and isinstance(location, VideoLocation):
        if location.time_ms < spec.duration_ms and (location.end_ms is None or location.end_ms <= spec.duration_ms):
            return
    raise GraphIntegrityError("Source location is outside the revision's physical bounds.")


@dataclass(frozen=True, slots=True)
class GraphRef:
    """Immutable reference to one published graph revision."""

    scope: RevisionScope

    def __post_init__(self) -> None:
        if not isinstance(self.scope, RevisionScope):
            raise InputValidationError("Graph reference requires a revision scope.")


@dataclass(frozen=True, slots=True)
class BuildHandle:
    """Opaque build capability; reused handles refer to already complete content."""

    scope: RevisionScope
    token: str
    reused: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.scope, RevisionScope) or type(self.reused) is not bool:
            raise InputValidationError("Invalid graph build handle.")
        require_text(self.token, "build token")


@dataclass(frozen=True, slots=True)
class Node:
    """Stable scoped entity. Attributes are stored as immutable canonical JSON."""

    scope: RevisionScope
    id: str
    kind: str
    local_anchor: str
    name: str
    parent_id: str | None
    item_id: str | None
    visual_id: str | None
    attributes_json: str

    def __post_init__(self) -> None:
        if not isinstance(self.scope, RevisionScope) or not isinstance(self.kind, str) or self.kind not in NODE_KINDS:
            raise InputValidationError("Invalid graph node kind or scope.")
        for name in ("id", "local_anchor", "name"):
            require_text(getattr(self, name), name)
        for name in ("parent_id", "item_id", "visual_id"):
            value = getattr(self, name)
            if value is not None:
                require_text(value, name)
        if self.id != stable_id(*self.scope.key, self.kind, self.parent_id, self.local_anchor):
            raise InputValidationError("Node ID does not match its scoped identity.")
        try:
            attrs = json.loads(self.attributes_json)
        except (TypeError, ValueError) as exc:
            raise InputValidationError("Invalid node attributes.") from exc
        if not isinstance(attrs, dict) or canonical_json(attrs) != self.attributes_json:
            raise InputValidationError("Node attributes must be canonical JSON objects.")

    @property
    def attributes(self) -> dict:
        """Return a fresh attribute mapping without mutating stored identity."""
        return json.loads(self.attributes_json)


@dataclass(frozen=True, slots=True)
class Alias:
    """Separate scoped alias for entity resolution."""

    node_id: str
    text: str

    def __post_init__(self) -> None:
        require_text(self.node_id, "node_id")
        require_text(self.text, "alias")


@dataclass(frozen=True, slots=True)
class ClaimEvidence:
    """Reference specifying whether a source item supports or contradicts a claim."""

    evidence_id: str
    role: Literal["supports", "contradicts"] = "supports"

    def __post_init__(self) -> None:
        require_text(self.evidence_id, "evidence_id")
        if self.role not in ("supports", "contradicts"):
            raise InputValidationError("Invalid claim evidence role.")


@dataclass(frozen=True, slots=True)
class Edge:
    """Directed node relation or typed literal with review and evidence provenance."""

    scope: RevisionScope
    id: str
    subject_id: str
    predicate: str
    object_id: str | None
    literal: LiteralValue | None
    polarity: bool
    qualifiers: tuple[str, ...]
    condition_ids: tuple[str, ...]
    evidence: tuple[ClaimEvidence, ...]
    status: EvidenceState
    extraction_version: str

    def __post_init__(self) -> None:
        if not isinstance(self.scope, RevisionScope):
            raise InputValidationError("Claim requires a revision scope.")
        for name in ("id", "subject_id", "predicate", "extraction_version"):
            require_text(getattr(self, name), name)
        if (self.object_id is None) == (self.literal is None):
            raise InputValidationError("Claim requires exactly one node target or literal.")
        if self.object_id is not None:
            require_text(self.object_id, "object_id")
        elif isinstance(self.literal, str):
            require_text(self.literal, "literal")
        elif type(self.literal) is not bool:
            require_number(self.literal, "literal")
        if type(self.polarity) is not bool or self.status not in EVIDENCE_STATES:
            raise InputValidationError("Claim requires explicit polarity and valid status.")
        require_text_tuple(self.qualifiers, "qualifiers")
        require_text_tuple(self.condition_ids, "condition_ids")
        if type(self.evidence) is not tuple or not self.evidence or any(not isinstance(link, ClaimEvidence) for link in self.evidence):
            raise InputValidationError("Claim requires typed source evidence links.")
        require_text_tuple(tuple(link.evidence_id for link in self.evidence), "evidence IDs")
        expected = stable_id(*self.scope.key, self.subject_id, self.predicate, self.object_id, self.literal,
                             self.polarity, sorted(self.qualifiers), sorted(self.condition_ids))
        if self.id != expected:
            raise InputValidationError("Claim ID does not match its scoped identity.")


@dataclass(frozen=True, slots=True)
class ManifestItem:
    """Public navigation item and its real or prepared logical source location."""

    id: str
    location: Location
    visual_id: str | None = None

    def __post_init__(self) -> None:
        require_text(self.id, "item ID")
        if not isinstance(self.location, (PdfLocation, VideoLocation)):
            raise InputValidationError("Manifest item requires a source location.")
        if isinstance(self.location, PdfLocation) and self.location.block_id != self.id:
            raise InputValidationError("Manifest item does not match PDF anchor.")
        if self.visual_id is not None:
            require_text(self.visual_id, "visual_id")


@dataclass(frozen=True, slots=True)
class GraphManifest:
    """Published navigation manifest tied to one revision and known analysis mode."""

    items: tuple[ManifestItem, ...]
    coverage: float
    warnings: tuple[str, ...] = ()
    lesson: Lesson | None = None

    def __post_init__(self) -> None:
        if type(self.items) is not tuple or any(not isinstance(item, ManifestItem) for item in self.items):
            raise InputValidationError("Manifest requires typed items.")
        require_text_tuple(tuple(item.id for item in self.items), "manifest item IDs")
        require_number(self.coverage, "coverage")
        if not 0 <= self.coverage <= 1:
            raise InputValidationError("Coverage must be in [0, 1].")
        require_text_tuple(self.warnings, "manifest warnings", unique=False)
        if self.lesson is not None:
            if not isinstance(self.lesson, Lesson) or self.lesson.coverage != self.coverage:
                raise InputValidationError("Stored lesson and graph coverage must agree.")
            if not set(self.lesson.warnings) <= set(self.warnings):
                raise InputValidationError("Graph manifest must preserve stored lesson warnings.")
            if self.lesson.source_type == "pdf":
                expected = tuple((block.id, page.page, block.visual_id)
                                 for page in self.lesson.pages for block in page.blocks)
                actual = tuple((item.id, item.location.page, item.visual_id)
                               for item in self.items if isinstance(item.location, PdfLocation))
            else:
                expected = tuple((moment.id, VideoLocation(moment.observed_ms, moment.end_ms), moment.visual_id)
                                 for moment in self.lesson.moments)
                actual = tuple((item.id, item.location, item.visual_id) for item in self.items
                               if isinstance(item.location, VideoLocation))
            if expected != actual or len(actual) != len(self.items):
                raise InputValidationError("Stored lesson and graph navigation must agree.")


@dataclass(frozen=True, slots=True)
class SearchChunk:
    """An intact heading/row/condition group for local lexical retrieval."""

    id: str
    text: str
    heading_path: tuple[str, ...]
    item_ids: tuple[str, ...]
    node_ids: tuple[str, ...]
    evidence_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        require_text(self.id, "chunk ID")
        require_text(self.text, "chunk text")
        require_text_tuple(self.heading_path, "heading path", unique=False)
        for name in ("item_ids", "node_ids", "evidence_ids"):
            require_text_tuple(getattr(self, name), name)
        if not self.item_ids or not self.evidence_ids:
            raise InputValidationError("Search chunks require navigation items and evidence.")


@dataclass(frozen=True, slots=True)
class GraphSnapshot:
    """Scoped snapshot of a candidate build or immutable published revision."""

    ref: GraphRef
    spec: RevisionSpec
    generation: int
    nodes: tuple[Node, ...]
    aliases: tuple[Alias, ...]
    evidence: tuple[Evidence, ...]
    edges: tuple[Edge, ...]
    chunks: tuple[SearchChunk, ...]
    manifest: GraphManifest | None


@dataclass(frozen=True, slots=True)
class ValidationReport:
    """Graph review tied to a particular generation; errors block publication."""

    scope: RevisionScope
    generation: int
    errors: tuple[str, ...]
    warnings: tuple[str, ...]

    @property
    def valid(self) -> bool:
        """Return whether the validated graph has no blocking integrity errors."""
        return not self.errors


@dataclass(frozen=True, slots=True)
class DeletionReceipt:
    """Receipt for removal of a scoped graph and its stored references."""

    ref: GraphRef
    deleted: bool
    crop_refs: tuple[str, ...]
