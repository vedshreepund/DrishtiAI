"""Revision-scoped SQLite graph storage with explicit write transactions."""

import json
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import replace
from os import PathLike
from threading import RLock
from time import time
from typing import Iterator, Protocol
from uuid import uuid4

from ..contracts import Evidence, Lesson, PdfLocation, RequestContext, record_dict, require_text, require_text_tuple
from ..errors import InputValidationError
from .build import claims_conflict, validate_relation
from .integrity import validate_graph as check_graph
from .schema import (Alias, BuildHandle, ClaimEvidence, DeletionReceipt, Edge, GraphConflictError, GraphError, GraphIntegrityError, GraphManifest, GraphNotFoundError,
                     GraphRef, GraphSnapshot, ManifestItem, Node, EvidenceState, RevisionScope, RevisionSpec, SearchChunk, ValidationReport, canonical_json, location_from_dict,
                     normalize_label, validate_location)

GRAPH_SCHEMA_VERSION = 1

_SCHEMA = """
CREATE TABLE IF NOT EXISTS revisions (
    owner_scope TEXT NOT NULL, lesson_id TEXT NOT NULL, revision TEXT NOT NULL,
    fingerprint TEXT NOT NULL, spec_json TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('building','complete','failed')),
    build_token TEXT NOT NULL, base_revision TEXT, generation INTEGER NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 0 CHECK(active IN (0,1)), manifest_json TEXT,
    created_at REAL NOT NULL,
    PRIMARY KEY(owner_scope, lesson_id, revision),
    CHECK(active = 0 OR status = 'complete')
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_revision
    ON revisions(owner_scope, lesson_id) WHERE active=1;
CREATE UNIQUE INDEX IF NOT EXISTS one_matching_complete
    ON revisions(owner_scope, lesson_id, fingerprint) WHERE status='complete';
CREATE UNIQUE INDEX IF NOT EXISTS one_matching_build
    ON revisions(owner_scope, lesson_id, fingerprint) WHERE status='building';

CREATE TABLE IF NOT EXISTS nodes (
    owner_scope TEXT NOT NULL, lesson_id TEXT NOT NULL, revision TEXT NOT NULL,
    node_id TEXT NOT NULL, kind TEXT NOT NULL, local_anchor TEXT NOT NULL,
    name TEXT NOT NULL, normalized_name TEXT NOT NULL, parent_id TEXT, item_id TEXT, visual_id TEXT,
    attributes_json TEXT NOT NULL,
    PRIMARY KEY(owner_scope, lesson_id, revision, node_id),
    FOREIGN KEY(owner_scope, lesson_id, revision) REFERENCES revisions ON DELETE CASCADE,
    FOREIGN KEY(owner_scope, lesson_id, revision, parent_id) REFERENCES nodes ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS node_labels
    ON nodes(owner_scope, lesson_id, revision, normalized_name);
CREATE INDEX IF NOT EXISTS node_items
    ON nodes(owner_scope, lesson_id, revision, item_id, visual_id);
CREATE TABLE IF NOT EXISTS aliases (
    owner_scope TEXT NOT NULL, lesson_id TEXT NOT NULL, revision TEXT NOT NULL,
    node_id TEXT NOT NULL, alias TEXT NOT NULL, normalized_alias TEXT NOT NULL,
    PRIMARY KEY(owner_scope, lesson_id, revision, node_id, alias),
    FOREIGN KEY(owner_scope, lesson_id, revision, node_id) REFERENCES nodes ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS alias_labels
    ON aliases(owner_scope, lesson_id, revision, normalized_alias);

CREATE TABLE IF NOT EXISTS evidence (
    owner_scope TEXT NOT NULL, lesson_id TEXT NOT NULL, revision TEXT NOT NULL,
    evidence_id TEXT NOT NULL, record_json TEXT NOT NULL,
    review_state TEXT NOT NULL CHECK(review_state IN ('proposed','accepted','disputed','rejected')),
    reviewer TEXT,
    PRIMARY KEY(owner_scope, lesson_id, revision, evidence_id),
    FOREIGN KEY(owner_scope, lesson_id, revision) REFERENCES revisions ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS edges (
    owner_scope TEXT NOT NULL, lesson_id TEXT NOT NULL, revision TEXT NOT NULL,
    edge_id TEXT NOT NULL, subject_id TEXT NOT NULL, predicate TEXT NOT NULL,
    object_id TEXT, literal_json TEXT, polarity INTEGER NOT NULL CHECK(polarity IN (0,1)),
    qualifiers_json TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('proposed','accepted','disputed','rejected')),
    extraction_version TEXT NOT NULL, reviewer TEXT,
    PRIMARY KEY(owner_scope, lesson_id, revision, edge_id),
    CHECK((object_id IS NULL) != (literal_json IS NULL)),
    FOREIGN KEY(owner_scope, lesson_id, revision) REFERENCES revisions ON DELETE CASCADE,
    FOREIGN KEY(owner_scope, lesson_id, revision, subject_id) REFERENCES nodes ON DELETE CASCADE,
    FOREIGN KEY(owner_scope, lesson_id, revision, object_id) REFERENCES nodes ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS outgoing_edges ON edges(owner_scope, lesson_id, revision, subject_id, predicate);
CREATE INDEX IF NOT EXISTS incoming_edges ON edges(owner_scope, lesson_id, revision, object_id, predicate);
CREATE TABLE IF NOT EXISTS claim_evidence (
    owner_scope TEXT NOT NULL, lesson_id TEXT NOT NULL, revision TEXT NOT NULL,
    edge_id TEXT NOT NULL, evidence_id TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('supports','contradicts')),
    PRIMARY KEY(owner_scope, lesson_id, revision, edge_id, evidence_id),
    FOREIGN KEY(owner_scope, lesson_id, revision, edge_id) REFERENCES edges ON DELETE CASCADE,
    FOREIGN KEY(owner_scope, lesson_id, revision, evidence_id) REFERENCES evidence ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS edge_conditions (
    owner_scope TEXT NOT NULL, lesson_id TEXT NOT NULL, revision TEXT NOT NULL,
    edge_id TEXT NOT NULL, condition_id TEXT NOT NULL,
    PRIMARY KEY(owner_scope, lesson_id, revision, edge_id, condition_id),
    FOREIGN KEY(owner_scope, lesson_id, revision, edge_id) REFERENCES edges ON DELETE CASCADE,
    FOREIGN KEY(owner_scope, lesson_id, revision, condition_id) REFERENCES nodes ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS search_chunks (
    owner_scope TEXT NOT NULL, lesson_id TEXT NOT NULL, revision TEXT NOT NULL,
    chunk_id TEXT NOT NULL, text TEXT NOT NULL, heading_path_json TEXT NOT NULL, item_ids_json TEXT NOT NULL,
    PRIMARY KEY(owner_scope, lesson_id, revision, chunk_id),
    FOREIGN KEY(owner_scope, lesson_id, revision) REFERENCES revisions ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS chunk_nodes (
    owner_scope TEXT NOT NULL, lesson_id TEXT NOT NULL, revision TEXT NOT NULL,
    chunk_id TEXT NOT NULL, node_id TEXT NOT NULL,
    PRIMARY KEY(owner_scope, lesson_id, revision, chunk_id, node_id),
    FOREIGN KEY(owner_scope, lesson_id, revision, chunk_id) REFERENCES search_chunks ON DELETE CASCADE,
    FOREIGN KEY(owner_scope, lesson_id, revision, node_id) REFERENCES nodes ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS chunk_evidence (
    owner_scope TEXT NOT NULL, lesson_id TEXT NOT NULL, revision TEXT NOT NULL,
    chunk_id TEXT NOT NULL, evidence_id TEXT NOT NULL,
    PRIMARY KEY(owner_scope, lesson_id, revision, chunk_id, evidence_id),
    FOREIGN KEY(owner_scope, lesson_id, revision, chunk_id) REFERENCES search_chunks ON DELETE CASCADE,
    FOREIGN KEY(owner_scope, lesson_id, revision, evidence_id) REFERENCES evidence ON DELETE CASCADE
);
"""

