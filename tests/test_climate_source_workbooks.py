"""从已核验的原表工作簿独立生成分档、等级等号和表外判例。"""
from contextlib import closing
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from hashlib import sha256
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest

from openpyxl import load_workbook

from equipeffi.application.services.extended_analysis import ExtendedRequest
from equipeffi.composition import create_batch_evaluation_service, create_extended_analysis_service, create_standard_runtime
from equipeffi.infrastructure.excel.extended_sheets import current_download_contract
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths


DOCS = Path(__file__).resolve().parents[1] / "docs"
SOURCE = DOCS / "standards"
ARCHIVE = DOCS / "governance/standard_archive_20261024"
SHEETS = {
    "unitary_ac": ARCHIVE / "gb19576_2019/data/GB19576_2019_TABLE1.xlsx",
    "duct_ac": ARCHIVE / "gb37479_2019/data/GB37479_2019_TABLE_VALUES.xlsx",
    "multi_split_ac": SOURCE / "gb21454_2021/data/GB21454_2021_标准表值.xlsx",
    "heat_pump_water_heater": ARCHIVE / "gb29541_2013/data/GB29541_2013_标准表值.xlsx",
    "heat_pump_chiller": SOURCE / "gb19577_2024/data/GB19577_2024_TABLE_VALUES.xlsx",
}


@dataclass(frozen=True)
class ClimateSurfaceCase:
    standard: str
    profile: str
    values: dict[str, str]
    status: str
    conclusion: str
    thresholds: dict[str, list[str]]
    source: str = ""
    note: str = ""
    comparison_value: str | None = None


UNITARY = {"category": "恒温恒湿", "aeer": "4.00"}
DUCT = {"category": "全新风机组 / 风冷式 / 小焓差", "static_pressure_pa": "25", "cooling_capacity_w": "4500"}
HOT_WATER = {"heat_source": "空气源", "unit_type": "普通型", "heating_method": "静态加热", "heating_capacity_kw": "10"}
DUCT_LIMITS = {"EER": ["3.40", "3.20", "3.00"]}
HOT_WATER_LIMITS = {"COP": ["4.20", "4.00", "3.80", "3.60", "3.40"]}

# Expectations recorded from the three main mappings and their source rows.
CLIMATE_SURFACE_CASES = (
    ClimateSurfaceCase("GB 19576-2019", "unitary_ac", UNITARY | {"static_pressure_pa": "0"},
                       "SUCCESS", "1级", {"AEER": ["4.00", "3.70", "3.00"]}, "表1 第13源行"),
    ClimateSurfaceCase("GB 19576-2019", "unitary_ac", UNITARY | {"static_pressure_pa": "50"},
                       "INSUFFICIENT_DATA", "资料不足", {}, note="静压非零"),
    ClimateSurfaceCase("GB 37479-2019", "duct_ac", DUCT | {"eer": "2.995"},
                       "SUCCESS", "3级", DUCT_LIMITS, "表2 第1源行", comparison_value="3.00"),
    ClimateSurfaceCase("GB 37479-2019", "duct_ac", DUCT | {"eer": "2.9949"},
                       "SUCCESS", "未达3级", DUCT_LIMITS, "表2 第1源行", comparison_value="2.99"),
    ClimateSurfaceCase("GB 29541-2013", "heat_pump_water_heater", HOT_WATER | {"cop": "82"},
                       "SUCCESS", "1级", HOT_WATER_LIMITS, "表1 第2源行", "1.7～8.4", comparison_value="82.00"),
    ClimateSurfaceCase("GB 29541-2013", "heat_pump_water_heater", HOT_WATER | {"cop": "3.39"},
                       "SUCCESS", "低于能效限定值", HOT_WATER_LIMITS, "表1 第2源行", comparison_value="3.39"),
)


