"""Select validated graph support and construct source-only symbolic inputs and statements."""

import json
import re
from dataclasses import dataclass, replace
from decimal import Decimal

from ..contracts import Evidence, PdfLocation, VideoLocation
from ..graph.schema import Edge, GraphSnapshot, Node
from ..graph.search import EvidenceBundle, RetrievalConstraints, anchor_candidates, evidence_available, traverse, validate_focus
from .errors import InsufficientEvidenceError, PlanValidationError
from .resolution import BoundIntent
from .rules import Quadratic, canonical_unit, decimal_text, parse_decimal, parse_vertex_expression


@dataclass(frozen=True, slots=True)
class QuadraticOperand:
    """One equation whose parameters and identity are independently supported."""

    entity_id: str
    equation_id: str
    label: str
    symbol: str
    coefficients: Quadratic
    claim_ids: tuple[str, ...]
    evidence_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Statement:
    """A source-only structured explanation, table result or graph relation."""

    text: str
    claim_ids: tuple[str, ...]
    evidence_ids: tuple[str, ...]
    derivation: tuple[str, ...] = ()


def fetch_support(bound: BoundIntent, snapshot: GraphSnapshot,
                  constraints: RetrievalConstraints = RetrievalConstraints()) -> EvidenceBundle:
    """Fetch both bound operands, validated evidence and explicit qualifying conditions."""
    if not bound.ready:
        raise InsufficientEvidenceError("Question has unresolved meaning.")
    validate_focus(snapshot, bound.focus)
    anchors = anchor_candidates(snapshot, bound.focus, "this one")
    seeds = tuple(dict.fromkeys((*bound.entities, *(candidate.node_id for candidate in anchors.candidates))))
    if bound.operation == "TABLE_LOOKUP" and len(bound.entities) == 1 and bound.entities[0] is not None:
        # A single chosen cell (e.g. practice on a learner-selected cell): seed the cell, its headers and its table,
        # for the same budget reason as below.
        cell = bound.entities[0]
        headers = tuple(edge.object_id for edge in snapshot.edges if edge.subject_id == cell and edge.object_id is not None
                        and edge.predicate in ("HAS_ROW_HEADER", "HAS_COLUMN_HEADER") and edge.status == "accepted" and edge.polarity)
        nodes_by_id = {node.id: node for node in snapshot.nodes}
        table = next((nodes_by_id[h].parent_id for h in headers if h in nodes_by_id), None)
        seeds = tuple(dict.fromkeys((cell, *headers, *((table,) if table else ()))))
    if bound.operation == "TABLE_LOOKUP" and len(bound.entities) == 3 and None not in bound.entities:
        # Seed the exact cell first so the bounded traversal can never truncate the fact being asked about
        # (a large table otherwise exhausts the node budget before its last rows).
        _, row, column = bound.entities
        in_row = {edge.subject_id for edge in snapshot.edges if edge.predicate == "HAS_ROW_HEADER" and edge.object_id == row
                  and edge.status == "accepted" and edge.polarity}
        cells = tuple(sorted(edge.subject_id for edge in snapshot.edges if edge.predicate == "HAS_COLUMN_HEADER"
                             and edge.object_id == column and edge.subject_id in in_row and edge.status == "accepted" and edge.polarity))
        table = bound.entities[0]
        if cells:
            # Seeds are admitted before any relation, so the whole selected table as extra seeds would fill the node
            # budget and crowd out the cell's units and footnote conditions. A resolved lookup needs only these.
            seeds = tuple(dict.fromkeys((*cells, row, column, table)))
    max_time = bound.focus.location.time_ms if isinstance(bound.focus.location, VideoLocation) else None
    if bound.operation in ("VALUE_AT", "COMPARE_AT", "EXTREMUM"):
        math_ids = set(bound.entities)
        math_ids.update(edge.object_id for edge in snapshot.edges if edge.subject_id in math_ids and edge.predicate == "DEFINED_BY"
                        and edge.status == "accepted" and edge.polarity and edge.object_id is not None)
        for edge in snapshot.edges:
            restriction = (edge.subject_id in math_ids and edge.predicate in ("DOMAIN_MIN", "DOMAIN_MAX", "EXCEPT_WHEN")) or (
                edge.object_id in math_ids and edge.predicate == "QUALIFIES")
            if restriction and edge.status != "rejected" and (edge.status != "accepted" or not edge.polarity or
                                                               edge.predicate in ("EXCEPT_WHEN", "QUALIFIES")):
                raise InsufficientEvidenceError("The mathematical domain has an unresolved or unsupported restriction.")
    graph = traverse(snapshot, seeds, constraints=constraints, max_time_ms=max_time)
    if not set(bound.binding_claim_ids) <= {edge.id for edge in graph.claims}:
        raise InsufficientEvidenceError("Validated entity binding lacks complete evidence in the retrieval budget.")
    direct_only = bound.operation in ("READ", "DESCRIBE")
    evidence = {} if direct_only else {item.id: item for item in graph.evidence}
    # Preserve direct source support for READ/DESCRIBE and a source-only explanation.
    if bound.operation in ("READ", "DESCRIBE", "EXPLAIN"):
        focus_item = next(item for item in snapshot.manifest.items if item.id == bound.focus.item_id)
        selected_ids = {evidence_id for chunk in snapshot.chunks if focus_item.id in chunk.item_ids
                        for evidence_id in chunk.evidence_ids}
        if snapshot.manifest.lesson is not None and isinstance(focus_item.location, VideoLocation):
            moment = next(moment for moment in snapshot.manifest.lesson.moments if moment.id == focus_item.id)
            selected_ids = set(moment.evidence_ids)
        for item in snapshot.evidence:
            if not evidence_available(item, max_time):
                continue
            if isinstance(focus_item.location, PdfLocation):
                matches = isinstance(item.location, PdfLocation) and item.location.block_id == focus_item.id and item.location.page == focus_item.location.page
            else:
                matches = isinstance(item.location, VideoLocation) and (
                    item.id in selected_ids if selected_ids else item.location.time_ms >= focus_item.location.time_ms)
            if matches:
                if len(evidence) >= constraints.evidence_cap and item.id not in evidence:
                    raise InsufficientEvidenceError("Selected source support exceeds the evidence budget.")
                evidence[item.id] = item
    chunks = tuple(chunk for chunk in snapshot.chunks if set(chunk.evidence_ids) <= evidence.keys())[:constraints.chunk_cap]
    if direct_only:
        graph = replace(graph, claims=(), evidence=tuple(evidence.values()))
    else:
        graph = replace(graph, evidence=tuple(evidence.values()))
    return EvidenceBundle(snapshot.ref, anchors, chunks, graph)


