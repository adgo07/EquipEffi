"""GB/T 2816—2014 表1及附录A井用泵规定点效率。"""
from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache
import re
import unicodedata

from .reference_data import load_standard_data


RESOURCE = "gbt2816_2014_well_pump_points.json"
MOTOR_RESOURCE = "gbt2818_2014_motor_guarantees.json"
CURVE_RESOURCE = "gbt2816_2014_annex_a_curves.json"
_FLOW_CONFLICT = "EQP-STD-GB32030-004"
_DASHES = str.maketrans("—–−", "---")
_MODEL = re.compile(r"([0-9]+)\s*QJ\s*([0-9]+(?:\.[0-9]+)?)\s*-\s*([0-9]+(?:\.[0-9]+)?)")


@dataclass(frozen=True)
class WellPumpPoint:
    pdf_page: int
    row: int
    model: str
    model_flow: Fraction
    flow: Fraction
    head: Fraction
    speed: Fraction
    efficiency: Fraction
    power: Fraction

    def source(self):
        return f"GB/T 2816-2014 表1，PDF {self.pdf_page}，本页第{self.row}条，{self.model}，{self.speed} r/min，{self.power} kW"


@dataclass(frozen=True)
class WellBasis:
    value: Fraction | None
    reason: str = ""
    sources: tuple[str, ...] = ()
    pack_sha256: str = ""
    bounds: tuple[Fraction, Fraction] | None = None
    curve_sha256: str = ""


@lru_cache(maxsize=1)
def _well_points():
    resource, digest = load_standard_data(RESOURCE)
    models = defaultdict(list)
    coordinates = defaultdict(list)
    for page in resource["pages"]:
        for row, model, flow, head, speed, efficiency, power, _ in page["rows"]:
            model_flow = Fraction(_MODEL.fullmatch(model)[2])
            point = WellPumpPoint(
                page["pdf_page"], row, model, model_flow, Fraction(flow), Fraction(head),
                Fraction(speed), Fraction(efficiency), Fraction(power),
            )
            models[model].append(point)
            coordinates[point.flow, point.head].append(point)
            if point.model_flow != point.flow:
                coordinates[point.model_flow, point.head].append(point)
    return dict(models), dict(coordinates), digest


def _model_token(raw):
    model = _MODEL.fullmatch(unicodedata.normalize("NFKC", raw).translate(_DASHES).strip().upper())
    if model is None:
        return ""
    frame, flow, head = model.groups()
    return f"{frame}QJ{flow}-{head}"


@lru_cache(maxsize=1)
def _motor_guarantees():
    pack, digest = load_standard_data(MOTOR_RESOURCE)
    result = {}
    for number, table in pack["tables"].items():
        for frame, speed, power, efficiency, page in table["rows"]:
            key = number, str(frame), Fraction(str(speed)), Fraction(str(power))
            if key in result:
                raise ValueError(f"井用电机表{number}存在重复表格坐标：{key}")
            result[key] = Fraction(str(efficiency)), page
    return result, pack["frame_powers_kw"], digest


def well_motor_guarantee(model, variant, power, rpm, voltage, frequency, single_kind, reported):
    report_ref = ("用户资料的GB/T 2818-2014电机额定效率保证值",)
    if not model:
        return WellBasis(reported, "请填写配套电动机型号或电动机额定效率保证值。", report_ref if reported else ())
    text = unicodedata.normalize("NFKC", model).translate(_DASHES).strip().upper()
    motor = re.fullmatch(r"YQS(D?)([YPG]?)\s*(\d+)\s*-\s*(\d+(?:\.\d+)?)", text)
    if not motor:
        return WellBasis(reported, "请核对配套电机的完整YQS型号或填写电动机额定效率保证值。",
                         report_ref if reported else ())
    phase, fill_code, frame, rated = motor.groups()
    fill = {"": "充水式", "Y": "充油式", "P": "屏蔽式", "G": "干式"}[fill_code]
    if power != Fraction(rated) or variant != ("单相" if phase else fill):
        return WellBasis(None, "电动机型号与选定相制、结构型式或额定功率不一致，请核对。")
    table = "7" if phase else {"充水式": "4", "充油式": "5", "屏蔽式": "6"}.get(fill)
    refs = (f"GB/T 2818-2014 §3.1、§3.4、§3.6、§4.4；电机{text}，机座{frame}，{fill}",)

    def fallback(reason):
        return WellBasis(reported, reason, refs + (report_ref if reported else ()))

    if (not table or frequency not in (None, 50)
            or voltage is not None and voltage not in ((220,) if phase else (380, 660))):
        return fallback("电机结构或供电条件未命中适用表，请提供电动机额定效率保证值。")
    entries, frames, digest = _motor_guarantees()
    allowed = frames.get(frame, {})
    if rpm is None:
        speeds = [speed for speed, powers in allowed.items() if power in map(Fraction, powers)]
        if len(speeds) == 1:
            rpm = Fraction(speeds[0])
            refs += (f"GB/T 2818-2014 表1，PDF 4，电机机座及功率唯一对应同步转速{rpm} r/min",)
    if rpm is None:
        return fallback("请提供配套电机同步转速或电动机额定效率保证值。")
    if power not in {Fraction(p) for p in allowed.get(str(rpm), ())}:
        return WellBasis(reported, "机座号、同步转速与功率未同时命中表1和效率表，请核对设备保证值。",
                         refs + ("GB/T 2818-2014 表1，PDF 4；EQP-STD-GB32030-009",)
                         + (report_ref if reported else ()), digest)
    if phase and single_kind not in ("普通单相", "单相电容运转"):
        return fallback("请确认是否为单相电容运转电机，或填写电动机额定效率保证值。")
    cell = entries.get((table, fill if phase else frame, rpm, power))
    if cell is None:
        return WellBasis(reported, "表内无对应保证效率，请提供设备资料中的电动机额定效率保证值。",
                         refs + (report_ref if reported else ()), digest)
    value, page = cell
    refs += (f"GB/T 2818-2014 表{table}，PDF {page}，{rpm} r/min，{power} kW，保证效率{value}%",)
    if phase and single_kind == "单相电容运转":
        value *= Fraction("1.03")
        refs += ("GB/T 2818-2014 表7注，单相电容运转效率比表列值提高3%（相对表值×1.03）。",)
    if reported is not None and reported != value:
        return WellBasis(None, "电动机额定效率保证值与产品标准对应表值不一致，请核对。", refs, digest)
    return WellBasis(value, sources=refs, pack_sha256=digest)


