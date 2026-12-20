"""Phase 7 on the owner's automatically validated graphs: no model calls (practice and grading are deterministic).

Checks every generated practice item's private key against hand calculation from the PDF text layer:
  p(x) = 0.5(x + 2)^2 - 4, q(x) = -1(x - 1)^2 + 9; Table 1 (time/height/distance); photosynthesis Table 1.
Run:  DRISHTIAI_CACHE_TESTS=1 python -m unittest tests_live.test_reviewed_learning -v
Writes docs/evidence/phase7_reviewed_learning.json (or DRISHTIAI_EVIDENCE_OUT).
"""

import json
import os
import re
import sys
import unittest
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests_live"))

import test_reviewed_graph_regression as regression  # noqa: E402  (module import keeps its TestCase out of this module)
from test_reviewed_graph_regression import BIOLOGY, MATHS, _ENV, select  # noqa: E402
from pipeline.contracts import Focus, PdfLocation, RequestContext, VideoLocation  # noqa: E402
from pipeline.learning.engine import LearningEngine  # noqa: E402

QUADRATICS = {"p(x)": (Fraction(1, 2), -2, -4), "q(x)": (-1, 1, 9)}
FOOTNOTED = {(MATHS, "4", "Height"), (BIOLOGY, "35", "Bright")}  # "0*" and "18*": qualified values are not practised
TABLE_TRUTH = {  # (pdf, header words) -> {row key: {column words: value or None}}
    MATHS: {"0": {"Height": "8", "Horizontal": "0"}, "1": {"Height": "9", "Horizontal": "2"}, "2": {"Height": "8", "Horizontal": "4"},
            "3": {"Height": "5", "Horizontal": None}, "4": {"Height": "0", "Horizontal": "8"}},
    BIOLOGY: {"10": {"Bright": "3", "Dim": "1"}, "15": {"Bright": "7", "Dim": "3"}, "20": {"Bright": "14", "Dim": "6"},
              "25": {"Bright": "22", "Dim": None}, "30": {"Bright": "26", "Dim": "10"}, "35": {"Bright": "18", "Dim": "8"}},
}


