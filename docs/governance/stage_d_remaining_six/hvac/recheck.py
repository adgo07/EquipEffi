"""Recheck every accepted HVAC table route through Qt and the unified workbook."""

from collections import Counter
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory

from openpyxl import load_workbook
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox

from equipeffi.application.services.extended_analysis import ExtendedRequest
from equipeffi.application.services.record_history_service import RecordHistoryService
from equipeffi.composition import create_batch_evaluation_service, create_standard_runtime
from equipeffi.infrastructure.excel.extended_sheets import current_download_contract
from equipeffi.infrastructure.excel.template_resource import V68ExtendedTemplateResource
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths
from equipeffi.presentation.qt.pages.extended_analysis import ExtendedAnalysisPage
from equipeffi.presentation.qt.pages.records import RecordsPage
from tests.test_climate_source_workbooks import SHEETS, source_rows


CODES = {
    "unitary_ac": "GB 19576-2019",
    "duct_ac": "GB 37479-2019",
    "heat_pump_water_heater": "GB 29541-2013",
}
UNITARY_TYPES = (
    "普通风冷单冷", "普通风冷单冷", "普通风冷热泵", "普通风冷热泵", "普通水冷", "普通水冷",
    "机房风冷", "机房水冷", "机房乙二醇经济冷却", "机房风冷双冷源", "机房水冷双冷源", "通讯基站", "恒温恒湿",
)


@dataclass(frozen=True)
class Case:
    profile: str
    inputs: dict
    conclusion: str
    status: str = "SUCCESS"
    source: str = ""
    metric: str = ""
    limits: tuple = ()
    check: str = ""
    issue: str = ""
    reason: str = ""

    @property
    def thresholds(self):
        return {self.metric: list(self.limits)} if self.limits else {}

    @property
    def comparison_values(self):
        if self.profile in ("duct_ac", "heat_pump_water_heater") and self.status == "SUCCESS":
            raw = self.inputs.get(self.metric.lower())
            if raw is not None:
                return {self.metric: str(Decimal(raw).quantize(Decimal(".01"), rounding=ROUND_HALF_UP))}
        return {}


def grade_cases(profile, table, row, inputs, metric, thresholds):
    limits = tuple(format(Decimal(str(value)), ".2f") for value in thresholds)
    source = f"{CODES[profile]} 表{table} 第{row}源行"
    rounded = profile != "unitary_ac"
    steps = (("equal", "0", 0), ("above", ".0001", 0),
             ("below", "-.0001", 1)) if not rounded else (
                 ("equal", "0", 0), ("above", ".005", 0),
                 ("half_up_equal", "-.005", 0), ("below_half", "-.0051", 1),
             )
    for grade, limit in enumerate(limits, 1):
        for check, difference, downgrade in steps:
            level = grade + downgrade
            noncompliant = "低于能效限定值" if profile == "heat_pump_water_heater" else "未达3级"
            conclusion = f"{level}级" if level <= len(limits) else noncompliant
            measured = str(Decimal(limit) + Decimal(difference))
            yield Case(profile, inputs | {metric.lower(): measured}, conclusion,
                       source=source, metric=metric, limits=limits, check=f"{grade}:{check}")


