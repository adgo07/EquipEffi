"""Independent expected results from the cited PDF pages and approved grading decisions."""
from contextlib import closing
from datetime import date
from fractions import Fraction
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from openpyxl import load_workbook
from PySide6.QtWidgets import QApplication, QComboBox

from equipeffi.application.services.extended_analysis import ExtendedRequest
from equipeffi.composition import create_batch_evaluation_service, create_extended_analysis_service
from equipeffi.infrastructure.excel.extended_sheets import current_download_contract
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths
from equipeffi.presentation.qt.pages.extended_analysis import ExtendedAnalysisPage


DAY = date(2026, 11, 30)
FAN = dict(fan_use="一般用途", double_suction="否", inlet_box="否",
           pressure_coefficient="1.35", specific_speed="50", size_number="2.5")
AXIAL = dict(fan_use="一般用途", inlet_box="否", diffuser="否", variable_pitch="否",
             reversible="否", hub_ratio="0.35", size_number="6")
ROTOR = dict(fan_motor="三相单速且低于6极", pressure_coefficient="1.4",
             specific_speed="50", size_number="2")
BLOWER = dict(medium_use="一般用途空气")
WELL = dict(pump_variant="充水式", rated_power="15", rated_motor_efficiency="90",
            specified_pump_efficiency="80", hydraulic_acceptance_grade23="2B")
MIXED = dict(pump_variant="蜗壳式", rated_power="45", specified_flow="750", specified_head="14",
             pump_model="250QHW750-14-45", hydraulic_acceptance_grade23="2B")
LARGE_AXIAL = dict(pump_variant="轴流式", rated_power="315", specified_flow="7960", specified_head="6.8",
                   specified_unit_efficiency="78", head_at_rated_flow="6.4", flow_at_specified_head="7323.2")
LARGE_MIXED = dict(pump_variant="混流式（蜗壳）", rated_power="200", specified_flow="3000", specified_head="6",
                   head_at_rated_flow="5.8", pump_unit_efficiency="81")


