"""Unified retrieval, explicitly paired source comparisons, practice and feedback."""

from decimal import Decimal
from unicodedata import normalize
from uuid import uuid4

from ..config import PipelineConfig
from ..contracts import Focus, RequestContext, VideoLocation, record_dict, require_text
from ..errors import InputValidationError
from ..graph.schema import GraphIntegrityError, GraphRef, GraphSnapshot, RevisionScope, stable_id
from ..graph.search import GraphRetriever, RetrievalConstraints, SemanticScorer, anchor_candidates, validate_focus, visible_node_ids
from ..graph.store import GraphStore
from ..reasoning.errors import InsufficientEvidenceError, PlanValidationError
from ..reasoning.resolution import BoundIntent
from ..reasoning.rules import compare_values, decimal_text, evaluate_quadratic, parse_decimal
from ..voice.contracts import Transcript
from .contracts import (AttemptResult, ConceptSelection, ExplanationStyle, Feedback, LearningProgress,
                        PairedComparison, PairedRetrieval, PracticeItem, SourcePair, SourceReading)
from .practice import _bound, checked_answer, create_practice, grade_response
from .state import LearningState

_CONCEPT_PRIORITY = {"curve": 3, "equation": 3, "cell": 3, "observation": 3, "visual_state": 3,
                     "diagram_component": 2, "figure": 2, "table": 2, "concept": 2, "block": 1,
                     "section": 1, "caption": 1, "footnote": 1}


def select_concept(snapshot: GraphSnapshot, focus: Focus, learner_choice: str | None = None) -> ConceptSelection:
    """Resolve an explicit visible choice before using the selected graph anchor."""
    validate_focus(snapshot, focus)
    nodes = {node.id: node for node in snapshot.nodes}
    visible = visible_node_ids(snapshot, focus.location.time_ms if isinstance(focus.location, VideoLocation) else None)
    if learner_choice is not None:
        require_text(learner_choice, "learner choice")
        if learner_choice in nodes and learner_choice in visible:
            node = nodes[learner_choice]
        else:
            anchors = anchor_candidates(snapshot, focus, learner_choice)
            if not anchors.candidates or anchors.ambiguous:
                raise InsufficientEvidenceError("Choose one unambiguous validated source concept.")
            node = nodes[anchors.candidates[0].node_id]
    else:
        anchors = anchor_candidates(snapshot, focus, "this one")
        candidates = [(candidate.score, _CONCEPT_PRIORITY.get(nodes[candidate.node_id].kind, 0), candidate.node_id)
                      for candidate in anchors.candidates if nodes[candidate.node_id].kind in _CONCEPT_PRIORITY]
        if not candidates:
            raise InsufficientEvidenceError("The selected item has no supported learning concept.")
        best = max((score, priority) for score, priority, _ in candidates)
        selected = [node_id for score, priority, node_id in candidates if (score, priority) == best]
        if len(selected) != 1:
            raise InsufficientEvidenceError("Choose which concept you want to practice.")
        node = nodes[selected[0]]
    if node.kind not in _CONCEPT_PRIORITY:
        raise InsufficientEvidenceError("The selected node is not a supported learning concept.")
    by_item = {item.id: item for item in snapshot.manifest.items}
    cursor = node
    while cursor is not None and cursor.item_id not in by_item:
        cursor = nodes.get(cursor.parent_id)
    if cursor is None:
        raise InsufficientEvidenceError("The concept has no navigable source anchor.")
    item = by_item[cursor.item_id]
    if item.id != focus.item_id:
        focus = Focus(focus.lesson_id, focus.revision, item.id, item.location,
                      focus.selection_epoch, item.visual_id)
        validate_focus(snapshot, focus)
    return ConceptSelection(focus, node.id, node.name, node.kind)


