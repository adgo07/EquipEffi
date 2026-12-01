"""Exact, non-basic-table points from GB/T 25409—2025 Annex A."""

from dataclasses import dataclass
from decimal import Context, Decimal, localcontext
from fractions import Fraction

from .reference_data import load_standard_data
from .small_pump_points import STANDARD, SmallPumpAnnexModel, SmallPumpMotorGuarantee


RESOURCE = "gbt25409_2025_small_pump_annex_a.json"
_TYPE_LABELS = {"lower": "单级下泵式", "upper": "单级上泵式", "multistage": "多级", "axial": "轴流式"}
_ANNEX_SPEED_RPM = {2: 2900, 4: 1450}


@dataclass(frozen=True)
class SmallPumpAnnexBasis:
    value: Fraction | None
    reason: str
    sources: tuple[str, ...]
    pack_sha256: str


def _flow_column(model):
    if model.table == 3:
        return "A.2", "axial"
    if model.table == 4:
        return "A.1", "multistage"
    return "A.1", "lower" if model.lower_mount else "upper"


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
    for raw_flow, raw_efficiency in hydraulic["columns"][column].items():
        if model.flow == Fraction(raw_flow):
            break
    else:
        return SmallPumpAnnexBasis(
            None, "规定流量没有附录A精确表点，请提供经核实的规定机组效率。", sources, digest
        )
    if raw_efficiency is None:
        return SmallPumpAnnexBasis(
            None, "附录A规定流量对应的效率为横杠，请提供经核实的规定机组效率。", sources, digest
        )
    sources = (*sources[:-1], f"{flow_source} 规定流量 {raw_flow} m³/h，泵效率 {raw_efficiency}%")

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
        sources += ("GB/T 7021-2019 3.23 式(2)（比转数公式）",
                    f"{STANDARD} 4.3.3、附录A：规定流量 {model.flow} m³/h，规定总扬程 "
                    f"{model.head} m，{model.stages}级，以 {speed_rpm} r/min 计算比转数",
                    f"{'双吸' if double_suction else '单吸'}叶轮入口流量 {flow_m3_s} m³/s，单级扬程 "
                    f"{stage_head} m，比转数约 {displayed_ns:.6f}，比转数四次方 {ns_fourth}")
    else:
        ns_fourth = legacy_specific_speed ** 4
        sources += ("沿用旧资料的产品标准比转数",)

    correction = data["specific_speed_correction"][str(1 if model.table == 4 else model.table)]
    ns_source = f"{STANDARD} 表{correction['table']} PDF{correction['pdf_page']}"
    lo, hi = correction["zero_interval"]
    if lo ** 4 <= ns_fourth <= hi ** 4:
        drop = Fraction(0)
        correction_source = f"{ns_source} 比转数 {lo}～{hi} 修正为零"
    else:
        for raw_ns, raw_drop in correction["points"].items():
            if Fraction(raw_ns) ** 4 == ns_fourth:
                break
        else:
            return SmallPumpAnnexBasis(
                None, "该比转数没有附录A的精确修正值，请提供经核实的规定机组效率。",
                (*sources, ns_source), digest,
            )
        drop = Fraction(raw_drop)
        correction_source = f"{ns_source} 比转数 {raw_ns} 修正 {raw_drop} 个百分点"
    sources += (correction_source, f"{STANDARD} 4.3.3：{motor.poles}极比转数计算转速 {speed_rpm} r/min",
                f"{STANDARD} PDF29 式(A.1)、式(A.2)")
    unit_loss = Fraction(2) if model.table == 3 else Fraction("1.5")
    eta = (Fraction(raw_efficiency) - drop) * motor.efficiency / 100 - unit_loss
    if model.table == 2 and half_open_impeller:
        eta -= 2
        sources += (f"{STANDARD} 4.3.3 a) 混流式半开式叶轮减2个百分点",)
    if model.internal_mount:
        eta -= 5
        sources += (f"{STANDARD} 4.3.3 b) 内装式减5个百分点",)
    if model.table == 3 and model.three_phase_dry and not model.lower_mount:
        eta -= 3
        sources += (f"{STANDARD} 4.3.3 c) 三相干式上泵式轴流减3个百分点",)
    if thrust_bearing:
        eta -= 2
        sources += (f"{STANDARD} 4.3.4 带推力盘的滑动轴承减2个百分点",)
    if not 0 < eta <= 100:
        return SmallPumpAnnexBasis(
            None, "按附录A数据和适用结构修正无法确定有效机组效率，请复核设备资料。", sources, digest
        )
    return SmallPumpAnnexBasis(eta, "", sources, digest)