def unitary_cases():
    profile = "unitary_ac"
    rows = source_rows(profile, 1)
    assert len(rows) == len(UNITARY_TYPES) == 13
    capacity = {
        1: ("7000", "14000"), 2: ("14000.0001",), 3: ("7000", "14000"),
        4: ("14000.0001",), 5: ("14000.0001",), 6: ("7000", "14000"),
    }
    for row, category in zip(rows, UNITARY_TYPES):
        number = row[0]
        inputs = {"category": category}
        if number in capacity:
            for watts in capacity[number]:
                yield from grade_cases(profile, 1, number, inputs | {
                    "static_pressure_pa": "0", "cooling_capacity_w": watts,
                }, row[4], row[6:9])
        else:
            for pressure in ({}, {"static_pressure_pa": "0"}):
                yield from grade_cases(profile, 1, number, inputs | pressure, row[4], row[6:9])
            yield Case(profile, inputs | {"static_pressure_pa": "0.01", row[4].lower(): "5"},
                       "资料不足", "INSUFFICIENT_DATA", check="nonzero_special", reason="静压非零")
    for category, metric in zip((UNITARY_TYPES[0], UNITARY_TYPES[2], UNITARY_TYPES[4]), ("seer", "apf", "iplv")):
        inputs = {"category": category, metric: "6"}
        yield Case(profile, inputs | {"cooling_capacity_w": "6999.9999", "static_pressure_pa": "0"},
                   "不在范围", "OUT_OF_STANDARD_SCOPE", check="below_7000")
        capacity_inputs = inputs | {"cooling_capacity_w": "7000"}
        yield Case(profile, capacity_inputs | {"static_pressure_pa": "0.0001"},
                   "不在范围", "OUT_OF_STANDARD_SCOPE", check="ordinary_pressure_above_zero")
        yield Case(profile, capacity_inputs, "无法判定", "INSUFFICIENT_DATA", check="ordinary_pressure_missing", reason="静压")
    yield Case(profile, {"category": "普通风冷单冷", "static_pressure_pa": "0", "seer": "6"},
               "无法判定", "INSUFFICIENT_DATA", check="capacity_missing", reason="名义制冷量")
    yield Case(profile, {"category": "普通风冷热泵", "static_pressure_pa": "0",
                         "cooling_capacity_w": "7000", "seer": "6"},
               "无法判定", "INSUFFICIENT_DATA", source=f"{CODES[profile]} 表1 第3源行",
               metric="APF", limits=("3.50", "3.10", "2.70"), check="wrong_metric", reason="APF")
    for power, conclusion in (("1000", "1级"), ("1000.0001", "2级")):
        yield Case(profile, {"category": "通讯基站", "cooling_capacity_w": "3200", "cooling_input_w": power},
                   conclusion, source=f"{CODES[profile]} 表1 第12源行", metric="COP",
                   limits=("3.20", "3.00", "2.80"), check="same_point")


def duct_cases():
    profile = "duct_ac"
    for table, size in ((1, 10), (2, 12)):
        rows = source_rows(profile, table)
        assert len(rows) == size
        for index, row in enumerate(rows, 1):
            parts = ["风管送风机组" if table == 1 else "全新风机组", row[1]]
            if row[2] != "源表未细分冷热型":
                parts.append(row[2])
            lower, upper = row[6:8]
            capacities = []
            if lower is not None:
                capacities.append(Decimal(lower) + Decimal(".0001"))
            if upper is not None:
                capacities.append(Decimal(upper))
            for watts in capacities:
                inputs = {"category": " / ".join(parts), "cooling_capacity_w": str(watts), "static_pressure_pa": "0.0001"}
                yield from grade_cases(profile, table, index, inputs, row[3], row[8:11])
    base = {"category": "全新风机组 / 风冷式 / 小焓差", "cooling_capacity_w": "4500", "eer": "3.40"}
    yield Case(profile, base, "无法判定", "INSUFFICIENT_DATA", check="pressure_missing", reason="静压")
    yield Case(profile, base | {"static_pressure_pa": "0"}, "不在范围", "OUT_OF_STANDARD_SCOPE", check="zero_pressure")
    yield Case(profile, {"category": base["category"], "static_pressure_pa": "25", "eer": "3.40"},
               "无法判定", "INSUFFICIENT_DATA", check="capacity_missing", reason="名义制冷量")
    yield Case(profile, {"static_pressure_pa": "25", "cooling_capacity_w": "4500", "eer": "3.40"},
               "无法判定", "INSUFFICIENT_DATA", check="enthalpy_branch_missing", reason="产品型式")
    for power, conclusion in (("1500", "3级"), ("1502.5041736", "3级"), ("1502.5041737", "未达3级")):
        required = {key: value for key, value in base.items() if key != "eer"}
        yield Case(profile, required | {"static_pressure_pa": "25", "eer_cooling_input_w": power},
                   conclusion, source=f"{CODES[profile]} 表2 第1源行",
                   metric="EER", limits=("3.40", "3.20", "3.00"), check="same_point",
                   issue="EQP-STD-GB37479-001")


