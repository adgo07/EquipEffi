from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Mapping


@dataclass(frozen=True)
class TransformerEvaluation:
    """Stable Domain result returned by the GB 20052 transformer calculator."""

    evaluation_status: str | None
    grade: str | None
    ui_conclusion: str
    thresholds: Mapping[str, Decimal] = field(default_factory=dict)
    explanation: str = ""
    missing_fields: tuple[str, ...] = ()
    trace: tuple[Mapping[str, Any], ...] = ()
    reason_codes: tuple[str, ...] = ()
    invalid_fields: tuple[str, ...] = ()
    input_warnings: tuple[str, ...] = ()