def climate_workbook_cases(template, profiles):
    counts = {}
    for case in CLIMATE_SURFACE_CASES:
        entry = next(sheet for sheet in template.entry["sheets"] if case.profile in sheet.get("profiles", ()))
        sheet = entry["sheet_name"]
        number = counts[sheet] = counts.get(sheet, 3) + 1
        columns = {f["field_id"]: f["column"] for f in current_download_contract(entry)["fields"]}
        values = dict(quantity=1, category_id=profiles[case.profile]["label"]) | case.values
        cells = {f"{columns[key]}{number}": value for key, value in values.items()}
        yield case, sheet, number, cells, f"{columns['conclusion']}{number}", f"{columns['reason']}{number}"


def source_rows(profile, table):
    with closing(load_workbook(SHEETS[profile], read_only=True, data_only=True)) as book:
        return [r for r in book.worksheets[table - 1].iter_rows(min_row=6, values_only=True)
                if r and len(r) > 1 and r[0] is not None and r[1] is not None]


def capacity(condition):
    # Exercise the inclusive upper bound and just above the lower bound on open tails.
    numbers = re.findall(r"\d+(?:\.\d+)?", condition)
    if not numbers:
        return None
    return Decimal(numbers[-1]) + (Decimal("0.001") if ">" in condition else 0)


