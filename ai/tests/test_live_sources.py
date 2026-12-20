import asyncio
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock

from pipeline import Pipeline
from pipeline.config import PipelineConfig
from pipeline.contracts import AudioSpec, Focus, PdfLocation, RequestContext, VideoLocation
from pipeline.graph.access import LiveGraphAccess
from pipeline.graph.schema import GraphNotFoundError
from pipeline.graph.store import SQLiteGraphStore
from pipeline.live.pdf import LivePdfAnalysis
from pipeline.live.video_graph import LiveVideoAnalyzer
from pipeline.ports import LivePorts
from pipeline.reasoning.engine import ReasoningEngine
from pipeline.reasoning.intent import RuleIntentProvider
from test_live_pdf import ReviewedWorksheetVision, SAMPLE
from test_live_video_units import Provider, URL
from test_voice_session import PCM, QUESTION, StreamingSpeech


class LiveSourceIntegrationTests(unittest.TestCase):
    def test_pdf_and_youtube_remain_separate_authorised_revisions(self):
        store = SQLiteGraphStore()
        self.addCleanup(store.close)
        ctx = RequestContext("owner", "session", ("worksheet", "video"), "en", "request")
        config = PipelineConfig(mode="live")
        access = LiveGraphAccess(store)
        video = LiveVideoAnalyzer(store, Provider(), model_version="controlled")
        reasoner = ReasoningEngine(store, RuleIntentProvider(), config)
        ai = Pipeline.live(config, ctx, LivePorts(LivePdfAnalysis(store), video,
                         retrieval=access, evidence=access, reasoning=reasoner))
        pdf_path = Path(__file__).resolve().parents[1] / "examples" / "curves.pdf"
        with ThreadPoolExecutor(max_workers=2) as workers:
            pdf_future = workers.submit(ai.pdf, pdf_path, lesson_id="worksheet")
            video_future = workers.submit(ai.youtube, URL, lesson_id="video")
            pdf = pdf_future.result()
            youtube = video_future.result()
        self.assertNotEqual(pdf["revision"], youtube["revision"])
        self.assertEqual(store.active_ref(ctx, "worksheet").scope.revision, pdf["revision"])
        self.assertEqual(store.active_ref(ctx, "video").scope.revision, youtube["revision"])
        equation = next(block for page in pdf["pages"] for block in page["blocks"]
                        if (block.get("text") or "").startswith("f(x)"))
        pdf_focus = Focus("worksheet", pdf["revision"], equation["id"],
                          PdfLocation(1, equation["id"]), 1)
        pdf_answer = ai.ask_detailed(pdf_focus, "Read this", "session", "pdf-turn")
        self.assertEqual(pdf_answer.status, "answered")
        self.assertIn("f(x)", pdf_answer.answer)
        moment = youtube["moments"][0]
        video_focus = Focus("video", youtube["revision"], moment["id"],
                            VideoLocation(moment["observed_ms"]), 2, moment.get("visual_id"))
        video_answer = ai.ask_detailed(video_focus, "Read this", "session", "video-turn")
        self.assertEqual(video_answer.status, "answered")
        self.assertIn("blue arrow", video_answer.answer)
        self.assertTrue(all(isinstance(citation.location, PdfLocation) for citation in pdf_answer.citations))
        self.assertTrue(all(isinstance(citation.location, VideoLocation) for citation in video_answer.citations))
        with self.assertRaises(GraphNotFoundError):
            ai.get_evidence("video", pdf["revision"], tuple(item.evidence_id for item in pdf_answer.citations))
        self.assertEqual(ai.pdf(pdf_path, lesson_id="worksheet"), pdf)
        self.assertEqual(ai.youtube(URL, lesson_id="video"), youtube)


class WorksheetVoiceIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_native_pdf_reviewed_curve_and_mock_voice_release_scenario(self):
        store = SQLiteGraphStore()
        self.addCleanup(store.close)
        ctx = RequestContext("owner", "session", ("worksheet",), "en", "request")
        config = PipelineConfig(mode="live", provider_timeout_seconds=3)
        access = LiveGraphAccess(store)
        pdf = LivePdfAnalysis(store, vision=ReviewedWorksheetVision(),
                              provider_version="controlled-vision")
        speech = StreamingSpeech(QUESTION)
        engine = ReasoningEngine(store, RuleIntentProvider(), config)
        ai = Pipeline.live(config, ctx, LivePorts(pdf, Mock(), speech=speech, retrieval=access,
                                                evidence=access, reasoning=engine))
        self.addAsyncCleanup(ai.close_voice)
        lesson = await asyncio.to_thread(ai.pdf, SAMPLE, lesson_id="worksheet")
        dashed = next(block for page in lesson["pages"] for block in page["blocks"]
                      if "dashed curve in shared figure" in (block.get("description") or ""))
        focus = Focus("worksheet", lesson["revision"], dashed["id"],
                      PdfLocation(1, dashed["id"]), 1, dashed["visual_id"], 3)
        turn = await ai.open_turn(focus, AudioSpec(), "session")
        await ai.push_audio(turn.turn_id, 0, PCM)
        events = await ai.finish_turn(turn.turn_id)
        self.assertEqual([event.kind for event in events], ["final_transcript", "answer"])
        answer = events[-1].answer
        self.assertEqual(answer.status, "answered")
        self.assertIn("4 units higher", answer.answer)
        self.assertIn("Four units higher", (await ai.synthesise_answer(answer, "default")).text)
        citations = ai.get_evidence("worksheet", lesson["revision"], tuple(link.evidence_id for link in answer.citations))
        self.assertTrue(any("f(x)" in item.raw_text for item in citations))
        self.assertTrue(any("g(x)" in item.raw_text for item in citations))
        speech.question = "And at one?"
        following = await ai.open_turn(focus, AudioSpec(), "session")
        await ai.push_audio(following.turn_id, 0, PCM)
        follow = (await ai.finish_turn(following.turn_id))[-1].answer
        self.assertIn("4 units higher", follow.answer)
