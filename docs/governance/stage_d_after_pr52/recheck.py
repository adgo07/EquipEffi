"""Run from EquipEffi root with PYTHONPATH=src. Writes evidence to stdout."""

from argparse import ArgumentParser
from collections import Counter
from contextlib import closing
import csv
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from fractions import Fraction
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from openpyxl import load_workbook
from openpyxl.utils.cell import coordinate_to_tuple

from equipeffi.application.services.boiler_analysis_service import BoilerAnalysisRequest
from equipeffi.application.services.compressor_analysis_service import CompressorAnalysisRequest
from equipeffi.application.services.extended_analysis import ExtendedRequest
from equipeffi.application.services.motor_analysis_service import MotorAnalysisRequest
from equipeffi.composition import (
    create_batch_evaluation_service,
    create_boiler_analysis_service,
    create_compressor_analysis_service,
    create_motor_analysis_service,
    create_records_runtime,
    create_standard_runtime,
)
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths
from equipeffi.infrastructure.standards.boiler_repository import load_boiler_pack
from equipeffi.infrastructure.standards.compressor_repository import load_compressor_pack


DOCS = Path("docs")
ARCHIVE = DOCS / "governance/standard_archive_20261024"
SOURCES = {
    code: next(root.glob(f"gb{code}_*/data/*.xlsx"))
    for code, root in (
        ("30253", DOCS / "standards"), ("19153", DOCS / "standards"), ("24500", DOCS / "standards"),
        ("19576", ARCHIVE), ("37479", ARCHIVE), ("29541", ARCHIVE),
    )
}
CELLS = DOCS / "governance/device_full_acceptance_20261013/compressor_boiler/independent_cells.csv"
DATE = date(2026, 11, 29)
EPSILON = Decimal("0.0001")
NO_SCOPE = ("OUT_OF_STANDARD_SCOPE", "不在范围")
INSUFFICIENT = ("INSUFFICIENT_DATA", "无法判定")
MOTOR = "GB 30253-2024"
AUDIT_STANDARDS = (MOTOR, "GB 19153-2019", "GB 24500-2020", "GB 19576-2019", "GB 37479-2019", "GB 29541-2013")


def scoped_runtime(paths=None):
    runtime = create_standard_runtime(paths=paths, with_persistence=paths is not None, standards=AUDIT_STANDARDS)
    unavailable = {capability.display_code: capability.reason for capability in runtime.capabilities
                   if capability.enabled and not capability.available}
    if unavailable:
        raise RuntimeError(unavailable)
    return runtime


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def decimal(value):
    return Decimal(str(value))


def grade(value, limits, lower_is_better=False):
    for number, limit in enumerate(limits, 1):
        reaches_limit = value <= limit if lower_is_better else value >= limit
        if reaches_limit:
            return f"{number}级"
    return "低于能效限定值" if len(limits) == 5 else "未达3级"


class Evidence:
    def __init__(self):
        self.results = {code: {"source": str(path), "source_sha256": digest(path), "cases": []}
                        for code, path in SOURCES.items()}

    def check(self, code, name, request, result, expected, *, expected_ref=None,
              warning=None, extra=None):
        actual = (result.evaluation_status, result.ui_conclusion)
        checks = {"outcome": actual == expected}
        references = result.references
        if expected_ref:
            checks["provenance"] = expected_ref in json.dumps(references, ensure_ascii=False, default=str)
        if warning is not None:
            checks["warning"] = bool(result.input_warnings) == warning
        checks.update(extra or {})
        self.results[code]["cases"].append({
            "case": name, "input": request, "expected": expected, "observed": actual,
            "grade": result.grade, "checks": checks, "reference": expected_ref, "explanation": result.explanation,
        })


def exact_thresholds(result):
    return tuple(Fraction(int(t["exact"]["numerator"]), int(t["exact"]["denominator"]))
                 for t in result.thresholds.values())


