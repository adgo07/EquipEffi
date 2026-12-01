"""JB/T 10608—2017 规定点表与附录 A 泵效率。"""
from bisect import bisect_left
from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache
import re

from .reference_data import load_standard_data


RESOURCE = "jbt10608_2017_guarantee_points.json"
MOTOR_GUARANTEE_RESOURCE = "jbt10608_2017_motor_guarantees.json"
CURVE_RESOURCE = "jbt10608_2017_annex_curves.json"
_FLOW_CONFLICT = "EQP-STD-GB32030-003"
_TABLE_VOLTAGES = (380, 660, 3000, 6000, 10000)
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
    resource_hashes: tuple[tuple[str, str], ...] = ()
    bounds: tuple[Fraction, Fraction] | None = None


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


def _motor_from_table(power, synchronous_speed, voltage, frequency):
    if voltage not in _TABLE_VOLTAGES or frequency != 50 or synchronous_speed is None:
        return None, (), ()
    table, digest = load_standard_data(MOTOR_GUARANTEE_RESOURCE)
    source = ((MOTOR_GUARANTEE_RESOURCE, digest),)
    speeds = tuple(map(Fraction, table["synchronous_rpm"]))
    for page, rows in table["pages"].items():
        for power_label, row in rows.items():
            if power == Fraction(power_label) and synchronous_speed in speeds:
                cell = row[speeds.index(synchronous_speed)]
                refs = (f"JB/T 10608-2017 表3 PDF {page}，额定输出功率{power} kW，"
                        f"电机同步转速{synchronous_speed} r/min",)
                return (Fraction(cell) if cell is not None else None), refs, source
    return None, ("JB/T 10608-2017 表3 PDF 9–11，无对应功率及同步转速表值",), source


@lru_cache(maxsize=2)
def _curve_samples(variant):
    data, digest = load_standard_data(CURVE_RESOURCE)
    figure = data["figures"][variant]
    points = tuple((Fraction(flow), Fraction(efficiency)) for flow, efficiency in figure["points"])
    return points, figure, data, digest


def _read_annex_curve(variant, flow):
    points, figure, data, digest = _curve_samples(variant)
    if not points[0][0] <= flow <= points[-1][0]:
        return None, (), ()
    index = bisect_left(points, (flow,))
    upper_point = points[index]
    efficiencies = [upper_point[1]]
    if flow != upper_point[0]:
        efficiencies.append(points[index - 1][1])
    allowance = Fraction(figure["reading_allowance_points"])
    bounds = (min(efficiencies) - allowance, max(efficiencies) + allowance)
    refs = (f"JB/T 10608-2017 图{figure['number']} PDF {data['pdf_page']}，"
            f"读图泵效率 {float(bounds[0]):.2f}～{float(bounds[1]):.2f}%，"
            f"原图 SHA-256 {data['embedded_image_sha256']}",)
    return bounds, refs, ((CURVE_RESOURCE, digest),)


