"""A fixed set of typed operators. No generated code is ever executed.

Every operator returns True, False, or raises Uncomparable when the value it was
given cannot be compared to the rule's expected value. Uncomparable is turned into
an "unknown" outcome by the evaluator, never into a pass.
"""
from __future__ import annotations

from typing import Any, Callable


class Uncomparable(Exception):
    """The fact value cannot be compared with the rule's expected value."""


def _require_number(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Uncomparable(f"expected a number, got {type(value).__name__}")
    return float(value)


def between_inclusive(value: Any, bounds: Any) -> bool:
    low, high = bounds
    v = _require_number(value)
    return _require_number(low) <= v <= _require_number(high)


def gte(value: Any, bound: Any) -> bool:
    return _require_number(value) >= _require_number(bound)


def lte(value: Any, bound: Any) -> bool:
    return _require_number(value) <= _require_number(bound)


def equals(value: Any, expected: Any) -> bool:
    if isinstance(expected, bool):
        if not isinstance(value, bool):
            raise Uncomparable("expected a boolean")
        return value is expected
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        return _require_number(value) == _require_number(expected)
    return value == expected


def is_true(value: Any, expected: Any = True) -> bool:
    if not isinstance(value, bool):
        raise Uncomparable("expected a boolean")
    return value is expected


def in_set(value: Any, options: Any) -> bool:
    if not isinstance(options, (list, tuple, set)):
        raise Uncomparable("expected a list of options")
    return value in options


OPERATORS: dict[str, Callable[[Any, Any], bool]] = {
    "between_inclusive": between_inclusive,
    "gte": gte,
    "lte": lte,
    "equals": equals,
    "is_true": is_true,
    "in_set": in_set,
}
