"""REAL-INFERENCE Phase 5 end-to-end test: questions against the owner's automatically validated PDF graphs.

PDF (Gemini OCR/vision, automatically validated) -> published graph -> Gemini intent -> symbolic reasoning -> answer.
Skipped unless DRISHTIAI_LIVE=1. Needs review_data/ from scripts/live_pdf.py (graph, vision cache, decisions);
PDF analysis is served from the vision cache, so only intent calls are billed.

Ground truth comes from the PDFs' native text layers (not from model output) and hand calculation:
  maths worksheet: p(x) = 0.5(x + 2)^2 - 4 (solid), q(x) = -1(x - 1)^2 + 9 (dashed), r(x) = 1.25(x - 3)^2 - 7
    p(1)=0.5 q(1)=9 | p(-2)=-4 q(-2)=0 | min p = -4 at x=-2 | max q = 9 at x=1 | p(3)=8.5 | p(0)=-2 q(0)=8 | r(4)=-5.75
    Table 1: time 2 s -> height 8 m; time 3 s -> horizontal distance blank
  photosynthesis worksheet: Table 1 at 20 C bright 14; at 25 C dim blank ("no measurement recorded")
    Figure 1 text: chloroplasts make glucose and oxygen
Output: docs/evidence/phase5_live_questions.json
"""

import json
import os
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from pipeline import Pipeline  # noqa: E402
from pipeline.adapters.credentials import read_env_file  # noqa: E402
from pipeline.adapters.gemini_intent import GeminiIntentProvider  # noqa: E402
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
LIVE = _ENV.get("DRISHTIAI_LIVE") == "1"
REVIEW = ROOT / "review_data"
MATHS = ROOT / "test_pdfs" / "QUESTION PAPER_ I Pre-Board_XII_Physics__2026-27_QP.pdf"
BIOLOGY = ROOT / "test_pdfs" / "Photosynthesis_Worksheet.pdf"

# (pdf, focus selector, cursor x, session, question, expected, required substrings)
CASES = (
    (MATHS, "curve:p(x)", 0, "m1", "How much higher is the dashed curve than this one at x = 1?", "answered", ("8.5", "higher")),
    (MATHS, "curve:p(x)", 0, "m1", "and at negative two?", "answered", ("4", "higher")),
    (MATHS, "curve:p(x)", 0, "m2", "Where is the minimum of this curve?", "answered", ("-4", "-2")),
    (MATHS, "curve:p(x)", 0, "m3", "What is the maximum of q?", "answered", ("9", "1")),
    (MATHS, "curve:p(x)", 0, "m4", "What is p at x equals 3?", "answered", ("8.5",)),
    (MATHS, "curve:p(x)", 0, "m5", "Compare it with the other one", "answered", ("10", "lower")),
    (MATHS, "curve:p(x)", 0, "m6", "What is r at 4?", "answered", ("-5.75",)),
    (MATHS, "table:Time", None, "m7", "What is the height at 2 seconds?", "answered", ("8",)),
    (MATHS, "table:Time", None, "m8", "What is the horizontal distance at 3 seconds?", "not_numeric", ()),
    (MATHS, "text:tangent to q", None, "m9", "Why is the tangent to q not horizontal?", "answered", ("except when x = 1",)),
    (MATHS, "text:tangent to q", None, "m10", "Read this paragraph aloud", "answered", ("horizontal except when x = 1",)),
    (MATHS, "table:Time", None, "m11", "What is the height at 2 seconds in metres?", "answered", ("8 m",)),
    (BIOLOGY, "table:Bright", None, "b1", "What is the bright light rate at 20 degrees?", "answered", ("14",)),
    (BIOLOGY, "table:Bright", None, "b2", "What is the dim rate at 25 degrees?", "not_numeric", ()),
    (BIOLOGY, "figure:flowchart", None, "b3", "What comes after the chloroplasts?", "answered", ("Oxygen", "Glucose")),
    (BIOLOGY, "figure:flowchart", None, "b4", "Who wrote this worksheet?", "not_answered", ()),
)


