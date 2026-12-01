"""GB 18613-2020 application contract shared by the product adapters."""
from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from dataclasses import asdict, dataclass, field, fields, is_dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import uuid4

from ...domain.devices.motor.input_contract import (
    MOTOR_CATEGORIES, MOTOR_INPUT_CONTRACT, MotorInputError, normalize_motor_input
)
from ...domain.devices.motor.product_input_contract import MOTOR_V5_REVISION
from ...domain.devices.motor.rated_efficiency import RATED_ACTIVE_INPUT as RATED_ACTIVE_INPUT
from ...domain.devices.motor_hv.input_contract import HV_CATEGORY_ID
from ...domain.devices.motor_pmsm.input_contract import BRANCHES, STANDARD_CODE as PMSM_STANDARD
from ..lifecycle import RecordSnapshot, stable_fingerprint


STANDARD_CODE = "GB 18613-2020"
HV_STANDARD = "GB 30254-2024"


def motor_efficiency_warnings(values, status):
    """Flag percent-point entries close to a unit ratio without changing the grade."""
    if status == "SUCCESS":
        raw = values.get("rated_efficiency_pct")
        if raw is not None and str(raw).strip() and Decimal(str(raw).strip()) <= 2:
            return (f"所填电机效率仅为 {raw}%，请核对百分数单位（例如 94.5% 应填 94.5）。",)
    return ()


def is_pmsm_category(category):
    return isinstance(category, str) and category in BRANCHES


def motor_input_revision(category):
    if is_pmsm_category(category):
        return MOTOR_V5_REVISION
    return "motor-input.v4" if category == HV_CATEGORY_ID else "motor-input.v3"


def is_product_motor_record(device, inputs):
    return device in {"motor_lv", "motor_hv"} or (
        device == "motor_pmsm" and inputs.get("input_contract_revision") == MOTOR_V5_REVISION)


def get_motor_input_contract():
    """Return the shared GB 18613 input contract for Application consumers."""
    return MOTOR_INPUT_CONTRACT


def get_motor_product_input_contract():
    """Static shared labels for immutable history, without loading a pack."""
    from ...domain.devices.motor.product_input_contract import MOTOR_PRODUCT_INPUT_CONTRACT
    return MOTOR_PRODUCT_INPUT_CONTRACT


def motor_correction_hint(field, *, permanent_magnet=False):
    """Format the calculator's identified invalid field for Qt and Excel."""
    if field is None:
        return "请选择有效的设备类别"
    if field.field_id == "rated_efficiency_pct":
        return f"{field.label}（%）请填1至100之间的数值"
    if field.field_id == "poles":
        return "极数请填正整数" if permanent_magnet else "极数请填正偶数"
    if field.field_id == "rated_frequency_hz":
        return "额定频率请填大于0的Hz数值，或按资料填写该机型允许的频率说明"
    if field.unit:
        return f"{field.label}（{field.unit}）请填大于0的数值"
    return f"请检查{field.label}是否为有效选项"


def motor_power_efficiency_evidence(trace):
    if isinstance(trace, (list, tuple)):
        trace = trace[0] if trace else {}
    return trace.get("rated_efficiency_from_power") if isinstance(trace, Mapping) else None


def motor_power_efficiency_message(trace):
    power_basis = motor_power_efficiency_evidence(trace)
    return f"按同点额定功率计算的效率为{power_basis['display_text']}%。" if power_basis else ""


def motor_numeric_text_issue(field_id: str, text: str, *, permanent_magnet: bool = False) -> str | None:
    """Read-only lexical adapter; reuse the calculator's exact input parser.

    This does not evaluate, choose a standard branch or create a record.
    """
    if permanent_magnet:
        from ...domain.devices.motor_pmsm.numeric import exact_decimal, frequency_evidence
        try:
            exact_decimal(text)
        except ValueError as error:
            if field_id == "rated_frequency_hz" and frequency_evidence(text):
                return None
            return str(error)
        return None
    from ...domain.devices.motor.calculator import _Scaled, _ValueError, _is_frequency_text
    try:
        _Scaled.parse(text, field_id)
    except _ValueError as error:
        if field_id == "rated_frequency_hz" and _is_frequency_text(text):
            return None
        return str(error)
    return None


