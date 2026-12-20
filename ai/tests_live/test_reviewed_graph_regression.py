"""Free regression over the owner's automatically validated PDF graphs: no model calls.

Rebuilds the validated PDFs from the vision cache (served entirely from cache; a cache miss fails the test rather
than calling Gemini) and checks graph + reasoning with FIXED intent candidates against ground truth taken from
each PDF's native text layer and hand calculation. Isolates extraction/graph/reasoning from the intent model.

Run when review_data/ exists:  DRISHTIAI_CACHE_TESTS=1 python -m unittest tests_live.test_reviewed_graph_regression -v
"""

import os
import sys
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from pipeline import Pipeline  # noqa: E402
from pipeline.adapters.credentials import read_env_file  # noqa: E402
from pipeline.adapters.gemini_vision import GeminiPdfVision  # noqa: E402
from pipeline.config import PipelineConfig  # noqa: E402
from pipeline.contracts import Focus, PdfLocation, RequestContext  # noqa: E402
from pipeline.graph.access import LiveGraphAccess  # noqa: E402
from pipeline.graph.store import SQLiteGraphStore  # noqa: E402
from pipeline.live.pdf import LivePdfAnalysis  # noqa: E402
from pipeline.ports import LivePorts  # noqa: E402
from pipeline.reasoning.engine import ReasoningEngine  # noqa: E402
from live_pdf import lesson_id  # noqa: E402

_ENV = {**read_env_file(), **os.environ}
REVIEW = ROOT / "review_data"
MATHS = ROOT / "test_pdfs" / "QUESTION PAPER_ I Pre-Board_XII_Physics__2026-27_QP.pdf"
BIOLOGY = ROOT / "test_pdfs" / "Photosynthesis_Worksheet.pdf"


class NoCallClient:
    """Any model call here is a cache miss and a test failure."""
    class models:
        @staticmethod
        def generate_content(**kwargs):
            raise AssertionError("Vision cache miss: the regression must not call Gemini.")


class Fixed:
    def __init__(self):
        self.candidate = None

    def parse_intent(self, *args):
        return (self.candidate,)


def tl(row, column, unit=None):
    candidate = {"operation": "TABLE_LOOKUP", "mentions": [row, column], "missing_slots": [], "spans": []}
    return {**candidate, "unit": unit} if unit else candidate


# (pdf, focus selector, cursor x, question, candidate, expected status, required substrings, forbidden substrings)
CASES = [
    (MATHS, "curve:p(x)", 0, "How much higher is the dashed curve than this one at x = 1?",
     {"operation": "COMPARE_AT", "mentions": ["the dashed curve", "this one"], "x": "1", "missing_slots": [], "spans": []}, "answered", ("8.5 units higher",), ()),
    (MATHS, "curve:p(x)", 0, "What is the minimum of this curve?",
     {"operation": "EXTREMUM", "mentions": ["this curve"], "extremum": "minimum", "missing_slots": [], "spans": []}, "answered", ("-4", "x = -2"), ()),
    (MATHS, "curve:p(x)", 0, "What is r at 4?",
     {"operation": "VALUE_AT", "mentions": ["r"], "x": "4", "missing_slots": [], "spans": []}, "answered", ("-5.75",), ()),
    (MATHS, "text:tangent to q", None, "Read this aloud", {"operation": "READ", "mentions": [], "missing_slots": [], "spans": []},
     "answered", ("The tangent to q is not", "horizontal except when x = 1"), ()),
    (MATHS, "text:tangent to q", None, "Why is the tangent to q not horizontal?",
     {"operation": "EXPLAIN", "mentions": ["the tangent to q"], "missing_slots": [], "spans": []}, "answered", ("except when x = 1",), ()),
    (MATHS, "table:Time", None, "What is the height at 2 seconds in metres?", tl("2 seconds", "the height", "metres"), "answered", ("8 m",), ()),
    (MATHS, "table:Time", None, "What is the height at 4 seconds?", tl("4 seconds", "the height"), "answered", ("0 m", "ground-contact"), ()),
    (MATHS, "table:Time", None, "What is the height at 2 seconds in centimetres?", tl("2 seconds", "the height", "centimetres"), "insufficient", (), ()),
    (MATHS, "table:Time", None, "What is the horizontal distance at 3 seconds?", tl("3 seconds", "the horizontal distance"), "insufficient", ("blank",), ()),
    (BIOLOGY, "table:Bright", None, "What is the bright light rate at 35 degrees?", tl("35 degrees", "the bright light rate"), "answered", ("18 bubbles/min", "mean rounded"), ()),
    (BIOLOGY, "table:Bright", None, "What is the dim rate at 25 degrees?", tl("25 degrees", "the dim rate"), "insufficient", ("blank",), ()),
    (BIOLOGY, "table:Bright", None, "What is the rate at 20 degrees?", tl("20 degrees", "the rate"), "clarify", (), ()),
    (BIOLOGY, "figure:flowchart", None, "What comes after the chloroplasts?",
     {"operation": "FOLLOW_EDGE", "mentions": ["the chloroplasts"], "predicate": "FLOWS_TO", "direction": "outgoing", "missing_slots": [], "spans": []},
     "answered", ("Oxygen", "Glucose"), ("Starch",)),
    (BIOLOGY, "text:during water stress", None, "Read this aloud", {"operation": "READ", "mentions": [], "missing_slots": [], "spans": []},
     "answered", ("except when they close", "water stress"), ()),
]
# Every table cell against the text layer: (pdf, selector, row unit word, columns, {key: values})
TABLES = [
    (MATHS, "table:Time", "seconds", (("height", "m"), ("horizontal distance", "m")),
     {0: ("8", "0"), 1: ("9", "2"), 2: ("8", "4"), 3: ("5", None), 4: ("0", "8")}),
    (BIOLOGY, "table:Bright", "degrees", (("bright light rate", "bubbles/min"), ("dim rate", "bubbles/min")),
     {10: ("3", "1"), 15: ("7", "3"), 20: ("14", "6"), 25: ("22", None), 30: ("26", "10"), 35: ("18", "8")}),
]