def select(lesson: dict, selector: str) -> dict:
    kind, text = selector.split(":", 1)
    for page in lesson["pages"]:
        for block in page["blocks"]:
            description = block.get("description") or ""
            if kind == "curve" and block.get("visual_id") and f"Series {text}:" in description:
                return {**block, "page": page["page"]}
            if kind in ("table", "figure") and block.get("kind") == kind and text.casefold() in description.casefold():
                return {**block, "page": page["page"]}
            if kind == "text" and block.get("kind") == "text" and text in (block.get("text") or ""):
                return {**block, "page": page["page"]}
    raise AssertionError(f"No published block matches {selector}; was the visual extracted?")


@unittest.skipUnless(LIVE, "Set DRISHTIAI_LIVE=1 to run real-model PDF question tests.")
class LivePdfQuestionTests(unittest.TestCase):
    def test_questions_on_reviewed_pdfs(self):
        model = _ENV.get("DRISHTIAI_PDF_MODEL") or _ENV.get("DRISHTIAI_INTENT_MODEL")
        config = PipelineConfig(mode="live", pdf_model=model, intent_model=_ENV.get("DRISHTIAI_INTENT_MODEL") or None)
        vision = GeminiPdfVision(model or "", max_calls=20, cache_dir=REVIEW / "vision_cache")  # expect cache hits only
        intent = GeminiIntentProvider.from_config(config, max_calls=len(CASES) * 2 + 5)
        store = SQLiteGraphStore(REVIEW / "graph.sqlite")
        self.addCleanup(store.close)
        engine = ReasoningEngine(store, intent, config)
        lessons, records, failures = {}, [], []
        for pdf, selector, cursor, session, question, expected, needles in CASES:
            lid = lesson_id(pdf)
            if pdf not in lessons:
                build_ctx = RequestContext("owner", "pdf-questions", (lid,), "en", f"build-{lid}")
                adapter = LivePdfAnalysis(store, ocr=vision, vision=vision,
                                          provider_version=vision.version)
                access = LiveGraphAccess(store)
                lessons[pdf] = Pipeline.live(config, build_ctx, LivePorts(adapter, Mock(), retrieval=access,
                                                                          evidence=access)).pdf(pdf, lesson_id=lid)
            lesson = lessons[pdf]
            block = select(lesson, selector)
            focus = Focus(lid, lesson["revision"], block["id"], PdfLocation(block["page"], block["id"]), 0,
                          block.get("visual_id"), cursor)
            ctx = RequestContext("owner", session, (lid,), "en", f"q-{session}-{len(records)}")
            calls_before = len(intent.calls)
            started = time.monotonic()
            answer = engine.ask_detailed(focus, question, session, f"t{len(records)}", ctx)
            text = answer.answer or ""
            if expected == "answered":
                ok = answer.status == "answered" and all(n in text for n in needles)
            elif expected == "not_numeric":  # a blank cell must never be reported as a number such as 0
                # A blank cell must be reported as blank or as missing evidence - never as a number, never as a crash.
                ok = answer.status in ("insufficient", "clarify") or (
                    answer.status == "answered" and any(w in text.casefold() for w in ("blank", "missing", "no value", "not recorded")))
            else:
                ok = answer.status in ("insufficient", "clarify")
            records.append({"pdf": pdf.name, "focus": selector, "cursor_x": cursor, "question": question,
                            "expected": expected, "required": list(needles), "status": answer.status, "answer": answer.answer,
                            "clarification": answer.clarification, "citations": [c.evidence_id for c in answer.citations],
                            "model_candidates": list(intent.last_candidates) if len(intent.calls) > calls_before else None,
                            "intent_error": getattr(intent, "last_error", None),
                            "turn_ms": int((time.monotonic() - started) * 1000), "pass": ok})
            if not ok:
                failures.append(question)
        # Local smoke runs set DRISHTIAI_EVIDENCE_OUT so they never overwrite real live evidence.
        out = Path(_ENV.get("DRISHTIAI_EVIDENCE_OUT") or ROOT / "docs" / "evidence" / "phase5_live_questions.json")
        out.write_text(json.dumps({"intent_model": intent.model, "vision_model": vision.model,
                                   "vision_calls": len(vision.calls), "vision_cache_hits": vision.cache_hits,
                                   "passed": len(CASES) - len(failures), "total": len(CASES), "cases": records},
                                  indent=2, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(failures, [], f"Live PDF question failures recorded in {out}")


if __name__ == "__main__":
    unittest.main()