def resolve_mixed_basis(*, variant, power, model, flow, head, angle, reported,
                        annex_hydraulic=None, motor_guarantee=None, synchronous_speed=None,
                        voltage=None, frequency=None):
    if not model and (flow is None or head is None):
        if reported is None:
            return MixedBasis(None, "请提供产品型号、完整规定点流量和扬程，或资料中的规定机组效率。")
        return MixedBasis(reported, sources=("用户资料的规定机组效率",))

    points, sha256 = _guarantee_points()
    if model:
        model_token = _model_token(model)
        matched = [point for point in points if point.model == model_token]
    else:
        matched = [
            point for point in points
            if point.variant == variant and point.power == power and point.head == head and point.matches_flow(flow)
        ]
    if not matched:
        parts = _MODEL.fullmatch(model_token) if model else None
        if parts is not None:
            _, kind, model_flow, model_head, model_power = parts.groups()
            if ((kind == "QHW") != (variant == "蜗壳式") or Fraction(model_power) != power
                    or flow is not None and flow != Fraction(model_flow) or head is not None and head != Fraction(model_head)):
                return MixedBasis(None, "资料规定点或功率与型号的结构、工况或额定功率不一致。", pack_sha256=sha256)
            flow, head = Fraction(model_flow), Fraction(model_head)
            if any(point.variant == variant and point.power == power and point.head == head and point.matches_flow(flow)
                   for point in points):
                return MixedBasis(None, "规定点已在表1或表2列出，请核对该型号与表列规定点。", pack_sha256=sha256)
        elif model and reported is None:
            return MixedBasis(None, "请核对完整产品型号，或改用明确的规定流量和规定扬程。", pack_sha256=sha256)
        if reported is not None:
            reason = "JB/T 10608-2017 表1、2未找到对应型号或保证点。"
            return MixedBasis(reported, reason, ("用户资料的规定机组效率",), sha256)
        if variant == "导叶式" and angle != 0:
            return MixedBasis(None, "图A.2用于0°叶片；请提供实际叶片安放角下的规定机组效率。", pack_sha256=sha256)
        flow_range = (3, 16000) if variant == "蜗壳式" else (30, 39000)
        if not flow_range[0] <= flow <= flow_range[1]:
            return MixedBasis(None, "规定流量超出附录A曲线范围，请填写经核实的规定机组效率。", pack_sha256=sha256)
        table_motor, motor_refs, motor_hashes = _motor_from_table(power, synchronous_speed, voltage, frequency)
        if motor_guarantee is not None and table_motor is not None and motor_guarantee != table_motor:
            return MixedBasis(None, "资料电机保证效率与表3保证值不一致，请核对电动机数据。", motor_refs, sha256, motor_hashes)
        if table_motor is not None:
            motor_guarantee = table_motor
        if motor_guarantee is None:
            return MixedBasis(None, "请填写经核实的电机保证效率，或补齐表3适用的电压、频率和电机同步转速。",
                              motor_refs, sha256, motor_hashes)
        sources = (f"JB/T 10608-2017 §3.3.2–3.3.3、附录A式(A.1)，PDF 16，规定流量{flow} m³/h",
                   f"未扣容差电机保证效率{motor_guarantee}%", *motor_refs)
        if annex_hydraulic is not None:
            source = f"资料确认的图{'A.1' if variant == '蜗壳式' else 'A.2'}泵效率{annex_hydraulic}%"
            hydraulic_bounds, curve_refs, curve_hashes = (annex_hydraulic, annex_hydraulic), (source,), ()
        else:
            hydraulic_bounds, curve_refs, curve_hashes = _read_annex_curve(variant, flow)
            if hydraulic_bounds is None:
                return MixedBasis(None, "附录A原图无可核对的流量取值，请提供规定机组效率。",
                                  sources, sha256, motor_hashes)
        lower, upper = (motor_guarantee * item / 100 - Fraction("1.5") for item in hydraulic_bounds)
        sources += curve_refs
        hashes = (*motor_hashes, *curve_hashes)
        if not 0 < lower <= upper <= 100:
            return MixedBasis(None, "按附录A未得到有效的规定机组效率，请核对设备资料。", sources, sha256, hashes)
        if curve_hashes:
            return MixedBasis(None, sources=sources, pack_sha256=sha256, resource_hashes=hashes,
                              bounds=(lower, upper))
        return MixedBasis(lower, sources=sources, pack_sha256=sha256, resource_hashes=hashes)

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
    elif frequency not in (None, 50) or voltage is not None and voltage not in _TABLE_VOLTAGES:
        reason = "JB/T 10608-2017 第3.3.1条的表列保证点适用于50 Hz及三相380、660、3000、6000、10000 V，当前供电条件不符。"
        sources += ("JB/T 10608-2017 §3.3.1，PDF 5，表列保证效率与本设备供电条件不符",)
        if reported is None:
            return MixedBasis(None, reason + "请提供该供电条件下独立确认的规定机组效率。", sources, sha256)
        return MixedBasis(reported, reason + "本次按资料确认的同供电条件规定机组效率比较。",
                          (*sources, "用户资料的规定机组效率"), sha256)
    else:
        if reported is not None and reported != point.efficiency:
            return MixedBasis(None, "资料的规定机组效率与产品标准保证点表值不一致，请核对相应型号及工况。", sources, sha256)
        return MixedBasis(point.efficiency, sources=sources, pack_sha256=sha256)
    if reported is None:
        return MixedBasis(None, reason + "请提供独立确认的规定机组效率。", sources, sha256)
    return MixedBasis(reported, reason + "本次按资料确认的规定机组效率比较。", (*sources, "用户资料的规定机组效率"), sha256)
