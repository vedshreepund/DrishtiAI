"""Scoped entity resolution, bounded graph traversal and lexical evidence retrieval."""

import re
from collections import defaultdict, deque
from collections.abc import Callable
from dataclasses import dataclass, replace
from math import isfinite
from typing import Literal, Protocol

from ..contracts import Evidence, Focus, PdfLocation, RequestContext, VideoLocation, require_integer, require_text, require_text_tuple
from ..errors import InputValidationError
from .build import relation_rule
from .schema import Edge, GraphIntegrityError, GraphRef, GraphSnapshot, Node, SearchChunk, normalize_label
from .store import GraphStore


@dataclass(frozen=True, slots=True)
class AnchorCandidate:
    node_id: str
    score: int
    reason: str


@dataclass(frozen=True, slots=True)
class AnchorResult:
    candidates: tuple[AnchorCandidate, ...]
    ambiguous: bool


@dataclass(frozen=True, slots=True)
class ExcludedClaim:
    claim_id: str
    reason: str


@dataclass(frozen=True, slots=True)
class TraversalResult:
    nodes: tuple[Node, ...]
    claims: tuple[Edge, ...]
    evidence: tuple[Evidence, ...]
    excluded: tuple[ExcludedClaim, ...]
    warnings: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RetrievalConstraints:
    """Explicit limits for candidate chunks, graph hops, nodes, claims and evidence."""

    allowed_edges: tuple[str, ...] = ()
    depth: int = 2
    node_cap: int = 40
    claim_cap: int = 80
    evidence_cap: int = 160
    chunk_cap: int = 8

    def __post_init__(self) -> None:
        require_text_tuple(self.allowed_edges, "allowed predicates")
        for predicate in self.allowed_edges:
            relation_rule(predicate)
        require_integer(self.depth, "depth")
        for name in ("node_cap", "claim_cap", "evidence_cap", "chunk_cap"):
            require_integer(getattr(self, name), name, 1)


@dataclass(frozen=True, slots=True)
class EvidenceBundle:
    """Ranked local candidates and accepted graph support for a pinned question."""

    ref: GraphRef
    anchors: AnchorResult
    chunks: tuple[SearchChunk, ...]
    graph: TraversalResult


class SemanticScorer(Protocol):
    """Optional relevance adapter; it can rank only authorised, eligible chunks."""

    def score(self, query: str, candidates: tuple[SearchChunk, ...],
              context: RequestContext) -> dict[str, float]: ...


def validate_focus(snapshot: GraphSnapshot, focus: Focus) -> None:
    """Reject stale, mismatched or unknown navigation selections before retrieval."""
    if not isinstance(focus, Focus) or focus.lesson_id != snapshot.ref.scope.lesson_id or focus.revision != snapshot.ref.scope.revision:
        raise GraphIntegrityError("Focus does not match the pinned graph revision.")
    manifest = snapshot.manifest
    item = next((item for item in manifest.items if item.id == focus.item_id), None) if manifest else None
    if item is None or (focus.visual_id is not None and focus.visual_id != item.visual_id):
        raise GraphIntegrityError("Focus item or visual is unavailable in this revision.")
    if isinstance(item.location, PdfLocation) and isinstance(focus.location, PdfLocation):
        if (item.location.page, item.location.block_id) != (focus.location.page, focus.location.block_id):
            raise GraphIntegrityError("Focus location does not match the PDF item.")
        if focus.location.bbox is not None and focus.location.bbox != item.location.bbox:
            raise GraphIntegrityError("Focus bounding box is not a recorded item anchor.")
    elif isinstance(item.location, VideoLocation) and isinstance(focus.location, VideoLocation):
        next_time = min((entry.location.time_ms for entry in manifest.items if isinstance(entry.location, VideoLocation)
                         and entry.location.time_ms > item.location.time_ms), default=snapshot.spec.duration_ms)
        upper = min(next_time, item.location.end_ms) if item.location.end_ms is not None else next_time
        if (focus.location.time_ms < item.location.time_ms or focus.location.time_ms >= next_time
                or (item.location.end_ms is not None and focus.location.time_ms > item.location.end_ms)
                or (focus.location.end_ms is not None and focus.location.end_ms > upper)):
            raise GraphIntegrityError("Focus time does not match the pinned video state.")
    else:
        raise GraphIntegrityError("Focus source type does not match the graph.")