def support_ids(bundle: EvidenceBundle, claims: tuple[Edge, ...]) -> tuple[str, ...]:
    """Check every chosen claim and return only its accepted source references."""
    evidence = {item.id: item for item in bundle.graph.evidence}
    nodes = {node.id for node in bundle.graph.nodes}
    available_claims = {edge.id: edge for edge in bundle.graph.claims}
    ids = {}
    for claim in claims:
        if claim.scope != bundle.ref.scope or claim.status != "accepted" or available_claims.get(claim.id) != claim:
            raise InsufficientEvidenceError("Claim is not validated support in the pinned bundle.")
        if claim.subject_id not in nodes or (claim.object_id is not None and claim.object_id not in nodes) or not set(claim.condition_ids) <= nodes:
            raise InsufficientEvidenceError("Claim lacks scoped endpoints or qualifying conditions.")
        if not claim.evidence:
            raise InsufficientEvidenceError("Claim has no supporting references.")
        for link in claim.evidence:
            item = evidence.get(link.evidence_id)
            if link.role != "supports" or item is None or item.review_state != "accepted" or item.source_revision != bundle.ref.scope.revision:
                raise InsufficientEvidenceError("Claim evidence is unresolved or outside the pinned revision.")
            ids[item.id] = None
    return tuple(ids)


def _claims(bundle: EvidenceBundle, subject: str, predicate: str) -> tuple[Edge, ...]:
    """Select positive validated relation candidates from bounded support."""
    return tuple(edge for edge in bundle.graph.claims if edge.subject_id == subject and edge.predicate == predicate and edge.polarity)


