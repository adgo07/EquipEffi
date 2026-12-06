"""空调与热泵设备资料能效评价候选。"""

from __future__ import annotations

from decimal import Context, Decimal, ROUND_HALF_UP, localcontext
from fractions import Fraction
from functools import lru_cache, partial
from .grading_decisions import decision, ordered_limits
from .reference_data import load_standard_section

from ...evaluation.decimal_math import decimal


RESOURCE = "climate_candidate.json"


@lru_cache(maxsize=None)
def _tables(profile):
    tables = load_standard_section(RESOURCE, profile)[0]
    if profile == "heat_pump_chiller":
        rule = decision("D03")
        if rule["direction"] != "at_most":
            raise ValueError("蒸汽耗量必须按上限比较")
        for category, rows in tables.items():
            if category.startswith("饱和蒸汽"):
                for row in rows:
                    ordered_limits(row["metrics"][rule["metric"]], increasing=True)
    if profile == "multi_split_ac":
        for category, metric in decision("D06")["metrics_by_category"].items():
            if any(row["table"] != "表3" or set(row["metrics"]) != {metric} for row in tables[category]):
                raise ValueError("水冷多联机表3指标与机型不一致")
    return tables


def standard_pack(profile):
    return load_standard_section(RESOURCE, profile)[1]


def multi_split_rows():
    return _tables("multi_split_ac").items()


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
_METRIC_UNITS = {"SEER": "Wh/Wh", "APF": "Wh/Wh", "HSPF": "Wh/Wh", "CSPF": "Wh/Wh"}
_PERFORMANCE_RATIOS = {*_METRIC_KEYS, "ACCOP", "ACOP", "COPc", "COPdh", "COPH", "COPI", "CSPF", "IPLVI"}
_CAPACITY_FIELDS = {
    "cooling_capacity_w": ("名义制冷量", "W"),
    "heating_capacity_w": ("名义制热量", "W"),
    "cooling_capacity_kw": ("名义制冷量", "kW"),
    "heating_capacity_kw": ("名义制热量", "kW"),
}
_STATIC_PRESSURE = "static_pressure_pa"
_DESIGN_CONDITIONS = ("在规定名义工况范围内", "超出规定名义工况范围", "不确定")
_CHILLER = "heat_pump_chiller"
_CHILLER_COMFORT = ("舒适型/水冷式", "舒适型/风冷式")
_CHILLER_SEASONAL = "（表1季节或部分负荷通道）"
_CHILLER_FULL_LOAD = "（表2满负荷通道）"
_CHILLER_LEGACY = {name + suffix: name for suffix in (_CHILLER_SEASONAL, _CHILLER_FULL_LOAD)
                   for name in _CHILLER_COMFORT}
def _chiller_choices():
    return (*_CHILLER_COMFORT, *(name for name in _tables(_CHILLER) if name not in _CHILLER_LEGACY),
            "其他类别")


_CHILLER_REPORT_FIELDS = (
    ("labelled_metric", "所属型式的标称能效指标"),
    ("labelled_secondary_metric", "标称附加指标1"),
    ("labelled_tertiary_metric", "标称附加指标2"),
)

WORKBOOK_ADDITIONS = {
    "unitary_ac": (("cooling_input_w", "基站名义制冷总输入功率", "W", ()),),
    "duct_ac": (
        ("eer_cooling_input_w", "全新风名义制冷输入功率（按规定修正）", "W", ()),
    ),
    "multi_split_ac": (
        ("cooling_input_w", "水冷名义制冷输入功率（按规定修正）", "W", ()),
    ),
    "heat_pump_water_heater": (
        ("heating_input_kw", "额定制热输入功率（按规定含水泵）", "kW", ()),
    ),
    _CHILLER: (
        ("cooling_input_kw", "名义制冷整机输入功率（含适用配套设备）", "kW", ()),
        ("heating_input_kw", "名义制热整机输入功率（按适用标准口径）", "kW", ()),
        ("low_temperature_capacity_kw", "额定低温制热量（COPdh工况）", "kW", ()),
        ("low_temperature_input_kw", "额定低温制热输入功率（不含辅助电加热）", "kW", ()),
    ),
}
_POINT_FIELDS = {profile: {key: (label, unit) for key, label, unit, _ in fields}
                 for profile, fields in WORKBOOK_ADDITIONS.items()}

