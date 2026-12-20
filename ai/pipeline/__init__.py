"""Public interface for the DrishtiAI worker."""
from os import PathLike
from collections.abc import Mapping
from decimal import Decimal
from uuid import uuid4
from .config import LIVE_SCHEMA_VERSION, PipelineConfig
from .contracts import Answer, AudioSpec, Evidence, EvidenceLink, Focus, PdfLocation, RequestContext, VideoLocation, record_dict, require_integer, require_text, require_text_tuple
from .errors import AccessDeniedError, ConfigurationError, FeatureUnavailableError, InputValidationError, OutputValidationError
from .ports import LearningPort, LivePorts, ProgressCallback, SourceRequest
from .progress import StageReporter
from .providers import get_provider, Provider
from .sources import video_id, read_pdf_source
from .worker import run, run_live, items
from .graph.search import EvidenceBundle, RetrievalConstraints
from .learning.contracts import (AttemptResult, ConceptSelection, ExplanationStyle, Feedback, LearningProgress,
                                 PairedComparison, PairedRetrieval, PracticeItem, SourcePair)
from .reasoning.errors import InsufficientEvidenceError
from .voice.contracts import SpeechOutput, Transcript, TurnHandle, VoiceEvent, VoicePolicy
from .voice.session import VoiceSessionManager
from .voice.speech import SpeechPreferences, render_spoken, speakable, synthesise


