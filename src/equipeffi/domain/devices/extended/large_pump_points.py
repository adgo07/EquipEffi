"""JB/T 11916—2025 大中型潜水电泵附录 A 的规定机组效率。"""

from bisect import bisect_right
from dataclasses import dataclass
from decimal import Context, Decimal, localcontext
from fractions import Fraction
from functools import lru_cache

from .reference_data import load_standard_data


RESOURCE = "jbt11916_2025_centrifugal_basis.json"
AXIAL_MIXED_RESOURCE = "jbt11916_2025_axial_mixed_annex.json"
ANNEX_CURVE_RESOURCE = "jbt11916_2025_annex_curves.json"
MOTOR_GUARANTEE_RESOURCE = "jbt11916_2025_motor_guarantees.json"
_STANDARD = "JB/T 11916-2025"
_SCOPE = f"{_STANDARD} §4.3.2、§5.3.1、A.3.1"
_CONSTRUCTIONS = {"蜗壳式": 0, "导叶式": 1}
_MOTOR_DEDUCTION = {"干式": 0, "充油式": 5, "充水式": 6}
MOTOR_TYPES = ("低压三相异步", "高压三相异步", "变频驱动永磁同步", "其他")


@dataclass(frozen=True)
class LargePumpBasis:
    value: Fraction | None
    reason: str = ""
    sources: tuple[str, ...] = ()
    pack_sha256: str = ""
    resource_hashes: tuple[tuple[str, str], ...] = ()
    bounds: tuple[Fraction, Fraction] | None = None


@lru_cache(maxsize=1)
def _tables():
    data, digest = load_standard_data(RESOURCE)
    motor = data["motor_table"]
    speeds = tuple(map(Fraction, motor["synchronous_rpm"]))
    motor_efficiencies = {
        (Fraction(power), speed): Fraction(value) if value is not None else None
        for power, values in motor["efficiency_percent"].items()
        for speed, value in zip(speeds, values, strict=True)
    }
    pump_efficiencies = {Fraction(flow): (Fraction(volute), Fraction(guide))
                         for flow, volute, guide in data["flow_table"]["rows"]}
    corrections = {Fraction(speed): Fraction(delta)
                   for speed, delta in data["specific_speed_table"]["rows"]}
    return motor_efficiencies, pump_efficiencies, corrections, digest


def derive_centrifugal_basis(*, construction, flow, power, speed, specific_speed,
                              voltage, motor_fill, has_vfd, has_thrust_bearing, has_cooling_loop):
    """Exact table points for 380/660 V, 50 Hz, three-phase induction motors."""
    if (construction not in _CONSTRUCTIONS or voltage not in (380, 660)
            or motor_fill not in _MOTOR_DEDUCTION):
        return LargePumpBasis(None, "自动查表适用380 V或660 V低压三相异步电机的离心蜗壳式或导叶式，"
                              "且须确认电机充液方式。", (_SCOPE,))
    if None in (has_vfd, has_thrust_bearing, has_cooling_loop):
        return LargePumpBasis(None, "请提供变频、带推力盘的滑动轴承和冷却回路情况。", (_SCOPE,))
    if has_thrust_bearing and has_cooling_loop:
        return LargePumpBasis(None, "推力轴承与冷却回路同时存在，请提供已核实的规定机组效率。", (_SCOPE,))
    motor_table, pump_table, corrections, digest = _tables()
    motor = motor_table.get((power, speed))
    pump = pump_table.get(flow)
    delta = corrections.get(specific_speed)
    sources = (_SCOPE,
               f"{_STANDARD} 表1，PDF 7，额定功率{power} kW，同步转速{speed} r/min",
               f"{_STANDARD} 表A.1，PDF 21，{construction}，规定流量{flow} m³/h",
               f"{_STANDARD} 表A.4，PDF 23，离心泵比转速{specific_speed}")
    if motor is None or pump is None or delta is None:
        return LargePumpBasis(None, "未取得三个适用表点的数值，请提供经核实的规定机组效率。", sources, digest)
    motor -= _MOTOR_DEDUCTION[motor_fill]
    controller = Fraction("0.95") if has_vfd else Fraction(1)
    basis = motor * (pump[_CONSTRUCTIONS[construction]] - delta) * controller / 100 - 1
    if has_thrust_bearing:
        basis -= 2
    elif has_cooling_loop:
        basis -= 3
    return LargePumpBasis(basis, sources=sources, pack_sha256=digest)


def _matches_motor_table_label(value, label):
    if label.startswith(">"):
        return value > Fraction(label[1:])
    if "-" in label:
        first, second = sorted(map(Fraction, label.split("-")))
        return first <= value <= second
    return value == Fraction(label)


def _motor_guarantee_table(kind, voltage):
    if kind == MOTOR_TYPES[0] and voltage in (380, 660):
        return "1"
    if kind in MOTOR_TYPES[1:3] and voltage in (3000, 6000):
        return "2" if kind == MOTOR_TYPES[1] else "5"
    if kind in MOTOR_TYPES[1:3] and voltage == 10000:
        return "3" if kind == MOTOR_TYPES[1] else "6"
    if kind == MOTOR_TYPES[2] and voltage in (380, 660):
        return "4"
    return None