def anchor_candidates(snapshot: GraphSnapshot, focus: Focus, mention: str) -> AnchorResult:
    """Rank exact aliases, labels and local focus; report ties instead of guessing."""
    validate_focus(snapshot, focus)
    normalized = normalize_label(mention)
    nodes = {node.id: node for node in snapshot.nodes}
    available = visible_node_ids(snapshot, focus.location.time_ms if isinstance(focus.location, VideoLocation) else None)
    aliases = defaultdict(list)
    for alias in snapshot.aliases:
        aliases[alias.node_id].append(alias.text)
    selected_item = next(item for item in snapshot.manifest.items if item.id == focus.item_id)
    selected_visual = focus.visual_id if focus.visual_id is not None else selected_item.visual_id
    focus_nodes = {node.id for node in snapshot.nodes if node.item_id == focus.item_id or
                   (selected_visual is not None and node.visual_id == selected_visual)}
    local_parents = set()
    for node_id in focus_nodes:
        parent = nodes[node_id].parent_id
        if parent is not None:
            local_parents.add(parent)
    deictic = normalized in {"this", "this one", "this curve", "this line", "this function", "this graph", "it",
                             "selected", "selected curve", "current", "here"}
    candidates = []
    for node in snapshot.nodes:
        if node.id not in available:
            continue
        labels = [node.name, node.local_anchor, *aliases[node.id]]
        if node.visual_id is not None:
            labels.append(node.visual_id)
        if deictic:
            if node.id not in focus_nodes:
                continue
            score = 100 + (20 if node.visual_id is not None and node.visual_id == selected_visual else 0)
            reason = "selected visual" if score > 100 else "selected item"
        elif mention in labels:
            score, reason = 100, "exact label or alias"
        elif normalized in {normalize_label(label) for label in labels}:
            score, reason = 90, "normalized label or alias"
        else:
            continue
        if not deictic:
            if node.id in focus_nodes:
                score += 20
                reason += "; selected item"
            elif node.parent_id in local_parents or node.id in local_parents:
                score += 10
                reason += "; local parent"
        candidates.append(AnchorCandidate(node.id, score, reason))
    ordered = tuple(sorted(candidates, key=lambda item: (-item.score, item.node_id)))
    ambiguous = len(ordered) > 1 and ordered[0].score == ordered[1].score
    return AnchorResult(ordered, ambiguous)


def evidence_available(evidence: Evidence, max_time_ms: int | None = None) -> bool:
    """Allow only independently accepted evidence within a pinned video time if provided."""
    if evidence.review_state != "accepted":
        return False
    if max_time_ms is not None and isinstance(evidence.location, VideoLocation):
        return evidence.location.time_ms <= max_time_ms and (evidence.location.end_ms is None or evidence.location.end_ms <= max_time_ms)
    return True


def visible_node_ids(snapshot: GraphSnapshot, max_time_ms: int | None) -> set[str]:
    """Restrict video nodes to observed anchors or independently supported earlier facts."""
    nodes = {node.id: node for node in snapshot.nodes}
    if max_time_ms is None:
        return set(nodes)
    items = {item.id: item for item in snapshot.manifest.items} if snapshot.manifest else {}
    visuals = defaultdict(list)
    for item in items.values():
        if item.visual_id is not None:
            visuals[item.visual_id].append(item.location)
    evidence = {item.id for item in snapshot.evidence if evidence_available(item, max_time_ms)}
    supported = set()
    for edge in snapshot.edges:
        if edge.status == "accepted" and any(link.role == "supports" and link.evidence_id in evidence for link in edge.evidence):
            supported.update(node_id for node_id in (edge.subject_id, edge.object_id, *edge.condition_ids) if node_id is not None)
    for chunk in snapshot.chunks:
        if set(chunk.evidence_ids) <= evidence:
            supported.update(chunk.node_ids)
    visible = set()
    for node in snapshot.nodes:
        cursor = node
        visited = set()
        anchors = []
        while cursor is not None and cursor.id not in visited:
            visited.add(cursor.id)
            if cursor.item_id in items:
                anchors = [items[cursor.item_id].location]
                break
            if cursor.visual_id in visuals:
                anchors = visuals[cursor.visual_id]
                break
            cursor = nodes.get(cursor.parent_id)
        if anchors:
            if any(isinstance(anchor, VideoLocation) and anchor.time_ms <= max_time_ms for anchor in anchors):
                visible.add(node.id)
        elif node.id in supported:
            visible.add(node.id)
    return visible


