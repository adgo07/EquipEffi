"""GB/T 36561—2018 第7章分项评价及资料性附录A计算。"""

from decimal import Context, Decimal, InvalidOperation, ROUND_HALF_EVEN, localcontext
from fractions import Fraction
from functools import partial, wraps
from .grading_decisions import decision
from .reference_data import load_standard_data
import re


STANDARD = "GB/T 36561-2018"
NUMERIC_PROFILE = "EQUIPEFFI_FURNACE_EXACT_RATIONAL_V1"
SOURCE, _ = load_standard_data("gbt36561_2018_chapter7.json")
SOURCE_REFERENCE = "GB/T 36561—2018"
GRADES = ("一等", "二等", "三等")
ELECTRIC = "电加热"
FUEL = "燃料加热"
YES_NO = ("否", "是")
ISSUE_PREFIX = "EQP-STD-GBT36561-"
DECIMAL_TEXT = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]{1,4})?\Z")


class EvaluationProblem(ValueError):
    def __init__(self, reason, status="INSUFFICIENT_DATA", *, decision_outcome=None):
        self.status = status
        self.decision_outcome = decision_outcome
        super().__init__(reason)


def field(key, label, unit="", choices=()):
    return key, label, unit, tuple(choices)


def result(conclusion, reason, *references, **details):
    return {
        "conclusion": conclusion,
        "reason": reason,
        "references": (SOURCE_REFERENCE, *references),
        "numeric_profile": NUMERIC_PROFILE,
        **details,
    }


def indicator(*references):
    def decorate(evaluate):
        @wraps(evaluate)
        def run(values):
            applied = set()
            try:
                outcome = evaluate(values, applied)
            except EvaluationProblem as problem:
                outcome = result("无法判定", str(problem), *references, status=problem.status)
                if problem.decision_outcome:
                    outcome["decision_outcome"] = problem.decision_outcome
            if applied:
                outcome["decision_ids"] = sorted(applied)
            return outcome
        return run
    return decorate


def read_number(values, key, label, *, minimum=0, strictly_positive=False, maximum=None):
    text = str(values.get(key, "")).strip()
    if not text:
        raise EvaluationProblem(f"请填写{label}。")
    if len(text) > 150 or DECIMAL_TEXT.fullmatch(text) is None:
        raise EvaluationProblem(f"{label}须为有限十进制数。", "INVALID_INPUT")
    try:
        decimal = Decimal(text)
    except InvalidOperation:
        raise EvaluationProblem(f"{label}须为有限十进制数。", "INVALID_INPUT") from None
    if abs(decimal.adjusted()) > 300:
        raise EvaluationProblem(f"{label}的数量级超出可输入范围。", "INVALID_INPUT")
    number = Fraction(decimal)
    if strictly_positive and number <= 0:
        raise EvaluationProblem(f"{label}须大于0。", "INVALID_INPUT")
    if minimum is not None and number < minimum:
        raise EvaluationProblem(f"{label}须不小于{minimum}。", "INVALID_INPUT")
    if maximum is not None and number > maximum:
        raise EvaluationProblem(f"{label}须不大于{maximum}。", "INVALID_INPUT")
    return number


def read_choice(values, key, label, choices):
    value = str(values.get(key, "")).strip()
    if not value:
        raise EvaluationProblem(f"请选择{label}。")
    if value not in choices:
        raise EvaluationProblem(f"{label}的选项无效。", "INVALID_INPUT")
    return value


def labelled_value(number):
    # 算术和判级都使用精确有理数。仅数值展示使用此独立上下文。
    with localcontext(Context(prec=24, rounding=ROUND_HALF_EVEN)):
        return format((Decimal(number.numerator) / Decimal(number.denominator)).normalize(), "f")


def matches(specification, actual):
    if specification is None:
        return True
    operator = specification[0] if specification[0] in "<>≤≥" else ""
    limits = specification.removeprefix(operator).split("～")
    lower = Fraction(limits[0])
    if operator == "<":
        return actual < lower
    if operator == "≤":
        return actual <= lower
    if operator == ">":
        return actual > lower and (len(limits) == 1 or actual <= Fraction(limits[1]))
    if operator == "≥":
        return actual >= lower and (len(limits) == 1 or actual <= Fraction(limits[1]))
    return lower <= actual <= Fraction(limits[-1])


def grade(actual, thresholds, *, strict_first=False, exceed="超出三等限值"):
    if strict_first and actual == thresholds[0]:
        return "无法判定"
    for label, limit in zip(GRADES, thresholds, strict=True):
        if actual <= limit:
            return label
    return exceed


def formatted_limits(thresholds, unit, prefix="", *, strict_first=False):
    return {
        f"{prefix}{label}": f"{'<' if index == 0 and strict_first else '≤'}{labelled_value(Fraction(limit))} {unit}"
        for index, (label, limit) in enumerate(zip(GRADES, thresholds, strict=True))
    }


FUEL_FURNACES = ("辊底炉", "罩式炉")
FUEL_CHOICES = tuple(dict.fromkeys(row[0] for row in SOURCE["table_9"]))


def comparable_limits(values, heating, applied):
    choices = SOURCE["table_8"] if heating == ELECTRIC else FUEL_FURNACES
    kind = read_choice(values, "furnace", "炉型", choices)
    rows = SOURCE["table_8"][kind]
    if kind in FUEL_FURNACES:
        limits = next(limits for specification, limits in rows if specification == heating)
    elif rows[0][0] is None:
        limits = rows[0][1]
    else:
        if kind == "热处理电热浴炉":
            actual = read_number(values, "rated_temperature", "额定温度", strictly_positive=True)
        else:
            actual = read_number(values, "rated_power", "额定功率", strictly_positive=True)
        limits = next((limits for specification, limits in rows if matches(specification, actual)), None)
        if limits is None:
            reason = "该炉型的额定参数超出表8列示规格。"
            boundary = decision("D18")
            if kind == boundary["strict_power_furnace"] and actual == boundary["strict_power_kw"]:
                applied.add("D18")
                threshold = boundary["strict_power_kw"]
                raise EvaluationProblem(
                    f"表8台车炉要求额定功率>{threshold} kW，恰为{threshold} kW时该分项无法判定（{ISSUE_PREFIX}012）。",
                    decision_outcome="UNDETERMINED",
                )
            raise EvaluationProblem(reason, "OUT_OF_STANDARD_SCOPE")
    return limits, kind in SOURCE["table_8_strict_first_grade"]