NUMERIC_PROFILE = "EQUIPEFFI_MOTOR_EXACT_LINEAR_V1"
RESULT_CONTRACT_VERSION = "motor-result.v1"
RULE_PROFILE = "motor_lv"
_THRESHOLD_KEYS = ("grade_1", "grade_2", "grade_3")


def snapshot_value(value: Any) -> Any:
    """Convert exact numeric values to JSON-safe text without float coercion."""
    if isinstance(value, Decimal):
        return str(value)
    if is_dataclass(value):
        return {item.name: snapshot_value(getattr(value, item.name)) for item in fields(value)}
    if isinstance(value, Mapping):
        return {str(key): snapshot_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [snapshot_value(item) for item in value]
    return value


def _threshold_display_projection(thresholds: Mapping[str, Any]) -> dict[str, str | None]:
    """Project threshold records for Qt/Workbook while retaining exact data separately."""
    projected: dict[str, str | None] = {}
    for key in _THRESHOLD_KEYS:
        threshold = thresholds.get(key)
        if not isinstance(threshold, Mapping):
            projected[key] = None
        elif threshold.get("state") == "NO_INDICATOR":
            projected[key] = "—"
        elif threshold.get("state") == "AVAILABLE":
            display = threshold.get("display_text")
            projected[key] = str(display) if display not in (None, "") else None
        else:
            # A missing precondition is not equivalent to a standard dash.
            projected[key] = None
    return projected


@dataclass(frozen=True)
class MotorAnalysisRequest:
    values: dict[str, Any]
    as_of: date = field(default_factory=date.today)
    standard_code: str | None = None


@dataclass(frozen=True)
class MotorAnalysisResult:
    product_category: str
    as_of: date
    evaluation_status: str | None
    grade: str | None
    ui_conclusion: str
    thresholds: dict[str, Any]
    explanation: str
    missing_fields: tuple[str, ...]
    trace: Any
    raw_values: dict[str, Any]
    references: dict[str, Any]
    standard_code: str = STANDARD_CODE
    support_status: str = "SUPPORTED"
    reason_codes: tuple[str, ...] = ()
    invalid_fields: tuple[str, ...] = ()
    input_warnings: tuple[str, ...] = ()

    @property
    def thresholds_display(self) -> dict[str, str | None]:
        return _threshold_display_projection(self.thresholds)

    @property
    def finalizable(self) -> bool:
        return self.evaluation_status in {
            "SUCCESS", "OUT_OF_STANDARD_SCOPE", "INSUFFICIENT_DATA"}

    def as_snapshot(self) -> dict[str, Any]:
        result = snapshot_value(asdict(self))
        result["as_of"] = self.as_of.isoformat()
        result["finalizable"] = self.finalizable
        return result


@dataclass(frozen=True)
class MotorAnalysisOutcome:
    result: MotorAnalysisResult
    record: RecordSnapshot | None
    record_status: str
    record_error: str = ""


class MotorAnalysisService:
    """Injects the GB18613 pack/calculator and persists only legal results."""

    standard_code = STANDARD_CODE
    standard_version = "2020"
    rule_profile = RULE_PROFILE
    ruleset_version = "GB18613-A.2"

    def __init__(self, pack: Mapping[str, Any], calculator: Any, *, records=None,
                 pack_sha256: str = "", app_version: str = ""):
        self._pack = deepcopy(dict(pack))
        self._calculator = calculator
        self._records = records
        self._pack_sha256 = pack_sha256
        self.app_version = app_version

    @property
    def input_contract(self):
        return MOTOR_INPUT_CONTRACT

    def evaluate(self, request: MotorAnalysisRequest) -> MotorAnalysisResult:
        if request.standard_code not in (None, STANDARD_CODE):
            raise ValueError("电动机请求标准与GB 18613-2020不一致")
        values = deepcopy(request.values)
        evaluated = self._calculator.evaluate(values, self._pack)
        exact_thresholds = deepcopy(dict(evaluated.thresholds))
        snapshot_values = values
        if evaluated.evaluation_status != "INVALID_INPUT":
            try:
                snapshot_values = normalize_motor_input(values)
            except MotorInputError as error:
                raise RuntimeError("Calculator与Application输入契约不一致") from error
        raw_category = snapshot_values.get("category_id", snapshot_values.get("category", ""))
        raw_category = "" if raw_category is None else str(raw_category)
        category = next(
            (item for item in MOTOR_CATEGORIES
             if raw_category in (item.category_id, item.label)), None)
        references = {
            "standard_code": STANDARD_CODE,
            "standard_year": "2020",
            "pack_id": self._pack.get("pack_id", "gb18613_2020_v2"),
            "canonical_version": self._pack.get("mapping_revision", "A.2"),
            "canonical_package_hash": self._pack_sha256,
            "calculator_version": getattr(
                self._calculator, "calculator_version",
                getattr(self._calculator, "calculator_id", "")),
            "numeric_profile_id": getattr(
                self._calculator, "numeric_profile_id", NUMERIC_PROFILE),
            "result_contract_version": RESULT_CONTRACT_VERSION,
            "source_identity": deepcopy(self._pack.get("source_files", {})),
        }
        calculated_references = snapshot_value(getattr(evaluated, "references", {}) or {})
        # Preserve the Application's verified package and calculator identity.
        references.update({
            key: value for key, value in calculated_references.items()
            if key not in references
        })
        warnings = motor_efficiency_warnings(values, evaluated.evaluation_status)
        power_message = motor_power_efficiency_message(evaluated.trace)
        return MotorAnalysisResult(
            product_category=category.label if category else raw_category,
            as_of=request.as_of,
            evaluation_status=evaluated.evaluation_status,
            grade=evaluated.grade,
            ui_conclusion=evaluated.ui_conclusion,
            thresholds=snapshot_value(exact_thresholds),
            explanation=" ".join(filter(None, (evaluated.explanation, power_message, *warnings))),
            input_warnings=warnings,
            missing_fields=tuple(evaluated.missing_fields),
            trace=snapshot_value(evaluated.trace),
            raw_values=snapshot_value(snapshot_values),
            references=references,
            reason_codes=tuple(getattr(evaluated, "reason_codes", ())),
            invalid_fields=tuple(getattr(evaluated, "invalid_fields", ())),
        )

    def standard_overview(self) -> dict[str, Any]:
        return {
            "standard_code": STANDARD_CODE,
            "name": self._pack.get("standard_name", "电动机能效限定值及能效等级"),
            "edition": "2020",
            "effective_date": self._pack.get("effective_date", "2021-06-01"),
            "support_status": "SUPPORTED",
            "scope_text": "按GB 18613-2020规定的电动机类别评价表1至表6。",
            "notes": "本版本正式支持GB 18613-2020表1至表6。",
        }

    def _record_ruleset_version(self) -> str:
        return str(self._pack.get("mapping_revision", self.ruleset_version))

    def analyze_and_record(self, request: MotorAnalysisRequest) -> MotorAnalysisOutcome:
        result = self.evaluate(request)
        if not result.finalizable:
            return MotorAnalysisOutcome(result, None, "NOT_ELIGIBLE")
        if self._records is None:
            return MotorAnalysisOutcome(result, None, "SAVE_FAILED", "未装配历史记录存储")
        now = datetime.now(timezone.utc).isoformat()
        references = result.references
        inputs = deepcopy(result.raw_values)
        inputs["request_fingerprint"] = stable_fingerprint(
            inputs | {"standard_code": self.standard_code, "as_of": request.as_of.isoformat()})
        record = RecordSnapshot(
            record_id=f"MO-{uuid4().hex}", workspace_id=None,
            standard_code=self.standard_code, standard_version=self.standard_version,
            device_type=self.rule_profile, product_category=result.product_category,
            rule_profile=self.rule_profile, as_of=request.as_of.isoformat(),
            evaluation_status=str(result.evaluation_status), grade=result.grade,
            ui_conclusion=result.ui_conclusion, input_snapshot=inputs,
            result_snapshot=result.as_snapshot(), reference_snapshot=deepcopy(references),
            ruleset_version=self._record_ruleset_version(),
            calculator_version=str(references["calculator_version"]),
            numeric_profile_id=str(references["numeric_profile_id"]),
            canonical_version=str(references["canonical_version"]),
            canonical_package_hash=self._pack_sha256,
            result_contract_version=RESULT_CONTRACT_VERSION,
            schema_version=1, created_at_utc=now, finalized_at_utc=now)
        try:
            self._records.append_record(record)
        except Exception as error:
            return MotorAnalysisOutcome(
                result, None, "SAVE_FAILED", f"{type(error).__name__}: {error}")
        return MotorAnalysisOutcome(result, record, "SAVED")
