import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from pipeline.contracts import Evidence, PdfLocation
from pipeline.errors import AccessDeniedError, InputValidationError
from pipeline.graph.build import make_edge, mint_node
from pipeline.graph.schema import Alias, ClaimEvidence, GraphNotFoundError
from pipeline.graph.store import SQLiteGraphStore
from test_graph_publication import populate
from test_graph_store import context, revision_spec


class GraphReadTests(unittest.TestCase):
    def test_evidence_reads_are_pinned_and_scoped(self):
        store = SQLiteGraphStore()
        self.addCleanup(store.close)
        ctx = context()
        build = store.begin_revision(ctx, "lesson", revision_spec())
        populate(store, ctx, build)
        ref = store.publish_revision(ctx, build, store.validate_graph(ctx, build))
        self.assertEqual(store.get_evidence(ctx, ref, ("e",))[0].review_state, "accepted")
        self.assertEqual(store.get_evidence(ctx, ref, ()), ())
        with self.assertRaises(AccessDeniedError):
            store.get_evidence(context("other"), ref, ("e",))
        with self.assertRaises(GraphNotFoundError):
            store.get_evidence(ctx, ref, ("missing",))
        with self.assertRaises(InputValidationError):
            store.get_evidence(ctx, ref, ("e", "e"))

    def test_delete_cascades_only_one_revision_and_is_idempotent(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "graph.db"
            store = SQLiteGraphStore(path)
            try:
                ctx, other = context(), context("other")
                build = store.begin_revision(ctx, "lesson", revision_spec())
                node = populate(store, ctx, build)
                store.add_alias(ctx, build, Alias(node.id, "alias"))
                condition = store.add_node(ctx, build, mint_node(build.scope, "condition", "condition", {}, name="if x=0"))
                edge = make_edge(build.scope, node, "VALUE", literal=3, polarity=True, qualifiers=("unitless",),
                                 condition_ids=(condition.id,), evidence=(ClaimEvidence("e"),), extraction_version="1")
                store.add_claim(ctx, build, edge)
                store.set_claim_state(ctx, build, edge.id, "accepted", "validator")
                store.add_evidence(ctx, build, Evidence("crop", PdfLocation(1, "b"), build.scope.revision,
                                                       "vision", "1", "proposed", crop_ref="crop:one"))
                ref = store.publish_revision(ctx, build, store.validate_graph(ctx, build))
                second = store.begin_revision(other, "lesson", revision_spec())
                populate(store, other, second)
                other_ref = store.publish_revision(other, second, store.validate_graph(other, second))
                with self.assertRaises(AccessDeniedError):
                    store.delete_revision(other, ref)
                receipt = store.delete_revision(ctx, ref)
                self.assertTrue(receipt.deleted)
                self.assertEqual(receipt.crop_refs, ("crop:one",))
                self.assertFalse(store.delete_revision(ctx, ref).deleted)
                self.assertIsNone(store.active_ref(ctx, "lesson"))
                with self.assertRaises(GraphNotFoundError):
                    store.get_evidence(ctx, ref, ("e",))
                self.assertEqual(store.get_evidence(other, other_ref, ("e",))[0].raw_text, "Evidence")
                with closing(sqlite3.connect(path)) as db:
                    for table in ("revisions", "nodes", "evidence", "edges", "aliases", "claim_evidence", "edge_conditions", "search_chunks", "chunk_nodes", "chunk_evidence"):
                        self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {table} WHERE owner_scope=?", ("owner",)).fetchone()[0], 0)
            finally:
                store.close()
