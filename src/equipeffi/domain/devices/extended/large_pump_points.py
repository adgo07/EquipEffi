"""JB/T 11916—2025 离心潜水电泵在已核对表点的规定机组效率。"""

from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache

from .reference_data import load_standard_data


RESOURCE = "jbt11916_2025_centrifugal_basis.json"
_STANDARD = "JB/T 11916-2025"
_SCOPE = f"{_STANDARD} §4.3.2、§5.3.1、A.3.1"
_CONSTRUCTIONS = {"蜗壳式": 0, "导叶式": 1}
_MOTOR_DEDUCTION = {"干式": 0, "充油式": 5, "充水式": 6}


@dataclass(frozen=True)
class LargePumpBasis:
    value: Fraction | None
    reason: str = ""
    sources: tuple[str, ...] = ()
    pack_sha256: str = ""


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
