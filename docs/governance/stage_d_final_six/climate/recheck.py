"""Independent transcription of the printed thresholds, run from repository root."""
from datetime import date
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path

from equipeffi.application.services.extended_analysis import ExtendedRequest
from equipeffi.composition import create_standard_runtime


def run(code, cases):
    runtime = create_standard_runtime(standards=(code,), with_persistence=False)
    service = runtime.extended
    results = []
    for case, fields, expected, rules in cases:
        result = service.evaluate(ExtendedRequest(fields, date(2026, 11, 30)))
        ids = [rule["id"] for rule in result.references.get("decisions", [])]
        assert (result.ui_conclusion, ids) == (expected, rules), (case, expected, result.ui_conclusion, ids)
        results.append(dict(case=case, inputs=fields, conclusion=expected, decisions=ids))
    return results


def chiller():
    cases = []
    def add(title, category, value, expected, rules, **extra):
        cases.append((title, dict(category_id="heat_pump_chiller", category=category,
                                  labelled_metric=value, **extra), expected, rules))
    for band, upper in [("0.4", ("1.05", "1.10", "1.19")), ("0.6", ("1.02", "1.05", "1.11")),
                        ("0.8", ("1.00", "1.02", "1.09"))]:
        for i, limit in enumerate(upper, 1):
            category = f"饱和蒸汽压力{band} MPa"
            add(f"表5，{band}，第{i}级上限", category, limit, f"{i}级", ["D03", "D09"])
            add(f"表5，{band}，超过第{i}级上限", category, str(Decimal(limit) + Decimal(".01")),
                f"{i+1}级" if i < 3 else "未达3级", ["D03", "D09"])
    add("表5直燃机COP方向", "直燃型机组", "1.29", "未达3级", ["D09"])
    add("表5直燃机一级等号", "直燃型机组", "1.46", "1级", ["D09"])
    add("表5蒸汽超精度", "饱和蒸汽压力0.4 MPa", "1.051", "资料不足", ["D03", "D09"])
    add("裸压力没有档位身份", "0.4 MPa", "1.07", "输入错误", [])
    for v, expected in [("3.845","资料不足"), ("3.85","2级"), ("3.84","3级")]:
        add("表1/2风冷51kW"+v, "舒适型/风冷式", v, expected, ["D09"],
            cooling_capacity_kw="51", labelled_secondary_metric="3.00")
    for raw, expected in [("15.95", "资料不足"), ("16.00", "1级"), ("15.9", "2级")]:
        add("表7 外冷式100kW "+raw, "间接蒸发冷却复合式 / 外冷式", raw, expected,
            ["D09"], cooling_capacity_kw="100")
    add("额定指标判级", "舒适型/水冷式", "6.00", "1级", ["D09"], cooling_capacity_kw="300",
        measured_metric="5.19", labelled_secondary_metric="5.30")
    return cases


def multi():
    cases = []
    for category, key, capacity, limits in [
        ("水环式","iplv_c","28000",("7.00","5.90","5.20")),
        ("水环式","iplv_c","28000.001",("6.80","5.80","5.00")),
        ("地埋管式","eer","28000",("4.60","4.20","3.80")),
        ("地下水式","eer","28000",("5.00","4.50","4.30"))]:
        base = dict(category_id="multi_split_ac", category="水冷 / "+category, water_cooling_mode="单冷型",
                    cooling_capacity_w=capacity)
        for i, limit in enumerate(limits, 1):
            for delta, expected in [(Decimal("0"), f"{i}级"), (Decimal("-.01"), f"{i+1}级" if i<3 else "未达3级")]:
                cases.append((f"表3 {category} {capacity} {limit} {delta}",base | {key:str(Decimal(limit)+delta)},
                              expected, ["D06","D09"]))
        cases.append(("选填错误指标 "+category, base | {"seer":"9.00"}, "资料不足", ["D06"]))
    base = dict(category_id="multi_split_ac",category="风冷单冷",cooling_capacity_w="14000",eer_min="3.60")
    for raw, expected in [("5.495","资料不足"),("5.5000","1级"),("5.49","2级")]:
        cases.append(("表1 原始精度 "+raw, base | {"seer":raw}, expected, ["D09"]))
    return cases


if __name__ == "__main__":
    results = {"GB 19577-2024": run("GB 19577-2024", chiller()), "GB 21454-2021": run("GB 21454-2021", multi())}
    pages = Path("docs/governance/device_full_acceptance_20261013/hvac")
    source = {p:sha256((pages/p).read_bytes()).hexdigest() for p in
              ["19577/p09.png","19577/p11.png","19577/p12.png","19577/p13.png","21454/p04.png","21454/p05.png","21454/p06.png"]}
    print(json.dumps(dict(pages_sha256=source, results=results),ensure_ascii=False,indent=2))
