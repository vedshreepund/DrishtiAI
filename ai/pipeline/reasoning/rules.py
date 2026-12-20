"""Exact decimal arithmetic over validated quadratic parameters and typed quantities."""

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, localcontext
from typing import Literal

from ..contracts import require_text, require_text_tuple
from ..errors import InputValidationError
from .errors import InsufficientEvidenceError, PlanValidationError

MAX_INPUT = Decimal("1000000")
MAX_RESULT = Decimal("10000000000000000000")
MAX_INPUT_SCALE = 12
_NUMBER = r"(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)"


def parse_decimal(value: str | int | float | Decimal) -> Decimal:
    """Convert a bounded ordinary numeric input exactly, rejecting code and non-finite values."""
    if isinstance(value, str):
        text = value.strip().replace("−", "-")
        if len(text) > 32 or not re.fullmatch(rf"[+-]?{_NUMBER}", text):
            raise PlanValidationError("Expected a bounded ordinary decimal number.")
    elif type(value) in (int, float) or isinstance(value, Decimal):
        text = str(value)
        if len(text) > 64:
            raise PlanValidationError("Numeric input exceeds the supported range.")
    else:
        raise PlanValidationError("Expected a numeric literal.")
    try:
        number = Decimal(text)
    except (InvalidOperation, ValueError) as exc:
        raise PlanValidationError("Invalid numeric literal.") from exc
    if not number.is_finite() or number.copy_abs() > MAX_INPUT or number.as_tuple().exponent < -MAX_INPUT_SCALE:
        raise PlanValidationError("Numeric input exceeds bounded range or precision.")
    return Decimal(0) if number == 0 else number


def decimal_text(value: Decimal) -> str:
    """Format a finite bounded result in ordinary decimal notation without negative zero."""
    if not isinstance(value, Decimal) or not value.is_finite() or value.copy_abs() > MAX_RESULT or value.as_tuple().exponent < -36:
        raise PlanValidationError("Numeric result exceeds bounded range or precision.")
    if value == 0:
        return "0"
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def parse_vertex_expression(expression: str) -> tuple[Decimal, Decimal, Decimal]:
    """Parse only the validated single-variable vertex form a(x-h)^2+k; never execute text."""
    require_text(expression, "expression")
    if len(expression) > 200:
        raise InsufficientEvidenceError("Unsupported equation syntax.")
    normalized = re.sub(r"\s+", "", expression.replace("−", "-").replace("²", "^2").replace("×", "*").replace("·", "*"))
    # Optional ordinary function label, then a bounded coefficient, vertex shift and constant.
    pattern = rf"(?:[A-Za-z][A-Za-z0-9_]*\(x\)=|y=)?(?P<a>[+-]?(?:{_NUMBER})?)\*?\(x(?P<h>[+-]{_NUMBER})?\)\^2(?P<k>[+-]{_NUMBER})?"
    match = re.fullmatch(pattern, normalized)
    if match is None:
        raise InsufficientEvidenceError("Only validated quadratic vertex form is supported.")
    coefficient = match.group("a")
    a = parse_decimal("1" if coefficient in ("", "+") else "-1" if coefficient == "-" else coefficient)
    h = -parse_decimal(match.group("h") or "0")
    k = parse_decimal(match.group("k") or "0")
    if a == 0:
        raise InsufficientEvidenceError("A zero leading coefficient is not quadratic.")
    return a, h, k