def comparable_result(actual, limits, strict_first, unit, applied, *references, **details):
    conclusion = grade(actual, limits, strict_first=strict_first, exceed="等外")
    thresholds = formatted_limits(limits, unit, strict_first=strict_first)
    reason = f"按表8判定，可比单耗为 {labelled_value(actual)} {unit}。"
    if conclusion == "无法判定":
        applied.add("D18")
        reason += "该数值正好落在表8一等与二等均未包含的边界。"
        return result(
            conclusion, reason, *references, ISSUE_PREFIX + "012",
            thresholds=thresholds, status="INSUFFICIENT_DATA", decision_outcome="UNDETERMINED", **details,
        )
    if conclusion == "等外":
        details["decision_outcome"] = "NONCOMPLIANT"
    return result(conclusion, reason, *references, thresholds=thresholds, **details)


def reported_consumption(values):
    if str(values.get("reported_consumption", "")).strip():
        return read_number(values, "reported_consumption", "资料中的可比单耗", strictly_positive=True)
    return None


def comparable_assessment(reported, derived, limits, strict_first, unit, reference, applied):
    if reported is not None and derived is not None and reported != derived:
        raise EvaluationProblem("报告可比单耗与所填统计量计算值不一致，请核对单位、统计范围和资料。",
                                "INVALID_INPUT")
    outcome = comparable_result(reported if reported is not None else derived, limits, strict_first, unit, applied, reference)
    if reported is not None:
        outcome["reason"] = "按报告可比单耗评价。" + outcome["reason"]
    return outcome


def comparable_mass(values, applied, trace):
    if supplied(values, "equivalent_mass") or not supplied(values, "qualified_mass"):
        return read_number(values, "equivalent_mass", "合格工件总折合重量", strictly_positive=True), None
    appendix_kind = decision("D12")["mass_furnaces"].get(str(values.get("furnace", "")).strip())
    if not appendix_kind:
        raise EvaluationProblem("现有炉型无适用附录折算，请提供报告折合重量。")
    applied.add("D12")
    formula = MASS_FORMULAS[appendix_kind]
    mass = appendix_mass(formula, [values], applied=applied, trace=trace)
    return mass, formula


def supplied(values, key):
    value = values.get(key)
    return value is not None and bool(str(value).strip())


def annotate_appendix_mass(outcome, mass, formula, trace):
    if formula is not None:
        outcome["reason"] = f"按附录式({formula})计算折合重量 {labelled_value(mass)} t。" + "".join(trace) + outcome["reason"]
        outcome["references"] += (f"7.1.4，资料性附录式({formula})", ISSUE_PREFIX + "006")
        outcome["equivalent_mass"] = labelled_value(mass)
    return outcome


@indicator("7.1.1～7.1.2，式(1)，表8")
def evaluate_electric(values, applied):
    trace = []
    limits, strict_first = comparable_limits(values, ELECTRIC, applied)
    reported = reported_consumption(values)
    derived = None
    mass, formula = None, None
    if reported is None or all(supplied(values, key) for key in ("electricity", "equivalent_mass")):
        energy = read_number(values, "electricity", "按7.1.2注3统计的耗电量", strictly_positive=True)
        mass, formula = comparable_mass(values, applied, trace)
        applied.add("D12")
        derived = energy / mass
    outcome = comparable_assessment(reported, derived, limits, strict_first, "kW·h/t", "7.1.1～7.1.2，式(1)，表8", applied)
    if derived is not None:
        outcome["reason"] = "耗电量采用7.1.2注3的统计边界，排除保护气氛发生装置。" + outcome["reason"]
    return annotate_appendix_mass(outcome, mass, formula, trace)


def fuel_factor(fuel, heat, applied):
    rows = [row for row in SOURCE["table_9"] if row[0] == fuel]
    matching = [row for row in rows if row[1] <= heat <= row[2]]
    if not matching:
        raise EvaluationProblem("低位发热值超出所选燃料在表9的范围。", "OUT_OF_STANDARD_SCOPE")
    policy = decision("D11")
    if fuel == policy["fuel"]:
        applied.add("D11")
        first = next((row for row in matching if row[1:3] == policy["first_row_kj_m3"]), None)
        if first is not None:
            return Fraction(first[-1])
        raise EvaluationProblem(
            "表9第二个发生炉煤气区间的下限与括号内热值不一致。"
            f"该燃料系数资料不足（{ISSUE_PREFIX}002）。"
        )
    return Fraction(matching[0][-1])


@indicator("7.1.1、7.1.3，式(2)，表8～9")
def evaluate_fuel(values, applied):
    trace = []
    limits, strict_first = comparable_limits(values, FUEL, applied)
    reported = reported_consumption(values)
    derived = None
    mass, formula = None, None
    if reported is None or all(supplied(values, key) for key in ("fuel", "fuel_heat", "fuel_volume", "equivalent_mass")):
        fuel = read_choice(values, "fuel", "燃料", FUEL_CHOICES)
        heat = read_number(values, "fuel_heat", "体积低位发热值", strictly_positive=True)
        quantity = read_number(values, "fuel_volume", "统计期燃料体积", strictly_positive=True)
        mass, formula = comparable_mass(values, applied, trace)
        factor = fuel_factor(fuel, heat, applied)
        derived = heat * quantity * factor / (29308 * mass)
    outcome = comparable_assessment(reported, derived, limits, strict_first, "kgce/t", "7.1.1、7.1.3，式(2)，表8", applied)
    return annotate_appendix_mass(outcome, mass, formula, trace)


