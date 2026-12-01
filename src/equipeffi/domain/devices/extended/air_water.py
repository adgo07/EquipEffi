
"""Candidate efficiency assessment for fans, blowers, and submersible pumps."""

from bisect import bisect_left
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from functools import lru_cache, partial
from .reference_data import load_standard_data, load_standard_section, rule_identity
from .grading_decisions import decision
from .fan_parameters import CentrifugalParameters, IndeterminatePressureBand, centrifugal_parameters, compressibility_bounds, selection_display

from .large_pump_points import RESOURCE as LARGE_PRODUCT_POINTS
from .large_pump_points import (
    ANNEX_CURVE_RESOURCE, AXIAL_MIXED_RESOURCE, MOTOR_GUARANTEE_RESOURCE, MOTOR_TYPES,
    LargePumpMotor, SpecificSpeedPoint, derive_centrifugal_basis, derive_large_annex_basis,
)
from .sewage_pump_points import RESOURCE as SEWAGE_PRODUCT_POINTS
from .sewage_pump_points import derive_sewage_annex_basis, lookup_sewage_basis
from .mixed_submersible import CURVE_RESOURCE as MIXED_CURVES
from .mixed_submersible import RESOURCE as MIXED_GUARANTEE_POINTS
from .mixed_submersible import MOTOR_GUARANTEE_RESOURCE as MIXED_MOTOR_GUARANTEES
from .mixed_submersible import resolve_mixed_basis
from .small_pump_annex import RESOURCE as SMALL_ANNEX_POINTS
from .small_pump_annex import derive_small_pump_annex_basis
from .small_pump_points import RESOURCE as SMALL_GUARANTEE_POINTS
from .small_pump_points import (
    MOTOR_BASIS_CHOICES,
    THRUST_BEARING_DROP,
    lookup_small_pump_annex_model,
    lookup_small_pump_efficiency,
    lookup_small_pump_motor_efficiency,
    small_pump_input_conflict,
    small_pump_motor_input_conflict,
)
from .well_submersible import MOTOR_RESOURCE as WELL_MOTOR_GUARANTEES, well_motor_guarantee
from .well_submersible import CURVE_RESOURCE as WELL_CURVES
from .well_submersible import RESOURCE as WELL_GUARANTEE_POINTS
from .well_submersible import resolve_well_pump_efficiency


_OTHER = "其他类别"
_UNKNOWN = "不确定类别"
_YES_NO = ("是", "否")
_SIGNED_FIELDS = {"discharge_pressure", "inlet_temperature", "mixed_blade_angle", "pump_sewage_blade_angle",
                  "fan_inlet_stagnation_pressure_pa", "fan_outlet_stagnation_pressure_pa"}


class MissingInput(ValueError):
    """The selected branch needs additional evidence."""


class InvalidInput(ValueError):
    """The submitted value cannot represent the requested quantity."""


RESOURCE = "air_water_candidate.json"
_SECTIONS = {
    "GB 19761-2020": "fan",
    "GB 28381-2026": "blower",
    "GB 32030-2022": "submersible",
}


def _reference():
    return load_standard_data(RESOURCE)


def _tables(section):
    return load_standard_section(RESOURCE, section)[0]


def _validate_d02_standard(tables):
    drop = Fraction(decision("D02")["grade3_efficiency_relative_drop"])
    if not 0 < drop < 1:
        raise ValueError("D02 三级效率扣减比例须大于0且小于1")
    for number in ("4", "6"):
        bands = {}
        for grade, band, offsets in tables[number]["rows"]:
            bands.setdefault(tuple(band), {})[grade] = offsets
        for grades in bands.values():
            for first, second, third in zip(grades[1], grades[2], grades[3], strict=True):
                if third not in (None, "-Δη"):
                    raise ValueError(f"D02 表{number}三级效率容差标志无效")
                higher = [Fraction(value) for value in (first, second) if value is not None]
                if higher != sorted(higher, reverse=True) or (third is not None and any(value < 0 for value in higher)):
                    raise ValueError(f"D02 表{number}等级限值排序倒挂")


def standard_pack(standard):
    tables, pack_hash, _ = load_standard_section(RESOURCE, _SECTIONS[standard])
    if standard == "GB 32030-2022":
        _validate_d02_standard(tables)
        for resource in (LARGE_PRODUCT_POINTS, SEWAGE_PRODUCT_POINTS, MIXED_GUARANTEE_POINTS,
                         SMALL_ANNEX_POINTS, SMALL_GUARANTEE_POINTS, WELL_GUARANTEE_POINTS, WELL_CURVES, WELL_MOTOR_GUARANTEES,
                         ANNEX_CURVE_RESOURCE, AXIAL_MIXED_RESOURCE, MOTOR_GUARANTEE_RESOURCE,
                         MIXED_MOTOR_GUARANTEES, MIXED_CURVES):
            load_standard_data(resource)
    return pack_hash


def _choice(values, key, label, choices):
    value = values.get(key, "").strip()
    if not value:
        raise MissingInput(f"请选择{label}。")
    if value not in choices:
        raise InvalidInput(f"{label}不在可选范围内。")
    return value


def _number(values, field, *, optional=False):
    key, label, unit, _ = field
    raw = values.get(key, "").strip()
    if not raw:
        if optional:
            return None
        raise MissingInput(f"请填写{label}。")
    signed = key in _SIGNED_FIELDS
    requirement = f"{label}须为有限数值" + ("。" if signed else "，且大于 0。")
    try:
        number = Decimal(raw)
    except InvalidOperation:
        raise InvalidInput(requirement) from None
    if not number.is_finite() or abs(number.adjusted()) > 100 or len(number.as_tuple().digits) > 100:
        raise InvalidInput(requirement)
    if unit == "%" and not 1 <= number <= 100:
        raise InvalidInput(f"{label}须填写1～100的百分数本值，如82%填82。")
    if key == "pump_annex_efficiency_correction":
        if not 0 <= number < 100:
            raise InvalidInput(f"{label}须填写0至小于100的百分点。")
    elif not signed and number <= 0:
        raise InvalidInput(requirement)
    if key == "hub_ratio" and number >= 1:
        raise InvalidInput("轮毂比应小于1。")
    value = Fraction(number)
    if key == "pump_sewage_stages" and value.denominator != 1:
        raise InvalidInput("泵级数应填写正整数。")
    return value


def _validate_number(values, field):
    if field[0] in {"pump_model", "well_motor_model", "basis_standard_version"}:
        return None
    try:
        _number(values, field)
    except InvalidInput as problem:
        return str(problem)
    return None


def _in_interval(value, interval, *, power=1):
    low, low_closed, high, high_closed = interval
    low = None if low is None else Fraction(low)**power
    high = None if high is None else Fraction(high)**power
    return (
        (low is None or low < value or (low_closed and low == value))
        and (high is None or high > value or (high_closed and high == value))
    )


def _threshold_text(value):
    if value is None:
        return None
    if isinstance(value, str):
        return value
    cents = round(abs(value) * 100)
    whole, decimal = divmod(cents, 100)
    sign = "-" if value < 0 else ""
    return f"{sign}{whole}.{decimal:02d}"


def _result(conclusion, reason, references=(), thresholds=(), *, status=None):
    outcome = {
        "conclusion": conclusion,
        "reason": reason,
        "references": {
            "sources": tuple(references),
            "numeric_profile_id": "EQUIPEFFI_AIR_WATER_EXACT_RATIO_V1",
            "source_sha256": {},
        },
    }
    if thresholds:
        outcome["thresholds"] = tuple(_threshold_text(value) for value in thresholds)
        outcome["references"]["exact_thresholds"] = tuple(
            None if value is None else str(Fraction(value)) for value in thresholds
        )
    if status:
        outcome["status"] = status
    return outcome


def _unavailable(reason, references=(), thresholds=()):
    return _result("无法判定", reason, references, thresholds, status="INSUFFICIENT_DATA")


def _out(reason, references=()):
    return _result("不在范围", reason, references, status="OUT_OF_STANDARD_SCOPE")


def _grade(metric, limits, reason, references, *, lower_is_better=False):
    for grade, limit in enumerate(limits, 1):
        if limit is None:
            continue
        threshold = Fraction(limit)
        meets = metric <= threshold if lower_is_better else metric >= threshold
        if meets:
            return _result(f"{grade}级", reason, references, limits)
    if limits[2] is None:
        return _unavailable(reason, references, limits)
    return _result("未达3级", reason, references, limits)


def _with_decisions(result, *decision_ids, outcome=None):
    if outcome is None:
        status = result.get("status")
        outcome = status if status in {"INSUFFICIENT_DATA", "INVALID_INPUT"} else (
            "NOT_APPLICABLE" if status == "OUT_OF_STANDARD_SCOPE" else
            "NONCOMPLIANT" if result["conclusion"] == "未达3级" else "GRADED")
    result.update(decision_ids=list(decision_ids), decision_outcome=outcome)
    return result


def _evaluate(evaluator, standard, values):
    try:
        result = evaluator(values)
    except MissingInput as error:
        result = _unavailable(str(error))
    except InvalidInput as error:
        result = _result("无法判定", str(error), status="INVALID_INPUT")
    _, pack_hash, source_hashes = load_standard_section(RESOURCE, _SECTIONS[standard])
    refs = result["references"]
    refs["pack_sha256"] = pack_hash
    refs["source_sha256"].update(source_hashes)
    refs.update(rule_identity(standard))
    return result


def _field(key, label, unit="", choices=()):
    return key, label, unit, choices


def _get_choice(values, field):
    key, label, _, choices = field
    return _choice(values, key, label, choices)


def _flag(values, field):
    return _get_choice(values, field) == "是"


def _classification(values, field, *, reference="第1章"):
    classification = _get_choice(values, field)
    if classification == _OTHER:
        return _out("所选设备不属于本标准评价范围。", (reference,))
    if classification == _UNKNOWN:
        return _unavailable("请根据设备型号或技术资料确认适用类别。", (reference,))
    return classification