@dataclass(frozen=True)
class LargePumpMotor:
    kind: str
    voltage: Fraction
    frequency: Fraction
    synchronous_speed: Fraction
    fill: str


@dataclass(frozen=True)
class SpecificSpeedPoint:
    inlet_flow: Fraction
    stage_head: Fraction
    shaft_speed: Fraction

    @property
    def fourth_power(self):
        return (Fraction("3.65") * self.shaft_speed) ** 4 * (self.inlet_flow / 3600) ** 2 / self.stage_head ** 3


@lru_cache(maxsize=1)
def _annex_curves():
    data, digest = load_standard_data(ANNEX_CURVE_RESOURCE)
    return {name: (figure["pdf_page"], tuple(map(Fraction, figure["flow_edges_m3_h"])),
                   figure["efficiency_bounds_percent"]) for name, figure in data["figures"].items()}, digest


def _curve_reading(name, column, flow):
    figures, digest = _annex_curves()
    page, edges, bands = figures[name]
    index = bisect_right(edges, flow) - 1
    band = bands[index][column] if 0 <= index < len(bands) else None
    reference = f"{_STANDARD} 图{name}，PDF {page}，{'AB'[column]} 曲线"
    if band is None:
        return None, reference, digest
    return tuple(map(Fraction, band)), f"{reference}，泵效率判别区间 {band[0]}～{band[1]}%", digest


def _lookup_motor(motor, power, standard_data, standard_digest):
    table_no = _motor_guarantee_table(motor.kind, motor.voltage)
    if table_no is None or motor.frequency != 50:
        return LargePumpBasis(None, "未命中适用的50 Hz电机效率保证值表，请填写经核实的电机保证效率。")

    if table_no == "1":
        asset, digest, table = RESOURCE, standard_digest, standard_data["motor_table"]
    else:
        data, digest = load_standard_data(MOTOR_GUARANTEE_RESOURCE)
        asset, table = MOTOR_GUARANTEE_RESOURCE, data["tables"][table_no]
    hashes = ((asset, digest),)
    row_matches = [label for label in table["efficiency_percent"] if _matches_motor_table_label(power, label)]
    column_matches = [index for index, label in enumerate(table["synchronous_rpm"])
                      if _matches_motor_table_label(motor.synchronous_speed, label)]
    refs = (f"{_STANDARD} 表{table_no}，PDF {table['pdf_page']}，额定功率{power} kW，"
            f"电机同步转速{motor.synchronous_speed} r/min",)
    if len(row_matches) != 1 or len(column_matches) != 1:
        return LargePumpBasis(None, "额定功率或电机同步转速没有唯一表档，请填写经核实的电机保证效率。",
                              refs, resource_hashes=hashes)

    raw = table["efficiency_percent"][row_matches[0]][column_matches[0]]
    if raw is None:
        if (table_no, row_matches[0], table["synchronous_rpm"][column_matches[0]]) == ("5", "1120", "3000"):
            refs += ("EQP-STD-GB32030-008，表5原印1500，不作效率表值",)
        return LargePumpBasis(None, "电机保证效率表格缺少有效数值，请填写经核实的电机保证效率。",
                              refs, resource_hashes=hashes)
    deduction = _MOTOR_DEDUCTION[motor.fill]
    if deduction and table_no in {"4", "5", "6"}:
        deduction -= 1
    value = Fraction(raw) - deduction
    refs += (f"表列保证效率{raw}%，{motor.fill}修正{deduction}个百分点",)
    return LargePumpBasis(value, sources=refs, resource_hashes=hashes)