def _single(bundle: EvidenceBundle, subject: str, predicate: str, *, optional: bool = False) -> Edge | None:
    """Require a single validated fact, refusing ambiguous mathematical parameters."""
    found = _claims(bundle, subject, predicate)
    if not found and optional:
        return None
    if len(found) != 1:
        raise InsufficientEvidenceError(f"Missing or ambiguous validated {predicate.lower()} fact.")
    return found[0]


def _unconditional(claim: Edge) -> None:
    """Refuse arithmetic over unresolved conditions or unknown qualifiers."""
    if claim.condition_ids or set(claim.qualifiers) - {"unitless"}:
        raise InsufficientEvidenceError("A mathematical fact has unresolved qualifying conditions.")


def quadratic_operand(bundle: EvidenceBundle, entity_id: str) -> QuadraticOperand:
    """Recover checked quadratic coefficients from validated formula and matching claims only."""
    nodes = {node.id: node for node in bundle.graph.nodes}
    entity = nodes.get(entity_id)
    if entity is None or entity.kind not in ("curve", "equation"):
        raise InsufficientEvidenceError("A supported quadratic entity is required.")
    claims = []
    if entity.kind == "curve":
        binding = _single(bundle, entity_id, "DEFINED_BY")
        _unconditional(binding)
        claims.append(binding)
        equation = nodes.get(binding.object_id)
    else:
        equation = entity
    if equation is None or equation.kind != "equation":
        raise InsufficientEvidenceError("Validated curve equation is missing.")
    expression = _single(bundle, equation.id, "EXPRESSION")
    _unconditional(expression)
    if not isinstance(expression.literal, str):
        raise InsufficientEvidenceError("Validated equation expression is missing.")
    claims.append(expression)
    coefficients = []
    for name in ("A", "H", "K"):
        edge = _single(bundle, equation.id, f"COEFFICIENT_{name}")
        _unconditional(edge)
        if type(edge.literal) not in (int, float):
            raise InsufficientEvidenceError("Validated quadratic coefficient is missing.")
        coefficients.append(parse_decimal(edge.literal))
        claims.append(edge)
    if tuple(coefficients) != parse_vertex_expression(expression.literal):
        raise InsufficientEvidenceError("Validated equation and coefficient claims disagree.")

    scope_ids = tuple(dict.fromkeys((entity.id, equation.id)))
    units = set()
    for subject in scope_ids:
        unit = _single(bundle, subject, "HAS_UNIT", optional=True)
        if unit:
            _unconditional(unit)
            target = nodes.get(unit.object_id)
            if target is None or target.kind != "unit":
                raise InsufficientEvidenceError("Validated unit is unavailable.")
            units.add(target.name)
            claims.append(unit)
    if not units:
        # Owner decision 2026-12-20 (docs/DECISIONS.md): an equation printed without any unit is a plain number.
        # Two different validated units are still a conflict and are refused below.
        units.add("unitless")
    if len(units) != 1:
        raise InsufficientEvidenceError("Conflicting validated output units.")

    def bound(predicate: str, lower: bool) -> Decimal | None:
        values = []
        for subject in scope_ids:
            relation = _single(bundle, subject, predicate, optional=True)
            if relation is not None:
                _unconditional(relation)
                if type(relation.literal) not in (int, float):
                    raise InsufficientEvidenceError("Validated domain or plot endpoint is invalid.")
                values.append(parse_decimal(relation.literal))
                claims.append(relation)
        return (max(values) if lower else min(values)) if values else None

    domain_min = bound("DOMAIN_MIN", True)
    domain_max = bound("DOMAIN_MAX", False)
    plot_min = bound("PLOT_MIN", True)
    plot_max = bound("PLOT_MAX", False)
    label = entity.name
    if entity.kind == "curve":
        style = _single(bundle, entity.id, "HAS_STYLE", optional=True)
        if style is not None:
            _unconditional(style)
            target = nodes.get(style.object_id)
            if target is None or target.kind != "label":
                raise InsufficientEvidenceError("Validated curve style is unavailable.")
            label = f"{target.name} curve {entity.name}"
            claims.append(style)
    unique_claims = tuple(dict.fromkeys(claims))
    return QuadraticOperand(entity_id, equation.id, label, entity.name,
                            Quadratic(*coefficients, next(iter(units)), domain_min, domain_max, plot_min, plot_max),
                            tuple(claim.id for claim in unique_claims), support_ids(bundle, unique_claims))