@dataclass(frozen=True, slots=True)
class Quadratic:
    """Validated mathematical parameters, closed domain bounds, plot range and output unit."""

    a: Decimal
    h: Decimal
    k: Decimal
    unit: str
    domain_min: Decimal | None = None
    domain_max: Decimal | None = None
    plot_min: Decimal | None = None
    plot_max: Decimal | None = None

    def __post_init__(self) -> None:
        for name in ("a", "h", "k", "domain_min", "domain_max", "plot_min", "plot_max"):
            value = getattr(self, name)
            if value is not None or name in ("a", "h", "k"):
                if not isinstance(value, Decimal):
                    raise PlanValidationError("Quadratic parameters require checked Decimal values.")
                parse_decimal(value)
        if self.a == 0:
            raise InsufficientEvidenceError("A zero leading coefficient is not quadratic.")
        require_text(self.unit, "quantity unit")
        for lower, upper in ((self.domain_min, self.domain_max), (self.plot_min, self.plot_max)):
            if lower is not None and upper is not None and lower > upper:
                raise InsufficientEvidenceError("Reversed quadratic bounds.")


@dataclass(frozen=True, slots=True)
class Quantity:
    """Exact value and unit with a deterministic calculation trace."""

    value: Decimal
    unit: str
    derivation: tuple[str, ...]
    outside_plot: bool = False

    def __post_init__(self) -> None:
        decimal_text(self.value)
        require_text(self.unit, "quantity unit")
        require_text_tuple(self.derivation, "derivation", unique=False)
        if type(self.outside_plot) is not bool:
            raise InputValidationError("outside_plot must be boolean.")


@dataclass(frozen=True, slots=True)
class Comparison:
    """Signed difference with an explicitly ordered relation."""

    difference: Decimal
    relation: Literal["higher", "lower", "equal"]
    unit: str
    derivation: tuple[str, ...]
    outside_plot: bool


@dataclass(frozen=True, slots=True)
class Extremum:
    """One or more minimizing/maximizing positions, or an unbounded result."""

    kind: Literal["minimum", "maximum", "vertex"]
    positions: tuple[Decimal, ...]
    value: Quantity | None
    derivation: tuple[str, ...]


def evaluate_quadratic(coefficients: Quadratic, x: Decimal) -> Quantity:
    """Evaluate a(x-h)^2+k exactly within the validated mathematical domain."""
    if not isinstance(coefficients, Quadratic):
        raise PlanValidationError("Expected checked quadratic parameters.")
    x = parse_decimal(x)
    if ((coefficients.domain_min is not None and x < coefficients.domain_min)
            or (coefficients.domain_max is not None and x > coefficients.domain_max)):
        raise InsufficientEvidenceError("Requested x lies outside the supported mathematical domain.")
    with localcontext() as ctx:
        ctx.prec = 64
        delta = x - coefficients.h
        squared = delta * delta
        value = coefficients.a * squared + coefficients.k
    outside = ((coefficients.plot_min is not None and x < coefficients.plot_min)
               or (coefficients.plot_max is not None and x > coefficients.plot_max))
    trace = (f"x − h = {decimal_text(x)} − ({decimal_text(coefficients.h)}) = {decimal_text(delta)}",
             f"(x − h)^2 = {decimal_text(squared)}",
             f"a(x − h)^2 + k = {decimal_text(coefficients.a)} × {decimal_text(squared)} + ({decimal_text(coefficients.k)}) = {decimal_text(value)}")
    return Quantity(value, coefficients.unit, trace, outside)


_UNIT_NAMES = {
    "m": ("m", "metre", "metres", "meter", "meters"), "cm": ("cm", "centimetre", "centimetres", "centimeter", "centimeters"),
    "mm": ("mm", "millimetre", "millimetres", "millimeter", "millimeters"), "km": ("km", "kilometre", "kilometres", "kilometer", "kilometers"),
    "s": ("s", "sec", "secs", "second", "seconds"), "min": ("min", "mins", "minute", "minutes"), "h": ("h", "hr", "hrs", "hour", "hours"),
    "g": ("g", "gram", "grams", "gramme", "grammes"), "kg": ("kg", "kilogram", "kilograms", "kilogramme", "kilogrammes"),
    "°C": ("°c", "degc", "deg c", "degree c", "degrees c", "celsius", "degree celsius", "degrees celsius", "degrees centigrade"),
    "°F": ("°f", "degf", "deg f", "fahrenheit", "degree fahrenheit", "degrees fahrenheit"),
    "L": ("l", "litre", "litres", "liter", "liters"), "mL": ("ml", "millilitre", "millilitres", "milliliter", "milliliters"),
    "N": ("n", "newton", "newtons"), "J": ("j", "joule", "joules"), "W": ("w", "watt", "watts"), "Pa": ("pa", "pascal", "pascals"),
    "unitless": ("unitless", "unit", "units", "no unit", "no units"),
}
_UNIT_LOOKUP = {name: canonical for canonical, names in _UNIT_NAMES.items() for name in names}


