"""Compare stated quantities with a separate, data-only calculation."""

from decimal import Decimal, DecimalException
from fractions import Fraction
from pathlib import Path
from typing import NamedTuple

from .inventory import label, read_json
from .model import LibraryError


class _Quantity(NamedTuple):
    value: Fraction
    dimensions: tuple[int, ...]


# Power of ten to SI, then exponents of kg, m and s.
_UNITS = {
    "1": (0, (0, 0, 0)),
    "%": (-2, (0, 0, 0)),
    "g": (-3, (1, 0, 0)),
    "kg": (0, (1, 0, 0)),
    "mm": (-3, (0, 1, 0)),
    "cm": (-2, (0, 1, 0)),
    "m": (0, (0, 1, 0)),
    "mm2": (-6, (0, 2, 0)),
    "cm2": (-4, (0, 2, 0)),
    "m2": (0, (0, 2, 0)),
    "L": (-3, (0, 3, 0)),
    "m3": (0, (0, 3, 0)),
    "s": (0, (0, 0, 1)),
    "m/s": (0, (0, 1, -1)),
    "m/s2": (0, (0, 1, -2)),
    "kg/m3": (0, (1, -3, 0)),
    "N": (0, (1, 1, -2)),
    "kN": (3, (1, 1, -2)),
    "Pa": (0, (1, -1, -2)),
    "kPa": (3, (1, -1, -2)),
    "MPa": (6, (1, -1, -2)),
}


def _unit(name: object) -> _Quantity:
    if not isinstance(name, str) or name not in _UNITS:
        raise LibraryError("Unsupported calculation unit")
    exponent, dimensions = _UNITS[name]
    return _Quantity(Fraction(10) ** exponent, dimensions)


def _number(value: object) -> Fraction:
    if type(value) not in (int, float, Decimal):
        raise LibraryError("Expected a finite number")
    if type(value) is int:
        if abs(value) >= 10**512:
            raise LibraryError("Calculation number exceeds digit limit")
        return Fraction(value)
    number = Decimal(str(value)) if type(value) is float else value
    if not number.is_finite():
        raise LibraryError("Expected a finite number")
    parts = number.as_tuple()
    if len(parts.digits) > 512 or abs(parts.exponent) > 512:
        raise LibraryError("Calculation number exceeds digit or exponent limit")
    return Fraction(number)


def _quantity(data: object) -> _Quantity:
    if not isinstance(data, dict) or data.keys() != {"value", "unit"}:
        raise LibraryError("Expected a quantity with value and unit")
    unit = _unit(data["unit"])
    return _Quantity(_number(data["value"]) * unit.value, unit.dimensions)


def _combine(op: str, left: _Quantity, right: _Quantity) -> _Quantity:
    a, b = left.value, right.value
    if op in ("+", "-"):
        if left.dimensions != right.dimensions:
            raise LibraryError("Addition and subtraction require matching dimensions")
        return _Quantity(a + b if op == "+" else a - b, left.dimensions)
    if op == "/" and not b:
        raise LibraryError("Division by zero in calculation")
    dimensions = tuple(
        x + y if op == "*" else x - y
        for x, y in zip(left.dimensions, right.dimensions, strict=True)
    )
    return _Quantity(a * b if op == "*" else a / b, dimensions)


def _compute(expression: object, inputs: dict[str, _Quantity], used: set[str]) -> _Quantity:
    nodes = 0

    def visit(node: object, depth: int) -> _Quantity:
        nonlocal nodes
        nodes += 1
        if nodes > 511 or depth > 32:
            raise LibraryError("Calculation expression exceeds size or depth limit")
        if isinstance(node, str):
            if node not in inputs:
                raise LibraryError("Unknown calculation input")
            used.add(node)
            return inputs[node]
        if not isinstance(node, list) or len(node) != 3 or node[0] not in ("+", "-", "*", "/"):
            raise LibraryError("Expected an input name or a binary arithmetic expression")
        result = _combine(node[0], visit(node[1], depth + 1), visit(node[2], depth + 1))
        if max(result.value.numerator.bit_length(), result.value.denominator.bit_length()) > 8192:
            raise LibraryError("Calculation result exceeds arithmetic size limit")
        return result

    return visit(expression, 0)