def _qualifications(bundle: EvidenceBundle, claim: Edge) -> str:
    """Render verified conditions and qualifiers without removing source restrictions."""
    nodes = {node.id: node for node in bundle.graph.nodes}
    if any(condition not in nodes for condition in claim.condition_ids):
        raise InsufficientEvidenceError("Claim has an unavailable condition.")
    parts = [nodes[node_id].name for node_id in claim.condition_ids]
    parts.extend(qualifier for qualifier in claim.qualifiers if qualifier != "unitless")
    return f" (qualification {', '.join(parts)})" if parts else ""


def follow_relation(bundle: EvidenceBundle, node_id: str, predicate: str, direction: str) -> Statement:
    """List directly supported neighbours in the requested direction, including qualified alternatives."""
    nodes = {node.id: node for node in bundle.graph.nodes}
    if node_id not in nodes or direction not in ("incoming", "outgoing"):
        raise InsufficientEvidenceError("A valid relation anchor and direction are required.")
    claims = tuple(edge for edge in bundle.graph.claims if edge.predicate == predicate and edge.polarity and edge.object_id is not None
                   and (edge.subject_id == node_id if direction == "outgoing" else edge.object_id == node_id))
    if not claims:
        raise InsufficientEvidenceError("No validated relation in the requested direction.")
    labels = []
    for claim in claims:
        target = claim.object_id if direction == "outgoing" else claim.subject_id
        if target not in nodes:
            raise InsufficientEvidenceError("Relation target is unavailable.")
        labels.append(nodes[target].name + _qualifications(bundle, claim))
    relation = predicate.lower().replace("_", " ")
    if predicate == "SUPERSEDES":
        prefix = "The selected state replaces " if direction == "outgoing" else "The selected state is replaced by "
        text = prefix + ", ".join(dict.fromkeys(labels)) + "."
    else:
        targets = list(dict.fromkeys(labels))
        listed = targets[0] if len(targets) == 1 else ", ".join(targets[:-1]) + " and " + targets[-1]
        anchor = nodes[node_id].name
        if predicate == "FLOWS_TO":
            text = (f"{anchor} leads to {listed}." if direction == "outgoing" else f"{listed} lead{'s' if len(targets) == 1 else ''} to {anchor}.")
        else:
            prefix = "Outgoing" if direction == "outgoing" else "Incoming"
            text = f"{prefix} {relation} relationships connect to " + ", ".join(targets) + "."
    return Statement(text, tuple(claim.id for claim in claims), support_ids(bundle, claims))


def read_source(bundle: EvidenceBundle, bound: BoundIntent) -> Statement:
    """Read exact accepted text anchored to the selected item and pinned video time."""
    focus = bound.focus
    selected_ids = {evidence_id for chunk in bundle.chunks if focus.item_id in chunk.item_ids
                    for evidence_id in chunk.evidence_ids}
    matching = []
    for item in bundle.graph.evidence:
        if not item.raw_text or item.review_state != "accepted" or item.source_revision != focus.revision:
            continue
        if isinstance(focus.location, PdfLocation):
            matches = isinstance(item.location, PdfLocation) and item.location.block_id == focus.item_id and item.location.page == focus.location.page
        else:
            matches = isinstance(item.location, VideoLocation) and evidence_available(item, focus.location.time_ms) and (
                bound.operation in ("READ", "DESCRIBE") or item.id in selected_ids
                or item.location.time_ms == focus.location.time_ms)
        if matches:
            matching.append(item)
    if not matching:
        raise InsufficientEvidenceError("No accepted readable text for this selected source item.")
    # Prefer the full raw source text over duplicated excerpts; do not drop distinct source text.
    matching.sort(key=lambda item: (-len(item.raw_text), item.id))
    chosen = []
    for item in matching:
        if not any(item.raw_text in other.raw_text for other in chosen):
            chosen.append(item)
    text = "\n".join(item.raw_text for item in chosen)
    if len(text) > 2000:
        raise InsufficientEvidenceError("Selected source text exceeds the bounded response; ask for a smaller section.")
    return Statement(text, (), tuple(item.id for item in chosen))