_FAN_CENTRIFUGAL_USE = _field("fan_use", "通风机用途或结构", choices=(
    "一般用途", "工业锅炉离心引风", "电站锅炉离心通风", "暖通空调离心通风",
    "前向多翼（非外转子电动机直联）", "空调用管道型、箱型或无蜗壳", _OTHER, _UNKNOWN,
))
_FAN_AXIAL_USE = _field(
    "fan_use", "通风机用途", choices=("一般用途", "电站轴流通风", _OTHER, _UNKNOWN),
)
_FAN_EXTERNAL = _field("fan_motor", "外转子直联电动机型式", choices=(
    "三相单速且低于6极", "单相", "三相多速", "三相6极及以上", _UNKNOWN,
))
_FAN_WHEEL = _field("size_number", "机号")
_FAN_PSI = _field("pressure_coefficient", "最高效率点压力系数")
_FAN_NS = _field("specific_speed", "最高效率点比转速")
_FAN_HUB = _field("hub_ratio", "轮毂比")
_FAN_EFF = _field("fan_efficiency", "稳定工作区最高通风机效率", "%")
_FAN_UNIT_EFF = _field("unit_efficiency", "稳定工作区最高机组效率", "%")
_FAN_METRIC_FIELDS = {field[0]: field for field in (_FAN_EFF, _FAN_UNIT_EFF)}
_FAN_PEAK_POWER = _field("fan_peak_input_power_kw", "效率峰值点输入功率（叶轮／外转子电动机）", "kW")
_FAN_IMPELLER_POWER = _field(_FAN_PEAK_POWER[0], "最高效率点叶轮输入功率", "kW")
_FAN_MOTOR_POWER = _field(_FAN_PEAK_POWER[0], "最高效率点电动机输入功率", "kW")
_FAN_SUCTION = _field("double_suction", "是否双吸入", choices=_YES_NO)
_FAN_BOX = _field("inlet_box", "进口是否带进气箱", choices=_YES_NO)
_FAN_DIFFUSER = _field("diffuser", "出口是否带扩散筒", choices=_YES_NO)
_FAN_VARIABLE = _field("variable_pitch", "运行中动叶是否可同步调节", choices=_YES_NO)
_FAN_REVERSIBLE = _field("reversible", "是否可逆转", choices=_YES_NO)
_FAN_NOMINAL_WHEEL = _field("fan_nominal_impeller_diameter_mm", "叶轮公称外径（与机号任选其一）", "mm")
_FAN_SINGLE_STAGE = _field("fan_single_stage", "是否单级", choices=_YES_NO)
_FAN_TIP_DIAMETER = _field("fan_tip_diameter_mm", "最高效率点对应叶尖外径", "mm")
_FAN_SHAFT_SPEED = _field("fan_shaft_speed_rpm", "最高效率点主轴转速", "r/min")
_FAN_STAGNATION_FLOW = _field("fan_inlet_flow_m3h", "最高效率点进口滞止容积流量", "m³/h")
_FAN_PRESSURE = _field("fan_total_pressure_pa", "最高效率点风机压力（出口减进口滞止压力）", "Pa")
_FAN_INLET_PRESSURE = _field("fan_inlet_stagnation_pressure_pa", "同点进口滞止压力（无风机压力时，须与出口同基准）", "Pa")
_FAN_OUTLET_PRESSURE = _field("fan_outlet_stagnation_pressure_pa", "同点出口滞止压力（无风机压力时，须与进口同基准）", "Pa")
_FAN_STAGNATION_DENSITY = _field("fan_inlet_density_kg_m3", "最高效率点进口滞止密度", "kg/m³")
_FAN_COMPRESSIBILITY = _field("fan_compressibility_factor", "资料所列最高效率点压缩性修正系数")
_FAN_ABSOLUTE = _field("fan_peak_absolute_pa", "最高效率点进口绝对滞止压力", "Pa")
_FAN_TEMPERATURE = _field("fan_stagnation_kelvin", "最高效率点进口滞止温度", "K")
_FAN_GAS_R = _field("fan_gas_constant", "进口气体比气体常数（按实际湿度）", "J/(kg·K)")
_FAN_KAPPA = _field("fan_peak_kappa", "最高效率点气体等熵指数")
_FAN_ROTOR_KW = _field("fan_rotor_kw", "外转子机组同点叶轮机械输入功率", "kW")
_FAN_HUB_SECTION = _field("fan_hub_section", "轴流叶轮结构", choices=("普通型", "子午加速型"))
_FAN_AXIAL_IMPELLER_DIAMETER = _field("fan_axial_impeller_diameter_mm", "轮毂对应断面的叶轮直径", "mm")
_FAN_HUB_DIAMETER = _field("fan_hub_diameter_mm", "轮毂直径（子午加速型填轮毂出口直径）", "mm")
_FAN_CENTRIFUGAL_BASIC = (
    _FAN_SINGLE_STAGE, _FAN_TIP_DIAMETER, _FAN_SHAFT_SPEED, _FAN_STAGNATION_FLOW,
    _FAN_PRESSURE, _FAN_INLET_PRESSURE, _FAN_OUTLET_PRESSURE,
    _FAN_STAGNATION_DENSITY, _FAN_COMPRESSIBILITY,
)
_FAN_TRIAL_FIELDS = (_FAN_ABSOLUTE, _FAN_TEMPERATURE, _FAN_GAS_R, _FAN_KAPPA, _FAN_ROTOR_KW)
_FAN_AXIAL_BASIC = (_FAN_HUB_SECTION, _FAN_HUB_DIAMETER, _FAN_AXIAL_IMPELLER_DIAMETER)
_FAN_AXIAL_ROW_FIELDS = (_FAN_WHEEL, _FAN_HUB, _FAN_NOMINAL_WHEEL, *_FAN_AXIAL_BASIC)


def _fan_uses_legacy_values(values, legacy_fields, basic_fields):
    has_legacy_input = (values.get("_legacy_fan_input") == "yes"
                        or any(values.get(field[0], "").strip() for field in legacy_fields))
    return has_legacy_input and not any(
        values.get(field[0], "").strip() for field in (_FAN_NOMINAL_WHEEL, *basic_fields)
    )


def _fan_size(values):
    size = _number(values, _FAN_WHEEL, optional=True)
    nominal = _number(values, _FAN_NOMINAL_WHEEL, optional=True)
    if nominal is not None:
        derived_size = nominal / 100
        if size is not None and derived_size != size:
            raise InvalidInput("机号与叶轮公称外径不一致。叶轮公称外径以毫米计，除以100应等于机号。")
        return derived_size, {"formula": "No = Dnominal_mm / 100", "value": str(derived_size)}
    if size is None:
        raise MissingInput("请填写机号或叶轮公称外径。")
    return size, {"source": "设备技术资料", "value": str(size)}


def _fan_total_pressure(values):
    pressure = _number(values, _FAN_PRESSURE, optional=True)
    inlet = _number(values, _FAN_INLET_PRESSURE, optional=True)
    outlet = _number(values, _FAN_OUTLET_PRESSURE, optional=True)
    if inlet is None or outlet is None:
        if pressure is None:
            raise MissingInput("请填写最高效率点风机压力，或同时提供同一基准的进口和出口滞止压力。")
        return pressure, "最高效率点设备技术资料"
    difference = outlet - inlet
    if difference <= 0:
        raise InvalidInput("最高效率点出口滞止压力须大于同基准的进口滞止压力。")
    if pressure is not None and pressure != difference:
        raise InvalidInput("所填风机压力与同点进、出口滞止压力差不一致。")
    return difference, "GB 19761—2020 5.2.1式(2)"


def _fan_centrifugal_parameters(values, double_suction, factor=None):
    size, size_trace = _fan_size(values)
    pressure, pressure_source = _fan_total_pressure(values)
    factor_source = "GB/T 1236—2017 §14.8.2.1" if factor is not None else "最高效率点设备技术资料"
    if factor is None:
        factor = _number(values, _FAN_COMPRESSIBILITY)
    density = _number(values, _FAN_STAGNATION_DENSITY, optional=True)
    density_source = "资料所列进口滞止密度"
    if density is None:
        if not any(values.get(f[0]) for f in (_FAN_GAS_R, _FAN_TEMPERATURE, _FAN_ABSOLUTE)):
            raise MissingInput("请填写进口滞止密度，或同点进口绝对滞止压力、滞止温度与气体常数。")
        density = _number(values, _FAN_ABSOLUTE) / (_number(values, _FAN_TEMPERATURE) * _number(values, _FAN_GAS_R))
        density_source = "GB/T 1236—2017 §14，ρsg1 = psg1 / (Rw × Tsg1)"
    calculated = centrifugal_parameters(
        tip_diameter_mm=_number(values, _FAN_TIP_DIAMETER),
        shaft_speed_rpm=_number(values, _FAN_SHAFT_SPEED),
        inlet_flow_m3h=_number(values, _FAN_STAGNATION_FLOW),
        total_pressure_pa=pressure,
        inlet_density=density,
        compressibility_factor=factor,
        double_suction=double_suction,
    )
    formula = "(7)" if double_suction else "(6)"
    flow = "qvsg1 / 2" if double_suction else "qvsg1"
    approximations = calculated.displayed_values()
    trace = dict(
        input_values={field[0]: values[field[0]] for field in
                      (_FAN_WHEEL, _FAN_NOMINAL_WHEEL, _FAN_SUCTION, *_FAN_CENTRIFUGAL_BASIC,
                       *_FAN_TRIAL_FIELDS, _FAN_PEAK_POWER)
                      if values.get(field[0])},
        size_number=size_trace,
        inlet_density={"value": str(density), "source": density_source},
        total_pressure_pa={"value": str(pressure), "source": pressure_source},
        compressibility_factor={"value": str(factor), "source": factor_source},
        formulas={"u": "π × Dtip_mm × n / 60000", "qvsg1": "q_m3h / 3600",
                  "pF": "psg2 − psg1", "ψ": "pF × kp / (ρsg1 × u²)",
                  "ns": f"5.54 × n × sqrt({flow}) / (1.2 × pF × kp / ρsg1)^(3/4)"},
        approximations=approximations,
        sources=("GB/T 3235—2008 4.1", "GB 19761—2020 5.2.1式(2)、5.2.4式(5)、5.2.5式" + formula),
        summary=(f"机号 {selection_display(size)}，压力系数约 {Decimal(approximations['pressure_coefficient']):.8g}，"
                 f"比转速约 {Decimal(approximations['specific_speed']):.8g}。"),
    )
    return calculated, size, trace


def _fan_axial_parameters(values):
    size, size_trace = _fan_size(values)
    ratio = _number(values, _FAN_HUB, optional=True)
    dimensional_input = tuple(values.get(field[0], "").strip() for field in _FAN_AXIAL_BASIC)
    if ratio is None and not any(dimensional_input):
        raise MissingInput("请填写轮毂比，或提供轴流叶轮结构及对应断面的轮毂和叶轮直径。")
    ratio_trace = {"source": "设备技术资料"}
    if ratio is None or all(dimensional_input):
        section = _get_choice(values, _FAN_HUB_SECTION)
        impeller = _number(values, _FAN_AXIAL_IMPELLER_DIAMETER)
        hub = _number(values, _FAN_HUB_DIAMETER)
        if hub >= impeller:
            raise InvalidInput("轮毂直径必须小于对应断面的叶轮直径。")
        calculated = hub / impeller
        if ratio is not None and ratio != calculated:
            raise InvalidInput("资料轮毂比与所填尺寸计算值不一致，请核对对应断面或只填写一种来源。")
        ratio = calculated
        ratio_trace = {"formula": "Dhub / Dimpeller",
                       "section": "轮毂出口" if section == "子午加速型" else "普通轮毂测量断面"}
    trace = dict(
        input_values={field[0]: values[field[0]] for field in _FAN_AXIAL_ROW_FIELDS if values.get(field[0])},
        size_number=size_trace,
        hub_ratio={**ratio_trace, "value": str(ratio)},
        sources=("GB/T 3235—2008 4.1、4.3.1和表3", "GB 19761—2020 表3注"),
        summary=f"机号 {selection_display(size)}，轮毂比约 {selection_display(ratio)}。",
    )
    return ratio, size, trace


def _fan_result(result, trace):
    if trace:
        result["parameter_derivation"] = trace
        result["references"]["sources"] += trace["sources"]
        result["reason"] += trace["summary"]
    return result


def _fan_centrifugal_efficiency(values, metric_field, trace):
    supplied = _number(values, metric_field, optional=True)
    if supplied is not None:
        return supplied
    unit_efficiency = metric_field == _FAN_UNIT_EFF
    power_field = _FAN_MOTOR_POWER if unit_efficiency else _FAN_IMPELLER_POWER
    power = _number(values, power_field, optional=True)
    if trace is None or power is None:
        raise MissingInput(f"请填写{metric_field[1]}，或提供设备资料中同一最高效率点的风量、风机压力、"
                           f"压缩性修正系数和{power_field[1]}。")
    flow = _number(values, _FAN_STAGNATION_FLOW) / 3600
    pressure = Fraction(trace["total_pressure_pa"]["value"])
    factor = Fraction(trace["compressibility_factor"]["value"])
    percentage = flow * pressure * factor / (10 * power)
    if not 1 <= percentage <= 100:
        raise InvalidInput("按同点资料算得的效率须在1%～100%，请核对风量、风机压力、压缩性修正系数和输入功率。")
    symbol = "Pe" if unit_efficiency else "Pr"
    source = "GB 19761—2020 5.2.2式(3)" if unit_efficiency else "GB 19761—2020 5.2.1式(1)"
    trace["input_values"][power_field[0]] = values[power_field[0]]
    trace["efficiency"] = {
        "metric": metric_field[0],
        "power": power_field[1],
        "formula": f"100 × (q_m3h / 3600) × pF × kp / (1000 × {symbol})",
        "value": str(percentage),
    }
    trace["sources"] += (source,)
    trace["summary"] += f"同点资料计算效率约 {selection_display(percentage)}%。"
    return percentage


def _fan_row(table_numbers, coefficient, speed, size):
    if isinstance(coefficient, CentrifugalParameters):
        speed = coefficient.specific_speed_fourth_power
        speed_power = 4
        pressure_matches = coefficient.pressure_coefficient_in_band
    else:
        speed_power = 1
        pressure_matches = partial(_in_interval, coefficient)
    for table in table_numbers:
        for coefficient_range, speed_range, size_range, thresholds, source in _tables("fan")[str(table)]:
            if (_in_interval(size, size_range) and _in_interval(speed, speed_range, power=speed_power)
                    and pressure_matches(coefficient_range)):
                return thresholds, source, table
    return None, None, None