def traverse(snapshot: GraphSnapshot, seeds: tuple[str, ...], *, constraints: RetrievalConstraints = RetrievalConstraints(),
             direction: Literal["outgoing", "incoming", "both"] = "both", max_time_ms: int | None = None) -> TraversalResult:
    """Follow validated directed relations with strict caps and mandatory conditions/source support."""
    require_text_tuple(seeds, "seed node IDs")
    if direction not in ("outgoing", "incoming", "both") or not isinstance(constraints, RetrievalConstraints):
        raise InputValidationError("Invalid graph traversal constraints.")
    if max_time_ms is not None:
        require_integer(max_time_ms, "max_time_ms")
    nodes = {node.id: node for node in snapshot.nodes}
    evidence = {item.id: item for item in snapshot.evidence}
    if not set(seeds) <= nodes.keys():
        raise GraphIntegrityError("Traversal seed is unavailable in the pinned revision.")
    visible = visible_node_ids(snapshot, max_time_ms)
    eligible_seeds = tuple(node_id for node_id in seeds if node_id in visible)
    adjacency = defaultdict(list)
    allowed = set(constraints.allowed_edges)
    for edge in sorted(snapshot.edges, key=lambda item: item.id):
        if allowed and edge.predicate not in allowed:
            continue
        if direction in ("outgoing", "both"):
            adjacency[edge.subject_id].append(edge)
        if direction in ("incoming", "both") and edge.object_id is not None and edge.object_id != edge.subject_id:
            adjacency[edge.object_id].append(edge)
    selected_nodes = dict.fromkeys(eligible_seeds[:constraints.node_cap])
    queue = deque((node_id, 0) for node_id in selected_nodes)
    selected_edges = {}
    selected_evidence = {}
    excluded = {}
    warnings = set()
    if len(eligible_seeds) != len(seeds):
        warnings.add("future or unsupported video seed withheld")
    if len(eligible_seeds) > constraints.node_cap:
        warnings.add("node cap truncated seed candidates")
    while queue:
        node_id, distance = queue.popleft()
        for edge in adjacency[node_id]:
            if edge.id in selected_edges or edge.id in excluded:
                continue
            if edge.status != "accepted":
                excluded[edge.id] = f"claim {edge.status}"
                continue
            supporting = {link.evidence_id for link in edge.evidence if link.role == "supports" and
                          link.evidence_id in evidence and evidence_available(evidence[link.evidence_id], max_time_ms)}
            contrary = any(link.role == "contradicts" and (link.evidence_id not in evidence or evidence[link.evidence_id].review_state != "rejected")
                           for link in edge.evidence)
            if not supporting or contrary:
                excluded[edge.id] = "insufficient accepted support, contrary evidence or future source location"
                continue
            endpoint_ids = tuple(node for node in (edge.subject_id, edge.object_id) if node is not None)
            new_endpoints = set(endpoint_ids) - selected_nodes.keys()
            if new_endpoints and not edge.polarity:
                excluded[edge.id] = "negative relation cannot establish a traversal path"
                continue
            if new_endpoints and distance >= constraints.depth:
                warnings.add("graph depth cap reached")
                continue
            required = dict.fromkeys((*endpoint_ids, *edge.condition_ids))
            if not required.keys() <= nodes.keys():
                excluded[edge.id] = "missing claim endpoint or qualifying condition"
                continue
            if not required.keys() <= visible:
                excluded[edge.id] = "claim includes future or unsupported video state"
                continue
            if len(selected_nodes.keys() | required.keys()) > constraints.node_cap:
                warnings.add("node cap prevented a complete relation and its conditions")
                continue
            if len(selected_edges) >= constraints.claim_cap:
                warnings.add("claim cap reached")
                continue
            if len(selected_evidence.keys() | supporting) > constraints.evidence_cap:
                warnings.add("evidence cap prevented a fully supported relation")
                continue
            # Return only the validated supporting links actually made available to this turn.
            selected_edges[edge.id] = replace(edge, evidence=tuple(link for link in edge.evidence if link.evidence_id in supporting))
            for item in required:
                if item not in selected_nodes:
                    selected_nodes[item] = None
                    queue.append((item, distance + (1 if item in new_endpoints else 0)))
            for evidence_id in sorted(supporting):
                selected_evidence[evidence_id] = evidence[evidence_id]
    return TraversalResult(tuple(nodes[node_id] for node_id in selected_nodes), tuple(selected_edges.values()),
                           tuple(selected_evidence.values()), tuple(ExcludedClaim(key, reason) for key, reason in sorted(excluded.items())),
                           tuple(sorted(warnings)))


