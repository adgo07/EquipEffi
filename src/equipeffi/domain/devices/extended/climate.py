"""空调与热泵设备资料能效评价候选。"""

from __future__ import annotations

from decimal import Context, Decimal, ROUND_HALF_UP
from functools import partial
from .reference_data import load_standard_data

from ...evaluation.decimal_math import decimal


TABLES, _ = load_standard_data("climate_candidate.json")
STANDARDS = {
    "unitary_ac": ("GB 19576-2019", "单元式空气调节机"),
    "duct_ac": ("GB 37479-2019", "风管送风式空调机组"),
    "multi_split_ac": ("GB 21454-2021", "多联式空调（热泵）机组"),
    "heat_pump_water_heater": ("GB 29541-2013", "热泵热水机（器）"),
    "heat_pump_chiller": ("GB 19577-2024", "热泵和冷水机组"),
}
_ROUNDING_ISSUES = {
    "duct_ac": "EQP-STD-GB37479-003",
    "heat_pump_water_heater": "EQP-STD-GB29541-003",
}
_METRIC_KEYS = {
    "SEER": "seer", "APF": "apf", "IPLV": "iplv", "AEER": "aeer", "COP": "cop",
    "EER": "eer", "IPLV(C)": "iplv_c", "EERmin": "eer_min", "HSPF": "hspf",
    "-12℃ COP": "cop_minus12", "-20℃ COP": "cop_minus20",
}
_METRIC_UNITS = {"SEER": "Wh/Wh", "APF": "Wh/Wh", "HSPF": "Wh/Wh"}
_CAPACITY_FIELDS = {
    "cooling_capacity_w": ("名义制冷量", "W"),
    "heating_capacity_w": ("名义制热量", "W"),
    "cooling_capacity_kw": ("名义制冷量", "kW"),
    "heating_capacity_kw": ("名义制热量", "kW"),
}
_STATIC_PRESSURE = "static_pressure_pa"
_DESIGN_CONDITIONS = ("在规定名义工况范围内", "超出规定名义工况范围", "不确定")


class _InputProblem(Exception):
    def __init__(self, status, reason, issue=None):
        super().__init__(reason)
        self.status = status
        self.issue = issue


def _choice(values, key, label, choices):
    raw = values.get(key, "")
    if not isinstance(raw, str):
        raise _InputProblem("INVALID_INPUT", f"请选择有效的{label}。")
    raw = raw.strip()
    if not raw:
        raise _InputProblem("INSUFFICIENT_DATA", f"请填写{label}。")
    if raw not in choices:
        raise _InputProblem("INVALID_INPUT", f"请选择有效的{label}。")
    return raw


def _number(values, key, label, *, allow_zero=False):
    raw = values.get(key, "")
    if not isinstance(raw, str):
        raise _InputProblem("INVALID_INPUT", f"{label}应为十进制数值文本。")
    if not raw.strip():
        raise _InputProblem("INSUFFICIENT_DATA", f"请填写{label}。")
    try:
        value = decimal(raw)
    except ValueError as exc:
        raise _InputProblem("INVALID_INPUT", f"{label}应为有限数值。") from exc
    if value < 0 or (not allow_zero and value == 0):
        limit = "非负" if allow_zero else "正"
        raise _InputProblem("INVALID_INPUT", f"{label}应为{limit}数。")
    return value


def _reported_precision(value, places, label, issue):
    # Inspect significant fractional digits without ambient Decimal normalization.
    _, digits, exponent = value.as_tuple()
    if exponent < -places and any(digits[exponent + places:]):
        raise _InputProblem(
            "INSUFFICIENT_DATA", f"请提供按标准处理至{places}位小数的{label}。", issue,
        )


def _water_heater_row(values):
    heat_source = _choice(values, "heat_source", "热源", ("空气源", "水源或其他"))
    if heat_source != "空气源":
        raise _InputProblem("OUT_OF_STANDARD_SCOPE", "该标准适用于空气源热泵热水机。")
    unit_type = _choice(values, "unit_type", "型式", ("普通型", "低温型"))
    method = _choice(values, "heating_method", "加热方式", ("一次加热", "循环加热", "静态加热"))
    low_temperature = unit_type == "低温型"
    if low_temperature and method == "静态加热":
        raise _InputProblem(
            "OUT_OF_STANDARD_SCOPE", "低温型静态加热不在评价范围。", "EQP-STD-GB29541-002",
        )
    heating_kw = _number(values, "heating_capacity_kw", "额定制热量")
    if method == "静态加热":
        return 2
    if heating_kw < 10:
        return 3 if low_temperature else 1
    if method == "一次加热":
        return 7 if low_temperature else 4
    with_pump = _choice(values, "with_pump", "供泵情况", ("提供水泵", "不提供水泵"))
    no_pump_row = 8 if low_temperature else 5
    return no_pump_row + (with_pump == "提供水泵")