def _fan_centrifugal(values, *, external=False, factor=None):
    ids = ["D01"]
    fan_metrics = decision("D01")["metrics_by_table"]
    if external:
        refs = ("第4章a)6)", "EQP-STD-GB19761-003")
        try:
            motor = _get_choice(values, _FAN_EXTERNAL)
        except MissingInput as error:
            return _with_decisions(_unavailable(str(error), refs), *ids)
        if motor == _UNKNOWN:
            return _with_decisions(_unavailable("无法确认表4专用分支，请核对外转子电动机型式。", refs), *ids)
        if motor != _FAN_EXTERNAL[3][0]:
            result = _unavailable("所选外转子电动机型式不适用表4。请提供其他适用路径及其效率资料。", refs)
            return _with_decisions(result, *ids, outcome="UNDETERMINED")
        tables = (4,)
        correction = ()
    else:
        use = _classification(values, _FAN_CENTRIFUGAL_USE)
        if isinstance(use, dict):
            return _with_decisions(use, *ids)
        if use == "空调用管道型、箱型或无蜗壳":
            return _with_decisions(_out("第1章明确排除该通风机结构。", ("第1章",)), *ids)
        double_suction = _flag(values, _FAN_SUCTION)
        inlet_box = _flag(values, _FAN_BOX)
        hvac = use == "暖通空调离心通风"
        rule = decision("D07")
        components = sorted(key for key, applies in (
            ("double_suction", double_suction), ("hvac", hvac), ("inlet_box", inlet_box),
        ) if applies)
        if len(components) > 1:
            ids.append("D07")
            if components not in rule["verified_combinations"]:
                result = _unavailable("该多项修正的结构组合尚未核实，无法确定效率限值。", ("EQP-STD-GB19761-001",))
                return _with_decisions(result, *ids, outcome="UNDETERMINED")
        deductions = rule["deductions_percentage_points"]
        correction = tuple(max(deltas) for deltas in zip(*(deductions[key] for key in components)))
        tables = (1, 2)
    trace = None
    if _fan_uses_legacy_values(values, (_FAN_PSI, _FAN_NS), _FAN_CENTRIFUGAL_BASIC + _FAN_TRIAL_FIELDS):
        psi = _number(values, _FAN_PSI)
        speed = _number(values, _FAN_NS)
        size = _number(values, _FAN_WHEEL)
    else:
        if not _flag(values, _FAN_SINGLE_STAGE):
            result = _unavailable("比转速公式仅适用于单级离心通风机。", ("GB 19761—2020 5.2.5",))
            return _with_decisions(result, *ids, outcome="UNDETERMINED")
        if external:
            double_suction = _flag(values, _FAN_SUCTION)
        if factor is None and not values.get(_FAN_COMPRESSIBILITY[0], "").strip():
            if not any(values.get(field[0], "").strip() for field in (_FAN_ABSOLUTE, _FAN_KAPPA)):
                raise MissingInput("请填写最高效率点压缩性修正系数，或提供同点进口绝对滞止压力、气体等熵指数与叶轮机械输入功率。")
            kappa = _number(values, _FAN_KAPPA)
            if kappa <= 1:
                raise InvalidInput("气体等熵指数须大于1。")
            bounds = compressibility_bounds(
                _fan_total_pressure(values)[0], _number(values, _FAN_ABSOLUTE),
                _number(values, _FAN_STAGNATION_FLOW),
                _number(values, _FAN_ROTOR_KW if external else _FAN_IMPELLER_POWER), kappa)
            low, high = (_fan_centrifugal(values, external=external, factor=f) for f in bounds)
            if (low["conclusion"], low["references"]) != (high["conclusion"], high["references"]):
                return _unavailable("压缩性系数计算区间跨选表或判级边界，请提供同点报告值。", ("GB/T 1236—2017 §14.8.2.1",))
            if trace_data := low.get("parameter_derivation"):
                trace_data["compressibility_factor"] = {"bounds": list(map(str, bounds)),
                                                       "source": "GB/T 1236—2017 §14.8.2.1"}
                if "efficiency" in trace_data:
                    efficiency = trace_data["efficiency"]
                    efficiency["bounds"] = [efficiency.pop("value"), high["parameter_derivation"]["efficiency"]["value"]]
                trace_data["sources"] += ("GB/T 1236—2017 §14.8.2.1",)
                low["references"]["sources"] += ("GB/T 1236—2017 §14.8.2.1",)
                low["reason"] += f" 同点计算压缩性修正系数约 {selection_display(bounds[0])}。"
            return low
        psi, size, trace = _fan_centrifugal_parameters(values, double_suction, factor)
        speed = None
    try:
        limits, source, table = _fan_row(tables, psi, speed, size)
    except IndeterminatePressureBand:
        result = _unavailable("压力系数过于接近查表边界，无法确认适用表行。", tuple(f"表{n}" for n in tables))
        return _fan_result(_with_decisions(result, *ids, outcome="UNDETERMINED"), trace)
    if source is None:
        result = _unavailable("压力系数、比转速和机号的组合未命中适用表行。", tuple(f"表{n}" for n in tables))
        return _fan_result(_with_decisions(result, *ids, outcome="UNDETERMINED"), trace)
    if not any(limits):
        result = _unavailable("适用表格未给出该组合的效率限值。", (source,))
        return _fan_result(_with_decisions(result, *ids, outcome="UNDETERMINED"), trace)
    if correction:
        limits = tuple(None if limit is None else Fraction(limit) - delta for limit, delta in zip(limits, correction))
    metric_field = _FAN_METRIC_FIELDS[fan_metrics[str(table)]]
    reason = f"按{metric_field[1]}与适用限值比较。"
    refs = (source, "第4章a)", "5.3a)", "EQP-STD-GB19761-003")
    try:
        metric = _fan_centrifugal_efficiency(values, metric_field, trace)
    except MissingInput as error:
        return _fan_result(_with_decisions(_unavailable(str(error), refs, limits), *ids), trace)
    if "D07" in ids:
        reason += "多项修正逐等级采用最大单项减幅。"
        refs += ("EQP-STD-GB19761-001",)
    result = _grade(metric, limits, reason, refs)
    outcome = "UNDETERMINED" if result.get("status") == "INSUFFICIENT_DATA" else None
    return _fan_result(_with_decisions(result, *ids, outcome=outcome), trace)


def _fan_axial(values):
    use = _classification(values, _FAN_AXIAL_USE)
    if isinstance(use, dict):
        return _with_decisions(use, "D01", "D04")
    inlet_box = _flag(values, _FAN_BOX)
    diffuser = _flag(values, _FAN_DIFFUSER)
    adjustable = _flag(values, _FAN_VARIABLE)
    rule = decision("D04")
    trace = None
    if adjustable and not (inlet_box or diffuser):
        thresholds = rule["adjustable_pitch_thresholds"]
        source = "第4章b)5)、5.3b)5)"
    else:
        reversible = _flag(values, _FAN_REVERSIBLE)
        if inlet_box or reversible or adjustable:
            result = _unavailable("该轴流结构涉及尚未确定适用关系的效率条款。",
                                  ("EQP-STD-GB19761-001", "EQP-STD-GB19761-002"))
            return _with_decisions(result, "D04", outcome="UNDETERMINED")
        if diffuser:
            hub, size = map(Fraction, rule["diffuser_designated_point"])
        else:
            hub, size, trace = _fan_axial_parameters(values)
        thresholds, source, _ = _fan_row((3,), hub, 0, size)
        if thresholds is None or not any(thresholds):
            result = _unavailable("表3未给出该轴流分支的效率限值。", ("表3",))
            return _fan_result(_with_decisions(result, "D01", "D04", outcome="UNDETERMINED"), trace)
        if not diffuser:
            correction = rule["without_diffuser_increase_percentage_points"]
            thresholds = tuple(None if limit is None else Fraction(limit) + correction for limit in thresholds)
    metric_field = _FAN_METRIC_FIELDS[decision("D01")["metrics_by_table"]["3"]]
    try:
        metric = _number(values, metric_field)
    except MissingInput as error:
        if not trace:
            raise
        result = _unavailable(str(error), (source,), thresholds)
        return _fan_result(_with_decisions(result, "D01", "D04"), trace)
    result = _grade(metric, thresholds, f"按{metric_field[1]}与适用限值比较。",
                    (source, "第4章b)", "5.3b)", "EQP-STD-GB19761-002"))
    outcome = "UNDETERMINED" if result.get("status") == "INSUFFICIENT_DATA" else None
    return _fan_result(_with_decisions(result, "D01", "D04", outcome=outcome), trace)


_BLOWER_SCOPE = _field("medium_use", "介质及用途", choices=("一般用途空气", "其他用途空气", "其他介质", _UNKNOWN))
_BLOWER_FLOW = _field("inlet_flow", "进口容积流量", "m³/h")
_BLOWER_STANDARD_FLOW = _field("standard_flow", "标准容积流量", "m³/min")
_BLOWER_PRESSURE = _field("discharge_pressure", "排气表压", "kPa")
_BLOWER_RATIO = _field("pressure_ratio", "整机压比")
_BLOWER_INLET_ABSOLUTE = _field("blower_inlet_absolute_pressure", "进气绝对全压力", "kPa")
_BLOWER_DISCHARGE_ABSOLUTE = _field("blower_discharge_absolute_pressure", "排气绝对全压力", "kPa")
_BLOWER_ABSOLUTE_PRESSURES = (_BLOWER_INLET_ABSOLUTE, _BLOWER_DISCHARGE_ABSOLUTE)
_BLOWER_RATIO_SOURCE = "GB 28381—2026 第3章引用 GB/T 4975—2018 第4.9～4.11条"
_BLOWER_RISE = _field("pressure_rise", "升压", "kPa")
_BLOWER_TEMPERATURE = _field("inlet_temperature", "进口温度", "℃")
_BLOWER_POLYTROPIC = _field("polytropic_efficiency", "多变效率", "%")
_BLOWER_EFF = _field("overall_efficiency", "整机效率", "%")
_BLOWER_ENERGY = _field("specific_energy", "容积比能", "kJ/m³")


_BLOWER_HEAD = _field("blower_head", "保证点多变能量头", "kJ/kg")
_BLOWER_TOTAL_HEAD = _field("blower_total_head", "保证点总能量头", "kJ/kg")
_BLOWER_KW = _field("blower_input_kw", "保证点机组实际输入功率", "kW")
_BLOWER_MASS = _field("blower_mass_flow", "保证点出口质量流量", "kg/s")
_BLOWER_ACTUAL_FLOW = _field("blower_actual_flow", "保证点实际容积流量", "m³/min")


_BLOWER_OUTLET_FLOW = _field("blower_outlet_m3s", "保证点出口实际流量", "m³/s")
_BLOWER_OUTLET_DENSITY = _field("blower_outlet_density", "同点出口气体密度", "kg/m³")


def _blower_basis(number):
    if number <= 2:
        return (_BLOWER_HEAD, _BLOWER_TOTAL_HEAD)
    if number == 3:
        return (_BLOWER_HEAD, _BLOWER_MASS, _BLOWER_KW)
    return (_BLOWER_KW, _BLOWER_ACTUAL_FLOW)


def _blower_metric(values, number, field):
    reported = _number(values, field, optional=True)
    if reported is not None:
        return reported, None
    basis = _blower_basis(number)
    derive_mass = number == 3 and not values.get(_BLOWER_MASS[0], "").strip() and any(
        values.get(f[0], "").strip() for f in (_BLOWER_OUTLET_FLOW, _BLOWER_OUTLET_DENSITY))
    if derive_mass:
        basis = (_BLOWER_HEAD, _BLOWER_OUTLET_FLOW, _BLOWER_OUTLET_DENSITY, _BLOWER_KW)
    if not all(values.get(key, "").strip() for key, *_ in basis):
        missing = "、".join(label for key, label, *_ in basis if not values.get(key, "").strip())
        raise MissingInput(f"请填写{field[1]}，或补充{missing}。")
    inputs = [_number(values, item) for item in basis]
    if number <= 2:
        value = 100 * inputs[0] / inputs[1]
        formula = "§7.3 式(1) 100 × hpol / htot"
    elif number == 3:
        mass = inputs[1] * inputs[2] if derive_mass else inputs[1]
        value = 100 * inputs[0] * mass / inputs[-1]
        formula = "§7.4 式(4) 100 × hpol × qm / Ptot"
        if derive_mass:
            formula += "，qm = Qout × ρout"
    else:
        value = 60 * inputs[0] / inputs[1]
        formula = "§7.5 式(5) 60 × Ps / q实际(m³/min)"
    if number <= 3 and not 1 <= value <= 100:
        raise InvalidInput("计算效率须在1%～100%，请核对同点资料及单位。")
    return value, {"formula": formula, "value": str(value),
                   "input_values": {item[0]: values[item[0]] for item in basis}}


def _endpoints(axis, value):
    index = bisect_left(axis, value)
    if index < len(axis) and axis[index] == value:
        return (index,)
    return (index - 1, index)


def _interpolate(value, axis, indexes, limits):
    if any(limit is None for limit in limits):
        return None
    if len(indexes) == 1:
        return limits[0]
    lower, upper = (axis[index] for index in indexes)
    first, last = (Fraction(limit) for limit in limits)
    return first + (last - first) * (value - lower) / (upper - lower)


@lru_cache(maxsize=6)
def _blower_table(number):
    table = _tables("blower")[str(number)]
    flows = tuple(Fraction(flow) for flow in table["points"])
    return flows, tuple(Fraction(pressure) for pressure in table["pressures"]), tuple(table["points"].values())