def _tokens(text: str) -> set[str]:
    """Tokenize normalized lexical text without deleting arithmetic symbols."""
    return set(re.findall(r"\w+|[−+\-^=<>*/]", normalize_label(text)))


def _semantic_scores(query: str, ranked: list[tuple[int, SearchChunk]],
                     scorer: Callable[[str, tuple[SearchChunk, ...]], dict[str, float]],
                     warnings: set[str]) -> dict[str, float]:
    """Send only bounded eligible chunks for reranking; preserve lexical fallback on failure."""
    candidates = []
    characters = 0
    for _, chunk in sorted(ranked, key=lambda item: (-item[0], item[1].id)):
        length = len(chunk.text) + sum(map(len, chunk.heading_path))
        if characters + length > 32_000 or len(candidates) >= 64:
            warnings.add("semantic candidate budget truncated eligible chunks")
            continue
        candidates.append(chunk)
        characters += length
    if not candidates:
        return {}
    try:
        scores = scorer(query, tuple(candidates))
        if (type(scores) is not dict or not set(scores) <= {chunk.id for chunk in candidates}
                or any(type(score) not in (int, float) or not isfinite(score) or not 0 <= score <= 1
                       for score in scores.values())):
            raise ValueError("invalid semantic score")
        return scores
    except Exception:
        warnings.add("semantic reranking unavailable; lexical retrieval retained")
        return {}


