import os
import json
import sqlite3
from contextlib import closing
from types import SimpleNamespace
from uuid import uuid4
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from fastapi.testclient import TestClient
from server import app, identity


class Lessons(unittest.TestCase):
    def setUp(self):
        mode = patch("live_bridge.MODE", "prepared")
        mode.start()
        self.addCleanup(mode.stop)
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, LESSON_DB=tmp.name + "/test.sqlite")
        env.start()
        self.addCleanup(env.stop)
        self.user = {"role":"learner", "userId":"student"}
        app.dependency_overrides[identity] = lambda: self.user
        self.addCleanup(app.dependency_overrides.clear)
        self.client = TestClient(app)

    def test_pdf(self):
        files = {"file": ("curves.pdf", Path("examples/curves.pdf").read_bytes(), "application/pdf")}
        upload = lambda: self.client.post("/lessons", files=files).json()["id"]
        with patch("server.wait", side_effect=[SimpleNamespace(done=set()), SimpleNamespace(done=True)]):
            streamed = self.client.post("/lessons?stream=true", files=files)
        self.assertTrue(streamed.content.startswith(b" "))
        self.assertEqual(streamed.headers["x-accel-buffering"], "no")
        key = streamed.json()["id"]
        self.assertEqual(self.client.post("/lessons?stream=true").json()["detail"], "Choose one PDF or one YouTube link.")
        self.assertEqual(key, upload())
        path = "/lessons/" + key
        self.assertEqual(self.client.get(path).json()["status"], "ready")
        self.assertEqual(self.client.post(path+"/approve").status_code, 404)
        self.assertEqual(self.client.get(path+"/pdf").content, files["file"][1])
        self.user.update(userId="stranger", role="admin")
        self.assertEqual(self.client.get("/lessons").json(), [])
        self.assertEqual(self.client.get(path+"/pdf").status_code, 404)
        self.assertEqual(self.client.post(path+"/tutor", json={"item":"p1_curve_1"}).status_code, 404)
        self.assertEqual(self.client.get(path).status_code, 404)
        self.user["userId"] = "student"
        ask = lambda **kw: self.client.post(path+"/tutor", json=dict(item="p1_curve_1", **kw)).json()
        self.assertNotIn("answer_key", ask())
        self.assertTrue(ask(answer="two")["correct"])
        self.assertTrue(ask(question="minimum")["citations"])
        self.assertEqual(self.client.post("/lessons", files={"file":("bad.pdf", b"bad")}).status_code,422)

    def test_video(self):
        path = "/lessons/" + self.client.post("/lessons", data={"url":"https://youtu.be/OU3XJsNX6HI"}).json()["id"]
        self.assertFalse(self.client.get(path).json()["moments"])
        moments = self.client.get(path+"?ms=120000").json()["moments"]
        self.assertEqual(len(moments),1)
        self.assertEqual(self.client.post(path+"/tutor", json={"item":moments[0]["id"],"question":"minimum"}).status_code,422)

    def test_live_automatic_question_and_practice(self):
        from test_live_pdf import ReviewedWorksheetVision
        from pipeline.reasoning.intent import RuleIntentProvider
        import live_bridge
        vision = ReviewedWorksheetVision()
        vision.version = "fixture"
        vision.extract = lambda *args: ()
        with TemporaryDirectory(ignore_cleanup_errors=True) as root, patch.dict(os.environ, LESSON_ROOT=root), \
             patch("live_bridge.MODE", "live"), \
             patch("pipeline.adapters.gemini_vision.GeminiPdfVision", return_value=vision), \
             patch("pipeline.adapters.gemini_video.GeminiVideoObserver") as observer, \
             patch.dict(os.environ, YOUTUBE_API_KEY=""), \
             patch("pipeline.adapters.gemini_intent.GeminiIntentProvider.from_config", return_value=RuleIntentProvider()):
            observer.return_value.version = "fixture"
            live_bridge.runtime.cache_clear()
            observer.return_value.resolve_video.side_effect = lambda vid, *a, **kw: observer.call_args.args[1].resolve(vid)
            with patch("urllib.request.urlopen") as network:
                missing = self.client.post("/lessons", data={"url": "https://youtu.be/OU3XJsNX6HI"})
                self.assertEqual(missing.status_code, 503, missing.text)
                network.assert_not_called()
                self.assertIn("YouTube", missing.json()["detail"])
                from urllib.error import HTTPError
                network.side_effect = HTTPError("https://example.invalid", 403, "denied", {}, None)
                with patch.dict(os.environ, YOUTUBE_API_KEY="rejected-test-credential"):
                    rejected = self.client.post("/lessons?stream=true", data={"url": "https://youtu.be/OU3XJsNX6HI"})
                    self.assertIn("YouTube", rejected.json()["detail"])
                    self.assertNotIn("rejected-test-credential", rejected.text)
                    network.assert_called_once()
            files = {"file": ("curves.pdf", Path("examples/curves.pdf").read_bytes(), "application/pdf")}
            created = self.client.post("/lessons", files=files)
            self.assertEqual(created.status_code,200,created.text)
            path = "/lessons/" + created.json()["id"]
            self.assertEqual(self.client.get(path).json()["provenance"], "ai-generated")
            blocks = self.client.get(path).json()["pages"][0]["blocks"]
            item = next(b["id"] for b in blocks if "dashed curve in shared figure" in (b.get("description") or ""))
            def tutor(**kwargs):
                result = self.client.post(path+"/tutor",json=dict(item=item,cursor_x=3,**kwargs))
                self.assertEqual(result.status_code,200,result.text)
                return result.json()
            answer = tutor(question="How much higher is this one than the solid one?")
            self.assertIn("4 units higher",answer["answer"])
            self.assertTrue(answer["citations"])
            task = tutor()
            self.assertNotIn("answer_key", task)
            grade = tutor(answer="negative two",practice_id=task["item_id"],version=task["version"])
            self.assertIn(grade["status"], ("correct","incorrect","clarify"))
            live_bridge.runtime.cache_clear()

    def legacy(self, key, lesson, original=None):
        with closing(sqlite3.connect(os.environ["LESSON_DB"])) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS lessons(
                id TEXT PRIMARY KEY, owner TEXT, digest TEXT, title TEXT,
                content TEXT, original BLOB, approved_by TEXT, UNIQUE(owner,digest))""")
            db.execute("INSERT INTO lessons VALUES(?, 'student', ?, 'Example', ?, ?, NULL)",
                       (key, key, json.dumps(lesson), original))

    def test_invalid_and_failed_legacy_rows_remain_private(self):
        for key, value in (("bad", {}), ("failed", {"status":"failed", "lesson_id":"failed"}),
                           ("empty", {"lesson_id":"empty", "mode":"prepared", "pages":[]})):
            self.legacy(key, value)
        for row in self.client.get("/lessons").json():
            self.assertEqual(row["status"], "failed")
            path = "/lessons/" + row["id"]
            self.assertEqual(self.client.get(path).status_code, 409)
            self.assertEqual(self.client.post(path+"/tutor", json={"item":"x"}).status_code, 409)

    def test_cached_pending_pdf_migrates_once_across_restart(self):
        from pipeline.adapters.gemini_vision import GeminiPdfVision
        from pipeline.live.pdf import LivePdfAnalysis
        from pipeline.graph.store import SQLiteGraphStore
        from pipeline.config import PipelineConfig
        from pipeline.contracts import RequestContext
        from pipeline.ports import SourceRequest
        from test_gemini_vision import FakeModels
        from test_live_pdf import SAMPLE
        import live_bridge

        key = uuid4().hex
        config = PipelineConfig(mode="live", pdf_model="fixture")
        request = SourceRequest(key, RequestContext(key, key, (key,), "en", "test"), config)
        models = FakeModels(lambda *args: {"description":"Two parabolas.", "labels":[], "axes":[],
                                          "series":[], "series_units":[], "arrows":[], "cells":[]})
        with patch.dict(os.environ, LESSON_ROOT=str(Path(os.environ["LESSON_DB"]).parent)):
            root = live_bridge.directory(key)
            vision = GeminiPdfVision("fixture", client=SimpleNamespace(models=models), cache_dir=root/"vision_cache")
            with closing(SQLiteGraphStore(root/"graph.sqlite")) as store:
                adapter = LivePdfAnalysis(store, vision=vision, ocr=vision, provider_version=vision.version,
                                          retry_tag="legacy")
                with patch("pipeline.live.pdf.reconcile_claims", return_value=False):
                    old = adapter.analyze_pdf(SAMPLE.read_bytes(), request, lambda stage: None).to_dict()
            self.assertLess(old["coverage"], 1)
            self.legacy(key, old, SAMPLE.read_bytes())
            path = "/lessons/" + key
            with patch("live_bridge.replay_cached", wraps=live_bridge.replay_cached) as replay:
                self.assertEqual(self.client.get("/lessons").json()[0]["status"], "ready")
                result = self.client.get(path).json()
                self.assertNotEqual(result["revision"], old["revision"])
                self.assertEqual(result["visuals"][0]["review_status"], "automatic")
                self.assertEqual(self.client.get(path+"/pdf").content, SAMPLE.read_bytes())
                live_bridge.runtime.cache_clear()
                self.assertEqual(TestClient(app).get(path).json(), result)
                replay.assert_called_once()
            self.assertTrue(live_bridge.snapshot_for(key, old).manifest)
            with closing(sqlite3.connect(os.environ["LESSON_DB"])) as db:
                self.assertEqual(db.execute("SELECT approved_by,owner,status FROM lessons").fetchone(),
                                 (None, "student", "ready"))

    def test_failed_upload_never_enters_library(self):
        from pipeline.errors import ProviderError
        with patch("live_bridge.MODE", "live"), patch("live_bridge.analyze", side_effect=ProviderError()):
            result = self.client.post("/lessons", data={"url":"https://youtu.be/OU3XJsNX6HI"})
            self.assertEqual(result.status_code, 503)
            self.assertEqual(self.client.get("/lessons").json(), [])

    def test_incomplete_graph_cannot_replace_active_lesson(self):
        from live_bridge import LessonStore, VIDEO_POLICY
        from pipeline.config import PipelineConfig
        from pipeline.contracts import RequestContext
        from pipeline.ports import SourceRequest
        from pipeline.live.video_graph import LiveVideoAnalyzer
        from pipeline.live.video_records import VideoPolicy
        from pipeline.errors import OutputValidationError
        from test_live_video_units import Provider, ID

        request = SourceRequest("v", RequestContext("v", "v", ("v",), "en", "t"), PipelineConfig(mode="live"))
        with closing(LessonStore()) as store:
            def analyze(policy):
                return LiveVideoAnalyzer(store, Provider(), model_version="test", policy=policy).analyze_video(
                    ID, request, lambda stage: None)
            good = analyze(VIDEO_POLICY)
            with self.assertRaises(OutputValidationError):
                analyze(VideoPolicy(max_windows=1, window_ms=10000))
            self.assertEqual(store.active_ref(request.context, "v").scope.revision, good.revision)

    def test_live_youtube_automatic_timeline(self):
        from test_live_video_units import Provider, URL
        from pipeline.reasoning.intent import RuleIntentProvider
        import live_bridge
        observer = Provider()
        observer.version = "fixture"
        with patch.dict(os.environ, LESSON_ROOT=str(Path(os.environ["LESSON_DB"]).parent)), \
             patch("live_bridge.MODE", "live"), \
             patch("pipeline.adapters.gemini_vision.GeminiPdfVision", return_value=SimpleNamespace(version="fixture", extract=lambda *a: (), inspect=lambda *a: None)), \
             patch("pipeline.adapters.gemini_video.GeminiVideoObserver", return_value=observer), \
             patch("pipeline.adapters.gemini_intent.GeminiIntentProvider.from_config", return_value=RuleIntentProvider()):
            self.addCleanup(live_bridge.runtime.cache_clear)
            created = self.client.post("/lessons", data={"url":URL}).json()
            self.assertEqual(created["status"], "ready")
            path = "/lessons/" + created["id"]
            self.assertEqual(self.client.get(path).json()["moments"], [])
            moment = self.client.get(path+"?ms=2000").json()["moments"][0]
            reply = self.client.post(path+"/tutor", json={"item":moment["id"], "ms":2000,
                                                         "question":"Read this"}).json()
            self.assertIn("blue arrow", reply["answer"])
            self.assertIn("uncertain", reply)
            self.assertTrue(reply["citations"])

    def test_cached_youtube_timeline_migration(self):
        from dataclasses import replace
        from pipeline.adapters.gemini_video import GeminiVideoObserver
        from pipeline.live.video_graph import LiveVideoAnalyzer
        from pipeline.live.video import validate_observation
        from pipeline.graph.store import SQLiteGraphStore
        from pipeline.config import PipelineConfig
        from pipeline.contracts import RequestContext
        from pipeline.ports import SourceRequest
        from test_gemini_video import FakeMetadata, FakeModels, VID, drawing_video
        import live_bridge

        key = uuid4().hex
        config = PipelineConfig(mode="live", video_model="fixture")
        request = SourceRequest(key, RequestContext(key, key, (key,), "en", "test"), config)
        with patch.dict(os.environ, LESSON_ROOT=str(Path(os.environ["LESSON_DB"]).parent)):
            root = live_bridge.directory(key)
            client = SimpleNamespace(models=FakeModels(drawing_video))
            observer = GeminiVideoObserver("fixture", FakeMetadata(), client=client, cache_dir=root/"vision_cache")
            with closing(SQLiteGraphStore(root/"graph.sqlite")) as store:
                adapter = LiveVideoAnalyzer(store, observer, model_version=observer.version)
                def withheld(item):
                    return tuple(replace(f, review_state="proposed") for f in validate_observation(item))
                with patch("pipeline.live.video_graph.validate_observation", side_effect=withheld):
                    old = adapter.analyze_video(VID, request, lambda stage: None).to_dict()
            self.assertEqual(old["moments"], [])
            self.legacy(key, old)
            with patch("pipeline.adapters.youtube_metadata.YouTubeDataMetadata", return_value=FakeMetadata()):
                response = self.client.get("/lessons/" + key + "?ms=40000")
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["video_id"], VID)
            self.assertEqual(len(response.json()["moments"]), 1)
