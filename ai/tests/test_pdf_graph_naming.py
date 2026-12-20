"""Graph naming and resolution rules found by live questions on the owner's PDFs (Phase 5).

Canned, validated vision readings on a synthetic image PDF; fixed intent candidates; real resolver and reasoning.
"""

import unittest
from unittest.mock import Mock

from pipeline import Pipeline
from pipeline.config import PipelineConfig
from pipeline.contracts import Focus, PdfLocation, RequestContext
from pipeline.graph.access import LiveGraphAccess
from pipeline.graph.store import SQLiteGraphStore
from pipeline.live.pdf import FigureCandidate, LivePdfAnalysis, TableCell
from pipeline.ports import LivePorts
from pipeline.reasoning.engine import ReasoningEngine
from test_live_pdf import image_pdf

CONFIG = PipelineConfig(mode="live")
CTX = RequestContext("owner", "session", ("lesson",), "en", "request")


class Reading:
    def __init__(self, candidate):
        self.candidate = candidate

    def inspect(self, crop, caption, nearby, request):
        return self.candidate


class FixedIntent:
    def __init__(self):
        self.next = None

    def parse_intent(self, text, glossary, memory, context, config):
        return (self.next,)


def box(r, c):
    return (c / 3, r / 6, (c + 1) / 3, (r + 1) / 6)


TABLE = FigureCandidate("A table of motion.", cells=tuple(
    [TableCell(0, c, box(0, c), t, unit=u, column_header=True) for c, (t, u) in enumerate((("Time (s)", "s"), ("Height (m)", "m"), ("Distance (m)", "m")))]
    + [TableCell(r, c, box(r, c), v) for r, row in enumerate((("0", "8", "0"), ("1", "9", "2"), ("2", "8", "4"), ("3", "5", "")), 1)
       for c, v in enumerate(row)]))
FLOW = FigureCandidate("A flowchart.", labels=("Xylem\nCarries water", "Chloroplasts\nMakes glucose", "Oxygen\nLeaves the leaf", "Glucose\nUsed or stored"),
                       arrows=(("Xylem\nCarries water", "Chloroplasts\nMakes glucose"), ("Chloroplasts\nMakes glucose", "Oxygen\nLeaves the leaf"),
                               ("Chloroplasts\nMakes glucose", "Glucose\nUsed or stored")))