LEGACY_UNKNOWN_ENERGY_KIND = "表8所列或路由未核实的炉型"
UNKNOWN_ENERGY_KIND = "炉型或7.2适用路径未核实"
LEGACY_PRODUCT_ENERGY_KINDS = ("真空热处理炉", "感应加热设备", "其他已核实采用7.2的加热设备", LEGACY_UNKNOWN_ENERGY_KIND)
PRODUCT_ENERGY_KINDS = (*LEGACY_PRODUCT_ENERGY_KINDS[:-1], UNKNOWN_ENERGY_KIND, *SOURCE["table_8"])
ENERGY_REFERENCES = {ELECTRIC: "GB/T 17358", FUEL: "GB/T 19944"}


@indicator("7.2", "GB/T 17358 / GB/T 19944")
def evaluate_product_energy(values, applied):
    kind = read_choice(values, "furnace", "设备类别", (*PRODUCT_ENERGY_KINDS, LEGACY_UNKNOWN_ENERGY_KIND))
    if kind in SOURCE["table_8"]:
        applied.add("D10")
        return result("不适用", "该炉型列于表8，按第7.1条评价可比单耗。", "7.2，表8", ISSUE_PREFIX + "001",
                      status="OUT_OF_STANDARD_SCOPE", decision_outcome="NOT_APPLICABLE")
    if kind in (UNKNOWN_ENERGY_KIND, LEGACY_UNKNOWN_ENERGY_KIND):
        applied.add("D10")
        raise EvaluationProblem(
            f"现有资料无法确认该设备是否适用第7.2条，请核实设备类别（{ISSUE_PREFIX}001）。"
        )
    heating = read_choice(values, "heating", "加热方式", ENERGY_REFERENCES)
    reference = ENERGY_REFERENCES[heating]
    measured = read_number(values, "actual", "实际单位产品能耗", strictly_positive=True)
    limit = read_number(values, "benchmark", "同单位综合工艺能耗基准值", strictly_positive=True)
    conclusion = "符合" if measured <= limit else "不符合"
    reason = f"实际单位产品能耗与按 {reference} 确定的同单位基准值比较。"
    metric = "综合工艺能耗基准值"
    return result(conclusion, reason, "7.2", reference,
                  thresholds={metric: f"≤{labelled_value(limit)}"}, exact_thresholds={metric: str(limit)})


@indicator("7.3，表10", "GB/T 30839.4", "GB/T 10066.4")
def evaluate_surface_rise(values, _applied):
    kind = read_choice(values, "furnace", "炉型", SOURCE["table_10"])
    temperature = read_number(values, "rated_temperature", "额定温度", strictly_positive=True)
    rows = SOURCE["table_10"][kind]
    limits = next(((shell, door) for specification, shell, door in rows if matches(specification, temperature)), None)
    if limits is None:
        raise EvaluationProblem("表10没有该炉型、额定温度的限值，需提供相应能耗分等标准。", "OUT_OF_STANDARD_SCOPE")
    measures = (("shell_rise", "炉壳温升"), ("door_rise", "炉门或炉盖温升"))
    determinations = []
    thresholds = {}
    for (key, label), part_limits in zip(measures, limits, strict=True):
        thresholds.update(formatted_limits(part_limits, "℃", label))
        if str(values.get(key, "")).strip():
            actual = read_number(values, key, label)
            determinations.append(f"{label}：{grade(actual, part_limits)}")
        else:
            determinations.append(f"{label}：资料不足")
    if all(part.endswith("资料不足") for part in determinations):
        raise EvaluationProblem("请提供炉壳、炉门或炉盖的温升资料。")
    return result(
        "；".join(determinations), "按表10对两个测点分别比较。",
        "7.3，表10", "GB/T 30839.4", "GB/T 10066.4", thresholds=thresholds,
    )


@indicator("7.4，表11", "GB/T 15318", "GB/T 10066.4")
def evaluate_heatup_time(values, applied):
    kind = read_choice(values, "furnace", "炉型", SOURCE["table_11"])
    negotiated = read_choice(values, "large_volume", "是否为需供需商定的较大容积炉", YES_NO)
    if negotiated == "是":
        raise EvaluationProblem("表11注要求这类炉的空炉升温时间由供需双方商定。")
    actual = read_number(values, "heatup_time", "空炉升温时间", strictly_positive=True)
    kinds = SOURCE["table_11"][kind]
    if "" in kinds:
        candidates = [Fraction(kinds[""][0][1])]
    else:
        temperature = read_number(values, "rated_temperature", "额定温度", strictly_positive=True)
        volume = read_number(values, "heated_volume", "有效加热容积", strictly_positive=True)
        rows = next((rows for nominal, rows in kinds.items() if temperature == Fraction(nominal)), ())
        # 表11源行按容积从小到大排列。
        candidates = [Fraction(limit) for specification, limit in rows if matches(specification, volume)]
    if not candidates:
        raise EvaluationProblem("该设备的额定温度或有效加热容积无表11限值。", "OUT_OF_STANDARD_SCOPE")
    reason = "按照表11上限比较空炉升温时间。"
    if len(set(candidates)) > 1:
        if decision("D16")["volume_shared_endpoint"] != "smaller_band":
            raise RuntimeError("不支持的表11共享端点判定规则。")
        applied.add("D16")
        reason = "容积位于表11共享端点，按较小容积档的上限比较。"
    limit = candidates[0]
    return result(
        "符合" if actual <= limit else "不符合", reason,
        "7.4，表11", "GB/T 15318", "GB/T 10066.4", thresholds={"升温时间": f"≤{labelled_value(limit)} h"},
    )


