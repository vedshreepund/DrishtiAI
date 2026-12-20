import unittest
from dataclasses import replace

from pipeline.contracts import Evidence, PdfLocation
from pipeline.graph.build import claims_conflict, make_edge, mint_node
from pipeline.graph.schema import ClaimEvidence, GraphConflictError, GraphIntegrityError, GraphNotFoundError
from pipeline.graph.store import SQLiteGraphStore
from test_graph_store import context, revision_spec


class ClaimStoreTests(unittest.TestCase):
    def setUp(self):
        self.store = SQLiteGraphStore()
        self.addCleanup(self.store.close)
        self.ctx = context()
        self.build = self.store.begin_revision(self.ctx, "lesson", revision_spec())
        self.scope = self.build.scope
        self.curve = self.store.add_node(self.ctx, self.build, mint_node(self.scope, "curve", "f", {}, name="f"))
        self.eq1 = self.store.add_node(self.ctx, self.build, mint_node(self.scope, "equation", "eq1", {}, name="f(x)"))
        self.eq2 = self.store.add_node(self.ctx, self.build, mint_node(self.scope, "equation", "eq2", {}, name="g(x)"))
        for name in ("e1", "e2", "e3"):
            candidate = Evidence(name, PdfLocation(1, "b"), self.scope.revision, "native", "1", "proposed", raw_text=name)
            self.store.add_evidence(self.ctx, self.build, candidate)

    def edge(self, target, source="e1", polarity=True):
        return make_edge(self.scope, self.curve, "DEFINED_BY", object_node=target, polarity=polarity,
                         evidence=(ClaimEvidence(source),), extraction_version="1")

    def test_claim_insertion_and_repeat_mentions(self):
        edge = self.edge(self.eq1)
        self.assertEqual(self.store.add_claim(self.ctx, self.build, edge).status, "proposed")
        updated = self.store.add_claim(self.ctx, self.build, self.edge(self.eq1, "e2"))
        self.assertEqual({link.evidence_id for link in updated.evidence}, {"e1", "e2"})
        self.assertEqual(len(self.store.attach_evidence(self.ctx, self.build, edge.id, (ClaimEvidence("e3"),)).evidence), 3)
        with self.assertRaises(GraphConflictError):
            self.store.attach_evidence(self.ctx, self.build, edge.id, (ClaimEvidence("e1", "contradicts"),))
        self.assertEqual(len(self.store.add_claim(self.ctx, self.build, edge).evidence), 3)

    def test_requires_referenced_evidence_and_separate_review(self):
        edge = self.edge(self.eq1, "missing")
        with self.assertRaises(GraphNotFoundError):
            self.store.add_claim(self.ctx, self.build, edge)
        edge = self.edge(self.eq1)
        with self.assertRaises(GraphIntegrityError):
            self.store.add_claim(self.ctx, self.build, replace(edge, status="accepted"))
        self.store.add_claim(self.ctx, self.build, edge)
        with self.assertRaises(GraphIntegrityError):
            self.store.set_claim_state(self.ctx, self.build, edge.id, "accepted", "validator")
        self.store.set_evidence_state(self.ctx, self.build, "e1", "accepted", "validator")
        self.assertEqual(self.store.set_claim_state(self.ctx, self.build, edge.id, "accepted", "validator").status, "accepted")
        disputed = self.store.attach_evidence(self.ctx, self.build, edge.id, (ClaimEvidence("e2", "contradicts"),))
        self.assertEqual(disputed.status, "disputed")
        with self.assertRaises(GraphIntegrityError):
            self.store.set_claim_state(self.ctx, self.build, edge.id, "accepted", "validator")
        self.store.set_evidence_state(self.ctx, self.build, "e2", "rejected", "validator")
        self.assertEqual(self.store.set_claim_state(self.ctx, self.build, edge.id, "accepted", "validator").status, "accepted")
        self.store.set_evidence_state(self.ctx, self.build, "e1", "disputed", "validator")
        self.assertEqual(self.store.add_claim(self.ctx, self.build, edge).status, "disputed")

    def test_conflicts_quarantine_both_candidates(self):
        first, second = self.edge(self.eq1), self.edge(self.eq2, "e2")
        self.assertTrue(claims_conflict(first, second))
        self.assertTrue(claims_conflict(first, self.edge(self.eq1, polarity=False)))
        self.assertFalse(claims_conflict(first, first))
        for edge, evidence in ((first, "e1"), (second, "e2")):
            self.store.add_claim(self.ctx, self.build, edge)
            self.store.set_evidence_state(self.ctx, self.build, evidence, "accepted", "validator")
        self.assertEqual(self.store.set_claim_state(self.ctx, self.build, first.id, "accepted", "validator").status, "accepted")
        self.assertEqual(self.store.set_claim_state(self.ctx, self.build, second.id, "accepted", "validator").status, "disputed")
        self.assertEqual(self.store.add_claim(self.ctx, self.build, first).status, "disputed")
        self.store.set_claim_state(self.ctx, self.build, second.id, "rejected", "validator")
        self.assertEqual(self.store.set_claim_state(self.ctx, self.build, first.id, "accepted", "validator").status, "accepted")

    def test_condition_and_cross_revision_constraints(self):
        edge = make_edge(self.scope, self.curve, "DEFINED_BY", object_node=self.eq1, polarity=True,
                         condition_ids=(self.eq2.id,), evidence=(ClaimEvidence("e1"),), extraction_version="1")
        with self.assertRaises(GraphIntegrityError):
            self.store.add_claim(self.ctx, self.build, edge)
        other = self.store.begin_revision(self.ctx, "lesson", revision_spec(rule_version="2"))
        with self.assertRaises(GraphIntegrityError):
            self.store.add_claim(self.ctx, other, self.edge(self.eq1))