class GraphNamingTests(unittest.TestCase):
    def ask(self, candidate, reading, question, candidate_dict):
        store = SQLiteGraphStore()
        self.addCleanup(store.close)
        intent = FixedIntent()
        access = LiveGraphAccess(store)
        ai = Pipeline.live(CONFIG, CTX, LivePorts(LivePdfAnalysis(store, vision=Reading(reading),
                                                                  provider_version="v"),
                                                  Mock(), reasoning=ReasoningEngine(store, intent, CONFIG),
                                                  retrieval=access, evidence=access))
        lesson = ai.pdf(image_pdf(), lesson_id="lesson")
        block = next(b for b in lesson["pages"][0]["blocks"] if b.get("visual_id"))
        intent.next = candidate_dict
        focus = Focus("lesson", lesson["revision"], block["id"], PdfLocation(1, block["id"]), 0, block["visual_id"], None)
        return ai.ask_detailed(focus, question, "session", "turn")

    def test_row_key_and_bare_column_header_in_either_order(self):
        for mentions in (["2 seconds", "the height"], ["the height", "2 seconds"]):
            answer = self.ask(None, TABLE, "What is the height at 2 seconds?",
                              {"operation": "TABLE_LOOKUP", "mentions": mentions, "missing_slots": [], "spans": mentions})
            self.assertEqual(answer.status, "answered", mentions)
            self.assertIn("8", answer.answer)

    def test_only_the_reading_that_binds_is_used(self):
        """Live finding: 'the height at 2 seconds' was read both as a table lookup and as a function value."""
        store = SQLiteGraphStore()
        self.addCleanup(store.close)

        class TwoReadings:
            def parse_intent(self, *args):
                return ({"operation": "TABLE_LOOKUP", "mentions": ["2 seconds", "the height"], "missing_slots": [], "spans": []},
                        {"operation": "VALUE_AT", "mentions": ["the height"], "x": "2", "missing_slots": [], "spans": []})

        access = LiveGraphAccess(store)
        ai = Pipeline.live(CONFIG, CTX, LivePorts(LivePdfAnalysis(store, vision=Reading(TABLE),
                                                                  provider_version="v"),
                                                  Mock(), reasoning=ReasoningEngine(store, TwoReadings(), CONFIG),
                                                  retrieval=access, evidence=access))
        lesson = ai.pdf(image_pdf(), lesson_id="lesson")
        block = next(b for b in lesson["pages"][0]["blocks"] if b.get("visual_id"))
        focus = Focus("lesson", lesson["revision"], block["id"], PdfLocation(1, block["id"]), 0, block["visual_id"], None)
        answer = ai.ask_detailed(focus, "What is the height at 2 seconds?", "session", "turn")
        self.assertEqual(answer.status, "answered")
        self.assertIn("Height for Time 2 s is 8 m", answer.answer)

    def test_blank_cell_is_not_reported_as_a_number(self):
        answer = self.ask(None, TABLE, "What is the distance at 3 seconds?",
                          {"operation": "TABLE_LOOKUP", "mentions": ["3 seconds", "the distance"], "missing_slots": [], "spans": []})
        self.assertFalse(answer.status == "answered" and "0" in (answer.answer or "").split(" at ")[0].replace("Distance", ""))
        if answer.status == "answered":
            self.assertIn("blank", answer.answer.casefold())

    def test_flowchart_box_title_follows_arrows_not_plain_text(self):
        answer = self.ask(None, FLOW, "What comes after the chloroplasts?",
                          {"operation": "FOLLOW_EDGE", "mentions": ["the chloroplasts"], "predicate": "FLOWS_TO",
                           "direction": "outgoing", "missing_slots": [], "spans": ["the chloroplasts"]})
        self.assertEqual(answer.status, "answered")
        self.assertIn("Oxygen", answer.answer)
        self.assertIn("Glucose", answer.answer)

    def test_large_table_last_row_bracket_units_and_marked_values(self):
        """Live findings: last rows were cut by the retrieval budget, '(m)' units were unused, '0*' was text."""
        header = [TableCell(0, c, (c / 3, 0, (c + 1) / 3, 0.05), t, column_header=True)
                  for c, t in enumerate(("Time (s)", "Height (m)", "Distance (m)"))]
        body = [TableCell(r, c, (c / 3, r / 20, (c + 1) / 3, (r + 1) / 20), v)
                for r in range(1, 16) for c, v in enumerate((str(r - 1), str(100 - r) if r < 15 else "0*", str(r)))]
        big = FigureCandidate("A long table.", cells=tuple(header + body))
        answer = self.ask(None, big, "What is the height at 14 seconds?",
                          {"operation": "TABLE_LOOKUP", "mentions": ["14 seconds", "the height"], "missing_slots": [], "spans": []})
        self.assertEqual(answer.status, "answered")
        self.assertIn("Height for Time 14 s is 0 m", answer.answer)
        self.assertIn("matching footnote not found", answer.answer)  # the marker is never silently dropped
        answer = self.ask(None, big, "What is the distance at 13 seconds?",
                          {"operation": "TABLE_LOOKUP", "mentions": ["13 seconds", "the distance"], "missing_slots": [], "spans": []})
        self.assertIn("Distance for Time 13 s is 14 m", answer.answer)

    def test_incoming_flow_wording(self):
        answer = self.ask(None, FLOW, "What leads to the chloroplasts?",
                          {"operation": "FOLLOW_EDGE", "mentions": ["the chloroplasts"], "predicate": "FLOWS_TO",
                           "direction": "incoming", "missing_slots": [], "spans": []})
        self.assertEqual(answer.answer, "Xylem leads to Chloroplasts.")

class PlainNumberEquationTests(unittest.TestCase):
    """Owner decision: an equation printed with no unit anywhere is a plain number; conflicting units are refused."""

    def ask(self, reading, question, candidate):
        from pathlib import Path
        sample = Path(__file__).resolve().parents[1] / "examples" / "curves.pdf"
        store = SQLiteGraphStore()
        self.addCleanup(store.close)
        intent = FixedIntent()
        access = LiveGraphAccess(store)
        ai = Pipeline.live(CONFIG, CTX, LivePorts(LivePdfAnalysis(store, vision=Reading(reading),
                                                                  provider_version="v"),
                                                  Mock(), reasoning=ReasoningEngine(store, intent, CONFIG),
                                                  retrieval=access, evidence=access))
        lesson = ai.pdf(sample, lesson_id="lesson")
        block = next(b for b in lesson["pages"][0]["blocks"] if "g: dashed" in (b.get("description") or ""))
        intent.next = candidate
        focus = Focus("lesson", lesson["revision"], block["id"], PdfLocation(1, block["id"]), 0, block["visual_id"], 3)
        return ai.ask_detailed(focus, question, "session", "turn")

    def test_no_printed_unit_is_a_plain_number(self):
        reading = FigureCandidate("Two parabolas.", labels=("f", "g"), series=(("f", "solid"), ("g", "dashed")))
        answer = self.ask(reading, "What is this one at 3?", {"operation": "VALUE_AT", "mentions": ["this one"], "x": "3",
                                                              "missing_slots": [], "spans": ["this one"]})
        self.assertEqual(answer.status, "answered")
        self.assertIn("2 units", answer.answer)  # g(3) = 5(3 - 2)^2 - 3

    def test_conflicting_units_are_refused(self):
        reading = FigureCandidate("Two parabolas.", labels=("f", "g"), series=(("f", "solid"), ("g", "dashed")),
                                  series_units=(("f", "m"), ("g", "s")))
        answer = self.ask(reading, "How much higher is this one than the solid one?",
                          {"operation": "COMPARE_AT", "mentions": ["this one", "the solid one"], "missing_slots": [],
                           "spans": ["this one", "the solid one"]})
        self.assertNotEqual(answer.status, "answered")


if __name__ == "__main__":
    unittest.main()
