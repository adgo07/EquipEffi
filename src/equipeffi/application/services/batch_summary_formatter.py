"""从已保存的批次快照展示设备台数，不重算评价或用行数代替台数。"""

from collections.abc import Mapping
import re

from .centrifugal_pump_analysis_service import USER_EXPLANATION_UNCERTAIN_CATEGORY


def display_explanation(text: str) -> str:
    """普通说明保留指标与限值，判定编号在追溯区和历史快照中展示。"""
    return re.sub(r" 依据 D\d+(?:、D\d+)*。", "", text)


BATCH_RECORD_FAILURE_TEXT = "结果工作簿已生成，批次记录未能保存。请检查记录库的可用空间和写入权限。"
BATCH_ROW_FAILURE_TEXT = "软件处理该行时出现异常，本次未形成结论。请重试，如仍失败请联系技术人员。"
_BALANCE_FIELDS = ("evaluated_quantity", "input_error_quantity", "unevaluated_quantity", "execution_error_quantity")
_BALANCE_LABELS = ("形成正式结论", "输入错误", "未形成正式结论", "执行失败")
_ISSUE_LABELS = {"INPUT_ERROR": "输入错误", "INPUT_WARNING": "核对提醒",
                 "EXECUTION_ERROR": "执行失败", "UNEVALUATED": "无法评价"}

_UNDECIDED = ("资料不足", "无法判定", "无法评价")
_OUTSIDE = ("不在范围", "不适用")
_CHECK_DATA = "请按说明核对类别和工况，补齐缺项。标准没有适用限值时请单独复核。"
_CHECK_SCOPE = "请核对设备类别和适用标准。"
_NO_JUDGMENT = "不能据此认定达标或未达标。"


def with_conclusion_guidance(text: str, conclusion: str, status: str | None) -> str:
    """保留原说明。只解释完整结论，避免将分项缺失误作整机无法判定。"""
    if status == "INVALID_INPUT" or conclusion == "输入错误":
        action = "请按提示修正输入后重新分析。"
    elif conclusion in _OUTSIDE:
        action = _CHECK_SCOPE
    elif conclusion in _UNDECIDED:
        action = _CHECK_DATA
    else:
        return text
    return "\n".join(filter(None, (text, action + _NO_JUDGMENT)))


def _summary_guidance(summary: Mapping) -> list[str]:
    """只解释本批实际出现的情况。已保存结论数与达标数含义不同。"""
    distribution = summary.get("conclusion_quantities")
    if not isinstance(distribution, Mapping):
        distribution = {}
    lines = []
    for group, action in ((_UNDECIDED, _CHECK_DATA), (_OUTSIDE, _CHECK_SCOPE)):
        found = [label for label in group if type(distribution.get(label)) is int and distribution[label] > 0]
        if found:
            quantity = sum(distribution[label] for label in found)
            lines.append("、".join(found) + f"：共 {quantity} 台。" + action)
    if summary.get("unevaluated_rows") or summary.get("unevaluated_quantity"):
        lines.append("未形成正式结论：请查阅问题清单中的原因。")
    if summary.get("input_error_rows") or summary.get("input_error_quantity"):
        lines.append("输入错误：请按问题清单修正原表后重新评价。")
    if summary.get("execution_error_rows") or summary.get("execution_error_quantity"):
        lines.append("执行失败：请重试，仍失败时联系技术人员。")
    if lines:
        lines.insert(0, "统计提示：形成正式结论的台数不等于达标台数。以下情况单列，不计入达标或未达标台数。")
    return lines


def batch_issue_label(kind: str) -> str:
    return _ISSUE_LABELS.get(kind, "问题")


def is_uncertain_pump_issue(issue: Mapping) -> bool:
    return (issue.get("kind") == "UNEVALUATED"
            and issue.get("sheet_name") in (None, "", "离心泵")
            and any(marker in (issue.get("reason") or "")
                    for marker in ("不确定类别", "尚未确认实际泵型")))