# Every capacity and input power comes from the same declared rating point.
_METRIC_POINTS = {
    ("unitary_ac", "COP"): ("cooling_capacity_w", "cooling_input_w", "JB/T 11968-2014 §3.2、§3.3、§3.7；CQC31-439121-2013 表11-1"),
    ("duct_ac", "EER"): ("cooling_capacity_w", "eer_cooling_input_w", "GB 37479-2019 §6.3；GB/T 25128-2010 §6.3.4、§6.3.5；CQC31-439121-2013 表12-1"),
    ("multi_split_ac", "EER"): ("cooling_capacity_w", "cooling_input_w", "GB 21454-2021 §4.4、表3；GB/T 18837-2015 §5.4.18、§6.4.18.3"),
    ("heat_pump_water_heater", "COP"): ("heating_capacity_kw", "heating_input_kw", "GB 29541-2013 §7；GB/T 21362-2008 §3.9～§3.11；GB/T 23137-2008 §5.5.3"),
}
_CHILLER_POINTS = {
    ("表1", "COPc"): ("cooling_capacity_kw", "cooling_input_kw", "GB 19577-2024 §6.1、附录A；GB/T 18430.1-2024 §6.4.3.1；GB/T 18430.2-2016 §6.3.3.4"),
    ("表3", "COPh"): ("heating_capacity_kw", "heating_input_kw", "GB 19577-2024 §6.2；GB/T 25127.1-2020 或 GB/T 25127.2-2020 §3.2"),
    ("表3", "COPdh"): ("low_temperature_capacity_kw", "low_temperature_input_kw", "GB 19577-2024 §6.2；GB/T 25127.1-2020 或 GB/T 25127.2-2020 §3.3"),
    ("表4", "COP"): ("heating_capacity_kw", "heating_input_kw", "GB 19577-2024 §6.3；GB/T 19409-2013 §5.3.16.3、表8"),
    ("表6", "COPH"): ("heating_capacity_kw", "heating_input_kw", "GB 19577-2024 §6.5；GB/T 25861-2023 §5.2.5"),
    ("表6", "COP"): ("heating_capacity_kw", "heating_input_kw", "GB 19577-2024 §6.5；JB/T 12840-2016 §6.3.3、§6.3.4；CQC31-439121-2013 表19-8"),
    ("表8", "COPI"): ("cooling_capacity_kw", "cooling_input_kw", "GB 19577-2024 §6.7；JB/T 12839-2016 §6.3.3.3～§6.3.3.4；CQC31-439121-2013 表19-10"),
}


class _InputProblem(Exception):
    def __init__(self, status, reason, issue=None, *, outcome=None):
        super().__init__(reason)
        self.status = status
        self.issue = issue
        self.outcome = outcome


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


def _number(values, key, label):
    raw = values.get(key, "")
    if not isinstance(raw, str):
        raise _InputProblem("INVALID_INPUT", f"{label}应为十进制数值文本。")
    if not raw.strip():
        raise _InputProblem("INSUFFICIENT_DATA", f"请填写{label}。")
    try:
        value = decimal(raw)
    except ValueError as exc:
        raise _InputProblem("INVALID_INPUT", f"{label}应为有限数值。") from exc
    allow_zero = key == _STATIC_PRESSURE
    if value < 0 or (not allow_zero and value == 0):
        limit = "非负" if allow_zero else "正"
        raise _InputProblem("INVALID_INPUT", f"{label}应为{limit}数。")
    return value


def _validate_number(values, field):
    key, label, _, _ = field
    try:
        _number(values, key, label)
    except _InputProblem as problem:
        return str(problem)
    return None