_SCOPE_WHERE = "owner_scope=? AND lesson_id=? AND revision=?"


class GraphStore(Protocol):
    """Storage boundary for scoped graph lifecycle and immutable revisions."""

    def begin_revision(self, context: RequestContext, lesson_id: str, spec: RevisionSpec) -> BuildHandle: ...
    def active_ref(self, context: RequestContext, lesson_id: str) -> GraphRef | None: ...
    def fail_revision(self, context: RequestContext, build: BuildHandle) -> None: ...
    def add_node(self, context: RequestContext, build: BuildHandle, node: Node) -> Node: ...
    def add_alias(self, context: RequestContext, build: BuildHandle, alias: Alias) -> Alias: ...
    def add_evidence(self, context: RequestContext, build: BuildHandle, evidence: Evidence) -> Evidence: ...
    def set_evidence_state(self, context: RequestContext, build: BuildHandle, evidence_id: str, state: EvidenceState, validator: str) -> Evidence: ...
    def add_claim(self, context: RequestContext, build: BuildHandle, edge: Edge) -> Edge: ...
    def attach_evidence(self, context: RequestContext, build: BuildHandle, edge_id: str, links: tuple[ClaimEvidence, ...]) -> Edge: ...
    def set_claim_state(self, context: RequestContext, build: BuildHandle, edge_id: str, state: EvidenceState, validator: str) -> Edge: ...
    def set_manifest(self, context: RequestContext, build: BuildHandle, manifest: GraphManifest) -> None: ...
    def index_chunks(self, context: RequestContext, build: BuildHandle, blocks: tuple[SearchChunk, ...]) -> None: ...
    def inspect_build(self, context: RequestContext, build: BuildHandle) -> GraphSnapshot: ...
    def snapshot(self, context: RequestContext, ref: GraphRef) -> GraphSnapshot: ...
    def validate_graph(self, context: RequestContext, build: BuildHandle) -> ValidationReport: ...
    def publish_revision(self, context: RequestContext, build: BuildHandle, report: ValidationReport | None = None) -> GraphRef: ...
    def get_evidence(self, context: RequestContext, ref: GraphRef, evidence_ids: tuple[str, ...]) -> tuple[Evidence, ...]: ...
    def delete_revision(self, context: RequestContext, ref: GraphRef) -> DeletionReceipt: ...


