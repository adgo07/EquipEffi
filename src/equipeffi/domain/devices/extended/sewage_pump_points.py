"""GB/T 24674—2021 污水污物潜水电泵规定机组效率。"""

from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache

from .reference_data import load_standard_data


RESOURCE = "gbt24674_2021_sewage_pump_points.json"
_STANDARD = "GB/T 24674-2021"
_SUPPLY = (220, 380, 660, 1140, 3000, 6000, 10000)
_IMPELLER = {"旋流式": (1, 0), "其他式": (1, 1), "轴流式": (2, 0), "混流式": (2, 0)}
_MOTOR_FILL_OFFSETS = {"干式": "0", "充油式": "5", "充水式": "3.5"}


@dataclass(frozen=True)
class SewagePumpBasis:
    value: Fraction | None
    reason: str = ""
    sources: tuple[str, ...] = ()
    pack_sha256: str = ""


@dataclass(frozen=True)
class _ProductPoint:
    page: int
    serial: int
    flow: Fraction
    head: Fraction
    power: Fraction
    speeds: tuple[Fraction, ...]
    efficiencies: tuple[tuple[Fraction, ...] | None, ...]


@lru_cache(maxsize=1)
def _points():
    data, digest = load_standard_data(RESOURCE)
    points = {
        int(group): tuple(
            _ProductPoint(page, serial, Fraction(flow), Fraction(head), Fraction(power), tuple(map(Fraction, speeds)),
                          tuple(None if cell is None else tuple(map(Fraction, cell)) for cell in columns))
            for page, serial, _outlet, flow, head, power, speeds, *columns in rows
        )
        for group, rows in data["tables"].items()
    }
    return points, digest


def lookup_sewage_basis(*, variant, flow, head, power, speed, voltage, stages, has_cutter, blade_angle,
                       speed_changed=False):
    """Read an identified requirement from Tables 1–2 without interpolating."""
    if variant not in _IMPELLER or voltage not in _SUPPLY or stages < 1:
        return SewagePumpBasis(None, "请按产品资料确认结构、级数以及适用的50 Hz额定电压。",
                               (f"{_STANDARD} §4.3.1",))
    table, column = _IMPELLER[variant]
    if has_cutter is None or (table == 2 and (blade_angle != 0 or has_cutter)):
        return SewagePumpBasis(None, "请确认切割机构和叶片安放角。变型产品请按供需资料填写规定机组效率。",
                               (f"{_STANDARD} §4.3.4、§4.3.5",))
    points, digest = _points()
    locations = ()
    if stages > 1:
        locations = (f"{_STANDARD} §4.3.2，多级按同流量和型式的单级电泵效率，扬程按设计规定",)
        if table != 1 or speed_changed:
            return SewagePumpBasis(None, "多级变更转速或表2结构请按设计、合同资料填写经核实的规定机组效率。",
                                   locations, digest)
        matches = tuple(point for point in points[table] if point.flow == flow)
    else:
        same_point = tuple(point for point in points[table] if (point.flow, point.head, point.power) == (flow, head, power))
        matches = tuple(point for point in same_point if speed in point.speeds)
        if speed_changed:
            locations = (f"{_STANDARD} §4.3.7，资料确认按同一表点变更同步转速为 {speed} r/min",)
            if len(same_point) != 1 or not same_point[0].speeds:
                return SewagePumpBasis(None, "不能唯一核实变更转速前的表点，请按设计或合同资料填写规定机组效率。",
                                       locations, digest)
            matches = same_point
            original_speed = "、".join(map(str, matches[0].speeds))
            locations += (f"原表同步转速 {original_speed} r/min",)
    if not matches:
        return SewagePumpBasis(None, "未命中规定点。表外单级设备可按核实的附录A效率资料计算，"
                               "或填写本设备规定机组效率。",
                               (*locations, f"{_STANDARD} 表{table}、§4.3.3"), digest)
    locations += tuple(f"{_STANDARD} 表{table}，PDF {point.page}，序{point.serial}，电泵效率列"
                       for point in matches)
    voltage_branch = int(voltage != 220) if table == 1 else int(voltage >= 3000)
    selected = {_voltage_efficiency(point.efficiencies[column], voltage_branch) for point in matches}
    if len(selected) != 1 or None in selected:
        return SewagePumpBasis(None, "对应电泵效率为横杠或同流量下存在不同参考值，请按产品资料核实规定机组效率。",
                               locations, digest)
    basis, = selected
    if has_cutter:
        basis -= 4
        locations += (f"{_STANDARD} §4.3.4，切割机构扣4个百分点",)
    return SewagePumpBasis(basis, sources=locations, pack_sha256=digest)


def _voltage_efficiency(cell, branch):
    if cell is None:
        return None
    return cell[branch] if len(cell) == 2 else cell[0]