def _reported_precision(value, places, label, issue):
    # Inspect significant fractional digits without ambient Decimal normalization.
    _, digits, exponent = value.as_tuple()
    if exponent < -places and any(digits[exponent + places:]):
        raise _InputProblem(
            "INSUFFICIENT_DATA", f"请提供按标准处理至{places}位小数的{label}。", issue,
        )


def _metric_point(profile, row, metric):
    if profile == _CHILLER:
        return _CHILLER_POINTS.get((row["table"], metric))
    return _METRIC_POINTS.get((profile, metric))


def _point_number(profile, values, key):
    label, unit = _POINT_FIELDS[profile].get(key) or _CAPACITY_FIELDS[key]
    value = _number(values, key, f"{label}（{unit}）")
    if abs(value.adjusted()) > 300 or len(value.as_tuple().digits) > 150:
        raise _InputProblem("INVALID_INPUT", f"{label}的数量级或有效数字超出可计算范围。")
    return value, label, unit


def _comparison_value(value, places, rounded):
    if not rounded:
        return value
    if isinstance(value, Decimal):
        # All rounded-profile thresholds are below 100.
        return (value.quantize(Decimal("0.01"), context=Context(prec=5, rounding=ROUND_HALF_UP))
                if value < 100 else value)
    scale = 10 ** places
    integral, remainder = divmod(value.numerator * scale, value.denominator)
    return Fraction(integral + (2 * remainder >= value.denominator), scale)


def _read_metric(profile, row, metric, key, label, values, derivations, places=None, issue=None):
    point = _metric_point(profile, row, metric)
    rounded = profile in _ROUNDING_ISSUES
    reported = _number(values, key, label) if values.get(key) else None
    if reported is not None and issue:
        _reported_precision(reported, places, label, issue)
    if point is None:
        value = reported if reported is not None else _number(values, key, label)
        return _comparison_value(value, 2, rounded), value

    capacity_key, power_key, source = point
    if not values.get(power_key) or not values.get(capacity_key):
        if reported is not None:
            return _comparison_value(reported, 2, rounded), reported
        missing = capacity_key if values.get(power_key) else power_key
        field_label, _ = _POINT_FIELDS[profile].get(missing) or _CAPACITY_FIELDS[missing]
        raise _InputProblem("INSUFFICIENT_DATA", f"请填写{label}，或补充同工况的{field_label}以计算。")

    capacity, capacity_label, unit = _point_number(profile, values, capacity_key)
    power, power_label, _ = _point_number(profile, values, power_key)
    ratio = Fraction(capacity) / Fraction(power)
    precision_review = issue is not None and (ratio * 10 ** places).denominator != 1
    if precision_review:
        if reported is None:
            raise _InputProblem("INSUFFICIENT_DATA", f"{label}的计算值超过规定精度，请填写按标准处理至{places}位小数的资料值。", issue)
        comparison = reported
    else:
        comparison = _comparison_value(ratio, 2, rounded)
        if reported is not None and _comparison_value(reported, 2, rounded) != comparison:
            raise _InputProblem("INVALID_INPUT", f"{label}与同工况容量和输入功率计算值不一致，请核对资料。")
    derivations[metric] = {
        "formula": "Q/P", "source": source, "capacity": str(capacity), "power": str(power), "unit": unit,
        "capacity_field": capacity_label, "power_field": power_label,
        "exact_ratio": str(ratio), "comparison_value": str(comparison),
    }
    if reported is not None:
        comparison = _comparison_value(reported, 2, rounded)
        derivations[metric].update(
            comparison_source="reported", reported_value=str(reported), comparison_value=str(comparison),
        )
        if precision_review:
            derivations[metric]["required_decimal_places"] = places
        return comparison, reported
    derivations[metric]["comparison_source"] = "calculated"
    return comparison, ratio