@indicator("7.5，表12及续表", "GB/T 30839.4", "GB/T 10066.4")
def evaluate_idle_loss(values, applied):
    kind = read_choice(values, "furnace", "炉型", SOURCE["table_12"])
    special = read_choice(values, "special_furnace", "是否为特大型或有特殊要求的电阻炉", YES_NO)
    if special == "是":
        raise EvaluationProblem("表12注2要求该类电阻炉的空炉损耗比由供需双方商定。")
    rated = read_number(values, "rated_power", "额定功率", strictly_positive=True)
    temperature = read_number(values, "rated_temperature", "额定温度", strictly_positive=True)
    limits = next((limits for specification, limits in SOURCE["table_12"][kind] if matches(specification, rated)), None)
    if limits is None:
        raise EvaluationProblem("该炉型的额定功率不在表12列示规格内。", "OUT_OF_STANDARD_SCOPE")
    policy = decision("D13")
    factor = None
    if temperature < policy["lower_temperature"]:
        factor = policy["lower_factor"]
    elif temperature > policy["upper_temperature"]:
        factor = policy["upper_factor"]
    elif temperature != policy["reference_temperature"]:
        raise EvaluationProblem("该额定温度不触发表12注1修正，表12明示额定温度为950℃。", "OUT_OF_STANDARD_SCOPE")
    has_power = bool(str(values.get("idle_power", "")).strip())
    has_ratio = bool(str(values.get("idle_loss_ratio_percent", "")).strip())
    if not has_power and not has_ratio:
        raise EvaluationProblem("请填写空炉损耗功率或检验报告中的空炉损耗功率比。")
    if has_power:
        power = read_number(values, "idle_power", "空炉损耗功率")
        actual = power * 100 / rated
        reason = f"实测空炉损耗功率与额定功率之比为 {labelled_value(actual)}%。"
    if has_ratio:
        reported = read_number(values, "idle_loss_ratio_percent", "空炉损耗功率比")
        if has_power and reported != actual:
            raise EvaluationProblem("检验报告比值与功率计算值不一致，请按有依据的口径择一填写。", "INVALID_INPUT")
        actual = reported
        reason = f"检验报告给出的空炉损耗功率比为 {labelled_value(actual)}%。"
    if factor is not None:
        limits = [Fraction(limit) * Fraction(factor) for limit in limits]
        applied.add("D13")
        reason += f"按表12注1将各等级限值乘以 {factor}，用已填比值评价。"
    conclusion = grade(actual, limits)
    outcome = result(conclusion, reason, "7.5，表12及续表", "GB/T 30839.4", "GB/T 10066.4",
                     thresholds=formatted_limits(limits, "%"))
    if conclusion == "超出三等限值":
        outcome["decision_outcome"] = "NONCOMPLIANT"
    return outcome




BEARING_FACTORS = {"小型轴承内外套": "1.4", "大、中型轴承内外套": "1.6", "其他件": "1.0"}
EQUIPMENT_FACTORS = {"单台": "1", "引进国外成套机组": "1.2", "其他机组": "1.1"}
MASS_FORMULAS = {
    "传送/震底/推送/滚筒连续电阻炉": "A.1",
    "箱式多用炉": "A.2",
    "中温井式炉": "A.4",
    "井式回火炉": "A.5",
    "井式气体渗碳（氮）炉": "A.6",
    "箱式/台车式电阻炉": "A.7",
    "辊底式炉": "A.8",
    "罩式炉": "A.9",
    "电热浴炉": "A.10",
}
MASS_PROCESSES = {
    "A.1": SOURCE["table_a1"],
    "A.2": SOURCE["table_a2"],
    "A.4": SOURCE["table_a5"],
    "A.5": SOURCE["table_a6"]["process"],
    "A.6": SOURCE["table_a7"],
    "A.7": SOURCE["table_a8"],
    "A.8": SOURCE["table_a10"],
    "A.9": SOURCE["table_a11"],
}
MATERIALS = tuple(dict.fromkeys(
    material
    for table in ("table_a8", "table_a11")
    for material in SOURCE[table]["等温退火、球化退火"]
))
MASS_PROCESS_CHOICES = tuple(dict.fromkeys(
    process for choices in MASS_PROCESSES.values() for process in choices
))


PERCENTAGE_INPUTS = {
    "loading_volume": ("装载容积占比", "loaded_volume_m3", "工件装载容积", "work_zone_volume_m3", "炉子工作空间容积", "m³"),
    "loading_weight": ("额定装载重量占比", "load_mass_kg", "实际装载重量", "rated_load_mass_kg", "额定装载重量", "kg"),
    "heated_fraction": ("加热部分重量占比", "heated_piece_mass_kg", "单件加热部分重量", "piece_weight", "工件单件重", "kg"),
}


def mass_percentage(values, key, formula, trace):
    label, part, part_label, whole, whole_label, unit = PERCENTAGE_INPUTS[key]
    heated = key == "heated_fraction"
    has_base = supplied(values, part) or (not heated and supplied(values, whole))
    if not has_base and supplied(values, key):
        return read_number(values, key, label, strictly_positive=heated, maximum=100)
    numerator = read_number(values, part, part_label, strictly_positive=heated)
    denominator = read_number(values, whole, whole_label, strictly_positive=True)
    percent = 100 * numerator / denominator
    if percent > 100:
        raise EvaluationProblem(f"{part_label}超过{whole_label}，请核对同一批次或同一工件的资料。", "INVALID_INPUT")
    if supplied(values, key) and read_number(values, key, label, maximum=100) != percent:
        raise EvaluationProblem(f"{label}与基础参数算出的占比不一致。", "INVALID_INPUT")
    trace.append(f"按附录式({formula})的{label}条件，{part_label} {values[part]} {unit} ÷ "
                 f"{whole_label} {values[whole]} {unit} × 100%，占比约 {labelled_value(percent)}%。")
    return percent