def select(lesson, selector):
    kind, text = selector.split(":", 1)
    for page in lesson.pages:
        for block in page.blocks:
            description = block.description or ""
            if (kind == "curve" and block.visual_id and f"Series {text}:" in description) or \
               (kind in ("table", "figure") and block.kind == kind and text.casefold() in description.casefold()) or \
               (kind == "text" and block.kind == "text" and text in (block.text or "")):
                return page.page, block
    raise AssertionError(f"No block matches {selector}")


@unittest.skipUnless(_ENV.get("DRISHTIAI_CACHE_TESTS") == "1" and (REVIEW / "graph.sqlite").exists(),
                     "Set DRISHTIAI_CACHE_TESTS=1 with review_data/ present.")
class ReviewedGraphRegression(unittest.TestCase):
    def setUp(self):
        # Work on a private copy: the owner's live runs may be writing review_data/graph.sqlite at the same time,
        # and two writers on a shared mount corrupt SQLite transactions ("disk I/O error").
        # Nothing in review_data/ is ever written here; the vision cache is only read.
        work = Path(tempfile.mkdtemp(prefix="drishti-validated-"))
        self.addCleanup(shutil.rmtree, work, True)
        shutil.copy2(REVIEW / "graph.sqlite", work / "graph.sqlite")
        self.store = SQLiteGraphStore(work / "graph.sqlite")
        self.addCleanup(self.store.close)
        self.config = PipelineConfig(mode="live")
        model = _ENV.get("DRISHTIAI_PDF_MODEL") or _ENV.get("DRISHTIAI_INTENT_MODEL") or "gemini-3.8-flash"
        vision = GeminiPdfVision(model, client=NoCallClient(), cache_dir=REVIEW / "vision_cache")
        self.lessons, self.intent = {}, Fixed()
        for pdf in (MATHS, BIOLOGY):
            lid = lesson_id(pdf)
            ctx = RequestContext("owner", "regression", (lid,), "en", "regression")
            adapter = LivePdfAnalysis(self.store, ocr=vision, vision=vision,
                                      provider_version=vision.version)
            access = LiveGraphAccess(self.store)
            Pipeline.live(self.config, ctx, LivePorts(adapter, Mock(), retrieval=access, evidence=access)).pdf(pdf, lesson_id=lid)
            ref = self.store.active_ref(ctx, lid)
            self.lessons[pdf] = (lid, ref, self.store.snapshot(ctx, ref).manifest.lesson)
        self.engine = ReasoningEngine(self.store, self.intent, self.config)

    def ask(self, pdf, selector, cursor, question, candidate):
        lid, ref, lesson = self.lessons[pdf]
        page, block = select(lesson, selector)
        self.intent.candidate = candidate
        ctx = RequestContext("owner", "r", (lid,), "en", "r")
        focus = Focus(lid, ref.scope.revision, block.id, PdfLocation(page, block.id), 0, block.visual_id, cursor)
        return self.engine.ask_detailed(focus, question, "r", f"{lid}|{selector}|{question}", ctx)

    def test_known_answers(self):
        for pdf, selector, cursor, question, candidate, status, required, forbidden in CASES:
            with self.subTest(question=question):
                answer = self.ask(pdf, selector, cursor, question, candidate)
                text = answer.answer or answer.clarification or ""
                self.assertEqual(answer.status, status, text)
                for needle in required:
                    self.assertIn(needle, text)
                for needle in forbidden:
                    self.assertNotIn(needle, text)

    def test_every_table_cell_matches_the_text_layer(self):
        for pdf, selector, unit_word, columns, truth in TABLES:
            for key, values in truth.items():
                for (column, unit), value in zip(columns, values):
                    question = f"What is the {column} at {key} {unit_word}?"
                    with self.subTest(question=question):
                        answer = self.ask(pdf, selector, None, question, tl(f"{key} {unit_word}", f"the {column}"))
                        if value is None:
                            self.assertNotEqual(answer.status, "answered")
                            self.assertIn("blank", answer.answer or "")
                        else:
                            self.assertEqual(answer.status, "answered", answer.answer)
                            self.assertIn(f" is {value} {unit}", answer.answer)


if __name__ == "__main__":
    unittest.main()