def _attach_point_evidence(result, derivations):
    if not derivations:
        return
    result["parameter_derivation"] = derivations
    references = result["references"]
    references["sources"].extend(dict.fromkeys(point["source"] for point in derivations.values()))
    references["point_ratio_numeric_profile_id"] = "EQUIPEFFI_CLIMATE_EXACT_POINT_RATIO_V1"
    points = []
    with localcontext(Context(prec=30, rounding=ROUND_HALF_UP)):
        for metric, evidence in derivations.items():
            if "required_decimal_places" in evidence:
                result.setdefault("warnings", []).append(
                    f"{metric}的计算商 {evidence['exact_ratio']} W/W 超出规定精度（{evidence['required_decimal_places']} 位小数），"
                    f"采用资料值 {evidence['comparison_value']} W/W。请核对容量、功率和资料指标。"
                )
                continue
            if evidence["comparison_source"] == "reported":
                result["reason"] = f"采用资料{metric} {evidence['reported_value']} W/W，同工况计算核对一致。" + result["reason"]
                continue
            value = Fraction(evidence["comparison_value"])
            display = Decimal(value.numerator) / Decimal(value.denominator)
            reading = f"{display:.2f}"
            approximate = "约 " if Fraction(reading) != value else ""
            points.append(f"{metric} {approximate}{reading} W/W")
    if points:
        result["reason"] = "同工况容量与输入功率计算得" + "、".join(points) + "。" + result["reason"]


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
    pressure = _number(values, _STATIC_PRESSURE, "室内机静压")
    if profile == "duct_ac" and pressure == 0:
        raise _InputProblem("OUT_OF_STANDARD_SCOPE", "风管送风式空调的室内机静压须大于0 Pa。")
    if profile == "unitary_ac" and pressure > 0:
        if category.startswith("普通"):
            raise _InputProblem("OUT_OF_STANDARD_SCOPE", "普通单元式空气调节机的室内机静压须为0 Pa。")
        raise _InputProblem("INSUFFICIENT_DATA", "该专用机组静压非零，适用性需按相应产品标准确认。", outcome="INSUFFICIENT_DATA")


def _match_row(profile, values, category):
    rows = _tables(profile)[category]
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
        if profile == "multi_split_ac" and row["table"] == "表1" and row["row"] == 1:
            ref["sources"].extend((f"{standard} 4.2 表1表注", "EQP-STD-GB21454-001"))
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


def _metric_warnings(rows, reported):
    """Screen for transcription/unit mistakes without editing the grade inputs."""
    warnings = []
    context = Context(prec=30)
    for metric, reading in reported.items():
        if metric not in _PERFORMANCE_RATIOS:
            continue
        limits = [Decimal(limit) for row in rows for limit in row["metrics"].get(metric, ()) if limit is not None]
        if not limits:
            continue
        # A wide software review interval leaves room for underperforming units
        # and better equipment. Limits from another metric/condition never enter it.
        lower = context.multiply(min(limits), Decimal("0.5"))
        upper = context.multiply(max(limits), Decimal(2))
        if not lower <= reading <= upper:
            unit = _METRIC_UNITS.get(metric, "W/W")
            interval = f"{context.normalize(lower):f}～{context.normalize(upper):f} {unit}"
            warnings.append(f"{metric}超出本工况录入核对区间（{interval}），请核对指标、单位和报告工况。")
    return warnings


def _water_cooled_single(profile, row, values):
    return (profile == "multi_split_ac" and row["table"] == "表3" and
            _choice(values, "water_cooling_mode", "水冷机组功能", ("热泵型", "单冷型")) == "单冷型")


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


def _chiller_category(raw):
    name = _CHILLER_LEGACY.get(raw, raw)
    return name, name + _CHILLER_SEASONAL if name in _CHILLER_COMFORT else name


def _chiller_rows(values, category):
    name, primary = _chiller_category(category)
    first = _match_row(_CHILLER, values, primary)
    # Table 1 row 5 is the air-cooled branch at or below 50 kW. It has no Table 2 counterpart.
    if name in _CHILLER_COMFORT and first["row"] != 5:
        return first, _match_row(_CHILLER, values, name + _CHILLER_FULL_LOAD)
    return (first,)


