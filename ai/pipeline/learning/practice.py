"""Checked practice construction and evaluation without provider-generated answer keys."""

import re
from dataclasses import replace
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from uuid import uuid4

from ..contracts import Answer, require_integer, require_text
from ..errors import InputValidationError, PipelineError
from ..graph.schema import GraphSnapshot, normalize_label
from ..graph.search import EvidenceBundle
from ..reasoning.errors import InsufficientEvidenceError, PlanValidationError
from ..reasoning.grounding import fetch_support, quadratic_operand
from ..reasoning.intent import normalize_math_number
from ..reasoning.plans import CheckedPlan, compile_plan, execute_plan, validate_plan, verify_answer
from ..reasoning.resolution import BoundIntent
from ..reasoning.rules import MAX_RESULT, Quadratic, decimal_text, evaluate_quadratic, parse_decimal
from ..voice.asr import assemble_final
from ..voice.contracts import Transcript
from .contracts import ConceptSelection, PracticeItem
from .state import _Rubric


def _bound(concept: ConceptSelection, operation: str, x: Decimal | None = None) -> BoundIntent:
    entities = () if operation == "READ" else (concept.node_id,)
    return BoundIntent(operation, concept.focus, entities, x, None, None, None, None, (), ())


def checked_answer(bound: BoundIntent, snapshot: GraphSnapshot, max_steps: int, turn_id: str) -> tuple[CheckedPlan, EvidenceBundle, Answer]:
    """Use the normal checked plan compiler, executor and independent verifier."""
    support = fetch_support(bound, snapshot)
    checked = validate_plan(compile_plan(bound, support), support, max_steps)
    answer = verify_answer(checked, execute_plan(checked), support, turn_id)
    return checked, support, answer


def choose_x(coefficients: Quadratic, seed: int, previous_x: float | None = None) -> Decimal:
    """Choose a reproducible alternative value inside the validated domain and plotted bounds."""
    require_integer(seed, "practice seed")
    if seed > 2**31 - 1:
        raise InputValidationError("Practice seed exceeds the supported range.")
    limits = (coefficients.domain_min, coefficients.domain_max, coefficients.plot_min, coefficients.plot_max)
    candidates = (coefficients.h, *(coefficients.h + Decimal(offset) for offset in (-3, -2, -1, 1, 2, 3)),
                  *limits, *(Decimal(value) for value in range(-3, 5)))
    valid = set()
    for candidate in candidates:
        if candidate is None:
            continue
        try:
            result = evaluate_quadratic(coefficients, candidate)
        except PipelineError:
            continue
        if not result.outside_plot:
            valid.add(candidate)
    alternatives = valid - {Decimal(str(previous_x))} if previous_x is not None else valid
    ordered = sorted(alternatives or valid)
    if not ordered:
        raise InsufficientEvidenceError("No supported practice position is available.")
    return ordered[seed % len(ordered)]


def _make_item(concept: ConceptSelection, prompt: str, answer: Answer) -> PracticeItem:
    return PracticeItem(uuid4().hex, uuid4().hex, concept, prompt, answer.citations)


def _quadratic_practice(concept: ConceptSelection, snapshot: GraphSnapshot, seed: int,
                        tolerance: Decimal, max_steps: int) -> _Rubric:
    initial = _bound(concept, "VALUE_AT", Decimal(0))
    operand = quadratic_operand(fetch_support(initial, snapshot), concept.node_id)
    x = choose_x(operand.coefficients, seed, concept.focus.cursor_x)
    checked, _, answer = checked_answer(replace(initial, x=x), snapshot, max_steps, uuid4().hex)
    operand = checked.operands[0]
    quantity = evaluate_quadratic(operand.coefficients, x)
    unit = quantity.unit
    unit_label = "units" if unit == "unitless" else unit
    prompt = f"What is the value of {operand.label} at x = {decimal_text(x)}? Give the numerical value in {unit_label}."
    return _Rubric(_make_item(concept, prompt, answer), "number", decimal_text(quantity.value), unit,
                   tolerance, answer.derivation, answer.answer)


