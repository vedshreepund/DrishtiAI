import re
import unittest
from dataclasses import replace
from decimal import Decimal
from unittest.mock import Mock

from pipeline import Pipeline
from pipeline.config import PipelineConfig
from pipeline.contracts import Evidence, Focus, PdfLocation, RequestContext, VideoLocation, record_dict
from pipeline.errors import AccessDeniedError, FeatureUnavailableError, InputValidationError, OutputValidationError
from pipeline.graph.access import LiveGraphAccess
from pipeline.graph.build import make_edge, mint_node
from pipeline.graph.schema import (ClaimEvidence, GraphManifest, GraphNotFoundError, ManifestItem,
                                   RevisionSpec, SearchChunk)
from pipeline.graph.store import SQLiteGraphStore
from pipeline.learning.engine import LearningEngine
from pipeline.learning.state import LearningState
from pipeline.live.pdf import FigureCandidate, LivePdfAnalysis, TableCell
from pipeline.live.video_graph import LiveVideoAnalyzer
from pipeline.live.video_records import WindowObservation
from pipeline.ports import LivePorts
from pipeline.reasoning.engine import ReasoningEngine
from pipeline.reasoning.errors import InsufficientEvidenceError
from pipeline.reasoning.intent import RuleIntentProvider
from pipeline.voice.asr import assemble_final
from pipeline.voice.contracts import TranscriptAlternative, TranscriptSegment, UncertainSpan
from test_live_pdf import SAMPLE, image_pdf
from test_live_video_units import Provider, URL
from test_reasoning_engine import build_unseen_graph


