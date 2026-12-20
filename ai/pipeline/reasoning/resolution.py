"""Bind natural-language mentions only to entities in the frozen graph revision."""

import re
from dataclasses import dataclass, replace
from decimal import Decimal

from ..contracts import Focus, VideoLocation
from ..graph.schema import Edge, GraphSnapshot, Node, normalize_label
from ..graph.search import anchor_candidates, evidence_available, validate_focus, visible_node_ids
from ..errors import PipelineError
from .intent import IntentCandidate, Operation, normalize_math_number
from .rules import parse_decimal

_MATH_KINDS = {"curve", "equation"}
_OTHER = {"other", "other one", "other curve", "the other", "the other one", "the other curve"}


@dataclass(frozen=True, slots=True)
class ResolutionIssue:
    """Missing or ambiguous slot with optional human-readable choices."""

    slot: str
    options: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class BoundIntent:
    """Scope-pinned symbolic meaning; unresolved slots remain explicit."""

    operation: Operation
    focus: Focus
    entities: tuple[str | None, ...]
    x: Decimal | None
    unit: str | None
    extremum: str | None
    predicate: str | None
    direction: str | None
    binding_claim_ids: tuple[str, ...]
    issues: tuple[ResolutionIssue, ...]

    @property
    def ready(self) -> bool:
        """Return whether meaning is fully bound for the restricted symbolic compiler."""
        return not self.issues and all(entity is not None for entity in self.entities) and self.operation not in ("UNKNOWN", "FOLLOW_UP")


def build_glossary(snapshot: GraphSnapshot, focus: Focus) -> tuple[str, ...]:
    """Supply bounded visible names and aliases, prioritizing the selected entity."""
    validate_focus(snapshot, focus)
    time_ms = focus.location.time_ms if isinstance(focus.location, VideoLocation) else None
    visible = visible_node_ids(snapshot, time_ms)
    nodes = sorted((node for node in snapshot.nodes if node.id in visible),
                   key=lambda node: (node.item_id != focus.item_id, node.name.casefold(), node.id))
    labels = list(dict.fromkeys([node.name for node in nodes] + [alias.text for alias in snapshot.aliases if alias.node_id in visible]))
    result = []
    length = 0
    for label in labels:
        if len(label) > 80 or length + len(label) > 4096:
            continue
        result.append(label)
        length += len(label)
        if len(result) == 128:
            break
    return tuple(result)


def supported_relation(snapshot: GraphSnapshot, edge: Edge, focus: Focus) -> bool:
    """Check positive validated support for entity binding without assuming unknown conditions."""
    if edge.scope != snapshot.ref.scope or edge.status != "accepted" or not edge.polarity or edge.condition_ids or edge.qualifiers:
        return False
    evidence = {item.id: item for item in snapshot.evidence}
    time_ms = focus.location.time_ms if isinstance(focus.location, VideoLocation) else None
    return (any(link.role == "supports" and link.evidence_id in evidence and evidence_available(evidence[link.evidence_id], time_ms) for link in edge.evidence)
            and not any(link.role == "contradicts" and (link.evidence_id not in evidence or evidence[link.evidence_id].review_state != "rejected")
                        for link in edge.evidence))


def _display_choices(snapshot: GraphSnapshot, ids: tuple[str, ...]) -> tuple[str, ...]:
    """Give human-readable choices with parent context when labels repeat."""
    nodes = {node.id: node for node in snapshot.nodes}
    names = [nodes[node_id].name for node_id in ids]
    labels = []
    for node_id, name in zip(ids, names):
        parent = nodes.get(nodes[node_id].parent_id)
        labels.append(f"{name} in {parent.name}" if names.count(name) > 1 and parent else name)
    return tuple(dict.fromkeys(labels))