def _blower_limits(number, flow, pressure, flow_axis, pressures, points):
    flow_indexes = _endpoints(flow_axis, flow)
    pressure_indexes = _endpoints(pressures, pressure) if pressures else (0,)
    selected = tuple(points[index] for index in flow_indexes)
    if pressures:
        columns = ":".join(chr(ord("C") + index) for index in pressure_indexes)
    else:
        columns = "B:D"
    refs = [f"表{number}，列{columns}，第{', '.join(str(row) for point in selected for row in point['rows'])}行"]
    if len(flow_indexes) > 1 or len(pressure_indexes) > 1:
        refs.append("第5章、附录A")
    limits = []
    for grade_index in range(3):
        pressure_limits = []
        for point in selected:
            grade_row = point["thresholds"][grade_index]
            pressure_limits.append(_interpolate(
                pressure, pressures, pressure_indexes, tuple(grade_row[index] for index in pressure_indexes),
            ))
        limits.append(_interpolate(flow, flow_axis, flow_indexes, pressure_limits))
    return limits, tuple(refs)


def _blower(values, *, number):
    scope = _get_choice(values, _BLOWER_SCOPE)
    if scope == _UNKNOWN:
        return _unavailable("请确认输送介质和设备用途。", ("第1章",))
    if scope == "其他介质" or (number <= 3 and scope != "一般用途空气"):
        return _out("设备介质或用途超出所选鼓风机分支的适用范围。", ("第1章",))
    flow_axis, pressure_axis, points = _blower_table(number)
    flow_field = _BLOWER_FLOW if number <= 3 else _BLOWER_STANDARD_FLOW
    flow = _number(values, flow_field)
    if not flow_axis[0] <= flow <= flow_axis[-1]:
        return _out(f"{flow_field[1]}超出所选鼓风机分支的适用范围。", ("第1章",))
    pressure = None
    ratio_evidence = None
    pressure_warning = None
    if number <= 3:
        gauge = _number(values, _BLOWER_PRESSURE, optional=True)
        reported_ratio = _number(values, _BLOWER_RATIO, optional=True)
        inlet, discharge = (_number(values, field, optional=True) for field in _BLOWER_ABSOLUTE_PRESSURES)
        ratio = reported_ratio
        if inlet is not None and discharge is not None:
            ratio = discharge / inlet
            displayed = selection_display(ratio)
            display_value = f"约 {displayed}" if Fraction(displayed) != ratio else displayed
            ratio_evidence = {
                "formula": "p_discharge_absolute_total / p_inlet_absolute_total",
                "inlet_kpa": str(inlet),
                "discharge_kpa": str(discharge),
                "exact_value": str(ratio),
                "display_value": display_value,
            }
            if reported_ratio is not None:
                ratio_evidence["reported_value"] = values[_BLOWER_RATIO[0]]
                if reported_ratio != ratio:
                    pressure_warning = (
                        f"资料填报的整机压比 {values[_BLOWER_RATIO[0]]} 与绝对全压力计算值有差异，"
                        "范围核对采用计算值。请核对设备资料中的工况和精度。"
                    )
        elif (inlet is not None or discharge is not None) and (gauge is not None or ratio is not None):
            pressure_warning = "进、排气绝对全压力只填了一项，范围核对使用已填的排气表压或资料压比。"
        if not ((gauge is not None and 30 <= gauge <= 200)
                or (ratio is not None and Fraction("1.3") <= ratio <= 3)):
            if gauge is None or ratio is None:
                result = _unavailable(
                    "请提供排气表压、整机压比或同一工况的进、排气绝对全压力，以确认透平鼓风机的适用范围。",
                    ("第1章",),
                )
            else:
                result = _out("排气表压与整机压比均超出透平鼓风机适用范围。", ("第1章",))
            return _with_blower_pressure_evidence(result, ratio_evidence, pressure_warning)
        metric_field = _BLOWER_EFF if number == 3 else _BLOWER_POLYTROPIC
    else:
        pressure = _number(values, _BLOWER_RISE)
        if not pressure_axis[0] <= pressure <= pressure_axis[-1]:
            return _out("升压超出所选鼓风机分支的适用范围。", ("第1章",))
        if number in (4, 5) and _number(values, _BLOWER_TEMPERATURE) > 45:
            return _out("进口温度超过罗茨鼓风机适用范围的45℃。", ("第1章",))
        metric_field = _BLOWER_ENERGY
    limits, refs = _blower_limits(number, flow, pressure, flow_axis, pressure_axis, points)
    if any(limit is None for limit in limits):
        policy = decision("D08")
        result = _unavailable("该组合的表值或插值端点有空缺。" + policy["missing"] + "。",
                              (*refs, "EQP-STD-GB28381-005"), limits)
        return _with_decisions(result, "D08", outcome="UNDETERMINED")
    metric, evidence = _blower_metric(values, number, metric_field)
    result = _grade(metric, limits, f"按{metric_field[1]}与适用限值比较。", refs, lower_is_better=number >= 4)
    if evidence:
        result["parameter_derivation"] = evidence
        result["references"]["sources"] += ("GB 28381—2026 " + evidence["formula"],)
        result["reason"] += f" 同点计算{metric_field[1]}约 {selection_display(metric)} {metric_field[2]}。"
    if number >= 4:
        return _with_decisions(result, "D08")
    return _with_blower_pressure_evidence(result, ratio_evidence, pressure_warning)


def _with_blower_pressure_evidence(result, evidence, warning):
    if evidence is not None:
        result["references"]["sources"] += (_BLOWER_RATIO_SOURCE,)
        result["derived_pressure_ratio"] = evidence
        result["reason"] += f" 整机压比 {evidence['display_value']}，由同一工况的进、排气绝对全压力计算。"
    if warning:
        result["warnings"] = (warning,)
    return result


def _blower_visible_fields(values, number):
    active = set(_blower_visible_pressure_fields(values) if number <= 3 else values.keys())
    metric = _BLOWER_POLYTROPIC if number <= 2 else _BLOWER_EFF if number == 3 else _BLOWER_ENERGY
    alternatives = list(_blower_basis(number))
    if number == 3:
        alternatives.extend((_BLOWER_OUTLET_FLOW, _BLOWER_OUTLET_DENSITY))
        if values.get(_BLOWER_MASS[0], "").strip():
            active.difference_update((_BLOWER_OUTLET_FLOW[0], _BLOWER_OUTLET_DENSITY[0]))
    if values.get(metric[0], "").strip():
        active.difference_update(f[0] for f in alternatives)
    return active


def _blower_visible_pressure_fields(values):
    inlet, discharge = (field[0] for field in _BLOWER_ABSOLUTE_PRESSURES)
    if values.get(inlet, "").strip() or values.get(discharge, "").strip():
        return values.keys() - {_BLOWER_RATIO[0]}
    if values.get(_BLOWER_RATIO[0], "").strip():
        return values.keys() - {inlet, discharge}
    return values.keys()


_PUMP_POWER = _field("rated_power", "额定功率", "kW")
_PUMP_EFF = _field("pump_unit_efficiency", "潜水电泵机组效率", "%")
_PUMP_BASE = _field("specified_unit_efficiency", "产品标准规定的机组效率（未扣容差）", "%")
_PUMP_MOTOR = _field("rated_motor_efficiency", "电动机额定效率保证值（未扣容差）", "%")
_PUMP_SMALL_MOTOR_BASIS = _field("small_pump_motor_basis", "电动机效率保证值查表依据",
                                choices=MOTOR_BASIS_CHOICES)
_PUMP_SMALL_HALF_OPEN = _field("small_pump_semi_open_impeller", "混流泵采用半开式叶轮", choices=_YES_NO)
_PUMP_SMALL_SUCTION = _field("small_pump_impeller_suction", "叶轮吸入型式", choices=("单吸", "双吸"))
_PUMP_WELL = _field("specified_pump_efficiency", "井用泵规定点效率（未扣容差）", "%")
_PUMP_ANNEX_HYDRAULIC_EFF = _field("specified_pump_efficiency", "按附录A确定的泵效率", "%")
_PUMP_HEAD = _field("specified_head", "规定扬程", "m")
_PUMP_HEAD_AT_RATED = _field("head_at_rated_flow", "规定流量下扬程", "m")
_PUMP_BASIS_VERSION = _field("basis_standard_version", "规定效率资料引用版次")
_WELL_MOTOR_MODEL = _field("well_motor_model", "井用配套电动机型号")
_PUMP_MODEL = _field("pump_model", "产品型号")
_PUMP_FLOW = _field("specified_flow", "规定流量", "m³/h")
AXIAL_FLOW_AT_SPECIFIED_HEAD = _field("flow_at_specified_head", "规定扬程下流量", "m³/h")
_PUMP_RATED_SPEED = _field("pump_rated_speed", "水泵额定转速", "r/min")
_PUMP_MIXED_ANGLE = _field("mixed_blade_angle", "导叶式叶片安放角", "°")
_PUMP_THRUST_BEARING = _field("thrust_disc_sliding_bearing", "带推力盘的滑动轴承", choices=("否", "是"))
_PUMP_TABLE_BASIS = "按产品标准表计算"
_PUMP_BASIS_SOURCE = _field("pump_basis_source", "规定机组效率取得方式",
                            choices=("按资料填写", _PUMP_TABLE_BASIS))
_PUMP_LARGE_ANNEX_BASIS = "按附录A计算"
_PUMP_LARGE_BASIS_SOURCE = _field("pump_basis_source", "规定机组效率取得方式",
                                  choices=("按资料填写", _PUMP_LARGE_ANNEX_BASIS))
_PUMP_SEWAGE_SPEED_BASIS = "按同一表点变更同步转速计算"
_PUMP_SEWAGE_ANNEX_BASIS = "按附录A效率资料计算"
_PUMP_SEWAGE_ANNEX_MOTOR_BASIS = "按附录A和表3无滑动轴承电机计算"
_PUMP_SEWAGE_BASIS_SOURCE = _field(
    *_PUMP_BASIS_SOURCE[:3],
    choices=(*_PUMP_BASIS_SOURCE[3], _PUMP_SEWAGE_SPEED_BASIS,
             _PUMP_SEWAGE_ANNEX_BASIS, _PUMP_SEWAGE_ANNEX_MOTOR_BASIS),
)
_PUMP_SYNCHRONOUS_SPEED = _field("pump_motor_synchronous_speed", "配套电机同步转速", "r/min")
_PUMP_SUPPLY_VOLTAGE = _field("pump_supply_voltage", "额定电压", "V")
_PUMP_SUPPLY_FREQUENCY = _field("pump_supply_frequency", "额定频率", "Hz")
_PUMP_LARGE_MOTOR_KIND = _field("pump_large_motor_kind", "配套电动机种类", choices=MOTOR_TYPES)
_PUMP_SEWAGE_MOTOR_KIND = _field(*_PUMP_LARGE_MOTOR_KIND[:3], choices=("普通单相", "单相电容运转"))
_PUMP_LARGE_CONSTRUCTION = _field("pump_large_construction", "离心泵水力结构", choices=("蜗壳式", "导叶式"))
_PUMP_LARGE_AXIAL_MOUNT = _field("pump_large_axial_mount", "轴流泵安装型式", choices=("上泵式", "下泵式"))
_PUMP_LARGE_DRIVE = _field("pump_large_drive", "泵与电动机传动形式", choices=("同轴", "减速机非同轴"))
_PUMP_LARGE_MOTOR_FILL = _field("pump_large_motor_fill", "电机充液方式", choices=("干式", "充油式", "充水式"))
_PUMP_SPECIFIC_SPEED = _field("pump_large_specific_speed", "泵比转速（按适用产品标准）")
_PUMP_LARGE_VFD = _field("pump_large_vfd", "有无变频控制器", choices=_YES_NO)
_PUMP_LARGE_COOLING = _field("pump_large_cooling_loop", "有无冷却回路", choices=_YES_NO)
_PUMP_LARGE_NS_FIELDS = (
    _field("pump_best_point_impeller_inlet_flow", "最佳效率点的单叶轮入口流量", "m³/h"),
    _field("pump_best_point_stage_head", "最佳效率点的单级扬程", "m"),
    _field("pump_best_point_shaft_speed", "最佳效率点的泵轴转速", "r/min"),
)
_PUMP_LARGE_CORRECTION = _field("pump_annex_efficiency_correction", "资料中的比转数效率修正量", "百分点")
_PUMP_LARGE_ANNEX_FIELDS = (_PUMP_LARGE_AXIAL_MOUNT, _PUMP_LARGE_DRIVE, *_PUMP_LARGE_NS_FIELDS,
                           _PUMP_LARGE_CORRECTION, _PUMP_ANNEX_HYDRAULIC_EFF)