def explain_claims(bundle: EvidenceBundle, bound: BoundIntent) -> Statement:
    """Describe validated facts and their qualifications in source-only deterministic terms."""
    if not bound.entities:
        return read_source(bundle, bound)
    nodes = {node.id: node for node in bundle.graph.nodes}
    claims = tuple(edge for edge in bundle.graph.claims if edge.subject_id in bound.entities and edge.predicate not in ("CONTAINS", "READING_ORDER"))[:8]
    if not claims:
        return read_source(bundle, bound)
    sentences = []
    phrases = {"DEFINED_BY": "is defined by", "HAS_STYLE": "has style", "HAS_UNIT": "uses unit",
               "EXPRESSION": "has expression", "DERIVED_VERTEX": "has derived vertex", "HAS_SERIES": "contains series",
               "VALUE": "has value", "COEFFICIENT_A": "has coefficient a", "COEFFICIENT_H": "has coefficient h",
               "COEFFICIENT_K": "has coefficient k", "DOMAIN_MIN": "has lower domain bound", "DOMAIN_MAX": "has upper domain bound",
               "PLOT_MIN": "has plotted lower bound", "PLOT_MAX": "has plotted upper bound", "FLOWS_TO": "flows to"}
    for edge in claims:
        subject = nodes[edge.subject_id].name
        target = nodes[edge.object_id].name if edge.object_id is not None else str(edge.literal)
        predicate = edge.predicate.lower().replace("_", " ")
        if edge.polarity and edge.predicate == "EXCEPT_WHEN":
            # Quote the validated source sentence that carries the condition instead of paraphrasing the relation.
            evidence = {item.id: item for item in bundle.graph.evidence}
            source = " ".join(" ".join((evidence[link.evidence_id].raw_text or "").split())
                              for link in edge.evidence if link.evidence_id in evidence)
            sentence = next((part.strip() for part in re.split(r"(?<=[.!?])\s+", source) if "except when" in part.casefold()), None)
            statement = f'The source says: "{sentence}"' if sentence else f"{subject}, except when {target}"
        elif edge.polarity and edge.predicate in phrases:
            statement = f"{subject} {phrases[edge.predicate]} {target}"
        else:
            statement = f"The {predicate} relationship from {subject} to {target} is {'affirmed' if edge.polarity else 'negated'}"
        qualified = f"{statement}{_qualifications(bundle, edge)}"
        sentences.append(qualified if qualified.endswith(('."', '!"', '?"')) else qualified + ".")
    return Statement(" ".join(sentences), tuple(edge.id for edge in claims), support_ids(bundle, claims))