def _rank_style(snapshot: GraphSnapshot, focus: Focus, mention: str) -> tuple[tuple[str, ...], tuple[str, ...]] | None:
    """Resolve a style label only through validated HAS_STYLE relationships."""
    normalized = normalize_label(mention).removeprefix("the ")
    nodes = {node.id: node for node in snapshot.nodes}
    time_ms = focus.location.time_ms if isinstance(focus.location, VideoLocation) else None
    visible = visible_node_ids(snapshot, time_ms)
    matching_labels = {node.id for node in snapshot.nodes if node.kind == "label" and
                       normalized in {normalize_label(node.name), normalize_label(node.name) + " one",
                                      normalize_label(node.name) + " curve", normalize_label(node.name) + " line"}}
    if not matching_labels:
        return None
    selected = {node.id for node in snapshot.nodes if node.item_id == focus.item_id or
                (focus.visual_id is not None and node.visual_id == focus.visual_id)}
    selected_parents = {nodes[node_id].parent_id for node_id in selected}
    results = []
    for edge in snapshot.edges:
        if edge.predicate == "HAS_STYLE" and edge.object_id in matching_labels and edge.subject_id in visible and supported_relation(snapshot, edge, focus):
            node = nodes[edge.subject_id]
            if node.kind not in _MATH_KINDS:
                continue
            score = 2 if node.id in selected else 1 if node.parent_id in selected_parents else 0
            results.append((score, node.id, edge.id))
    if not results:
        return (), ()
    top = max(result[0] for result in results)
    return tuple(sorted({node_id for score, node_id, _ in results if score == top})), tuple(sorted({edge_id for score, _, edge_id in results if score == top}))


def _other_curve(snapshot: GraphSnapshot, focus: Focus, relative_to: str | None) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Resolve 'other' only among validated series of the same selected figure."""
    if relative_to is None:
        result = anchor_candidates(snapshot, focus, "this one")
        selected = [candidate.node_id for candidate in result.candidates if any(node.id == candidate.node_id and node.kind == "curve" for node in snapshot.nodes)]
        if len(selected) != 1:
            return (), ()
        relative_to = selected[0]
    edges = [edge for edge in snapshot.edges if edge.predicate == "HAS_SERIES" and supported_relation(snapshot, edge, focus)]
    parents = {edge.subject_id for edge in edges if edge.object_id == relative_to}
    others = tuple(sorted({edge.object_id for edge in edges if edge.subject_id in parents and edge.object_id != relative_to}))
    if len(others) != 1:
        return others, ()
    claims = tuple(edge.id for edge in edges if edge.subject_id in parents and edge.object_id in (relative_to, others[0]))
    return others, claims


def resolve_mention(snapshot: GraphSnapshot, focus: Focus, mention: str, kinds: set[str],
                    relative_to: str | None = None) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Resolve a mention to tied best candidates and validated binding claims."""
    normalized = normalize_label(mention)
    if normalized in _OTHER and "curve" in kinds:
        return _other_curve(snapshot, focus, relative_to)
    if kinds.intersection(_MATH_KINDS):
        style = _rank_style(snapshot, focus, mention)
        if style is not None:
            return style
    literal_mention = mention.strip()
    if literal_mention.casefold().startswith("the "):
        literal_mention = literal_mention[4:]
    result = anchor_candidates(snapshot, focus, literal_mention)
    nodes = {node.id: node for node in snapshot.nodes}
    filtered = [candidate for candidate in result.candidates if nodes[candidate.node_id].kind in kinds]
    if not filtered:
        return (), ()
    top = filtered[0].score
    tied = tuple(candidate.node_id for candidate in filtered if candidate.score == top)
    # A curve and the equation that defines it are one entity under two names ("p" labels both): keep the curve,
    # which carries the style and the defining link. Unrelated ties stay ambiguous.
    defined = {edge.object_id for edge in snapshot.edges if edge.predicate == "DEFINED_BY" and edge.status == "accepted"
               and edge.subject_id in tied}
    # Likewise a condition ("except when x = 1") qualifies its parent block and is never a separate referent.
    nodes_by_id = {node.id: node for node in snapshot.nodes}
    qualifiers = {node_id for node_id in tied if nodes_by_id[node_id].kind == "condition" and nodes_by_id[node_id].parent_id in tied}
    collapsed = tuple(node_id for node_id in tied if node_id not in defined and node_id not in qualifiers)
    return (collapsed if collapsed else tied), ()