def bilinear(sheet, columns, weight_power, weight_speed):
    low1, high1, low2, high2 = (
        Fraction(str(sheet[f"{col}{row}"].value)) for row in (7, 8) for col in columns
    )
    return (low1 + (low2 - low1) * weight_power) * (1 - weight_speed) + (
        high1 + (high2 - high1) * weight_power
    ) * weight_speed


def pmsm(evidence, source):
    app = create_motor_analysis_service(with_persistence=False)
    base = dict(category_id="gb30253_lv_async_start", rated_voltage_v="1140",
                rated_frequency_hz="50", rated_output_power_kw="0.55", poles="2")
    limits = tuple(Fraction(str(source["表01"][cell].value)) for cell in ("B7", "I7", "P7"))
    for efficiency in ("85.8999", "85.9", "84.6", "81.5", "81.4999"):
        facts = base | {"rated_efficiency_pct": efficiency}
        result = app.evaluate(MotorAnalysisRequest(facts, standard_code=MOTOR))
        evidence.check("30253", "表01 / 1140V / 等号及两侧", facts, result,
                       ("SUCCESS", grade(Fraction(efficiency), limits)), expected_ref="B7",
                       extra={"exact_thresholds": exact_thresholds(result) == limits})
    facts = base | {"rated_output_power_kw": "55", "poles": "12", "rated_efficiency_pct": "100"}
    result = app.evaluate(MotorAnalysisRequest(facts, standard_code=MOTOR))
    evidence.check("30253", "表01异常0.0排除", facts, result, INSUFFICIENT, expected_ref="N23",
                   extra={"retains_exclusion": source["表01"]["N23"].value == 0 and not result.thresholds})
    for tables, columns, power, speed, u, v, route, issue, efficiencies in (
        (range(8, 11), "FE", "0.65", "550", Fraction(1, 2), Fraction(1, 2),
         dict(category_id="gb30253_lv_vfd", rated_voltage_v="380"),
         ("EQP-STD-GB30253-003", "PROVISIONAL"), ("82.124999", "82.125")),
        (range(11, 14), "CB", "207", "2000", Fraction(7, 20), Fraction(1, 3),
         dict(category_id="gb30253_hv_vfd", rated_voltage_v="3000", cooling_method="IC81W"),
         ("EQP-STD-GB30253-004", "RESOLVED"), ("93.703333333333", "93.703333333334")),
    ):
        limits = tuple(bilinear(source[f"表{table:02}"], columns, u, v) for table in tables)
        for efficiency in efficiencies:
            facts = route | dict(rated_output_power_kw=power, rated_speed_rpm=speed, rated_efficiency_pct=efficiency)
            result = app.evaluate(MotorAnalysisRequest(facts, standard_code=MOTOR))
            evidence.check("30253", f"表{tables.start}–{tables.stop - 1}独立四角计算", facts, result,
                           ("SUCCESS", grade(Fraction(efficiency), limits)), expected_ref=f"表{tables.start:02}",
                           extra={"exact_thresholds": exact_thresholds(result) == limits,
                                  "issue_status": result.references["standard_issues"].get(issue[0]) == issue[1]})


