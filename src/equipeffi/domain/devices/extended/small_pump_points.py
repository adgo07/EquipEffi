"""Exact GB/T 25409—2025 product table points for small submersible electric pumps."""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import re
import unicodedata

from .reference_data import load_standard_data


RESOURCE = "gbt25409_2025_small_pump_points.json"
_DATA, PACK_SHA256 = load_standard_data(RESOURCE)
STANDARD = _DATA["standard"]
SOURCE_SHA256 = _DATA["source_sha256"]
_DECIMAL = r"[0-9]+(?:\.[0-9]+)?"
_MODEL = re.compile(
    rf"(?P<code>QDX|QXN|QD|QX|QY|QS|Q)(?P<flow>{_DECIMAL})-(?P<head>{_DECIMAL})"
    rf"(?:/(?P<stages>[2-9]|[1-9][0-9]+))?-(?P<power>{_DECIMAL})(?P<impeller>[HZ])?\Z"
)
_DASHES = str.maketrans("—–−", "---")
_VARIANT_CODES = {
    "QDX和QD": ("QDX", "QD"),
    "QX和Q": ("QX", "Q"),
    "QY": ("QY",),
    "QS": ("QS",),
    "其他": ("QXN",),
}
_SINGLE_STAGE_TABLES = {None: 1, "H": 2, "Z": 3}
_DIMENSIONS = (("specified_flow", "规定流量", "flow"), ("specified_head", "规定扬程", "head"),
               ("rated_power", "额定功率", "power"))
_POSITIVE_NUMBER = re.compile(rf"{_DECIMAL}\Z")


@dataclass(frozen=True)
class SmallPumpPoint:
    table: int
    efficiency: Fraction
    corrected_efficiency: Fraction | None
    references: tuple[str, ...]
    motor_poles: int | None
    pack_sha256: str


def _positive_number(value):
    raw = str(value).strip()
    if not _POSITIVE_NUMBER.fullmatch(raw) or len(raw) > 40:
        return None
    try:
        comparable = Decimal(raw)
    except InvalidOperation:
        return None
    return Fraction(comparable) if comparable > 0 else None


def _match_model(raw_model):
    model = unicodedata.normalize("NFKC", raw_model).translate(_DASHES).upper()
    return _MODEL.fullmatch(model) if len(model) <= 100 else None


def small_pump_input_conflict(values: Mapping[str, str]) -> str | None:
    """Identify explicit conflicts with a marking in the §4.2 format."""
    match = _match_model(str(values.get("pump_model") or "").strip())
    if match is None:
        return None
    variant = str(values.get("pump_variant") or "").strip()
    codes = _VARIANT_CODES.get(variant)
    if (codes is not None and match["code"] not in codes) or variant in {"QXR", "QXL"}:
        return "按GB/T 25409—2025第4.2条解析的产品型号与所选型式不一致。"
    for key, label, group in _DIMENSIONS:
        observed = _positive_number(values.get(key, ""))
        if observed is not None and observed != _positive_number(match[group]):
            return f"按GB/T 25409—2025第4.2条解析的产品型号与已填{label}不一致。"
    return None


def _model_coordinates(raw_model, codes, supplied):
    match = _match_model(raw_model)
    if match is None or match["code"] not in codes:
        return None
    dimensions = tuple(_positive_number(match[key]) for key in ("flow", "head", "power"))
    if None in dimensions or any(raw and _positive_number(raw) != parsed
                                 for raw, parsed in zip(supplied, dimensions, strict=True)):
        return None
    stages = int(match["stages"]) if match["stages"] else 1
    if stages > 1 and match["impeller"]:
        return None
    table = 4 if stages > 1 else _SINGLE_STAGE_TABLES[match["impeller"]]
    return match["code"], table, stages, dimensions


def lookup_small_pump_efficiency(values: Mapping[str, str]) -> SmallPumpPoint | None:
    """Read an unambiguous table point and apply §4.3.4 when its condition is known."""
    codes = _VARIANT_CODES.get(str(values.get("pump_variant", "")).strip())
    if not codes:
        return None
    supplied = tuple(str(values.get(key) or "").strip() for key, _, _ in _DIMENSIONS)
    model = str(values.get("pump_model") or "").strip()
    if model:
        parsed = _model_coordinates(model, codes, supplied)
        if parsed is None:
            return None
        code, table, stages, coordinates = parsed
        candidate_tables = (table,)
    else:
        if len(codes) != 1:
            return None
        code, = codes
        coordinates = tuple(_positive_number(value) for value in supplied)
        if None in coordinates:
            return None
        stages = None
        candidate_tables = (1, 2, 3, 4)

    matches = []
    for number in candidate_tables:
        for row in _DATA["tables"][str(number)]:
            if code not in row["efficiency_percent"] or (stages is not None and stages != row["stages"]):
                continue
            table_coordinates = tuple(Fraction(row[key]) for key in ("flow_m3_h", "head_m", "power_kw"))
            if coordinates == table_coordinates:
                matches.append((number, row))
    if len(matches) != 1:
        return None
    table, row = matches[0]
    raw = row["efficiency_percent"][code]
    if raw is None:
        return None
    efficiency = Fraction(raw)
    bearing = str(values.get("thrust_disc_sliding_bearing", "")).strip()
    references = (f"{STANDARD} 4.3.2 表{table} 序{row['number']} PDF{row['pdf_page']} {code}列",)
    corrected = None
    if bearing == "否":
        corrected = efficiency
    elif bearing == "是":
        corrected = efficiency - 2
        references += (f"{STANDARD} 4.3.4 带推力盘的滑动轴承减2个百分点",)
    return SmallPumpPoint(table, efficiency, corrected, references, row["motor_poles"], PACK_SHA256)