@lru_cache(maxsize=1)
def _motor_points():
    data, digest = load_standard_data(RESOURCE)
    table = data["motor_table"]
    speed_columns = tuple(map(Fraction, table["synchronous_rpm"]))
    points = {
        Fraction(power): (page, power, tuple(None if cell is None else tuple(map(Fraction, cell)) for cell in cells))
        for page, power, *cells in table["rows"]
    }
    return speed_columns, points, digest


def derive_sewage_annex_basis(*, variant, flow, head, stages, has_cutter, blade_angle, pump_efficiency,
                             motor_efficiency, table_motor=False, power=None, speed=None, voltage=None,
                             motor_fill="干式", capacitor_motor=False):
    """Apply Annex A.1 to a pump curve value verified for the equipment's specified flow."""
    table, column = _IMPELLER[variant]
    curve = "A.2（PDF 26）" if variant == "旋流式" else "A.1（PDF 25）"
    sources = ("EQP-STD-GB32030-010", f"{_STANDARD} §4.3.3、附录A式(A.1)，图{curve}",
               f"产品资料中按附录A确定的规定流量 {flow} m³/h 对应泵效率")
    if stages != 1 or (table == 2 and (blade_angle != 0 or has_cutter)):
        return SewagePumpBasis(None, "多级或轴流、混流变型设备请按本设备设计或合同资料填写规定机组效率。",
                               sources)
    if voltage not in _SUPPLY:
        return SewagePumpBasis(None, "请核对额定电压，或按本设备资料填写经核实的规定机组效率。",
                               (*sources, f"{_STANDARD} §4.3.1"))
    product_points, product_digest = _points()
    voltage_branch = int(voltage != 220) if table == 1 else int(voltage >= 3000)
    listed = tuple(
        point for point in product_points[table]
        if (point.flow, point.head, point.power) == (flow, head, power)
        and _voltage_efficiency(point.efficiencies[column], voltage_branch) is not None
    )
    if listed:
        locations = tuple(f"{_STANDARD} 表{table}，PDF {point.page}，序{point.serial}，电泵效率列"
                          for point in listed)
        return SewagePumpBasis(None, "该流量、扬程和功率已有产品标准表值，请按产品标准表计算。"
                               "资料确认同一表点变更同步转速时，请选择对应变速方式。",
                               (*sources, f"{_STANDARD} §4.3.1、§4.3.7", *locations), product_digest)
    digest = ""
    if table_motor:
        speeds, points, digest = _motor_points()
        row = points.get(power)
        if voltage not in (220, 380, 660) or speed not in speeds or row is None:
            return SewagePumpBasis(None, "未确认表3适用的电压、功率或同步转速，请提供核实的电机效率保证值。",
                                   (*sources, f"{_STANDARD} 表3、附录A.2"), digest)
        page, power_label, cells = row
        cell = cells[speeds.index(speed)]
        phase = "单相" if voltage == 220 else "三相"
        sources += (f"{_STANDARD} 表3，PDF {page}，{power_label} kW、{speed} r/min，{phase}电机保证效率",)
        if cell is None or (voltage == 220 and len(cell) != 2) or power < Fraction("0.55"):
            return SewagePumpBasis(None, "表3该档无对应相制的确定效率值，请提供核实的电机效率保证值。",
                                   sources, digest)
        if (motor_fill not in _MOTOR_FILL_OFFSETS or
                (capacitor_motor and (voltage != 220 or motor_fill != "干式"))):
            return SewagePumpBasis(None, "请为该电机结构组合提供经适用修正的效率保证值。", sources, digest)
        offset = _MOTOR_FILL_OFFSETS[motor_fill]
        motor_efficiency = _voltage_efficiency(cell, int(voltage != 220)) - Fraction(offset)
        if motor_fill != "干式":
            sources += (f"{_STANDARD} 表3注4，{motor_fill}电机保证效率减{offset}个百分点",)
        if capacitor_motor:
            motor_efficiency += 5
            sources += (f"{_STANDARD} 表3注3、附录A.3，单相电容运转电机保证效率加5个百分点",)
    else:
        sources += ("产品资料中的电动机额定效率保证值，含适用结构修正并且未扣容差",)
        if motor_efficiency is None:
            return SewagePumpBasis(None, "请提供经核实的电动机效率保证值。", sources)
    basis = motor_efficiency * pump_efficiency / 100 - Fraction("1.5")
    if has_cutter:
        basis -= 4
        sources += (f"{_STANDARD} §4.3.4，切割机构扣4个百分点",)
    if basis <= 0:
        return SewagePumpBasis(None, "请核对附录A泵效率和电动机效率保证值。", sources, digest)
    return SewagePumpBasis(basis, sources=sources, pack_sha256=digest)