def independently_transcribed_cells(evidence, code, source):
    with CELLS.open(encoding="utf-8-sig", newline="") as stream:
        independent = [row for row in csv.DictReader(stream) if row["standard"].startswith(f"GB{code}-")]
    pack = load_compressor_pack()[0] if code == "19153" else load_boiler_pack()[0]
    entries = [r for t in pack["tables"] for r in t["rows"]] if code == "19153" else pack["cells"]
    runtime = {r["source_cell"]: r["value"] for r in entries}
    check = {f"{row['sheet']}!{row['cell']}": row["source"] for row in independent}
    grids = {sheet.title: list(sheet.values) for sheet in source}
    def exact(value):
        return None if value in ("—", None) else Fraction(str(value))

    failures = []
    for address, expected in check.items():
        sheet, cell = address.split("!")
        row, col = coordinate_to_tuple(cell)
        workbook = grids[sheet][row - 1][col - 1]
        if exact(workbook) != exact(expected) or (
            address in runtime and exact(runtime[address]) != exact(expected)
        ):
            failures.append(address)
    only_clause = ({"限定值与来源!B5"} if code == "24500" else
                   {f"表7权重与说明!{col}{row}" for col in "AB" for row in (5, 6, 7)})
    assert set(check) - set(runtime) == only_clause
    assert set(runtime) <= set(check)
    assert len(check) == len(independent)
    evidence.results[code]["independent_pdf_cells"] = {
        "source_sha256": digest(CELLS), "check_count": len(check), "runtime_count": len(runtime),
        "unmatched": failures, "dash_count": sum(value == "—" for value in check.values()),
    }


def compressor(evidence, source):
    independently_transcribed_cells(evidence, "19153", source)
    app = create_compressor_analysis_service(with_persistence=False)
    for table, category, power, pressure, cooling, branch in (
        (1, "oil_injected_rotary", "1.5", "0.3", "AIR", "风冷"),
        (2, "variable_speed_oil_injected_rotary", "2.2", "0.3", "AIR", "风冷"),
        (3, "reciprocating", "2.2", "0.25", "AIR", "风冷"),
        (4, "oil_free_reciprocating", "18.5", "0.7", "LIQUID", "液冷"),
        (5, "portable_lubricated", "0.25", "0.2", None, "表内未分冷却"),
        (6, "portable_oil_free", "0.25", "0.2", None, "表内未分冷却"),
    ):
        rows = [(index, row) for index, row in enumerate(source[f"表{table}"].iter_rows(min_row=6, values_only=True), 6)
                if decimal(row[0]) == decimal(power) and decimal(row[3]) == decimal(pressure) and row[4] == branch]
        refs = [f"表{table}!G{index}" for index, _ in rows]
        limits = tuple(decimal(row[6]) for _, row in rows)
        assert len(limits) == 3, (table, rows)
        power_field = "rated_input_power_kw" if table >= 5 else "rated_motor_output_power_kw"
        base = dict(category_id=category, rated_discharge_pressure_mpa=pressure, **{power_field: power})
        if cooling:
            base["cooling_method"] = cooling
        for value in (*limits, limits[0] + EPSILON, limits[-1] + EPSILON):
            facts = base | {"specific_power_kw_per_m3_min": str(value)}
            result = app.evaluate(CompressorAnalysisRequest(facts))
            evidence.check("19153", f"表{table} 比功率限值及邻点", facts, result,
                           ("SUCCESS", grade(value, limits, lower_is_better=True)), expected_ref=refs[0],
                           extra={"specific_power_only": result.references.get("assessment_scope") == "SPECIFIC_POWER_GRADE_ONLY"})
    base = dict(category_id="oil_injected_rotary", rated_motor_output_power_kw="1.5",
                rated_discharge_pressure_mpa="0.3", cooling_method="AIR", specific_power_kw_per_m3_min="5.8")
    for name, change, expected in (
        ("液冷破折号", {"cooling_method": "LIQUID"}, INSUFFICIENT),
        ("标准范围内表轴外", {"rated_discharge_pressure_mpa": "0.25"}, INSUFFICIENT),
        ("表外功率", {"rated_motor_output_power_kw": "1.4999"}, NO_SCOPE),
    ):
        facts = base | change
        evidence.check("19153", name, facts, app.evaluate(CompressorAnalysisRequest(facts)), expected)


