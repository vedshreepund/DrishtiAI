import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Event
from unittest.mock import Mock

from pipeline.config import PipelineConfig
from pipeline.contracts import Evidence, Focus, PdfLocation, RequestContext
from pipeline.errors import AccessDeniedError, InputValidationError
from pipeline.graph.build import make_edge, mint_node
from pipeline.graph.fixtures import build_prepared_worksheet
from pipeline.graph.schema import Alias, ClaimEvidence, GraphIntegrityError, GraphManifest, ManifestItem, RevisionSpec, SearchChunk, stable_id
from pipeline.graph.store import SQLiteGraphStore
from pipeline.reasoning.engine import ReasoningEngine
from pipeline.reasoning.intent import RuleIntentProvider
from pipeline.reasoning.memory import TurnStateStore


def build_unseen_graph(store, context, *, mode="live", first_a=7, second_a=2, first_style="dashed", second_style="solid"):
    """Synthetic validated source with coefficients and styles independent of the bundled worksheet."""
    digest = stable_id(first_a, second_a, first_style, second_style, mode)
    spec = RevisionSpec(digest, "pdf", mode, "en", "pipeline-2", "synthetic", "synthetic", "none", "synthetic", page_count=1)
    build = store.begin_revision(context, "lesson", spec)
    scope = build.scope
    items = (ManifestItem("text", PdfLocation(1, "text")), ManifestItem("f_block", PdfLocation(1, "f_block"), "f_visual"),
             ManifestItem("g_block", PdfLocation(1, "g_block"), "g_visual"))
    store.set_manifest(context, build, GraphManifest(items, 1))
    figure = store.add_node(context, build, mint_node(scope, "figure", "figure", {}, name="figure"))
    unit = store.add_node(context, build, mint_node(scope, "unit", "unit", {}, name="unitless"))
    def add_claim(subject, predicate, evidence_ids, *, target=None, literal=None):
        edge = make_edge(scope, subject, predicate, object_node=target, literal=literal, polarity=True,
                         evidence=tuple(ClaimEvidence(item) for item in evidence_ids), extraction_version="synthetic")
        store.add_claim(context, build, edge)
        store.set_claim_state(context, build, edge.id, "accepted", "synthetic-review")
    chunks = []
    for symbol, coefficient, style in (("f", first_a, first_style), ("g", second_a, second_style)):
        expression = f"{symbol}(x) = {coefficient}(x + 1)^2 + 4"
        for evidence_id, anchor, raw in (("formula_" + symbol, "text", expression), ("style_" + symbol, f"{symbol}_block", f"{symbol} is the {style} curve")):
            candidate = Evidence(evidence_id, PdfLocation(1, anchor), scope.revision, "synthetic", "1", "proposed", raw_text=raw)
            store.add_evidence(context, build, candidate)
            store.set_evidence_state(context, build, evidence_id, "accepted", "synthetic-review")
        curve = store.add_node(context, build, mint_node(scope, "curve", f"{symbol}_block", {}, name=symbol, parent_id=figure.id,
                                                         item_id=f"{symbol}_block", visual_id=f"{symbol}_visual"))
        equation = store.add_node(context, build, mint_node(scope, "equation", "equation_" + symbol, {}, name=f"{symbol}(x)", parent_id=curve.id, item_id="text"))
        label = store.add_node(context, build, mint_node(scope, "label", "label_" + symbol, {}, name=style, parent_id=curve.id))
        store.add_alias(context, build, Alias(curve.id, style + " curve"))
        eq, visual = "formula_" + symbol, "style_" + symbol
        add_claim(figure, "HAS_SERIES", (visual,), target=curve)
        add_claim(curve, "HAS_STYLE", (visual,), target=label)
        add_claim(curve, "DEFINED_BY", (eq, visual), target=equation)
        add_claim(equation, "EXPRESSION", (eq,), literal=expression)
        for parameter, value in (("A", coefficient), ("H", -1), ("K", 4)):
            add_claim(equation, f"COEFFICIENT_{parameter}", (eq,), literal=value)
        add_claim(equation, "HAS_UNIT", (eq,), target=unit)
        chunks.append(SearchChunk(symbol, expression + " " + style, (), ("text", f"{symbol}_block"), (curve.id, equation.id), (eq, visual)))
    store.index_chunks(context, build, tuple(chunks))
    return store.publish_revision(context, build, store.validate_graph(context, build))