class SQLiteGraphStore:
    """Local SQLite implementation; all data access uses the revision composite key."""

    def __init__(self, database: str | PathLike[str] = ":memory:") -> None:
        """Open a database and initialize schema v1 with enforced composite foreign keys."""
        self._lock = RLock()
        try:
            self._db = sqlite3.connect(database, isolation_level=None, timeout=5, check_same_thread=False)
            self._db.row_factory = sqlite3.Row
            self._db.execute("PRAGMA foreign_keys=ON")
            version = self._db.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, GRAPH_SCHEMA_VERSION):
                raise GraphError(f"Unsupported graph database schema version {version}.")
            if version == 0:
                self._db.executescript(f"BEGIN IMMEDIATE;\n{_SCHEMA}\nPRAGMA user_version={GRAPH_SCHEMA_VERSION};\nCOMMIT;")
        except (sqlite3.Error, GraphError) as exc:
            if hasattr(self, "_db"):
                self._db.close()
            if isinstance(exc, GraphError):
                raise
            raise GraphError("Cannot initialize graph database.") from exc

    def close(self) -> None:
        """Release the connection after outstanding operations finish."""
        with self._lock:
            self._db.close()

    @contextmanager
    def _transaction(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        """Serialize connection access; roll back every failed operation."""
        with self._lock:
            try:
                self._db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield self._db
                self._db.commit()
            except BaseException as exc:
                if self._db.in_transaction:
                    self._db.rollback()
                if isinstance(exc, sqlite3.IntegrityError):
                    raise GraphIntegrityError("Graph database constraint failed.") from exc
                if isinstance(exc, sqlite3.Error):
                    raise GraphError("Graph database operation failed.") from exc
                raise

    @staticmethod
    def _authorize(context: RequestContext, scope: RevisionScope) -> None:
        """Authorize a composite revision scope before any SQL read or write."""
        if not isinstance(context, RequestContext) or not isinstance(scope, RevisionScope):
            raise InputValidationError("Graph operations require a RequestContext and revision scope.")
        context.require_lesson(scope.lesson_id, scope.owner_scope)

    @staticmethod
    def _revision_row(db: sqlite3.Connection, scope: RevisionScope) -> sqlite3.Row:
        """Load exactly one scoped revision or raise a typed missing-record error."""
        row = db.execute(f"SELECT * FROM revisions WHERE {_SCOPE_WHERE}", scope.key).fetchone()
        if row is None:
            raise GraphNotFoundError("Graph revision is unavailable.")
        return row

    def _require_build(self, db: sqlite3.Connection, context: RequestContext, build: BuildHandle) -> sqlite3.Row:
        """Check caller scope, handle token and mutable building status."""
        if not isinstance(build, BuildHandle):
            raise InputValidationError("Expected a graph build handle.")
        self._authorize(context, build.scope)
        row = self._revision_row(db, build.scope)
        if build.reused or row["status"] != "building" or row["build_token"] != build.token:
            raise GraphConflictError("Graph build is immutable or the handle is stale.")
        return row

    @staticmethod
    def _touch(db: sqlite3.Connection, scope: RevisionScope) -> None:
        """Invalidate any prior validation report after a build mutation."""
        db.execute(f"UPDATE revisions SET generation=generation+1 WHERE {_SCOPE_WHERE}", scope.key)

    def begin_revision(self, context: RequestContext, lesson_id: str, spec: RevisionSpec) -> BuildHandle:
        """Reuse only complete matching content or allocate a new isolated build."""
        if not isinstance(context, RequestContext) or not isinstance(spec, RevisionSpec):
            raise InputValidationError("Expected an authorised context and RevisionSpec.")
        context.require_lesson(lesson_id, context.owner_scope)
        if spec.language != context.language:
            raise InputValidationError("Revision language must match the caller context.")
        identity = (context.owner_scope, lesson_id)
        fingerprint = spec.fingerprint
        with self._transaction(write=True) as db:
            matched = db.execute("SELECT revision, build_token FROM revisions WHERE owner_scope=? AND lesson_id=? AND fingerprint=? AND status='complete'",
                                 (*identity, fingerprint)).fetchone()
            if matched is not None:
                return BuildHandle(RevisionScope(*identity, matched["revision"]), matched["build_token"], reused=True)
            if db.execute("SELECT 1 FROM revisions WHERE owner_scope=? AND lesson_id=? AND fingerprint=? AND status='building'",
                          (*identity, fingerprint)).fetchone() is not None:
                raise GraphConflictError("A matching graph build is already in progress.")
            active = db.execute("SELECT revision FROM revisions WHERE owner_scope=? AND lesson_id=? AND active=1", identity).fetchone()
            scope = RevisionScope(*identity, uuid4().hex)
            token = uuid4().hex
            db.execute("INSERT INTO revisions(owner_scope,lesson_id,revision,fingerprint,spec_json,status,build_token,base_revision,created_at) VALUES(?,?,?,?,?,'building',?,?,?)",
                       (*scope.key, fingerprint, canonical_json(record_dict(spec)), token, active["revision"] if active else None, time()))
            return BuildHandle(scope, token)

    def active_ref(self, context: RequestContext, lesson_id: str) -> GraphRef | None:
        """Return the currently active completed revision for an authorised lesson."""
        if not isinstance(context, RequestContext):
            raise InputValidationError("Expected an authorised context.")
        context.require_lesson(lesson_id, context.owner_scope)
        with self._transaction() as db:
            row = db.execute("SELECT revision FROM revisions WHERE owner_scope=? AND lesson_id=? AND active=1 AND status='complete'",
                             (context.owner_scope, lesson_id)).fetchone()
            return GraphRef(RevisionScope(context.owner_scope, lesson_id, row["revision"])) if row else None

    def fail_revision(self, context: RequestContext, build: BuildHandle) -> None:
        """Mark a failed build without altering any active published revision."""
        with self._transaction(write=True) as db:
            self._require_build(db, context, build)
            db.execute(f"UPDATE revisions SET status='failed' WHERE {_SCOPE_WHERE}", build.scope.key)

    @staticmethod
    def _node_from_row(scope: RevisionScope, row: sqlite3.Row) -> Node:
        """Decode an entity row into its validated scoped identity record."""
        return Node(scope, row["node_id"], row["kind"], row["local_anchor"], row["name"], row["parent_id"],
                    row["item_id"], row["visual_id"], row["attributes_json"])

    def _node(self, db: sqlite3.Connection, scope: RevisionScope, node_id: str) -> Node:
        """Read only the requested node within a previously authorised revision."""
        require_text(node_id, "node ID")
        row = db.execute(f"SELECT * FROM nodes WHERE {_SCOPE_WHERE} AND node_id=?", (*scope.key, node_id)).fetchone()
        if row is None:
            raise GraphNotFoundError("Node is unavailable in the graph revision.")
        return self._node_from_row(scope, row)

    def add_node(self, context: RequestContext, build: BuildHandle, node: Node) -> Node:
        """Insert a stable entity, reusing identical content and rejecting conflicting IDs."""
        with self._transaction(write=True) as db:
            self._require_build(db, context, build)
            scope = build.scope
            if not isinstance(node, Node) or node.scope != scope:
                raise GraphIntegrityError("Node must belong to the build revision.")
            row = db.execute(f"SELECT * FROM nodes WHERE {_SCOPE_WHERE} AND node_id=?", (*scope.key, node.id)).fetchone()
            if row is not None:
                if self._node_from_row(scope, row) != node:
                    raise GraphConflictError("Conflicting content for a stable node ID.")
                return node
            if node.parent_id is not None:
                self._node(db, scope, node.parent_id)
            db.execute("INSERT INTO nodes VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                       (*scope.key, node.id, node.kind, node.local_anchor, node.name, normalize_label(node.name),
                        node.parent_id, node.item_id, node.visual_id, node.attributes_json))
            self._touch(db, scope)
            return node

    def add_alias(self, context: RequestContext, build: BuildHandle, alias: Alias) -> Alias:
        """Persist an independent alias in the same revision as its existing entity."""
        with self._transaction(write=True) as db:
            self._require_build(db, context, build)
            if not isinstance(alias, Alias):
                raise InputValidationError("Expected a typed node alias.")
            self._node(db, build.scope, alias.node_id)
            cursor = db.execute("INSERT OR IGNORE INTO aliases VALUES(?,?,?,?,?,?)",
                                (*build.scope.key, alias.node_id, alias.text, normalize_label(alias.text)))
            if cursor.rowcount:
                self._touch(db, build.scope)
            return alias

    @staticmethod
    def _evidence_from_row(row: sqlite3.Row) -> Evidence:
        """Restore the typed location and review state from a persisted source record."""
        value = json.loads(row["record_json"])
        value["location"] = location_from_dict(value["location"])
        evidence = Evidence(**value)
        if evidence.review_state != row["review_state"] or evidence.id != row["evidence_id"]:
            raise GraphIntegrityError("Stored evidence metadata is inconsistent.")
        if evidence.review_state != "proposed" and not row["reviewer"]:
            raise GraphIntegrityError("Validated evidence lacks validation provenance.")
        return evidence

    def _evidence(self, db: sqlite3.Connection, scope: RevisionScope, evidence_id: str) -> Evidence:
        """Load one known evidence ID only from the authorised revision."""
        require_text(evidence_id, "evidence ID")
        row = db.execute(f"SELECT * FROM evidence WHERE {_SCOPE_WHERE} AND evidence_id=?", (*scope.key, evidence_id)).fetchone()
        if row is None:
            raise GraphNotFoundError("Evidence is unavailable in the graph revision.")
        return self._evidence_from_row(row)

    def add_evidence(self, context: RequestContext, build: BuildHandle, evidence: Evidence) -> Evidence:
        """Persist candidate evidence without accepting a provider-supplied state."""
        with self._transaction(write=True) as db:
            revision = self._require_build(db, context, build)
            scope = build.scope
            if not isinstance(evidence, Evidence) or evidence.source_revision != scope.revision:
                raise GraphIntegrityError("Evidence must use the build's source revision.")
            if evidence.review_state != "proposed":
                raise GraphIntegrityError("New evidence must be proposed; use separate validation.")
            spec = RevisionSpec(**json.loads(revision["spec_json"]))
            validate_location(spec, evidence.location)
            if spec.mode == "live" and evidence.extraction_method == "prepared_fixture":
                raise GraphIntegrityError("Prepared fixture evidence cannot enter a live revision.")
            if evidence.crop_ref is not None and not re.fullmatch(r"crop:[a-zA-Z0-9_-]{1,128}", evidence.crop_ref):
                raise GraphIntegrityError("Crop references must be opaque scoped crop IDs.")
            row = db.execute(f"SELECT * FROM evidence WHERE {_SCOPE_WHERE} AND evidence_id=?", (*scope.key, evidence.id)).fetchone()
            if row is not None:
                existing = self._evidence_from_row(row)
                if replace(existing, review_state="proposed") != evidence:
                    raise GraphConflictError("Conflicting content for the same evidence ID.")
                return existing
            db.execute("INSERT INTO evidence VALUES(?,?,?,?,?,?,NULL)",
                       (*scope.key, evidence.id, canonical_json(record_dict(evidence)), evidence.review_state))
            self._touch(db, scope)
            return evidence

    def set_evidence_state(self, context: RequestContext, build: BuildHandle, evidence_id: str,
                        state: EvidenceState, validator: str) -> Evidence:
        """Record a separate validation and invalidate affected accepted claims."""
        require_text(validator, "validator")
        if state not in ("accepted", "disputed", "rejected"):
            raise InputValidationError("Validation requires an accepted, disputed or rejected state.")
        with self._transaction(write=True) as db:
            self._require_build(db, context, build)
            scope = build.scope
            existing = self._evidence(db, scope, evidence_id)
            revised = replace(existing, review_state=state)
            db.execute(f"UPDATE evidence SET record_json=?, review_state=?, reviewer=? WHERE {_SCOPE_WHERE} AND evidence_id=?",
                       (canonical_json(record_dict(revised)), state, validator, *scope.key, evidence_id))
            # A supporting source changed state, or contradictory support became unresolved.
            db.execute(f"UPDATE edges SET status='disputed', reviewer=NULL WHERE {_SCOPE_WHERE} AND status='accepted' AND edge_id IN "
                       f"(SELECT edge_id FROM claim_evidence WHERE {_SCOPE_WHERE} AND evidence_id=? AND ((role='supports' AND ?!='accepted') OR (role='contradicts' AND ?!='rejected')))",
                       (*scope.key, *scope.key, evidence_id, state, state))
            self._touch(db, scope)
            return revised

    @staticmethod
    def _edge_from_row(db: sqlite3.Connection, scope: RevisionScope, row: sqlite3.Row) -> Edge:
        """Rehydrate one persisted relation and all its scoped evidence and conditions."""
        links = db.execute(f"SELECT evidence_id, role FROM claim_evidence WHERE {_SCOPE_WHERE} AND edge_id=? ORDER BY evidence_id",
                           (*scope.key, row["edge_id"])).fetchall()
        conditions = db.execute(f"SELECT condition_id FROM edge_conditions WHERE {_SCOPE_WHERE} AND edge_id=? ORDER BY condition_id",
                                (*scope.key, row["edge_id"])).fetchall()
        if row["status"] == "accepted" and not row["reviewer"]:
            raise GraphIntegrityError("Accepted claim lacks validation provenance.")
        return Edge(scope, row["edge_id"], row["subject_id"], row["predicate"], row["object_id"],
                    json.loads(row["literal_json"]) if row["literal_json"] is not None else None,
                    bool(row["polarity"]), tuple(json.loads(row["qualifiers_json"])),
                    tuple(condition["condition_id"] for condition in conditions),
                    tuple(ClaimEvidence(link["evidence_id"], link["role"]) for link in links),
                    row["status"], row["extraction_version"])

    def _edge(self, db: sqlite3.Connection, scope: RevisionScope, edge_id: str) -> Edge:
        """Load a claim and its source links from one scoped graph."""
        require_text(edge_id, "claim ID")
        row = db.execute(f"SELECT * FROM edges WHERE {_SCOPE_WHERE} AND edge_id=?", (*scope.key, edge_id)).fetchone()
        if row is None:
            raise GraphNotFoundError("Claim is unavailable in the graph revision.")
        return self._edge_from_row(db, scope, row)

    def _merge_claim_evidence(self, db: sqlite3.Connection, edge: Edge, links: tuple[ClaimEvidence, ...]) -> bool:
        """Attach all valid new evidence links atomically and report whether content changed."""
        if type(links) is not tuple or not links or any(not isinstance(link, ClaimEvidence) for link in links):
            raise InputValidationError("Expected non-empty typed claim evidence links.")
        scope = edge.scope
        existing = {link.evidence_id: link.role for link in edge.evidence}
        changes = []
        for link in links:
            evidence = self._evidence(db, scope, link.evidence_id)
            if link.evidence_id in existing and existing[link.evidence_id] != link.role:
                raise GraphConflictError("The same evidence cannot both support and contradict a claim.")
            if link.evidence_id not in existing:
                changes.append((link, evidence))
                existing[link.evidence_id] = link.role
        for link, evidence in changes:
            db.execute("INSERT INTO claim_evidence VALUES(?,?,?,?,?,?)", (*scope.key, edge.id, link.evidence_id, link.role))
            if edge.status == "accepted" and link.role == "contradicts" and evidence.review_state != "rejected":
                db.execute(f"UPDATE edges SET status='disputed', reviewer=NULL WHERE {_SCOPE_WHERE} AND edge_id=?", (*scope.key, edge.id))
        return bool(changes)

    def add_claim(self, context: RequestContext, build: BuildHandle, edge: Edge) -> Edge:
        """Persist a proposed typed claim and merge repeated evidence mentions safely."""
        with self._transaction(write=True) as db:
            self._require_build(db, context, build)
            scope = build.scope
            if not isinstance(edge, Edge) or edge.scope != scope or edge.status != "proposed":
                raise GraphIntegrityError("New claims must be proposed and scoped to the build.")
            subject = self._node(db, scope, edge.subject_id)
            target = self._node(db, scope, edge.object_id) if edge.object_id is not None else None
            validate_relation(subject.kind, edge.predicate, target.kind if target else None, edge.literal)
            for condition_id in edge.condition_ids:
                if self._node(db, scope, condition_id).kind not in ("condition", "footnote"):
                    raise GraphIntegrityError("Claim conditions must reference condition or footnote nodes.")
            if not any(link.role == "supports" for link in edge.evidence):
                raise GraphIntegrityError("A proposed claim needs at least one supporting evidence reference.")
            row = db.execute(f"SELECT * FROM edges WHERE {_SCOPE_WHERE} AND edge_id=?", (*scope.key, edge.id)).fetchone()
            if row is not None:
                existing = self._edge_from_row(db, scope, row)
                incoming = replace(edge, qualifiers=tuple(sorted(edge.qualifiers)), condition_ids=tuple(sorted(edge.condition_ids)),
                                   status=existing.status, evidence=existing.evidence)
                if incoming != existing:
                    raise GraphConflictError("Conflicting claim definition for a stable claim ID.")
                if self._merge_claim_evidence(db, existing, edge.evidence):
                    self._touch(db, scope)
                return self._edge(db, scope, edge.id)
            for link in edge.evidence:
                self._evidence(db, scope, link.evidence_id)
            db.execute("INSERT INTO edges VALUES(?,?,?,?,?,?,?,?,?,?,?,?,NULL)",
                       (*scope.key, edge.id, edge.subject_id, edge.predicate, edge.object_id,
                        canonical_json(edge.literal) if edge.literal is not None else None, int(edge.polarity),
                        canonical_json(sorted(edge.qualifiers)), edge.status, edge.extraction_version))
            db.executemany("INSERT INTO claim_evidence VALUES(?,?,?,?,?,?)",
                           [(*scope.key, edge.id, link.evidence_id, link.role) for link in edge.evidence])
            db.executemany("INSERT INTO edge_conditions VALUES(?,?,?,?,?)",
                           [(*scope.key, edge.id, condition_id) for condition_id in edge.condition_ids])
            self._touch(db, scope)
            return self._edge(db, scope, edge.id)

    def attach_evidence(self, context: RequestContext, build: BuildHandle, edge_id: str,
                        links: tuple[ClaimEvidence, ...]) -> Edge:
        """Add further source mentions without replacing previous claim evidence."""
        with self._transaction(write=True) as db:
            self._require_build(db, context, build)
            edge = self._edge(db, build.scope, edge_id)
            if self._merge_claim_evidence(db, edge, links):
                self._touch(db, build.scope)
            return self._edge(db, build.scope, edge_id)

    def set_claim_state(self, context: RequestContext, build: BuildHandle, edge_id: str,
                     state: EvidenceState, validator: str) -> Edge:
        """Validate a claim separately, quarantining conflicting accepted facts."""
        require_text(validator, "validator")
        if state not in ("accepted", "disputed", "rejected"):
            raise InputValidationError("Invalid trusted claim review state.")
        with self._transaction(write=True) as db:
            self._require_build(db, context, build)
            scope = build.scope
            edge = self._edge(db, scope, edge_id)
            if state == "accepted":
                sources = [(link, self._evidence(db, scope, link.evidence_id)) for link in edge.evidence]
                if not any(link.role == "supports" and evidence.review_state == "accepted" for link, evidence in sources):
                    raise GraphIntegrityError("Accepted claims require independently accepted supporting evidence.")
                if any(link.role == "contradicts" and evidence.review_state != "rejected" for link, evidence in sources):
                    raise GraphIntegrityError("Unresolved contradictory evidence prevents claim acceptance.")
                rows = db.execute(f"SELECT * FROM edges WHERE {_SCOPE_WHERE} AND subject_id=? AND predicate=? AND status IN ('accepted','disputed') AND edge_id!=?",
                                  (*scope.key, edge.subject_id, edge.predicate, edge.id)).fetchall()
                conflicts = [self._edge_from_row(db, scope, row) for row in rows]
                conflicts = [other for other in conflicts if claims_conflict(edge, other)]
                if conflicts:
                    state = "disputed"
                    for other in conflicts:
                        if other.status == "accepted":
                            db.execute(f"UPDATE edges SET status='disputed', reviewer=NULL WHERE {_SCOPE_WHERE} AND edge_id=?", (*scope.key, other.id))
            db.execute(f"UPDATE edges SET status=?, reviewer=? WHERE {_SCOPE_WHERE} AND edge_id=?",
                       (state, validator, *scope.key, edge_id))
            self._touch(db, scope)
            return self._edge(db, scope, edge_id)

    @staticmethod
    def _manifest_from_row(row: sqlite3.Row) -> GraphManifest | None:
        """Restore the typed navigation manifest from a revision row."""
        if row["manifest_json"] is None:
            return None
        value = json.loads(row["manifest_json"])
        items = tuple(ManifestItem(item["id"], location_from_dict(item["location"]), item["visual_id"])
                      for item in value["items"])
        lesson = Lesson.from_record(value["lesson"]) if value.get("lesson") is not None else None
        return GraphManifest(items, value["coverage"], tuple(value["warnings"]), lesson)

    def set_manifest(self, context: RequestContext, build: BuildHandle, manifest: GraphManifest) -> None:
        """Stage a source-specific ordered navigation manifest for atomic publication."""
        if not isinstance(manifest, GraphManifest):
            raise InputValidationError("Expected a typed graph manifest.")
        with self._transaction(write=True) as db:
            row = self._require_build(db, context, build)
            spec = RevisionSpec(**json.loads(row["spec_json"]))
            lesson = manifest.lesson
            if lesson is not None:
                identity = (lesson.owner_scope, lesson.lesson_id, lesson.revision)
                if (identity != build.scope.key or lesson.graph_revision != build.scope.revision
                        or spec.mode != "live" or lesson.source_type != spec.source_type
                        or lesson.language != spec.language or lesson.analysis_version != spec.analysis_version
                        or (lesson.pages is not None and len(lesson.pages) != spec.page_count)
                        or (lesson.duration_ms is not None and lesson.duration_ms != spec.duration_ms)):
                    raise GraphIntegrityError("Stored lesson does not match its authorised graph revision.")
            positions = []
            for item in manifest.items:
                validate_location(spec, item.location)
                positions.append(item.location.page if isinstance(item.location, PdfLocation) else item.location.time_ms)
            if positions != sorted(positions):
                raise GraphIntegrityError("Manifest items must follow physical page or video order.")
            all_pages = spec.source_type != "pdf" or len(set(positions)) == spec.page_count
            if (not manifest.items or not all_pages or manifest.coverage < 1) and not manifest.warnings:
                raise GraphIntegrityError("Incomplete navigation coverage must include a warning.")
            if (not manifest.items or not all_pages) and manifest.coverage == 1:
                raise GraphIntegrityError("Incomplete navigation cannot declare full coverage.")
            encoded = canonical_json(record_dict(manifest))
            if row["manifest_json"] != encoded:
                db.execute(f"UPDATE revisions SET manifest_json=? WHERE {_SCOPE_WHERE}", (encoded, *build.scope.key))
                self._touch(db, build.scope)

    @staticmethod
    def _chunk_from_row(db: sqlite3.Connection, scope: RevisionScope, row: sqlite3.Row) -> SearchChunk:
        """Decode an indexed complete text group and its scoped relation links."""
        nodes = db.execute(f"SELECT node_id FROM chunk_nodes WHERE {_SCOPE_WHERE} AND chunk_id=? ORDER BY node_id",
                           (*scope.key, row["chunk_id"])).fetchall()
        evidence = db.execute(f"SELECT evidence_id FROM chunk_evidence WHERE {_SCOPE_WHERE} AND chunk_id=? ORDER BY evidence_id",
                              (*scope.key, row["chunk_id"])).fetchall()
        return SearchChunk(row["chunk_id"], row["text"], tuple(json.loads(row["heading_path_json"])),
                           tuple(json.loads(row["item_ids_json"])), tuple(item["node_id"] for item in nodes),
                           tuple(item["evidence_id"] for item in evidence))

    def index_chunks(self, context: RequestContext, build: BuildHandle, blocks: tuple[SearchChunk, ...]) -> None:
        """Index intact source groups, rejecting dangling references or conflicting IDs atomically."""
        if type(blocks) is not tuple or any(not isinstance(block, SearchChunk) for block in blocks):
            raise InputValidationError("Expected typed search chunks.")
        with self._transaction(write=True) as db:
            row = self._require_build(db, context, build)
            scope = build.scope
            manifest = self._manifest_from_row(row)
            if manifest is None:
                raise GraphIntegrityError("Set the navigation manifest before indexing chunks.")
            item_ids = {item.id for item in manifest.items}
            changed = False
            for chunk in blocks:
                if not set(chunk.item_ids) <= item_ids:
                    raise GraphIntegrityError("Search chunk references an unknown navigation item.")
                for node_id in chunk.node_ids:
                    self._node(db, scope, node_id)
                for evidence_id in chunk.evidence_ids:
                    self._evidence(db, scope, evidence_id)
                previous = db.execute(f"SELECT * FROM search_chunks WHERE {_SCOPE_WHERE} AND chunk_id=?", (*scope.key, chunk.id)).fetchone()
                normalized = replace(chunk, node_ids=tuple(sorted(chunk.node_ids)), evidence_ids=tuple(sorted(chunk.evidence_ids)))
                if previous is not None:
                    if self._chunk_from_row(db, scope, previous) != normalized:
                        raise GraphConflictError("Conflicting content for the same search chunk ID.")
                    continue
                db.execute("INSERT INTO search_chunks VALUES(?,?,?,?,?,?,?)",
                           (*scope.key, chunk.id, chunk.text, canonical_json(chunk.heading_path), canonical_json(chunk.item_ids)))
                db.executemany("INSERT INTO chunk_nodes VALUES(?,?,?,?,?)",
                               [(*scope.key, chunk.id, node_id) for node_id in chunk.node_ids])
                db.executemany("INSERT INTO chunk_evidence VALUES(?,?,?,?,?)",
                               [(*scope.key, chunk.id, evidence_id) for evidence_id in chunk.evidence_ids])
                changed = True
            if changed:
                self._touch(db, scope)

    def _snapshot(self, db: sqlite3.Connection, scope: RevisionScope, row: sqlite3.Row) -> GraphSnapshot:
        """Read all candidate records in a consistent transaction scoped to a single revision."""
        nodes = db.execute(f"SELECT * FROM nodes WHERE {_SCOPE_WHERE} ORDER BY node_id", scope.key).fetchall()
        aliases = db.execute(f"SELECT node_id, alias FROM aliases WHERE {_SCOPE_WHERE} ORDER BY node_id, alias", scope.key).fetchall()
        evidence = db.execute(f"SELECT * FROM evidence WHERE {_SCOPE_WHERE} ORDER BY evidence_id", scope.key).fetchall()
        edges = db.execute(f"SELECT * FROM edges WHERE {_SCOPE_WHERE} ORDER BY edge_id", scope.key).fetchall()
        chunks = db.execute(f"SELECT * FROM search_chunks WHERE {_SCOPE_WHERE} ORDER BY chunk_id", scope.key).fetchall()
        return GraphSnapshot(GraphRef(scope), RevisionSpec(**json.loads(row["spec_json"])), row["generation"],
                             tuple(self._node_from_row(scope, node) for node in nodes),
                             tuple(Alias(alias["node_id"], alias["alias"]) for alias in aliases),
                             tuple(self._evidence_from_row(item) for item in evidence),
                             tuple(self._edge_from_row(db, scope, edge) for edge in edges),
                             tuple(self._chunk_from_row(db, scope, chunk) for chunk in chunks),
                             self._manifest_from_row(row))

    def inspect_build(self, context: RequestContext, build: BuildHandle) -> GraphSnapshot:
        """Inspect an authorised mutable candidate for validation and review."""
        with self._transaction() as db:
            row = self._require_build(db, context, build)
            return self._snapshot(db, build.scope, row)

    def snapshot(self, context: RequestContext, ref: GraphRef) -> GraphSnapshot:
        """Read one authorised completed revision, including a pinned inactive revision."""
        if not isinstance(ref, GraphRef):
            raise InputValidationError("Expected a graph reference.")
        self._authorize(context, ref.scope)
        with self._transaction() as db:
            row = self._revision_row(db, ref.scope)
            if row["status"] != "complete":
                raise GraphNotFoundError("Graph revision has not been published.")
            return self._snapshot(db, ref.scope, row)

    def validate_graph(self, context: RequestContext, build: BuildHandle) -> ValidationReport:
        """Inspect a consistent authorised build generation for publication readiness."""
        return check_graph(self.inspect_build(context, build))

    def publish_revision(self, context: RequestContext, build: BuildHandle,
                         report: ValidationReport | None = None) -> GraphRef:
        """Revalidate and atomically activate a complete revision, without superseding newer builds."""
        if not isinstance(build, BuildHandle):
            raise InputValidationError("Expected a graph build handle.")
        self._authorize(context, build.scope)
        scope = build.scope
        with self._transaction(write=True) as db:
            row = self._revision_row(db, scope)
            if build.reused or row["status"] == "complete":
                if row["status"] != "complete" or row["build_token"] != build.token:
                    raise GraphConflictError("Reused revision is no longer available.")
                if not build.reused and (not isinstance(report, ValidationReport) or report.scope != scope
                                         or report.generation != row["generation"] or not report.valid):
                    raise GraphConflictError("Completed publication retry requires its original validation report.")
                return GraphRef(scope)
            row = self._require_build(db, context, build)
            if not isinstance(report, ValidationReport) or report.scope != scope or report.generation != row["generation"]:
                raise GraphConflictError("Graph validation report is missing or stale.")
            current = check_graph(self._snapshot(db, scope, row))
            if not current.valid or report != current:
                raise GraphIntegrityError("Graph failed publication integrity validation.")
            active = db.execute("SELECT revision FROM revisions WHERE owner_scope=? AND lesson_id=? AND active=1",
                                (scope.owner_scope, scope.lesson_id)).fetchone()
            if (active["revision"] if active else None) != row["base_revision"]:
                raise GraphConflictError("Another revision became active during this build.")
            db.execute("UPDATE revisions SET active=0 WHERE owner_scope=? AND lesson_id=? AND active=1",
                       (scope.owner_scope, scope.lesson_id))
            db.execute(f"UPDATE revisions SET status='complete', active=1 WHERE {_SCOPE_WHERE}", scope.key)
            return GraphRef(scope)

    def get_evidence(self, context: RequestContext, ref: GraphRef, evidence_ids: tuple[str, ...]) -> tuple[Evidence, ...]:
        """Read requested source records, including explicit review state, from one published revision."""
        if not isinstance(ref, GraphRef):
            raise InputValidationError("Expected a graph reference.")
        self._authorize(context, ref.scope)
        require_text_tuple(evidence_ids, "evidence IDs")
        with self._transaction() as db:
            if self._revision_row(db, ref.scope)["status"] != "complete":
                raise GraphNotFoundError("Graph revision has not been published.")
            return tuple(self._evidence(db, ref.scope, evidence_id) for evidence_id in evidence_ids)

    def delete_revision(self, context: RequestContext, ref: GraphRef) -> DeletionReceipt:
        """Revoke the revision and cascade all graph/index references in one transaction."""
        if not isinstance(ref, GraphRef):
            raise InputValidationError("Expected a graph reference.")
        self._authorize(context, ref.scope)
        with self._transaction(write=True) as db:
            scope = ref.scope
            rows = db.execute(f"SELECT * FROM evidence WHERE {_SCOPE_WHERE}", scope.key).fetchall()
            crops = {item.crop_ref for item in (self._evidence_from_row(row) for row in rows) if item.crop_ref is not None}
            deleted = db.execute(f"DELETE FROM revisions WHERE {_SCOPE_WHERE}", scope.key).rowcount > 0
            return DeletionReceipt(ref, deleted, tuple(sorted(crops)))