def _check_static_pressure(profile, values, category):
    special_unitary = profile == "unitary_ac" and not category.startswith("普通")
    supplied = values.get(_STATIC_PRESSURE, "")
    if special_unitary and isinstance(supplied, str) and not supplied.strip():
        return
    if profile == "unitary_ac" and not supplied and values.get("cooling_capacity_w"):
        # The scope may already be excluded by the supplied ordinary-unit capacity.
        _match_row(profile, values, category)
    pressure = _number(values, _STATIC_PRESSURE, "室内机静压", allow_zero=True)
    if profile == "duct_ac" and pressure == 0:
        raise _InputProblem("OUT_OF_STANDARD_SCOPE", "风管送风式空调的室内机静压须大于0 Pa。")
    if profile == "unitary_ac" and pressure > 0:
        if category.startswith("普通"):
            raise _InputProblem("OUT_OF_STANDARD_SCOPE", "普通单元式空气调节机的室内机静压须为0 Pa。")
        raise _InputProblem("INSUFFICIENT_DATA", "该专用机组静压非零，适用性需按相应产品标准确认。")


def _match_row(profile, values, category):
    rows = TABLES[profile][category]
    key = rows[0]["capacity"]
    capacity = _number(values, key, _CAPACITY_FIELDS[key][0]) if key else None
    if capacity is None:
        return rows[0]

    for row in rows:
        lower, upper = row["limits"]
        minimum = row["minimum"]
        if (lower is None or capacity > Decimal(lower)) and (
            upper is None or capacity <= Decimal(upper)
        ) and (minimum is None or capacity >= Decimal(minimum)):
            return row
    raise _InputProblem("OUT_OF_STANDARD_SCOPE", "名义容量没有可用的标准表行。")


def _references(profile, row=None, issues=()):
    standard = STANDARDS[profile][0]
    ref = {"sources": [standard]}
    if row:
        ref["sources"] = [f"{standard} {row['table']} 第{row['row']}源行"]
        if profile == "heat_pump_chiller" and row["table"] == "表6":
            ref["sources"].append(f"{standard} 表6注")
    if issues:
        ref["sources"].extend(issues)
    if profile in _ROUNDING_ISSUES:
        ref["numeric_profile_id"] = "EQUIPEFFI_CLIMATE_REPORTED_HALF_UP_2_V1"
    else:
        ref["numeric_profile_id"] = "EQUIPEFFI_CLIMATE_REPORTED_EXACT_V1"
    return ref


def _thresholds(row):
    return {metric: list(values) for metric, values in row["metrics"].items()}


def _check_pending(profile, row, category, values):
    table = row["table"]
    if profile == "multi_split_ac":
        if table == "表1" and row["row"] == 1:
            raise _InputProblem(
                "INSUFFICIENT_DATA", "小容量风冷单冷的 SEER 与 EERmin 判级口径待确认。",
                "EQP-STD-GB21454-001",
            )
        if table == "表3":
            mode = _choice(values, "water_cooling_mode", "水冷机组功能", ("热泵型", "单冷型"))
            if mode == "单冷型":
                raise _InputProblem(
                    "INSUFFICIENT_DATA", "水冷单冷机组的判级指标待确认。", "EQP-STD-GB21454-001",
                )
    if profile == "heat_pump_chiller":
        if table == "表6":
            _check_table_six_condition(row, values)
        if category.startswith("饱和蒸汽"):
            raise _InputProblem(
                "INSUFFICIENT_DATA", "蒸汽型机组的耗量单位及限定值比较口径待确认。",
                "EQP-STD-GB19577-001",
            )
        if len(row["metrics"]) > 1:
            raise _InputProblem(
                "INSUFFICIENT_DATA", "该机组的多指标组合及等级判定口径待确认。",
                "EQP-STD-GB19577-002",
            )


