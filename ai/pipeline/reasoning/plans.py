"""Compile and execute a restricted symbolic plan, then independently verify its answer."""

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from ..contracts import Answer, EvidenceLink, require_integer, require_text, require_text_tuple
from ..graph.schema import GraphRef
from ..graph.search import EvidenceBundle
from .errors import InsufficientEvidenceError, PlanValidationError
from .grounding import (QuadraticOperand, Statement, explain_claims, follow_relation, quadratic_operand, read_source,
                        support_ids, table_lookup)
from .resolution import BoundIntent
from .rules import Comparison, Extremum, Quantity, canonical_unit, compare_values, decimal_text, evaluate_extremum, evaluate_quadratic, parse_decimal

Action = Literal["EVALUATE_QUADRATIC", "COMPARE_VALUES", "EXTREMUM", "TABLE_LOOKUP", "FOLLOW_RELATION", "READ_SOURCE", "EXPLAIN_CLAIMS"]
ACTIONS = ("EVALUATE_QUADRATIC", "COMPARE_VALUES", "EXTREMUM", "TABLE_LOOKUP", "FOLLOW_RELATION", "READ_SOURCE", "EXPLAIN_CLAIMS")


@dataclass(frozen=True, slots=True)
class PlanStep:
    """Allowlisted action with scoped graph operands, numeric literal or earlier step references."""

    action: Action
    entity_ids: tuple[str, ...] = ()
    x: Decimal | None = None
    references: tuple[int, ...] = ()
    parameter: str | None = None
    direction: str | None = None

    def __post_init__(self) -> None:
        if self.action not in ACTIONS:
            raise PlanValidationError("Unsupported symbolic action.")
        require_text_tuple(self.entity_ids, "plan entity IDs")
        if self.x is not None:
            if not isinstance(self.x, Decimal):
                raise PlanValidationError("Plan x requires a checked decimal literal.")
            parse_decimal(self.x)
        if type(self.references) is not tuple:
            raise PlanValidationError("Step references must be a tuple.")
        for reference in self.references:
            require_integer(reference, "step reference")
        for value in (self.parameter, self.direction):
            if value is not None:
                require_text(value, "plan parameter")


@dataclass(frozen=True, slots=True)
class Plan:
    """Ordered symbolic steps pinned to the resolved meaning and graph revision."""

    bound: BoundIntent
    ref: GraphRef
    steps: tuple[PlanStep, ...]


@dataclass(frozen=True, slots=True)
class CheckedPlan:
    """Plan whose operands and support have been independently validated."""

    plan: Plan
    operands: tuple[QuadraticOperand, ...]
    statement: Statement | None
    binding_claim_ids: tuple[str, ...]
    binding_evidence_ids: tuple[str, ...]
    max_steps: int


@dataclass(frozen=True, slots=True)
class AnswerDraft:
    """Deterministic rendering and trace of an executed restricted plan."""

    answer: str
    spoken_text: str
    derivation: tuple[str, ...]
    claim_ids: tuple[str, ...]
    evidence_ids: tuple[str, ...]
    entity_ids: tuple[str, ...]


def compile_plan(bound: BoundIntent, support: EvidenceBundle) -> Plan:
    """Compile every supported intent into a fixed, explicit action sequence."""
    if not isinstance(bound, BoundIntent) or not bound.ready or not isinstance(support, EvidenceBundle):
        raise PlanValidationError("Plan requires a fully resolved intent and evidence bundle.")
    if (bound.focus.lesson_id, bound.focus.revision) != (support.ref.scope.lesson_id, support.ref.scope.revision):
        raise PlanValidationError("Resolved intent does not match the support revision.")
    entities = tuple(bound.entities)
    if not set(entities) <= {node.id for node in support.graph.nodes}:
        raise InsufficientEvidenceError("A bound entity is missing from validated retrieval.")
    operation = bound.operation
    if operation == "COMPARE_AT" and len(entities) == 2 and entities[0] != entities[1] and bound.x is not None:
        steps = (PlanStep("EVALUATE_QUADRATIC", (entities[0],), bound.x),
                 PlanStep("EVALUATE_QUADRATIC", (entities[1],), bound.x),
                 PlanStep("COMPARE_VALUES", references=(0, 1), parameter=bound.unit))
    elif operation == "VALUE_AT" and len(entities) == 1 and bound.x is not None:
        steps = (PlanStep("EVALUATE_QUADRATIC", entities, bound.x),)
    elif operation == "EXTREMUM" and len(entities) == 1 and bound.extremum in ("minimum", "maximum", "vertex"):
        steps = (PlanStep("EXTREMUM", entities, parameter=bound.extremum),)
    elif operation == "TABLE_LOOKUP" and len(entities) in (1, 3):
        steps = (PlanStep("TABLE_LOOKUP", entities, parameter=bound.unit),)
    elif operation == "FOLLOW_EDGE" and len(entities) == 1 and bound.predicate and bound.direction:
        steps = (PlanStep("FOLLOW_RELATION", entities, parameter=bound.predicate, direction=bound.direction),)
    elif operation in ("READ", "DESCRIBE") and not entities:
        steps = (PlanStep("READ_SOURCE"),)
    elif operation == "EXPLAIN" and len(entities) <= 1:
        steps = (PlanStep("EXPLAIN_CLAIMS", entities),)
    else:
        raise PlanValidationError("Unsupported or incomplete checked intent operation.")
    return Plan(bound, support.ref, steps)


