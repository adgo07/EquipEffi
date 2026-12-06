"""从已保存的批次快照展示设备台数，不重算评价或用行数代替台数。"""

from collections.abc import Mapping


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
    fields = ("evaluated_quantity", "input_error_quantity", "unevaluated_quantity", "execution_error_quantity")
    rows = ("concluded_rows", "input_error_rows", "unevaluated_rows", "execution_error_rows")
    labels = ("形成正式结论", "输入错误", "未形成正式结论", "执行失败")
    lines = []
    if "total_quantity" in summary:
        known = [f"{label} {summary[key]} 台" for key, label in zip(fields, labels) if key in summary]
        complete = all(key in summary for key in fields)
        prefix = f"设备 {summary['total_quantity']} 台"
        lines.append(prefix + (" = " if complete else "；已记录：") + (" + " if complete else "，").join(known))
    historical_distribution = summary.get("conclusion_quantities")
    if ("unevaluated_quantity" not in summary and isinstance(historical_distribution, Mapping)
            and summary.get("evaluated_quantity") is not None
            and sum(historical_distribution.values()) != summary["evaluated_quantity"]):
        lines.append("此历史批次的原始分布包含未形成正式结论的设备，分布合计与正式结论台数不同。")
    if "data_row_count" in summary:
        parts = [f"{label} {summary[key]} 行" for key, label in zip(rows, labels) if key in summary]
        lines.append(f"数据 {summary['data_row_count']} 行" + ("：" + "，".join(parts) if parts else ""))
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


def conclusion_group_rows(distribution: Mapping[str, int]) -> list[tuple[str, dict[str, int]]]:
    """标明各标准的等级体系，按原结论展示台数。"""
    groups = (
        ("能效等级", ("1级", "2级", "3级", "4级", "5级", "未达3级", "未达5级")),
        ("热处理设备评等", ("一等", "二等", "三等", "等外")),
        ("限定值", ("达到限定值", "未达到限定值", "低于能效限定值", "符合", "不符合")),
        ("资料与判定", ("无法判定", "无法评价", "资料不足")),
        ("评价范围", ("不在范围", "不适用")),
    )
    result = []
    remaining = dict(distribution)
    for title, labels in groups:
        counts = {label: remaining.pop(label) for label in labels if label in remaining}
        if counts:
            result.append((title, counts))
    if remaining:
        result.append(("其他结论", remaining))
    return result
