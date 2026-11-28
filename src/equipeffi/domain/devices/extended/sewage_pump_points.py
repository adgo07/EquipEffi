"""GB/T 24674—2021 表1、表2污水污物潜水电泵规定点机组效率。"""

from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache

from .reference_data import load_standard_data


RESOURCE = "gbt24674_2021_sewage_pump_points.json"
_STANDARD = "GB/T 24674-2021"
_SUPPLY = (220, 380, 660, 1140, 3000, 6000, 10000)
_IMPELLER = {"旋流式": (1, 0), "其他式": (1, 1), "轴流式": (2, 0), "混流式": (2, 0)}


@dataclass(frozen=True)
class SewagePumpBasis:
    value: Fraction | None
    reason: str = ""
    sources: tuple[str, ...] = ()
    pack_sha256: str = ""


@lru_cache(maxsize=1)
def _points():
    data, digest = load_standard_data(RESOURCE)
    points = {}
    for group, rows in data["tables"].items():
        for page, serial, _outlet, flow, head, power, speeds, *columns in rows:
            values = tuple(None if column is None else tuple(map(Fraction, column)) for column in columns)
            for speed in speeds:
                key = (int(group), *map(Fraction, (flow, head, power, speed)))
                points.setdefault(key, []).append((page, serial, values))
    return points, digest


def lookup_sewage_basis(*, variant, flow, head, power, speed, voltage, stages, has_cutter, blade_angle):
    """Read assembled motor-pump efficiency at an exact supported design point."""
    if variant not in _IMPELLER or voltage not in _SUPPLY or stages != 1:
        return SewagePumpBasis(None, "自动查表仅支持已确认结构及适用电压的单级50 Hz规定点。",
                               (f"{_STANDARD} §4.3.1、§4.3.2",))
    table, column = _IMPELLER[variant]
    if has_cutter is None or (table == 2 and (blade_angle != 0 or has_cutter)):
        return SewagePumpBasis(None, "请确认切割机构。轴流和混流自动查表需为无切割机构、0°叶片安放角。",
                               (f"{_STANDARD} §4.3.4、§4.3.5",))
    points, digest = _points()
    matches = points.get((table, flow, head, power, speed), ())
    locations = tuple(f"{_STANDARD} 表{table}，PDF {page}，序{serial}，电泵效率列"
                      for page, serial, _ in matches)
    if not matches:
        return SewagePumpBasis(None, "未命中规定点表行，请提供经核实的规定机组效率。",
                               (f"{_STANDARD} 表{table}、§4.3.3",), digest)
    voltage_branch = int(voltage != 220) if table == 1 else int(voltage >= 3000)
    selected = set()
    for _, _, values in matches:
        cell = values[column]
        selected.add(None if not cell else cell[voltage_branch] if len(cell) == 2 else cell[0])
    if len(selected) != 1 or None in selected:
        return SewagePumpBasis(None, "对应电泵效率为横杠或有多个不同表值，请核实规定机组效率。",
                               locations, digest)
    basis, = selected
    if has_cutter:
        basis -= 4
        locations += (f"{_STANDARD} §4.3.4，切割机构扣4个百分点",)
    return SewagePumpBasis(basis, sources=locations, pack_sha256=digest)