def _requested_unit(unit: str | None, actual: str) -> str | None:
    """Interpret generic mathematical units without performing physical conversion."""
    if unit is None:
        return None
    return "unitless" if actual == "unitless" and unit.casefold() in ("unit", "units", "unitless") else unit


def validate_plan(plan: Plan, support: EvidenceBundle, max_steps: int = 12) -> CheckedPlan:
    """Recompile shape, enforce budget, and validate graph operands, domains, units and support."""
    require_integer(max_steps, "plan step budget", 1)
    if not isinstance(plan, Plan) or type(plan.steps) is not tuple or not plan.steps or len(plan.steps) > max_steps:
        raise PlanValidationError("Symbolic plan exceeds its configured step budget or shape.")
    if plan != compile_plan(plan.bound, support):
        raise PlanValidationError("Plan steps do not match the resolved meaning.")
    for index, step in enumerate(plan.steps):
        if any(reference >= index for reference in step.references):
            raise PlanValidationError("Plan references must name earlier steps.")
    bound = plan.bound
    selected_claims = {claim.id: claim for claim in support.graph.claims}
    if not set(bound.binding_claim_ids) <= selected_claims.keys():
        raise InsufficientEvidenceError("Resolved entity binding lacks validated support.")
    binding_evidence = support_ids(support, tuple(selected_claims[claim_id] for claim_id in bound.binding_claim_ids))
    operands = ()
    statement = None
    if bound.operation in ("VALUE_AT", "COMPARE_AT", "EXTREMUM"):
        operands = tuple(quadratic_operand(support, entity) for entity in bound.entities)
        units = {operand.coefficients.unit for operand in operands}
        if len(units) != 1:
            raise InsufficientEvidenceError("Comparison operands have incompatible units.")
        actual = next(iter(units))
        requested = _requested_unit(bound.unit, actual)
        if requested is not None and canonical_unit(requested) != canonical_unit(actual):
            raise InsufficientEvidenceError("Requested mathematical unit conversion is unsupported.")
        for operand in operands:
            coefficients = operand.coefficients
            if bound.operation != "EXTREMUM":
                x = parse_decimal(bound.x)
                if ((coefficients.domain_min is not None and x < coefficients.domain_min)
                        or (coefficients.domain_max is not None and x > coefficients.domain_max)):
                    raise InsufficientEvidenceError("Requested x lies outside the validated mathematical domain.")
            elif bound.extremum == "vertex" and ((coefficients.domain_min is not None and coefficients.h < coefficients.domain_min)
                                                or (coefficients.domain_max is not None and coefficients.h > coefficients.domain_max)):
                raise InsufficientEvidenceError("Vertex lies outside the supported domain.")
    elif bound.operation in ("READ", "DESCRIBE"):
        statement = read_source(support, bound)
    elif bound.operation == "EXPLAIN":
        statement = explain_claims(support, bound)
    elif bound.operation == "TABLE_LOOKUP":
        statement = table_lookup(support, bound.entities, bound.unit)
    elif bound.operation == "FOLLOW_EDGE":
        statement = follow_relation(support, bound.entities[0], bound.predicate, bound.direction)
    else:
        raise PlanValidationError("Unknown checked operation.")
    return CheckedPlan(plan, operands, statement, bound.binding_claim_ids, binding_evidence, max_steps)