def _check_table_six_condition(row, values):
    # An existing selection with an explicit GB/T 25861 H code identifies
    # a nominal test point. The circulating-water type has no such code.
    supplied = values.get("design_condition", "")
    if row["row"] < 11 and isinstance(supplied, str) and not supplied.strip():
        return
    condition = _choice(values, "design_condition", "设计工况", _DESIGN_CONDITIONS)
    if condition == "超出规定名义工况范围":
        raise _InputProblem("OUT_OF_STANDARD_SCOPE", "设计工况超出规定的名义工况范围，表6不作为能效考核依据。")
    if condition == "不确定":
        raise _InputProblem("INSUFFICIENT_DATA", "请按适用产品标准和检验资料确认设计工况是否在规定名义工况范围内。")


def _metric_values(profile, row, values):
    actual = {}
    for metric in row["metrics"]:
        if profile == "heat_pump_chiller":
            labelled = _number(values, "labelled_metric", f"标称{metric}")
            measured = _number(values, "measured_metric", f"实测{metric}")
            places = 1 if row["table"] == "表7" else 2
            _reported_precision(labelled, places, f"标称{metric}", "EQP-STD-GB19577-004")
            _reported_precision(measured, places, f"实测{metric}", "EQP-STD-GB19577-004")
            actual[metric] = min(labelled, measured)
            continue

        value = _number(values, _METRIC_KEYS[metric], metric)
        if profile == "multi_split_ac":
            _reported_precision(value, 2, metric, "EQP-STD-GB21454-002")
        if profile in _ROUNDING_ISSUES and value < 100:
            # All rounded-profile source thresholds are below 100. Larger values
            # compare identically without allocating digits for arbitrary exponents.
            value = value.quantize(Decimal("0.01"), context=Context(prec=5, rounding=ROUND_HALF_UP))
        actual[metric] = value
    return actual


def _evaluate(profile, values):
    row = None
    issues = []
    try:
        if profile == "heat_pump_water_heater":
            index = _water_heater_row(values)
            row = TABLES[profile][str(index)][0]
            issues.extend((_ROUNDING_ISSUES[profile], "EQP-STD-GB29541-004", "EQP-STD-GB29541-005"))
            if index == 2:
                issues.append("EQP-STD-GB29541-001")
            category = ""
        else:
            choices = TABLES[profile]
            category = _choice(values, "category", "产品型式", (*choices, "其他类别"))
            if category == "其他类别":
                raise _InputProblem("OUT_OF_STANDARD_SCOPE", "所选产品型式没有可用的标准表行。")
            if profile in {"duct_ac", "unitary_ac"}:
                _check_static_pressure(profile, values, category)
            if profile == "duct_ac":
                issues.extend(("EQP-STD-GB37479-001", _ROUNDING_ISSUES[profile]))
            if profile == "unitary_ac":
                issues.append("EQP-STD-GB19576-002")
            row = _match_row(profile, values, category)
        _check_pending(profile, row, category, values)
        actual = _metric_values(profile, row, values)
    except _InputProblem as exc:
        if exc.issue:
            issues.append(exc.issue)
        result = {
            "status": exc.status,
            "conclusion": "不在范围" if exc.status == "OUT_OF_STANDARD_SCOPE" else "无法评价",
            "reason": str(exc),
            "references": _references(profile, row, issues),
        }
        if row:
            result["thresholds"] = _thresholds(row)
        return result

    thresholds = _thresholds(row)
    grade = next(
        (
            index + 1 for index in range(len(next(iter(thresholds.values()))))
            if all(actual[metric] >= Decimal(limits[index]) for metric, limits in thresholds.items())
        ),
        None,
    )
    metric_names = "、".join(thresholds)
    if grade is None:
        reason = f"{metric_names}未同时达到所选标准表的能效限定值。"
        if len(thresholds) == 1:
            reason = f"{metric_names}低于能效限定值。"
    else:
        reason = f"{metric_names}达到所选标准表的{grade}级限值。"
    if profile == "heat_pump_chiller":
        reason = f"按标称值与实测值共同判定。{reason}"
    if profile == "heat_pump_water_heater" and grade and grade <= 2:
        reason += "达到节能评价值。"
    return {
        "conclusion": f"{grade}级" if grade else "低于能效限定值",
        "reason": reason,
        "thresholds": thresholds,
        "references": _references(profile, row, issues),
    }


