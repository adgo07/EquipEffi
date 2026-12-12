"""新建分析页的取数说明和录入提示。字段值仍由各输入契约解释。"""
from ..widgets.form_fields import field_caption


FAN = "GB 19761-2020"
BLOWER = "GB 28381-2026"
PUMP = "GB 32030-2022"
FURNACE = "GB/T 36561-2018"
CLIMATE_HELP = {
    "GB 19576-2019": "请从产品参数表查名义制冷量，即规定条件下的制冷能力。基站机组如需计算 COP，"
                     "制冷量和整机总输入功率须取自同一名义制冷工况。",
    "GB 37479-2019": "先从产品说明书确认是否为全新风机组。室内机静压取相对大气压的表压力。"
                     "全新风机组按试验报告填写名义制冷输入功率的修正值。",
    "GB 21454-2021": "请查整套机组对应的检测报告。水冷机组填写名义制冷输入功率的修正值。"
                    "EERmin 取仅运行一台制冷量最小的室内机并达到稳定制冷时的报告值。",
    "GB 29541-2013": "COP 表示每消耗一份电能可提供多少热量。循环加热且额定制热量达到 10 kW 时，"
                     "请查供货清单确认机组是否提供水泵。输入功率按检测报告的水泵计入口径填写。",
    "GB 19577-2024": "名义工况是标准规定的对比试验条件，请按检测报告核对。"
                    "整机输入功率以对应工况为准，计入报告规定的配套设备。额定低温制热功率按不含辅助电加热的值填写。",
}
METRIC_NAMES = {
    "SEER": "制冷季节能效比", "APF": "全年性能系数", "IPLV": "综合部分负荷性能系数",
    "AEER": "全年能效比", "COP": "性能系数", "EER": "制冷能效比",
    "EERmin": "最小负荷制冷能效比", "IPLV(C)": "制冷综合部分负荷性能系数",
    "HSPF": "制热季节性能系数", "-12℃ COP": "-12 ℃ 制热性能系数",
    "-20℃ COP": "-20 ℃ 制热性能系数", "COPc": "制冷性能系数",
    "COPh": "名义制热性能系数", "COPdh": "低温制热性能系数", "COPH": "制热性能系数",
    "COPI": "制冰性能系数", "CSPF": "制冷季节性能系数",
    "IPLVI": "制冰综合部分负荷性能系数", "ACOP": "全年性能系数",
    "ACCOP": "全年综合性能系数",
}
_CLIMATE_TYPES = {"category", "static_pressure_pa", "water_cooling_mode", "heat_source",
                  "unit_type", "heating_method", "with_pump", "design_condition"}
_CHILLER_METRICS = {"labelled_metric", "labelled_secondary_metric", "labelled_tertiary_metric"}


TAKE_DATA = {
    "GB 19576-2019": "从产品样本查室内机静压和名义制冷量。制冷量按 W 填，1 kW = 1000 W。",
    "GB 37479-2019": "从产品样本查室内机静压，从检测报告查对应型式的能效指标。制冷量按 W 填。",
    "GB 21454-2021": "从检测报告查整套机组的指标。制冷量、制热量按 W 填，低温性能须核对报告温度。",
    "GB 29541-2013": "从铭牌或性能表查名义制热量，从同一工况的报告查性能系数或制热输入功率。",
    "GB 19577-2024": "按产品说明书选型式。查报告时分清制冷、制热和低温制热工况，容量按 kW 填。",
    FAN: "从风机性能表或试验报告抄录同一最高效率点的数据。机号与叶轮公称外径可任选一项填写。",
    BLOWER: "从性能表或试验报告抄录同一保证点的数据。能效指标可照抄报告，或填齐所示计算参数。",
    PUMP: "从铭牌确认型号和结构，从产品性能表或检测报告取同一规定工况的流量、扬程和效率。",
    FURNACE: "从铭牌或设计资料确认设备类别，按所选项目从检测报告或同一统计期台账取数。",
}
TERM_HELP = {
    FAN: (
        "机号表示叶轮的名义尺寸。轮毂比是同一断面轮毂直径与叶轮直径的比。子午加速型取轮毂出口断面。\n"
        "比转速用于选取限值，由软件按资料计算。滞止压力也称全压；计算风机压力时，进、出口须同为表压或同为绝对压力。\n"
        "压缩性修正系数反映气体受压后密度变化的影响。无报告值时，可用同点的绝对滞止压力、气体等熵指数和叶轮机械输入功率计算。"
    ),
    BLOWER: (
        "保证点是技术协议或检测报告确认的性能工况。整机压比是排气绝对全压力与进气绝对全压力的比。\n"
        "多变效率反映压缩过程的效率；多变能量头和总能量头按报告所列单位质量能量填写。"
        "容积比能是单位实际输送体积的能耗；升压是进、出口压力差。"
    ),
    PUMP: (
        "规定工况指产品标准规定的流量、扬程工况。结构型式按铭牌型号和说明书核对，例如 QY、QS。\n"
        "保证点验收按检测报告的流量和扬程结论填写。1B、2B、1U、2U 是报告采用的验收等级代号。\n"
        "规定机组效率是比较基准，保留未扣除容差的原值。另从报告查待评机组的效率。"
        "缺少基准时，按页面提供的途径补齐资料。"
        "比转数效率修正量以百分点计，效率从 70% 增至 71% 即增加 1 个百分点。"
    ),
    FURNACE: (
        "电炉可比单耗的耗电量须按标准第 7.1.2 条注 3 的范围统计，排除保护气氛发生装置。"
        "折合重量采用同一统计期的合格工件，适用时可用资料辅助计算中的附录 A 折算。\n"
        "kgce/t 表示每吨产品耗用的千克标准煤。单位产品能耗与基准值须采用相同的计算范围、折算口径和单位。"
        "设备有供需双方约定的指标时，请查供货协议。"
    ),
}

