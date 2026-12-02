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
        for field, title in (("input_error_quantity", "输入错误"), ("execution_error_quantity", "执行失败")):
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