def boiler(evidence, source):
    independently_transcribed_cells(evidence, "24500", source)
    app = create_boiler_analysis_service(with_persistence=False)
    for table, cells, facts in (
        (0, ("F6", "F7", "F8"), dict(category_id="steam_layer_coal", rated_capacity="20", fuel="烟煤Ⅱ类",
                                     qnet_kj_kg="17700", vdaf_pct="25")),
        (1, ("F6", "F7", "F8"), dict(category_id="steam_fluid_coal", fuel="烟煤Ⅰ类",
                                     qnet_kj_kg="14400", vdaf_pct="25")),
        (2, ("F6", "F7", "F8"), dict(category_id="steam_biomass", rated_capacity="10",
                                     fuel="生物质", qnet_kj_kg="8374")),
        (2, ("G6", "G7", "G8"), dict(category_id="hot_water_biomass", rated_capacity="7.0001",
                                     fuel="生物质", qnet_kj_kg="8374")),
        (3, ("F9", "F10", "F11"), dict(category_id="steam_gas_condensing_lower", fuel="天然气")),
    ):
        sheet = source.worksheets[table]
        limits = tuple(decimal(sheet[cell].value) for cell in cells)
        for value in (*limits, limits[0] - EPSILON, limits[-1] - EPSILON):
            request = facts | {"efficiency_pct": str(value), "rated_pressure_mpa": "0.1"}
            result = app.evaluate(BoilerAnalysisRequest(request))
            evidence.check("24500", sheet.title + " 同组比较", request, result,
                           ("SUCCESS", grade(value, limits)), expected_ref=cells[0],
                           extra={"minimum_limit": result.minimum_limit.get("met") == (value >= limits[-1])})
    for value, design, expected_grade, met in (("88", "90", "1级", False), ("79", "75", "3级", True)):
        facts = dict(category_id="steam_biomass", rated_capacity="10", fuel="生物质",
                     qnet_kj_kg="8373.9999", rated_pressure_mpa="0.1", efficiency_pct=value, design_limit_pct=design)
        result = app.evaluate(BoilerAnalysisRequest(facts))
        evidence.check("24500", "低热值生物质设计限定值与高等级分开", facts, result, ("SUCCESS", expected_grade),
                       extra={"minimum_limit": result.minimum_limit.get("met") == met,
                              "retains_source_grade3": decimal(result.thresholds["grade_3"]["original_table_value"])
                              == decimal(source["表3 生物质"]["F8"].value)})
    limit = decimal(source["限定值与来源"]["B5"].value)
    for value in (limit - EPSILON, limit):
        facts = dict(category_id="steam_electric", rated_pressure_mpa="0.1", fuel="电", efficiency_pct=str(value))
        result = app.evaluate(BoilerAnalysisRequest(facts))
        evidence.check("24500", "电加热5.2只判限定值", facts, result,
                       ("SUCCESS", "达到限定值" if value == limit else "未达到限定值"), extra={"no_grade": result.grade is None})
    for category, expected in (("steam_mixed", INSUFFICIENT), ("OTHER_CATEGORY", NO_SCOPE)):
        facts = {"category_id": category}
        evidence.check("24500", category, facts, app.evaluate(BoilerAnalysisRequest(facts)), expected)


def check_climate_row(evidence, app, code, table, index, facts, field, values, rounded):
    limits = tuple(decimal(value) for value in values)
    increment = Decimal("0.005") if rounded else EPSILON
    for value in (*limits, limits[-1] - increment, limits[-1] - increment - EPSILON):
        comparison = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if rounded else value
        request = facts | {field: str(value)}
        result = app.evaluate(ExtendedRequest(request, DATE))
        evidence.check(code, f"表{table}第{index}源行等级端点", request, result,
                       ("SUCCESS", grade(comparison, limits)), expected_ref=f"表{table} 第{index}源行")


