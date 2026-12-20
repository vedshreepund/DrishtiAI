import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from pipeline.contracts import Evidence, Lesson, PdfBlock, PdfLocation, PdfPage, QuadraticCoefficients, Visual
from pipeline.errors import AccessDeniedError
from pipeline.graph.build import manifest_from_lesson, mint_node
from pipeline.graph.schema import Alias, GraphConflictError, GraphIntegrityError, GraphManifest, GraphNotFoundError, GraphRef, ManifestItem, SearchChunk
from pipeline.graph.store import SQLiteGraphStore
from test_graph_store import context, revision_spec


def populate(store, ctx, build):
    store.set_manifest(ctx, build, GraphManifest((ManifestItem("b", PdfLocation(1, "b")),), 1))
    node = store.add_node(ctx, build, mint_node(build.scope, "block", "b", {}, name="block", item_id="b"))
    store.add_evidence(ctx, build, Evidence("e", PdfLocation(1, "b"), build.scope.revision,
                                         "native", "1", "proposed", raw_text="Evidence"))
    store.set_evidence_state(ctx, build, "e", "accepted", "validator")
    store.index_chunks(ctx, build, (SearchChunk("c", "Evidence", (), ("b",), (node.id,), ("e",)),))
    return node


class GraphPublicationTests(unittest.TestCase):
    def setUp(self):
        self.store = SQLiteGraphStore()
        self.addCleanup(self.store.close)
        self.ctx = context()
        self.spec = revision_spec()

    def publish(self, spec=None):
        build = self.store.begin_revision(self.ctx, "lesson", spec or self.spec)
        populate(self.store, self.ctx, build)
        return self.store.publish_revision(self.ctx, build, self.store.validate_graph(self.ctx, build))

    def test_publication_is_immutable_and_reuses_completed_revision(self):
        ref = self.publish()
        self.assertEqual(self.store.active_ref(self.ctx, "lesson"), ref)
        self.assertEqual(self.store.snapshot(self.ctx, ref).manifest.items[0].id, "b")
        reused = self.store.begin_revision(self.ctx, "lesson", self.spec)
        self.assertTrue(reused.reused)
        self.assertEqual(self.store.publish_revision(self.ctx, reused), ref)
        with self.assertRaises(GraphConflictError):
            self.store.add_alias(self.ctx, reused, Alias("node", "alias"))
        with self.assertRaises(AccessDeniedError):
            self.store.snapshot(context("other"), ref)

    def test_publication_retry_does_not_reactivate_old_revision(self):
        build = self.store.begin_revision(self.ctx, "lesson", self.spec)
        populate(self.store, self.ctx, build)
        report = self.store.validate_graph(self.ctx, build)
        first = self.store.publish_revision(self.ctx, build, report)
        second = self.publish(revision_spec(rule_version="2"))
        self.assertEqual(self.store.publish_revision(self.ctx, build, report), first)
        self.assertEqual(self.store.active_ref(self.ctx, "lesson"), second)
        with self.assertRaises(GraphConflictError):
            self.store.publish_revision(self.ctx, build, replace(report, generation=0))

    def test_stale_report_and_forged_valid_report_cannot_publish(self):
        build = self.store.begin_revision(self.ctx, "lesson", self.spec)
        node = populate(self.store, self.ctx, build)
        report = self.store.validate_graph(self.ctx, build)
        self.store.add_alias(self.ctx, build, Alias(node.id, "an alias"))
        with self.assertRaises(GraphConflictError):
            self.store.publish_revision(self.ctx, build, report)
        with self.assertRaises(GraphNotFoundError):
            self.store.snapshot(self.ctx, GraphRef(build.scope))
        self.store.set_manifest(self.ctx, build, GraphManifest((ManifestItem("different", PdfLocation(1, "different")),), 1))
        invalid = self.store.validate_graph(self.ctx, build)
        self.assertFalse(invalid.valid)
        with self.assertRaises(GraphIntegrityError):
            self.store.publish_revision(self.ctx, build, replace(invalid, errors=()))
        self.assertIsNone(self.store.active_ref(self.ctx, "lesson"))

    def test_failed_or_concurrent_rebuild_preserves_active_revision(self):
        first = self.publish()
        failed = self.store.begin_revision(self.ctx, "lesson", revision_spec(rule_version="failed"))
        self.store.fail_revision(self.ctx, failed)
        self.assertEqual(self.store.active_ref(self.ctx, "lesson"), first)
        stale = self.store.begin_revision(self.ctx, "lesson", revision_spec(rule_version="stale"))
        populate(self.store, self.ctx, stale)
        second = self.publish(revision_spec(rule_version="2"))
        with self.assertRaises(GraphConflictError):
            self.store.publish_revision(self.ctx, stale, self.store.validate_graph(self.ctx, stale))
        self.assertEqual(self.store.active_ref(self.ctx, "lesson"), second)
        self.assertEqual(self.store.snapshot(self.ctx, first).ref, first)
        reused = self.store.begin_revision(self.ctx, "lesson", self.spec)
        self.assertEqual(self.store.publish_revision(self.ctx, reused), first)
        self.assertEqual(self.store.active_ref(self.ctx, "lesson"), second)

    def test_live_lesson_is_published_with_graph_and_reused_after_reopen(self):
        spec = revision_spec(mode="live")
        with TemporaryDirectory() as directory:
            database = Path(directory) / "source.sqlite"
            store = SQLiteGraphStore(database)
            try:
                build = store.begin_revision(self.ctx, "lesson", spec)
                populate(store, self.ctx, build)
                visual = Visual("v", "function", "verified", ("e",),
                                coefficients=QuadraticCoefficients(2, 1, -3), x_range=(0, 4))
                lesson = Lesson(lesson_id="lesson", owner_scope="owner", revision=build.scope.revision,
                                graph_revision=build.scope.revision, analysis_version=spec.analysis_version,
                                language="en", source_type="pdf", visuals=(visual,), capabilities=("read",),
                                coverage=1, warnings=(), pages=(PdfPage(1, (PdfBlock("b", "figure", ("e",),
                                                                                   description="Evidence", visual_id="v"),)),))
                with self.assertRaises(GraphIntegrityError):
                    store.set_manifest(self.ctx, build, manifest_from_lesson(replace(lesson, revision="wrong")))
                invalid = replace(lesson, visuals=(replace(visual, evidence_ids=("missing",)),))
                store.set_manifest(self.ctx, build, manifest_from_lesson(invalid))
                self.assertFalse(store.validate_graph(self.ctx, build).valid)
                store.set_manifest(self.ctx, build, manifest_from_lesson(lesson))
                ref = store.publish_revision(self.ctx, build, store.validate_graph(self.ctx, build))
            finally:
                store.close()
            reopened = SQLiteGraphStore(database)
            try:
                reused = reopened.begin_revision(self.ctx, "lesson", spec)
                self.assertTrue(reused.reused)
                self.assertEqual(reopened.snapshot(self.ctx, ref).manifest.lesson, lesson)
                self.assertEqual(reopened.snapshot(self.ctx, ref).manifest.lesson.to_dict(), lesson.to_dict())
            finally:
                reopened.close()
