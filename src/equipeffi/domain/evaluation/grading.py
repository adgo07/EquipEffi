from __future__ import annotations

from typing import Any, Iterable

from ..common.enums import ComparisonDirection, Conclusion
from .decimal_math import decimal


def compare(actual: Any, threshold: Any, direction: ComparisonDirection) -> bool:
    left, right = decimal(actual), decimal(threshold)
    if direction is ComparisonDirection.GREATER_OR_EQUAL:
        return left >= right
    return left <= right


def grade_three(
    actual: Any,
    thresholds: Iterable[Any],
    direction: ComparisonDirection,
) -> tuple[Conclusion, list[dict[str, Any]]]:
    values = list(thresholds)
    if len(values) != 3:
        raise ValueError("三级指标必须恰好包含1、2、3级三个值")
    trace: list[dict[str, Any]] = []
    selected: Conclusion | None = None
    for level, threshold in zip(
        (Conclusion.LEVEL_1, Conclusion.LEVEL_2, Conclusion.LEVEL_3), values
    ):
        passed = compare(actual, threshold, direction)
        trace.append(
            {
                "level": level.value,
                "actual": str(decimal(actual)),
                "direction": direction.value,
                "threshold": str(decimal(threshold)),
                "passed": passed,
            }
        )
        if passed and selected is None:
            selected = level
    return selected or Conclusion.NOT_COMPLIANT, trace
