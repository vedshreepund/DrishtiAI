import unittest
from dataclasses import replace

from pipeline.contracts import Evidence, PdfLocation, VideoLocation
from pipeline.errors import InputValidationError
from pipeline.graph.schema import GraphConflictError, GraphIntegrityError, GraphNotFoundError, location_from_dict, validate_location
from pipeline.graph.store import SQLiteGraphStore
from test_graph_store import context, revision_spec


class EvidenceStoreTests(unittest.TestCase):
    def setUp(self):
        self.store = SQLiteGraphStore()
        self.addCleanup(self.store.close)
        self.ctx = context()
        self.build = self.store.begin_revision(self.ctx, "lesson", revision_spec())
        self.evidence = Evidence("e", PdfLocation(1, "b", (0, 0, 1, 1)), self.build.scope.revision,
                                 "native", "pdfium", "proposed", raw_text="f(x) = −3")

    def test_separate_review_and_idempotent_retry(self):
        self.assertEqual(self.store.add_evidence(self.ctx, self.build, self.evidence), self.evidence)
        accepted = self.store.set_evidence_state(self.ctx, self.build, "e", "accepted", "trusted-reviewer")
        self.assertEqual(accepted.review_state, "accepted")
        self.assertEqual(self.store.add_evidence(self.ctx, self.build, self.evidence), accepted)
        with self.assertRaises(GraphConflictError):
            self.store.add_evidence(self.ctx, self.build, replace(self.evidence, raw_text="changed"))
        with self.assertRaises(GraphNotFoundError):
            self.store.set_evidence_state(self.ctx, self.build, "missing", "accepted", "trusted-reviewer")
        with self.assertRaises(InputValidationError):
            self.store.set_evidence_state(self.ctx, self.build, "e", "proposed", "trusted-reviewer")

    def test_reject_untrusted_review_wrong_scope_and_bounds(self):
        for evidence in (replace(self.evidence, review_state="accepted"),
                         replace(self.evidence, source_revision="wrong"),
                         replace(self.evidence, location=PdfLocation(2, "b")),
                         replace(self.evidence, crop_ref="C:/private/file.png")):
            with self.subTest(evidence=evidence), self.assertRaises(GraphIntegrityError):
                self.store.add_evidence(self.ctx, self.build, evidence)
        self.assertEqual(self.store.add_evidence(self.ctx, self.build, replace(self.evidence, crop_ref="crop:abc")).crop_ref, "crop:abc")

    def test_location_codec_and_video_bounds(self):
        self.assertEqual(location_from_dict({"page": 1, "block_id": "b", "bbox": [0, 0, 1, 1]}), self.evidence.location)
        self.assertEqual(location_from_dict({"time_ms": 0, "end_ms": 10}), VideoLocation(0, 10))
        with self.assertRaises(InputValidationError):
            location_from_dict({"page": 1, "block_id": "b", "time_ms": 0})
        spec = revision_spec(source_type="youtube", page_count=None, duration_ms=100)
        validate_location(spec, VideoLocation(0, 100))
        with self.assertRaises(GraphIntegrityError):
            validate_location(spec, VideoLocation(100))

    def test_prepared_evidence_cannot_enter_live_revision(self):
        live = self.store.begin_revision(self.ctx, "lesson", revision_spec(mode="live"))
        candidate = replace(self.evidence, source_revision=live.scope.revision, extraction_method="prepared_fixture")
        with self.assertRaises(GraphIntegrityError):
            self.store.add_evidence(self.ctx, live, candidate)