_PUMP_SEWAGE_STAGES = _field("pump_sewage_stages", "泵级数")
_PUMP_SEWAGE_CUTTER = _field("pump_sewage_cutter", "有无切割机构", choices=_YES_NO)
_PUMP_SEWAGE_ANGLE = _field("pump_sewage_blade_angle", "叶片安放角", "°")
_PUMP_POINT_FIELDS = {
    2: (_PUMP_LARGE_MOTOR_KIND, _PUMP_LARGE_CONSTRUCTION, _PUMP_LARGE_MOTOR_FILL,
        _PUMP_SPECIFIC_SPEED, _PUMP_LARGE_VFD, _PUMP_THRUST_BEARING, _PUMP_LARGE_COOLING),
    3: (_PUMP_SEWAGE_STAGES, _PUMP_SEWAGE_CUTTER, _PUMP_SEWAGE_ANGLE),
}
_PUMP_COMMON_POINT_FIELDS = (_PUMP_FLOW, _PUMP_SUPPLY_VOLTAGE, _PUMP_SUPPLY_FREQUENCY, _PUMP_SYNCHRONOUS_SPEED)
_PUMP_GRADE1_REPORT_LABEL = "一级保证点流量与扬程验收"
_PUMP_GRADE23_REPORT_LABEL = "二、三级保证点流量与扬程验收"
_PUMP_REPORT_FAILED = "未通过"
_PUMP_LEGACY_REPORT_FIELDS = frozenset({"hydraulic_acceptance_grade1", "hydraulic_acceptance_grade23"})
_PUMP_LARGE_LEGACY_TABLE_FIELDS = frozenset(
    field[0] for field in (_PUMP_BASIS_SOURCE, *_PUMP_COMMON_POINT_FIELDS, *_PUMP_POINT_FIELDS[2])
) - {_PUMP_FLOW[0]}
_PUMP_VARIANTS = {
    1: ("QDX和QD", "QX和Q", "QY", "QS", "QXR", "QXL", "其他"),
    2: ("离心式", "轴流式", "混流式（蜗壳）", "混流式（导叶）"),
    3: ("旋流式", "轴流式", "混流式", "其他式"),
    4: ("充水式", "充油式", "屏蔽式", "单相"),
    6: ("蜗壳式", "导叶式"),
}
_PUMP_REFERENCES = {
    1: "5.1、表1；GB/T 25409-2025 4.3、5.2.2",
    2: "5.2、表2；JB/T 11916-2025 5.2.2、5.2.3",
    3: "5.3、表3；GB/T 24674-2021 5.2.4、5.2.6",
    4: "5.4、表4；GB/T 2816-2014、GB/T 2818-2014",
    6: "5.5、表6；JB/T 10608-2017 3.3、4.2.2",
}
_PUMP_BASIS_VERSIONS = {
    1: ("GB/T 25409-2025",),
    2: ("JB/T 11916-2025",),
    3: ("GB/T 24674-2021",),
    4: ("GB/T 2816-2014", "GB/T 2818-2014"),
    6: ("JB/T 10608-2017",),
}
_PUMP_PENDING_GRADE3 = {
    1: "三级限值需提供电动机额定效率保证值，或按产品资料确认适用的电动机效率查表依据。",
    4: "适用表行缺少井用潜水电泵三级效率限值。",
    6: "适用表行缺少混流潜水电泵三级效率限值。",
}
_PUMP_GRADE3_RELATIVE_DROP = Fraction("0.045")
_PUMP_TEST_METHOD = "GB/T 12785-2014"


def _pump_basis_tokens(text):
    text = text.translate(str.maketrans("—–－、，；;", "---,,,,"))
    return {"".join(part.upper().split()) for part in text.split(",") if part.strip()}


def _pump_report_fields(number):
    grade1 = ("1B", "1U") if number == 4 else ("1B",)
    grade23 = ("2B", "2U") if number == 4 else ("2B",)
    return (
        _field("hydraulic_acceptance_grade1", _PUMP_GRADE1_REPORT_LABEL, choices=(*grade1, _PUMP_REPORT_FAILED)),
        _field("hydraulic_acceptance_grade23", _PUMP_GRADE23_REPORT_LABEL, choices=(*grade23, _PUMP_REPORT_FAILED)),
    )


def _submersible_grade_with_acceptance(values, number, power, metric, limits, references):
    if limits[2] is not None and metric < limits[2]:
        return _result("未达3级", "机组效率低于三级限定值。", references, limits)

    attained = [grade for grade, limit in enumerate(limits, 1) if limit is not None and metric >= limit]
    efficiency = f"机组效率达到{attained[0]}级效率限值。" if attained else ""
    if number == 4:
        expected = {
            grade: grades[0]
            for grade, interval, grades in _tables("submersible")["5"]["rows"]
            if _in_interval(power, interval)
        }
        references += ("5.4.5、表5",)
    else:
        sections = {1: "5.1.4", 6: "5.5.4"}
        expected = {1: "1B", 2: "2B", 3: "2B"}
        references += (sections[number],)
    references += (f"{_PUMP_TEST_METHOD} 表7；适用报告验收等级 {expected[1]}、{expected[2]}",)
    if not any(values.get(key, "").strip() for key in _PUMP_LEGACY_REPORT_FIELDS):
        reason = efficiency
        if limits[2] is None:
            reason += _PUMP_PENDING_GRADE3[number]
        reason += "资料缺少保证点流量和扬程的符合性依据，无法确定能效等级。"
        if number == 1:
            reason += "请核对保证点验收资料：一级按1B（流量±5%、扬程±3%），二、三级按2B（流量±8%、扬程±5%）。"
        return _unavailable(reason, references, limits)

    grade1_field, grade23_field = _pump_report_fields(number)
    reasons = []
    missing = False
    for grade in attained:
        field = grade1_field if grade == 1 else grade23_field
        reported = _pump_report_choice(values, field)
        required = expected[grade]
        if reported == required:
            reason = "".join((efficiency, *dict.fromkeys(reasons), f"保证点流量和扬程验收符合{required}。"))
            return _result(f"{grade}级", reason, references, limits)
        if reported == _PUMP_REPORT_FAILED:
            reasons.append(f"报告显示保证点流量或扬程未通过{required}验收。")
        else:
            missing = True
            reasons.append(f"缺少保证点流量和扬程通过{required}的报告结论。")

    if limits[2] is None:
        required = expected[3]
        if _pump_report_choice(values, grade23_field) == _PUMP_REPORT_FAILED:
            reasons.append(f"报告显示保证点流量或扬程未通过{required}验收。")
        else:
            missing = True
            reasons.append(_PUMP_PENDING_GRADE3[number])
            if _pump_report_choice(values, grade23_field) != required:
                reasons.append(f"缺少保证点流量和扬程通过{required}的报告结论。")
    reason = "".join((efficiency, *dict.fromkeys(reasons)))
    if missing:
        return _unavailable(reason, references, limits)
    return _result("未达3级", reason, references, limits)


def _pump_report_choice(values, field):
    if not values.get(field[0], "").strip():
        return ""
    return _get_choice(values, field)


def _pump_graph_assessment(values, number, power, metric, low_limits, high_limits, references):
    """Require the entire source-curve reading interval to support a conclusion."""
    if number in (2, 3):
        variant = _get_choice(values, _pump_variant(number))
        assess = partial(_submersible_grade_with_head, values, number, variant, metric)
    else:
        assess = partial(_submersible_grade_with_acceptance, values, number, power, metric)
    permissive = assess(low_limits, references)
    conservative = assess(high_limits, references)
    if conservative["conclusion"] == permissive["conclusion"]:
        outcome = conservative
        outcome["reason"] = "按原图判别区间核对。" + outcome["reason"]
    else:
        attained = next((grade for grade, limit in enumerate(high_limits, 1)
                         if limit is not None and metric >= limit), None)
        efficiency = f"机组效率可确认达到{attained}级效率限值。" if attained else ""
        outcome = _unavailable(
            efficiency + "原图取值区间可能影响能效等级，请提供经核实的规定效率资料。",
            conservative["references"]["sources"],
        )
        if number == 2 and variant == "轴流式":
            outcome = _with_decisions(outcome, "D05", outcome="UNDETERMINED")
    outcome["references"].pop("exact_thresholds", None)
    bounds = tuple(None if low is None else (str(low), str(high))
                   for low, high in zip(low_limits, high_limits, strict=True))
    outcome["references"]["graph_threshold_bounds"] = bounds
    outcome["thresholds"] = tuple(
        None if low is None else f"{_threshold_text(Fraction((low * 100).__floor__(), 100))}～"
        f"{_threshold_text(Fraction((high * 100).__ceil__(), 100))}"
        for low, high in zip(low_limits, high_limits, strict=True)
    )
    return outcome


def _small_pump_allowance(values):
    motor = _number(values, _PUMP_MOTOR, optional=True)
    guarantee = None
    if values.get(_PUMP_SMALL_MOTOR_BASIS[0], "").strip():
        _get_choice(values, _PUMP_SMALL_MOTOR_BASIS)
        product_point = lookup_small_pump_efficiency(values)
        conflict = small_pump_motor_input_conflict(values, product_point)
        if conflict:
            return None, None, conflict
        guarantee = lookup_small_pump_motor_efficiency(values, product_point)
        if guarantee is not None:
            if motor is not None and motor != guarantee.efficiency:
                return None, guarantee, "报告中的电动机效率保证值与表列保证值不一致，请核对。"
            motor = guarantee.efficiency
    if motor is None:
        return None, None, ""
    motor /= 100
    if motor <= Fraction("0.02"):
        raise InvalidInput("电动机额定效率保证值不在小型潜水电泵三级公式的有效范围内。")
    relative_drop = Fraction("0.1003") / (motor - Fraction("0.02")) - Fraction("0.067")
    if relative_drop >= 1:
        raise InvalidInput("电动机额定效率保证值计算出的三级扣减不得达到规定电泵效率。")
    return relative_drop, guarantee, ""


def _small_pump_limits(base, relative_drop, matches):
    return [None if value is None else base + Fraction(value) if grade < 3 else
            None if relative_drop is None else base * (1 - relative_drop)
            for grade, value, _ in matches]


def _submersible_large_axial(values, metric, limits, references):
    rule = decision("D05")
    references += ("EQP-STD-GB32030-002", "JB/T 11916-2025 5.2.2、5.2.3")
    if metric < limits[2]:
        return _result("未达3级", "机组效率低于三级限定值。", references, limits)

    higher_grade = next((grade for grade, limit in enumerate(limits[:2], 1)
                         if limit is not None and metric >= limit), None)
    efficiency = f"机组效率达到{higher_grade or 3}级效率限值。"
    if higher_grade is not None:
        head = _number(values, _PUMP_HEAD, optional=True)
        measured_head = _number(values, _PUMP_HEAD_AT_RATED, optional=True)
        if head is None or measured_head is None:
            return _unavailable(efficiency + "请提供资料中的规定扬程及规定流量下扬程，用于核对一、二级条件。",
                                references, limits)
        if measured_head >= head * Fraction(rule["grade12_head_ratio"]):
            return _result(f"{higher_grade}级", efficiency + "规定流量下扬程达到一、二级要求。", references, limits)
        efficiency += "规定流量下扬程低于一、二级要求。"
    flow = _number(values, _PUMP_FLOW, optional=True)
    measured_flow = _number(values, AXIAL_FLOW_AT_SPECIFIED_HEAD, optional=True)
    if flow is None or measured_flow is None:
        return _unavailable(efficiency + "请提供资料明确记录的规定流量及规定扬程下流量，用于核对三级条件。",
                            references, limits)
    if measured_flow >= flow * Fraction(rule["grade3_flow_ratio"]):
        return _result("3级", efficiency + "规定扬程下流量达到规定流量的92%。", references, limits)
    return _result("未达3级", efficiency + "规定扬程下流量低于规定流量的92%。", references, limits)


