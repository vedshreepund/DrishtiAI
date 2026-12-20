import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

from pipeline import Pipeline
from pipeline.config import PipelineConfig
from pipeline.contracts import Focus, RequestContext, VideoLocation
from pipeline.errors import OutputValidationError
from pipeline.graph.access import LiveGraphAccess
from pipeline.graph.schema import GraphRef, RevisionScope
from pipeline.graph.store import SQLiteGraphStore
from pipeline.live.video_graph import LiveVideoAnalyzer
from pipeline.live.video_records import VideoPolicy, WindowObservation
from pipeline.ports import LivePorts, SourceRequest
from pipeline.reasoning.engine import ReasoningEngine
from pipeline.reasoning.intent import RuleIntentProvider
from test_live_video_units import ID, URL, Provider, Verifier


class VideoIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.ctx = RequestContext("owner", "session", ("video",), "en", "request")
        self.config = PipelineConfig(mode="live")
        self.request = SourceRequest("video", self.ctx, self.config)
        self.store = SQLiteGraphStore()
        self.addCleanup(self.store.close)
        self.provider = Provider()

    def analyzer(self, store=None, **kwargs):
        return LiveVideoAnalyzer(store or self.store, self.provider, model_version="mock-model-1", **kwargs)

    def test_public_pipeline_timeline_graph_and_grounded_question(self):
        analyzer = self.analyzer()
        access = LiveGraphAccess(self.store)
        reasoner = ReasoningEngine(self.store, RuleIntentProvider(), self.config)
        stages = []
        ai = Pipeline.live(self.config, self.ctx, LivePorts(Mock(), analyzer, evidence=access, reasoning=reasoner, retrieval=access), stages.append)
        lesson = ai.youtube(URL, lesson_id="video")
        self.assertEqual(lesson["video_id"], ID)
        self.assertEqual(len(lesson["moments"]), 3)
        self.assertEqual(len(lesson["skipped"]), 1)
        self.assertEqual(lesson["coverage"], 1.0)
        self.assertEqual([item["observed_ms"] for item in lesson["moments"]], [2000, 5000, 9000])
        self.assertEqual([item["schedule"]["policy"] for item in lesson["moments"]], ["pause_video", "pause_video", "on_demand"])
        ref = GraphRef(RevisionScope("owner", "video", lesson["revision"]))
        snapshot = self.store.snapshot(self.ctx, ref)
        self.assertEqual(len(snapshot.evidence), 5)
        self.assertEqual(len([edge for edge in snapshot.edges if edge.predicate == "SUPERSEDES"]), 2)
        self.assertIn("publish_video", stages)
        first = lesson["moments"][0]
        focus = Focus("video", lesson["revision"], first["id"], VideoLocation(first["observed_ms"]), 1, first["visual_id"])
        answer = ai.ask_detailed(focus, "Read this", "session", "turn")
        self.assertEqual(answer.status, "answered")
        self.assertIn("blue arrow", answer.answer)
        self.assertNotIn("red arrow", answer.answer)
        self.assertTrue(all(link.location.end_ms <= 2000 for link in answer.citations))
        future = ai.ask_detailed(focus, "What comes next?", "session", "next-early")
        self.assertIn(future.status, ("insufficient", "clarify"))
        self.assertTrue(all(link.location.end_ms <= 2000 for link in future.citations))
        second = lesson["moments"][1]
        second_focus = Focus("video", lesson["revision"], second["id"], VideoLocation(second["observed_ms"]), 2, second["visual_id"])
        earlier = ai.ask_detailed(second_focus, "What was the previous state?", "session", "previous")
        self.assertEqual(earlier.status, "answered")
        self.assertIn("blue arrow", earlier.answer)
        self.assertEqual({link.location.end_ms for link in earlier.citations}, {2000, 5000})
        last = lesson["moments"][2]
        last_focus = Focus("video", lesson["revision"], last["id"], VideoLocation(last["observed_ms"]), 2, last["visual_id"])
        last_answer = ai.ask_detailed(last_focus, "Read this", "session", "turn-2")
        self.assertEqual(last_answer.status, "answered")
        self.assertIn("diagram ends", last_answer.answer)
        cached = ai.youtube(URL, lesson_id="video")
        self.assertEqual(lesson, cached)
        self.assertEqual(len(self.provider.windows), 1)

    def test_silence_verifier(self):
        analyzer = self.analyzer(silence_verifier=Verifier(), timing_version="timing-v1",
                                 policy=VideoPolicy(words_per_minute=600, silence_margin_ms=100))
        lesson = analyzer.analyze_video(ID, self.request, lambda stage: None)
        self.assertEqual(lesson.moments[1].schedule_policy, "verified_silence")
        public = lesson.to_dict()["moments"][1]
        self.assertEqual(public["schedule"]["policy"], "verified_silence")
        self.assertEqual(public["decision"], "automatic")

    def test_spoken_only_and_uncertain_visual_remain_separate(self):
        self.provider.proposals = (WindowObservation(100, 1000, "speech", "first", (), ("An equation is introduced",)),
                                   WindowObservation(1200, 2000, "board", "second", ("An unreadable sign",), (), True),)
        analyzer = self.analyzer()
        lesson = analyzer.analyze_video(ID, self.request, lambda stage: None)
        self.assertEqual(len(lesson.moments), 1)
        self.assertIsNone(lesson.moments[0].visual_id)
        self.assertEqual(lesson.moments[0].schedule_policy, "on_demand")
        self.assertEqual(len(lesson.skipped), 2)
        self.assertIn("equation", lesson.moments[0].description)
        self.assertNotIn("unreadable", lesson.moments[0].description)
        snapshot = self.store.snapshot(self.ctx, GraphRef(RevisionScope("owner", "video", lesson.revision)))
        self.assertEqual({item.review_state for item in snapshot.evidence}, {"accepted", "disputed"})
        self.assertEqual(len(snapshot.chunks), 1)
        self.assertTrue(all(snapshot.evidence[0].source_revision == item.source_revision for item in snapshot.evidence))

    def test_failed_rebuild_keeps_active_and_retries(self):
        analyzer = self.analyzer()
        first = analyzer.analyze_video(ID, self.request, lambda stage: None)
        self.provider.metadata = replace(self.provider.metadata, source_version="source-v2")
        original = self.provider.proposals
        self.provider.proposals = (WindowObservation(29000, 31000, "board", "bad", ("Out of bounds",)),)
        with self.assertRaises(OutputValidationError):
            analyzer.analyze_video(ID, self.request, lambda stage: None)
        self.assertEqual(self.store.active_ref(self.ctx, "video").scope.revision, first.revision)
        self.provider.proposals = original
        second = analyzer.analyze_video(ID, self.request, lambda stage: None)
        self.assertNotEqual(second.revision, first.revision)
        self.assertEqual(self.store.active_ref(self.ctx, "video").scope.revision, second.revision)

    def test_partial_analysis_and_persistent_reuse(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "video.db"
            store = SQLiteGraphStore(path)
            try:
                analyzer = self.analyzer(store, policy=VideoPolicy(window_ms=10000, overlap_ms=1000, max_windows=1))
                lesson = analyzer.analyze_video(ID, self.request, lambda stage: None)
                self.assertAlmostEqual(lesson.coverage, 1 / 3)
                self.assertTrue(any("budgeted" in warning for warning in lesson.warnings))
            finally:
                store.close()
            reopened = SQLiteGraphStore(path)
            try:
                result = self.analyzer(reopened, policy=VideoPolicy(window_ms=10000, overlap_ms=1000, max_windows=1)).analyze_video(ID, self.request, lambda stage: None)
                self.assertEqual(result, lesson)
                self.assertEqual(len(self.provider.windows), 1)
            finally:
                reopened.close()