def _capacity_field(key):
    return (key, *_CAPACITY_FIELDS[key], ())


def _metric_fields(*metrics):
    return tuple(
        (_METRIC_KEYS[metric], metric, _METRIC_UNITS.get(metric, "W/W"), ()) for metric in metrics
    )


def _category_field(profile):
    return ("category", "产品型式", "", (*TABLES[profile], "其他类别"))


def _water_heater_fields(values):
    fields = ["heat_source"]
    if values.get("heat_source") != "空气源":
        return fields
    fields.extend(("unit_type", "heating_method"))
    unit_type = values.get("unit_type")
    method = values.get("heating_method")
    if not unit_type or not method or (unit_type == "低温型" and method == "静态加热"):
        return fields
    fields.append("heating_capacity_kw")
    try:
        heating_kw = _number(values, "heating_capacity_kw", "额定制热量")
    except _InputProblem:
        return fields
    if heating_kw >= 10 and method == "循环加热":
        fields.append("with_pump")
    fields.append("cop")
    return fields


def _visible_fields(profile, values):
    if profile == "heat_pump_water_heater":
        return _water_heater_fields(values)
    fields = ["category"]
    category = values.get("category", "").strip()
    if category not in TABLES[profile]:
        return fields
    if profile in {"unitary_ac", "duct_ac"}:
        fields.append(_STATIC_PRESSURE)
    first_row = TABLES[profile][category][0]
    if profile == "heat_pump_chiller" and first_row["table"] == "表6":
        fields.append("design_condition")
    if profile == "multi_split_ac" and first_row["table"] == "表3":
        fields.append("water_cooling_mode")
    if first_row["capacity"]:
        fields.append(first_row["capacity"])
    try:
        row = _match_row(profile, values, category)
        _check_pending(profile, row, category, values)
    except _InputProblem:
        return fields
    if profile == "heat_pump_chiller":
        fields.extend(("labelled_metric", "measured_metric"))
    else:
        fields.extend(_METRIC_KEYS[metric] for metric in row["metrics"])
    return fields


PROFILES = {
    profile: {
        "standard": standard, "label": label, "evaluate": partial(_evaluate, profile),
        "visible_fields": partial(_visible_fields, profile),
    }
    for profile, (standard, label) in STANDARDS.items()
}
PROFILES["unitary_ac"]["fields"] = (
    _category_field("unitary_ac"), (_STATIC_PRESSURE, "室内机静压（表压力）", "Pa", ()),
    _capacity_field("cooling_capacity_w"), *_metric_fields("SEER", "APF", "IPLV", "AEER", "COP"),
)
PROFILES["duct_ac"]["fields"] = (
    _category_field("duct_ac"), (_STATIC_PRESSURE, "室内机静压（表压力）", "Pa", ()),
    _capacity_field("cooling_capacity_w"), *_metric_fields("SEER", "APF", "IPLV", "EER"),
)
PROFILES["multi_split_ac"]["fields"] = (
    _category_field("multi_split_ac"),
    ("water_cooling_mode", "水冷机组功能", "", ("热泵型", "单冷型")),
    _capacity_field("cooling_capacity_w"), _capacity_field("heating_capacity_w"),
    *_metric_fields("SEER", "APF", "EERmin", "IPLV(C)", "EER", "HSPF", "-12℃ COP", "-20℃ COP"),
)
PROFILES["heat_pump_water_heater"]["fields"] = (
    ("heat_source", "热源", "", ("空气源", "水源或其他")),
    ("unit_type", "型式", "", ("普通型", "低温型")),
    ("heating_method", "加热方式", "", ("一次加热", "循环加热", "静态加热")),
    _capacity_field("heating_capacity_kw"),
    ("with_pump", "供泵情况（仅≥10 kW循环加热）", "", ("提供水泵", "不提供水泵")),
    *_metric_fields("COP"),
)
PROFILES["heat_pump_chiller"]["fields"] = (
    _category_field("heat_pump_chiller"), _capacity_field("cooling_capacity_kw"),
    _capacity_field("heating_capacity_kw"),
    ("design_condition", "设计工况", "", _DESIGN_CONDITIONS),
    ("labelled_metric", "所属型式的标称能效指标", "", ()),
    ("measured_metric", "所属型式的实测能效指标", "", ()),
)