def load_factor(values, weight_limit, adjusted_factor, formula, trace):
    volume = mass_percentage(values, "loading_volume", formula, trace)
    weight = mass_percentage(values, "loading_weight", formula, trace)
    return Fraction(adjusted_factor) if volume >= 75 and weight < weight_limit else Fraction(1)


def workshop_factor(values):
    workshops = SOURCE["table_a9"]
    return Fraction(workshops[read_choice(values, "workshop", "车间类别", workshops)])


def temperature_factor(values, rows, *, formula=None, process=None, applied=None):
    temperature = read_number(values, "process_temperature", "工艺或回火温度", strictly_positive=True)
    policy = decision("D15")
    if (formula in policy["formulas"] and process in policy["processes"]
            and temperature == policy["temperature"]):
        applied.add("D15")
        raise EvaluationProblem(
            f"{policy['temperature']}℃未被表A.8或表A.11对应工艺区间覆盖（{ISSUE_PREFIX}005）。"
        )
    return select_factor(temperature, rows)


def select_factor(value, rows):
    factors = [factor for specification, factor in rows if matches(specification, value)]
    if len(factors) != 1:
        raise EvaluationProblem("输入未能唯一对应资料性附录A中的系数。")
    return Fraction(factors[0])


def principal_factor(values, formula, process, applied):
    factor = MASS_PROCESSES[formula][process]
    if isinstance(factor, str):
        return Fraction(factor)
    if isinstance(factor, dict):
        material = read_choice(values, "material", "工件材质", factor)
        if factor[material] is None:
            applied.add("D19")
            raise EvaluationProblem(f"表A.11该工艺的合金钢系数格为空白（{ISSUE_PREFIX}013）。")
        return Fraction(factor[material])
    if formula == "A.4":
        hours = read_number(values, "hold_time", "退火保温时间", strictly_positive=True)
        band = decision("D14")["specific_band"]
        if matches(band, hours):
            applied.add("D14")
            return select_factor(hours, [row for row in factor if row[0] == band])
        return select_factor(hours, factor)
    if formula == "A.9" and process == "去氢处理":
        qualifier = read_choice(values, "first_large_forging_heat", "大型锻件的第一热处理", YES_NO)
        if qualifier == "否":
            raise EvaluationProblem("表A.11的去氢处理系数只适用于大型锻件的第一热处理。", "OUT_OF_STANDARD_SCOPE")
        hours = read_number(values, "hold_time", "去氢保温时间", strictly_positive=True)
        return select_factor(hours, factor)
    return temperature_factor(values, factor, formula=formula, process=process, applied=applied)


def multipurpose_factors(values, process, applied):
    if process == decision("D17")["process"]:
        applied.add("D17")
        raise EvaluationProblem(f"表A.3未给光亮淬火的渗层系数（{ISSUE_PREFIX}010）。")
    depth = read_number(values, "case_depth", "渗层深度", strictly_positive=True)
    mass = read_number(values, "piece_weight", "工件单件重", strictly_positive=True)
    policy = decision("D16")
    lower, upper = map(Fraction, policy["mass_interval_kg"])
    k8 = select_factor(depth, SOURCE["table_a3"][process])
    printed_band = policy["printed_mass_band"]
    if lower <= mass <= upper:
        applied.add("D16")
        k9 = next(Fraction(factor) for band, factor in SOURCE["table_a4"] if band == printed_band)
        return k8, k9
    valid_rows = [row for row in SOURCE["table_a4"] if row[0] != printed_band]
    return k8, select_factor(mass, valid_rows)


def nitriding_factor(values, process):
    k1, k8 = SOURCE["table_a7"][process]
    if k8 == "δ":
        k8 = read_number(values, "case_depth", "气体渗碳渗层深度", strictly_positive=True)
    elif isinstance(k8, list):
        depth = read_number(values, "case_depth", "气体渗氮渗层深度", strictly_positive=True)
        k8 = select_factor(depth, k8)
    return Fraction(k1) * Fraction(k8)


def appendix_mass_group(values, formula, applied, trace):
    mass = read_number(values, "qualified_mass", "合格工件实际重量", strictly_positive=True)
    if formula == "A.10":
        unit_mass = read_number(values, "piece_weight", "工件单件重", strictly_positive=True)
        heated = mass_percentage(values, "heated_fraction", formula, trace)
        return mass * (1 if heated >= 50 else Fraction("0.5")) * (Fraction("1.2") if unit_mass <= Fraction("0.3") else 1) * workshop_factor(values)

    process = read_choice(values, "process", "热处理工艺", MASS_PROCESSES[formula])
    if formula == "A.6":
        return mass * nitriding_factor(values, process)
    k1 = principal_factor(values, formula, process, applied)
    if formula == "A.1":
        bearing = read_choice(values, "workpiece_type", "工件品种", BEARING_FACTORS)
        equipment = read_choice(values, "equipment", "设备类型", EQUIPMENT_FACTORS)
        return mass * k1 * Fraction(BEARING_FACTORS[bearing]) * Fraction(EQUIPMENT_FACTORS[equipment])
    if formula == "A.2":
        k8, k9 = multipurpose_factors(values, process, applied)
        return mass * k1 * k8 * k9
    if formula == "A.8":
        auxiliary = read_choice(values, "auxiliary", "是否同炉完成前后清洗等辅助工序", YES_NO)
        return mass * k1 * load_factor(values, 50, "1.3", formula, trace) * (Fraction("1.25") if auxiliary == "是" else 1)
    k5 = load_factor(values, 30, "1.5", formula, trace)
    if formula == "A.4":
        return mass * k1 * k5
    if formula == "A.5":
        return mass * k1 * k5 * temperature_factor(values, SOURCE["table_a6"]["temperature"])
    k10 = workshop_factor(values)
    if formula == "A.7":
        return mass * k1 * k5 * k10
    dimension = read_number(values, "piece_size", "计算工件尺寸", strictly_positive=True)
    k4 = select_factor(dimension, SOURCE["table_a12"])
    # A.9 的 K5、K10 位于求和之外，跨组只能使用统一的系数。
    return mass * (k1 + k4), k5, k10


