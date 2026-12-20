"""Whole-graph integrity checks before atomic revision publication."""

from collections import defaultdict, deque
from itertools import combinations

from ..contracts import PdfLocation
from .build import claims_conflict, validate_relation
from .schema import Edge, GraphIntegrityError, GraphSnapshot, ValidationReport, validate_location


def has_cycle(arcs: tuple[tuple[str, str], ...]) -> bool:
    """Detect a directed cycle using Kahn's topological traversal."""
    successors = defaultdict(set)
    incoming = defaultdict(int)
    for source, target in arcs:
        incoming.setdefault(source, 0)
        if target not in successors[source]:
            successors[source].add(target)
            incoming[target] += 1
    queue = deque(node for node, count in incoming.items() if count == 0)
    visited = 0
    while queue:
        node = queue.popleft()
        visited += 1
        for target in successors[node]:
            incoming[target] -= 1
            if incoming[target] == 0:
                queue.append(target)
    return visited != len(incoming)


def _applies_to(relation: Edge, fact: Edge) -> bool:
    """Check whether a qualifier-bound relation applies to the stated fact."""
    return set(relation.qualifiers) <= set(fact.qualifiers) and set(relation.condition_ids) <= set(fact.condition_ids)


def validate_graph(snapshot: GraphSnapshot) -> ValidationReport:
    """Check scope, source bounds, support, references, conflicts and graph/index integrity."""
    scope = snapshot.ref.scope
    errors = []
    warnings = []
    nodes = {node.id: node for node in snapshot.nodes}
    evidence = {item.id: item for item in snapshot.evidence}
    edges = {edge.id: edge for edge in snapshot.edges}
    if len(nodes) != len(snapshot.nodes) or len(evidence) != len(snapshot.evidence) or len(edges) != len(snapshot.edges):
        errors.append("duplicate graph record ID")
    manifest = snapshot.manifest
    items = {item.id: item for item in manifest.items} if manifest else {}
    if manifest is None:
        errors.append("missing navigation manifest")
    else:
        warnings.extend(manifest.warnings)
        for item in manifest.items:
            try:
                validate_location(snapshot.spec, item.location)
            except GraphIntegrityError:
                errors.append(f"out-of-bounds manifest item: {item.id}")
        if manifest.lesson is not None:
            lesson = manifest.lesson
            navigation = ([block for page in lesson.pages for block in page.blocks]
                          if lesson.pages is not None else lesson.moments)
            for record in (*navigation, *lesson.visuals, *lesson.gap_cues):
                if not set(record.evidence_ids) <= evidence.keys():
                    errors.append(f"stored lesson has unknown evidence: {record.id}")
            for visual in lesson.visuals:
                if visual.review_status != "unclear" and any(
                        evidence[item].review_state != "accepted"
                        for item in visual.evidence_ids if item in evidence):
                    errors.append(f"verified stored visual has unaccepted evidence: {visual.id}")
    for node in snapshot.nodes:
        if node.scope != scope:
            errors.append(f"node scope mismatch: {node.id}")
        if node.parent_id is not None and node.parent_id not in nodes:
            errors.append(f"missing node parent: {node.id}")
        if node.item_id is not None and node.item_id not in items:
            errors.append(f"unknown navigation node anchor: {node.id}")
        elif node.item_id is not None and node.visual_id is not None and items[node.item_id].visual_id != node.visual_id:
            errors.append(f"node visual does not match its navigation anchor: {node.id}")
    if has_cycle(tuple((node.parent_id, node.id) for node in snapshot.nodes if node.parent_id is not None)):
        errors.append("node parent cycle")
    for alias in snapshot.aliases:
        if alias.node_id not in nodes:
            errors.append(f"dangling alias: {alias.node_id}")
    for item in snapshot.evidence:
        if item.source_revision != scope.revision:
            errors.append(f"evidence revision mismatch: {item.id}")
        if snapshot.spec.mode == "live" and item.extraction_method == "prepared_fixture":
            errors.append(f"prepared evidence in live graph: {item.id}")
        try:
            validate_location(snapshot.spec, item.location)
        except GraphIntegrityError:
            errors.append(f"out-of-bounds evidence: {item.id}")
        if isinstance(item.location, PdfLocation):
            anchor = items.get(item.location.block_id)
            if anchor is None or not isinstance(anchor.location, PdfLocation) or anchor.location.page != item.location.page:
                errors.append(f"unknown evidence navigation anchor: {item.id}")

    accepted = []
    for edge in snapshot.edges:
        if edge.scope != scope:
            errors.append(f"claim scope mismatch: {edge.id}")
        subject = nodes.get(edge.subject_id)
        target = nodes.get(edge.object_id) if edge.object_id is not None else None
        if subject is None or (edge.object_id is not None and target is None):
            errors.append(f"dangling claim endpoint: {edge.id}")
        else:
            try:
                validate_relation(subject.kind, edge.predicate, target.kind if target else None, edge.literal)
            except GraphIntegrityError:
                errors.append(f"invalid claim relation: {edge.id}")
        if any(condition not in nodes or nodes[condition].kind not in ("condition", "footnote") for condition in edge.condition_ids):
            errors.append(f"dangling or invalid condition: {edge.id}")
        if any(link.evidence_id not in evidence for link in edge.evidence):
            errors.append(f"dangling claim evidence: {edge.id}")
        sources = [(link, evidence[link.evidence_id]) for link in edge.evidence if link.evidence_id in evidence]
        if not any(link.role == "supports" for link, _ in sources):
            errors.append(f"claim lacks support: {edge.id}")
        if edge.status == "accepted":
            accepted.append(edge)
            if not any(link.role == "supports" and item.review_state == "accepted" for link, item in sources):
                errors.append(f"accepted claim lacks accepted support: {edge.id}")
            if any(link.role == "contradicts" and item.review_state != "rejected" for link, item in sources):
                errors.append(f"accepted claim has unresolved contrary evidence: {edge.id}")
        elif edge.status in ("proposed", "disputed"):
            warnings.append(f"{edge.status} claim withheld: {edge.id}")

    groups = defaultdict(list)
    for edge in accepted:
        groups[(edge.subject_id, edge.predicate)].append(edge)
    for group in groups.values():
        for left, right in combinations(group, 2):
            if claims_conflict(left, right):
                errors.append(f"conflicting accepted claims: {left.id}, {right.id}")
    reading_arcs = tuple((edge.subject_id, edge.object_id) for edge in accepted
                         if edge.predicate == "READING_ORDER" and edge.polarity and edge.object_id is not None)
    if has_cycle(reading_arcs):
        errors.append("reading-order cycle")
    unit_edges = defaultdict(list)
    header_edges = defaultdict(list)
    for edge in accepted:
        if edge.predicate == "HAS_UNIT" and edge.polarity:
            unit_edges[edge.subject_id].append(edge)
        elif edge.predicate in ("HAS_COLUMN_HEADER", "HAS_ROW_HEADER") and edge.polarity:
            header_edges[edge.subject_id].append(edge)
    for edge in accepted:
        if edge.predicate == "VALUE" and edge.polarity and type(edge.literal) in (int, float):
            applicable_subjects = {edge.subject_id}
            applicable_subjects.update(header.object_id for header in header_edges[edge.subject_id] if _applies_to(header, edge))
            units = {nodes[unit.object_id].name for subject in applicable_subjects for unit in unit_edges[subject]
                     if unit.object_id in nodes and _applies_to(unit, edge)}
            if "unitless" not in edge.qualifiers and not units:
                errors.append(f"numeric claim lacks unit or unitless qualification: {edge.id}")
            if len(units) > 1 or ("unitless" in edge.qualifiers and any(unit not in ("unitless", "dimensionless") for unit in units)):
                errors.append(f"numeric claim has conflicting applicable units: {edge.id}")

    indexed_items = set()
    chunk_ids = set()
    for chunk in snapshot.chunks:
        if chunk.id in chunk_ids:
            errors.append(f"duplicate search chunk ID: {chunk.id}")
        chunk_ids.add(chunk.id)
        if not set(chunk.item_ids) <= items.keys() or not set(chunk.node_ids) <= nodes.keys() or not set(chunk.evidence_ids) <= evidence.keys():
            errors.append(f"dangling search chunk reference: {chunk.id}")
        indexed_items.update(chunk.item_ids)
    if manifest and manifest.coverage > 0:
        if not nodes or not any(item.review_state == "accepted" for item in snapshot.evidence) or not snapshot.chunks:
            errors.append("covered graph requires entities, accepted evidence and a search index")
        if manifest.coverage == 1 and indexed_items != items.keys():
            errors.append("full coverage requires all navigation items indexed")
    return ValidationReport(scope, snapshot.generation, tuple(sorted(set(errors))), tuple(sorted(set(warnings))))