def climate(evidence, sources, special_scope_status):
    app = scoped_runtime().extended
    unit, duct, hot = (sources[code] for code in ("19576", "37479", "29541"))
    names = ("普通风冷单冷",) * 2 + ("普通风冷热泵",) * 2 + ("普通水冷",) * 2 + (
        "机房风冷", "机房水冷", "机房乙二醇经济冷却", "机房风冷双冷源", "机房水冷双冷源", "通讯基站", "恒温恒湿")
    caps = ("14000", "14000.001", "14000", "14000.001", "14000.001", "14000") + (None,) * 7
    unit_rows = [row for row in unit["表1"].iter_rows(min_row=6, values_only=True) if row[0] and row[1]]
    assert len(unit_rows) == len(names)
    for row, name, cap in zip(unit_rows, names, caps):
        facts = dict(category_id="unitary_ac", category=name, static_pressure_pa="0", cooling_capacity_w=cap)
        check_climate_row(evidence, app, "19576", 1, row[0], facts, row[4].lower(), row[6:9], False)
    for table, sheet in enumerate(duct.worksheets[:2], 1):
        for index, row in enumerate((row for row in sheet.iter_rows(min_row=6, values_only=True) if row[0] and row[1]), 1):
            branch = ["风管送风机组" if table == 1 else "全新风机组", row[1]]
            if row[2] != "源表未细分冷热型":
                branch.append(row[2])
            capacity = decimal(row[7]) if row[7] is not None else decimal(row[6]) + Decimal("0.001")
            facts = dict(category_id="duct_ac", category=" / ".join(branch), static_pressure_pa="25",
                         cooling_capacity_w=str(capacity))
            check_climate_row(evidence, app, "37479", table, index, facts, row[3].lower(), row[8:11], True)
    hot_rows = [row for row in hot.worksheets[0].iter_rows(min_row=6, values_only=True) if row[0] and row[1]]
    assert len(hot_rows) == 9
    for index, row in enumerate(hot_rows, 1):
        methods = ("一次加热", "循环加热") if "、" in row[3] else (row[3].removesuffix("式"),)
        for method in methods:
            facts = dict(category_id="heat_pump_water_heater", heat_source="空气源", unit_type=row[2],
                         heating_method=method, heating_capacity_kw="9.999" if row[1] == "H<10" else "10",
                         with_pump=None if row[4] == "不分供泵" else row[4])
            check_climate_row(evidence, app, "29541", 1, index, facts, "cop", row[5:10], True)
    static_limits = tuple(decimal(value) for value in hot_rows[1][5:10])
    for code, name, facts, expected, warning in (
        ("19576", "普通风冷下界外", dict(category_id="unitary_ac", category="普通风冷单冷", static_pressure_pa="0",
                                      cooling_capacity_w="6999.999", seer="4.50"), NO_SCOPE, None),
        ("19576", "普通风冷2400W且静压缺失", dict(category_id="unitary_ac", category="普通风冷单冷",
                                             cooling_capacity_w="2400", seer="4.50"), NO_SCOPE, None),
        ("19576", "普通风冷7000W且静压缺失", dict(category_id="unitary_ac", category="普通风冷单冷",
                                             cooling_capacity_w="7000", seer="4.50"), INSUFFICIENT, None),
        ("19576", "恒温恒湿零静压表1第13行", dict(category_id="unitary_ac", category="恒温恒湿", static_pressure_pa="0",
                                              aeer="4.00"), ("SUCCESS", grade(decimal("4"), tuple(map(decimal, unit_rows[12][6:9])))), False),
        ("19576", "已明示恒温恒湿且静压缺失", dict(category_id="unitary_ac", category="恒温恒湿", aeer="4.00"),
         ("SUCCESS", grade(decimal("4"), tuple(map(decimal, unit_rows[12][6:9])))), False),
        ("19576", "恒温恒湿50Pa及AEER 4.00保守处置", dict(category_id="unitary_ac", category="恒温恒湿",
                                                   static_pressure_pa="50", aeer="4.00"), special_scope_status, None),
        ("19576", "恒温恒湿只有COP不替代AEER", dict(category_id="unitary_ac", category="恒温恒湿",
                                                static_pressure_pa="0", cop="4.00"), INSUFFICIENT, None),
        ("37479", "风管送风静压零", dict(category_id="duct_ac", category="风管送风机组 / 风冷式 / 单冷型",
                                      static_pressure_pa="0", cooling_capacity_w="7100", seer="4.2"), NO_SCOPE, None),
        ("29541", "COP82警示级别保持", dict(category_id="heat_pump_water_heater", heat_source="空气源", unit_type="普通型",
                                        heating_method="静态加热", heating_capacity_kw="10", cop="82"),
         ("SUCCESS", grade(decimal("82"), static_limits)), True),
        ("29541", "COP3.39低于限定值", dict(category_id="heat_pump_water_heater", heat_source="空气源", unit_type="普通型",
                                        heating_method="静态加热", heating_capacity_kw="10", cop="3.39"),
         ("SUCCESS", grade(decimal("3.39"), static_limits)), False),
        ("29541", "低温型静态10kW范围外", dict(category_id="heat_pump_water_heater", heat_source="空气源", unit_type="低温型",
                                           heating_method="静态加热", heating_capacity_kw="10", cop="4.20"), NO_SCOPE, None),
    ):
        result = app.evaluate(ExtendedRequest(facts, DATE))
        extra = ({"no_grade": result.grade is None, "no_threshold": not result.thresholds}
                 if code == "19576" and facts.get("static_pressure_pa") == "50" else None)
        evidence.check(code, name, facts, result, expected, warning=warning, extra=extra)