_CLEAN_LABELS = {
    "fan_nominal_impeller_diameter_mm": "叶轮公称外径",
    "fan_total_pressure_pa": "最高效率点风机压力",
    "fan_inlet_stagnation_pressure_pa": "同点进口滞止压力",
    "fan_outlet_stagnation_pressure_pa": "同点出口滞止压力",
    "fan_gas_constant": "进口气体比气体常数",
    "fan_hub_diameter_mm": "轮毂直径",
    "small_pump_impeller_suction": "吸入方式",
    "specified_flow": "规定工况流量", "specified_head": "规定工况扬程",
    "head_at_rated_flow": "规定流量下实测扬程",
    "basis_standard_version": "效率资料使用的标准版次",
    "pump_basis_source": "机组基准效率来源",
    "pump_annex_efficiency_correction": "比转数效率修正量",
    "with_pump": "机组是否提供水泵",
    "equivalent_mass": "合格工件总折合重量",
    "idle_loss_ratio_percent": "空炉损耗功率比",
    "large_volume": "升温时间是否需供需双方商定？",
    "special_furnace": "是否为特大型或有特殊要求的电阻炉？",
    "hold_time": "保温时间",
}
FIELD_HELP = {
    "fan_total_pressure_pa": "无报告值时，可展开「试验报告与辅助计算参数」，填写同基准的进、出口滞止压力。",
    "fan_gas_constant": "按试验气体实际湿度取值。",
    "fan_hub_diameter_mm": "子午加速型填写轮毂出口直径，与同断面的叶轮直径配对。",
    "pump_variant": "请核对铭牌上的型号与产品说明书标明的结构。",
    "thrust_disc_sliding_bearing": "请按结构图或设备资料确认是否采用带推力盘的滑动轴承。",
    "small_pump_semi_open_impeller": "按样本或结构图确认，软件据此选择效率依据。",
    "actual": "按与工艺能耗基准值相同的统计范围、折算口径及单位填写。",
    "benchmark": "电加热按 GB/T 17358 取值；燃料加热按 GB/T 19944 取值。单位须与实际值一致。",
    "hold_time": "去氢处理填写每 100 mm 的保温小时数，其余填写小时数。",
    "process": "按工艺记录选择，可搜索工艺名称；需要补填实际温度时，页面会显示温度字段。",
    "piece_size": "按工艺资料中附录 A 折算所用的工件尺寸填写。",
    "idle_loss_ratio_percent": "有报告比值可直接填，也可改填实测的空炉损耗功率由软件计算。",
}
CHOICE_LABELS = {
    "炉型或7.2适用路径未核实": "无法确认适用评价项目",
    "其他已核实采用7.2的加热设备": "其他适用单位产品能耗评价的加热设备",
    "在规定名义工况范围内": "在名义工况范围内",
    "超出规定名义工况范围": "超出名义工况范围",
}
_FAN_SIZE = {"size_number", "fan_nominal_impeller_diameter_mm"}
_FAN_DENSITY = {"fan_inlet_density_kg_m3", "fan_peak_absolute_pa", "fan_stagnation_kelvin", "fan_gas_constant"}
_FAN_PRESSURE = {"fan_total_pressure_pa", "fan_inlet_stagnation_pressure_pa", "fan_outlet_stagnation_pressure_pa"}
_FAN_FACTOR = {"fan_compressibility_factor", "fan_peak_kappa", "fan_peak_input_power_kw", "fan_rotor_kw"}
_FAN_HUB = {"hub_ratio", "fan_hub_section", "fan_hub_diameter_mm", "fan_axial_impeller_diameter_mm"}
_BLOWER_RANGE = {"discharge_pressure", "pressure_ratio", "blower_inlet_absolute_pressure",
                  "blower_discharge_absolute_pressure"}