def water_heater_cases():
    profile = "heat_pump_water_heater"
    rows = source_rows(profile, 1)
    assert len(rows) == 9
    for index, row in enumerate(rows, 1):
        methods = ("一次加热", "循环加热") if "、" in row[3] else (row[3].removesuffix("式"),)
        capacities = ("9.9999",) if index in (1, 2, 3) else ("10", "10.0001")
        if index == 2:
            capacities += ("10", "10.0001")
        for method in methods:
            for capacity in capacities:
                inputs = {"heat_source": "空气源", "unit_type": row[2],
                          "heating_method": method, "heating_capacity_kw": capacity}
                if index in (5, 6, 8, 9):
                    inputs["with_pump"] = row[4]
                yield from grade_cases(profile, 1, index, inputs, "COP", row[5:10])
    for capacity in ("9.9999", "10", "10.0001"):
        yield Case(profile, {"heat_source": "空气源", "unit_type": "低温型", "heating_method": "静态加热",
                             "heating_capacity_kw": capacity, "cop": "4.60"},
                   "不在范围", "OUT_OF_STANDARD_SCOPE", check="low_temperature_static",
                   issue="EQP-STD-GB29541-002")
    yield Case(profile, {"heat_source": "水源或其他"}, "不在范围", "OUT_OF_STANDARD_SCOPE", check="water_source")
    for category in ("普通型", "低温型"):
        inputs = {"heat_source": "空气源", "unit_type": category, "heating_method": "循环加热"}
        yield Case(profile, inputs | {"heating_capacity_kw": "10", "cop": "5"}, "无法评价",
                   "INSUFFICIENT_DATA", check="pump_missing", reason="供泵")
        yield Case(profile, inputs, "无法评价", "INSUFFICIENT_DATA", check="capacity_missing", reason="额定制热量")
    for power, conclusion in (("2.5", "2级"), ("2.504", "3级")):
        yield Case(profile, {"heat_source": "空气源", "unit_type": "普通型", "heating_method": "静态加热",
                             "heating_capacity_kw": "10", "heating_input_kw": power},
                   conclusion, source=f"{CODES[profile]} 表1 第2源行", metric="COP",
                   limits=("4.20", "4.00", "3.80", "3.60", "3.40"), check="same_point",
                   issue="EQP-STD-GB29541-001")


def write_inputs(template, profiles, cases, path, legacy=False):
    template.download_to(path)
    mapping = {}
    counters = Counter()
    with closing(load_workbook(path)) as book:
        for case in cases:
            entry = next(item for item in template.entry["sheets"] if case.profile in item.get("profiles", ()))
            sheet = entry["sheet_name"]
            counters[sheet] += 1
            row = counters[sheet] + 3
            fields = entry if legacy else current_download_contract(entry)
            columns = {f["field_id"]: f["column"] for f in fields["fields"]}
            values = {"device_name": f"暖通独立复验 {row}", "quantity": 1,
                      "category_id": profiles[case.profile]["label"]} | case.inputs
            for key, value in values.items():
                book[sheet][f"{columns[key]}{row}"] = value
            mapping[sheet, row] = (case, f"{columns['conclusion']}{row}", f"{columns['reason']}{row}")
        book.save(path)
    return mapping