def table_lookup(bundle: EvidenceBundle, entities: tuple[str, ...], requested_unit: str | None = None) -> Statement:
    """Look up a unique validated cell and preserve numeric zero, missing text, units and qualifications."""
    nodes = {node.id: node for node in bundle.graph.nodes}
    if len(entities) == 1 and entities[0] in nodes and nodes[entities[0]].kind == "cell":
        cell_id = entities[0]
        selected_headers = []
    elif len(entities) == 3 and all(node_id in nodes for node_id in entities):
        table, row, column = entities
        if (nodes[table].kind, nodes[row].kind, nodes[column].kind) != ("table", "row", "column"):
            raise InsufficientEvidenceError("Table, row and column references are required.")
        def in_table(node_id: str) -> bool:
            visited = set()
            while node_id in nodes and node_id not in visited:
                if node_id == table:
                    return True
                visited.add(node_id)
                node_id = nodes[node_id].parent_id
            return False
        if not in_table(row) or not in_table(column):
            raise InsufficientEvidenceError("Row and column do not belong to the selected table.")
        row_links = {edge.subject_id: edge for edge in bundle.graph.claims if edge.predicate == "HAS_ROW_HEADER" and edge.polarity and edge.object_id == row}
        column_links = {edge.subject_id: edge for edge in bundle.graph.claims if edge.predicate == "HAS_COLUMN_HEADER" and edge.polarity and edge.object_id == column}
        cells = [cell for cell in row_links.keys() & column_links.keys() if cell in nodes and nodes[cell].kind == "cell" and in_table(cell)]
        if len(cells) != 1:
            raise InsufficientEvidenceError("No unique validated table cell matches the row and column.")
        cell_id = cells[0]
        selected_headers = [row_links[cell_id], column_links[cell_id]]
    else:
        raise InsufficientEvidenceError("A validated cell or table/row/column is required.")
    try:
        cell_attributes = json.loads(nodes[cell_id].attributes_json or "{}")
    except ValueError:
        cell_attributes = {}
    if cell_attributes.get("raw_text") == "":
        raise InsufficientEvidenceError("That table cell is blank in the source; no value is recorded there.")
    value = _single(bundle, cell_id, "VALUE")
    claims = [value, *selected_headers]
    headers = list(selected_headers)
    for predicate in ("HAS_ROW_HEADER", "HAS_COLUMN_HEADER"):
        header = _single(bundle, cell_id, predicate, optional=True)
        if header is not None and header not in headers:
            headers.append(header)
            claims.append(header)
    literal = value.literal
    if type(literal) in (int, float):
        units = set()
        for subject in (cell_id, *(header.object_id for header in headers)):
            for unit in _claims(bundle, subject, "HAS_UNIT"):
                if not set(unit.qualifiers) <= set(value.qualifiers) or not set(unit.condition_ids) <= set(value.condition_ids):
                    continue
                node = nodes.get(unit.object_id)
                if node is not None and node.kind == "unit":
                    units.add(node.name)
                    claims.append(unit)
        if "unitless" in value.qualifiers and not units:
            units.add("unitless")
        if len(units) != 1:
            raise InsufficientEvidenceError("The numeric table value has missing or conflicting units.")
        unit = next(iter(units))
        if requested_unit is not None and canonical_unit(requested_unit) != canonical_unit(unit):
            raise InsufficientEvidenceError("Requested table unit conversion is unsupported.")
        text = decimal_text(parse_decimal(literal)) + ("" if unit == "unitless" else f" {unit}")
    elif isinstance(literal, str):
        if requested_unit is not None:
            raise InsufficientEvidenceError("The cell does not contain a validated numeric value.")
        text = literal
    else:
        raise InsufficientEvidenceError("Unsupported validated table literal.")
    unique = tuple(dict.fromkeys(claims))
    qualifiers = tuple(dict.fromkeys(part for part in (_qualifications(bundle, edge) for edge in unique) if part))
    if len(selected_headers) == 2:
        row_id, column_id = selected_headers[0].object_id, selected_headers[1].object_id
        sentence = f"{_bare_header(nodes[column_id].name)} for {_row_label(bundle, nodes, row_id)} is {text}"
    else:
        sentence = f"Table cell {nodes[cell_id].name} contains {text}"
    return Statement(f"{sentence}{''.join(qualifiers)}.", tuple(edge.id for edge in unique), support_ids(bundle, unique))


def _row_label(bundle: EvidenceBundle, nodes: dict, row_id: str) -> str:
    """Name a row by its header, or by its first-column key with that column's header ("Time (s) 2")."""
    name = nodes[row_id].name
    if not re.fullmatch(r"Row \d+", name):
        return name
    in_row = {edge.subject_id for edge in bundle.graph.claims if edge.predicate == "HAS_ROW_HEADER" and edge.object_id == row_id}
    keyed = []
    for cell_id in in_row:
        match = re.search(r"_cell_(\d+)_(\d+)$", nodes[cell_id].local_anchor) if cell_id in nodes else None
        if match:
            keyed.append((int(match.group(2)), cell_id))
    if not keyed:
        return name
    key_cell = min(keyed)[1]
    column = next((edge.object_id for edge in bundle.graph.claims if edge.predicate == "HAS_COLUMN_HEADER"
                   and edge.subject_id == key_cell and edge.object_id in nodes), None)
    key = nodes[key_cell].name
    if not column:
        return key
    unit = re.search(r"\(([^()]{1,24})\)\s*$", nodes[column].name)
    return f"{_bare_header(nodes[column].name)} {key}" + (f" {unit.group(1).strip()}" if unit else "")


def _bare_header(name: str) -> str:
    """'Height (m)' -> 'Height': the unit is spoken after the value instead of as a bracket."""
    return re.sub(r"\s*\([^()]*\)\s*$", "", name).strip() or name