def _submersible_grade_with_head(values, number, variant, metric, limits, references):
    if number == 2 and variant == "轴流式":
        if limits[2] is None:
            return _with_decisions(_unavailable("适用表行缺少三级效率限值。", references, limits),
                                   "D05", outcome="UNDETERMINED")
        return _with_decisions(_submersible_large_axial(values, metric, limits, references), "D05")
    if metric < limits[2]:
        return _result("未达3级", "机组效率低于三级限定值。", references, limits)
    higher_grade = next(
        (grade for grade, limit in enumerate(limits[:2], 1) if limit is not None and metric >= limit),
        None,
    )
    efficiency = f"机组效率达到{higher_grade or 3}级效率限值。"
    head = _number(values, _PUMP_HEAD, optional=True)
    at_specified_flow = _number(values, _PUMP_HEAD_AT_RATED, optional=True)
    if head is None or at_specified_flow is None:
        return _unavailable(efficiency + "请补充资料中的规定扬程和规定流量下扬程。", references, limits)
    if number == 2:
        higher_ratio = Fraction("0.98") if variant == "离心式" else Fraction("0.96")
        grade3_ratio = Fraction("0.94") if variant == "离心式" else Fraction("0.90")
    else:
        higher_ratio = Fraction("0.94") if variant == "轴流式" else Fraction("0.97")
        grade3_ratio = Fraction("0.90") if variant == "轴流式" else Fraction("0.94")
    if higher_grade is not None and at_specified_flow >= head * higher_ratio:
        return _result(f"{higher_grade}级", efficiency + "规定流量下的扬程达到相应等级要求。", references, limits)
    if higher_grade is not None:
        efficiency += "规定流量下的扬程低于一、二级要求。"
    if at_specified_flow >= head * grade3_ratio:
        return _result("3级", efficiency + "规定流量下的扬程达到三级要求。", references, limits)
    return _result("未达3级", efficiency + "规定流量下的扬程低于三级要求。", references, limits)


def _pump_variant(number):
    return _field("pump_variant", "结构型式", choices=(*_PUMP_VARIANTS[number], _UNKNOWN))


def _pump_basis_result(outcome, source, note="", *, extra_sources=()):
    for filename, digest in extra_sources:
        outcome["references"]["source_sha256"][filename] = digest
    if source is not None:
        filename, digest = source
        outcome["references"]["source_sha256"][filename] = digest
    if note:
        outcome["reason"] = note + outcome["reason"]
    return outcome


def _small_pump_basis(values, references):
    conflict = small_pump_input_conflict(values)
    if conflict:
        return None, conflict, references, ()
    report = _number(values, _PUMP_BASE, optional=True)
    point = lookup_small_pump_efficiency(values)
    if point is None:
        if report is not None:
            return report, "", (*references, "用户资料的规定机组效率"), ()
        model = lookup_small_pump_annex_model(values)
        if model is not None:
            return _small_pump_annex_basis(values, references, model)
        return None, "请提供经核实的规定机组效率，或补充可唯一对应产品标准表的型号和规定点资料。", references, ()

    sources = ((SMALL_GUARANTEE_POINTS, point.pack_sha256),)
    references += point.references
    base = point.corrected_efficiency
    if base is None:
        if report is None:
            return None, "请确认设备是否采用带推力盘的滑动轴承，或提供资料中的规定机组效率。", references, sources
        bearing_value = point.efficiency - THRUST_BEARING_DROP
        if report not in (point.efficiency, bearing_value):
            reason = (f"资料规定机组效率与产品标准表值{_threshold_text(point.efficiency)}%"
                      f"及带推力盘滑动轴承修正值{_threshold_text(bearing_value)}%均不一致，请核对型号和资料。")
            return None, reason, (*references, "GB/T 25409-2025 4.3.4"), sources
        return report, "", (*references, "用户资料的规定机组效率"), sources
    if report is not None and report != base:
        return None, "资料规定机组效率与产品标准表及适用的轴承修正值不一致，请核对。", references, sources
    return base, "", references, sources


def _small_pump_annex_basis(values, references, model):
    references += ("GB/T 25409-2025 4.3.3 PDF9；规范性附录A",)
    legacy_specific_speed = _number(values, _PUMP_SPECIFIC_SPEED, optional=True)
    double_suction = False
    if legacy_specific_speed is None:
        suction = _pump_report_choice(values, _PUMP_SMALL_SUCTION)
        if not suction:
            return None, "该型号的规定参数在表外，按附录A确定效率。请按产品资料确认叶轮为单吸或双吸，或提供经核实的规定机组效率。", references, ()
        double_suction = suction == "双吸"
    if values.get(_PUMP_SMALL_MOTOR_BASIS[0], "").strip():
        _get_choice(values, _PUMP_SMALL_MOTOR_BASIS)
    conflict = small_pump_motor_input_conflict(values)
    if conflict:
        return None, conflict, references, ()
    motor = lookup_small_pump_motor_efficiency(values)
    if motor is None:
        return None, "请按设备的电动机结构与极数选取有表值的保证值档位，或提供经核实的规定机组效率。", references, ()
    basis = derive_small_pump_annex_basis(
        model, legacy_specific_speed=legacy_specific_speed, double_suction=double_suction, motor=motor,
        half_open_impeller=_flag(values, _PUMP_SMALL_HALF_OPEN) if model.hydraulic_type == 2 else False,
        thrust_bearing=_flag(values, _PUMP_THRUST_BEARING),
    )
    # The product table was consulted to establish that the duty is off-table,
    # even when the motor guarantee itself came from equipment documentation.
    sources = ((SMALL_ANNEX_POINTS, basis.pack_sha256),
               (SMALL_GUARANTEE_POINTS, load_standard_data(SMALL_GUARANTEE_POINTS)[1]))
    return basis.value, basis.reason, tuple(dict.fromkeys((*references, *basis.sources))), sources


def _product_table_basis(values, number, variant, power, references, *, speed_changed=False):
    if number == 2 and (variant != "离心式" or _get_choice(values, _PUMP_LARGE_MOTOR_KIND) != "低压三相异步"):
        return None, "大中型自动查表用于低压三相异步离心泵，请提供本设备的规定机组效率资料。", references, None
    if _number(values, _PUMP_SUPPLY_FREQUENCY) != 50:
        return None, "自动查表适用50 Hz规定点，请提供本设备的规定机组效率资料。", references, None

    stages = _number(values, _PUMP_SEWAGE_STAGES) if number == 3 else None
    conditions = dict(
        flow=_number(values, _PUMP_FLOW),
        power=power,
        speed=_number(values, _PUMP_SYNCHRONOUS_SPEED) if stages is None or stages == 1 else None,
        voltage=_number(values, _PUMP_SUPPLY_VOLTAGE),
    )
    if number == 2:
        filename = LARGE_PRODUCT_POINTS
        basis = derive_centrifugal_basis(
            **conditions,
            construction=_get_choice(values, _PUMP_LARGE_CONSTRUCTION),
            motor_fill=_get_choice(values, _PUMP_LARGE_MOTOR_FILL),
            specific_speed=_number(values, _PUMP_SPECIFIC_SPEED),
            has_vfd=_flag(values, _PUMP_LARGE_VFD),
            has_thrust_bearing=_flag(values, _PUMP_THRUST_BEARING),
            has_cooling_loop=_flag(values, _PUMP_LARGE_COOLING),
        )
    else:
        filename = SEWAGE_PRODUCT_POINTS
        basis = lookup_sewage_basis(
            **conditions,
            variant=variant,
            head=_number(values, _PUMP_HEAD),
            stages=stages,
            has_cutter=_flag(values, _PUMP_SEWAGE_CUTTER),
            blade_angle=_number(values, _PUMP_SEWAGE_ANGLE, optional=True)
            if variant in ("轴流式", "混流式") else None,
            speed_changed=speed_changed,
        )
    source = (filename, basis.pack_sha256) if basis.pack_sha256 else None
    return basis.value, basis.reason, (*references, *basis.sources), source


def _sewage_annex_basis(values, variant, power, table_motor, references):
    if _number(values, _PUMP_SUPPLY_FREQUENCY) != 50:
        return None, "附录A计算用于50 Hz规定点，请按本设备资料填写规定机组效率。", references, None
    voltage = _number(values, _PUMP_SUPPLY_VOLTAGE)
    motor_fields = {}
    if table_motor:
        motor_fields["motor_fill"] = _get_choice(values, _PUMP_LARGE_MOTOR_FILL)
        if voltage == 220:
            motor_fields["capacitor_motor"] = _get_choice(values, _PUMP_SEWAGE_MOTOR_KIND) == "单相电容运转"
    basis = derive_sewage_annex_basis(
        variant=variant,
        flow=_number(values, _PUMP_FLOW),
        head=_number(values, _PUMP_HEAD),
        stages=_number(values, _PUMP_SEWAGE_STAGES),
        has_cutter=_flag(values, _PUMP_SEWAGE_CUTTER),
        blade_angle=_number(values, _PUMP_SEWAGE_ANGLE) if variant in ("轴流式", "混流式") else None,
        pump_efficiency=_number(values, _PUMP_ANNEX_HYDRAULIC_EFF),
        motor_efficiency=None if table_motor else _number(values, _PUMP_MOTOR),
        table_motor=table_motor,
        power=power,
        speed=_number(values, _PUMP_SYNCHRONOUS_SPEED) if table_motor else None,
        voltage=voltage,
        **motor_fields,
    )
    source = (SEWAGE_PRODUCT_POINTS, basis.pack_sha256) if basis.pack_sha256 else None
    return basis.value, basis.reason, (*references, *basis.sources), source


def _large_annex_basis(values, variant, power):
    if variant == "离心式":
        construction = _get_choice(values, _PUMP_LARGE_CONSTRUCTION)
    elif variant == "轴流式":
        construction = _get_choice(values, _PUMP_LARGE_AXIAL_MOUNT)
    else:
        construction = variant
    motor = None
    kind = _pump_report_choice(values, _PUMP_LARGE_MOTOR_KIND)
    if kind and kind != "其他":
        voltage = _number(values, _PUMP_SUPPLY_VOLTAGE, optional=True)
        frequency = _number(values, _PUMP_SUPPLY_FREQUENCY, optional=True)
        synchronous_speed = _number(values, _PUMP_SYNCHRONOUS_SPEED, optional=True)
        fill = _pump_report_choice(values, _PUMP_LARGE_MOTOR_FILL)
        if voltage is not None and frequency is not None and synchronous_speed is not None and fill:
            motor = LargePumpMotor(kind, voltage, frequency, synchronous_speed, fill)
    ns_inputs = tuple(_number(values, field, optional=True) for field in _PUMP_LARGE_NS_FIELDS)
    speed_point = SpecificSpeedPoint(*ns_inputs) if None not in ns_inputs else None
    return derive_large_annex_basis(
        variant=variant, construction=construction, flow=_number(values, _PUMP_FLOW), power=power,
        motor=motor, reported_motor=_number(values, _PUMP_MOTOR, optional=True), speed_point=speed_point,
        reported_correction=_number(values, _PUMP_LARGE_CORRECTION, optional=True),
        reported_hydraulic=_number(values, _PUMP_ANNEX_HYDRAULIC_EFF, optional=True),
        geared=variant != "离心式" and _get_choice(values, _PUMP_LARGE_DRIVE) == "减速机非同轴",
        has_vfd=_flag(values, _PUMP_LARGE_VFD), has_thrust_bearing=_flag(values, _PUMP_THRUST_BEARING),
        has_cooling_loop=_flag(values, _PUMP_LARGE_COOLING),
    )