class LearningPracticeTests(unittest.TestCase):
    def setUp(self):
        self.store = SQLiteGraphStore()
        self.addCleanup(self.store.close)
        self.ctx = RequestContext("owner", "session", ("lesson",), "en", "request")
        self.config = PipelineConfig(mode="live")
        self.ref = build_unseen_graph(self.store, self.ctx)
        self.focus = Focus("lesson", self.ref.scope.revision, "f_block", PdfLocation(1, "f_block"), 4, "f_visual", 1)
        self.learning = LearningEngine(self.store, self.config)
        self.access = LiveGraphAccess(self.store)
        reasoner = ReasoningEngine(self.store, RuleIntentProvider(), self.config)
        self.ai = Pipeline.live(self.config, self.ctx, LivePorts(Mock(), Mock(), evidence=self.access,
                                retrieval=self.access, reasoning=reasoner, learning=self.learning))

    def make_item(self, seed=0, **kwargs):
        item = self.ai.create_practice(self.focus, seed=seed, **kwargs)
        x = Decimal(re.search(r"x = (-?\d+(?:\.\d+)?)", item.prompt).group(1))
        expected = 7 * (x + 1) ** 2 + 4
        return item, expected

    def test_concept_choice_overrides_focus_and_practice_is_private(self):
        chosen = self.ai.select_concept(self.focus)
        alternate = self.ai.select_concept(self.focus, "solid curve")
        self.assertEqual((chosen.label, alternate.label), ("f", "g"))
        self.assertEqual(alternate.focus.item_id, "g_block")
        item, expected = self.make_item()
        self.assertNotIn("answer_key", record_dict(item))
        self.assertNotIn("expected", record_dict(item))
        self.assertIn("formula_f", {link.evidence_id for link in item.citations})
        self.assertNotEqual(item.prompt, self.make_item(seed=1)[0].prompt)
        result = self.ai.grade_attempt(item.item_id, item.version, str(expected), attempt_id="first")
        self.assertEqual(result.status, "correct")
        feedback = self.ai.explain_feedback("first")
        self.assertEqual(feedback.revisit, item.concept.focus)
        self.assertTrue(feedback.citations)
        self.assertIn(str(expected), feedback.explanation)
        self.assertEqual(feedback.style, "guided")
        self.assertTrue(feedback.derivation)
        second = self.ai.create_practice(self.focus, learner_choice="solid curve")
        self.assertEqual(second.concept.node_id, alternate.node_id)

    def test_numeric_equivalents_tolerance_wrong_units_and_replay(self):
        item, expected = self.make_item(tolerance=Decimal("0.1"))
        correct = self.ai.grade_attempt(item.item_id, item.version, f"{expected + Decimal('0.05')} units", attempt_id="a")
        self.assertEqual(correct.status, "correct")
        self.assertEqual(self.ai.grade_attempt(item.item_id, item.version, f"{expected + Decimal('0.05')} units",
                                             attempt_id="a"), correct)
        with self.assertRaises(InputValidationError):
            self.ai.grade_attempt(item.item_id, item.version, str(expected + 1), attempt_id="a")
        equivalent = self.ai.grade_attempt(item.item_id, item.version, f"{int(expected) * 2}/2")
        self.assertEqual(equivalent.status, "correct")
        wrong_unit = self.ai.grade_attempt(item.item_id, item.version, f"{expected} kg")
        self.assertEqual(wrong_unit.status, "incorrect")
        progress = self.ai.get_learning_progress(item.concept)
        self.assertEqual((progress.graded_attempts, progress.correct_attempts, progress.last_status), (3, 2, "incorrect"))
        guided = self.ai.explain_feedback(wrong_unit.attempt_id)
        self.assertEqual(guided.style, "guided")
        self.ai.set_explanation_style("brief")
        brief = self.ai.explain_feedback(wrong_unit.attempt_id)
        self.assertEqual(brief.style, "brief")
        self.assertEqual(brief.derivation, ())
        self.assertEqual(brief.citations, guided.citations)

    def test_transcription_ambiguity_does_not_grade_or_reveal_key(self):
        item, expected = self.make_item()
        ambiguous = assemble_final((TranscriptSegment("s", 0, 100, str(expected), True,
                                    (TranscriptAlternative(str(expected + 1), 0.99),)),))
        result = self.ai.grade_attempt(item.item_id, item.version, ambiguous)
        self.assertEqual(result.status, "clarify")
        feedback = self.ai.explain_feedback(result.attempt_id)
        self.assertEqual(feedback.derivation, ())
        self.assertEqual(feedback.citations, ())
        self.assertNotIn(str(expected), feedback.explanation)
        self.assertEqual(self.ai.get_learning_progress(item.concept).graded_attempts, 0)
        equivalent = assemble_final((TranscriptSegment("s", 0, 100, str(expected), True,
                                     (TranscriptAlternative(f"{expected}.0"),)),))
        self.assertEqual(self.ai.grade_attempt(item.item_id, item.version, equivalent).status, "correct")
        uncertain = assemble_final((TranscriptSegment("s", 0, 100, str(expected), True,
                                    uncertain_spans=(UncertainSpan(0, len(str(expected))),)),))
        self.assertEqual(self.ai.grade_attempt(item.item_id, item.version, uncertain).status, "clarify")

    def test_legacy_live_practice_projection_and_detailed_retrieval(self):
        lesson = {"mode": "live", "schema_version": "2.1", "lesson_id": "lesson", "owner_scope": "owner",
                  "revision": self.ref.scope.revision, "source_type": "pdf",
                  "pages": [{"page": 1, "blocks": [{"id": "f_block", "visual_id": "f_visual"}]}]}
        practice = self.ai.practice(lesson, "f_block")
        self.assertIn("item_id", practice)
        self.assertNotIn("answer_key", practice)
        bundle = self.ai.retrieve_detailed(self.focus, "solid curve")
        self.assertTrue({"formula_f", "formula_g"} <= {item.id for item in bundle.graph.evidence})
        with self.assertRaises(FeatureUnavailableError):
            Pipeline().create_practice(self.focus)
        fabricated = replace(bundle, graph=replace(bundle.graph, evidence=(
            replace(bundle.graph.evidence[0], raw_text="changed source"), *bundle.graph.evidence[1:])))
        adapter = Mock()
        adapter.retrieve_bundle.return_value = fabricated
        other = Pipeline.live(self.config, self.ctx, LivePorts(Mock(), Mock(), evidence=self.access, retrieval=adapter))
        with self.assertRaises(OutputValidationError):
            other.retrieve_detailed(self.focus, "curve")

    def test_rubric_session_scope_version_expiry_and_deleted_revision(self):
        item, expected = self.make_item()
        with self.assertRaises(InputValidationError):
            self.ai.grade_attempt(item.item_id, "wrong-version", str(expected))
        for context in (replace(self.ctx, session_id="another"), replace(self.ctx, owner_scope="another"),
                        replace(self.ctx, allowed_lesson_ids=())):
            with self.subTest(context=context), self.assertRaises(AccessDeniedError):
                self.learning.grade_attempt(item.item_id, item.version, str(expected), context)
        now = [0.0]
        short = LearningEngine(self.store, self.config, state=LearningState(ttl_seconds=2, clock=lambda: now[0]))
        expiring = short.create_practice(self.focus, self.ctx)
        now[0] = 2.0
        with self.assertRaises(AccessDeniedError):
            short.grade_attempt(expiring.item_id, expiring.version, "1", self.ctx)
        self.store.delete_revision(self.ctx, self.ref)
        with self.assertRaises(GraphNotFoundError):
            self.ai.grade_attempt(item.item_id, item.version, str(expected))

    def test_disputed_mathematical_claim_cannot_make_rubric(self):
        snapshot = self.store.snapshot(self.ctx, self.ref)
        bad = replace(snapshot, edges=tuple(replace(edge, status="disputed") if edge.predicate == "COEFFICIENT_A" else edge
                                            for edge in snapshot.edges))
        from pipeline.learning.practice import create_practice
        with self.assertRaises(InsufficientEvidenceError):
            create_practice(self.ai.select_concept(self.focus), bad, 0, self.config.max_plan_steps)

    def test_paired_checked_numeric_comparison_and_incompatible_units(self):
        ctx = replace(self.ctx, allowed_lesson_ids=("lesson", "video"))
        for unit in ("unitless", "kg"):
            spec = RevisionSpec(("b" if unit == "unitless" else "c") * 64, "youtube", "live", "en", "pipeline-2",
                                "test", "test", "test", "test", duration_ms=1000)
            build = self.store.begin_revision(ctx, "video", spec)
            scope = build.scope
            location = VideoLocation(100, 400)
            evidence = Evidence("expression", location, scope.revision, "synthetic", "1", "proposed",
                                raw_text=f"v(x) = 3(x + 1)^2 + 4; unit {unit}",
                                timing_basis="estimate", modality="visible")
            self.store.add_evidence(ctx, build, evidence)
            self.store.set_evidence_state(ctx, build, evidence.id, "accepted", "test-review")
            curve = self.store.add_node(ctx, build, mint_node(scope, "curve", "curve", {}, name="v", item_id="m"))
            equation = self.store.add_node(ctx, build, mint_node(scope, "equation", "equation", {}, name="v(x)", parent_id=curve.id))
            quantity_unit = self.store.add_node(ctx, build, mint_node(scope, "unit", "unit", {}, name=unit, parent_id=curve.id))
            def claim(subject, predicate, target=None, literal=None):
                edge = make_edge(scope, subject, predicate, object_node=target, literal=literal, polarity=True,
                                 evidence=(ClaimEvidence(evidence.id),), extraction_version="test")
                self.store.add_claim(ctx, build, edge)
                self.store.set_claim_state(ctx, build, edge.id, "accepted", "test-review")
            claim(curve, "DEFINED_BY", equation)
            claim(curve, "HAS_UNIT", quantity_unit)
            claim(equation, "EXPRESSION", literal="v(x) = 3(x + 1)^2 + 4")
            for predicate, value in (("COEFFICIENT_A", 3), ("COEFFICIENT_H", -1), ("COEFFICIENT_K", 4)):
                claim(equation, predicate, literal=value)
            self.store.set_manifest(ctx, build, GraphManifest((ManifestItem("m", VideoLocation(400)),), 1))
            self.store.index_chunks(ctx, build, (SearchChunk("chunk", evidence.raw_text, (), ("m",),
                                                           (curve.id, equation.id), (evidence.id,)),))
            ref = self.store.publish_revision(ctx, build, self.store.validate_graph(ctx, build))
            focus = Focus("video", ref.scope.revision, "m", VideoLocation(400), 4)
            pair = self.learning.pair_sources(self.focus, focus, ctx)
            comparison = self.learning.compare_pair(pair.pair_id, ctx, x=Decimal(1))
            if unit == "unitless":
                self.assertEqual(comparison.status, "answered")
                self.assertIn("16 units higher", comparison.summary)
                self.assertTrue(all(link.location.end_ms <= 400 for link in comparison.video.citations))
            else:
                self.assertEqual(comparison.status, "insufficient")
                self.assertIn("incompatible units", comparison.summary)


