"""Provider-independent tests for Gemini PDF vision, the PNG encoder and the evidence validation.

A fake Gemini client is used: these verify request construction, schema conversion, box handling,
evidence filtering and graph publication. They are NOT evidence of real OCR or vision accuracy
(see scripts/live_pdf.py and docs/evidence for live runs).
"""

import json
import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from pipeline import Pipeline
from pipeline.adapters.gemini_vision import GeminiPdfVision, crop_box
from pipeline.adapters.png import encode_rgb_png
from pipeline.config import PipelineConfig
from pipeline.contracts import Focus, PdfLocation, RequestContext
from pipeline.errors import ConfigurationError, InputValidationError, OutputValidationError
from pipeline.graph.access import LiveGraphAccess
from pipeline.graph.store import SQLiteGraphStore
from pipeline.live.pdf import CropRef, LivePdfAnalysis
from pipeline.ports import LivePorts, SourceRequest
from pipeline.reasoning.engine import ReasoningEngine
from pipeline.reasoning.intent import RuleIntentProvider

SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "curves.pdf"
CONFIG = PipelineConfig(mode="live")
CTX = RequestContext("owner", "session", ("lesson",), "en", "request")
REQUEST = SourceRequest("lesson", CTX, CONFIG)
CROP = CropRef(1, (0.1, 0.2, 0.5, 0.6), 2, 2, 6, bytes([255, 0, 0, 0, 255, 0, 0, 0, 255, 255, 255, 255]))


class FakeModels:
    def __init__(self, respond):
        self.respond = respond
        self.requests = []

    def generate_content(self, *, model, contents, config):
        self.requests.append((model, contents, config))
        payload = self.respond(config["system_instruction"], contents)
        return SimpleNamespace(text=json.dumps(payload), usage_metadata=None)


def vision(respond):
    return GeminiPdfVision("test-vision", client=SimpleNamespace(models=FakeModels(respond)))


class PngTests(unittest.TestCase):
    def test_encodes_rows_with_stride(self):
        png = encode_rgb_png(2, 2, 6, CROP.pixels)
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        width, height = struct.unpack(">II", png[16:24])
        self.assertEqual((width, height), (2, 2))
        start = png.index(b"IDAT") + 4
        length = struct.unpack(">I", png[start - 8:start - 4])[0]
        self.assertEqual(zlib.decompress(png[start:start + length]), b"\x00" + CROP.pixels[:6] + b"\x00" + CROP.pixels[6:])
        with self.assertRaises(ValueError):
            encode_rgb_png(2, 2, 5, CROP.pixels)