def workbook_check(root, special_scope_status):
    paths = AppDataPaths(root / "batch")
    runtime = scoped_runtime(paths)
    batch = create_batch_evaluation_service(paths=paths, runtime=runtime)
    input_path = root / "six-standards.xlsx"
    batch.template_resource.download_to(input_path)
    download_hash = digest(input_path)
    rows = (
        ("30253", "电动机", 4, "Q", "T", "1级",
         dict(D=1, F="gb30253_lv_vfd", G="380", J="0.65", L="550", M="82.125"), None),
        ("30253", "电动机", 5, "Q", "T", "无法判定",
         dict(D=1, F="gb30253_lv_async_start", G="380", H="50", J="55", K="12", M="100"), None),
        ("19153", "空压机", 4, "O", "R", "2级",
         dict(D=1, F="一般用喷油回转空气压缩机", G="1.5", I="0.3", J="风冷", K="5.8001"), None),
        ("19153", "空压机", 5, "O", "R", "无法判定",
         dict(D=1, F="一般用喷油回转空气压缩机", G="1.5", I="0.3", J="液冷", K="5.8"), None),
        ("24500", "工业锅炉", 4, "P", "S", "1级",
         dict(D=1, F="固定式水介质蒸汽锅炉／生物质", G="生物质", H="10", I="0.1", J="8000", L="88", O="90"), None),
        ("24500", "工业锅炉", 5, "P", "S", "1级",
         dict(D=1, F="固定式水介质蒸汽锅炉／室燃天然气冷凝（低位效率）", G="天然气", I="0.1", L="120.01"),
         "超过 120%"),
        ("19576", "单元式空调", 4, "L", "M", "1级",
         dict(B=1, D="恒温恒湿", E="0", J="4.00"), None),
        ("19576", "单元式空调", 5, "L", "M", special_scope_status[1],
         dict(B=1, D="恒温恒湿", E="50", J="4.00"), None),
        ("37479", "风管送风式空调", 4, "K", "L", "3级",
         dict(B=1, D="全新风机组 / 风冷式 / 小焓差", E="25", F="4500", J="2.995"), None),
        ("37479", "风管送风式空调", 5, "K", "L", "未达3级",
         dict(B=1, D="全新风机组 / 风冷式 / 小焓差", E="25", F="4500", J="2.9949"), None),
        ("29541", "热泵热水机", 4, "J", "K", "1级",
         dict(B=1, D="空气源", E="普通型", F="静态加热", G="10", I="82"), "核对"),
        ("29541", "热泵热水机", 5, "J", "K", "低于能效限定值",
         dict(B=1, D="空气源", E="普通型", F="静态加热", G="10", I="3.39"), None),
    )
    extended = runtime.extended
    profiles = {"19576": "unitary_ac", "37479": "duct_ac", "29541": "heat_pump_water_heater"}
    with closing(load_workbook(input_path)) as book:
        for code, sheet, row, _, _, _, inputs, _ in rows:
            values = inputs | ({"C": extended.profiles[profiles[code]]["label"]} if code in profiles else {})
            for column, value in values.items():
                book[sheet][f"{column}{row}"] = value
        book.save(input_path)
    input_hash = digest(input_path)
    run = batch.evaluate_workbook(input_path)
    output = Path(run.result_workbook)
    record = batch.open_batch_record(run.batch_record_id)
    result = []
    with closing(load_workbook(output, data_only=True)) as book:
        for code, sheet, row, result_col, note_col, expected, _, warning in rows:
            conclusion, note = (book[sheet][f"{col}{row}"].value for col in (result_col, note_col))
            result.append({"standard": code, "sheet": sheet, "row": row, "expected": expected,
                           "actual": conclusion, "note": note,
                           "passed": conclusion == expected and (not warning or warning in (note or ""))})
        design_value = book["工业锅炉"]["O4"].value
    return {
        "input_sha256": input_hash, "output_sha256": digest(output), "download_sha256": download_hash,
        "template_version": record.template_version, "rows": result, "batch_record_id": record.batch_record_id,
        "batch_records": len(batch.batch_repository.list_batch_records()),
        "single_records": len(create_records_runtime(paths=paths)[1].list_records()),
        "data_rows": run.summary.data_row_count, "execution_error_rows": run.summary.execution_error_rows,
        "input_error_rows": run.summary.input_error_rows,
        "old_file_preserved": input_path.resolve() != output.resolve() and digest(input_path) == input_hash,
        "boiler_design_limit_retained": str(design_value) == "90",
        "standard_provenance": sorted({
            entry["standard_code"] for item in record.summary["sheets"]
            for entry in item.get("evaluation_provenance", ())
        }),
    }