@unittest.skipUnless(_ENV.get("DRISHTIAI_CACHE_TESTS") == "1", "Set DRISHTIAI_CACHE_TESTS=1 with review_data/ present.")
class ReviewedLearning(regression.ReviewedGraphRegression):
    test_known_answers = None  # inherited regression tests run in their own module
    test_every_table_cell_matches_the_text_layer = None

    def setUp(self):
        super().setUp()
        self.learning = LearningEngine(self.store, self.config)
        self.records = []

    def focus(self, pdf, selector, cursor=None):
        lid, ref, lesson = self.lessons[pdf]
        page, block = select(lesson, selector)
        return lid, Focus(lid, ref.scope.revision, block.id, PdfLocation(page, block.id), 0, block.visual_id, cursor)

    def practice(self, pdf, selector, seed, cursor=None):
        lid, focus = self.focus(pdf, selector, cursor)
        ctx = RequestContext("owner", "learner", (lid,), "en", f"practice-{seed}")
        return ctx, self.learning.create_practice(focus, ctx, seed=seed)

    def test_curve_practice_keys_and_grading(self):
        for label in ("p(x)", "q(x)"):
            a, h, k = QUADRATICS[label]
            for seed in range(4):
                ctx, item = self.practice(MATHS, f"curve:{label}", seed, cursor=0)
                match = re.search(r"x = (-?[\d.]+)", item.prompt)
                self.assertIsNotNone(match, item.prompt)
                x = Fraction(match.group(1))
                truth = a * (x - h) ** 2 + k
                text = str(float(truth)) if truth.denominator != 1 else str(truth.numerator)
                right = self.learning.grade_attempt(item.item_id, item.version, text, ctx)
                equivalent = self.learning.grade_attempt(item.item_id, item.version, f"{truth.numerator}/{truth.denominator}", ctx)
                wrong = self.learning.grade_attempt(item.item_id, item.version, str(truth + 1), ctx)
                feedback = self.learning.explain_feedback(wrong.attempt_id, ctx)
                self.records.append({"focus": label, "prompt": item.prompt, "truth": str(truth), "graded": [right.status, equivalent.status, wrong.status],
                                     "feedback": feedback.explanation[:300]})
                self.assertEqual((right.status, equivalent.status, wrong.status), ("correct", "correct", "incorrect"), item.prompt)

    def test_table_practice_keys(self):
        """The learner chooses a cell (design: learner choice outranks inference); every body cell is tried."""
        for pdf, selector in ((MATHS, "table:Time"), (BIOLOGY, "table:Bright")):
            lid, focus = self.focus(pdf, selector)
            ctx = RequestContext("owner", "learner", (lid,), "en", f"table-{lid}")
            snapshot = self.store.snapshot(ctx, self.lessons[pdf][1])
            nodes = {n.id: n for n in snapshot.nodes}
            body = [n for n in snapshot.nodes if n.kind == "cell" and n.item_id == focus.item_id
                    and not json.loads(n.attributes_json or "{}").get("raw_text", "").startswith(("Time", "Temperature", "Height", "Horizontal", "Bright", "Dim"))]
            made = blanks = 0
            for cell in body:
                r, c = map(int, re.search(r"_cell_(\d+)_(\d+)$", cell.local_anchor).groups())
                if c == 0:
                    continue  # the key column itself
                row_key = next(n.name for n in snapshot.nodes if n.kind == "cell" and n.local_anchor.endswith(f"_cell_{r}_0") and n.item_id == focus.item_id)
                column = ("Height", "Horizontal") if pdf == MATHS else ("Bright", "Dim")
                truth = TABLE_TRUTH[pdf][row_key][column[c - 1]]
                if (pdf, row_key, column[c - 1]) in FOOTNOTED:
                    truth = None  # practice must refuse a footnote-qualified value, as for a blank cell
                try:
                    item = self.learning.create_practice(focus, ctx, learner_choice=cell.id)
                except Exception as exc:
                    self.records.append({"focus": selector, "cell": f"{row_key}/{column[c - 1]}", "truth": truth, "no_practice": f"{type(exc).__name__}: {exc}"})
                    self.assertIsNone(truth, f"Practice refused for a filled cell {row_key}/{column[c - 1]}: {exc}")
                    blanks += 1
                    continue
                self.assertIsNotNone(truth, f"A blank or footnoted cell became a practice question: {item.prompt}")
                self.assertNotIn("Row ", item.prompt)
                result = self.learning.grade_attempt(item.item_id, item.version, truth, ctx)
                wrong = self.learning.grade_attempt(item.item_id, item.version, str(int(truth) + 3), ctx)
                self.records.append({"focus": selector, "cell": f"{row_key}/{column[c - 1]}", "prompt": item.prompt, "truth": truth,
                                     "graded": [result.status, wrong.status]})
                self.assertEqual((result.status, wrong.status), ("correct", "incorrect"), item.prompt)
                made += 1
            self.assertEqual(blanks, 2, f"Expected one blank and one footnoted cell refused in {selector}")
            self.assertGreater(made, 0)

    def test_spoken_answer_and_private_key(self):
        for seed in range(12):  # find a practice item whose answer is a whole number a learner can say
            ctx, item = self.practice(MATHS, "curve:p(x)", seed, cursor=0)
            x = Fraction(re.search(r"x = (-?[\d.]+)", item.prompt).group(1))
            truth = Fraction(1, 2) * (x + 2) ** 2 - 4
            if truth.denominator == 1 and abs(truth) <= 12:
                break
        public = repr(item)
        self.assertNotIn("answer_key", public)  # the key stays private to the engine
        spoken = "negative " if truth < 0 else ""
        words = {0: "zero", 1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine",
                 10: "ten", 11: "eleven", 12: "twelve"}
        if truth.denominator == 1 and abs(truth) in words:
            result = self.learning.grade_attempt(item.item_id, item.version, spoken + words[abs(int(truth))], ctx)
            self.records.append({"focus": "spoken", "prompt": item.prompt, "said": spoken + words[abs(int(truth))], "graded": [result.status]})
            self.assertEqual(result.status, "correct")

    def tearDown(self):
        out = Path(_ENV.get("DRISHTIAI_EVIDENCE_OUT") or ROOT / "docs" / "evidence" / "phase7_reviewed_learning.json")
        existing = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {}
        existing[self._testMethodName] = self.records
        out.write_text(json.dumps(existing, indent=2, ensure_ascii=False, default=str), encoding="utf-8")



if __name__ == "__main__":
    unittest.main()