def _compare(check: dict, result: _Quantity, stated: _Quantity | None) -> list[str]:
    unit = _unit(check["unit"])
    if result.dimensions != unit.dimensions:
        raise LibraryError("Expression and result unit have incompatible dimensions")
    expected = result.value / unit.value
    absolute, relative = _number(check["absolute"]), _number(check["relative"])
    if absolute < 0 or relative < 0:
        raise LibraryError("Tolerances must be nonnegative")
    minimum = _number(check["minimum"]) if "minimum" in check else None
    maximum = _number(check["maximum"]) if "maximum" in check else None
    if minimum is not None and maximum is not None and minimum > maximum:
        raise LibraryError("Calculation bounds are reversed")

    def outside(value: Fraction) -> bool:
        return (minimum is not None and value < minimum) or (
            maximum is not None and value > maximum
        )

    issues = ["calculated_out_of_bounds"] if outside(expected) else []
    if stated is None:
        issues.append("omitted")
    elif stated.dimensions != unit.dimensions:
        issues.append("incompatible_unit")
    else:
        actual = stated.value / unit.value
        if outside(actual):
            issues.append("stated_out_of_bounds")
        if abs(actual - expected) > max(absolute, relative * abs(expected)):
            issues.append("outside_tolerance")
    return issues


def check_calculation(spec: object, stated: object) -> dict:
    """Check every requested result. Issue lists follow specification order."""
    if not isinstance(spec, dict) or spec.keys() != {"inputs", "checks"}:
        raise LibraryError("Expected inputs and checks")
    raw_inputs, checks = spec["inputs"], spec["checks"]
    if not isinstance(raw_inputs, dict) or not raw_inputs:
        raise LibraryError("Expected a nonempty input mapping")
    if not isinstance(checks, list) or not checks:
        raise LibraryError("Expected a nonempty check list")
    if not isinstance(stated, dict):
        raise LibraryError("Expected a mapping of stated quantities")
    inputs = {label(name): _quantity(q) for name, q in raw_inputs.items()}
    answers = {label(name): _quantity(q) for name, q in stated.items()}
    used = set()
    seen = set()
    issues = []
    required = {"id", "expression", "unit", "absolute", "relative"}
    allowed = required | {"minimum", "maximum"}
    for check in checks:
        if not isinstance(check, dict) or not required <= check.keys() <= allowed:
            raise LibraryError("Unexpected or missing calculation check field")
        name = label(check["id"])
        if name in seen:
            raise LibraryError("Duplicate calculation check ID")
        seen.add(name)
        result = _compute(check["expression"], inputs, used)
        issues.append(_compare(check, result, answers.get(name)))
    if answers.keys() - seen or inputs.keys() - used:
        raise LibraryError("Unexpected stated result or unused calculation input")
    return {
        "total": len(issues),
        "passed": sum(not row for row in issues),
        "omitted": sum("omitted" in row for row in issues),
        "issues": issues,
    }


def _run(args):
    try:
        spec = read_json(args.spec, parse_float=Decimal)
        stated = read_json(args.stated, parse_float=Decimal)
    except DecimalException:
        raise LibraryError("Invalid calculation number") from None
    return check_calculation(spec, stated)


def register(commands):
    description = "Check stated quantities against independent arithmetic, units and tolerances"
    sub = commands.add_parser("check-calculation", help=description, description=description)
    sub.add_argument("spec", type=Path, help="JSON input quantities and check definitions")
    sub.add_argument("stated", type=Path, help="JSON mapping of result IDs to stated quantities")
    sub.set_defaults(handler=_run)
