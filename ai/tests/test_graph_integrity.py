import unittest
from dataclasses import replace

from pipeline.contracts import Evidence, PdfLocation
from pipeline.graph.build import make_edge, mint_node
from pipeline.graph.integrity import has_cycle, validate_graph
from pipeline.graph.schema import ClaimEvidence, GraphManifest, GraphNotFoundError, GraphRef, ManifestItem, SearchChunk
from pipeline.graph.store import SQLiteGraphStore
from test_graph_store import context, revision_spec


class GraphIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.store = SQLiteGraphStore()
        self.addCleanup(self.store.close)
        self.ctx = context()
        self.build = self.store.begin_revision(self.ctx, "lesson", revision_spec())
        self.scope = self.build.scope
        self.store.set_manifest(self.ctx, self.build, GraphManifest((ManifestItem("b", PdfLocation(1, "b")),), 1))
        self.node = self.store.add_node(self.ctx, self.build, mint_node(self.scope, "block", "b", {}, name="b", item_id="b"))
        self.ev = self.store.add_evidence(self.ctx, self.build, Evidence("e", PdfLocation(1, "b"), self.scope.revision,
                                         "native", "1", "proposed", raw_text="Value 3"))
        self.store.set_evidence_state(self.ctx, self.build, "e", "accepted", "validator")
        self.store.index_chunks(self.ctx, self.build, (SearchChunk("c", "Value 3", (), ("b",), (self.node.id,), ("e",)),))

    def test_scoped_candidate_snapshot_and_dangling_detection(self):
        snapshot = self.store.inspect_build(self.ctx, self.build)
        self.assertTrue(validate_graph(snapshot).valid)
        self.assertFalse(validate_graph(replace(snapshot, evidence=())).valid)
        self.assertFalse(validate_graph(replace(snapshot, manifest=None)).valid)
        foreign = mint_node(replace(self.scope, owner_scope="other"), "block", "b", {}, name="b")
        report = validate_graph(replace(snapshot, nodes=(self.node, foreign)))
        self.assertTrue(any("scope mismatch" in error for error in report.errors))
        with self.assertRaises(GraphNotFoundError):
            self.store.snapshot(self.ctx, GraphRef(self.scope))

    def test_reviewed_values_need_units(self):
        edge = make_edge(self.scope, self.node, "VALUE", literal=3, polarity=True,
                         evidence=(ClaimEvidence("e"),), extraction_version="1")
        self.store.add_claim(self.ctx, self.build, edge)
        self.store.set_claim_state(self.ctx, self.build, edge.id, "accepted", "validator")
        self.assertTrue(any("unit" in error for error in validate_graph(self.store.inspect_build(self.ctx, self.build)).errors))
        unit = self.store.add_node(self.ctx, self.build, mint_node(self.scope, "unit", "kg", {}, name="kg"))
        relation = make_edge(self.scope, self.node, "HAS_UNIT", object_node=unit, polarity=True,
                             evidence=(ClaimEvidence("e"),), extraction_version="1")
        self.store.add_claim(self.ctx, self.build, relation)
        self.store.set_claim_state(self.ctx, self.build, relation.id, "accepted", "validator")
        self.assertTrue(validate_graph(self.store.inspect_build(self.ctx, self.build)).valid)

    def test_cycle_only_for_reading_order(self):
        self.assertFalse(has_cycle((("a", "b"), ("b", "c"))))
        self.assertTrue(has_cycle((("a", "b"), ("b", "a"))))
        for kind, predicate in (("diagram_component", "FLOWS_TO"), ("block", "READING_ORDER")):
            first = self.store.add_node(self.ctx, self.build, mint_node(self.scope, kind, kind + "1", {}, name="1"))
            second = self.store.add_node(self.ctx, self.build, mint_node(self.scope, kind, kind + "2", {}, name="2"))
            for subject, target in ((first, second), (second, first)):
                edge = make_edge(self.scope, subject, predicate, object_node=target, polarity=True,
                                 evidence=(ClaimEvidence("e"),), extraction_version="1")
                self.store.add_claim(self.ctx, self.build, edge)
                self.store.set_claim_state(self.ctx, self.build, edge.id, "accepted", "validator")
            report = validate_graph(self.store.inspect_build(self.ctx, self.build))
            self.assertEqual(report.valid, kind == "diagram_component")

    def test_conflicts_and_disputed_claims(self):
        first = make_edge(self.scope, self.node, "VALUE", literal=3, polarity=True, qualifiers=("unitless",),
                          evidence=(ClaimEvidence("e"),), extraction_version="1")
        second = make_edge(self.scope, self.node, "VALUE", literal=4, polarity=True, qualifiers=("unitless",),
                           evidence=(ClaimEvidence("e"),), extraction_version="1")
        snapshot = self.store.inspect_build(self.ctx, self.build)
        corrupt = replace(snapshot, edges=(replace(first, status="accepted"), replace(second, status="accepted")))
        self.assertTrue(any("conflicting accepted" in error for error in validate_graph(corrupt).errors))
        quarantined = replace(snapshot, edges=(replace(first, status="disputed"),))
        report = validate_graph(quarantined)
        self.assertTrue(report.valid)
        self.assertTrue(any("disputed claim withheld" in warning for warning in report.warnings))

    def test_table_value_inherits_header_units_and_rejects_conflict(self):
        snapshot = self.store.inspect_build(self.ctx, self.build)
        cell = mint_node(self.scope, "cell", "cell", {}, name="value")
        column = mint_node(self.scope, "column", "header", {}, name="mass")
        kg = mint_node(self.scope, "unit", "kg", {}, name="kg")
        seconds = mint_node(self.scope, "unit", "seconds", {}, name="s")
        def edge(subject, predicate, *, target=None, literal=None, qualifiers=()):
            return replace(make_edge(self.scope, subject, predicate, object_node=target, literal=literal,
                                    polarity=True, qualifiers=qualifiers, evidence=(ClaimEvidence("e"),), extraction_version="1"), status="accepted")
        value = edge(cell, "VALUE", literal=0)
        header = edge(cell, "HAS_COLUMN_HEADER", target=column)
        unit = edge(column, "HAS_UNIT", target=kg)
        table = replace(snapshot, nodes=snapshot.nodes + (cell, column, kg, seconds), edges=(value, header, unit))
        self.assertTrue(validate_graph(table).valid)
        conflict = edge(cell, "HAS_UNIT", target=seconds)
        self.assertTrue(any("conflicting applicable units" in issue for issue in validate_graph(replace(table, edges=table.edges + (conflict,))).errors))
        conditional = edge(column, "HAS_UNIT", target=seconds, qualifiers=("alternate",))
        self.assertTrue(validate_graph(replace(table, edges=table.edges + (conditional,))).valid)