def _chiller_metric_fields(rows, category):
    metrics = tuple(rows[0]["metrics"])
    if category.endswith(_CHILLER_FULL_LOAD):
        # Historical full-load rows stored COPc in the original generic pair.
        metrics = ("COPc", *(metric for metric in metrics if metric != "COPc"))
    return tuple(zip(metrics, _CHILLER_REPORT_FIELDS))


def _chiller_metric_values(values, rows, category, derivations):
    precision = decision("D09")
    places = precision["indirect_evaporative_places"] if rows[0]["table"] == "表7" else precision["default_places"]
    actual = {}
    for metric, (key, _) in _chiller_metric_fields(rows, category):
        label = f"额定{metric}"
        actual[metric], _ = _read_metric(
            _CHILLER, rows[0], metric, key, label, values, derivations, places, "EQP-STD-GB19577-004",
        )
    return actual


def _chiller_grade(row, actual):
    metrics = row["metrics"]
    if row["table"] == "表5" and decision("D03")["metric"] in metrics:
        metric = decision("D03")["metric"]
        return next((grade for grade, upper in enumerate(metrics[metric], 1)
                     if actual[metric] <= Decimal(upper)), None)
    if any(actual[metric] < Decimal(limits[-1]) for metric, limits in metrics.items()):
        return None
    return next(index + 1 for index in range(3) if all(
        limits[index] is None or actual[metric] >= Decimal(limits[index])
        for metric, limits in metrics.items()
    ))


def _evaluate_chiller(values):
    applied = []
    rows = ()
    issues = []
    derivations = {}
    try:
        category = _choice(values, "category", "产品型式", (*_chiller_choices(), *_CHILLER_LEGACY))
        if category == "其他类别":
            raise _InputProblem("OUT_OF_STANDARD_SCOPE", "所选产品型式没有可用的标准表行。")
        rows = _chiller_rows(values, category)
        if len(rows[0]["metrics"]) > 1:
            issues.append("EQP-STD-GB19577-002")
        if rows[0]["table"] == "表6":
            _check_table_six_condition(rows[0], values)
        if category.startswith("饱和蒸汽"):
            issues.append("EQP-STD-GB19577-001")
            applied.append("D03")
        actual = _chiller_metric_values(values, rows, category, derivations)
        applied.append("D09")
    except _InputProblem as exc:
        if exc.issue:
            issues.append(exc.issue)
            if exc.issue in {"EQP-STD-GB19577-004", "EQP-STD-GB21454-002"}:
                applied.append("D09")
        result = {"status": exc.status, "conclusion": "不在范围" if exc.status == "OUT_OF_STANDARD_SCOPE"
                  else "无法评价", "reason": str(exc)}
    else:
        channel_grades = [(row["table"], _chiller_grade(row, actual)) for row in rows]
        grade = min((grade for _, grade in channel_grades if grade is not None), default=None)
        if len(rows) > 1:
            outcomes = "、".join(f"{table}{f'达到{level}级' if level else '未达3级'}"
                                for table, level in channel_grades)
            if grade is not None:
                winners = "、".join(table for table, level in channel_grades if level == grade)
                outcomes += f"，最终为{grade}级（{winners}）。"
            else:
                outcomes += "。"
        else:
            metrics = "、".join(actual)
            outcomes = (f"{metrics}达到{rows[0]['table']}的{grade}级限值。" if grade is not None
                        else f"{metrics}未同时达到{rows[0]['table']}的能效限定值。")
        result = {"conclusion": f"{grade}级" if grade is not None else "低于能效限定值",
                  "reason": f"按额定指标判定。{outcomes}", "warnings": _metric_warnings(rows, actual)}
    ref = _references(_CHILLER, rows[0] if rows else None)
    if len(rows) > 1:
        ref["sources"].extend(_references(_CHILLER, rows[1])["sources"])
        ref["sources"].append("GB 19577-2024 §4.2、§5.1")
    ref["sources"].extend(issues)
    result["decision_ids"] = applied
    result["references"] = ref
    if rows:
        result["thresholds"] = ({row["table"]: _thresholds(row) for row in rows}
                                if len(rows) > 1 else _thresholds(rows[0]))
    _attach_point_evidence(result, derivations)
    return result