def derive_large_annex_basis(*, variant, construction, flow, power, motor, reported_motor,
                             speed_point, reported_correction, reported_hydraulic,
                             geared, has_vfd, has_thrust_bearing, has_cooling_loop):
    """Use source table cells, documented values, or conservative figure readings."""
    std_data, digest = load_standard_data(RESOURCE)
    hashes = {RESOURCE: digest}
    if variant == "离心式":
        table = std_data["flow_table"]
        correction_rows = std_data["specific_speed_table"]["rows"]
        column = _CONSTRUCTIONS[construction]
        equation, unit_loss = "A.3", Fraction(1)
        label = construction
    else:
        data, annex_digest = load_standard_data(AXIAL_MIXED_RESOURCE)
        hashes[AXIAL_MIXED_RESOURCE] = annex_digest
        axial = variant == "轴流式"
        annex = data["axial" if axial else "mixed"]
        table = {"table": annex["flow_table"], "pdf_page": annex["pdf_page"], "rows": annex["rows"]}
        correction_rows = annex["correction_rows"]
        column = int(construction == "下泵式") if axial else int(variant == "混流式（导叶）")
        label = construction if axial else variant
        equation, unit_loss = ("A.4", Fraction(2)) if axial else ("A.5", Fraction("1.5"))

    refs = [f"{_STANDARD} §4.3.2、§5.3.1，附录A式({equation})，表{table['table']} PDF {table['pdf_page']}，"
            f"{label}规定流量{flow} m³/h", f"{_STANDARD} 表A.4 PDF 23"]

    def result(value=None, reason="", *, bounds=None):
        return LargePumpBasis(value, reason, tuple(refs), resource_hashes=tuple(hashes.items()), bounds=bounds)

    if has_thrust_bearing and has_cooling_loop:
        return result(reason="推力轴承与冷却回路同时存在，请填写经核实的规定机组效率。")
    if variant == "混流式（蜗壳）" and flow == 3000:
        refs.append("EQP-STD-GB32030-005：表A.3为85%，图A.3约88%")
        return result(reason="大中型混流蜗壳式在3000 m³/h的表、图效率有差异，请填写经核实的规定机组效率。")

    row = next((row for row in table["rows"] if Fraction(row[0]) == flow), None)
    if row is not None and row[column + 1] is None:
        return result(reason="附录A表列为横杠，请填写经核实的规定机组效率。")
    if not Fraction(table["rows"][0][0]) <= flow <= Fraction(table["rows"][-1][0]):
        return result(reason="规定流量超出附录A图表范围，请填写经核实的规定机组效率。")
    hydraulic = Fraction(row[column + 1]) if row is not None else reported_hydraulic
    hydraulic_bounds = None
    if hydraulic is None:
        hydraulic_bounds, reference, curve_digest = _curve_reading(table["table"], column, flow)
        hashes[ANNEX_CURVE_RESOURCE] = curve_digest
        refs.append(reference)
        if hydraulic_bounds is None:
            return result(reason="规定流量未取得可辨识的图读区间，请填写经核实的图读泵效率。")
    else:
        if reported_hydraulic is not None and hydraulic != reported_hydraulic:
            return result(reason="资料泵效率与适用附录A表值不一致，请核对规定流量和水力结构。")
        refs.append(f"{'附录A表值' if row is not None else '资料确认的附录A曲线值'}：泵效率{hydraulic}%")

    correction = reported_correction
    if speed_point is not None:
        fourth_power = speed_point.fourth_power
        with localcontext(Context(prec=50)):
            displayed = (Decimal(fourth_power.numerator) / fourth_power.denominator).sqrt().sqrt()
        refs.append(f"GB/T 7021-2019 §3.23 式(2)，全叶轮最佳效率点的单叶轮入口流量{speed_point.inlet_flow} m³/h、"
                    f"单级扬程{speed_point.stage_head} m、泵轴转速{speed_point.shaft_speed} r/min，"
                    f"比转数约{displayed:.6f}，比转数四次方{fourth_power}")
        table_correction = next((Fraction(value) for speed, value in correction_rows if Fraction(speed) ** 4 == fourth_power), None)
        if table_correction is not None:
            if correction is not None and correction != table_correction:
                return result(reason="资料比转数修正量与附录A.4适用表值不一致，请核对水泵工况。")
            correction = table_correction
    if correction is None:
        return result(reason="未定位表A.4精确修正量，请填写资料中按附录A确定的修正量。")
    refs.append(f"表A.4同口径泵效率修正量{correction}个百分点")

    motor_efficiency = reported_motor
    if motor is not None:
        table_motor = _lookup_motor(motor, power, std_data, digest)
        refs.extend(table_motor.sources)
        hashes.update(table_motor.resource_hashes)
        if table_motor.value is None and motor_efficiency is None:
            return result(reason=table_motor.reason)
        if table_motor.value is not None:
            if motor_efficiency is not None and motor_efficiency != table_motor.value:
                return result(reason="电机保证效率与适用产品标准表值不一致，请核对电机资料。")
            motor_efficiency = table_motor.value
    if motor_efficiency is None:
        return result(reason="请填写经核实的电机保证效率，或补齐电机类别、电压、频率、同步转速和充液方式。")

    drive = Fraction("0.98") if geared else Fraction(1)
    controller = Fraction("0.95") if has_vfd else Fraction(1)
    structure_loss = 2 if has_thrust_bearing else 3 if has_cooling_loop else 0
    refs.append(f"电机保证效率{motor_efficiency}%，传动系数{drive}，变频系数{controller}，"
                f"机组附加修正{structure_loss}个百分点")
    coefficient = motor_efficiency * drive * controller / 100
    loss = unit_loss + structure_loss
    if hydraulic_bounds is not None:
        low, high = (coefficient * (bound - correction) - loss for bound in hydraulic_bounds)
        if 0 < low <= high <= 100:
            return result(bounds=(low, high))
    else:
        efficiency = coefficient * (hydraulic - correction) - loss
        if 0 < efficiency <= 100:
            return result(efficiency)
        return result(reason="按附录A未得到有效的规定机组效率，请核对泵效率和电机保证效率资料。")
    return result(reason="附录A图读区间不能确认有效的规定机组效率，请核对泵效率和电机保证效率资料。")
