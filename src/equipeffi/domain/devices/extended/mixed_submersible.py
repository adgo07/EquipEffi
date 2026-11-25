"""JB/T 10608—2017 表1、2规定点机组效率。"""
from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache
import re

from .reference_data import load_standard_data


RESOURCE = "jbt10608_2017_guarantee_points.json"
_FLOW_CONFLICT = "EQP-STD-GB32030-003"
_MODEL_CHARS = str.maketrans(
    "０１２３４５６７８９ｑｈｗｄＱＨＷＤ．－‐‑–—−",
    "0123456789qhwdQHWD.------",
)
_MODEL = re.compile(r"([0-9]+)\s*(QH[WD])\s*([0-9]+)\s*-\s*([0-9]+(?:\.[0-9]+)?)\s*-\s*([0-9]+(?:\.[0-9]+)?)")


@dataclass(frozen=True)
class GuaranteePoint:
    table: int
    variant: str
    pdf_page: int
    row: int
    model: str
    flow: Fraction
    head: Fraction
    power: Fraction
    efficiency: Fraction

    @property
    def has_flow_conflict(self):
        return (self.table, self.row) == (2, 36)

    def matches_flow(self, flow):
        return flow == self.flow or (self.has_flow_conflict and flow == 6200)

    def source(self):
        return f"JB/T 10608-2017 表{self.table}，PDF {self.pdf_page}，序{self.row}，{self.model}"


@dataclass(frozen=True)
class MixedBasis:
    value: Fraction | None
    reason: str = ""
    sources: tuple[str, ...] = ()
    pack_sha256: str = ""


@lru_cache(maxsize=1)
def _guarantee_points():
    resource, sha256 = load_standard_data(RESOURCE)
    return tuple(
        GuaranteePoint(
            table["number"], table["variant"], page["pdf_page"], row, model,
            Fraction(flow), Fraction(head), Fraction(power), Fraction(efficiency),
        )
        for table in resource["tables"] for page in table["pages"]
        for row, model, flow, head, power, efficiency in page["rows"]
    ), sha256


def _model_token(value):
    match = _MODEL.fullmatch(value.strip().translate(_MODEL_CHARS).upper())
    if match is None:
        return ""
    outlet, kind, flow, head, power = match.groups()
    return f"{outlet}{kind}{flow}-{head}-{power}"


def resolve_mixed_basis(*, variant, power, model, flow, head, angle, reported):
    if not model and (flow is None or head is None):
        if reported is None:
            return MixedBasis(None, "请提供产品型号、完整规定点流量和扬程，或资料中的规定机组效率。")
        return MixedBasis(reported, sources=("用户资料的规定机组效率",))

    points, sha256 = _guarantee_points()
    if model:
        model = _model_token(model)
        matched = [point for point in points if point.model == model]
    else:
        matched = [
            point for point in points
            if point.variant == variant and point.power == power and point.head == head and point.matches_flow(flow)
        ]
    if not matched:
        reason = "JB/T 10608-2017 表1、2未找到对应型号或保证点。"
        if reported is None:
            return MixedBasis(None, reason + "请提供相应资料的规定机组效率。", pack_sha256=sha256)
        return MixedBasis(reported, reason, ("用户资料的规定机组效率",), sha256)

    sources = tuple(point.source() for point in matched)
    if len(matched) != 1:
        return MixedBasis(None, "JB/T 10608-2017 保证点匹配多行，请核对完整型号和规定工况。", sources, sha256)
    point = matched[0]
    if point.variant != variant or point.power != power:
        return MixedBasis(None, "产品标准型号对应的结构型式或额定输出功率与输入不一致。", sources, sha256)
    if (flow is not None and not point.matches_flow(flow)) or (head is not None and head != point.head):
        return MixedBasis(None, "输入的规定流量或扬程与产品标准型号对应的保证点不一致。", sources, sha256)

    if point.has_flow_conflict:
        reason = "JB/T 10608-2017 表2序36型号记6200 m³/h，规定流量列记6100 m³/h，原页口径待核实。"
        sources += (_FLOW_CONFLICT,)
    elif point.table == 2 and angle != 0:
        reason = "JB/T 10608-2017 表2机组效率适用于叶片安放角0°，当前导叶角资料缺失或为其他角度。"
    else:
        if reported is not None and reported != point.efficiency:
            return MixedBasis(None, "资料的规定机组效率与产品标准保证点表值不一致，请核对相应型号及工况。", sources, sha256)
        return MixedBasis(point.efficiency, sources=sources, pack_sha256=sha256)
    if reported is None:
        return MixedBasis(None, reason + "请提供独立确认的规定机组效率。", sources, sha256)
    return MixedBasis(reported, reason + "本次按资料确认的规定机组效率比较。", (*sources, "用户资料的规定机组效率"), sha256)