def check_result(case, status, conclusion, thresholds, sources, explanation):
    assert (status, conclusion) == (case.status, case.conclusion), (status, conclusion, case)
    assert thresholds == case.thresholds, (thresholds, case)
    if case.source:
        assert case.source in sources, (sources, case)
    if case.issue:
        assert case.issue in sources, (sources, case)
    if case.reason:
        assert case.reason in explanation, (explanation, case)


def check_application(service, cases):
    for case in cases:
        request = ExtendedRequest(case.inputs | {"category_id": case.profile}, date(2026, 12, 4))
        result = service.evaluate(request)
        check_result(case, result.evaluation_status, result.ui_conclusion, result.thresholds,
                     result.references["sources"], result.explanation)
        assert result.details.get("comparison_values", {}) == case.comparison_values, case


def check_qt(runtime, paths, cases, output):
    app = QApplication.instance() or QApplication([])
    opened_records = []
    page = ExtendedAnalysisPage(runtime.extended, SimpleNamespace(open_records=lambda **kw: opened_records.append(kw)))
    page.resize(1000, 800)
    page.show()
    app.processEvents()
    assert page.windowHandle().isExposed(), (app.platformName(), "Qt window was not exposed")
    ids = set()
    representatives = {}
    for case in cases:
        page.select_standard(CODES[case.profile])
        page.identity_inputs["project_name"].setText("暖通独立复验")
        for key, value in case.inputs.items():
            row = page.field_rows[key]
            # Some deliberate negative inputs concern a field that is hidden until earlier selectors are supplied.
            if not page.field_forms[key].isRowVisible(row):
                assert case.status != "SUCCESS", (key, case)
                continue
            widget = page.widgets[key]
            if isinstance(widget, QComboBox):
                index = widget.findData(value)
                assert index >= 0, (key, value)
                widget.setCurrentIndex(index)
            else:
                widget.setText(value)
        app.processEvents()
        QTest.mouseClick(page.button, Qt.MouseButton.LeftButton)
        app.processEvents()
        assert page.result.text().splitlines()[0] == case.conclusion, (page.result.text(), case)
        assert page.record_id and page.record_id not in ids, case
        ids.add(page.record_id)
        record = runtime.extended.records.load_record(page.record_id)
        assert record.standard_code == CODES[case.profile], case
        assert record.result_snapshot["support_status"] == "SUPPORTED", case
        assert record.as_of == date.today().isoformat()
        check_result(case, record.evaluation_status, record.ui_conclusion, record.result_snapshot["thresholds"],
                     record.reference_snapshot["sources"], record.result_snapshot["explanation"])
        assert record.result_snapshot["details"].get("comparison_values", {}) == case.comparison_values, case
        if case.status == "SUCCESS":
            assert all(record.input_snapshot[key] == value for key, value in case.inputs.items()), case
        if case.check in ("same_point",):
            evidence = record.result_snapshot["details"]["parameter_derivation"][case.metric]
            assert evidence["comparison_source"] == "calculated"
        if case.status == "SUCCESS" and case.source and case.profile not in representatives:
            QTest.mouseClick(page.record, Qt.MouseButton.LeftButton)
            assert opened_records[-1] == {"record_id": record.record_id}
            representatives[case.profile] = (case, record)
    db_reopened = create_standard_runtime(paths=paths, standards=tuple(CODES.values())).extended.records
    assert len(ids) == len(cases)
    assert len(representatives) == len(CODES)
    history = RecordsPage(RecordHistoryService(db_reopened), generic_categories=True)
    history.resize(1000, 800)
    history.show()
    for case, record in representatives.values():
        assert db_reopened.load_record(record.record_id) == record
        visible = history.show_record(record.record_id)
        app.processEvents()
        assert f"采用标准：{CODES[case.profile]}" in visible
        assert f"评价结论：{case.conclusion}" in visible
        assert f"评价日期：{record.as_of}" in visible
        assert case.source in history.inputs_detail.text()
        assert case.inputs[case.metric.lower()] in history.inputs_detail.text()
        assert "保存时软件状态：正式支持" in visible
    output["qt"] = {"platform": app.platformName(), "records": len(ids), "history_pages": len(representatives),
                    "current_support_status": record.result_snapshot["support_status"]}
    history.close()
    page.close()


