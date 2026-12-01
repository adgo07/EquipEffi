"""Non-basic-table points from GB/T 25409—2025 Annex A."""

from bisect import bisect_left
from dataclasses import dataclass
from decimal import Context, Decimal, localcontext
from fractions import Fraction
from functools import lru_cache

from .reference_data import load_standard_data
from .small_pump_points import STANDARD, THRUST_BEARING_DROP, SmallPumpAnnexModel, SmallPumpMotorGuarantee


RESOURCE = "gbt25409_2025_small_pump_annex_a.json"
_TYPE_LABELS = {"lower": "单级下泵式", "upper": "单级上泵式", "multistage": "多级", "axial": "轴流式"}
_ANNEX_SPEED_RPM = {2: 2900, 4: 1450}


@dataclass(frozen=True)
class SmallPumpAnnexBasis:
    value: Fraction | tuple[Fraction, Fraction] | None
    reason: str
    sources: tuple[str, ...]
    pack_sha256: str


def _flow_column(model):
    if model.hydraulic_type == 3:
        return "A.2", "axial"
    if model.stages > 1:
        return "A.1", "multistage"
    return "A.1", "lower" if model.lower_mount else "upper"


@lru_cache(maxsize=None)
def _curve_samples(figure, column):
    data, _ = load_standard_data(RESOURCE)
    points = data["figures"][figure]["columns"][column]
    return tuple((Fraction(x), Fraction(y)) for x, y in points)


def _curve_reading(data, figure, column, coordinate):
    points = _curve_samples(figure, column)
    if not points[0][0] <= coordinate <= points[-1][0]:
        return None
    upper = bisect_left(points, (coordinate,))
    x1, y1 = points[max(0, upper - 1)]
    x2, y2 = points[upper]
    center = y2 if x1 == x2 else y1 + (y2 - y1) * (coordinate - x1) / (x2 - x1)
    chart = data["figures"][figure]
    allowance = Fraction(chart["reading_allowance_points"])
    low, high = max(Fraction(0), center - allowance), center + allowance
    source = (f"{STANDARD} 图{figure} PDF{chart['pdf_page']}，图幅 SHA-256 "
              f"{chart['image_sha256']}，读图 {float(low):.4g}～{float(high):.4g} 个百分点")
    return (low, high), source