def cases():
    # GB 19761 PDF 4–8. Grade order is 1, 2, 3.
    for val, expected in (("61", "1级"), ("60.999999", "2级"), ("58", "2级"),
                          ("57.999999", "3级"), ("47", "3级"), ("43", "3级"), ("42.999999", "未达3级")):
        yield "D01-表1-" + val, "centrifugal_fan", FAN | dict(fan_efficiency=val, unit_efficiency="42.3"), expected, ("61", "58", "43")
    yield "D01-表1-缺通风效率", "centrifugal_fan", FAN | dict(unit_efficiency="90"), "资料不足", ("61", "58", "43")
    yield "D01-表2-相邻区间", "centrifugal_fan", FAN | dict(pressure_coefficient="0.949999", specific_speed="10", fan_efficiency="75", unit_efficiency="41"), "1级", ("75", "72", "62")
    yield "D01-表2-横杠", "centrifugal_fan", FAN | dict(pressure_coefficient="0.3", specific_speed="65", fan_efficiency="90"), "无法判定", None
    yield "D01-表4-单位口径", "centrifugal_fan_external_rotor", ROTOR | dict(unit_efficiency="40", fan_efficiency="60"), "2级", ("43", "40", "30")
    yield "D01-表4-缺机组效率", "centrifugal_fan_external_rotor", ROTOR | dict(fan_efficiency="60"), "资料不足", ("43", "40", "30")
    yield "D01-表4-三相六极排除", "centrifugal_fan_external_rotor", ROTOR | dict(unit_efficiency="70", fan_motor="三相6极及以上"), "无法判定", None
    for name, facts, measured, expected, limits in (
        ("带筒定行", {"diffuser": "是"}, "74", "3级", ("83", "79", "69")),
        ("带筒等号", {"diffuser": "是"}, "69", "3级", ("83", "79", "69")),
        ("带筒低一末位", {"diffuser": "是"}, "68.999999", "未达3级", ("83", "79", "69")),
        ("无筒自身行", {}, "76", "1级", ("76", "73", "63")),
        ("无筒低一末位", {}, "75.999999", "2级", ("76", "73", "63")),
        ("无筒跨轮毂边界", {"hub_ratio": "0.4"}, "76", "2级", ("78", "75", "66")),
        ("专条优先", {"variable_pitch": "是", "reversible": "是"}, "83", "3级", ("89.5", "87", "82")),
        ("专条等号", {"variable_pitch": "是", "reversible": "是"}, "89.5", "1级", ("89.5", "87", "82")),
        ("专条未决组合", {"variable_pitch": "是", "inlet_box": "是"}, "90", "无法判定", None),
    ):
        yield "D04-" + name, "axial_fan", AXIAL | facts | dict(fan_efficiency=measured, unit_efficiency="51"), expected, limits
    hvac = FAN | dict(fan_use="暖通空调离心通风", inlet_box="是")
    for val, expected in (("57", "1级"), ("56.5", "2级"), ("54", "2级"),
                          ("53.999999", "3级"), ("39", "3级"), ("38.999999", "未达3级")):
        yield "D07-" + val, "centrifugal_fan", hvac | dict(fan_efficiency=val), expected, ("57", "54", "39")
    yield "D07-未决组合", "centrifugal_fan", hvac | dict(double_suction="是", fan_efficiency="90"), "无法判定", None
    for name, facts in (("仅双吸入", dict(double_suction="是")), ("仅暖通", dict(fan_use="暖通空调离心通风"))):
        yield "通风机-" + name, "centrifugal_fan", FAN | facts | dict(fan_efficiency="40"), "3级", ("60", "57", "40")

    # GB 32030 PDF 4–8, GB/T 12785 PDF 15, JB/T 10608 PDF 6 and 9, JB/T 11916 PDF 6–7, 20, 22–23.
    for key, profile, facts, limits, exact, below, signed_counterexample in (
        ("井用", "submersible_well", WELL, ("74.5", "73.3", "68.4"), "68.4", "68.399999", "71"),
        ("混流", "submersible_mixed", MIXED, ("70.5", "68.8", "63.175"), "63.175", "63.174999", "65"),
    ):
        for value, expected in ((exact, "3级"), (below, "未达3级"), (signed_counterexample, "3级")):
            yield f"D02-{key}-{value}", profile, facts | dict(pump_unit_efficiency=value), expected, limits
        yield f"D02-{key}-无水力证据", profile, facts | dict(pump_unit_efficiency=exact, hydraulic_acceptance_grade23=""), "资料不足", limits
    yield "D02-井用100kW", "submersible_well", WELL | dict(rated_power="100", pump_unit_efficiency="68.4"), "3级", ("75", "73.5", "68.4")
    yield "D02-井用越过100kW不能用2B", "submersible_well", WELL | dict(rated_power="100.000001", pump_unit_efficiency="68.4"), "资料不足", ("74.5", "73.3", "68.4")
    yield "D02-井用越过100kW的2U", "submersible_well", WELL | dict(rated_power="100.000001", pump_unit_efficiency="68.4", hydraulic_acceptance_grade23="2U"), "3级", ("74.5", "73.3", "68.4")
    for name, changes, expected in (
        ("三级双等号", {}, "3级"),
        ("三级效率低一末位", {"pump_unit_efficiency": "74.489999"}, "未达3级"),
        ("三级流量低一末位", {"flow_at_specified_head": "7323.199999"}, "未达3级"),
        ("无规定扬程下流量", {"flow_at_specified_head": "", "head_at_rated_flow": "6.8"}, "资料不足"),
        ("一级双等号", {"pump_unit_efficiency": "79.5", "head_at_rated_flow": "6.528", "flow_at_specified_head": ""}, "1级"),
        ("二级双等号", {"pump_unit_efficiency": "78.8", "head_at_rated_flow": "6.528", "flow_at_specified_head": ""}, "2级"),
        ("一级效率但扬程低一末位", {"pump_unit_efficiency": "79.5", "head_at_rated_flow": "6.527999"}, "3级"),
    ):
        inputs = LARGE_AXIAL | {"pump_unit_efficiency": "74.49"} | changes
        yield "D05-" + name, "submersible_large", inputs, expected, ("79.5", "78.8", "74.49")
    yield "GB32030-005-不自动代入3000", "submersible_large", LARGE_MIXED | dict(pump_basis_source="按产品标准表计算"), "无法判定", None
    for value, expected, limits in (
        ("78.4", "1级", ("80.4", "79.4", "74.872")),
        ("81.22", "3级", ("83.22", "82.22", "77.5651")),
    ):
        yield "GB32030-005-报告基值" + value, "submersible_large", LARGE_MIXED | dict(specified_unit_efficiency=value, pump_basis_source="按资料填写"), expected, limits

    for profile, variant, high, middle, third, head in (
        ("submersible_large", "离心式", "63", "61.5", "57.3", "9.4"),
        ("submersible_large", "混流式（蜗壳）", "62.5", "61.3", "57.3", "9"),
        ("submersible_large", "混流式（导叶）", "62", "61", "57.3", "9"),
        ("submersible_sewage", "旋流式", "62.5", "61.3", "57.3", "9.4"),
        ("submersible_sewage", "轴流式", "63.5", "61.8", "57.3", "9"),
        ("submersible_sewage", "混流式", "64", "62", "57.3", "9.4"),
        ("submersible_sewage", "其他式", "65", "62.5", "57.3", "9.4"),
    ):
        inputs = dict(pump_variant=variant, rated_power="50", specified_unit_efficiency="60", specified_head="10",
                      head_at_rated_flow=head, pump_unit_efficiency=third)
        yield "表2–3-" + profile + variant, profile, inputs, "3级", (high, middle, third)
    small_deltas = (("QDX和QD", "2", "1"), ("QX和Q", "3", "1.5"), ("QY", "2.5", "1.3"),
                    ("QS", "2", "1"), ("QXR", "1.5", "0.8"), ("QXL", "2.5", "1.3"), ("其他", "3", "1.5"))
    for variant, first, second in small_deltas:
        base = Fraction("49.2")
        limits = str(base + Fraction(first)), str(base + Fraction(second)), str(base * (
            1 - (Fraction("0.1003") / (Fraction("0.755") - Fraction("0.02")) - Fraction("0.067"))))
        inputs = dict(pump_variant=variant, rated_power="3", specified_unit_efficiency="49.2",
                      rated_motor_efficiency="75.5", pump_unit_efficiency="46", hydraulic_acceptance_grade23="2B")
        yield "表1-" + variant, "submersible_small", inputs, "3级", limits
    for variant, first, second in (("充油式", "75", "73.5"), ("屏蔽式", "75", "73.5"), ("单相", None, None)):
        yield "表4-" + variant, "submersible_well", WELL | dict(
            pump_variant=variant, pump_unit_efficiency="68.4"), "3级", (first, second, "68.4")
    yield "表6-导叶", "submersible_mixed", dict(pump_variant="导叶式", rated_power="45",
        specified_unit_efficiency="65", hydraulic_acceptance_grade23="2B", pump_unit_efficiency="61.75"), "3级", ("68.5", "66.8", "61.75")

    # GB 28381 PDF 5–23, including four adjacent exact source cells for A.2.
    for profile, facts, metric, value, expected, limits in (
        ("blower_mechanical", dict(inlet_flow="750", discharge_pressure="30"), "polytropic_efficiency", "82.528", "1级", ("28059/340", "26699/340", "25339/340")),
        ("blower_mechanical", dict(inlet_flow="750", discharge_pressure="30"), "polytropic_efficiency", "82.5264705", "2级", ("28059/340", "26699/340", "25339/340")),
        ("blower_axial", dict(inlet_flow="60000", discharge_pressure="30"), "polytropic_efficiency", "87.30", "1级", ("87.3", "84.3", "81.3")),
        ("blower_suspended", dict(inlet_flow="500", discharge_pressure="30"), "overall_efficiency", "70.19", "1级", ("70.19", "67.69", "65.19")),
        ("blower_roots_positive", dict(standard_flow="1", pressure_rise="9.8", inlet_temperature="45"), "specific_energy", "28.9", "1级", ("28.9", "32.4", "36.8")),
        ("blower_roots_positive", dict(standard_flow="1", pressure_rise="78.4", inlet_temperature="45"), "specific_energy", "28.9", "无法判定", (None, None, None)),
        ("blower_roots_negative", dict(standard_flow="1", pressure_rise="14.7", inlet_temperature="45"), "specific_energy", "40.95", "2级", ("36.9", "40.95", "46.1")),
        ("blower_roots_negative", dict(standard_flow="1", pressure_rise="14.7", inlet_temperature="45.000001"), "specific_energy", "40.95", "不在范围", None),
        ("blower_roots_negative", dict(standard_flow="1", pressure_rise="36", inlet_temperature="45"), "specific_energy", "40.95", "无法判定", (None, None, None)),
        ("blower_screw", dict(standard_flow="2", pressure_rise="39.2"), "specific_energy", "70", "无法判定", (None, None, None)),
        ("blower_screw", dict(standard_flow="2.25", pressure_rise="39.2"), "specific_energy", "70", "无法判定", (None, None, None)),
        ("blower_screw", dict(standard_flow="2", pressure_rise="83"), "specific_energy", "70", "无法判定", (None, None, None)),
        ("blower_screw", dict(standard_flow="2.5", pressure_rise="39.2"), "specific_energy", "71.8", "1级", ("71.8", "75.4", "79")),
        ("blower_screw", dict(standard_flow="2.5", pressure_rise="39.2"), "specific_energy", "71.800001", "2级", ("71.8", "75.4", "79")),
        ("blower_screw", dict(standard_flow="2.5", pressure_rise="39.2"), "specific_energy", "79.000001", "未达3级", ("71.8", "75.4", "79")),
        ("blower_screw", dict(standard_flow="9.5", pressure_rise="124.11"), "specific_energy", "195", "2级", ("1632277/8400", "1713823/8400", "1795463/8400")),
    ):
        yield "鼓风机-" + profile + "-" + "-".join(facts.values()) + "-" + value, profile, BLOWER | facts | {metric: value}, expected, limits