def retrieve(snapshot: GraphSnapshot, query: str, focus: Focus,
             constraints: RetrievalConstraints = RetrievalConstraints(), *,
             semantic_scorer: Callable[[str, tuple[SearchChunk, ...]], dict[str, float]] | None = None) -> EvidenceBundle:
    """Merge local focus, exact label and scoped lexical chunk matches into bounded support."""
    require_text(query, "query")
    if len(query) > 2000 or (semantic_scorer is not None and not callable(semantic_scorer)):
        raise InputValidationError("Retrieval requires bounded query text and a callable semantic scorer.")
    validate_focus(snapshot, focus)
    if not isinstance(constraints, RetrievalConstraints):
        raise InputValidationError("Expected retrieval constraints.")
    focus_anchors = anchor_candidates(snapshot, focus, "this one")
    query_anchors = anchor_candidates(snapshot, focus, query)
    anchors = query_anchors if query_anchors.candidates else focus_anchors
    seeds = dict.fromkeys(candidate.node_id for candidate in (*anchors.candidates, *focus_anchors.candidates))
    evidence = {item.id: item for item in snapshot.evidence}
    nodes = {node.id: node for node in snapshot.nodes}
    aliases = defaultdict(list)
    for alias in snapshot.aliases:
        aliases[alias.node_id].append(alias.text)
    max_time = focus.location.time_ms if isinstance(focus.location, VideoLocation) else None
    visible = visible_node_ids(snapshot, max_time)
    query_tokens = _tokens(query)
    ranked = []
    chunk_warnings = set()
    for chunk in snapshot.chunks:
        label_text = " ".join(label for node_id in chunk.node_ids if node_id in nodes
                              for label in (nodes[node_id].name, *aliases[node_id]))
        lexical = " ".join((chunk.text, *chunk.heading_path, label_text))
        overlap = len(query_tokens & _tokens(lexical))
        at_focus = focus.item_id in chunk.item_ids
        if overlap == 0 and not at_focus and semantic_scorer is None:
            continue
        if any(item not in evidence or not evidence_available(evidence[item], max_time) for item in chunk.evidence_ids):
            chunk_warnings.add("chunk withheld because evidence is unaccepted or outside the pinned time")
            continue
        if not set(chunk.node_ids) <= visible:
            chunk_warnings.add("chunk withheld because a referenced video state is unavailable at focus time")
            continue
        ranked.append((overlap * 3 + (5 if at_focus else 0) + (4 if normalize_label(query) in normalize_label(lexical) else 0), chunk))
    if semantic_scorer is not None:
        scores = _semantic_scores(query, ranked, semantic_scorer, chunk_warnings)
        ranked = [(score + 6 * scores.get(chunk.id, 0), chunk) for score, chunk in ranked
                  if score or scores.get(chunk.id, 0) > 0]
    ranked.sort(key=lambda match: (-match[0], match[1].id))
    if len(ranked) > constraints.chunk_cap:
        chunk_warnings.add("lexical chunk cap reached")
    chunks = []
    chunk_evidence = {}
    for _, chunk in ranked[:constraints.chunk_cap]:
        if len(chunk_evidence.keys() | set(chunk.evidence_ids)) > constraints.evidence_cap:
            chunk_warnings.add("evidence cap withheld a complete lexical chunk")
            continue
        chunks.append(chunk)
        for node_id in chunk.node_ids:
            seeds[node_id] = None
        for evidence_id in chunk.evidence_ids:
            chunk_evidence[evidence_id] = evidence[evidence_id]
    graph = traverse(snapshot, tuple(seeds), constraints=constraints, max_time_ms=max_time)
    # Keep full claims and avoid returning lexical groups whose evidence would be truncated.
    combined = {item.id: item for item in graph.evidence}
    graph_nodes = {node.id for node in graph.nodes}
    kept_chunks = []
    for chunk in chunks:
        if not set(chunk.node_ids) <= graph_nodes:
            chunk_warnings.add("graph node cap withheld a complete chunk")
            continue
        if len(combined.keys() | set(chunk.evidence_ids)) > constraints.evidence_cap:
            chunk_warnings.add("combined evidence cap withheld a complete lexical chunk")
            continue
        kept_chunks.append(chunk)
        for evidence_id in chunk.evidence_ids:
            combined[evidence_id] = evidence[evidence_id]
    merged = TraversalResult(graph.nodes, graph.claims, tuple(combined.values()), graph.excluded,
                             tuple(sorted(set(graph.warnings) | chunk_warnings)))
    return EvidenceBundle(snapshot.ref, anchors, tuple(kept_chunks), merged)


class GraphRetriever:
    """Storage-independent public retrieval facade; every snapshot read is authorised."""

    def __init__(self, store: GraphStore, semantic: SemanticScorer | None = None) -> None:
        if not callable(getattr(store, "snapshot", None)):
            raise InputValidationError("Graph retriever requires a graph store.")
        self.store = store
        if semantic is not None and not callable(getattr(semantic, "score", None)):
            raise InputValidationError("Semantic retrieval requires a scoring adapter.")
        self.semantic = semantic

    def anchor_candidates(self, context: RequestContext, ref: GraphRef, focus: Focus, mention: str) -> AnchorResult:
        """Resolve a mention against one authorised pinned graph."""
        return anchor_candidates(self.store.snapshot(context, ref), focus, mention)

    def traverse(self, context: RequestContext, ref: GraphRef, seeds: tuple[str, ...], *,
                 constraints: RetrievalConstraints = RetrievalConstraints(), direction: Literal["outgoing", "incoming", "both"] = "both") -> TraversalResult:
        """Traverse one authorised graph with explicit direction and limits."""
        return traverse(self.store.snapshot(context, ref), seeds, constraints=constraints, direction=direction)

    def retrieve(self, context: RequestContext, ref: GraphRef, query: str, focus: Focus,
                 constraints: RetrievalConstraints = RetrievalConstraints()) -> EvidenceBundle:
        """Retrieve local evidence and validated claims for the caller's frozen selection."""
        scorer = None if self.semantic is None else lambda text, chunks: self.semantic.score(text, chunks, context)
        return retrieve(self.store.snapshot(context, ref), query, focus, constraints, semantic_scorer=scorer)