def _table_practice(concept: ConceptSelection, snapshot: GraphSnapshot,
                    tolerance: Decimal, max_steps: int) -> _Rubric:
    checked, support, answer = checked_answer(_bound(concept, "TABLE_LOOKUP"), snapshot, max_steps, uuid4().hex)
    claims = {edge.id: edge for edge in support.graph.claims}
    nodes = {node.id: node for node in support.graph.nodes}
    selected = [claims[claim_id] for claim_id in checked.statement.claim_ids]
    if any(edge.condition_ids or set(edge.qualifiers) - {"unitless"} for edge in selected):
        raise InsufficientEvidenceError("A table practice cell requires unambiguous, unconditional validated values.")
    value = next(edge for edge in selected if edge.predicate == "VALUE" and edge.subject_id == concept.node_id)
    headers = {edge.predicate: nodes[edge.object_id].name for edge in selected
               if edge.predicate in ("HAS_ROW_HEADER", "HAS_COLUMN_HEADER") and edge.subject_id == concept.node_id}
    if len(headers) != 2 or any(normalize_label(label) == normalize_label(str(value.literal)) for label in headers.values()):
        raise InsufficientEvidenceError("Choose a data cell with distinct validated row and column labels.")
    # Name the row by its key ("Time 0 s"), as answers do; "Row 2" means nothing to a learner.
    from ..reasoning.grounding import _bare_header, _row_label
    ids = {edge.predicate: edge.object_id for edge in selected
           if edge.predicate in ("HAS_ROW_HEADER", "HAS_COLUMN_HEADER") and edge.subject_id == concept.node_id}
    prompt = f"What is the {_bare_header(headers['HAS_COLUMN_HEADER'])} for {_row_label(support, nodes, ids['HAS_ROW_HEADER'])}?"
    if type(value.literal) in (int, float):
        units = {nodes[edge.object_id].name for edge in selected if edge.predicate == "HAS_UNIT"}
        unit = next(iter(units)) if len(units) == 1 else "unitless"
        prompt += f" Give the numerical value in {'units' if unit == 'unitless' else unit}."
        return _Rubric(_make_item(concept, prompt, answer), "number", decimal_text(parse_decimal(value.literal)),
                       unit, tolerance, answer.derivation, answer.answer)
    if tolerance != 0:
        raise InputValidationError("A text rubric does not have numerical tolerance.")
    return _Rubric(_make_item(concept, prompt, answer), "text", str(value.literal), None, Decimal(0), (), answer.answer)


def _recall_practice(concept: ConceptSelection, snapshot: GraphSnapshot, seed: int,
                     max_steps: int) -> _Rubric:
    _, support, answer = checked_answer(_bound(concept, "READ"), snapshot, max_steps, uuid4().hex)
    evidence = {item.id: item for item in support.graph.evidence}
    facts = tuple(evidence[link.evidence_id].raw_text for link in answer.citations)
    choices = []
    for fact in facts:
        if not fact or len(fact) > 400:
            continue
        words = tuple(re.finditer(r"\b[A-Za-z][A-Za-z'-]{3,}\b", fact))
        for match in words:
            word = match.group()
            if (word.casefold() not in {"complete", "validated", "source", "statement", "with", "word", "this", "that"}
                    and len(re.findall(r"\b" + re.escape(word) + r"\b", fact, re.IGNORECASE)) == 1):
                choices.append((fact, match.start(), match.end(), word))
    if not choices:
        raise InsufficientEvidenceError("The selected evidence has no suitable validated recall statement.")
    fact, start, end, word = choices[seed % len(choices)]
    missing = fact[:start] + "____" + fact[end:]
    prompt = f"Complete the validated source statement with one word: {missing}"
    return _Rubric(_make_item(concept, prompt, answer), "text", word, None, Decimal(0), (), fact)


def create_practice(concept: ConceptSelection, snapshot: GraphSnapshot, seed: int,
                    max_steps: int, tolerance: Decimal = Decimal(0)) -> _Rubric:
    """Generate a new private rubric by reusing checked mathematical or readable-source plans."""
    require_integer(seed, "practice seed")
    if seed > 2**31 - 1:
        raise InputValidationError("Practice seed exceeds the supported range.")
    tolerance = parse_decimal(tolerance)
    if tolerance < 0:
        raise InputValidationError("Practice tolerance cannot be negative.")
    if concept.kind in ("curve", "equation"):
        return _quadratic_practice(concept, snapshot, seed, tolerance, max_steps)
    if concept.kind == "cell":
        return _table_practice(concept, snapshot, tolerance, max_steps)
    if tolerance != 0:
        raise InputValidationError("A text rubric does not have numerical tolerance.")
    return _recall_practice(concept, snapshot, seed, max_steps)