def _resolvable(snapshot: GraphSnapshot, focus: Focus, mention: str, kind: str) -> bool:
    ids, _ = resolve_mention(snapshot, focus, mention, {kind})
    return len(ids) == 1


def _row_by_key(snapshot: GraphSnapshot, mention: str, table_id: str | None) -> tuple[str, ...]:
    """Match a row by the number in the mention against row-key aliases ("2 seconds" -> row keyed "2")."""
    match = re.search(r"[+-]?\d+(?:\.\d+)?", mention.replace("−", "-"))
    if match is None:
        try:
            wanted = normalize_math_number(mention)
        except PipelineError:
            return ()
    else:
        wanted = parse_decimal(match.group())
    rows = {node.id for node in snapshot.nodes if node.kind == "row" and (table_id is None or node.parent_id == table_id)}
    found = []
    for alias in snapshot.aliases:
        if alias.node_id in rows:
            try:
                if parse_decimal(alias.text.strip()) == wanted:
                    found.append(alias.node_id)
            except PipelineError:
                continue
    return tuple(dict.fromkeys(found))


def _column_by_words(snapshot: GraphSnapshot, mention: str, table_id: str | None) -> tuple[str, ...]:
    """Match a column whose bare header words all occur in the mention ("the bright light rate" -> "Bright (...)").
    Only a unique match in the table is used; otherwise the learner is asked."""
    words = set(re.findall(r"[a-z0-9]+", mention.casefold()))
    found = []
    for node in snapshot.nodes:
        if node.kind != "column" or (table_id is not None and node.parent_id != table_id):
            continue
        header = set(re.findall(r"[a-z0-9]+", re.sub(r"\([^)]*\)", "", node.name).casefold()))
        if header and header <= words:
            found.append(node.id)
    return tuple(found) if len(found) == 1 else ()


def _table_parent(snapshot: GraphSnapshot, node_id: str | None) -> str | None:
    """Find the table ancestor of a focused row, column or cell."""
    nodes = {node.id: node for node in snapshot.nodes}
    seen = set()
    while node_id in nodes and node_id not in seen:
        seen.add(node_id)
        node = nodes[node_id]
        if node.kind == "table":
            return node.id
        node_id = node.parent_id
    return None