def appendix_mass(formula, groups, *, applied=None, trace=None):
    """返回折合重量；groups 为同一炉的合格工件组，按工艺和折算条件分组。"""
    if not groups:
        raise EvaluationProblem("请至少提供一组合格工件。")
    applied = set() if applied is None else applied
    trace = [] if trace is None else trace
    contributions = [appendix_mass_group(values, formula, applied, trace) for values in groups]
    if formula != "A.9":
        return sum(contributions)
    factors = {(k5, k10) for _, k5, k10 in contributions}
    if len(factors) != 1:
        raise EvaluationProblem("式(A.9)的求和外系数必须统一，现有工件组资料无法给出统一系数。")
    k5, k10 = factors.pop()
    return sum(contribution for contribution, _, _ in contributions) * k5 * k10


@indicator("7.1.4，资料性附录A")
def evaluate_equivalent_mass(values, applied):
    kind = read_choice(values, "furnace", "折合重量适用炉型", MASS_FORMULAS)
    formula = MASS_FORMULAS[kind]
    trace = []
    mass = appendix_mass(formula, [values], applied=applied, trace=trace)
    reason = f"按资料性附录式({formula})计算该组合格工件，折合重量为 {labelled_value(mass)} t。"
    references = [f"7.1.4，资料性附录式({formula})"]
    if formula == "A.9":
        references.append(ISSUE_PREFIX + "006")
    return result("已计算折合重量", reason + "".join(trace), *references, equivalent_mass=labelled_value(mass))


def formula_3_mass(groups):
    """按7.1.4式(3)使用调用方给定的全部适用系数，支持多个合格工件组。"""
    if not groups:
        raise EvaluationProblem("请至少提供一组合格工件。")
    total = Fraction(0)
    for values in groups:
        group_mass = read_number(values, "qualified_mass", "合格工件实际重量", strictly_positive=True)
        for index in range(1, 13):
            group_mass *= read_number(values, f"k{index}", f"K{index}系数")
        total += group_mass
    if total <= 0:
        raise EvaluationProblem("按已提供的系数折合后总重量须大于0。", "INVALID_INPUT")
    return total


ENERGY_FUEL_MODES = ("无燃料", "按体积计量", "按质量计量")


@indicator("7.1.2 注3，资料性附录A.3", ISSUE_PREFIX + "006")
def evaluate_appendix_energy(values, applied):
    measured = read_number(values, "electricity", "统计期实测耗电量")
    station = read_choice(values, "unmetered_atmosphere", "气氛站供气且发生装置无法单独计量", YES_NO)
    fuel = read_choice(values, "fuel_mode", "燃料计量方式", ENERGY_FUEL_MODES)
    if station == "是":
        measured *= Fraction("1.15")
        applied.add("D12")
    if fuel != "无燃料":
        denominator = "m³" if fuel == "按体积计量" else "kg"
        heat = read_number(values, "fuel_heat", f"燃料低位发热值（kJ/{denominator}）", strictly_positive=True)
        quantity = read_number(values, "fuel_quantity", f"统计期燃料耗量（{denominator}）", strictly_positive=True)
        measured += Fraction("0.7") * heat * quantity / 3600
    if measured <= 0:
        raise EvaluationProblem("统计期总耗能量须大于0。", "INVALID_INPUT")
    reason = f"按资料性附录式(A.3)计算总耗能量 {labelled_value(measured)} kW·h。"
    reason += "用于附录耗能展示。第7.1.2条可比单耗采用正文注3的耗电统计边界。"
    return result(
        "已计算附录总耗能量", reason, "7.1.2 注3，资料性附录A.3", ISSUE_PREFIX + "006",
        energy=labelled_value(measured),
    )


def electric_fields(values):
    kind = values.get("furnace")
    fields = ["furnace", "reported_consumption"]
    alternative = ("electricity", "equivalent_mass")
    if not supplied(values, "reported_consumption") or any(supplied(values, key) for key in alternative):
        fields.extend(alternative)
    if not supplied(values, "reported_consumption"):
        fields.extend(comparable_mass_fields(values))
    if kind == "热处理电热浴炉":
        fields.append("rated_temperature")
    elif kind in SOURCE["table_8"] and kind not in FUEL_FURNACES and SOURCE["table_8"][kind][0][0] is not None:
        fields.append("rated_power")
    return fields


def fuel_fields(values):
    fields = ["furnace", "reported_consumption"]
    alternative = ("fuel", "fuel_heat", "fuel_volume", "equivalent_mass")
    if not supplied(values, "reported_consumption") or any(supplied(values, key) for key in alternative):
        fields.extend(alternative)
    if not supplied(values, "reported_consumption"):
        fields.extend(comparable_mass_fields(values))
    return fields


def product_energy_fields(values):
    kind = values.get("furnace")
    if kind in SOURCE["table_8"] or kind in (UNKNOWN_ENERGY_KIND, LEGACY_UNKNOWN_ENERGY_KIND):
        return ("furnace",)
    return "furnace", "heating", "actual", "benchmark"


