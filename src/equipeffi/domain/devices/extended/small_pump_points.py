"""Exact GB/T 25409—2025 product table points for small submersible electric pumps."""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import re
import unicodedata

from .reference_data import load_standard_data


RESOURCE = "gbt25409_2025_small_pump_points.json"
STANDARD = "GB/T 25409-2025"
_DECIMAL = r"[0-9]+(?:\.[0-9]+)?"
_MODEL = re.compile(
    rf"(?P<code>Q[DYS]?X?[NB]?)(?P<flow>{_DECIMAL})-(?P<head>{_DECIMAL})"
    rf"(?:/(?P<stages>[2-9]|[1-9][0-9]+))?-(?P<power>{_DECIMAL})(?P<impeller>[HZ])?\Z"
)
_DASHES = str.maketrans("—–−", "---")
_VARIANT_CODES = {
    "QDX和QD": ("QDX", "QD"),
    "QX和Q": ("QX", "Q"),
    "QY": ("QY",),
    "QS": ("QS",),
}
_MODEL_VARIANTS = {code: variant for variant, codes in _VARIANT_CODES.items() for code in codes}
_HYDRAULIC_TYPES = {None: 1, "H": 2, "Z": 3}
_DIMENSIONS = (("specified_flow", "规定流量", "flow"), ("specified_head", "规定扬程", "head"),
               ("rated_power", "额定功率", "power"))
_POSITIVE_NUMBER = re.compile(rf"{_DECIMAL}\Z")
_AUTO_MOTOR_BASIS = {"三相异步（按型号和表点）": 5, "单相电容运转异步（按型号和表点）": 6}
_EXPLICIT_MOTOR_BASIS = {
    "三相异步／充油式／2极": (5, "oil", 2),
    "三相异步／充水式／2极": (5, "water", 2),
    "三相异步／干式／2极": (5, "dry", 2),
    "三相异步／干式／4极": (5, "dry", 4),
    "单相电容运转异步／干式／2极": (6, "dry", 2),
    "单相电容运转异步／干式／4极": (6, "dry", 4),
}
_REPORT_ONLY_MOTOR_BASIS = {
    "三相异步／充油式／4极（按资料）": (5, "oil", 4),
    "三相异步／充水式／4极（按资料）": (5, "water", 4),
    "单相电容起动异步／干式／2极（按资料）": (6, "dry", 2),
    "单相电容起动异步／干式／4极（按资料）": (6, "dry", 4),
    "单相双值电容异步／干式／2极（按资料）": (6, "dry", 2),
    "单相双值电容异步／干式／4极（按资料）": (6, "dry", 4),
}
MOTOR_BASIS_CHOICES = (*_AUTO_MOTOR_BASIS, *_EXPLICIT_MOTOR_BASIS, *_REPORT_ONLY_MOTOR_BASIS)
_MOTOR_CONSTRUCTION = {"D": (6, "dry"), "Y": (5, "oil"), "S": (5, "water")}
_MOTOR_CONSTRUCTION_NAMES = {"dry": "干式", "oil": "充油式", "water": "充水式"}
_INTERNAL_MOUNT = {"N": "内装式", "B": "半内装式"}
THRUST_BEARING_DROP = 2  # §4.3.4, percentage points



@dataclass(frozen=True)
class SmallPumpPoint:
    table: int
    efficiency: Fraction
    corrected_efficiency: Fraction | None
    references: tuple[str, ...]
    motor_poles: int
    pack_sha256: str
    model_code: str
    power_kw: Fraction


@dataclass(frozen=True)
class SmallPumpMotorGuarantee:
    table: int | None
    efficiency: Fraction
    references: tuple[str, ...]
    pack_sha256: str
    poles: int


@dataclass(frozen=True)
class SmallPumpAnnexModel:
    hydraulic_type: int
    flow: Fraction
    head: Fraction
    stages: int
    lower_mount: bool
    internal_mount: str
    three_phase_dry: bool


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


def _motor_construction(code):
    return _MOTOR_CONSTRUCTION.get(code[1:2], (5, "dry"))


