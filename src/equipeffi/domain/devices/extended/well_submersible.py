"""GB/T 2816—2014 表1井用泵规定点泵效率。"""
from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache
import re
import unicodedata

from .reference_data import load_standard_data


RESOURCE = "gbt2816_2014_well_pump_points.json"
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


def resolve_well_pump_efficiency(*, model, flow, head, power, speed, reported):
    if not model and (flow is None or head is None):
        if reported is None:
            return WellBasis(None, "请提供井用泵型号、完整规定点流量和扬程，或资料中的规定点泵效率。")
        return WellBasis(reported, sources=("用户资料的规定点泵效率",))

    models, coordinates, digest = _well_points()
    matches = models.get(_model_token(model), ()) if model else coordinates.get((flow, head), ())
    if not matches:
        note = "GB/T 2816-2014 表1未找到该型号或规定点。"
        if reported is None:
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
