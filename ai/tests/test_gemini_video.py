"""Provider-independent tests for Phase 6 video adapters and automatically validated video publication.

Fake Gemini and fake YouTube metadata are used: these verify parsing, timing conversion, caching, evidence filtering
and past-only answers, NOT real video understanding (see scripts/live_video.py for live runs).
"""

import json
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from pipeline import Pipeline
from pipeline.adapters.gemini_video import GeminiVideoObserver, timestamp_ms
from pipeline.adapters.youtube_metadata import YouTubeDataMetadata, iso_duration_ms, metadata_from_item
from pipeline.config import PipelineConfig
from pipeline.contracts import Focus, RequestContext, VideoLocation
from pipeline.errors import ConfigurationError, OutputValidationError
from pipeline.graph.access import LiveGraphAccess
from pipeline.graph.store import SQLiteGraphStore
from pipeline.live.video_graph import LiveVideoAnalyzer
from pipeline.live.video_records import VideoMetadata, VideoPolicy, VideoRef, Window
from pipeline.ports import LivePorts, SourceRequest
from pipeline.reasoning.engine import ReasoningEngine

VID = "abcDEF12345"
CONFIG = PipelineConfig(mode="live")
CTX = RequestContext("owner", "session", ("video",), "en", "request")
REQUEST = SourceRequest("video", CTX, CONFIG)
META = VideoMetadata(VID, 300_000, "etag-1", True, True, True, True)


class FakeMetadata:
    def resolve(self, video_id):
        return META


class FakeModels:
    def __init__(self, respond):
        self.respond = respond
        self.requests = []

    def generate_content(self, *, model, contents, config):
        self.requests.append(contents)
        return SimpleNamespace(text=json.dumps(self.respond(contents)), usage_metadata=None)


def offsets(contents):
    part = contents[0]
    meta = part.video_metadata if hasattr(part, "video_metadata") else part["video_metadata"]
    start = meta.start_offset if hasattr(meta, "start_offset") else meta["start_offset"]
    return int(float(str(start).rstrip("s")) * 1000)


def drawing_video(contents):
    """A graph whose axes appear first and whose curve is drawn later; timestamps are full-video MM:SS."""
    if offsets(contents) > 0:
        return {"observations": []}
    return {"observations": [
        {"start": "00:10", "end": "00:40", "track_id": "graph", "state_id": "axes", "visible": ["axes labelled x and y"],
         "spoken": ["we start with empty axes"], "uncertain": False, "relevance": "relevant"},
        {"start": "00:50", "end": "01:30", "track_id": "graph", "state_id": "curve", "visible": ["parabola y = x^2 - 4 drawn"],
         "spoken": ["now we draw the curve"], "uncertain": False, "relevance": "relevant"},
        {"start": "09:00", "end": "09:30", "track_id": "x", "state_id": "y", "visible": ["outside the clip"],
         "spoken": [], "uncertain": False, "relevance": "relevant"}]}


class ParsingTests(unittest.TestCase):
    def test_timestamps_and_durations(self):
        self.assertEqual(timestamp_ms("01:05"), 65_000)
        self.assertEqual(timestamp_ms("1:02:03"), 3_723_000)
        self.assertEqual(timestamp_ms("12.5s"), 12_500)
        self.assertEqual(iso_duration_ms("PT1H2M3S"), 3_723_000)
        self.assertEqual(iso_duration_ms("PT45S"), 45_000)
        for bad in ("soon", ""):
            with self.assertRaises(OutputValidationError):
                timestamp_ms(bad)
        with self.assertRaises(OutputValidationError):
            iso_duration_ms("P")

    def test_metadata_permission_rules(self):
        base = {"id": VID, "etag": "e", "contentDetails": {"duration": "PT5M"},
                "status": {"uploadStatus": "processed", "privacyStatus": "public", "embeddable": True}}
        ok = metadata_from_item(VID, base)
        self.assertEqual((ok.duration_ms, ok.available, ok.public, ok.permitted), (300_000, True, True, True))
        self.assertFalse(metadata_from_item(VID, {**base, "status": {**base["status"], "privacyStatus": "unlisted"}}).public)
        self.assertFalse(metadata_from_item(VID, {**base, "status": {**base["status"], "embeddable": False}}).permitted)
        aged = {**base, "contentDetails": {"duration": "PT5M", "contentRating": {"ytRating": "ytAgeRestricted"}}}
        self.assertFalse(metadata_from_item(VID, aged).permitted)
        self.assertFalse(metadata_from_item(VID, None).available)
        fetched = []
        resolver = YouTubeDataMetadata(api_key="k", fetch=lambda url: fetched.append(url) or {"items": [base]})
        self.assertEqual(resolver.resolve(VID).duration_ms, 300_000)
        self.assertIn("part=contentDetails%2Cstatus", fetched[0])
        with self.assertRaises(ConfigurationError):
            resolver.resolve("not-an-id")