def small_pump_input_conflict(values: Mapping[str, str]) -> str | None:
    """Identify explicit conflicts with a marking in the §4.2 format."""
    match = _match_model(str(values.get("pump_model") or "").strip())
    if match is None:
        return None
    variant = str(values.get("pump_variant") or "").strip()
    if variant and variant != _MODEL_VARIANTS.get(match["code"], "其他"):
        return "按GB/T 25409—2025第4.2条解析的产品型号与所选型式不一致。"
    for key, label, group in _DIMENSIONS:
        observed = _positive_number(values.get(key, ""))
        if observed is not None and observed != _positive_number(match[group]):
            reason = f"按GB/T 25409—2025第4.2条解析的产品型号与已填{label}不一致。"
            if key in ("specified_flow", "specified_head"):
                reason += f"型号标记的{label}为{match[group]}{' m³/h' if key == 'specified_flow' else ' m'}。请核对铭牌规定值；实测偏差应按保证点验收资料核对。"
            return reason
    return None


def _model_coordinates(raw_model, variant, supplied):
    match = _match_model(raw_model)
    if match is None or variant != _MODEL_VARIANTS.get(match["code"], "其他"):
        return None
    dimensions = tuple(_positive_number(match[key]) for key in ("flow", "head", "power"))
    if None in dimensions or any(raw and _positive_number(raw) != parsed
                                 for raw, parsed in zip(supplied, dimensions, strict=True)):
        return None
    stages = int(match["stages"]) if match["stages"] else 1
    hydraulic_type = _HYDRAULIC_TYPES[match["impeller"]]
    return match["code"], hydraulic_type, stages, dimensions


def _basic_table(hydraulic_type, stages):
    if stages == 1:
        return hydraulic_type
    return 4 if hydraulic_type == 1 else None


def lookup_small_pump_annex_model(values: Mapping[str, str]) -> SmallPumpAnnexModel | None:
    """Identify a fully marked product outside the basic parameter points of tables 1–4."""
    variant = str(values.get("pump_variant", "")).strip()
    supplied = tuple(str(values.get(key) or "").strip() for key, _, _ in _DIMENSIONS)
    parsed = _model_coordinates(str(values.get("pump_model") or "").strip(), variant, supplied)
    if parsed is None:
        return None
    code, hydraulic_type, stages, coordinates = parsed
    table = _basic_table(hydraulic_type, stages)
    data, _ = load_standard_data(RESOURCE)
    for row in data["tables"].get(str(table), ()):
        point = tuple(Fraction(row[key]) for key in ("flow_m3_h", "head_m", "power_kw"))
        if stages == row["stages"] and coordinates == point:
            return None
    return SmallPumpAnnexModel(hydraulic_type, coordinates[0], coordinates[1], stages,
                              "X" in code, _INTERNAL_MOUNT.get(code[-1], ""),
                              _motor_construction(code) == (5, "dry"))


def lookup_small_pump_efficiency(values: Mapping[str, str]) -> SmallPumpPoint | None:
    """Read an unambiguous table point and apply §4.3.4 when its condition is known."""
    variant = str(values.get("pump_variant", "")).strip()
    supplied = tuple(str(values.get(key) or "").strip() for key, _, _ in _DIMENSIONS)
    model = str(values.get("pump_model") or "").strip()
    if model:
        parsed = _model_coordinates(model, variant, supplied)
        if parsed is None:
            return None
        code, hydraulic_type, stages, coordinates = parsed
        table = _basic_table(hydraulic_type, stages)
        if table is None:
            return None
        candidate_tables = (table,)
    else:
        codes = _VARIANT_CODES.get(variant, ())
        if len(codes) != 1:
            return None
        code, = codes
        coordinates = tuple(_positive_number(value) for value in supplied)
        if None in coordinates:
            return None
        stages = None
        candidate_tables = (1, 2, 3, 4)

    data, pack_sha256 = load_standard_data(RESOURCE)
    matches = []
    for number in candidate_tables:
        for row in data["tables"][str(number)]:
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
        corrected = efficiency - THRUST_BEARING_DROP
        references += (f"{STANDARD} 4.3.4 带推力盘的滑动轴承减2个百分点",)
    return SmallPumpPoint(table, efficiency, corrected, references, row["motor_poles"], pack_sha256,
                          code, Fraction(row["power_kw"]))