class Pipeline:
    def __init__(self, provider: Provider | None = None, progress: ProgressCallback | None = None, *,
                 config: PipelineConfig | None = None, context: RequestContext | None = None,
                 ports: LivePorts | None = None) -> None:
        """Configure prepared execution by default or an explicit injected live pipeline."""
        self.config = PipelineConfig() if config is None else config
        if not isinstance(self.config, PipelineConfig):
            raise ConfigurationError("Expected a PipelineConfig.")
        self.progress = StageReporter(progress)
        self.context = context
        self.ports = ports
        self._voice: VoiceSessionManager | None = None
        if self.config.mode == "live":
            if provider is not None or not isinstance(context, RequestContext) or not isinstance(ports, LivePorts):
                raise ConfigurationError("Live mode requires a RequestContext and LivePorts instead of a prepared provider.")
            self.provider = None
        else:
            if context is not None or ports is not None:
                raise ConfigurationError("Live dependencies require explicit live mode.")
            self.provider = provider if provider is not None else get_provider()
            mode = getattr(self.provider, "mode", None)
            if not isinstance(mode, str) or not mode.strip():
                raise ConfigurationError("Prepared provider must declare a valid mode.")
            if mode == "live":
                raise ConfigurationError("Use Pipeline.live with typed live adapters.")
            for method in ("observe", "describe", "inspect_page", "tutor", "practice"):
                if not callable(getattr(self.provider, method, None)):
                    raise ConfigurationError(f"Prepared provider must implement {method}.")

    @classmethod
    def live(cls, config: PipelineConfig, context: RequestContext, ports: LivePorts,
             progress: ProgressCallback | None = None) -> "Pipeline":
        """Construct live execution explicitly, failing on invalid or missing dependencies."""
        if not isinstance(config, PipelineConfig) or config.mode != "live":
            raise ConfigurationError("Pipeline.live requires configuration with mode='live'.")
        return cls(progress=progress, config=config, context=context, ports=ports)

    def _source_lesson_id(self, lesson_id: str | None) -> str:
        """Resolve a new source request or an explicitly authorised lesson revision."""
        if lesson_id is None:
            return uuid4().hex
        if self.context is None:
            raise FeatureUnavailableError("An explicit lesson ID requires a live pipeline.")
        self.context.require_lesson(lesson_id, self.context.owner_scope)
        return lesson_id

    def youtube(self, url: str, *, lesson_id: str | None = None) -> dict:
        """Process an HTTPS YouTube link through the configured execution mode."""
        key = video_id(url)
        uid = self._source_lesson_id(lesson_id)
        if self.ports is not None:
            return run_live("youtube", key, SourceRequest(uid, self.context, self.config), self.ports, self.progress)
        return run(uid, "youtube", key, self.provider, self.progress)

    def pdf(self, source: str | PathLike[str] | bytes, *, lesson_id: str | None = None) -> dict:
        """Validate a bounded PDF source and dispatch through the selected mode."""
        uid = self._source_lesson_id(lesson_id)
        data = read_pdf_source(source, self.config.max_pdf_bytes)
        if self.ports is not None:
            return run_live("pdf", data, SourceRequest(uid, self.context, self.config), self.ports, self.progress)
        return run(uid, "pdf", data, self.provider, self.progress, config=self.config)

    def get_evidence(self, lesson_id: str, revision: str, evidence_ids: tuple[str, ...]) -> tuple[Evidence, ...]:
        """Read typed evidence through the configured live graph boundary within authorised scope."""
        require_text(lesson_id, "lesson_id")
        require_text(revision, "revision")
        require_text_tuple(evidence_ids, "evidence IDs")
        if self.ports is None or self.context is None:
            raise FeatureUnavailableError("Evidence access requires an explicit live pipeline and graph adapter.")
        self.context.require_lesson(lesson_id, self.context.owner_scope)
        if self.ports.evidence is None:
            raise FeatureUnavailableError("Live evidence access has no configured graph adapter.")
        result = self.ports.evidence.get_evidence(lesson_id, revision, evidence_ids, self.context)
        if (type(result) is not tuple or any(not isinstance(item, Evidence) or item.source_revision != revision
                                             or item.extraction_method == "prepared_fixture" for item in result)
                or tuple(item.id for item in result) != evidence_ids):
            raise OutputValidationError("Evidence adapter returned mismatched or prepared-only records.")
        return result

    def ask_detailed(self, focus: Focus, text: str, session_id: str, turn_id: str) -> Answer:
        """Answer through the configured live reasoner and verify its ordered source citations."""
        if not isinstance(focus, Focus):
            raise InputValidationError("Detailed questions require a typed Focus.")
        require_text(text, "question")
        require_text(session_id, "session_id")
        require_text(turn_id, "turn_id")
        if self.ports is None or self.context is None:
            raise FeatureUnavailableError("Detailed questions require an explicit live pipeline.")
        if session_id != self.context.session_id:
            raise AccessDeniedError("Question session does not match the authorised context.")
        self.context.require_lesson(focus.lesson_id, self.context.owner_scope)
        if self.ports.reasoning is None:
            raise FeatureUnavailableError("Live question reasoning has no configured reasoning adapter.")
        if self.ports.evidence is None:
            raise FeatureUnavailableError("Detailed questions require an evidence adapter for citation verification.")
        result = self.ports.reasoning.ask_detailed(focus, text, session_id, turn_id, self.context)
        if not isinstance(result, Answer) or result.turn_id != turn_id or result.revision != focus.revision:
            raise OutputValidationError("Reasoning adapter returned a mismatched answer.")
        self._verify_citations(focus, result.citations)
        return result

    def _verify_citations(self, focus: Focus, citations: tuple[EvidenceLink, ...]) -> tuple[Evidence, ...]:
        """Independently check validated source links and the frozen video horizon."""
        if not citations:
            return ()
        ids = tuple(link.evidence_id for link in citations)
        if len(set(ids)) != len(ids):
            raise OutputValidationError("Adapter returned duplicate citations.")
        evidence = self.get_evidence(focus.lesson_id, focus.revision, ids)
        if any(item.review_state != "accepted" or item.location != link.location
               or link.source_revision != focus.revision for item, link in zip(evidence, citations)):
            raise OutputValidationError("Citations do not match validated source evidence.")
        for item in evidence:
            if type(item.location) is not type(focus.location):
                raise OutputValidationError("Citation belongs to a different source type.")
            if isinstance(focus.location, VideoLocation) and (item.location.time_ms > focus.location.time_ms
                    or (item.location.end_ms is not None and item.location.end_ms > focus.location.time_ms)):
                raise OutputValidationError("Citation belongs to a future video state.")
        return evidence

    def _learning_port(self) -> LearningPort:
        if self.ports is None or self.context is None or self.ports.learning is None:
            raise FeatureUnavailableError("Live learning requires a configured learning adapter.")
        return self.ports.learning

    def _check_learning_focus(self, focus: Focus) -> None:
        if not isinstance(focus, Focus):
            raise InputValidationError("Learning requires a pinned Focus.")
        if self.context is None:
            raise FeatureUnavailableError("Learning requires a live pipeline.")
        self.context.require_lesson(focus.lesson_id, self.context.owner_scope)

    def _check_learning_concept(self, focus: Focus, concept: ConceptSelection) -> None:
        if not isinstance(concept, ConceptSelection) or (
                concept.focus.lesson_id, concept.focus.revision, concept.focus.selection_epoch
                ) != (focus.lesson_id, focus.revision, focus.selection_epoch):
            raise OutputValidationError("Learning concept must remain in the selected source revision.")
        if type(concept.focus.location) is not type(focus.location) or (
                isinstance(focus.location, VideoLocation) and concept.focus.location.time_ms > focus.location.time_ms):
            raise OutputValidationError("Learning concept is outside the selected source state.")

    def retrieve_detailed(self, focus: Focus, query: str,
                          constraints: RetrievalConstraints = RetrievalConstraints()) -> EvidenceBundle:
        """Return bounded lexical, semantic (when configured), and graph retrieval results."""
        self._check_learning_focus(focus)
        adapter = getattr(self.ports.retrieval, "retrieve_bundle", None) if self.ports else None
        if not callable(adapter):
            raise FeatureUnavailableError("Detailed retrieval requires a graph retrieval adapter.")
        bundle = adapter(focus, query, self.context, constraints)
        self._verify_bundle(focus, bundle)
        return bundle

    def _verify_bundle(self, focus: Focus, bundle: EvidenceBundle) -> None:
        if not isinstance(bundle, EvidenceBundle) or bundle.ref.scope.key != (
                self.context.owner_scope, focus.lesson_id, focus.revision):
            raise OutputValidationError("Retrieval returned a mismatched source revision.")
        node_ids = {node.id for node in bundle.graph.nodes}
        evidence_ids = {item.id for item in bundle.graph.evidence}
        if any(node.scope != bundle.ref.scope for node in bundle.graph.nodes) or any(
                claim.scope != bundle.ref.scope or claim.status != "accepted" or claim.subject_id not in node_ids
                or (claim.object_id is not None and claim.object_id not in node_ids)
                or not set(claim.condition_ids) <= node_ids
                or any(link.evidence_id not in evidence_ids for link in claim.evidence)
                for claim in bundle.graph.claims):
            raise OutputValidationError("Retrieval returned graph records from another source revision.")
        if any(not set(chunk.node_ids) <= node_ids or not set(chunk.evidence_ids) <= evidence_ids
               for chunk in bundle.chunks):
            raise OutputValidationError("Retrieval returned unsupported search chunks.")
        actual = self._verify_citations(focus, tuple(EvidenceLink(item.id, item.location, item.source_revision)
                                                   for item in bundle.graph.evidence))
        if actual != bundle.graph.evidence:
            raise OutputValidationError("Retrieval text or provenance did not match the stored evidence.")

    def select_concept(self, focus: Focus, learner_choice: str | None = None) -> ConceptSelection:
        """Choose a concept only inside the authorised pinned lesson."""
        port = self._learning_port()
        self._check_learning_focus(focus)
        result = port.select_concept(focus, self.context, learner_choice)
        self._check_learning_concept(focus, result)
        return result

    def create_practice(self, focus: Focus, *, learner_choice: str | None = None,
                        seed: int = 0, tolerance: Decimal = Decimal(0)) -> PracticeItem:
        """Generate a practice prompt with private evaluator state and verified citations."""
        port = self._learning_port()
        self._check_learning_focus(focus)
        result = port.create_practice(focus, self.context, learner_choice=learner_choice,
                                      seed=seed, tolerance=tolerance)
        if not isinstance(result, PracticeItem):
            raise OutputValidationError("Learning adapter returned an invalid practice item.")
        self._check_learning_concept(focus, result.concept)
        self._verify_citations(result.concept.focus, result.citations)
        return result

    def grade_attempt(self, item_id: str, version: str, response: str | Transcript, *,
                      attempt_id: str | None = None) -> AttemptResult:
        """Grade an answer against the stored versioned rubric."""
        result = self._learning_port().grade_attempt(item_id, version, response, self.context, attempt_id=attempt_id)
        if not isinstance(result, AttemptResult) or (result.item_id, result.version) != (item_id, version) or (
                attempt_id is not None and result.attempt_id != attempt_id):
            raise OutputValidationError("Learning adapter returned a mismatched attempt.")
        return result

    def explain_feedback(self, attempt_id: str) -> Feedback:
        """Return personalised checked feedback with a revisit location."""
        result = self._learning_port().explain_feedback(attempt_id, self.context)
        if not isinstance(result, Feedback) or result.result.attempt_id != attempt_id:
            raise OutputValidationError("Learning adapter returned mismatched feedback.")
        self._check_learning_focus(result.revisit)
        self._verify_citations(result.revisit, result.citations)
        return result

    def get_learning_progress(self, concept: ConceptSelection) -> LearningProgress:
        if not isinstance(concept, ConceptSelection):
            raise InputValidationError("Expected a learning concept.")
        self._check_learning_focus(concept.focus)
        result = self._learning_port().get_progress(concept, self.context)
        if not isinstance(result, LearningProgress) or result.concept != concept:
            raise OutputValidationError("Learning adapter returned mismatched progress.")
        return result

    def set_explanation_style(self, style: ExplanationStyle) -> None:
        self._learning_port().set_explanation_style(style, self.context)

    def pair_sources(self, pdf: Focus, video: Focus) -> SourcePair:
        """Explicitly pair one PDF and one YouTube selection owned by this session."""
        port = self._learning_port()
        self._check_learning_focus(pdf)
        self._check_learning_focus(video)
        pair = port.pair_sources(pdf, video, self.context)
        if not isinstance(pair, SourcePair) or (pair.pdf, pair.video) != (pdf, video):
            raise OutputValidationError("Learning adapter returned a mismatched source pair.")
        return pair

    def unpair_sources(self, pair_id: str) -> None:
        self._learning_port().unpair_sources(pair_id, self.context)

    def retrieve_pair(self, pair_id: str, query: str,
                      constraints: RetrievalConstraints = RetrievalConstraints()) -> PairedRetrieval:
        result = self._learning_port().retrieve_pair(pair_id, query, self.context, constraints)
        if not isinstance(result, PairedRetrieval) or result.pair.pair_id != pair_id:
            raise OutputValidationError("Learning adapter returned mismatched paired retrieval.")
        for focus, bundle in ((result.pair.pdf, result.pdf), (result.pair.video, result.video)):
            self._check_learning_focus(focus)
            self._verify_bundle(focus, bundle)
        return result

    def compare_pair(self, pair_id: str, *, x: Decimal | None = None) -> PairedComparison:
        """Compare validated facts or same-unit checked quantities across an explicit pair."""
        comparison = self._learning_port().compare_pair(pair_id, self.context, x=x)
        if not isinstance(comparison, PairedComparison) or comparison.pair.pair_id != pair_id:
            raise OutputValidationError("Learning adapter returned a mismatched paired comparison.")
        for focus, reading in ((comparison.pair.pdf, comparison.pdf), (comparison.pair.video, comparison.video)):
            self._check_learning_focus(focus)
            if reading is not None:
                self._verify_citations(focus, reading.citations)
        return comparison

    def _voice_manager(self) -> VoiceSessionManager:
        """Create the session's voice lifecycle on demand with checked live dependencies."""
        if self._voice is not None:
            return self._voice
        if self.ports is None or self.context is None:
            raise FeatureUnavailableError("Voice requires an explicit live pipeline.")
        reasoner = self.ports.reasoning
        if (self.ports.speech is None or self.ports.evidence is None or reasoner is None
                or not callable(getattr(reasoner, "prepare_focus", None))
                or not callable(getattr(reasoner, "cancel_turn", None))):
            raise FeatureUnavailableError("Voice requires streaming speech, evidence and cancellable reasoning adapters.")
        self._voice = VoiceSessionManager(self.context, self.config, self.ports.speech, reasoner, self.ask_detailed)
        return self._voice

    async def open_turn(self, focus: Focus, audio_spec: AudioSpec, session_id: str,
                        policy: VoicePolicy | None = None) -> TurnHandle:
        """Start an authorised voice turn with a frozen selection."""
        return await self._voice_manager().open_turn(focus, audio_spec, session_id, policy)

    async def push_audio(self, turn_id: str, sequence: int, pcm: bytes) -> tuple[VoiceEvent, ...]:
        """Accept one raw PCM frame and return available notifications."""
        return await self._voice_manager().push_audio(turn_id, sequence, pcm)

    async def poll_turn_events(self, turn_id: str) -> tuple[VoiceEvent, ...]:
        """Drain notifications produced asynchronously since the last read."""
        return await self._voice_manager().poll_events(turn_id)

    async def finish_turn(self, turn_id: str) -> tuple[VoiceEvent, ...]:
        """Finish recording and return the cached transcript and terminal result."""
        return await self._voice_manager().finish_turn(turn_id)

    async def cancel_turn(self, turn_id: str, reason: str) -> VoiceEvent:
        """Invalidate a turn and discard late results."""
        return await self._voice_manager().cancel_turn(turn_id, reason)

    async def close_voice(self) -> None:
        """Release the voice session when the caller disconnects."""
        if self._voice is not None:
            await self._voice.aclose()

    async def synthesise_answer(self, answer: Answer, voice: str,
                                preferences: SpeechPreferences = SpeechPreferences()) -> SpeechOutput | None:
        """Render checked speech and optionally ask the configured synthesis provider."""
        if self.ports is None or self.context is None:
            raise FeatureUnavailableError("Speech synthesis requires an explicit live pipeline.")
        text = render_spoken(answer, preferences)
        if text is None:
            return None
        return await synthesise(text, voice, self.context, self.config, self.ports.synthesis)

    async def speak(self, text: str, voice: str) -> SpeechOutput:
        """Read pipeline-produced text aloud: a validated pause narration (gap_cue["text"]), a practice prompt or
        feedback explanation. Maths is spelled out first ("p(x) = -5" -> "p of x equals negative 5")."""
        if self.ports is None or self.context is None:
            raise FeatureUnavailableError("Speech synthesis requires an explicit live pipeline.")
        require_text(text, "speech text")
        return await synthesise(speakable(text), voice, self.context, self.config, self.ports.synthesis)

    @staticmethod
    def _live_focus(lesson: Mapping, item_id: str) -> Focus:
        """Project a legacy live selection into a pinned Focus without inventing a cursor position."""
        require_text(item_id, "item_id")
        if lesson.get("mode") != "live" or lesson.get("schema_version") != LIVE_SCHEMA_VERSION:
            raise InputValidationError("Expected a live lesson manifest.")
        try:
            if lesson.get("source_type") == "pdf":
                matches = [(page["page"], block) for page in lesson["pages"] for block in page["blocks"] if block["id"] == item_id]
                if len(matches) != 1:
                    raise InputValidationError("Unknown or ambiguous live lesson item.")
                page, item = matches[0]
                location = PdfLocation(page, item_id)
            elif lesson.get("source_type") == "youtube":
                moments = [moment for moment in lesson["moments"] if moment["id"] == item_id]
                if len(moments) != 1:
                    raise InputValidationError("Unknown or ambiguous live lesson item.")
                item = moments[0]
                location = VideoLocation(item["observed_ms"])
            else:
                raise InputValidationError("Unsupported live lesson source type.")
            return Focus(lesson["lesson_id"], lesson["revision"], item_id, location, 0, item.get("visual_id"))
        except (KeyError, TypeError, AttributeError) as exc:
            raise InputValidationError("Malformed live lesson selection.") from exc

    @staticmethod
    def _resolve(lesson: Mapping, item_id: str) -> tuple[dict, dict]:
        """Resolve exactly one prepared item and validate its physical location."""
        require_text(item_id, "item_id")
        if not isinstance(lesson, Mapping):
            raise InputValidationError("Expected a lesson mapping.")
        if lesson.get("mode") == "live" or lesson.get("schema_version") == "2.1":
            raise InputValidationError("Use a live pipeline for a live lesson.")
        if lesson.get("source_type") not in ("pdf", "youtube"):
            raise InputValidationError("Unsupported lesson source type.")
        try:
            matches = [item for item in items(lesson) if item["id"] == item_id]
            if len(matches) != 1:
                raise InputValidationError("Unknown or ambiguous lesson item.")
            item = matches[0]
            if not isinstance(item, dict):
                raise InputValidationError("Lesson item must be an object.")
            if lesson["source_type"] == "youtube":
                require_integer(item.get("observed_ms"), "observed_ms")
                return item, {"time_ms": item["observed_ms"]}
            page = next(p["page"] for p in lesson["pages"] if item in p["blocks"])
            require_integer(page, "page", 1)
            return item, {"page": page, "block_id": item_id}
        except (KeyError, TypeError, StopIteration) as exc:
            raise InputValidationError("Invalid lesson selection structure.") from exc

    def ask(self, lesson: Mapping, item_id: str, question: str) -> dict:
        """Return the legacy answer contract after checking inputs and tutor output."""
        if not isinstance(question, str):
            raise InputValidationError("Question must be a string.")
        if not isinstance(lesson, Mapping):
            raise InputValidationError("Expected a lesson mapping.")
        if self.ports is not None:
            self.context.require_lesson(lesson.get("lesson_id"), lesson.get("owner_scope"))
            if self.ports.reasoning is None:
                raise FeatureUnavailableError("Live question reasoning has no configured reasoning adapter.")
            focus = self._live_focus(lesson, item_id)
            result = self.ask_detailed(focus, question, self.context.session_id, uuid4().hex)
            citations = []
            for link in result.citations:
                location = {key: value for key, value in record_dict(link.location).items() if value is not None}
                citations.append({**location, "evidence_id": link.evidence_id, "source_revision": link.source_revision})
            return {"answer": result.answer, "uncertain": result.uncertain, "citations": citations}
        item, location = self._resolve(lesson, item_id)
        answer = self.provider.tutor(lesson, item, question)
        if answer is not None and not isinstance(answer, str):
            raise OutputValidationError("Prepared tutor must return a string or None.")
        return {"answer": answer, "uncertain": not answer,
                "citations": [location] if answer else []}

    def practice(self, lesson: Mapping, item_id: str) -> dict | None:
        """Return prepared practice or a live prompt with a private stored rubric."""
        if not isinstance(lesson, Mapping):
            raise InputValidationError("Expected a lesson mapping.")
        if self.ports is not None:
            self.context.require_lesson(lesson.get("lesson_id"), lesson.get("owner_scope"))
            self._learning_port()
            try:
                return record_dict(self.create_practice(self._live_focus(lesson, item_id)))
            except InsufficientEvidenceError:
                return None
        item, location = self._resolve(lesson, item_id)
        pair = self.provider.practice(lesson, item)
        if pair is None:
            return None
        if not isinstance(pair, (tuple, list)) or len(pair) != 2 or any(not isinstance(value, str) or not value.strip() for value in pair):
            raise OutputValidationError("Prepared practice must return a prompt and answer key or None.")
        prompt, key = pair
        return {"prompt": prompt, "answer_key": key, "citation": location}