def _submersible(values, *, number):
    variant = _get_choice(values, _pump_variant(number))
    if variant == _UNKNOWN:
        return _unavailable("请依据型号和适用的产品标准确认结构型式。", ("第4章",))
    source = _tables("submersible")[str(number)]
    column = source["branches"].index(variant)
    power = _number(values, _PUMP_POWER)
    matches = [
        (grade, deltas[column], row_no)
        for row_no, (grade, interval, deltas) in enumerate(source["rows"], 6)
        if _in_interval(power, interval)
    ]
    refs = (_PUMP_REFERENCES[number], f"第2章、第7章；{_PUMP_TEST_METHOD}")
    if not matches:
        return _unavailable("所选类型和额定功率未命中本产品族的表格区间。", refs)
    refs += (f"表{number}，列{chr(ord('F') + column)}，第{', '.join(str(row) for _, _, row in matches)}行",)
    supplied_version = values.get(_PUMP_BASIS_VERSION[0], "").strip()
    if supplied_version:
        expected_versions = "、".join(_PUMP_BASIS_VERSIONS[number])
        supplied = _pump_basis_tokens(supplied_version)
        refs += (f"用户资料引用版次：{supplied_version}",)
        if not supplied or not supplied <= _pump_basis_tokens(expected_versions):
            return _unavailable(f"规定效率资料引用版次与本方法所用的{expected_versions}不一致，请按适用版次确认规定效率。", refs)
    basis_source = None
    extra_sources = ()
    basis_note = ""
    if number == 4:
        motor_basis = well_motor_guarantee(
            values.get(_WELL_MOTOR_MODEL[0], "").strip(), variant, power,
            _number(values, _PUMP_SYNCHRONOUS_SPEED, optional=True),
            _number(values, _PUMP_SUPPLY_VOLTAGE, optional=True), _number(values, _PUMP_SUPPLY_FREQUENCY, optional=True),
            values.get(_PUMP_SEWAGE_MOTOR_KIND[0]), _number(values, _PUMP_MOTOR, optional=True),
        )
        refs += motor_basis.sources
        motor = motor_basis.value
        if motor_basis.pack_sha256:
            extra_sources = ((WELL_MOTOR_GUARANTEES, motor_basis.pack_sha256),)
        if motor is None:
            return _pump_basis_result(_unavailable(motor_basis.reason, refs), None, extra_sources=extra_sources)
        well_basis = resolve_well_pump_efficiency(
            model=values.get(_PUMP_MODEL[0], "").strip(),
            flow=_number(values, _PUMP_FLOW, optional=True),
            head=_number(values, _PUMP_HEAD, optional=True),
            power=power,
            speed=_number(values, _PUMP_RATED_SPEED, optional=True),
            reported=_number(values, _PUMP_WELL, optional=True),
        )
        refs += well_basis.sources
        if well_basis.pack_sha256:
            basis_source = (WELL_GUARANTEE_POINTS, well_basis.pack_sha256)
        if well_basis.bounds is not None:
            refs += ("5.4.4 式(2)", "EQP-STD-GB32030-001")
            drop = Fraction(decision("D02")["grade3_efficiency_relative_drop"])
            low, high = (_small_pump_limits(motor * bound / 100, drop, matches) for bound in well_basis.bounds)
            result = _pump_graph_assessment(values, number, power, _number(values, _PUMP_EFF), low, high, refs)
            return _pump_basis_result(_with_decisions(result, "D02"), basis_source,
                                      extra_sources=(*extra_sources, (WELL_CURVES, well_basis.curve_sha256)))
        if well_basis.value is None:
            return _pump_basis_result(_unavailable(well_basis.reason, refs), basis_source, extra_sources=extra_sources)
        base = motor * well_basis.value / 100
        basis_note = well_basis.reason
        delta = base * Fraction(decision("D02")["grade3_efficiency_relative_drop"])
    elif number == 6:
        reported_base = _number(values, _PUMP_BASE, optional=True)
        annex_hydraulic = _number(values, _PUMP_ANNEX_HYDRAULIC_EFF, optional=True) if reported_base is None else None
        mixed_basis = resolve_mixed_basis(
            variant=variant,
            power=power,
            model=values.get(_PUMP_MODEL[0], "").strip(),
            flow=_number(values, _PUMP_FLOW, optional=True),
            head=_number(values, _PUMP_HEAD, optional=True),
            angle=_number(values, _PUMP_MIXED_ANGLE, optional=True) if variant == "导叶式" else None,
            reported=reported_base,
            annex_hydraulic=annex_hydraulic,
            motor_guarantee=_number(values, _PUMP_MOTOR, optional=True) if reported_base is None else None,
            synchronous_speed=_number(values, _PUMP_SYNCHRONOUS_SPEED, optional=True) if reported_base is None else None,
            frequency=_number(values, _PUMP_SUPPLY_FREQUENCY, optional=True),
            voltage=_number(values, _PUMP_SUPPLY_VOLTAGE, optional=True),
        )
        refs += mixed_basis.sources
        extra_sources = mixed_basis.resource_hashes
        if mixed_basis.pack_sha256:
            basis_source = (MIXED_GUARANTEE_POINTS, mixed_basis.pack_sha256)
        if mixed_basis.bounds is not None:
            refs += (f"5.5.3；{_PUMP_TEST_METHOD} 表7二级效率系数", "EQP-STD-GB32030-001")
            drop = Fraction(decision("D02")["grade3_efficiency_relative_drop"])
            low, high = (_small_pump_limits(bound, drop, matches) for bound in mixed_basis.bounds)
            result = _pump_graph_assessment(values, number, power, _number(values, _PUMP_EFF), low, high, refs)
            return _pump_basis_result(_with_decisions(result, "D02"), basis_source, extra_sources=extra_sources)
        if mixed_basis.value is None:
            return _pump_basis_result(_unavailable(mixed_basis.reason, refs), basis_source, extra_sources=extra_sources)
        base = mixed_basis.value
        basis_note = mixed_basis.reason
        delta = base * Fraction(decision("D02")["grade3_efficiency_relative_drop"])
    elif number == 1:
        base, basis_reason, refs, extra_sources = _small_pump_basis(values, refs)
        if base is None:
            return _pump_basis_result(_unavailable(basis_reason, refs), basis_source, extra_sources=extra_sources)
        relative_drop, motor_point, motor_conflict = _small_pump_allowance(values)
        if motor_point is not None:
            refs = tuple(dict.fromkeys((*refs, *motor_point.references)))
            if motor_point.pack_sha256:
                basis_source = (SMALL_GUARANTEE_POINTS, motor_point.pack_sha256)
        if motor_conflict:
            return _pump_basis_result(_unavailable(motor_conflict, refs), basis_source, extra_sources=extra_sources)
        if isinstance(base, tuple):
            low_limits, high_limits = (_small_pump_limits(bound, relative_drop, matches) for bound in base)
            outcome = _pump_graph_assessment(values, number, power, _number(values, _PUMP_EFF),
                                             low_limits, high_limits, refs)
            return _pump_basis_result(outcome, basis_source, extra_sources=extra_sources)
        delta = None if relative_drop is None else base * relative_drop
    elif number == 2 and values.get(_PUMP_BASIS_SOURCE[0]) == _PUMP_LARGE_ANNEX_BASIS:
        annex_basis = _large_annex_basis(values, variant, power)
        refs += annex_basis.sources
        extra_sources = annex_basis.resource_hashes
        if annex_basis.bounds is not None:
            low_limits, high_limits = (_small_pump_limits(bound, _PUMP_GRADE3_RELATIVE_DROP, matches)
                                       for bound in annex_basis.bounds)
            outcome = _pump_graph_assessment(values, number, power, _number(values, _PUMP_EFF),
                                             low_limits, high_limits, refs)
            return _pump_basis_result(outcome, None, extra_sources=extra_sources)
        base = annex_basis.value
        if base is None:
            return _pump_basis_result(_unavailable(annex_basis.reason, refs), None, extra_sources=extra_sources)
        delta = base * _PUMP_GRADE3_RELATIVE_DROP
    else:
        mode = values.get(_PUMP_BASIS_SOURCE[0], "").strip()
        if mode:
            mode = _get_choice(values, _PUMP_SEWAGE_BASIS_SOURCE if number == 3 else _PUMP_BASIS_SOURCE)
        if mode in (_PUMP_SEWAGE_ANNEX_BASIS, _PUMP_SEWAGE_ANNEX_MOTOR_BASIS):
            base, reason, refs, basis_source = _sewage_annex_basis(
                values, variant, power, mode == _PUMP_SEWAGE_ANNEX_MOTOR_BASIS, refs,
            )
            if base is None:
                return _pump_basis_result(_unavailable(reason, refs), basis_source)
        elif mode in (_PUMP_TABLE_BASIS, _PUMP_SEWAGE_SPEED_BASIS):
            if number == 2 and not values.get(_PUMP_SPECIFIC_SPEED[0], "").strip():
                base = _number(values, _PUMP_BASE, optional=True)
                if base is None:
                    return _unavailable("请提供本设备按 JB/T 11916—2025 确定的规定机组效率资料。", refs)
            else:
                base, reason, refs, basis_source = _product_table_basis(
                    values, number, variant, power, refs, speed_changed=mode == _PUMP_SEWAGE_SPEED_BASIS,
                )
                if base is None:
                    return _pump_basis_result(_unavailable(reason, refs), basis_source)
            if basis_source is None:
                refs += ("用户资料的规定机组效率",)
        else:
            base = _number(values, _PUMP_BASE)
            refs += ("用户资料的规定机组效率",)
        delta = base * _PUMP_GRADE3_RELATIVE_DROP
    limits = [
        None if value is None else (
            base + Fraction(value) if grade < 3 else None if delta is None else base - delta
        )
        for grade, value, _ in matches
    ]
    metric = _number(values, _PUMP_EFF)
    if number in (2, 3):
        outcome = _submersible_grade_with_head(values, number, variant, metric, limits, refs)
        return _pump_basis_result(outcome, basis_source, extra_sources=extra_sources)
    if number == 4:
        refs += ("5.4.4 式(2)", "EQP-STD-GB32030-001")
    elif number == 6:
        refs += (f"5.5.3；{_PUMP_TEST_METHOD} 表7二级效率系数", "EQP-STD-GB32030-001")
    if number in (4, 6) and limits[2] is not None and any(
        limit is not None and limit < limits[2] for limit in limits[:2]
    ):
        outcome = _with_decisions(_unavailable("三级限值高于较高等级限值，请核对基准效率和适用表行。", refs, limits),
                                  "D02", outcome="UNDETERMINED")
        return _pump_basis_result(outcome, basis_source, basis_note, extra_sources=extra_sources)
    outcome = _submersible_grade_with_acceptance(values, number, power, metric, limits, refs)
    if number in (4, 6):
        undefined = limits[2] is None and outcome.get("status") == "INSUFFICIENT_DATA"
        outcome = _with_decisions(outcome, "D02", outcome="UNDETERMINED" if undefined else None)
    return _pump_basis_result(outcome, basis_source, basis_note, extra_sources=extra_sources)


def _visible_pump_fields(values, keys, number):
    hidden = set(_PUMP_LEGACY_REPORT_FIELDS)
    variant = values.get("pump_variant")
    if number == 1:
        hidden.add(_PUMP_SPECIFIC_SPEED[0])
        model = lookup_small_pump_annex_model(values)
        if model is None or values.get(_PUMP_BASE[0], "").strip():
            hidden.update({_PUMP_SMALL_SUCTION[0], _PUMP_SMALL_HALF_OPEN[0]})
        elif model.hydraulic_type != 2:
            hidden.add(_PUMP_SMALL_HALF_OPEN[0])
    if number == 6:
        if variant != "导叶式":
            hidden.add(_PUMP_MIXED_ANGLE[0])
        if values.get(_PUMP_BASE[0], "").strip():
            hidden.update((_PUMP_MOTOR[0], _PUMP_ANNEX_HYDRAULIC_EFF[0], _PUMP_SYNCHRONOUS_SPEED[0]))
    if number == 2:
        annex_mode = values.get(_PUMP_BASIS_SOURCE[0]) == _PUMP_LARGE_ANNEX_BASIS
        hidden.add(_PUMP_SPECIFIC_SPEED[0])
        if annex_mode:
            hidden.add(_PUMP_BASE[0])
            if variant != "离心式":
                hidden.add(_PUMP_LARGE_CONSTRUCTION[0])
            else:
                hidden.add(_PUMP_LARGE_DRIVE[0])
            if variant != "轴流式":
                hidden.add(_PUMP_LARGE_AXIAL_MOUNT[0])
        else:
            hidden.update(_PUMP_LARGE_LEGACY_TABLE_FIELDS - {_PUMP_BASIS_SOURCE[0]})
            hidden.update(field[0] for field in (*_PUMP_LARGE_ANNEX_FIELDS, _PUMP_MOTOR))
        if variant != "轴流式" and not annex_mode:
            hidden.add(_PUMP_FLOW[0])
    elif number == 3:
        mode = values.get(_PUMP_BASIS_SOURCE[0])
        annex_mode = mode in (_PUMP_SEWAGE_ANNEX_BASIS, _PUMP_SEWAGE_ANNEX_MOTOR_BASIS)
        if mode == _PUMP_SEWAGE_ANNEX_MOTOR_BASIS:
            try:
                voltage = _number(values, _PUMP_SUPPLY_VOLTAGE, optional=True)
            except InvalidInput:
                voltage = None
            if voltage != 220:
                hidden.add(_PUMP_SEWAGE_MOTOR_KIND[0])
        else:
            hidden.update((_PUMP_SEWAGE_MOTOR_KIND[0], _PUMP_LARGE_MOTOR_FILL[0]))
        if mode != _PUMP_SEWAGE_ANNEX_BASIS:
            hidden.add(_PUMP_MOTOR[0])
        if not annex_mode:
            hidden.add(_PUMP_ANNEX_HYDRAULIC_EFF[0])
        if annex_mode or mode in (_PUMP_TABLE_BASIS, _PUMP_SEWAGE_SPEED_BASIS):
            hidden.add(_PUMP_BASE[0])
            if variant not in ("轴流式", "混流式"):
                hidden.add(_PUMP_SEWAGE_ANGLE[0])
            if mode == _PUMP_SEWAGE_ANNEX_BASIS:
                hidden.add(_PUMP_SYNCHRONOUS_SPEED[0])
        else:
            hidden.update(field[0] for field in (*_PUMP_COMMON_POINT_FIELDS, *_PUMP_POINT_FIELDS[number]))
    if number == 4:
        if not values.get(_WELL_MOTOR_MODEL[0], "").strip():
            hidden.update(field[0] for field in (_PUMP_SYNCHRONOUS_SPEED, _PUMP_SUPPLY_VOLTAGE, _PUMP_SUPPLY_FREQUENCY))
        if variant != "单相" or not values.get(_WELL_MOTOR_MODEL[0], "").strip():
            hidden.add(_PUMP_SEWAGE_MOTOR_KIND[0])
    if number == 2 and variant == "轴流式":
        hidden.discard(_PUMP_FLOW[0])
    else:
        hidden.add(AXIAL_FLOW_AT_SPECIFIED_HEAD[0])
    return tuple(key for key in keys if key not in hidden)