def canonical_unit(unit: str | None) -> str | None:
    """Normalise spoken or printed unit names for comparison only (never converts between units):
    "metres" -> "m", "degrees Celsius" -> "°C", "bubbles per minute" -> "bubbles/min"."""
    if unit is None:
        return None
    text = " ".join(unit.replace("º", "°").strip().casefold().split())
    if " per " in text or "/" in text:
        parts = [part.strip() for part in re.split(r"\s+per\s+|/", text)]
        return "/".join(_UNIT_LOOKUP.get(part, part) for part in parts)
    return _UNIT_LOOKUP.get(text, text)


def compare_values(lhs: Quantity, rhs: Quantity, unit: str | None = None) -> Comparison:
    """Subtract the right operand from the left after checking exact unit compatibility."""
    if not isinstance(lhs, Quantity) or not isinstance(rhs, Quantity):
        raise PlanValidationError("Comparison requires two checked quantities.")
    if lhs.unit != rhs.unit or (unit is not None and canonical_unit(unit) != canonical_unit(lhs.unit)):
        raise InsufficientEvidenceError("Comparison requires compatible units; conversion is unsupported.")
    with localcontext() as ctx:
        ctx.prec = 64
        difference = lhs.value - rhs.value
    relation = "higher" if difference > 0 else "lower" if difference < 0 else "equal"
    trace = (f"{decimal_text(lhs.value)} − ({decimal_text(rhs.value)}) = {decimal_text(difference)}",)
    return Comparison(difference, relation, lhs.unit, trace, lhs.outside_plot or rhs.outside_plot)


def evaluate_extremum(coefficients: Quadratic, kind: Literal["minimum", "maximum", "vertex"]) -> Extremum:
    """Find a checked vertex or bounded-domain extreme, including equal endpoints."""
    if not isinstance(coefficients, Quadratic) or kind not in ("minimum", "maximum", "vertex"):
        raise PlanValidationError("Unsupported extremum operation.")
    h = coefficients.h
    low, high = coefficients.domain_min, coefficients.domain_max
    contains_vertex = (low is None or low <= h) and (high is None or h <= high)
    if kind == "vertex":
        if not contains_vertex:
            raise InsufficientEvidenceError("The algebraic vertex is outside the supported domain.")
        value = evaluate_quadratic(coefficients, h)
        return Extremum(kind, (h,), value, (f"Vertex-form position x = {decimal_text(h)}", *value.derivation))
    unbounded_side = (kind == "maximum" and coefficients.a > 0) or (kind == "minimum" and coefficients.a < 0)
    if unbounded_side and (low is None or high is None):
        return Extremum(kind, (), None, ("The quadratic is unbounded in the requested direction on the validated domain.",))
    candidates = {position for position in (low, high) if position is not None}
    if contains_vertex:
        candidates.add(h)
    values = [(x, evaluate_quadratic(coefficients, x)) for x in sorted(candidates)]
    if not values:
        raise InsufficientEvidenceError("No supported extremum positions.")
    chosen = (min if kind == "minimum" else max)(quantity.value for _, quantity in values)
    positions = tuple(x for x, quantity in values if quantity.value == chosen)
    value = next(quantity for _, quantity in values if quantity.value == chosen)
    trace = tuple(f"At x = {decimal_text(x)}, y = {decimal_text(quantity.value)}" for x, quantity in values)
    return Extremum(kind, positions, value, trace)
