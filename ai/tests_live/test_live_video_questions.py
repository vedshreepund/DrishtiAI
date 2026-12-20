"""REAL-INFERENCE Phase 6 end-to-end test: Gemini-interpreted questions at moments of automatically validated videos.

Skipped unless DRISHTIAI_LIVE=1. Needs review_data/ from scripts/live_video.py (graph with validated videos) and
docs/evidence/phase6_<id>.json files naming them. Only intent calls are billed.

Checks that need no answer key (structural, applied to every published moment):
  - the answer is grounded (status answered) and every citation ends at or before the moment;
  - no answer line is a validated fact that first appears after the moment (no future leakage), and for
    "what is shown" every answer line is a fact already shown or said by that moment;
  - "what changed" at a state that replaced an earlier state is answered from the past states only.
Output: docs/evidence/phase6_live_questions.json (or DRISHTIAI_EVIDENCE_OUT).
"""

import glob
import json
import os
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pipeline.adapters.credentials import read_env_file  # noqa: E402
from pipeline.adapters.gemini_intent import GeminiIntentProvider  # noqa: E402
from pipeline.config import PipelineConfig  # noqa: E402
from pipeline.contracts import Focus, RequestContext, VideoLocation  # noqa: E402
from pipeline.graph.store import SQLiteGraphStore  # noqa: E402
from pipeline.reasoning.engine import ReasoningEngine  # noqa: E402

_ENV = {**read_env_file(), **os.environ}
LIVE = _ENV.get("DRISHTIAI_LIVE") == "1"
MAX_MOMENTS = 8


@unittest.skipUnless(LIVE, "Set DRISHTIAI_LIVE=1 to run real-model video question tests.")
class LiveVideoQuestionTests(unittest.TestCase):
    def test_questions_at_reviewed_moments(self):
        config = PipelineConfig(mode="live", intent_model=_ENV.get("DRISHTIAI_INTENT_MODEL") or None)
        intent = GeminiIntentProvider.from_config(config, max_calls=200)
        store = SQLiteGraphStore(ROOT / "review_data" / "graph.sqlite")
        self.addCleanup(store.close)
        engine = ReasoningEngine(store, intent, config)
        videos = [json.loads(Path(p).read_text(encoding="utf-8")) for p in sorted(glob.glob(str(ROOT / "docs/evidence/phase6_*.json")))
                  if "questions" not in p]
        records, failures = [], []
        for video in videos:
            lid = video["lesson_id"]
            ctx = RequestContext("owner", "video-q", (lid,), "en", "video-q")
            snapshot = store.snapshot(ctx, store.active_ref(ctx, lid))
            lesson = snapshot.manifest.lesson
            accepted = [e for e in snapshot.evidence if e.review_state == "accepted"]
            replaced = {e.subject_id for e in snapshot.edges if e.predicate == "SUPERSEDES" and e.status == "accepted"}
            states = {n.item_id: n.id for n in snapshot.nodes if n.item_id}
            for index, moment in enumerate(sorted(lesson.moments, key=lambda m: m.observed_ms)[:MAX_MOMENTS]):
                questions = ["What is shown at this point?"]
                if states.get(moment.id) in replaced:
                    questions.append("What changed here?")
                for question in questions:
                    session = f"v{len(records)}"
                    qctx = RequestContext("owner", session, (lid,), "en", f"q-{session}")
                    focus = Focus(lid, lesson.revision, moment.id, VideoLocation(moment.observed_ms), 0, moment.visual_id, None)
                    started = time.monotonic()
                    answer = engine.ask_detailed(focus, question, session, f"t{len(records)}", qctx)
                    cited = {e.id: e for e in snapshot.evidence}
                    late_citations = [c.evidence_id for c in answer.citations
                                      if c.evidence_id in cited and (cited[c.evidence_id].location.end_ms or 0) > moment.observed_ms]
                    # Answers are built from whole validated facts, one per line. Compare whole lines: a substring check
                    # gave false positives in run 1 (a later fact "50" matched inside a present fact "500 DAYS AFTER").
                    present = {e.raw_text for e in accepted if e.location.time_ms <= moment.observed_ms}
                    future_only = {e.raw_text for e in accepted if e.location.time_ms > moment.observed_ms} - present
                    lines = set((answer.answer or "").split("\n"))
                    leaked = sorted(lines & future_only)
                    unsupported = sorted(lines - present) if question.startswith("What is shown") else []
                    ok = answer.status == "answered" and not late_citations and not leaked and not unsupported
                    records.append({"video": video["video_id"], "moment_ms": moment.observed_ms, "question": question,
                                    "status": answer.status, "answer": answer.answer, "clarification": answer.clarification,
                                    "late_citations": late_citations, "leaked_future_facts": leaked,
                                    "lines_not_present_by_moment": unsupported,
                                    "model_candidates": list(intent.last_candidates), "intent_error": intent.last_error,
                                    "turn_ms": int((time.monotonic() - started) * 1000), "pass": ok})
                    if not ok:
                        failures.append(f"{video['video_id']}@{moment.observed_ms}: {question}")
        self.assertTrue(records, "No validated video moments found; run scripts/live_video.py first.")
        out = Path(_ENV.get("DRISHTIAI_EVIDENCE_OUT") or ROOT / "docs" / "evidence" / "phase6_live_questions.json")
        out.write_text(json.dumps({"intent_model": intent.model, "passed": len(records) - len(failures), "total": len(records),
                                   "cases": records}, indent=2, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(failures, [], f"Live video question failures recorded in {out}")


if __name__ == "__main__":
    unittest.main()