def _number(text: str) -> Fraction:
    """Accept bounded decimal, number words and rational notation without evaluating expressions."""
    if len(text) > 100:
        raise PlanValidationError("Numeric response is too long.")
    text = text.strip().replace("−", "-")
    ratio = re.fullmatch(r"([+-]?\d{1,20})\s*/\s*([+-]?\d{1,20})", text)
    if ratio:
        numerator, denominator = map(int, ratio.groups())
        if denominator == 0:
            raise PlanValidationError("A fraction denominator cannot be zero.")
        value = Fraction(numerator, denominator)
        if abs(value) > Fraction(MAX_RESULT):
            raise PlanValidationError("Numeric response exceeds supported bounds.")
        return value
    if re.fullmatch(r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d{1,2})?", text):
        try:
            value = Decimal(text)
            decimal_text(value)
            return Fraction(value)
        except (InvalidOperation, OverflowError) as exc:
            raise PlanValidationError("Unsupported numeric response.") from exc
    return Fraction(normalize_math_number(text))


def _canonical_response(text: str, rubric: _Rubric):
    require_text(text, "practice response")
    if len(text) > 2000:
        raise InputValidationError("Practice response exceeds supported length.")
    if rubric.kind == "text":
        value = text.strip().rstrip(".!?").strip()
        if not value:
            raise PlanValidationError("The response contains no answer text.")
        return normalize_label(value)
    text = text.strip()
    unit = " ".join((rubric.unit or "unitless").split())
    acceptable_units = ("unit", "units", "unitless") if unit == "unitless" else (unit,)
    # The prompt names the unit. A bare number uses that unit; explicit mismatches are graded.
    try:
        return _number(text), unit
    except PlanValidationError:
        normalized = " ".join(text.split())
        if unit == "unitless":
            normalized = normalized.casefold()
        for name in acceptable_units:
            if normalized.endswith(name) and len(normalized) > len(name):
                try:
                    return _number(normalized[:-len(name)].rstrip()), unit
                except PlanValidationError:
                    continue
        prefix, separator, suffix = normalized.rpartition(" ")
        if separator and re.fullmatch(r"[^\W\d_][\w/^*²³-]*", suffix):
            return _number(prefix), suffix
        attached = re.fullmatch(r"([+-]?\d+(?:\.\d+)?)([^\W\d_][\w/^*²³-]*)", normalized)
        if attached:
            return _number(attached.group(1)), attached.group(2)
        raise


def _transcript_variations(transcript: Transcript) -> tuple[str, ...]:
    """Preserve alternate full utterances, including uncertain character spans."""
    if transcript != assemble_final(transcript.segments):
        raise InputValidationError("Practice transcript does not match its finalized segments.")
    alternatives = []
    for span in transcript.uncertain_spans:
        if not span.alternatives:
            raise PlanValidationError("A spoken answer contains an unresolved uncertain span.")
        alternatives.extend(transcript.text[:span.start] + choice + transcript.text[span.end:]
                            for choice in span.alternatives)
    offset = 0
    for segment in transcript.segments:
        if not segment.text.strip():
            continue
        start = offset + (1 if offset else 0)
        end = start + len(segment.text)
        alternatives.extend(transcript.text[:start] + item.text + transcript.text[end:]
                            for item in segment.alternatives)
        offset = end
    return tuple(alternatives)


def grade_response(rubric: _Rubric, response: str | Transcript) -> tuple[str, str | None]:
    """Evaluate the private rubric, keeping transcription ambiguity separate from wrong answers."""
    if not isinstance(response, (str, Transcript)):
        raise InputValidationError("Practice takes typed text or a finalized transcript.")
    text = response.text if isinstance(response, Transcript) else response
    try:
        if not text.strip():
            return "clarify", "Please provide your answer."
        actual = _canonical_response(text, rubric)
        if isinstance(response, Transcript):
            for alternative in _transcript_variations(response):
                if _canonical_response(alternative, rubric) != actual:
                    return "clarify", "I heard different possible answers. Please confirm what you said."
    except PlanValidationError:
        return "clarify", "Please confirm the numerical answer." if rubric.kind == "number" else "Please confirm the spoken answer."
    if rubric.kind == "number":
        target = Fraction(Decimal(rubric.expected))
        correct = actual[1] == " ".join(rubric.unit.split()) and abs(actual[0] - target) <= Fraction(rubric.tolerance)
    else:
        correct = actual == _canonical_response(rubric.expected, rubric)
    return ("correct" if correct else "incorrect"), None