def hot_water_history(root):
    paths = AppDataPaths(root / "hot-water-history")
    app = scoped_runtime(paths).extended
    facts = dict(category_id="heat_pump_water_heater", heat_source="空气源", unit_type="普通型",
                 heating_method="静态加热", heating_capacity_kw="10", cop="82")
    result, record_id = app.analyze_and_record(ExtendedRequest(facts, DATE))
    stored = create_records_runtime(paths=paths)[1].load_record(record_id)
    return {"record_id": record_id, "conclusion": result.ui_conclusion, "warnings": result.input_warnings,
            "snapshot": stored.result_snapshot, "standard": stored.standard_code}


def unitary_scope_history(root, special_scope_status):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication
    from equipeffi.presentation.qt.pages.extended_analysis import ExtendedAnalysisPage

    qt_app = QApplication.instance() or QApplication([])
    paths = AppDataPaths(root / "unitary-scope-history")
    app = scoped_runtime(paths).extended
    facts = dict(category_id="unitary_ac", category="恒温恒湿", static_pressure_pa="50", aeer="4.00")
    page = ExtendedAnalysisPage(app, navigator=None)
    page.select_standard("GB 19576-2019")
    page.widgets["category"].setCurrentIndex(page.widgets["category"].findData(facts["category"]))
    page.widgets["static_pressure_pa"].setText(facts["static_pressure_pa"])
    page.widgets["aeer"].setText(facts["aeer"])
    page.button.click()
    display = page.result.text()
    stored = create_records_runtime(paths=paths)[1].load_record(page.record_id)
    actual = (stored.evaluation_status, stored.ui_conclusion)
    page.close()
    return {
        "record_id": stored.record_id, "input": facts, "status_and_conclusion": actual,
        "grade": stored.grade, "thresholds": stored.result_snapshot["thresholds"],
        "explanation": stored.result_snapshot["explanation"], "qt_platform": qt_app.platformName(),
        "qt_display": display,
        "passed": actual == special_scope_status and stored.grade is None
        and display.splitlines()[0] == special_scope_status[1]
        and all(stored.input_snapshot[key] == value for key, value in facts.items())
        and not stored.result_snapshot["thresholds"] and "静压非零" in stored.result_snapshot["explanation"],
    }