def _off_table_curve(model, speed, digest):
    parsed = _MODEL.fullmatch(_model_token(model))
    if not parsed:
        return None
    frame, model_flow, _ = map(Fraction, parsed.groups())
    pack, curve_digest = load_standard_data(CURVE_RESOURCE)
    margin = Fraction(pack["read_margin_percentage_points"])
    for curve in pack["curves"]:
        if frame not in curve["frame_mm"] or curve["speed_rpm"] not in (None, speed):
            continue
        points = [(Fraction(q), Fraction(e)) for q, e in curve["points"]]
        if not points[0][0] <= model_flow <= points[-1][0]:
            continue
        for (q0, e0), (q1, e1) in zip(points, points[1:]):
            if q0 <= model_flow <= q1:
                values = [e0] if model_flow == q0 else [e1] if model_flow == q1 else [e0, e1]
                bounds = (min(values) - margin, max(values) + margin)
                sources = (f"GB/T 2816-2014 §4.3.2、图{curve['figure']}，PDF {curve['pdf_page']}，"
                           f"机座{frame} mm，流量{model_flow} m³/h，读图包络{bounds[0]}～{bounds[1]}%",)
                return WellBasis(None, "按附录A原图核对规定点泵效率。", sources, digest, bounds, curve_digest)
    return None


def resolve_well_pump_efficiency(*, model, flow, head, power, speed, reported):
    if not model and (flow is None or head is None):
        if reported is None:
            return WellBasis(None, "请提供井用泵型号、完整规定点流量和扬程，或资料中的规定点泵效率。")
        return WellBasis(reported, sources=("用户资料的规定点泵效率",))

    models, coordinates, digest = _well_points()
    matches = models.get(_model_token(model), ()) if model else coordinates.get((flow, head), ())
    if not matches:
        note = "GB/T 2816-2014 表1未找到该型号或规定点。"
        parsed = _MODEL.fullmatch(_model_token(model))
        if parsed and ((flow is not None and flow != Fraction(parsed[2]))
                       or (head is not None and head != Fraction(parsed[3]))):
            return WellBasis(None, "规定点流量或扬程与井用泵型号不一致，请核对。", pack_sha256=digest)
        if reported is None:
            curve = _off_table_curve(model, speed, digest)
            if curve is not None:
                return curve
            return WellBasis(None, note + "请提供资料中的规定点泵效率。", pack_sha256=digest)
        return WellBasis(reported, note, ("用户资料的规定点泵效率",), digest)
    selected = [
        point for point in matches
        if point.power == power
        and (speed is None or point.speed == speed)
        and (flow is None or flow in (point.flow, point.model_flow))
        and (head is None or head == point.head)
    ]
    sources = tuple(point.source() for point in selected or matches)
    if not selected:
        return WellBasis(None, "输入的额定功率、转速或规定点与表中相应设备规格不一致，请核对。", sources, digest)
    if len(selected) != 1:
        return WellBasis(None, "井用泵表1同时命中多个规定点，请核对完整型号和水泵额定转速。", sources, digest)

    point = selected[0]
    if point.model_flow != point.flow:
        note = "GB/T 2816-2014 表1该型号编码3.2 m³/h，规定流量列记3.5 m³/h，原页口径待核实。"
        sources += (_FLOW_CONFLICT,)
        if reported is None:
            return WellBasis(None, note + "请提供独立确认的规定点泵效率。", sources, digest)
        return WellBasis(reported, note + "本次采用资料确认的规定点泵效率。",
                         (*sources, "用户资料的规定点泵效率"), digest)
    if reported is not None and reported != point.efficiency:
        return WellBasis(None, "资料的规定点泵效率与产品标准表1对应值不一致，请核对。", sources, digest)
    return WellBasis(point.efficiency, sources=sources, pack_sha256=digest)