def resolve_entities(intent: IntentCandidate, focus: Focus, snapshot: GraphSnapshot) -> BoundIntent:
    """Bind operands and parameters against the scoped focus and validated graph, preserving missing slots."""
    validate_focus(snapshot, focus)
    operation = intent.operation
    mentions = list(intent.mentions)
    entities = []
    bindings = []
    issues = []
    nodes = {node.id: node for node in snapshot.nodes}

    def bind(mention: str | None, slot: str, kinds: set[str], relative_to: str | None = None) -> None:
        if mention is None:
            entities.append(None)
            issues.append(ResolutionIssue(slot))
            return
        ids, claims = resolve_mention(snapshot, focus, mention, kinds, relative_to)
        entities.append(ids[0] if len(ids) == 1 else None)
        if len(ids) != 1:
            issues.append(ResolutionIssue(slot, _display_choices(snapshot, ids)))
        else:
            bindings.extend(claims)

    if operation == "COMPARE_AT":
        if len(mentions) == 1 and "lhs" in intent.missing_slots:
            bind(None, "lhs", _MATH_KINDS)
            bind(mentions[0], "rhs", _MATH_KINDS, entities[0])
        else:
            bind(mentions[0] if mentions else None, "lhs", _MATH_KINDS)
            bind(mentions[1] if len(mentions) > 1 else None, "rhs", _MATH_KINDS, entities[0])
        if len(mentions) > 2:
            issues.append(ResolutionIssue("intent"))
        if entities[0] is not None and entities[0] == entities[1]:
            issues.append(ResolutionIssue("rhs"))
    elif operation in ("VALUE_AT", "EXTREMUM"):
        bind(mentions[0] if mentions else "this", "entity", _MATH_KINDS)
        if len(mentions) > 1:
            issues.append(ResolutionIssue("entity"))
    elif operation == "TABLE_LOOKUP":
        selected, _ = resolve_mention(snapshot, focus, mentions[0] if len(mentions) == 1 else "this", {"cell"})
        if len(selected) == 1 and len(mentions) <= 1:
            entities.append(selected[0])
        else:
            focus_candidates = anchor_candidates(snapshot, focus, "this one").candidates
            parents = {parent for candidate in focus_candidates if (parent := _table_parent(snapshot, candidate.node_id)) is not None}
            if len(mentions) == 3:
                bind(mentions[0], "table", {"table"})
                row, column = mentions[1:]
            elif len(mentions) == 2:
                entities.append(next(iter(parents)) if len(parents) == 1 else None)
                if entities[0] is None:
                    issues.append(ResolutionIssue("table", _display_choices(snapshot, tuple(sorted(parents)))))
                row, column = mentions
            else:
                if len(mentions) == 1:
                    bind(mentions[0], "table", {"table"})
                else:
                    entities.append(next(iter(parents)) if len(parents) == 1 else None)
                    if entities[0] is None:
                        issues.append(ResolutionIssue("table"))
                row, column = None, None
            table_id = entities[0] if entities else None

            def is_row(mention: str) -> bool:
                return _resolvable(snapshot, focus, mention, "row") or len(_row_by_key(snapshot, mention, table_id)) == 1

            if row is not None and column is not None and not is_row(row) \
                    and _resolvable(snapshot, focus, row, "column") and is_row(column):
                row, column = column, row  # the learner named the column first ("height at 2 seconds")
            row_ids = _row_by_key(snapshot, row, entities[0] if entities else None) if row is not None and not _resolvable(snapshot, focus, row, "row") else ()
            if len(row_ids) == 1:
                entities.append(row_ids[0])
            else:
                bind(row, "row", {"row"})
            column_ids = _column_by_words(snapshot, column, table_id) if column is not None and not _resolvable(snapshot, focus, column, "column") else ()
            if len(column_ids) == 1:
                entities.append(column_ids[0])
            else:
                bind(column, "column", {"column"})
            if entities[0] is not None:
                for index, slot in ((1, "row"), (2, "column")):
                    if entities[index] is not None and _table_parent(snapshot, entities[index]) != entities[0]:
                        entities[index] = None
                        issues.append(ResolutionIssue(slot))
    elif operation in ("FOLLOW_EDGE", "EXPLAIN"):
        kinds = {node.kind for node in snapshot.nodes}
        if operation == "FOLLOW_EDGE" and intent.predicate is not None:
            # "What comes after X" can only mean an X that takes part in that relation (e.g. a diagram box,
            # not a plain text block with the same words).
            linked = {nodes[node_id].kind for edge in snapshot.edges if edge.predicate == intent.predicate
                      and edge.status == "accepted" for node_id in (edge.subject_id, edge.object_id) if node_id in nodes}
            kinds = linked or kinds
        mention = mentions[0] if mentions else "this"
        if operation == "EXPLAIN" and mentions and not resolve_mention(snapshot, focus, mention, kinds)[0]:
            # "Why is the tangent to q not horizontal?" quotes a phrase of the selected text, not a named item.
            # Node names are truncated, so also read the selected block's accepted source text.
            focus_text = " ".join([normalize_label(node.name) for node in snapshot.nodes if node.item_id == focus.item_id]
                                  + [normalize_label(" ".join((item.raw_text or "").split())) for item in snapshot.evidence
                                     if item.review_state == "accepted" and getattr(item.location, "block_id", None) == focus.item_id])
            if normalize_label(mention).removeprefix("the ") in focus_text:
                mention = "this"
        if operation == "FOLLOW_EDGE" or mentions:
            bind(mention, "entity", kinds)
    elif operation in ("FOLLOW_UP", "UNKNOWN"):
        issues.append(ResolutionIssue("intent"))

    x = intent.x
    if operation in ("VALUE_AT", "COMPARE_AT") and x is None:
        if not intent.x_explicit and "x" not in intent.missing_slots and focus.cursor_x is not None:
            x = parse_decimal(focus.cursor_x)
        else:
            issues.append(ResolutionIssue("x"))
    extremum = intent.extremum
    if operation == "EXTREMUM" and extremum is None:
        issues.append(ResolutionIssue("extremum"))
    predicate = intent.predicate
    direction = intent.direction or ("outgoing" if operation == "FOLLOW_EDGE" else None)
    if operation == "FOLLOW_EDGE" and predicate is None and entities and entities[0] is not None:
        kind = nodes[entities[0]].kind
        if kind in ("visual_state", "observation"):
            # SUPERSEDES runs from the newer state to the older one, opposite reading order.
            predicate = "SUPERSEDES"
            direction = "outgoing" if direction == "incoming" else "incoming"
        else:
            predicate = "FLOWS_TO" if kind == "diagram_component" else "READING_ORDER"
    for slot in intent.missing_slots:
        if slot != "x" and not any(issue.slot == slot for issue in issues):
            issues.append(ResolutionIssue(slot))
    return BoundIntent(operation, focus, tuple(entities), x, intent.unit, extremum, predicate,
                       direction, tuple(dict.fromkeys(bindings)), tuple(dict.fromkeys(issues)))