def current_source_hashes():
    changed = subprocess.check_output(
        ["git", "ls-files", "-m", "-o", "--exclude-standard", "--", "src/equipeffi"], text=True
    ).splitlines()
    active = (
        "src/equipeffi/application/services/motor_pmsm_analysis_service.py",
        "src/equipeffi/application/services/motor_product_service.py",
        "src/equipeffi/application/services/compressor_analysis_service.py",
        "src/equipeffi/application/services/boiler_analysis_service.py",
        "src/equipeffi/application/services/extended_analysis.py",
        "src/equipeffi/infrastructure/excel/template_resource.py",
        "src/equipeffi/domain/devices/extended/climate.py",
    )
    return {path: digest(path) for path in sorted(set(changed) | set(active)) if Path(path).is_file()}


def main():
    parser = ArgumentParser()
    parser.add_argument("--current-source", action="store_true", help="Expect the updated 50 Pa scope wording.")
    args = parser.parse_args()
    source_hashes = current_source_hashes() if args.current_source else None
    special_scope_status = ("INSUFFICIENT_DATA", "资料不足") if args.current_source else INSUFFICIENT
    evidence = Evidence()
    with closing(load_workbook(SOURCES["30253"], data_only=True)) as source:
        pmsm(evidence, source)
    with closing(load_workbook(SOURCES["19153"], data_only=True)) as source:
        compressor(evidence, source)
    with closing(load_workbook(SOURCES["24500"], data_only=True)) as source:
        boiler(evidence, source)
    sources = {code: load_workbook(SOURCES[code], data_only=True) for code in ("19576", "37479", "29541")}
    try:
        climate(evidence, sources, special_scope_status)
    finally:
        for source in sources.values():
            source.close()
    for section in evidence.results.values():
        counts = Counter("pass" if all(case["checks"].values()) else "fail" for case in section["cases"])
        section["case_counts"] = {status: counts[status] for status in ("pass", "fail")}
    with TemporaryDirectory() as folder:
        root = Path(folder)
        workbook = workbook_check(root, special_scope_status)
        history = hot_water_history(root)
        scope_history = unitary_scope_history(root, special_scope_status)
    sources_stable = source_hashes is None or current_source_hashes() == source_hashes
    print(json.dumps({"head": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                      "current_source_sha256": source_hashes, "source_hashes_stable": sources_stable,
                      "standards": evidence.results, "V6.10": workbook, "COP82_history": history,
                      "GB19576_50Pa_history": scope_history},
                     ensure_ascii=False, indent=2, default=str))
    success = all(
        section["case_counts"]["fail"] == 0 and not section.get("independent_pdf_cells", {}).get("unmatched")
        for section in evidence.results.values()
    ) and all(row["passed"] for row in workbook["rows"])
    success &= (workbook["data_rows"] == 12 and workbook["batch_records"] == 1 and workbook["single_records"] == 0
                and workbook["input_error_rows"] == workbook["execution_error_rows"] == 0
                and workbook["old_file_preserved"] and workbook["boiler_design_limit_retained"]
                and set(workbook["standard_provenance"]) == set(AUDIT_STANDARDS))
    success &= (history["standard"] == "GB 29541-2013" and history["conclusion"] == "1级"
                and "1.7～8.4" in history["snapshot"]["explanation"])
    success &= scope_history["passed"] and sources_stable
    if not success:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