class LearningSourceTests(unittest.TestCase):
    def setUp(self):
        self.store = SQLiteGraphStore()
        self.addCleanup(self.store.close)
        self.ctx = RequestContext("owner", "session", ("pdf", "video"), "en", "request")
        self.config = PipelineConfig(mode="live")
        self.learning = LearningEngine(self.store, self.config)
        self.access = LiveGraphAccess(self.store)
        self.provider = Provider()
        self.provider.proposals = (WindowObservation(100, 500, "board", "equation", ("f(x) = (x - 2)^2 - 3",)),
                                   WindowObservation(600, 900, "board", "change", ("The red arrow points right",)))
        video = LiveVideoAnalyzer(self.store, self.provider, model_version="controlled")
        reasoner = ReasoningEngine(self.store, RuleIntentProvider(), self.config)
        self.ai = Pipeline.live(self.config, self.ctx, LivePorts(LivePdfAnalysis(self.store), video,
                                retrieval=self.access, evidence=self.access, reasoning=reasoner, learning=self.learning))

    def source_focus(self):
        pdf = self.ai.pdf(SAMPLE, lesson_id="pdf")
        video = self.ai.youtube(URL, lesson_id="video")
        equation = next(block for page in pdf["pages"] for block in page["blocks"]
                        if (block.get("text") or "").startswith("f(x)"))
        moment = video["moments"][0]
        return (Focus("pdf", pdf["revision"], equation["id"], PdfLocation(1, equation["id"]), 1),
                Focus("video", video["revision"], moment["id"], VideoLocation(moment["observed_ms"]), 1, moment["visual_id"]))

    def test_explicit_pair_reading_retrieval_and_revocation(self):
        pdf_focus, video_focus = self.source_focus()
        with self.assertRaises(AccessDeniedError):
            self.ai.compare_pair("unpaired")
        pair = self.ai.pair_sources(pdf_focus, video_focus)
        result = self.ai.compare_pair(pair.pair_id)
        self.assertEqual(result.status, "answered")
        self.assertIn("f(x) = (x - 2)^2 - 3", result.shared_facts)
        self.assertTrue(all(isinstance(link.location, PdfLocation) for link in result.pdf.citations))
        self.assertTrue(all(link.location.end_ms <= 500 for link in result.video.citations))
        retrieval = self.ai.retrieve_pair(pair.pair_id, "arrow equation")
        self.assertEqual(retrieval.pdf.ref.scope.lesson_id, "pdf")
        self.assertEqual(retrieval.video.ref.scope.lesson_id, "video")
        self.assertTrue(all(item.location.end_ms <= 500 for item in retrieval.video.graph.evidence))
        with self.assertRaises(AccessDeniedError):
            self.learning.compare_pair(pair.pair_id, replace(self.ctx, session_id="different"))
        with self.assertRaises(AccessDeniedError):
            self.learning.compare_pair(pair.pair_id, replace(self.ctx, allowed_lesson_ids=("pdf",)))
        self.assertEqual(self.ai.compare_pair(pair.pair_id, x=Decimal(1)).status, "insufficient")
        self.ai.unpair_sources(pair.pair_id)
        with self.assertRaises(AccessDeniedError):
            self.ai.retrieve_pair(pair.pair_id, "equation")

    def test_video_recall_uses_reviewed_text_and_ambiguous_words(self):
        self.provider.proposals = (WindowObservation(100, 500, "board", "first", ("The blue arrow points left",)),)
        video = self.ai.youtube(URL, lesson_id="video")
        moment = video["moments"][0]
        focus = Focus("video", video["revision"], moment["id"], VideoLocation(moment["observed_ms"]), 1, moment["visual_id"])
        item = self.ai.create_practice(focus, seed=0)
        self.assertIn("____", item.prompt)
        expected = "blue"
        result = self.ai.grade_attempt(item.item_id, item.version, "BLUE")
        self.assertEqual(result.status, "correct")
        transcript = assemble_final((TranscriptSegment("s", 0, 100, expected, True,
                                       (TranscriptAlternative("red"),)),))
        unresolved = self.ai.grade_attempt(item.item_id, item.version, transcript)
        self.assertEqual(unresolved.status, "clarify")
        self.assertTrue(all(isinstance(link.location, VideoLocation) for link in item.citations))

    def test_reviewed_table_practice_uses_header_and_numeric_zero(self):
        vision = Mock()
        vision.inspect.return_value = FigureCandidate("Mass table", cells=(
            TableCell(0, 0, (0., 0., 1., .3), "Mass kg", column_span=2, unit="kg", column_header=True),
            TableCell(1, 0, (0., .3, .5, 1.), "0"),
            TableCell(1, 1, (.5, .3, 1., 1.), "")))
        pdf = LivePdfAnalysis(self.store, vision=vision,
                             provider_version="table-test")
        ai = Pipeline.live(self.config, self.ctx, LivePorts(pdf, Mock(), evidence=self.access, learning=self.learning))
        lesson = ai.pdf(image_pdf(), lesson_id="pdf")
        snapshot = self.store.snapshot(self.ctx, self.store.active_ref(self.ctx, "pdf"))
        cell = next(node for node in snapshot.nodes if node.kind == "cell" and node.name == "0")
        focus = Focus("pdf", lesson["revision"], cell.item_id, PdfLocation(1, cell.item_id), 1, cell.visual_id)
        item = ai.create_practice(focus, learner_choice=cell.id)
        self.assertIn("Mass kg", item.prompt)
        self.assertEqual(ai.grade_attempt(item.item_id, item.version, "0 kg").status, "correct")
        self.assertEqual(ai.grade_attempt(item.item_id, item.version, "0kg").status, "correct")
        self.assertEqual(ai.grade_attempt(item.item_id, item.version, "0 m").status, "incorrect")
        self.assertEqual(ai.grade_attempt(item.item_id, item.version, "0 KG").status, "incorrect")
        blank = next(node for node in snapshot.nodes if node.kind == "cell" and node.name == "Blank cell")
        with self.assertRaises(InsufficientEvidenceError):
            ai.create_practice(focus, learner_choice=blank.id)