def same_topic(previous: Focus, current: Focus) -> bool:
    """Require the same pinned lesson, item, visual and selection epoch for implicit carry-over."""
    return (previous.lesson_id, previous.revision, previous.item_id, previous.visual_id, previous.selection_epoch) == (
        current.lesson_id, current.revision, current.item_id, current.visual_id, current.selection_epoch)


def resolve_followup(candidate: IntentCandidate, focus: Focus, snapshot: GraphSnapshot,
                     previous: BoundIntent | None) -> BoundIntent:
    """Carry validated operands only within the previous scoped topic, or fill a pending clarification slot."""
    if candidate.operation != "FOLLOW_UP" or previous is None or not same_topic(previous.focus, focus):
        return resolve_entities(candidate, focus, snapshot)
    if previous.operation in ("VALUE_AT", "COMPARE_AT") and candidate.x_explicit:
        issues = tuple(issue for issue in previous.issues if issue.slot != "x")
        if candidate.x is None:
            issues += (ResolutionIssue("x"),)
        return replace(previous, focus=focus, x=candidate.x, issues=issues)
    if previous.issues and candidate.mentions:
        issue = previous.issues[0]
        entity_slots = {"lhs": 0, "rhs": 1, "entity": 0, "table": 0, "row": 1, "column": 2}
        if issue.slot in entity_slots and entity_slots[issue.slot] < len(previous.entities):
            index = entity_slots[issue.slot]
            kinds = ({issue.slot} if issue.slot in ("table", "row", "column") else _MATH_KINDS
                     if previous.operation in ("VALUE_AT", "COMPARE_AT", "EXTREMUM") else {node.kind for node in snapshot.nodes})
            relative = previous.entities[0] if issue.slot == "rhs" else None
            ids, claims = resolve_mention(snapshot, focus, candidate.mentions[0], kinds, relative)
            if len(ids) == 1 and not (previous.operation == "COMPARE_AT" and ids[0] in [entity for i, entity in enumerate(previous.entities) if i != index]):
                entities = list(previous.entities)
                entities[index] = ids[0]
                return replace(previous, focus=focus, entities=tuple(entities),
                               binding_claim_ids=tuple(dict.fromkeys((*previous.binding_claim_ids, *claims))),
                               issues=tuple(item for item in previous.issues if item.slot != issue.slot))
    return resolve_entities(candidate, focus, snapshot)


def choose_clarification(issues: tuple[ResolutionIssue, ...]) -> str:
    """Ask one short question for the first unresolved parameter or meaning."""
    issue = issues[0] if issues else ResolutionIssue("intent")
    if len(issue.options) >= 2:
        return "Do you mean " + " or ".join(issue.options[:4]) + "?"
    questions = {"x": "Which x value did you mean?", "lhs": "Which curve should I compare first?",
                 "rhs": "Which other curve should I compare?", "entity": "Which item do you mean?",
                 "table": "Which table do you mean?", "row": "Which row do you mean?", "column": "Which column do you mean?",
                 "extremum": "Do you want the minimum, maximum, or vertex?", "relation": "Which relationship should I follow?"}
    return questions.get(issue.slot, "What would you like to know about the selected material?")