class ReasoningEngineTests(unittest.TestCase):
    def setUp(self):
        self.store = SQLiteGraphStore()
        self.addCleanup(self.store.close)
        self.ctx = RequestContext("owner", "session", ("lesson",), "en", "request")
        self.ref = build_prepared_worksheet(self.store, self.ctx, "lesson")
        self.focus = Focus("lesson", self.ref.scope.revision, "p1_curve_5", PdfLocation(1, "p1_curve_5"), 0, "curve_5", 3)
        self.engine = ReasoningEngine(self.store, RuleIntentProvider(), PipelineConfig())

    def ask(self, question, turn_id, focus=None):
        return self.engine.ask_detailed(focus or self.focus, question, "session", turn_id, self.ctx)

    def test_release_gate_and_followup(self):
        first = self.ask("How much higher is this one than the solid one?", "t1")
        self.assertEqual(first.status, "answered")
        self.assertIn("4 units higher", first.answer)
        self.assertIn("Four units higher", first.spoken_text)
        self.assertTrue({"equation_g", "equation_f", "style_f", "style_g"} <= {link.evidence_id for link in first.citations})
        self.assertEqual(self.ask("How much higher is this one than the solid one?", "t1"), first)
        follow = self.ask("And at one?", "t2")
        self.assertIn("4 units higher", follow.answer)
        equal = self.ask("And at two?", "t3")
        self.assertIn("equal", equal.answer)
        zero = self.ask("And at zero?", "t4")
        self.assertIn("16 units higher", zero.answer)

    def test_unseen_coefficients_and_swapped_style_independently(self):
        ref = build_unseen_graph(self.store, self.ctx, first_a=7, second_a=2, first_style="dashed", second_style="solid")
        focus = Focus("lesson", ref.scope.revision, "f_block", PdfLocation(1, "f_block"), 0, "f_visual", 1)
        neural = Mock()
        neural.parse_intent.return_value = ({"operation": "COMPARE_AT", "mentions": ["this one", "solid curve"]},)
        engine = ReasoningEngine(self.store, neural, PipelineConfig(mode="live"))
        answer = engine.ask_detailed(focus, "Compare this one with the solid curve", "session", "unseen", self.ctx)
        self.assertEqual(answer.status, "answered")
        self.assertIn("20 units higher", answer.answer)
        self.assertTrue({"formula_f", "formula_g", "style_f", "style_g"} <= {link.evidence_id for link in answer.citations})
        neural.parse_intent.assert_called_once()
        self.assertNotIn("20", neural.parse_intent.call_args.args[0])

        # Change coefficients while keeping the original solid/dashed mapping.
        changed_coefficients = build_unseen_graph(self.store, self.ctx, first_a=7, second_a=2,
                                                  first_style="solid", second_style="dashed")
        changed_focus = Focus("lesson", changed_coefficients.scope.revision, "g_block", PdfLocation(1, "g_block"), 0, "g_visual", 1)
        changed = engine.ask_detailed(changed_focus, "Compare this one with the solid curve", "session", "changed-coefficients", self.ctx)
        self.assertIn("20 units lower", changed.answer)
        # Change style binding with the original coefficient pair independently.
        changed_styles = build_unseen_graph(self.store, self.ctx, first_a=1, second_a=5, first_style="dashed", second_style="solid")
        style_focus = Focus("lesson", changed_styles.scope.revision, "f_block", PdfLocation(1, "f_block"), 0, "f_visual", 1)
        swapped = engine.ask_detailed(style_focus, "Compare this one with the solid curve", "session", "changed-styles", self.ctx)
        self.assertIn("16 units lower", swapped.answer)

    def test_multiple_distinct_model_candidates_are_not_guessed(self):
        model = Mock()
        model.parse_intent.return_value = ({"operation": "COMPARE_AT", "mentions": ["f", "g"]},
                                           {"operation": "COMPARE_AT", "mentions": ["g", "f"]})
        self.engine = ReasoningEngine(self.store, model, PipelineConfig())
        result = self.ask("Compare f and g at three", "ambiguous")
        self.assertEqual(result.status, "clarify")
        self.assertEqual(result.citations, ())

    def test_clarification_unsupported_and_selection_change(self):
        partial = self.ask("Compare g", "t1")
        self.assertEqual(partial.status, "clarify")
        result = self.ask("f", "t2")
        self.assertEqual(result.status, "answered")
        self.assertIn("4 units higher", result.answer)
        unsupported = self.ask("What is the weather?", "t3")
        self.assertEqual(unsupported.status, "insufficient")
        changed = self.ask("And at one?", "t4", replace(self.focus, selection_epoch=1))
        self.assertEqual(changed.status, "clarify")
        continued = self.ask("And at one?", "t5")
        self.assertEqual(continued.status, "answered")

    def test_scope_mode_and_turn_identity(self):
        with self.assertRaises(AccessDeniedError):
            self.engine.ask_detailed(self.focus, "Describe", "other", "t", self.ctx)
        with self.assertRaises(AccessDeniedError):
            self.engine.ask_detailed(self.focus, "Describe", "session", "t", replace(self.ctx, allowed_lesson_ids=()))
        with self.assertRaises(GraphIntegrityError):
            ReasoningEngine(self.store, RuleIntentProvider(), PipelineConfig(mode="live")).ask_detailed(self.focus, "Describe", "session", "t", self.ctx)
        self.ask("Describe", "t1")
        with self.assertRaises(InputValidationError):
            self.ask("Compare f and g", "t1")
        self.assertIn("solid curve", self.engine.prepare_focus(self.focus, self.ctx))
        with self.assertRaises(GraphIntegrityError):
            self.engine.prepare_focus(replace(self.focus, item_id="p1_curve_1", location=PdfLocation(1, "p1_curve_1")), self.ctx)

    def test_provider_timeout_and_cancel_preserve_successful_memory(self):
        adapter = RuleIntentProvider()
        began, release = Event(), Event()
        class BlockingPort:
            def parse_intent(self, text, glossary, memory, context, config):
                if text == "And at zero?":
                    began.set()
                    release.wait(5)
                if text == "And at five?":
                    raise TimeoutError("private timeout")
                return adapter.parse_intent(text, glossary, memory, context, config)
        self.engine = ReasoningEngine(self.store, BlockingPort(), PipelineConfig())
        self.assertEqual(self.ask("Compare g and f at three", "t1").status, "answered")
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(self.ask, "And at zero?", "t2")
            try:
                self.assertTrue(began.wait(5))
                self.assertTrue(self.engine.cancel_turn(self.ctx, "session", "t2"))
            finally:
                release.set()
            self.assertEqual(future.result(timeout=5).status, "cancelled")
        self.assertEqual(self.ask("And at five?", "t3").status, "failed")
        self.assertIn("4 units higher", self.ask("And at one?", "t4").answer)