def _metric_values(profile, row, values, derivations):
    actual = {}
    reported = {}
    places = issue = None
    if profile == "multi_split_ac":
        places = decision("D09")["default_places"]
        issue = "EQP-STD-GB21454-002"
    for metric in row["metrics"]:
        actual[metric], reported[metric] = _read_metric(
            profile, row, metric, _METRIC_KEYS[metric], metric, values, derivations, places, issue,
        )
    return actual, reported


def _evaluate(profile, values):
    if profile == _CHILLER:
        return _evaluate_chiller(values)
    row = None
    applied = []
    issues = []
    derivations = {}
    try:
        if profile == "heat_pump_water_heater":
            index = _water_heater_row(values)
            row = _tables(profile)[str(index)][0]
            issues.extend((_ROUNDING_ISSUES[profile], "EQP-STD-GB29541-004", "EQP-STD-GB29541-005"))
            if index == 2:
                issues.append("EQP-STD-GB29541-001")
            category = ""
        else:
            choices = _tables(profile)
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
        if _water_cooled_single(profile, row, values):
            applied.append("D06")
            issues.append("EQP-STD-GB21454-001")
        actual, reported = _metric_values(profile, row, values, derivations)
        if profile == "multi_split_ac":
            applied.append("D09")
    except _InputProblem as exc:
        if exc.issue:
            issues.append(exc.issue)
            if exc.issue in {"EQP-STD-GB19577-004", "EQP-STD-GB21454-002"}:
                applied.append("D09")
        result = {
            "decision_ids": applied,
            "status": exc.status,
            "conclusion": "不在范围" if exc.status == "OUT_OF_STANDARD_SCOPE" else "无法评价",
            "reason": str(exc),
            "references": _references(profile, row, issues),
        }
        if exc.outcome:
            result["decision_outcome"] = exc.outcome
        if row:
            result["thresholds"] = _thresholds(row)
        _attach_point_evidence(result, derivations)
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
    if profile == "heat_pump_water_heater" and grade and grade <= 2:
        reason += "达到节能评价值。"
    result = {
        "conclusion": f"{grade}级" if grade else "低于能效限定值",
        "reason": reason,
        "decision_ids": applied,
        "thresholds": thresholds,
        "references": _references(profile, row, issues),
        "warnings": _metric_warnings((row,), reported),
    }
    if profile in _ROUNDING_ISSUES:
        comparison_values = {metric: str(value) for metric, value in actual.items() if values.get(_METRIC_KEYS[metric])}
        if comparison_values:
            result["comparison_values"] = comparison_values
    _attach_point_evidence(result, derivations)
    return result


def evaluate_multi_split(values):
    return _evaluate("multi_split_ac", values)


def _capacity_field(key):
    return (key, *_CAPACITY_FIELDS[key], ())


def _metric_fields(*metrics):
    return tuple(
        (_METRIC_KEYS[metric], metric, _METRIC_UNITS.get(metric, "W/W"), ()) for metric in metrics
    )


def _category_field(profile):
    return ("category", "产品型式", "", (*_tables(profile), "其他类别"))


def _append_metric_fields(fields, profile, row, metric_fields, values, *, validation=False):
    for metric, key in metric_fields:
        if key not in fields:
            fields.append(key)
        point = _metric_point(profile, row, metric)
        if point is None:
            continue
        capacity, power, _ = point
        if validation:
            show_point = values.get(power) and values.get(capacity)
        else:
            show_point = values.get(power) or (capacity not in fields and values.get(capacity))
        if not values.get(key) or show_point:
            fields.extend(field for field in (capacity, power) if field not in fields)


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
    _append_metric_fields(fields, "heat_pump_water_heater", None, (("COP", "cop"),), values)
    return fields


