"""离心泵评价器共用的输入校验、结果封装和区间匹配。"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from ...common.enums import Conclusion
from ...common.models import EvaluationResult
from ..decimal_math import decimal


def _value(values: dict[str, Any], *names: str) -> Any:
    for name in names:
        if values.get(name) not in (None, ""):
            return values[name]
    return None


def _missing(values: dict[str, Any], fields: list[tuple[str, tuple[str, ...]]]) -> list[str]:
    return [display for display, aliases in fields if _value(values, *aliases) is None]


def _reference(pack: dict[str, Any], table: str = "", clause: str = "") -> dict[str, Any]:
    return {
        "standard_code": pack.get("standard_code", ""),
        "standard_name": pack.get("standard_name", ""),
        "table": table,
        "clause": clause,
        "pack_id": pack.get("pack_id", ""),
        "data_version": pack.get("data_version", ""),
        "status": pack.get("status", ""),
        "effective_date": pack.get("effective_date", ""),
    }


def unable(record_id: str, pack: dict[str, Any], reason: str, missing: list[str] | None = None) -> EvaluationResult:
    return EvaluationResult(
        record_id=record_id,
        conclusion=Conclusion.UNABLE_TO_JUDGE,
        missing_fields=missing or [],
        standard_reference=_reference(pack),
        explanation=reason,
        notes=[reason],
        trace=[{"step_type": "终止", "output": Conclusion.UNABLE_TO_JUDGE.value, "reason": reason}],
    )


def out_of_scope(record_id: str, pack: dict[str, Any], reason: str) -> EvaluationResult:
    return EvaluationResult(
        record_id=record_id,
        conclusion=Conclusion.OUT_OF_SCOPE,
        standard_reference=_reference(pack),
        explanation=reason,
        trace=[{"step_type": "范围检查", "output": Conclusion.OUT_OF_SCOPE.value, "reason": reason}],
    )


def _active_or_unable(
    values: dict[str, Any], pack: dict[str, Any],
) -> EvaluationResult | None:
    if pack.get("status") != "active":
        reason = pack.get("unavailable_reason") or f"标准数据状态为{pack.get('status', 'unknown')}，尚未激活"
        return unable(str(values.get("record_id", "")), pack, reason)
    return None


def _positive_or_unable(values: dict[str, Any], pack: dict[str, Any], fields: list[tuple[str, tuple[str, ...]]]) -> EvaluationResult | None:
    invalid: list[str] = []
    non_numeric: list[str] = []
    for display, aliases in fields:
        value = _value(values, *aliases)
        if value is None:
            continue
        try:
            if decimal(value) <= 0:
                invalid.append(display)
        except ValueError:
            non_numeric.append(display)
    if non_numeric:
        return unable(str(values.get("record_id", "")), pack, f"以下参数不是有效数值：{'、'.join(non_numeric)}", non_numeric)
    if invalid:
        return unable(str(values.get("record_id", "")), pack, f"以下参数必须为正数：{'、'.join(invalid)}", invalid)
    return None


def _positive_integer_or_unable(
    values: dict[str, Any], pack: dict[str, Any], fields: list[tuple[str, tuple[str, ...]]]
) -> EvaluationResult | None:
    """Validate optional count fields which are used as discrete standard axes.

    A stage count is not a continuous engineering value: allowing ``1.5`` to
    reach the specific-speed calculation would silently create a fictitious
    single-stage head.  Keep this guard in the evaluator as well as in the V4
    workbook validation so API/manual input follows the same contract.
    """
    invalid: list[str] = []
    non_numeric: list[str] = []
    non_integer: list[str] = []
    for display, aliases in fields:
        value = _value(values, *aliases)
        if value is None:
            continue
        try:
            number = decimal(value)
        except ValueError:
            non_numeric.append(display)
            continue
        if number <= 0:
            invalid.append(display)
        elif number != number.to_integral_value():
            non_integer.append(display)
    if non_numeric:
        return unable(str(values.get("record_id", "")), pack, f"以下参数不是有效数值：{'、'.join(non_numeric)}", non_numeric)
    if invalid:
        return unable(str(values.get("record_id", "")), pack, f"以下参数必须为正数：{'、'.join(invalid)}", invalid)
    if non_integer:
        return unable(str(values.get("record_id", "")), pack, f"以下参数必须为正整数：{'、'.join(non_integer)}", non_integer)
    return None


def _percent_or_unable(values: dict[str, Any], pack: dict[str, Any], display: str, aliases: tuple[str, ...], maximum: int = 100) -> EvaluationResult | None:
    value = _value(values, *aliases)
    if value is None:
        return None
    try:
        number = decimal(value)
    except ValueError:
        return unable(str(values.get("record_id", "")), pack, f"{display}不是有效数值", [display])
    if not Decimal(1) <= number <= Decimal(maximum):
        return unable(str(values.get("record_id", "")), pack,
                      f"{display}须填写1～{maximum}的百分数本值，如82%填82。", [display])
    return None


def _lookup_data_ids(lookups: list[dict[str, Any]]) -> list[str]:
    """按首次出现顺序收集查表及嵌套查表的稳定数据 ID。"""
    data_ids: list[str] = []

    def collect(value: Any) -> None:
        if isinstance(value, dict):
            candidate = value.get("data_id")
            if candidate not in (None, "") and str(candidate) not in data_ids:
                data_ids.append(str(candidate))
            nested_ids = value.get("data_ids")
            if isinstance(nested_ids, list):
                for nested_id in nested_ids:
                    if nested_id not in (None, "") and str(nested_id) not in data_ids:
                        data_ids.append(str(nested_id))
            for child in value.values():
                collect(child)
        elif isinstance(value, list):
            for child in value:
                collect(child)

    collect(lookups)
    return data_ids


def _result(
    values: dict[str, Any],
    pack: dict[str, Any],
    conclusion: Conclusion,
    actual: dict[str, Any],
    calculated: dict[str, Any],
    limits: dict[str, Any],
    comparisons: list[dict[str, Any]],
    table: str,
    lookups: list[dict[str, Any]] | None = None,
    clause: str = "",
) -> EvaluationResult:
    # 将查表或计算得到的标准阈值写入追溯步骤，以便复核等级比较。
    trace_steps = list(lookups or [])
    # 即使标准行全部为“—”而没有可展示的数值阈值，只要发生了查表/计算，
    # 也要生成“标准查询结果”步骤，保留表号和 data_id。
    if limits or trace_steps:
        data_ids = _lookup_data_ids(trace_steps)
        standard_result = {
            "step_type": "标准查询结果",
            "table": table,
            "output": dict(limits),
            "clause": clause,
        }
        if data_ids:
            standard_result["data_ids"] = data_ids
        trace_steps.append({
            **standard_result,
        })
    return EvaluationResult(
        record_id=str(values.get("record_id", "")),
        conclusion=conclusion,
        actual_metrics=actual,
        calculated_metrics=calculated,
        limits=limits,
        comparisons=comparisons,
        lookups=lookups or [],
        trace=trace_steps + [{"step_type": "等级比较", **item} for item in comparisons],
        standard_reference=_reference(pack, table, clause),
        explanation=f"按{pack.get('standard_code', '')}{table}的设计/标称指标判定为{conclusion.value}",
    )


def _attach_lookup_trace(
    result: EvaluationResult,
    pack: dict[str, Any],
    table: str,
    lookups: list[dict[str, Any]],
) -> EvaluationResult:
    """为提前终止的查表结果补齐公共追溯步骤。

    某些标准行全部为“—”或插值端点不可用时，评价器必须返回“无法判定”，
    但不能因此丢失已经完成的查表记录。这个辅助函数让这些终止分支和正常
    ``_result``路径都输出同样的“标准查询结果”步骤，跨端消费者无需解析
    设备专属的``lookups``字段才能取得数据ID。
    """
    normalized = list(lookups)
    data_ids = _lookup_data_ids(normalized)
    clause = ""
    if result.standard_reference:
        clause = str(result.standard_reference.get("clause", "") or "")

    def find_clause(value: Any) -> str:
        if isinstance(value, dict):
            for key in ("source_clause", "clause", "standard_clause"):
                candidate = value.get(key)
                if candidate not in (None, ""):
                    return str(candidate)
            for child in value.values():
                found = find_clause(child)
                if found:
                    return found
        elif isinstance(value, list):
            for child in value:
                found = find_clause(child)
                if found:
                    return found
        return ""

    if not clause:
        clause = find_clause(normalized)
    query_step: dict[str, Any] = {
        "step_type": "标准查询结果",
        "table": table,
        "output": dict(result.limits),
        "clause": clause,
    }
    if data_ids:
        query_step["data_ids"] = data_ids
    result.lookups = normalized
    result.trace = normalized + [query_step] + result.trace
    result.standard_reference = _reference(pack, table, query_step["clause"])
    return result


def _attach_metrics(
    result: EvaluationResult,
    actual: dict[str, Any] | None = None,
    calculated: dict[str, Any] | None = None,
) -> EvaluationResult:
    """Keep values already evaluated when a later range/table gate stops.

    A range miss is still a useful result: the caller should be able to see
    the submitted metric and any deterministic intermediate calculation.  A
    number of evaluators intentionally return early on an out-of-scope table
    lookup, so centralizing the merge avoids silently discarding that context.
    """
    if actual:
        result.actual_metrics.update(actual)
    if calculated:
        result.calculated_metrics.update(calculated)
    return result


def _matching_boundary(value: Any, minimum: Any, maximum: Any, boundaries: list[dict[str, Any]]) -> dict[str, Any] | None:
    """返回与标准行端点对应的显式开闭区间。

    ``None``/空字符串的上限表示标准原文的无上限区间，不应被
    当成数值或人为哨兵值。``value``保留在接口中以兼容既有调用方。
    """
    try:
        minimum_d = decimal(minimum)
        maximum_d = None if maximum in (None, "") else decimal(maximum)
    except (TypeError, ValueError):
        return None
    for boundary in boundaries:
        try:
            boundary_max = boundary.get("max")
            boundary_max_d = None if boundary_max in (None, "") else decimal(boundary_max)
            if decimal(boundary["min"]) == minimum_d and boundary_max_d == maximum_d:
                return dict(boundary)
        except (KeyError, TypeError, ValueError):
            continue
    return None


def _explicit_boundary_hit(value: Any, minimum: Any, maximum: Any, boundaries: list[dict[str, Any]]) -> bool:
    """按标准原文的开闭端点匹配；支持标准明确的无上限区间。"""
    try:
        number = decimal(value)
        minimum_d = decimal(minimum)
        maximum_d = None if maximum in (None, "") else decimal(maximum)
    except (TypeError, ValueError):
        return False
    boundary = _matching_boundary(number, minimum_d, maximum_d, boundaries)
    if boundary is None:
        return minimum_d <= number if maximum_d is None else minimum_d <= number <= maximum_d
    lower_ok = number >= minimum_d if boundary.get("min_inclusive", True) else number > minimum_d
    if maximum_d is None or boundary.get("max") in (None, ""):
        upper_ok = True
    else:
        upper_ok = number <= maximum_d if boundary.get("max_inclusive", True) else number < maximum_d
    return lower_ok and upper_ok