def _profile(standard, label, fields, evaluator):
    return {"standard": standard, "label": label, "fields": fields,
            "evaluate": partial(_evaluate, evaluator, standard), "validate_number": _validate_number}


def _fan_axial_visible_fields(values):
    hidden = set()
    if values.get("variable_pitch") == "是" and all(values.get(key) == "否" for key in ("inlet_box", "diffuser")):
        hidden.add(_FAN_REVERSIBLE[0])
        hidden.update(field[0] for field in _FAN_AXIAL_ROW_FIELDS)
    elif values.get("diffuser") == "是":
        hidden.update(field[0] for field in _FAN_AXIAL_ROW_FIELDS)
    elif values.get(_FAN_HUB[0], "").strip() and not any(
        values.get(field[0], "").strip() for field in _FAN_AXIAL_BASIC
    ):
        hidden.update(field[0] for field in _FAN_AXIAL_BASIC)
    return values.keys() - hidden


def _fan_centrifugal_visible_fields(values):
    active = values.keys() - {_FAN_PSI[0], _FAN_NS[0]}
    if values.get(_FAN_COMPRESSIBILITY[0], "").strip():
        active.difference_update(field[0] for field in (_FAN_KAPPA, _FAN_ROTOR_KW))
    if values.get(_FAN_STAGNATION_DENSITY[0], "").strip():
        active.difference_update((_FAN_TEMPERATURE[0], _FAN_GAS_R[0]))
        if values.get(_FAN_COMPRESSIBILITY[0], "").strip():
            active.discard(_FAN_ABSOLUTE[0])
    needs_impeller_power = not values.get(_FAN_COMPRESSIBILITY[0], "").strip() and _FAN_UNIT_EFF[0] not in values
    has_metric = any(values.get(f[0], "").strip() for f in (_FAN_EFF, _FAN_UNIT_EFF))
    if has_metric and not needs_impeller_power and not values.get(_FAN_PEAK_POWER[0], "").strip():
        active.discard(_FAN_PEAK_POWER[0])
    pressure_pair = (_FAN_INLET_PRESSURE[0], _FAN_OUTLET_PRESSURE[0])
    if values.get(_FAN_PRESSURE[0], "").strip() and not any(values.get(key, "").strip() for key in pressure_pair):
        active.difference_update(pressure_pair)
    return active


def _fan_centrifugal_validation_fields(values, *, external=False):
    if _fan_uses_legacy_values(values, (_FAN_PSI, _FAN_NS), _FAN_CENTRIFUGAL_BASIC + _FAN_TRIAL_FIELDS):
        return values.keys() - {_FAN_SUCTION[0]} if external else values.keys()
    return _fan_centrifugal_visible_fields(values)


def _validate_pump_fields(values, keys, number):
    active = set(_visible_pump_fields(values, keys, number))
    active.update(_PUMP_LEGACY_REPORT_FIELDS.intersection(keys))
    if number == 1 and values.get(_PUMP_SPECIFIC_SPEED[0]) and not values.get(_PUMP_BASE[0]):
        if lookup_small_pump_annex_model(values) is not None:
            active.add(_PUMP_SPECIFIC_SPEED[0])
    if number == 2 and values.get(_PUMP_BASIS_SOURCE[0]) == _PUMP_TABLE_BASIS:
        active.add(_PUMP_BASIS_SOURCE[0])
        if values.get(_PUMP_SPECIFIC_SPEED[0]) and values["pump_variant"] in ("", "离心式") and (
            values["pump_large_motor_kind"] != "其他"
        ):
            active.update(_PUMP_LARGE_LEGACY_TABLE_FIELDS)
            active.add(_PUMP_FLOW[0])
            active.discard(_PUMP_BASE[0])
    return active


PROFILES = {
    "centrifugal_fan": _profile("GB 19761-2020", "离心通风机（表1、2）", (
        _FAN_CENTRIFUGAL_USE, _FAN_SUCTION, _FAN_BOX, _FAN_WHEEL, _FAN_NOMINAL_WHEEL, _FAN_PSI, _FAN_NS,
        *_FAN_CENTRIFUGAL_BASIC, _FAN_EFF, _FAN_PEAK_POWER, _FAN_ABSOLUTE, _FAN_TEMPERATURE, _FAN_GAS_R, _FAN_KAPPA,
    ), _fan_centrifugal),
    "centrifugal_fan_external_rotor": _profile("GB 19761-2020", "外转子直联前向多翼离心通风机", (
        _FAN_EXTERNAL, _FAN_SUCTION, _FAN_WHEEL, _FAN_NOMINAL_WHEEL, _FAN_PSI, _FAN_NS,
        *_FAN_CENTRIFUGAL_BASIC, _FAN_UNIT_EFF, _FAN_PEAK_POWER, _FAN_ABSOLUTE, _FAN_TEMPERATURE, _FAN_GAS_R, _FAN_KAPPA, _FAN_ROTOR_KW,
    ), partial(_fan_centrifugal, external=True)),
    "axial_fan": _profile("GB 19761-2020", "轴流通风机", (
        _FAN_AXIAL_USE, _FAN_BOX, _FAN_DIFFUSER, _FAN_VARIABLE, _FAN_REVERSIBLE, *_FAN_AXIAL_ROW_FIELDS, _FAN_EFF,
    ), _fan_axial),
}
for _fan_key in ("centrifugal_fan", "centrifugal_fan_external_rotor"):
    _fan_power = _FAN_MOTOR_POWER if _fan_key.endswith("external_rotor") else _FAN_IMPELLER_POWER
    PROFILES[_fan_key].update(
        validation_fields=partial(_fan_centrifugal_validation_fields, external=_fan_key.endswith("external_rotor")),
        visible_fields=_fan_centrifugal_visible_fields,
        field_labels=lambda _, power=_fan_power: {power[0]: f"{power[1]}（{power[2]}）"},
        legacy_workbook_fields=(_FAN_PSI[0], _FAN_NS[0]),
        new_workbook_fields=tuple(field[0] for field in (_FAN_NOMINAL_WHEEL, *_FAN_CENTRIFUGAL_BASIC, _FAN_PEAK_POWER, _FAN_ABSOLUTE, _FAN_TEMPERATURE, _FAN_GAS_R, _FAN_KAPPA, _FAN_ROTOR_KW)),
    )
PROFILES["axial_fan"].update(
    validation_fields=_fan_axial_visible_fields,
    visible_fields=_fan_axial_visible_fields,
    new_workbook_fields=tuple(field[0] for field in (_FAN_NOMINAL_WHEEL, *_FAN_AXIAL_BASIC)),
)

for _number_blower, _key, _label in (
    (1, "blower_mechanical", "机械支撑离心鼓风机"),
    (2, "blower_axial", "轴流鼓风机"),
    (3, "blower_suspended", "悬浮支撑离心鼓风机"),
    (4, "blower_roots_positive", "单级正压罗茨鼓风机"),
    (5, "blower_roots_negative", "单级负压罗茨鼓风机"),
    (6, "blower_screw", "螺杆鼓风机"),
):
    if _number_blower <= 3:
        _fields = (_BLOWER_FLOW, _BLOWER_PRESSURE, _BLOWER_RATIO, *_BLOWER_ABSOLUTE_PRESSURES,
                   _BLOWER_EFF if _number_blower == 3 else _BLOWER_POLYTROPIC)
    else:
        _fields = (_BLOWER_STANDARD_FLOW, _BLOWER_RISE, _BLOWER_ENERGY)
        if _number_blower in (4, 5):
            _fields += (_BLOWER_TEMPERATURE,)
    _extra = _blower_basis(_number_blower)
    if _number_blower == 3:
        _extra += (_BLOWER_OUTLET_FLOW, _BLOWER_OUTLET_DENSITY)
    _fields += _extra
    PROFILES[_key] = _profile("GB 28381-2026", _label, (_BLOWER_SCOPE, *_fields), partial(_blower, number=_number_blower))
    if _number_blower <= 3:
        _extra = _BLOWER_ABSOLUTE_PRESSURES + _extra
    PROFILES[_key]["visible_fields"] = partial(_blower_visible_fields, number=_number_blower)
    PROFILES[_key]["new_workbook_fields"] = tuple(field[0] for field in _extra)

for _number_pump, _key, _label in (
    (1, "submersible_small", "小型潜水电泵"),
    (2, "submersible_large", "大中型潜水电泵"),
    (3, "submersible_sewage", "污水污物潜水电泵"),
    (4, "submersible_well", "井用潜水电泵"),
    (6, "submersible_mixed", "混流潜水电泵"),
):
    _fields = (_PUMP_MOTOR, _PUMP_WELL) if _number_pump == 4 else (_PUMP_BASE,)
    if _number_pump in (2, 3):
        _fields += (_PUMP_HEAD, _PUMP_HEAD_AT_RATED,
                    _PUMP_SEWAGE_BASIS_SOURCE if _number_pump == 3 else _PUMP_LARGE_BASIS_SOURCE,
                    *_PUMP_COMMON_POINT_FIELDS, *_PUMP_POINT_FIELDS[_number_pump])
        if _number_pump == 2:
            _fields += (AXIAL_FLOW_AT_SPECIFIED_HEAD, _PUMP_MOTOR, *_PUMP_LARGE_ANNEX_FIELDS)
        else:
            _fields += (_PUMP_MOTOR, _PUMP_ANNEX_HYDRAULIC_EFF, _PUMP_LARGE_MOTOR_FILL, _PUMP_SEWAGE_MOTOR_KIND)
    else:
        if _number_pump in (1, 4, 6):
            _fields += (_PUMP_MODEL, _PUMP_FLOW, _PUMP_HEAD)
        if _number_pump == 1:
            _fields += (_PUMP_SMALL_MOTOR_BASIS, _PUMP_MOTOR, _PUMP_THRUST_BEARING,
                        _PUMP_SPECIFIC_SPEED, _PUMP_SMALL_HALF_OPEN, _PUMP_SMALL_SUCTION)
        if _number_pump == 6:
            _fields += (_PUMP_MIXED_ANGLE, _PUMP_MOTOR, _PUMP_ANNEX_HYDRAULIC_EFF,
                        _PUMP_SYNCHRONOUS_SPEED, _PUMP_SUPPLY_VOLTAGE, _PUMP_SUPPLY_FREQUENCY)
        if _number_pump == 4:
            _fields += (_PUMP_RATED_SPEED, _WELL_MOTOR_MODEL, _PUMP_SYNCHRONOUS_SPEED, _PUMP_SUPPLY_VOLTAGE,
                        _PUMP_SUPPLY_FREQUENCY, _PUMP_SEWAGE_MOTOR_KIND)
        _fields += _pump_report_fields(_number_pump)
    PROFILES[_key] = _profile("GB 32030-2022", _label, (
        _pump_variant(_number_pump), _PUMP_POWER, _PUMP_EFF, *_fields, _PUMP_BASIS_VERSION,
    ), partial(_submersible, number=_number_pump))
    _visible_keys = tuple(key for key, *_ in PROFILES[_key]["fields"])
    PROFILES[_key]["visible_fields"] = partial(_visible_pump_fields, keys=_visible_keys, number=_number_pump)
    PROFILES[_key]["validation_fields"] = partial(_validate_pump_fields, keys=_visible_keys, number=_number_pump)
    _retired = {
        1: {_PUMP_SPECIFIC_SPEED[0]},
        2: {_PUMP_SPECIFIC_SPEED[0]},
    }.get(_number_pump, ())
    PROFILES[_key]["legacy_workbook_fields"] = tuple(key for key in _visible_keys if key in _retired)
    if _number_pump == 1:
        PROFILES[_key]["new_workbook_fields"] = (_PUMP_SMALL_SUCTION[0],)
    elif _number_pump == 2:
        PROFILES[_key]["new_workbook_fields"] = tuple(field[0] for field in _PUMP_LARGE_ANNEX_FIELDS)
        PROFILES[_key]["accepted_aliases"] = {_PUMP_BASIS_SOURCE[0]: (_PUMP_TABLE_BASIS,)}
    elif _number_pump == 4:
        PROFILES[_key]["new_workbook_fields"] = (_WELL_MOTOR_MODEL[0],)
    elif _number_pump in (3, 6):
        PROFILES[_key]["new_workbook_fields"] = (_PUMP_ANNEX_HYDRAULIC_EFF[0],)