def _chiller_display_fields(values):
    fields = ["category"]
    category = values.get("category", "").strip()
    _, primary = _chiller_category(category)
    if primary not in _tables(_CHILLER):
        return fields, {}
    first = _tables(_CHILLER)[primary][0]
    if first["table"] == "表6":
        fields.append("design_condition")
    if first["capacity"]:
        fields.append(first["capacity"])
    try:
        rows = _chiller_rows(values, category)
        if first["table"] == "表6":
            _check_table_six_condition(rows[0], values)
    except _InputProblem:
        return fields, {}
    labels = {key: metric for metric, (key, _) in _chiller_metric_fields(rows, category)}
    if category.startswith("饱和蒸汽"):
        labels["labelled_metric"] += "（kg/(kW·h)，按资料明确的档位）"
    metric_fields = ((metric, key) for metric, (key, _) in _chiller_metric_fields(rows, category))
    _append_metric_fields(fields, _CHILLER, rows[0], metric_fields, values)
    return fields, labels


def _visible_fields(profile, values):
    if profile == "heat_pump_water_heater":
        return _water_heater_fields(values)
    if profile == _CHILLER:
        return _chiller_display_fields(values)[0]
    fields = ["category"]
    category = values.get("category", "").strip()
    if category not in _tables(profile):
        return fields
    if profile in {"unitary_ac", "duct_ac"}:
        fields.append(_STATIC_PRESSURE)
    first_row = _tables(profile)[category][0]
    if profile == "multi_split_ac" and first_row["table"] == "表3":
        fields.append("water_cooling_mode")
    if first_row["capacity"]:
        fields.append(first_row["capacity"])
    try:
        row = _match_row(profile, values, category)
        _water_cooled_single(profile, row, values)
    except _InputProblem:
        return fields
    _append_metric_fields(fields, profile, row, ((metric, _METRIC_KEYS[metric]) for metric in row["metrics"]), values)
    return fields


def _validation_fields(profile, values):
    if profile == "heat_pump_water_heater":
        if values["heat_source"] not in ("", "空气源"):
            return ("heat_source",)
        fields = ["heat_source", "unit_type", "heating_method", "heating_capacity_kw"]
        _append_metric_fields(fields, profile, None, (("COP", "cop"),), values, validation=True)
        if values["heating_method"] in ("", "循环加热"):
            try:
                heating = _number(values, "heating_capacity_kw", "额定制热量")
            except _InputProblem:
                heating = None
            if heating is None or heating >= 10:
                fields.append("with_pump")
        return fields
    category = values["category"]
    _, source_category = _chiller_category(category) if profile == _CHILLER else (category, category)
    if source_category not in _tables(profile):
        return values
    rows = _tables(profile)[source_category]
    first = rows[0]
    capacity = first["capacity"]
    fields = ["category"]
    if capacity:
        fields.append(capacity)
    if profile == _CHILLER:
        if first["table"] == "表6":
            fields.append("design_condition")
        metric_fields = ((metric, key) for metric, (key, _) in _chiller_metric_fields((first,), category))
        _append_metric_fields(fields, profile, first, metric_fields, values, validation=True)
        return fields
    if profile in {"unitary_ac", "duct_ac"}:
        fields.append(_STATIC_PRESSURE)
    if profile == "multi_split_ac" and first["table"] == "表3":
        fields.append("water_cooling_mode")
    if capacity and values[capacity]:
        try:
            rows = (_match_row(profile, values, source_category),)
        except _InputProblem:
            pass
    for row in rows:
        _append_metric_fields(fields, profile, row, ((metric, _METRIC_KEYS[metric]) for metric in row["metrics"]),
                              values, validation=True)
    return fields