class GeminiVisionTests(unittest.TestCase):
    def test_response_schemas_have_no_length_or_range_constraints(self):
        """Live regression: Gemini rejected the schemas ('too many states') because of maxItems/minItems."""
        from pipeline.adapters.gemini_vision import FIGURE_SCHEMA, OCR_SCHEMA
        text = json.dumps([OCR_SCHEMA, FIGURE_SCHEMA])
        for keyword in ("maxItems", "minItems", "minimum", "maximum", "maxLength", "pattern", "format"):
            self.assertNotIn(keyword, text)

    def test_long_model_lists_are_bounded_in_code(self):
        candidate = vision(lambda *a: {"description": "d", "labels": [f"L{i}" for i in range(300)], "axes": ["a"] * 30,
                                       "series": [], "series_units": [], "arrows": [], "cells": []}).inspect(CROP, "", (), REQUEST)
        self.assertEqual((len(candidate.labels), len(candidate.axes)), (100, 10))

    def test_box_conversion_and_validation(self):
        self.assertEqual(crop_box([100, 200, 300, 900]), (0.2, 0.1, 0.9, 0.3))
        self.assertEqual(crop_box([-5, 0, 1200, 1000]), (0.0, 0.0, 1.0, 1.0))
        for bad in ([1, 2, 3], [500, 500, 400, 600], "box", [0, 0, 1000, None]):
            with self.assertRaises(OutputValidationError):
                crop_box(bad)

    def test_ocr_returns_proposed_spans_and_sends_the_crop_image(self):
        adapter = vision(lambda instruction, contents: {"lines": [
            {"text": "y = -2x^2 + 3", "box_2d": [100, 50, 200, 950]}, {"text": "  ", "box_2d": [0, 0, 10, 10]}]})
        spans = adapter.extract(CROP, REQUEST)
        self.assertEqual(len(spans), 1)
        self.assertEqual((spans[0].text, spans[0].method, spans[0].review), ("y = -2x^2 + 3", "ocr", "proposed"))
        self.assertEqual(spans[0].box, (0.05, 0.1, 0.95, 0.2))
        part = adapter._client.models.requests[0][1][0]
        self.assertEqual(part.inline_data.mime_type, "image/png")
        self.assertTrue(part.inline_data.data.startswith(b"\x89PNG"))
        self.assertEqual(adapter.calls[0].kind, "ocr")

    def test_empty_visual_cannot_supply_evidence(self):
        with self.assertRaises(OutputValidationError):
            vision(lambda *args: {}).inspect(CROP, "", (), REQUEST)

    def test_figure_candidate_conversion(self):
        def respond(instruction, contents):
            context = json.loads(contents[1].split("Context: ", 1)[1])
            self.assertEqual(context["nearby_page_text"], ["h(t) = 4t"])
            return {"description": "A table of mass.", "labels": ["h", "h", ""], "axes": [], "series": [{"label": "h", "style": "dotted"}],
                    "series_units": [], "arrows": [], "cells": [
                        {"row": 0, "column": 0, "text": "mass", "unit": "kg", "row_header": False, "column_header": True, "box_2d": [0, 0, 500, 1000]},
                        {"row": 1, "column": 0, "text": "", "row_header": False, "column_header": False, "box_2d": [500, 0, 1000, 1000]}]}
        candidate = vision(respond).inspect(CROP, "", ("h(t) = 4t",), REQUEST)
        self.assertEqual(candidate.labels, ("h",))
        self.assertEqual(candidate.series, (("h", "dotted"),))
        self.assertEqual([(c.text, c.unit, c.column_header) for c in candidate.cells], [("mass", "kg", True), ("", None, False)])

    def test_configuration_and_budget(self):
        with self.assertRaises(ConfigurationError):
            GeminiPdfVision("", client=SimpleNamespace(models=FakeModels(lambda *a: {})))
        adapter = GeminiPdfVision("m", client=SimpleNamespace(models=FakeModels(lambda *a: {"lines": []})), max_calls=1)
        adapter.extract(CROP, REQUEST)
        with self.assertRaises(Exception):
            adapter.extract(CROP, REQUEST)
        with self.assertRaises(OutputValidationError):
            vision(lambda *a: {"lines": "x"}).extract(CROP, REQUEST)