class ClimateSurfaceTests(unittest.TestCase):
    def test_qt_and_history_preserve_source_thresholds_at_the_boundaries(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication, QComboBox
        from equipeffi.presentation.qt.pages.extended_analysis import ExtendedAnalysisPage

        app = QApplication.instance() or QApplication([])
        with TemporaryDirectory() as temp:
            for index, case in enumerate(CLIMATE_SURFACE_CASES):
                with self.subTest(standard=case.standard, values=case.values):
                    paths = AppDataPaths(Path(temp) / str(index))
                    service = create_standard_runtime(paths=paths, standards=(case.standard,)).extended
                    page = ExtendedAnalysisPage(service, navigator=None)
                    try:
                        page.show()
                        page.select_standard(case.standard)
                        for key, value in case.values.items():
                            widget = page.widgets[key]
                            if isinstance(widget, QComboBox):
                                choice = widget.findData(value)
                                self.assertGreaterEqual(choice, 0, key)
                                widget.setCurrentIndex(choice)
                            else:
                                widget.setText(value)
                        app.processEvents()
                        page.button.click()
                        self.assertEqual(page.result.text().splitlines()[0], case.conclusion)
                        record = service.records.load_record(page.record_id)
                        self.assertEqual((record.standard_code, record.evaluation_status, record.ui_conclusion),
                                         (case.standard, case.status, case.conclusion))
                        self.assertEqual(record.grade, case.conclusion if case.conclusion in {"1级", "3级"} else None)
                        self.assertEqual(record.result_snapshot["thresholds"], case.thresholds)
                        comparison_values = {metric: case.comparison_value for metric in case.thresholds
                                             if case.comparison_value is not None}
                        self.assertEqual(record.result_snapshot["details"].get("comparison_values", {}), comparison_values)
                        self.assertEqual(record.result_snapshot["support_status"], "SUPPORTED")
                        self.assertEqual({key: record.input_snapshot[key] for key in case.values}, case.values)
                        if case.source:
                            self.assertIn(f"{case.standard} {case.source}", record.reference_snapshot["sources"])
                        if case.note:
                            self.assertIn(case.note, page.result.text())
                            self.assertIn(case.note, record.result_snapshot["explanation"])
                    finally:
                        page.close()

    def test_downloaded_workbook_preserves_source_thresholds_at_the_boundaries(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            paths = AppDataPaths(root / "data")
            standards = tuple(dict.fromkeys(case.standard for case in CLIMATE_SURFACE_CASES))
            runtime = create_standard_runtime(paths=paths, standards=standards)
            batch = create_batch_evaluation_service(paths=paths, runtime=runtime)
            template = batch.template_resource
            source = template.download_to(root / "input.xlsx")
            rows = list(climate_workbook_cases(template, runtime.extended.profiles))
            with closing(load_workbook(source)) as book:
                for _, sheet, _, inputs, _, _ in rows:
                    for cell, value in inputs.items():
                        book[sheet][cell] = value
                book.save(source)
            before = sha256(source.read_bytes()).hexdigest()

            report = batch.evaluate_workbook(source)
            outcomes = {(row["sheet_name"], row["outcome"].row_number): row["outcome"] for row in report.outcomes}
            self.assertEqual(len(outcomes), len(rows))
            self.assertEqual((report.summary.input_error_rows, report.summary.execution_error_rows), (0, 0))
            self.assertEqual(sha256(source.read_bytes()).hexdigest(), before)
            self.assertEqual(runtime.extended.records.list_records(), [])
            self.assertEqual(len(batch.list_batch_records()), 1)
            saved = batch.open_batch_record(report.batch_record_id)
            saved_rows = {(sheet, row["row"]): row for sheet, rows in saved.summary["extended_row_evidence"].items()
                          for row in rows}
            with closing(load_workbook(report.result_workbook, read_only=True, data_only=True)) as book:
                for case, sheet, number, _, conclusion, reason in rows:
                    with self.subTest(sheet=sheet, number=number):
                        outcome = outcomes[(sheet, number)]
                        self.assertEqual((outcome.evaluation_status, book[sheet][conclusion].value),
                                         (case.status, case.conclusion))
                        self.assertEqual(outcome.thresholds, case.thresholds)
                        comparison_values = {metric: case.comparison_value for metric in case.thresholds
                                             if case.comparison_value is not None}
                        self.assertEqual(saved_rows[sheet, number].get("comparison_values", {}), comparison_values)
                        if case.source:
                            self.assertIn(f"{case.standard} {case.source}",
                                          outcome.derived["evaluation_provenance"]["sources"])
                        if case.note:
                            self.assertIn(case.note, book[sheet][reason].value)


class ClimateSourceWorkbookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.service = create_extended_analysis_service(with_persistence=False)

    def assess(self, profile, facts):
        values = {k: str(v) for k, v in facts.items() if v is not None}
        return self.service.evaluate(ExtendedRequest(dict(category_id=profile, **values), date(2026, 11, 25)))

    def check_levels(self, profile, table, row, facts, thresholds, upper_limit=False):
        width = len(next(iter(thresholds.values())))
        for grade in range(1, width + 2):
            at = min(grade, width) - 1
            values = {k: Decimal(str(v[at])) for k, v in thresholds.items()}
            if grade > width:
                key = next(iter(values))
                step = Decimal("0.1") if table == 7 and profile == "heat_pump_chiller" else Decimal("0.01")
                values[key] += step if upper_limit else -step
            with self.subTest(profile=profile, table=table, row=row, branch=facts.get("category"), grade=grade):
                actual = self.assess(profile, facts | values)
                self.assertTrue(any(f"表{table} 第{row}源行" in ref for ref in actual.references["sources"]))
                if grade <= width:
                    expected = f"{grade}级"
                else:
                    expected = "未达3级" if width == 3 else "低于能效限定值"
                self.assertEqual(actual.ui_conclusion, expected)

    def test_all_unitary_rows(self):
        p = "unitary_ac"
        branches = ("普通风冷单冷", "普通风冷单冷", "普通风冷热泵", "普通风冷热泵", "普通水冷", "普通水冷",
                    "机房风冷", "机房水冷", "机房乙二醇经济冷却", "机房风冷双冷源", "机房水冷双冷源", "通讯基站", "恒温恒湿")
        rows = source_rows(p, 1)
        self.assertEqual(len(rows), len(branches))
        for r, name in zip(rows, branches):
            facts = dict(category=name, cooling_capacity_w=capacity(r[3]), static_pressure_pa=0)
            self.check_levels(p, 1, r[0], facts, {r[4].lower(): r[6:9]})

    def test_all_duct_rows(self):
        p = "duct_ac"
        for table, n in ((1, 10), (2, 12)):
            rows = source_rows(p, table)
            self.assertEqual(len(rows), n)
            for index, r in enumerate(rows, 1):
                parts = ["风管送风机组" if table == 1 else "全新风机组", r[1]]
                if r[2] != "源表未细分冷热型":
                    parts.append(r[2])
                facts = dict(category=" / ".join(parts), cooling_capacity_w=capacity(r[5]), static_pressure_pa=25)
                self.check_levels(p, table, index, facts, {r[3].lower(): r[8:11]})

    def test_all_hot_water_rows(self):
        p = "heat_pump_water_heater"
        rows = source_rows(p, 1)
        self.assertEqual(len(rows), 9)
        for index, r in enumerate(rows, 1):
            methods = ("一次加热", "循环加热") if "、" in r[3] else (r[3].removesuffix("式"),)
            for method in methods:
                facts = dict(heat_source="空气源", unit_type=r[2], heating_method=method,
                             heating_capacity_kw=9.999 if r[1] == "H<10" else 10, with_pump=r[4])
                self.check_levels(p, 1, index, facts, {"cop": r[5:10]})

    def test_reported_hot_water_cop_retains_its_comparison_value(self):
        for raw, compared, conclusion in (("3.395", "3.40", "5级"), ("3.3949", "3.39", "低于能效限定值")):
            with self.subTest(cop=raw):
                result = self.assess("heat_pump_water_heater", HOT_WATER | {"cop": raw})
                self.assertEqual(result.ui_conclusion, conclusion)
                self.assertEqual(result.details["comparison_values"], {"COP": compared})

    def test_all_multi_split_rows_and_dash_paths(self):
        p = "multi_split_ac"
        for table, n in enumerate((5, 5, 4, 2), 1):
            rows = source_rows(p, table)
            self.assertEqual(len(rows), n)
            for index, r in enumerate(rows, 1):
                if table in (1, 2):
                    facts = dict(category="风冷单冷" if table == 1 else "风冷热泵", cooling_capacity_w=capacity(r[0]))
                    limits = {"seer" if table == 1 else "apf": r[2::2]}
                    if r[1] != "—":
                        limits["eer_min"] = r[1::2]
                elif table == 3:
                    facts = dict(category="水冷 / " + r[1], cooling_capacity_w=capacity(r[2]), water_cooling_mode="热泵型")
                    limits = {"iplv_c" if r[0] == "IPLV(C)" else "eer": r[3:6]}
                else:
                    facts = dict(category="低环境温度空气源", heating_capacity_w=capacity(r[0]))
                    limits = dict(hspf=r[1:4], cop_minus12=[r[4]] * 3, cop_minus20=[r[5]] * 3)
                self.check_levels(p, table, index, facts, limits)

    def test_all_chiller_rows_including_third_grade_floors(self):
        p = "heat_pump_chiller"
        for table, n in enumerate((12, 5, 6, 15, 4, 11, 10, 6), 1):
            rows = source_rows(p, table)
            self.assertEqual(len(rows), n)
            for r in rows:
                index, _, kind, condition = r[:4]
                names = [kind]
                if "、" in kind:
                    first, last = kind.rsplit("、", 1)
                    names = [first, first[:first.rfind("/") + 1] + last]
                for name in names:
                    if table == 2:
                        name += "（表2满负荷通道）"
                    if table == 3:
                        name = "低环境温度空气源 / " + name
                    if table == 6 and kind.startswith("H"):
                        name = "水源高温热泵 / " + name
                    if table == 7 and index >= 5:
                        name = "间接蒸发冷却复合式 / " + name
                    if table == 8:
                        name = "一体式冷水（热泵）机组 / " + name
                    key = "heating_capacity_kw" if table == 3 or "/单热型/" in kind else "cooling_capacity_kw"
                    facts = {"category": name, key: capacity(condition), "design_condition": "在规定名义工况范围内"}
                    if table == 2:
                        primary, secondary = (r[5], r[6], r[9]), r[7]
                    else:
                        primary, secondary = r[5:8], r[9]
                    if secondary is not None:
                        facts.update(labelled_secondary_metric=secondary, measured_secondary_metric=secondary)
                    if r[11] is not None:
                        facts.update(labelled_tertiary_metric=r[11], measured_tertiary_metric=r[11])
                    self.check_levels(p, table, index, facts,
                                      {"labelled_metric": primary, "measured_metric": primary},
                                      upper_limit=kind.startswith("饱和蒸汽"))