def derive_small_pump_annex_basis(
    model: SmallPumpAnnexModel,
    *,
    legacy_specific_speed: Fraction | None,
    double_suction: bool,
    motor: SmallPumpMotorGuarantee,
    half_open_impeller: bool,
    thrust_bearing: bool,
) -> SmallPumpAnnexBasis:
    data, digest = load_standard_data(RESOURCE)
    sources = (f"{STANDARD} 4.3.3 PDF9；规范性附录A", *motor.references)
    table, column = _flow_column(model)
    hydraulic = data["hydraulic_efficiency"][table]
    flow_source = f"{STANDARD} 表{table} PDF{hydraulic['pdf_page']} {_TYPE_LABELS[column]}列"
    sources += (flow_source,)
    flow_points = {Fraction(x): y for x, y in hydraulic["columns"][column].items()}
    if model.flow in flow_points and flow_points[model.flow] is None:
        return SmallPumpAnnexBasis(
            None, "附录A规定流量对应的效率为横杠，请提供经核实的规定机组效率。", sources, digest
        )
    from_figure = model.flow not in flow_points
    if from_figure:
        flow_figure = {"lower": "A.1", "upper": "A.1", "multistage": "A.2", "axial": "A.3"}[column]
        flow_reading = _curve_reading(data, flow_figure, column, model.flow)
        if flow_reading is None:
            return SmallPumpAnnexBasis(
                None, "附录A原图没有可核对的规定流量取值，请提供规定机组效率资料。", sources, digest
            )
        flow_efficiency, flow_reference = flow_reading
        sources += (flow_reference,)
    else:
        efficiency = Fraction(flow_points[model.flow])
        flow_efficiency = (efficiency, efficiency)
        sources = (*sources[:-1],
                   f"{flow_source} 规定流量 {model.flow} m³/h，泵效率 {flow_points[model.flow]}%")

    speed_rpm = _ANNEX_SPEED_RPM[motor.poles]
    if legacy_specific_speed is None:
        # The positive fourth power preserves exact order at every Annex A boundary.
        flow_m3_s = model.flow / 3600
        if double_suction:
            flow_m3_s /= 2
        stage_head = model.head / model.stages
        ns_fourth = (Fraction("3.65") * speed_rpm) ** 4 * flow_m3_s ** 2 / stage_head ** 3
        with localcontext(Context(prec=50)):
            displayed_ns = (Decimal(ns_fourth.numerator) / ns_fourth.denominator).sqrt().sqrt()
        specific_speed = Fraction(displayed_ns)
        sources += ("GB/T 7021-2019 3.23 式(2)（比转数公式）",
                    f"{STANDARD} 4.3.3、附录A：规定流量 {model.flow} m³/h，规定总扬程 "
                    f"{model.head} m，{model.stages}级，以 {speed_rpm} r/min 计算比转数",
                    f"{'双吸' if double_suction else '单吸'}叶轮入口流量 {flow_m3_s} m³/s，单级扬程 "
                    f"{stage_head} m，比转数约 {displayed_ns:.6f}，比转数四次方 {ns_fourth}")
    else:
        specific_speed = legacy_specific_speed
        ns_fourth = legacy_specific_speed ** 4
        sources += ("沿用旧资料的产品标准比转数",)

    correction = data["specific_speed_correction"][str(model.hydraulic_type)]
    ns_source = f"{STANDARD} 表{correction['table']} PDF{correction['pdf_page']}"
    lo, hi = correction["zero_interval"]
    if lo ** 4 <= ns_fourth <= hi ** 4:
        drop = (Fraction(0), Fraction(0))
        correction_source = f"{ns_source} 比转数 {lo}～{hi} 修正为零"
    else:
        exact_point = next(((raw_ns, raw_drop) for raw_ns, raw_drop in correction["points"].items()
                            if Fraction(raw_ns) ** 4 == ns_fourth), None)
        if exact_point is None:
            correction_figure = {1: "A.4", 2: "A.5", 3: "A.6"}[model.hydraulic_type]
            correction_reading = _curve_reading(data, correction_figure, "correction", specific_speed)
            if correction_reading is None:
                return SmallPumpAnnexBasis(
                    None, "附录A原图没有可核对的比转数修正值，请提供规定机组效率资料。",
                    (*sources, ns_source), digest,
                )
            drop, correction_source = correction_reading
            from_figure = True
        else:
            raw_ns, raw_drop = exact_point
            drop = (Fraction(raw_drop), Fraction(raw_drop))
            correction_source = f"{ns_source} 比转数 {raw_ns} 修正 {raw_drop} 个百分点"
    sources += (correction_source, f"{STANDARD} 4.3.3：{motor.poles}极比转数计算转速 {speed_rpm} r/min",
                f"{STANDARD} PDF29 式(A.1)、式(A.2)")
    unit_loss = Fraction(2) if model.hydraulic_type == 3 else Fraction("1.5")
    if model.hydraulic_type == 2 and half_open_impeller:
        unit_loss += 2
        sources += (f"{STANDARD} 4.3.3 a) 混流式半开式叶轮减2个百分点",)
    if model.internal_mount:
        unit_loss += 5
        sources += (f"{STANDARD} 4.3.3 b) {model.internal_mount}减5个百分点",)
    if model.hydraulic_type == 3 and model.three_phase_dry and not model.lower_mount:
        unit_loss += 3
        sources += (f"{STANDARD} 4.3.3 c) 三相干式上泵式轴流减3个百分点",)
    if thrust_bearing:
        unit_loss += THRUST_BEARING_DROP
        sources += (f"{STANDARD} 4.3.4 带推力盘的滑动轴承减2个百分点",)
    lower = (flow_efficiency[0] - drop[1]) * motor.efficiency / 100 - unit_loss
    upper = (flow_efficiency[1] - drop[0]) * motor.efficiency / 100 - unit_loss
    if not 0 < lower <= upper <= 100:
        return SmallPumpAnnexBasis(
            None, "按附录A数据和适用结构修正无法确定有效机组效率，请复核设备资料。", sources, digest
        )
    return SmallPumpAnnexBasis((lower, upper) if from_figure else lower, "", sources, digest)