def batch_issue_reason(issue: Mapping) -> str:
    if issue.get("kind") == "EXECUTION_ERROR":
        return BATCH_ROW_FAILURE_TEXT
    if is_uncertain_pump_issue(issue):
        return USER_EXPLANATION_UNCERTAIN_CATEGORY
    return issue.get("reason") or ""


def batch_quantity_balance(summary: Mapping) -> str:
    """用快照的台数对账。早期或不平衡的快照只列已保存的数量。"""
    total = summary.get("total_quantity")
    if total is None:
        return "设备台数未记录"
    counts = [summary.get(key) for key in _BALANCE_FIELDS]
    known = [f"{label} {quantity} 台" for label, quantity in zip(_BALANCE_LABELS, counts) if quantity is not None]
    prefix = f"本批 {total} 台"
    if len(known) == len(counts) and sum(counts) == total:
        return prefix + " = " + " + ".join(known)
    return prefix + ("。已记录：" + "，".join(known) if known else "")


def uncertain_pump_quantity_line(summary: Mapping) -> str:
    quantity = sum(issue.get("quantity") or 0 for issue in summary.get("issues") or ()
                   if is_uncertain_pump_issue(issue))
    return f"无法评价 {quantity} 台（未执行计算，计入未形成正式结论）" if quantity else ""


def location_comparison_rows(summary):
    """Yield (place, standard, counts); None means an older count-only snapshot."""
    grouped = summary.get("location_standard_summaries")
    if grouped:
        for location in sorted(grouped, key=lambda name: (not name, name)):
            for code, counts in sorted(grouped[location].items(), key=lambda item: (not item[0], item[0])):
                yield location, code, counts
        return
    for location, count in sorted((summary.get("location_quantities") or {}).items()):
        yield location, None, {"total_quantity": count}
    if missing := summary.get("location_unspecified_quantity"):
        yield "", None, {"total_quantity": missing}


def format_location_summary_lines(summary) -> list[str]:
    lines = []
    for place, code, counts in location_comparison_rows(summary):
        label = place or "未填写安装位置"
        if code is not None:
            label += f" · {code or '标准未确定'}"
        parts = [f"{counts['total_quantity']} 台"]
        parts.extend(f"{grade} {quantity} 台" for grade, quantity in counts.get("conclusion_quantities", {}).items())
        for field, title in (("input_error_quantity", "输入错误"), ("execution_error_quantity", "执行失败"),
                             ("unevaluated_quantity", "未形成正式结论")):
            if counts.get(field):
                parts.append(f"{title} {counts[field]} 台")
        lines.append(f"{label}：" + "；".join(parts))
    return ["按安装位置与标准统计", *lines] if lines else []


def combine_standard_summaries(sheets) -> dict:
    """合并新批次各工作表按标准保存的行数和台数。旧批次缺少分项时不推算。"""
    totals = {}
    for sheet in sheets or ():
        if not isinstance(sheet, Mapping) or not sheet.get("data_row_count"):
            continue
        groups = sheet.get("standard_summaries")
        if not isinstance(groups, Mapping):
            return {}
        for code, counts in groups.items():
            total = totals.setdefault(code, {"conclusion_quantities": {}})
            for field in ("data_row_count", "total_quantity", "evaluated_quantity", "input_error_rows", "execution_error_rows"):
                total[field] = total.get(field, 0) + counts[field]
            for field in ("concluded_rows", "unevaluated_rows", "unevaluated_quantity",
                          "input_error_quantity", "execution_error_quantity"):
                if field in counts:
                    total[field] = total.get(field, 0) + counts[field]
            distribution = total["conclusion_quantities"]
            for label, quantity in counts["conclusion_quantities"].items():
                distribution[label] = distribution.get(label, 0) + quantity
    return totals