def fractions(values):
    return tuple(None if item is None else Fraction(item) for item in values)


def verify_qt(service, findings):
    app = QApplication.instance() or QApplication([])
    page = ExtendedAnalysisPage(service, SimpleNamespace(open_records=lambda **_: None))
    page.show()
    checks = {
        "D01-表1-47": "3级",
        "D01-表4-单位口径": "2级",
        "D04-专条优先": "3级",
        "D07-56.5": "2级",
        "D02-井用-68.4": "资料不足",
        "D02-混流-63.175": "资料不足",
        "D02-井用越过100kW的2U": "资料不足",
        "D05-三级双等号": "3级",
        "D05-无规定扬程下流量": "资料不足",
        "GB32030-005-不自动代入3000": "无法判定",
        "GB32030-005-报告基值81.22": "3级",
        "鼓风机-blower_screw-2.25-39.2-70": "无法判定",
        "鼓风机-blower_roots_negative-1-14.7-45-40.95": "2级",
    }
    observations = []
    try:
        for case in findings:
            name = case["name"]
            if name not in checks:
                continue
            expected = checks[name]
            profile = case["profile"]
            page.select_standard(service.profiles[profile]["standard"])
            page.category.setCurrentIndex(-1)
            page.category.setCurrentIndex(page.category.findData(profile))
            app.processEvents()
            for key, value in case["input"].items():
                widget = page.widgets.get(key)
                if widget is None or not page.form.isRowVisible(page.field_rows[key]):
                    continue
                if isinstance(widget, QComboBox):
                    widget.setCurrentIndex(widget.findData(value))
                else:
                    widget.setText(value)
            app.processEvents()
            page.evaluate()
            record = service.records.load_record(page.record_id) if page.record_id else None
            actual = page.result.text().splitlines()[0]
            fields = [key for key, row in page.field_rows.items() if page.form.isRowVisible(row)]
            match = actual == expected and record is not None and record.ui_conclusion == expected
            if name.startswith("D02"):
                legacy = {"hydraulic_acceptance_grade1", "hydraulic_acceptance_grade23"}
                match = (match and not legacy.intersection(fields)
                         and not any(record.input_snapshot.get(key) for key in legacy)
                         and "达到3级效率限值" in page.result.text())
            if name.startswith("D05"):
                match = match and {"head_at_rated_flow", "flow_at_specified_head"}.issubset(fields)
            observations.append(dict(name=name, visible_fields=fields, expected=expected, actual=actual,
                                     details=page.result.text(), record_saved=bool(record), match=bool(match)))
    finally:
        page.close()
    assert len(observations) == len(checks)
    return observations