def _motor_signature(values, point):
    if point:
        return (*_motor_construction(point.model_code), point.motor_poles)
    model = _match_model(str(values.get("pump_model") or "").strip())
    if model is not None:
        return (*_motor_construction(model["code"]), None)
    variant = str(values.get("pump_variant") or "").strip()
    codes = _VARIANT_CODES.get(variant, ()) if variant != "其他" else ()
    properties = {_motor_construction(code) for code in codes}
    return (*properties.pop(), None) if len(properties) == 1 else (None, None, None)


def small_pump_motor_input_conflict(values: Mapping[str, str],
                                    point: SmallPumpPoint | None = None) -> str | None:
    """Return an explanation for a known phase, construction or pole mismatch."""
    selection = str(values.get("small_pump_motor_basis") or "").strip()
    actual = _motor_signature(values, point)
    if selection in _AUTO_MOTOR_BASIS:
        expected = (_AUTO_MOTOR_BASIS[selection], None, None)
    else:
        expected = _EXPLICIT_MOTOR_BASIS.get(selection) or _REPORT_ONLY_MOTOR_BASIS.get(selection, (None, None, None))
    if any(left is not None and right is not None and left != right
           for left, right in zip(expected, actual, strict=True)):
        return "已选电动机查表条件与产品型号或规定点的相型、结构或极数不一致。"
    return None


def lookup_small_pump_motor_efficiency(values: Mapping[str, str],
                                      point: SmallPumpPoint | None = None) -> SmallPumpMotorGuarantee | None:
    """Use a §5.3.1 table guarantee or explicit motor data for an unlisted branch."""
    selection = str(values.get("small_pump_motor_basis") or "").strip()
    if selection not in MOTOR_BASIS_CHOICES or small_pump_input_conflict(values):
        return None
    if point is None:
        point = lookup_small_pump_efficiency(values)
    if small_pump_motor_input_conflict(values, point):
        return None
    if selection in _REPORT_ONLY_MOTOR_BASIS:
        return _reported_motor_efficiency(values, selection, _REPORT_ONLY_MOTOR_BASIS[selection][2])
    references = ()
    if selection in _AUTO_MOTOR_BASIS:
        if point is None:
            return None
        table, construction, poles = _motor_signature(values, point)
        references = point.references[:1]
    else:
        table, construction, poles = _EXPLICIT_MOTOR_BASIS[selection]
    model = _match_model(str(values.get("pump_model") or "").strip())
    power = _positive_number(values.get("rated_power", ""))
    if power is None and model:
        power = _positive_number(model["power"])
    if power is None:
        return None
    data, pack_sha256 = load_standard_data(RESOURCE)
    source = data["motor_tables"][str(table)]
    for printed_power, options in source["power_kw"].items():
        if Fraction(printed_power) != power:
            continue
        raw = options.get(f"{construction}_{poles}")
        if raw is None:
            break
        branch = f"{_MOTOR_CONSTRUCTION_NAMES[construction]}{poles}极"
        references += (
            f"{STANDARD} 5.3.1 表{table} PDF{source['pdf_page']} {printed_power} kW {branch}保证值",
        )
        return SmallPumpMotorGuarantee(table, Fraction(raw), references, pack_sha256, poles)
    return _reported_motor_efficiency(values, selection, poles)


def _reported_motor_efficiency(values, selection, poles):
    reported = _positive_number(values.get("rated_motor_efficiency", ""))
    if reported is not None and reported <= 100:
        return SmallPumpMotorGuarantee(
            None, reported, (f"用户资料的电动机额定效率保证值（{selection}）",), "", poles
        )
    return None