def format_device_summary_lines(sheets) -> list[str]:
    lines: list[str] = []
    for sheet in sheets or ():
        if not isinstance(sheet, Mapping) or not sheet.get("data_row_count"):
            continue
        name = str(sheet.get("sheet_name") or "设备")
        total = sheet.get("total_quantity")
        quantity = f"共 {total} 台" if total is not None else "总台数未记录"
        lines.append(f"{name}：{quantity}（数据 {sheet['data_row_count']} 行）")
        if sheet.get("testing_standards"):
            lines.append("测试支持：" + "、".join(sheet["testing_standards"]))
        groups = sheet.get("standard_summaries")
        if groups:
            for code, counts in groups.items():
                lines.append(f"{code or '标准未确定'}：{counts['total_quantity']} 台")
                distribution = counts.get("conclusion_quantities") or {}
                if code and distribution:
                    lines.append("；".join(f"{label} {n} 台" for label, n in distribution.items()))
        elif sheet.get("standard_code") == "MULTI":
            lines.append("该历史批次未分别保存各标准的等级台数。")
        elif isinstance(sheet.get("conclusion_quantities"), Mapping):
            distribution = sheet["conclusion_quantities"]
            if sheet.get("standard_code"):
                lines.append(sheet["standard_code"])
                lines.append("；".join(f"{label} {n} 台" for label, n in distribution.items()))
        else:
            lines.append("各等级台数未记录")
        if sheet.get("input_error_rows"):
            lines.append(
                f"输入错误 {sheet['input_error_rows']} 行"
                f"（已知数量 {sheet.get('input_error_quantity', 0)} 台；数量无效的行未计入台数）")
        if sheet.get("execution_error_rows"):
            lines.append(f"执行失败 {sheet['execution_error_rows']} 行，未计入等级分布")
    return lines


def batch_balance_lines(summary: Mapping) -> list[str]:
    """展示批次已保存的互斥分项，历史快照缺少分项时只列已知数量。"""
    lines = [batch_quantity_balance(summary)]
    if line := uncertain_pump_quantity_line(summary):
        lines.append(line)
    # Boiler grades and compliance overlap. Show only saved comparisons, once.
    boiler = summary.get("boiler_minimum_limit")
    limits = boiler.get("quantities") if isinstance(boiler, Mapping) else None
    counts = [f"{label} {limits[label]} 台" for label in ("达到限定值", "未达到限定值")
              if isinstance(limits, Mapping) and type(limits.get(label)) is int and limits[label] >= 0]
    if counts:
        lines.append("工业锅炉限定值核对：" + "，".join(counts) + "。与结论分布分别核对，请勿相加。")
    lines.extend(_summary_guidance(summary))
    historical_distribution = summary.get("conclusion_quantities")
    if ("unevaluated_quantity" not in summary and isinstance(historical_distribution, Mapping)
            and summary.get("evaluated_quantity") is not None
            and sum(historical_distribution.values()) != summary["evaluated_quantity"]):
        lines.append("此历史批次的原始分布包含未形成正式结论的设备，分布合计与正式结论台数不同。")
    for sheet in summary.get("sheets") or ():
        if sheet.get("data_row_count") and sheet.get("concluded_rows") == 0:
            size = f"{sheet['data_row_count']} 行"
            if "total_quantity" in sheet:
                size += f" / {sheet['total_quantity']} 台"
            note = f"未产出正式结论：{sheet.get('sheet_name', '设备表')}（{size}）"
            if (sheet.get("input_error_rows") == sheet["data_row_count"]
                    and sheet.get("input_error_quantity")
                    and "input_error_quantity" in summary):
                note += (f"。其中 {sheet['input_error_quantity']} 台均为输入错误，"
                         f"已计入本批 {summary['input_error_quantity']} 台输入错误。")
            lines.append(note)
    if any(issue.get("kind") == "INPUT_ERROR" and not issue.get("quantity") for issue in summary.get("issues") or ()):
        lines.append("数量缺失或无效的行已计入错误行数，设备台数仅统计有效数量。")
    return lines