_WORDS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty")


def spoken_number(value: Decimal) -> str:
    """Speak explicit signs and decimal grouping without changing the exact numeric value."""
    text = decimal_text(value)
    sign = "negative " if text.startswith("-") else ""
    text = text.removeprefix("-")
    whole, dot, decimals = text.partition(".")
    spoken = _WORDS[int(whole)] if len(whole) <= 2 and int(whole) <= 20 else whole
    if dot:
        spoken += " point " + " ".join(_WORDS[int(digit)] for digit in decimals)
    return sign + spoken


def _text_unit(unit: str, magnitude: Decimal | None = None) -> str:
    """Render generic mathematical units or the accepted physical unit label."""
    return (" unit" if magnitude == 1 else " units") if unit == "unitless" else f" {unit}"


def _spoken_source(text: str) -> str:
    """Make basic mathematical signs, powers and grouping explicit in source narration."""
    text = text.replace("²", " squared").replace("^2", " squared").replace("×", " times ").replace("*", " times ").replace("÷", " divided by ")
    text = re.sub(r"(?<=[\w)])\s*(?:−|-)\s*(?=\d)", " minus ", text)
    text = re.sub(r"(?<=[\w)])\s*−\s*(?=[a-zA-Z])", " minus ", text)
    text = re.sub(r"(?:−|-)\s*(?=\d)", " negative ", text)
    text = text.replace("=", " equals ").replace("(", " open parenthesis ").replace(")", " close parenthesis ")
    return " ".join(text.split())


def _value_answer(operand: QuadraticOperand, quantity: Quantity, x: Decimal) -> tuple[str, str]:
    """Render a checked single operand value with an explicit extrapolation notice."""
    text = f"{operand.label} has a calculated value of {decimal_text(quantity.value)}{_text_unit(quantity.unit, quantity.value.copy_abs())} at x = {decimal_text(x)}."
    spoken = f"At x equals {spoken_number(x)}, {operand.label} is at {spoken_number(quantity.value)}{_text_unit(quantity.unit, quantity.value.copy_abs())}."
    if quantity.outside_plot:
        note = " This is an algebraic result outside the recorded plotted range."
        text += note
        spoken += note
    return text, spoken


def _comparison_answer(lhs: QuadraticOperand, rhs: QuadraticOperand, first: Quantity, second: Quantity,
                       result: Comparison, x: Decimal) -> tuple[str, str]:
    """Render the actual signed relation with both operands and the checked x value."""
    magnitude = result.difference.copy_abs()
    unit = _text_unit(result.unit, magnitude)
    if result.relation == "equal":
        text = f"{lhs.label} and {rhs.label} are equal at x = {decimal_text(x)}."
        lead = "They are equal."
    else:
        text = f"{lhs.label} is {decimal_text(magnitude)}{unit} {result.relation} than {rhs.label} at x = {decimal_text(x)}."
        lead = f"{spoken_number(magnitude).capitalize()}{unit} {result.relation}."
    text += f" {lhs.symbol} = {decimal_text(first.value)}, {rhs.symbol} = {decimal_text(second.value)}."
    spoken = f"{lead} At x equals {spoken_number(x)}, {lhs.label} is at {spoken_number(first.value)} and {rhs.label} is at {spoken_number(second.value)}."
    if result.outside_plot:
        note = " This is an algebraic result outside the recorded plotted range of at least one curve."
        text += note
        spoken += note
    return text, spoken


def _extremum_answer(operand: QuadraticOperand, result: Extremum) -> tuple[str, str]:
    """Render a checked extremum, preserving tied positions and unbounded results."""
    if result.value is None:
        text = f"{operand.label} has no finite {result.kind} on the validated mathematical domain."
        return text, text
    positions = " and ".join(decimal_text(position) for position in result.positions)
    spoken_positions = " and ".join(spoken_number(position) for position in result.positions)
    unit = _text_unit(result.value.unit, result.value.value.copy_abs())
    text = f"The {result.kind} of {operand.label} is {decimal_text(result.value.value)}{unit} at x = {positions}."
    spoken = f"The {result.kind} of {operand.label} is {spoken_number(result.value.value)}{unit} at x equals {spoken_positions}."
    c = operand.coefficients
    if any((c.plot_min is not None and x < c.plot_min) or (c.plot_max is not None and x > c.plot_max) for x in result.positions):
        text += " At least one calculated position is outside the recorded plotted range."
        spoken += " At least one calculated position is outside the recorded plotted range."
    return text, spoken