def check_batch(runtime, paths, cases, directory, legacy=False):
    batch = create_batch_evaluation_service(paths=paths, runtime=runtime)
    template = V68ExtendedTemplateResource() if legacy else batch.template_resource
    source = directory / ("historical.xlsx" if legacy else "download.xlsx")
    mapping = write_inputs(template, runtime.extended.profiles, cases, source, legacy)
    before = sha256(source.read_bytes()).hexdigest()
    prior_records = len(runtime.extended.records.list_records())
    report = batch.evaluate_workbook(source)
    assert sha256(source.read_bytes()).hexdigest() == before
    assert not report.batch_record_error
    assert len(runtime.extended.records.list_records()) == prior_records
    batch_record = batch.open_batch_record(report.batch_record_id)
    assert batch_record.source_workbook_sha256.lower() == before
    assert batch_record.template_version == ("V6.8" if legacy else "V6.10"), batch_record.template_version
    outcomes = {(row["sheet_name"], row["outcome"].row_number): row["outcome"] for row in report.outcomes}
    assert outcomes.keys() == mapping.keys()
    assert report.summary.execution_error_rows == 0
    stored_rows = {
        (sheet, row["row"]): row
        for sheet, rows in batch_record.summary["extended_row_evidence"].items()
        for row in rows
    }
    with closing(load_workbook(report.result_workbook, read_only=True, data_only=True)) as book:
        # One pass per sheet avoids a full worksheet re-read for every addressed cell.
        cells = {
            sheet: dict(enumerate(book[sheet].iter_rows(min_row=4, values_only=True), 4))
            for sheet in dict.fromkeys(sheet for sheet, _ in mapping)
        }
        from openpyxl.utils.cell import coordinate_from_string, column_index_from_string
        for (sheet, number), (case, conclusion, reason) in mapping.items():
            row = cells[sheet][number]
            actual = outcomes[sheet, number]
            assert stored_rows[sheet, number].get("comparison_values", {}) == case.comparison_values, case
            assert actual.derived["evaluation_provenance"]["standard_code"] == CODES[case.profile], case
            check_result(case, actual.evaluation_status, row[column_index_from_string(coordinate_from_string(conclusion)[0]) - 1],
                         actual.thresholds, actual.derived["evaluation_provenance"]["sources"],
                         row[column_index_from_string(coordinate_from_string(reason)[0]) - 1])
    return {"rows": report.summary.data_row_count, "input_sha256": before,
            "conclusions": report.summary.conclusion_quantities}


def main():
    cases = tuple((*unitary_cases(), *duct_cases(), *water_heater_cases()))
    output = {
        "source_sha256": {profile: sha256(SHEETS[profile].read_bytes()).hexdigest() for profile in CODES},
        "case_counts": Counter(case.profile for case in cases),
        "source_row_counts": {profile: len({case.source for case in cases if case.profile == profile and case.source})
                              for profile in CODES},
    }
    with TemporaryDirectory() as temporary:
        work = Path(temporary)
        paths = AppDataPaths(work / "data")
        runtime = create_standard_runtime(paths=paths, standards=tuple(CODES.values()))
        for standard in CODES.values():
            capability = runtime.capability_for(standard)
            assert (capability.enabled, capability.available, capability.support_status) == (True, True, "SUPPORTED")
        check_application(runtime.extended, cases)
        check_qt(runtime, paths, cases, output)
        output["v6_10"] = check_batch(runtime, paths, cases, work)
        historical = tuple(case for case in cases if case.check == "1:equal")
        output["v6_8"] = check_batch(runtime, paths, historical, work, legacy=True)
    output["cases"] = [asdict(case) | {"comparison_values": case.comparison_values} for case in cases]
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