class LearningEngine:
    """Coordinates local learning state with immutable, authorised validated source revisions."""

    def __init__(self, store: GraphStore, config: PipelineConfig, *,
                 state: LearningState | None = None, semantic: SemanticScorer | None = None) -> None:
        if not isinstance(config, PipelineConfig) or (state is not None and not isinstance(state, LearningState)):
            raise InputValidationError("Learning requires a valid pipeline configuration and session state.")
        self.retriever = GraphRetriever(store, semantic)
        self.store = store
        self.config = config
        self.state = state if state is not None else LearningState()

    def _snapshot(self, focus: Focus, context: RequestContext) -> GraphSnapshot:
        if not isinstance(focus, Focus) or not isinstance(context, RequestContext):
            raise InputValidationError("Learning requires a pinned focus and authorised context.")
        context.require_lesson(focus.lesson_id, context.owner_scope)
        ref = GraphRef(RevisionScope(context.owner_scope, focus.lesson_id, focus.revision))
        snapshot = self.store.snapshot(context, ref)
        if snapshot.spec.mode != self.config.mode:
            raise GraphIntegrityError("Learning mode does not match the pinned source revision.")
        validate_focus(snapshot, focus)
        return snapshot

    def select_concept(self, focus: Focus, context: RequestContext,
                       learner_choice: str | None = None) -> ConceptSelection:
        return select_concept(self._snapshot(focus, context), focus, learner_choice)

    def _validate_concept(self, concept: ConceptSelection, context: RequestContext) -> GraphSnapshot:
        if not isinstance(concept, ConceptSelection):
            raise InputValidationError("Expected a typed learning concept.")
        snapshot = self._snapshot(concept.focus, context)
        if select_concept(snapshot, concept.focus, concept.node_id) != concept:
            raise InputValidationError("Learning concept does not match its validated graph anchor.")
        return snapshot

    def create_practice(self, focus: Focus, context: RequestContext, *, learner_choice: str | None = None,
                        seed: int = 0, tolerance: Decimal = Decimal(0)) -> PracticeItem:
        snapshot = self._snapshot(focus, context)
        concept = select_concept(snapshot, focus, learner_choice)
        rubric = create_practice(concept, snapshot, seed, self.config.max_plan_steps, tolerance)
        self.state.save_rubric(context, rubric)
        return rubric.item

    def grade_attempt(self, item_id: str, version: str, response: str | Transcript,
                      context: RequestContext, *, attempt_id: str | None = None) -> AttemptResult:
        rubric = self.state.get_rubric(context, item_id, version)
        self._validate_concept(rubric.item.concept, context)
        if attempt_id is None:
            attempt_id = uuid4().hex
        require_text(attempt_id, "attempt ID")
        status, clarification = grade_response(rubric, response)
        digest = stable_id(record_dict(response) if isinstance(response, Transcript) else response)
        return self.state.save_attempt(context, AttemptResult(attempt_id, item_id, version, status, clarification), digest)

    def get_progress(self, concept: ConceptSelection, context: RequestContext) -> LearningProgress:
        self._validate_concept(concept, context)
        return self.state.get_progress(context, concept)

    def set_explanation_style(self, style: ExplanationStyle, context: RequestContext) -> None:
        self.state.set_style(context, style)

    def explain_feedback(self, attempt_id: str, context: RequestContext) -> Feedback:
        result, rubric = self.state.get_attempt(context, attempt_id)
        self._validate_concept(rubric.item.concept, context)
        preference = self.state.get_style(context)
        progress = self.state.get_progress(context, rubric.item.concept)
        style = preference
        if style == "auto":
            style = "guided" if result.status == "incorrect" or progress.correct_attempts <= 1 else "brief"
        if result.status == "clarify":
            return Feedback(result, result.clarification, (), (), rubric.item.concept.focus, style)
        prefix = "Correct." if result.status == "correct" else "Try reviewing the source and calculation."
        text = f"{prefix} {rubric.verified_explanation}"
        derivation = rubric.derivation if style == "guided" else ()
        return Feedback(result, text, derivation, rubric.item.citations, rubric.item.concept.focus, style)

    def pair_sources(self, pdf: Focus, video: Focus, context: RequestContext) -> SourcePair:
        pair = SourcePair(uuid4().hex, pdf, video)
        if self._snapshot(pdf, context).spec.source_type != "pdf" or self._snapshot(video, context).spec.source_type != "youtube":
            raise InputValidationError("Pairing requires a PDF and YouTube revision.")
        self.state.save_pair(context, pair)
        return pair

    def unpair_sources(self, pair_id: str, context: RequestContext) -> None:
        self.state.remove_pair(context, pair_id)

    def retrieve_pair(self, pair_id: str, query: str, context: RequestContext,
                      constraints: RetrievalConstraints = RetrievalConstraints()) -> PairedRetrieval:
        """Retrieve each explicitly paired source independently; never merge graph identities."""
        pair = self.state.get_pair(context, pair_id)
        bundles = []
        for focus in (pair.pdf, pair.video):
            snapshot = self._snapshot(focus, context)
            bundles.append(self.retriever.retrieve(context, snapshot.ref, query, focus, constraints))
        return PairedRetrieval(pair, bundles[0], bundles[1])

    def _source_reading(self, snapshot: GraphSnapshot, focus: Focus) -> SourceReading:
        # READ uses the selected anchor, not a guessed concept or a global matching fact.
        bound = BoundIntent("READ", focus, (), None, None, None, None, None, (), ())
        _, _, answer = checked_answer(bound, snapshot, self.config.max_plan_steps, uuid4().hex)
        return SourceReading(focus, answer.answer, answer.citations)

    def compare_pair(self, pair_id: str, context: RequestContext, *, x: Decimal | None = None) -> PairedComparison:
        """Compare selected source statements or independently checked numerical quantities."""
        pair = self.state.get_pair(context, pair_id)
        if x is not None:
            x = parse_decimal(x)
        pdf_snapshot = self._snapshot(pair.pdf, context)
        video_snapshot = self._snapshot(pair.video, context)
        readings = []
        quantities = []
        for snapshot, focus in ((pdf_snapshot, pair.pdf), (video_snapshot, pair.video)):
            try:
                if x is None:
                    reading = self._source_reading(snapshot, focus)
                else:
                    concept = select_concept(snapshot, focus)
                    checked, _, answer = checked_answer(_bound(concept, "VALUE_AT", x), snapshot,
                                                        self.config.max_plan_steps, uuid4().hex)
                    quantities.append(evaluate_quadratic(checked.operands[0].coefficients, x))
                    reading = SourceReading(focus, answer.answer, answer.citations)
            except (InsufficientEvidenceError, PlanValidationError):
                reading = None
            readings.append(reading)
        pdf, video = readings
        if pdf is None or video is None:
            return PairedComparison(pair, pdf, video, "insufficient",
                                    "Both paired selections need validated support for this comparison.")
        if x is not None:
            try:
                comparison = compare_values(*quantities)
            except InsufficientEvidenceError:
                return PairedComparison(pair, pdf, video, "insufficient", "The validated quantities have incompatible units.")
            unit = "units" if comparison.unit == "unitless" else comparison.unit
            summary = ("The checked values are equal." if comparison.relation == "equal" else
                       f"The PDF value is {decimal_text(abs(comparison.difference))} {unit} {comparison.relation} than the video value.")
            return PairedComparison(pair, pdf, video, "answered", summary)
        def key(line: str) -> str:
            return " ".join(normalize("NFC", line).split())
        texts = {key(line): line for line in pdf.text.splitlines() if line.strip()}
        shared = tuple(dict.fromkeys(texts[key(line)] for line in video.text.splitlines()
                                     if line.strip() and key(line) in texts))
        summary = ("Both selected sources contain the same validated statement." if shared else
                   "The selected sources have different validated wording. No identical statement was established.")
        return PairedComparison(pair, pdf, video, "answered", summary, shared)