def execute_plan(checked: CheckedPlan) -> AnswerDraft:
    """Execute only allowlisted actions against checked operands and captured source statements."""
    if not isinstance(checked, CheckedPlan):
        raise PlanValidationError("Expected an independently checked plan.")
    plan = checked.plan
    bound = plan.bound
    operands = {operand.entity_id: operand for operand in checked.operands}
    outputs = []
    trace = []
    claims = dict.fromkeys(checked.binding_claim_ids)
    evidence = dict.fromkeys(checked.binding_evidence_ids)
    text = spoken = ""
    for step in plan.steps:
        if step.action == "EVALUATE_QUADRATIC":
            operand = operands[step.entity_ids[0]]
            quantity = evaluate_quadratic(operand.coefficients, step.x)
            outputs.append(quantity)
            trace.extend(quantity.derivation)
            claims.update(dict.fromkeys(operand.claim_ids))
            evidence.update(dict.fromkeys(operand.evidence_ids))
            text, spoken = _value_answer(operand, quantity, step.x)
        elif step.action == "COMPARE_VALUES":
            lhs, rhs = (outputs[index] for index in step.references)
            result = compare_values(lhs, rhs, _requested_unit(step.parameter, lhs.unit))
            outputs.append(result)
            trace.extend(result.derivation)
            text, spoken = _comparison_answer(operands[bound.entities[0]], operands[bound.entities[1]], lhs, rhs, result, bound.x)
        elif step.action == "EXTREMUM":
            operand = operands[step.entity_ids[0]]
            result = evaluate_extremum(operand.coefficients, step.parameter)
            outputs.append(result)
            trace.extend(result.derivation)
            claims.update(dict.fromkeys(operand.claim_ids))
            evidence.update(dict.fromkeys(operand.evidence_ids))
            text, spoken = _extremum_answer(operand, result)
        elif step.action in ("TABLE_LOOKUP", "FOLLOW_RELATION", "READ_SOURCE", "EXPLAIN_CLAIMS") and checked.statement is not None:
            statement = checked.statement
            outputs.append(statement)
            trace.extend(statement.derivation)
            claims.update(dict.fromkeys(statement.claim_ids))
            evidence.update(dict.fromkeys(statement.evidence_ids))
            text, spoken = statement.text, _spoken_source(statement.text)
        else:
            raise PlanValidationError("Unknown or incompletely checked symbolic action.")
    if not text or not spoken or not evidence:
        raise InsufficientEvidenceError("Execution has no supported result.")
    return AnswerDraft(text, spoken, tuple(trace), tuple(claims), tuple(evidence), tuple(bound.entities))


def verify_answer(checked: CheckedPlan, draft: AnswerDraft, support: EvidenceBundle, turn_id: str) -> Answer:
    """Revalidate and recompute the result; reject altered text, derivation or citations."""
    require_text(turn_id, "turn ID")
    if not isinstance(checked, CheckedPlan) or not isinstance(draft, AnswerDraft):
        raise PlanValidationError("Expected checked plan and deterministic answer draft.")
    verified = validate_plan(checked.plan, support, checked.max_steps)
    if checked != verified or draft != execute_plan(verified):
        raise PlanValidationError("Answer or calculation trace does not match verified execution.")
    available = {item.id: item for item in support.graph.evidence}
    claims = {edge.id: edge for edge in support.graph.claims}
    if not draft.evidence_ids or not set(draft.claim_ids) <= claims.keys():
        raise InsufficientEvidenceError("Verified answer references unavailable graph claims.")
    required = set(support_ids(support, tuple(claims[claim_id] for claim_id in draft.claim_ids)))
    if not required <= set(draft.evidence_ids):
        raise InsufficientEvidenceError("Verified answer omits required supporting evidence.")
    links = []
    for evidence_id in draft.evidence_ids:
        item = available.get(evidence_id)
        if item is None or item.review_state != "accepted" or item.source_revision != support.ref.scope.revision:
            raise InsufficientEvidenceError("Verified answer contains an unsupported citation.")
        links.append(EvidenceLink(item.id, item.location, item.source_revision))
    return Answer(turn_id, "answered", draft.answer, draft.spoken_text, False, tuple(links), draft.derivation,
                  support.ref.scope.revision)