def _profile_fields(profile):
    if profile == "unitary_ac":
        return (
            _category_field(profile), (_STATIC_PRESSURE, "室内机静压（表压力）", "Pa", ()),
            _capacity_field("cooling_capacity_w"), *_metric_fields("SEER", "APF", "IPLV", "AEER", "COP"),
        )
    if profile == "duct_ac":
        return (
            _category_field(profile), (_STATIC_PRESSURE, "室内机静压（表压力）", "Pa", ()),
            _capacity_field("cooling_capacity_w"), *_metric_fields("SEER", "APF", "IPLV", "EER"),
        )
    if profile == "multi_split_ac":
        return (
            _category_field(profile),
            ("water_cooling_mode", "水冷机组功能", "", ("热泵型", "单冷型")),
            _capacity_field("cooling_capacity_w"), _capacity_field("heating_capacity_w"),
            *_metric_fields("SEER", "APF", "EERmin", "IPLV(C)", "EER", "HSPF", "-12℃ COP", "-20℃ COP"),
        )
    if profile == "heat_pump_water_heater":
        return (
            ("heat_source", "热源", "", ("空气源", "水源或其他")),
            ("unit_type", "型式", "", ("普通型", "低温型")),
            ("heating_method", "加热方式", "", ("一次加热", "循环加热", "静态加热")),
            _capacity_field("heating_capacity_kw"),
            ("with_pump", "供泵情况（仅≥10 kW循环加热）", "", ("提供水泵", "不提供水泵")),
            *_metric_fields("COP"),
        )
    return (
        ("category", "产品型式", "", _chiller_choices()), _capacity_field("cooling_capacity_kw"),
        _capacity_field("heating_capacity_kw"),
        ("design_condition", "设计工况", "", _DESIGN_CONDITIONS),
        *((key, label, "", ()) for key, label in _CHILLER_REPORT_FIELDS),
    )


def _point_input_alternatives(profile, values):
    """Describe when a visible indicator can be supplied by its rating-point inputs."""
    if profile == "heat_pump_water_heater":
        metric_fields = (("COP", "cop"),)
        row = None
    else:
        category = values.get("category", "").strip()
        try:
            if profile == _CHILLER:
                _, primary = _chiller_category(category)
                if primary not in _tables(profile):
                    return {}
                rows = _chiller_rows(values, category)
                row = rows[0]
                if row["table"] == "表6":
                    _check_table_six_condition(row, values)
                metric_fields = ((metric, key) for metric, (key, _) in _chiller_metric_fields(rows, category))
            else:
                if category not in _tables(profile):
                    return {}
                row = _match_row(profile, values, category)
                _water_cooled_single(profile, row, values)
                metric_fields = ((metric, _METRIC_KEYS[metric]) for metric in row["metrics"])
        except _InputProblem:
            return {}
    alternatives = {}
    for metric, key in metric_fields:
        point = _metric_point(profile, row, metric)
        if point is not None:
            capacity, power, _ = point
            size = row["capacity"] if row else "heating_capacity_kw"
            alternatives[key] = capacity, power, capacity == size
    return alternatives


def profile_for(profile):
    standard, label = STANDARDS[profile]
    additions = WORKBOOK_ADDITIONS[profile]
    definition = {
        "standard": standard, "label": label,
        "evaluate": evaluate_multi_split if profile == "multi_split_ac" else partial(_evaluate, profile),
        "visible_fields": partial(_visible_fields, profile),
        "point_input_alternatives": partial(_point_input_alternatives, profile),
        "validation_fields": partial(_validation_fields, profile),
        "validate_number": _validate_number,
        "fields": (*_profile_fields(profile), *additions),
        "new_workbook_fields": tuple(key for key, *_ in additions),
    }
    if profile == _CHILLER:
        definition["field_labels"] = lambda values: _chiller_display_fields(values)[1]
        definition["accepted_aliases"] = {"category": _CHILLER_LEGACY}
    return definition


def __getattr__(name):
    if name == "PROFILES":
        return {profile: profile_for(profile) for profile in STANDARDS}
    if name == "TABLES":
        return {profile: _tables(profile) for profile in STANDARDS}
    raise AttributeError(name)