class ObserverTests(unittest.TestCase):
    def test_full_video_timestamps_become_clip_relative_and_outside_items_are_dropped(self):
        def respond(contents):
            return {"observations": [
                {"start": "02:10", "end": "02:30", "track_id": "eq 1!", "state_id": "s", "visible": ["y = 2x"], "spoken": [],
                 "uncertain": False, "relevance": "relevant"},
                {"start": "01:59", "end": "02:05", "track_id": "t", "state_id": "s", "visible": ["edge"], "spoken": [],
                 "uncertain": True, "relevance": "relevant"},
                {"start": "05:00", "end": "05:10", "track_id": "t", "state_id": "s", "visible": ["far"], "spoken": [],
                 "uncertain": False, "relevance": "relevant"},
                {"start": "02:40", "end": "02:41", "track_id": "t", "state_id": "s", "visible": [], "spoken": [],
                 "uncertain": False, "relevance": "relevant"}]}
        observer = GeminiVideoObserver("m", FakeMetadata(), client=SimpleNamespace(models=FakeModels(respond)))
        result = observer.observe_window(VideoRef(META), Window(120_000, 240_000), REQUEST)
        self.assertEqual([(o.start_ms, o.end_ms, o.track_id) for o in result], [(10_000, 30_000, "eq_1"), (0, 5_000, "t")])
        self.assertEqual(observer.calls[0].dropped, 2)
        part = observer._client.models.requests[0][0]
        uri = part.file_data.file_uri if hasattr(part, "file_data") else part["file_data"]["file_uri"]
        self.assertEqual(uri, "https://www.youtube.com/watch?v=" + VID)

    def test_cache_and_configuration(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        models = FakeModels(drawing_video)
        first = GeminiVideoObserver("m", FakeMetadata(), client=SimpleNamespace(models=models), cache_dir=tmp.name)
        a = first.observe_window(VideoRef(META), Window(0, 125_000), REQUEST)
        second = GeminiVideoObserver("m", FakeMetadata(), client=SimpleNamespace(models=models), cache_dir=tmp.name)
        self.assertEqual(second.observe_window(VideoRef(META), Window(0, 125_000), REQUEST), a)
        self.assertEqual((len(models.requests), second.calls[0].cached), (1, True))
        with self.assertRaises(ConfigurationError):
            GeminiVideoObserver("", FakeMetadata(), client=SimpleNamespace(models=models))
        with self.assertRaises(ConfigurationError):
            GeminiVideoObserver("m", object(), client=SimpleNamespace(models=models))


class ReviewedVideoTests(unittest.TestCase):
    def test_automatic_publication_and_past_only_answers(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = SQLiteGraphStore()
        self.addCleanup(store.close)
        observer = GeminiVideoObserver("m", FakeMetadata(), client=SimpleNamespace(models=FakeModels(drawing_video)),
                                       cache_dir=tmp.name + "/cache")
        policy = VideoPolicy(window_ms=120_000, overlap_ms=5_000, max_windows=8, max_analysis_ms=720_000)

        class Describe:
            def parse_intent(self, *args):
                return ({"operation": "DESCRIBE", "mentions": [], "missing_slots": [], "spans": []},)

        def run():
            analyzer = LiveVideoAnalyzer(store, observer, model_version=observer.version, policy=policy)
            access = LiveGraphAccess(store)
            ai = Pipeline.live(CONFIG, CTX, LivePorts(Mock(), analyzer, reasoning=ReasoningEngine(store, Describe(), CONFIG),
                                                      retrieval=access, evidence=access))
            return ai, ai.youtube("https://www.youtube.com/watch?v=" + VID, lesson_id="video")

        ai, lesson = run()
        windows_called = len(observer._client.models.requests)

        ai, lesson = run()
        self.assertEqual(len(observer._client.models.requests), windows_called)  # served from the cache
        moments = sorted(lesson["moments"], key=lambda m: m["observed_ms"])
        self.assertEqual([m["observed_ms"] for m in moments], [40_000, 90_000])
        early = moments[0]
        focus = Focus("video", lesson["revision"], early["id"], VideoLocation(early["observed_ms"]), 0, early.get("visual_id"), None)
        answer = ai.ask_detailed(focus, "Describe this", "session", "turn")
        self.assertEqual(answer.status, "answered")
        self.assertIn("axes", answer.answer)
        self.assertNotIn("parabola", answer.answer)  # a later drawing never leaks into an earlier moment
        cited = ai.get_evidence("video", lesson["revision"], tuple(c.evidence_id for c in answer.citations))
        self.assertTrue(all(item.location.end_ms <= early["observed_ms"] for item in cited))


if __name__ == "__main__":
    unittest.main()
