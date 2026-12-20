import unittest
from dataclasses import replace
from unittest.mock import Mock

from pipeline.config import PipelineConfig
from pipeline.contracts import RequestContext, VideoLocation
from pipeline.errors import AccessDeniedError, FeatureUnavailableError, InputValidationError, OutputValidationError
from pipeline.live.video import (align_observations, classify_gap, observe_window, plan_windows, resolve_video,
                                 validate_observation, schedule_description)
from pipeline.live.video_records import (GapDecision, Observation, ValidatedFact, SilenceInterval, VideoMetadata,
                                         VideoPolicy, VideoRef, Window, WindowObservation)
from pipeline.ports import SourceRequest


ID = "AbCdEfGhI_j"
URL = "https://www.youtube.com/watch?v=" + ID


class Provider:
    def __init__(self):
        self.metadata = VideoMetadata(ID, 30_000, "source-v1", True, True, True, True)
        self.windows = []
        self.proposals = (WindowObservation(1000, 2000, "board", "first", ("A blue arrow points left",), ("The instructor begins",)),
                          WindowObservation(4000, 5000, "board", "second", ("A red arrow points right",), ()),
                          WindowObservation(8000, 9000, "board", "third", ("The diagram ends",), ("The diagram ends",)))

    def resolve_video(self, video_id, request):
        return self.metadata

    def observe_window(self, ref, window, request):
        self.windows.append(window)
        return self.proposals


class Verifier:
    def verified_silences(self, ref, windows, request):
        return (SilenceInterval(5100, 7800),)


class VideoUnitTests(unittest.TestCase):
    def setUp(self):
        self.ctx = RequestContext("owner", "session", ("video",), "en", "request")
        self.request = SourceRequest("video", self.ctx, PipelineConfig(mode="live"))
        self.provider = Provider()

    def test_metadata_permission_and_budget(self):
        ref = resolve_video(ID, self.request, self.provider)
        self.assertEqual(ref.url, URL)
        for field in ("available", "public", "permitted"):
            with self.subTest(field=field):
                self.provider.metadata = replace(ref.metadata, **{field: False})
                with self.assertRaises(AccessDeniedError):
                    resolve_video(ID, self.request, self.provider)
        self.provider.metadata = replace(ref.metadata, duration_ms=99_999_999)
        with self.assertRaises(InputValidationError):
            resolve_video(ID, self.request, self.provider)
        self.provider.metadata = replace(ref.metadata, video_id="xxxxxxxxxxx")
        with self.assertRaises(OutputValidationError):
            resolve_video(ID, self.request, self.provider)
        with self.assertRaises(InputValidationError):
            resolve_video("file.mp4", self.request, self.provider)
        with self.assertRaises(AccessDeniedError):
            resolve_video(ID, replace(self.request, lesson_id="other"), self.provider)

    def test_overlap_budget_and_non_clipping(self):
        ref = VideoRef(self.provider.metadata)
        policy = VideoPolicy(window_ms=10_000, overlap_ms=2_000, max_analysis_ms=22_000, max_windows=3)
        self.assertEqual(plan_windows(ref, policy), (Window(0, 10000), Window(8000, 18000)))
        uncut = VideoRef(replace(ref.metadata, supports_clipping=False))
        with self.assertRaises(FeatureUnavailableError):
            plan_windows(uncut, policy)
        self.assertEqual(plan_windows(uncut, replace(policy, max_analysis_ms=30000)), (Window(0, 30000),))

    def test_observation_bounds_and_relative_alignment(self):
        ref = VideoRef(self.provider.metadata)
        policy = VideoPolicy()
        with self.assertRaises(OutputValidationError):
            observe_window(ref, Window(0, 4000), self.request, self.provider, policy)
        self.provider.proposals = ()
        self.assertEqual(observe_window(ref, Window(0, 4000), self.request, self.provider, policy), ())
        first = WindowObservation(8000, 9500, "board", "one", ("Blue line",))
        duplicate = WindowObservation(0, 1700, "board", "one", ("Blue line",))
        changed = WindowObservation(1800, 2000, "board", "two", ("Red line",))
        actual = align_observations(((Window(0, 10000), (first,)), (Window(8000, 18000), (duplicate, changed))), 20000)
        self.assertEqual([item.location for item in actual], [VideoLocation(8000, 9700), VideoLocation(9800, 10000)])
        self.assertEqual([item.state_id for item in actual], ["one", "two"])
        self.assertTrue(all(item.timing_basis == "estimate" for item in actual))
        with self.assertRaises(InputValidationError):
            WindowObservation(0, 10, "board", "state", ())

    def test_independent_review_and_gap_decisions(self):
        item = Observation(VideoLocation(10, 20), "board", "one", ("Blue line", "Red line"), ("Blue line",), False, "relevant")
        self.assertTrue(all(f.review_state == "disputed" for f in validate_observation(replace(item, uncertain=True))))
        validated = validate_observation(item)
        self.assertEqual(classify_gap(item, validated).missing, ("Red line",))
        matching = ValidatedFact("Red line", "spoken", "accepted")
        self.assertEqual(classify_gap(item, validated, (matching,)).kind, "already_explained")
        only_visible = tuple(fact for fact in validated if fact.modality == "visible")
        self.assertEqual(classify_gap(item, only_visible).kind, "essential")
        unresolved_speech = ValidatedFact("Blue line", "spoken", "disputed")
        self.assertEqual(classify_gap(item, (*only_visible, unresolved_speech)).kind, "unclear")
        self.assertEqual(classify_gap(replace(item, uncertain=True), validated).kind, "unclear")
        spoken_only = replace(item, visible=())
        self.assertEqual(classify_gap(spoken_only, (matching,)).kind, "irrelevant")

    def test_schedule_requires_verified_gap(self):
        policy = VideoPolicy(words_per_minute=300, silence_margin_ms=200)
        decision = GapDecision("essential", "missing", ("A blue arrow",))
        self.assertEqual(schedule_description(decision, 1000, policy).policy, "pause_video")
        short = (SilenceInterval(1000, 1800),)
        self.assertEqual(schedule_description(decision, 1000, policy, short, duration_ms=10000).policy, "pause_video")
        long = (SilenceInterval(1000, 2200),)
        cue = schedule_description(decision, 1000, policy, long, duration_ms=10000)
        self.assertEqual((cue.policy, cue.start_ms, cue.estimated_speech_ms, cue.gap_end_ms), ("verified_silence", 1200, 600, 2200))
        self.assertIsNone(schedule_description(GapDecision("already_explained", "same"), 1000, policy))
        with self.assertRaises(OutputValidationError):
            schedule_description(decision, 1000, policy, long, duration_ms=1500)
