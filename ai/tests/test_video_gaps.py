"""Provider-independent tests for estimated-gap narration (Gemini gap finder + validation + GapCue scheduling).

A fake Gemini client is used: these check parsing, window clipping, merging, evidence filtering, scheduling margins,
manifest round trip and that existing behaviour is unchanged without a gap finder. They do NOT measure how
accurate Gemini's pause timings are (see scripts/probe_pause.py and docs/evidence/probe_pause_*.json).
"""

import json
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from pipeline import Pipeline
from pipeline.adapters.gemini_pauses import GeminiGapFinder
from pipeline.adapters.gemini_video import GeminiVideoObserver
from pipeline.contracts import GapCue, Lesson
from pipeline.errors import ConfigurationError, InputValidationError
from pipeline.graph.access import LiveGraphAccess
from pipeline.graph.store import SQLiteGraphStore
from pipeline.live.video import merge_window_gaps, schedule_gap
from pipeline.live.video_graph import LiveVideoAnalyzer
from pipeline.live.video_records import EstimatedGap, GapPolicy, VideoPolicy, VideoRef, Window
from tests.test_gemini_video import CONFIG, CTX, META, REQUEST, VID, FakeMetadata, FakeModels, drawing_video, offsets

TREE = ("Animations insert 3 as left child of 4, 8 as left child of 11, 13 as right child of 11, "
        "14 as right child of 13, and 1 as left child of 3.")


def gap_video(contents):
    """Full-video MM:SS.s times; one real pause, one too short, one outside the first window."""
    if offsets(contents) > 0:
        return {"speech": [], "gaps": [
            {"start": "02:07.0", "end": "02:31.8", "audio": "music", "on_screen": TREE}]}  # duplicate from the overlap
    return {"speech": [{"start": "00:00.0", "end": "00:20.0"}], "gaps": [
        {"start": "00:20.0", "end": "00:21.0", "audio": "silence", "on_screen": "too short"},
        {"start": "00:45.5", "end": "00:52.5", "audio": "silence", "on_screen": "The axes are labelled x and y."},
        {"start": "09:00.0", "end": "09:10.0", "audio": "music", "on_screen": "outside"}]}


class GapFinderTests(unittest.TestCase):
    def test_parsing_clipping_and_cache(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        models = FakeModels(gap_video)
        finder = GeminiGapFinder("m", client=SimpleNamespace(models=models), cache_dir=tmp.name)
        ref = VideoRef(META)
        gaps = finder.estimated_gaps(ref, Window(0, 120_000), REQUEST)
        self.assertEqual([(g.start_ms, g.end_ms) for g in gaps], [(45_500, 52_500)])  # short and outside dropped
        self.assertEqual(finder.calls[-1].dropped, 2)
        finder.estimated_gaps(ref, Window(0, 120_000), REQUEST)
        self.assertEqual(len(models.requests), 1)  # served from the cache
        self.assertTrue(finder.calls[-1].cached)
        with self.assertRaises(ConfigurationError):
            GeminiGapFinder("", client=SimpleNamespace(models=models))

    def test_merge_and_schedule(self):
        a, b = EstimatedGap(127_000, 151_800, "music", TREE), EstimatedGap(128_000, 150_000, "music", TREE)
        self.assertEqual(merge_window_gaps(((a,), (b,))), (a,))
        policy = GapPolicy()
        play_at, pause_at, speech, fits = schedule_gap(a, TREE, policy)
        self.assertEqual((play_at, pause_at), (128_000, 150_800))  # 1 s margin each side
        self.assertTrue(fits and speech < pause_at - play_at)
        tight = EstimatedGap(0, 4_000, "silence", TREE)
        self.assertFalse(schedule_gap(tight, TREE, policy)[3])  # too long to fit: player pauses at pause_at
        self.assertIsNone(schedule_gap(EstimatedGap(0, 2_000, "silence", "x"), "x", policy))  # below min_gap_ms

    def test_gap_cue_contract(self):
        with self.assertRaises(InputValidationError):
            GapCue("g", 0, 10_000, 1_000, 9_000, "text", 2_000, False, "music", ("e",))  # fit flag must match
        with self.assertRaises(InputValidationError):
            GapCue("g", 0, 10_000, 1_000, 9_000, "text", 2_000, True, "music", ("e",), timing_basis="verified")


class GapNarrationPublicationTests(unittest.TestCase):
    def test_reviewed_gap_narration_is_published_and_round_trips(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = SQLiteGraphStore()
        self.addCleanup(store.close)
        observer = GeminiVideoObserver("m", FakeMetadata(), client=SimpleNamespace(models=FakeModels(drawing_video)),
                                       cache_dir=tmp.name + "/cache")
        finder = GeminiGapFinder("m", client=SimpleNamespace(models=FakeModels(gap_video)), cache_dir=tmp.name + "/cache")
        policy = VideoPolicy(window_ms=120_000, overlap_ms=5_000, max_windows=8, max_analysis_ms=720_000)

        def run():
            analyzer = LiveVideoAnalyzer(store, observer, model_version=observer.version, policy=policy,
                                         gap_finder=finder, gap_version=finder.version)
            access = LiveGraphAccess(store)
            ai = Pipeline.live(CONFIG, CTX, LivePorts_(analyzer, access))
            return ai.youtube("https://www.youtube.com/watch?v=" + VID, lesson_id="video")

        lesson = run()
        cues = lesson["gap_cues"]
        self.assertEqual([(c["gap_start_ms"], c["play_at_ms"], c["pause_at_ms"]) for c in cues],
                         [(45_500, 46_500, 51_500), (127_000, 128_000, 150_800)])
        self.assertEqual(cues[1]["text"], TREE)
        self.assertEqual(cues[1]["timing_basis"], "estimate")
        self.assertIn("estimated_gap_narration", lesson["capabilities"])
        stored = store.snapshot(CTX, store.active_ref(CTX, "video")).manifest.lesson
        self.assertEqual(Lesson.from_record(json.loads(json.dumps(__import__("dataclasses").asdict(stored)))), stored)

    def test_gap_finder_requires_version(self):
        store = SQLiteGraphStore()
        self.addCleanup(store.close)
        finder = GeminiGapFinder("m", client=SimpleNamespace(models=FakeModels(gap_video)))
        observer = GeminiVideoObserver("m", FakeMetadata(), client=SimpleNamespace(models=FakeModels(drawing_video)))
        with self.assertRaises(ConfigurationError):
            LiveVideoAnalyzer(store, observer, model_version="v",
                              gap_finder=finder)


def LivePorts_(analyzer, access):
    from pipeline.ports import LivePorts
    return LivePorts(Mock(), analyzer, retrieval=access, evidence=access)


if __name__ == "__main__":
    unittest.main()