def heatup_fields(values):
    fields = ["furnace", "large_volume"]
    if values.get("large_volume") != "是":
        fields.append("heatup_time")
        if values.get("furnace") in SOURCE["table_11"] and values["furnace"] != "底装料立式多用炉":
            fields.extend(("rated_temperature", "heated_volume"))
    return fields


def idle_fields(values):
    fields = ["furnace", "special_furnace"]
    if values.get("special_furnace") != "是":
        fields.extend(("rated_power", "rated_temperature", "idle_loss_ratio_percent"))
        if not supplied(values, "idle_loss_ratio_percent") or supplied(values, "idle_power"):
            fields.append("idle_power")
    return fields


LOAD_INPUT_FIELDS = ("loaded_volume_m3", "work_zone_volume_m3", "load_mass_kg", "rated_load_mass_kg")
MASS_FIELDS_BY_FORMULA = {
    "A.1": ("workpiece_type", "equipment"),
    "A.2": (),
    "A.4": LOAD_INPUT_FIELDS,
    "A.5": (*LOAD_INPUT_FIELDS, "process_temperature"),
    "A.6": (),
    "A.7": (*LOAD_INPUT_FIELDS, "workshop"),
    "A.8": (*LOAD_INPUT_FIELDS, "auxiliary"),
    "A.9": (*LOAD_INPUT_FIELDS, "workshop", "piece_size"),
    "A.10": ("piece_weight", "heated_piece_mass_kg", "workshop"),
}


def mass_fields(values):
    fields = ["furnace", "qualified_mass"]
    formula = MASS_FORMULAS.get(values.get("furnace"))
    if formula is None:
        return fields
    fields.extend(MASS_FIELDS_BY_FORMULA[formula])
    if formula == "A.10":
        return fields
    fields.append("process")
    process = values.get("process")
    if formula == "A.2":
        if process in ("渗碳", "碳氮共渗"):
            fields.extend(("case_depth", "piece_weight"))
        return fields
    if formula == "A.6":
        if process in ("气体渗碳", "气体渗氮"):
            fields.append("case_depth")
        return fields
    factor = MASS_PROCESSES[formula].get(process)
    if isinstance(factor, dict):
        fields.append("material")
    elif formula == "A.9" and process == "去氢处理":
        fields.extend(("first_large_forging_heat", "hold_time"))
    elif formula == "A.4" and process == "退火":
        fields.append("hold_time")
    elif isinstance(factor, list):
        fields.append("process_temperature")
    return fields


def comparable_mass_fields(values):
    if supplied(values, "equivalent_mass"):
        return ()
    kind = decision("D12")["mass_furnaces"].get(values.get("furnace"))
    if not kind:
        return ()
    if not supplied(values, "qualified_mass"):
        return ("qualified_mass",)
    return mass_fields(values | {"furnace": kind})[1:]


def appendix_energy_fields(values):
    fields = ["electricity", "unmetered_atmosphere", "fuel_mode"]
    if values.get("fuel_mode") in ENERGY_FUEL_MODES[1:]:
        fields.extend(("fuel_heat", "fuel_quantity"))
    return fields


def _validation_fields(profile_id, values):
    profile = PROFILES[profile_id]
    visible = profile.get("visible_fields")
    if visible is None or ("furnace" in values and not values["furnace"]):
        active = set(values)
    else:
        active = set(visible(values))
    if profile_id == "furnace_equivalent_mass" and not values["process"]:
        formula = MASS_FORMULAS.get(values["furnace"])
        for process in MASS_PROCESSES.get(formula, ()):
            active.update(mass_fields(values | {"process": process}))
    if values.get("reported_consumption"):
        # A complete set of independent statistics can check a report.
        # A partial alternate input path has no effect on that report.
        keys = (("electricity", "equivalent_mass") if profile_id == "furnace_comparable_electric"
                else ("fuel", "fuel_heat", "fuel_volume", "equivalent_mass"))
        if all(values[key] for key in keys):
            active.update(keys)
        else:
            active.difference_update(keys)
    if profile_id == "furnace_idle_loss" and values["special_furnace"] != "是":
        active.add("idle_power")
    return active


def _validate_number(profile_id, values, field_definition):
    key, label, _, _ = field_definition
    nonnegative = key in {
        "shell_rise", "door_rise", "idle_power", "idle_loss_ratio_percent", "loading_volume", "loading_weight",
        "loaded_volume_m3", "load_mass_kg",
    } or (key == "electricity" and profile_id == "furnace_appendix_energy")
    maximum = 100 if key in {"loading_volume", "loading_weight", "heated_fraction"} else None
    try:
        read_number(values, key, label, strictly_positive=not nonnegative, maximum=maximum)
    except EvaluationProblem as problem:
        return str(problem)
    return None


def profile(label, evaluator, *fields):
    return {"standard": STANDARD, "label": label, "fields": fields, "evaluate": evaluator}


RATED_POWER = field("rated_power", "额定功率", "kW")
RATED_TEMPERATURE = field("rated_temperature", "额定温度", "℃")
EQUIVALENT_MASS = field("equivalent_mass", "合格工件总折合重量（按已确认口径）", "t")
ELECTRICITY = field("electricity", "统计期总耗电量（按7.1.2边界）", "kW·h")