class AutomaticPdfWiringTests(unittest.TestCase):
    """MOCK wiring: canned vision output on the real bundled PDF through LivePdfAnalysis and reasoning."""

    def test_automatic_publication(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = SQLiteGraphStore()
        self.addCleanup(store.close)

        def respond(instruction, contents):
            return {"description": "Two parabolas share a minimum.", "labels": ["f", "g"], "axes": [],
                    "series": [{"label": "f", "style": "solid"}, {"label": "g", "style": "dashed"}],
                    "series_units": [{"label": "f", "unit": "unitless"}, {"label": "g", "unit": "unitless"}],
                    "arrows": [], "cells": []}

        model = vision(respond)

        def run(lesson_id):
            adapter = LivePdfAnalysis(store, vision=model, provider_version=model.version)
            engine = ReasoningEngine(store, RuleIntentProvider(), CONFIG)
            access = LiveGraphAccess(store)
            ctx = RequestContext("owner", "session", (lesson_id,), "en", "request")
            ai = Pipeline.live(CONFIG, ctx, LivePorts(adapter, Mock(), reasoning=engine, retrieval=access, evidence=access))
            return ai, ai.pdf(SAMPLE, lesson_id=lesson_id)

        ai, lesson = run("lesson")
        block = next(b for b in lesson["pages"][0]["blocks"] if "dashed curve in shared figure" in (b.get("description") or ""))
        focus = Focus("lesson", lesson["revision"], block["id"], PdfLocation(1, block["id"]), 0, block["visual_id"], 3)
        answer = ai.ask_detailed(focus, "How much higher is this one than the solid one?", "session", "turn")
        self.assertEqual(answer.status, "answered")
        self.assertIn("4 units higher", answer.answer)


class FunctionLabelTests(unittest.TestCase):
    def test_series_labelled_with_argument_binds_to_equation_symbol(self):
        """Live finding: a legend printed 'p(x)' while the equation defined 'p'."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = SQLiteGraphStore()
        self.addCleanup(store.close)
        model = vision(lambda *a: {"description": "Two parabolas.", "labels": ["f(x)", "g(x)"], "axes": [],
                                   "series": [{"label": "f(x)", "style": "solid"}, {"label": "g(x)", "style": "dashed"}],
                                   "series_units": [{"label": "f(x)", "unit": "unitless"}, {"label": "g(x)", "unit": "unitless"}],
                                   "arrows": [], "cells": []})
        def run():
            adapter = LivePdfAnalysis(store, vision=model, provider_version=model.version)
            access = LiveGraphAccess(store)
            ai = Pipeline.live(CONFIG, CTX, LivePorts(adapter, Mock(), reasoning=ReasoningEngine(store, RuleIntentProvider(), CONFIG),
                                                      retrieval=access, evidence=access))
            return ai, ai.pdf(SAMPLE, lesson_id="lesson")
        ai, lesson = run()
        block = next(b for b in lesson["pages"][0]["blocks"] if "g(x): dashed" in (b.get("description") or ""))
        focus = Focus("lesson", lesson["revision"], block["id"], PdfLocation(1, block["id"]), 0, block["visual_id"], 3)
        answer = ai.ask_detailed(focus, "How much higher is this one than the solid one?", "session", "turn")
        self.assertEqual(answer.status, "answered")
        self.assertIn("4 units higher", answer.answer)


class VisionCacheTests(unittest.TestCase):
    def test_same_crop_reuses_reading_without_another_model_call(self):
        """Live finding: a second model call returned different text."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        replies = iter(["first reading", "second reading", "third reading"])
        respond = lambda *a: {"lines": [{"text": next(replies), "box_2d": [0, 0, 100, 900]}]}
        models = FakeModels(respond)
        def adapter():
            return GeminiPdfVision("m", client=SimpleNamespace(models=models), cache_dir=tmp.name)
        first = adapter().extract(CROP, REQUEST)
        again = adapter()
        self.assertEqual(again.extract(CROP, REQUEST), first)
        self.assertEqual((again.cache_hits, len(again.calls), len(models.requests)), (1, 0, 1))
        other = CropRef(1, CROP.box, 2, 2, 6, bytes(12))
        self.assertEqual(adapter().extract(other, REQUEST)[0].text, "second reading")  # different pixels -> new call

    def test_failures_are_not_cached(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        state = {"n": 0}
        def respond(*a):
            state["n"] += 1
            return "not json" if state["n"] == 1 else {"lines": []}
        models = FakeModels(lambda *a: {})
        models.generate_content = lambda **k: SimpleNamespace(text=json.dumps(respond()) if state["n"] else "x", usage_metadata=None)
        adapter = GeminiPdfVision("m", client=SimpleNamespace(models=models), cache_dir=tmp.name)
        with self.assertRaises(OutputValidationError):
            adapter.extract(CROP, REQUEST)
        self.assertEqual(list(Path(tmp.name).glob("*.json")), [])


class RoutingTests(unittest.TestCase):
    def test_native_pages_send_figures_to_vision_only(self):
        store = SQLiteGraphStore()
        self.addCleanup(store.close)
        ocr = Mock()
        ocr.extract.return_value = ()
        model = vision(lambda *a: {"description": "Two parabolas.", "labels": [], "axes": [], "series": [],
                                   "series_units": [], "arrows": [], "cells": []})
        LivePdfAnalysis(store, ocr=ocr, vision=model, provider_version="v").analyze_pdf(SAMPLE.read_bytes(), REQUEST, lambda s: None)
        self.assertEqual(ocr.extract.call_count, 0)  # the worksheet has a text layer; its figure goes to vision
        self.assertEqual(sum(c.kind == "figure" for c in model.calls), 1)


class VisualTypeTests(unittest.TestCase):
    """Live findings on the owner's maths worksheet and photosynthesis worksheet."""

    def test_curves_make_a_figure_even_when_layout_guessed_table(self):
        from dataclasses import replace
        from unittest.mock import patch
        import pipeline.live.pdf as pdf
        original = pdf.detect_regions
        def grid_as_table(spans, meta):
            return tuple(replace(r, kind="table") if r.kind == "figure" else r for r in original(spans, meta))
        store = SQLiteGraphStore()
        self.addCleanup(store.close)
        model = vision(lambda *a: {"description": "Two parabolas.", "labels": ["f", "g"], "axes": [],
                                   "series": [{"label": "f", "style": "solid"}, {"label": "g", "style": "dashed"}],
                                   "series_units": [], "arrows": [], "cells": []})
        with patch.object(pdf, "detect_regions", grid_as_table):
            lesson = LivePdfAnalysis(store, vision=model, provider_version="v").analyze_pdf(SAMPLE.read_bytes(), REQUEST, lambda s: None)
        visuals = [b for p in lesson.pages for b in p.blocks if b.visual_id]
        self.assertTrue(visuals)
        self.assertTrue(all(b.kind == "figure" for b in visuals))

    def test_contained_duplicate_table_is_kept_once(self):
        from pipeline.live.pdf import FigureCandidate, Region, TableCell, _Block, _drop_contained_duplicate_tables
        cells = (TableCell(0, 0, (0.1, 0.5, 0.5, 0.6), "T (s)", column_header=True), TableCell(1, 0, (0.1, 0.6, 0.5, 0.7), "2"))
        outer = _Block(1, "p1_b1", Region("table", (0.0, 0.0, 1.0, 1.0)), FigureCandidate("Diagram and table.", cells=cells), True)
        inner = _Block(1, "p1_b2", Region("table", (0.1, 0.5, 0.9, 0.8)), FigureCandidate("Table.", cells=cells), True)
        other = _Block(1, "p1_b3", Region("table", (0.0, 0.0, 0.05, 0.05)), FigureCandidate("Other.", cells=cells[:1]), True)
        out, kept, untouched = _drop_contained_duplicate_tables((outer, inner, other))
        self.assertEqual((out.region.kind, out.figure.cells, out.figure.description), ("figure", (), "Diagram and table."))
        self.assertEqual(kept.figure.cells, cells)
        self.assertEqual(untouched.figure.cells, cells[:1])

    def test_header_unit_not_repeated(self):
        from pipeline.live.pdf import FigureCandidate, Region, TableCell, describe_block
        cells = (TableCell(0, 0, (0, 0, 1, 1), "Time (s)", unit="s", column_header=True),
                 TableCell(0, 1, (0, 0, 1, 1), "Height", unit="m", column_header=True))
        text = describe_block(Region("table", (0, 0, 1, 1)), FigureCandidate("A table.", cells=cells), True)
        self.assertIn("Time (s); Height (m)", text)
        self.assertNotIn("(s) (s)", text)


if __name__ == "__main__":
    unittest.main()