def verify():
    findings = []
    with TemporaryDirectory() as directory:
        paths = AppDataPaths(Path(directory) / "data")
        service = create_extended_analysis_service(paths=paths)
        for name, profile, values, expected, limits in cases():
            result, record_id = service.analyze_and_record(ExtendedRequest(dict(category_id=profile, **values), DAY))
            record = service.records.load_record(record_id) if record_id else None
            actual_limits = result.references.get("exact_thresholds")
            status = {"无法判定": "INSUFFICIENT_DATA", "资料不足": "INSUFFICIENT_DATA",
                      "不在范围": "OUT_OF_STANDARD_SCOPE"}.get(expected, "SUCCESS")
            expected_grade = expected if expected in {"1级", "2级", "3级"} else None
            matching = (
                result.ui_conclusion == expected and result.evaluation_status == status and result.grade == expected_grade
                and ((limits is None and actual_limits is None) or (actual_limits is not None and limits is not None
                     and fractions(actual_limits) == fractions(limits)))
                and record is not None and record.ui_conclusion == expected
            )
            findings.append(dict(name=name, profile=profile, input=values, expected=expected,
                                 expected_limits=limits, actual=result.ui_conclusion, actual_limits=actual_limits,
                                 expected_status=status, status=result.evaluation_status, grade=result.grade, record_saved=bool(record_id),
                                 decisions=[item["id"] for item in record.reference_snapshot.get("decisions", [])] if record else [],
                                 sources=result.references.get("sources"), explanation=result.explanation, match=matching))
        selected = ("D07-56.5", "D04-专条优先", "D02-井用-68.4", "D05-三级双等号",
                    "D05-无规定扬程下流量", "D02-混流-63.175", "D02-井用越过100kW的2U", "GB32030-005-报告基值81.22",
                    "鼓风机-blower_screw-2.25-39.2-70", "鼓风机-blower_roots_negative-1-14.7-45-40.95")
        batch = create_batch_evaluation_service(paths=paths)
        workbook_findings = []
        for current in (True, False):
            workbook_path = Path(directory) / ("下载.xlsx" if current else "历史原版.xlsx")
            if current:
                batch.template_resource.download_to(workbook_path)
                names = selected
            else:
                workbook_path.write_bytes(batch.template_resource.template_path.read_bytes())
                names = ("D02-井用-68.4", "D02-混流-63.175", "D02-井用越过100kW的2U", "D05-三级双等号")
            exports = []
            with closing(load_workbook(workbook_path)) as workbook:
                sheet_rows = {}
                for case in findings:
                    if case["name"] not in names:
                        continue
                    profile = case["profile"]
                    spec = next(item for item in batch.template_resource.entry["sheets"]
                                if profile in item.get("profiles", ()))
                    if current:
                        spec = current_download_contract(spec)
                    sheet = workbook[spec["sheet_name"]]
                    n = sheet_rows.get(sheet.title, 3) + 1
                    sheet_rows[sheet.title] = n
                    fields = dict(quantity=1, category_id=service.profiles[profile]["label"], **case["input"])
                    columns = {field["field_id"]: field["column"] for field in spec["fields"]}
                    for key, value in fields.items():
                        if key in columns:
                            sheet[f"{columns[key]}{n}"] = value
                    expected = case["expected"]
                    if (current and case["name"].startswith("D02")) or (not current and case["name"].startswith("D05")):
                        expected = "资料不足"
                    exports.append((case["name"], sheet.title, n, columns, expected, case["expected"]))
                workbook.save(workbook_path)
            before_import = workbook_path.read_bytes()
            run = batch.evaluate_workbook(workbook_path)
            with closing(load_workbook(run.result_workbook, data_only=True)) as workbook:
                for name, title, n, columns, expected, single_expected in exports:
                    got = workbook[title][f"{columns['conclusion']}{n}"].value
                    explanation = workbook[title][f"{columns['reason']}{n}"].value
                    workbook_findings.append(dict(name=name, edition=workbook_path.stem, sheet=title, row=n,
                                                  actual=got, expected=expected, single_expected=single_expected,
                                                  explanation=explanation, match=got == expected))
            assert len(exports) == len(names)
            assert workbook_path.read_bytes() == before_import and run.result_workbook != workbook_path
        assert len(service.records.list_records()) == len(findings)
        qt_findings = verify_qt(service, findings)
    evidence = dict(application=findings, workbook=workbook_findings, qt=qt_findings)
    mismatches = [finding for group in evidence.values() for finding in group if not finding["match"]]
    evidence["summary"] = dict(application=len(findings), workbook=len(workbook_findings), qt=len(qt_findings), failures=len(mismatches))
    return evidence, mismatches


if __name__ == "__main__":
    evidence, mismatches = verify()
    if len(sys.argv) > 1:
        Path(sys.argv[1]).write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(evidence["summary"], ensure_ascii=False))
    for mismatch in mismatches:
        print(mismatch)
    sys.exit(bool(mismatches))