PROFILES = {
    "furnace_comparable_electric": profile(
        "电加热炉可比单耗", evaluate_electric,
        field("furnace", "炉型", choices=SOURCE["table_8"]),
        RATED_POWER, RATED_TEMPERATURE,
        field("reported_consumption", "报告可比单耗", "kW·h/t"), ELECTRICITY, EQUIVALENT_MASS,
    ),
    "furnace_comparable_fuel": profile(
        "燃料加热炉可比单耗", evaluate_fuel,
        field("furnace", "炉型", choices=FUEL_FURNACES),
        field("reported_consumption", "报告可比单耗", "kgce/t"),
        field("fuel", "燃料", choices=FUEL_CHOICES),
        field("fuel_heat", "体积低位发热值", "kJ/m³"),
        field("fuel_volume", "统计期燃料体积", "m³"),
        EQUIVALENT_MASS,
    ),
    "furnace_product_energy": profile(
        "单位产品能耗", evaluate_product_energy,
        field("furnace", "设备类别", choices=PRODUCT_ENERGY_KINDS),
        field("heating", "加热方式", choices=ENERGY_REFERENCES),
        field("actual", "实际单位产品能耗", "同基准"),
        field("benchmark", "综合工艺能耗基准值", "同实际值"),
    ),
    "furnace_surface_rise": profile(
        "炉体表面温升", evaluate_surface_rise,
        field("furnace", "炉型", choices=SOURCE["table_10"]), RATED_TEMPERATURE,
        field("shell_rise", "炉壳温升", "℃"), field("door_rise", "炉门或炉盖温升", "℃"),
    ),
    "furnace_heatup_time": profile(
        "空炉升温时间", evaluate_heatup_time,
        field("furnace", "炉型", choices=SOURCE["table_11"]),
        RATED_TEMPERATURE, field("heated_volume", "有效加热容积", "m³"),
        field("large_volume", "需供需商定的较大容积炉", choices=YES_NO),
        field("heatup_time", "实测空炉升温时间", "h"),
    ),
    "furnace_idle_loss": profile(
        "空炉损耗功率比", evaluate_idle_loss,
        field("furnace", "炉型", choices=SOURCE["table_12"]),
        RATED_POWER, RATED_TEMPERATURE,
        field("idle_loss_ratio_percent", "空炉损耗功率比（与损耗功率择一）", "%"),
        field("idle_power", "空炉损耗功率", "kW"),
        field("special_furnace", "特大型或有特殊要求的电阻炉", choices=YES_NO),
    ),
    "furnace_equivalent_mass": profile(
        "合格工件折合重量（附录A）", evaluate_equivalent_mass,
        field("furnace", "折算适用炉型", choices=MASS_FORMULAS),
        field("qualified_mass", "同类合格工件实际重量", "t"),
        field("process", "工艺", choices=MASS_PROCESS_CHOICES),
        field("process_temperature", "工艺或回火温度", "℃"),
        field("hold_time", "保温时间（去氢处理填h/100mm，其余填h）"),
        field("workpiece_type", "工件品种", choices=BEARING_FACTORS),
        field("equipment", "设备类型", choices=EQUIPMENT_FACTORS),
        field("material", "工件材质", choices=MATERIALS),
        field("case_depth", "渗层深度", "mm"), field("piece_weight", "工件单件重", "kg"),
        field("loading_volume", "装载容积占比", "%"), field("loading_weight", "额定装载重量占比", "%"),
        field("workshop", "车间类别", choices=SOURCE["table_a9"]),
        field("auxiliary", "同炉完成前后清洗等辅助工序", choices=YES_NO),
        field("piece_size", "计算工件尺寸", "mm"),
        field("first_large_forging_heat", "大型锻件的第一热处理", choices=YES_NO),
        field("heated_fraction", "加热部分重量占比", "%"),
        field("loaded_volume_m3", "工件装载容积", "m³"),
        field("work_zone_volume_m3", "炉子工作空间容积", "m³"),
        field("load_mass_kg", "实际装载重量", "kg"),
        field("rated_load_mass_kg", "额定装载重量", "kg"),
        field("heated_piece_mass_kg", "单件加热部分重量", "kg"),
    ),
    "furnace_appendix_energy": profile(
        "箱式多用炉统计期总耗能量（附录A）", evaluate_appendix_energy,
        field("electricity", "统计期实测耗电量", "kW·h"),
        field("unmetered_atmosphere", "气氛站供气且发生装置无法单独计量", choices=YES_NO),
        field("fuel_mode", "燃料计量方式", choices=ENERGY_FUEL_MODES),
        field("fuel_heat", "低位发热值", "kJ/m³或kJ/kg"),
        field("fuel_quantity", "统计期燃料耗量", "m³或kg"),
    ),
}

for profile_id, visible_fields in {
    "furnace_comparable_electric": electric_fields,
    "furnace_comparable_fuel": fuel_fields,
    "furnace_product_energy": product_energy_fields,
    "furnace_heatup_time": heatup_fields,
    "furnace_idle_loss": idle_fields,
    "furnace_equivalent_mass": mass_fields,
    "furnace_appendix_energy": appendix_energy_fields,
}.items():
    PROFILES[profile_id]["visible_fields"] = visible_fields

shared_mass_fields = PROFILES["furnace_equivalent_mass"]["fields"][1:]
for profile_id in ("furnace_equivalent_mass", "furnace_comparable_electric", "furnace_comparable_fuel"):
    PROFILES[profile_id]["legacy_workbook_fields"] = tuple(PERCENTAGE_INPUTS)
    PROFILES[profile_id]["new_workbook_fields"] = (*LOAD_INPUT_FIELDS, "heated_piece_mass_kg")
for profile_id in ("furnace_comparable_electric", "furnace_comparable_fuel"):
    PROFILES[profile_id]["fields"] += shared_mass_fields
    PROFILES[profile_id]["workbook_shared_fields"] = frozenset(field[0] for field in shared_mass_fields)
PROFILES["furnace_product_energy"]["accepted_aliases"] = {"furnace": (LEGACY_UNKNOWN_ENERGY_KIND,)}

for profile_id in ("furnace_equivalent_mass", "furnace_appendix_energy"):
    PROFILES[profile_id]["calculation_aid"] = True

for profile_id, specification in PROFILES.items():
    specification["validation_fields"] = partial(_validation_fields, profile_id)
    specification["validate_number"] = partial(_validate_number, profile_id)