_FURNACE_REPORT = {"reported_consumption", "electricity", "equivalent_mass", "fuel", "fuel_heat", "fuel_volume"}


def term_help(code):
    if code not in CLIMATE_HELP:
        return TERM_HELP[code]
    guide = CLIMATE_HELP[code]
    if code != "GB 29541-2013":
        guide += "\nSEER 看制冷季，APF 看全年，IPLV 综合多个负荷点。请查报告同名指标，不能用单个工况的能效比代替。"
    return guide + "\n能效比值按原数填写，例如 3.2 W/W 填 3.2。"


def requirements(profile_id, key, values, point_alternatives):
    if profile_id.startswith("furnace_"):
        if profile_id in {"furnace_comparable_electric", "furnace_comparable_fuel"}:
            if key == "reported_consumption":
                return "也可由下方数据计算"
            if key in _FURNACE_REPORT:
                return "无报告单耗时填写"
            if key == "qualified_mass":
                return "无折合重量时填"
        if profile_id == "furnace_surface_rise" and key in {"shell_rise", "door_rise"}:
            return "各测点独立评价"
        if key in {"idle_loss_ratio_percent", "idle_power"}:
            return "任选一项填写"
        if key in {"loaded_volume_m3", "work_zone_volume_m3", "load_mass_kg", "rated_load_mass_kg"}:
            return "按所用装载率填写"
        return "必填"
    if profile_id.startswith("blower_"):
        if key in {"medium_use", "inlet_flow", "standard_flow", "pressure_rise", "inlet_temperature"}:
            return "必填"
        if key in _BLOWER_RANGE:
            return "表压、压比或绝对全压力一组"
        if key in {"polytropic_efficiency", "overall_efficiency", "specific_energy"}:
            return "也可由同点资料计算"
        if key in {"blower_mass_flow", "blower_outlet_m3s", "blower_outlet_density"}:
            return "质量流量或实际流量与密度一组"
        return "缺报告指标时必填"
    if "fan" in profile_id:
        if key in _FAN_SIZE:
            return "任选一项填写"
        if key in _FAN_DENSITY:
            return "密度或绝对压力、温度、气体常数一组"
        if key in _FAN_PRESSURE:
            return "风机压力或进出口滞止压力一组"
        if key in _FAN_HUB:
            return "轮毂比或叶轮结构与两项直径一组"
        if key in _FAN_FACTOR:
            return "按辅助计算需要填写"
        if key in {"fan_efficiency", "unit_efficiency"} and profile_id != "axial_fan":
            return "也可由同点资料计算"
        return "必填"
    if profile_id.startswith("submersible_"):
        if key in {"pump_variant", "rated_power", "pump_unit_efficiency"}:
            return "必填"
        if key == "basis_standard_version":
            return "选填"
        if key == "specified_unit_efficiency":
            return "按资料评价时必填" if profile_id in {"submersible_large", "submersible_sewage"} else "有基准效率资料时填写"
        if key in {"specified_head", "head_at_rated_flow"} and profile_id in {"submersible_large", "submersible_sewage"}:
            return "按扬程核对需要填写"
        return "按所用效率依据填写"
    if key == "with_pump":
        return "循环加热且额定制热量至少 10 kW 时必填"
    if key == "static_pressure_pa" and profile_id == "unitary_ac" and not values.get("category", "").startswith("普通"):
        return "选填"
    if key == "design_condition":
        return "未明确名义工况的型式须填写"
    if key in _CLIMATE_TYPES:
        return "必填"
    for metric, (capacity, power, capacity_required) in point_alternatives.items():
        if key == metric:
            return "也可由同点容量和输入功率计算"
        if key == power or (key == capacity and not capacity_required):
            return "未填对应能效指标时必填"
    return "必填"


def format_caption(profile_id, key, name, unit, values, point_alternatives):
    if key == "furnace":
        name = "设备类别（炉型）"
    elif key == "electricity" and profile_id == "furnace_comparable_electric":
        name = "统计期总耗电量"
    elif key == "reported_consumption":
        name = "电炉报告可比单耗" if profile_id == "furnace_comparable_electric" else "燃料炉报告可比单耗"
    else:
        name = _CLEAN_LABELS.get(key, name)
    if unit in {"同基准", "同实际值"}:
        unit = ""
    if key == "hold_time":
        unit = "h/100 mm" if values.get("process") == "去氢处理" else "h"
    if name in METRIC_NAMES:
        if key in _CHILLER_METRICS:
            unit = "Wh/Wh" if name in {"SEER", "APF", "CSPF", "HSPF"} else "W/W"
        name = f"{METRIC_NAMES[name]} {name}"
    elif key in _CHILLER_METRICS:
        name, _, suffix = name.partition("（")
        if suffix:
            unit = "kg/(kW·h)"
    return field_caption(name, unit, requirements(profile_id, key, values, point_alternatives))
