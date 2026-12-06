"""GB 19577 §4.2 automatic comparison through the Qt and workbook entry points."""

from contextlib import closing
from datetime import date
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from openpyxl import load_workbook

from equipeffi.application.services.extended_analysis import ExtendedRequest
from equipeffi.composition import create_batch_evaluation_service, create_extended_analysis_service
from equipeffi.infrastructure.excel.template_resource import V69ExtendedTemplateResource, V610ExtendedTemplateResource
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths


WATER = "舒适型/水冷式"
AIR = "舒适型/风冷式"
OLD_WATER_FULL_LOAD = "舒适型/水冷式（表2满负荷通道）"


class ChillerAutomaticChannelTests(unittest.TestCase):
    def setUp(self):
        self.service = create_extended_analysis_service(with_persistence=False)

    def evaluate(self, category=WATER, capacity="300", **values):
        return self.service.evaluate(ExtendedRequest({
            "category_id": "heat_pump_chiller", "category": category, "cooling_capacity_kw": capacity,
            **values,
        }, date(2026, 11, 25)))

    def evaluate_report(self, seasonal, full_load, **options):
        return self.evaluate(
            labelled_metric=seasonal, measured_metric=seasonal,
            labelled_secondary_metric=full_load, measured_secondary_metric=full_load, **options,
        )

    def test_either_channel_can_win_and_both_sources_are_retained(self):
        # Independent GB 19577 Table 1 row 1 and Table 2 row 1 at 300 kW.
        for seasonal, full_load, winner, expected in (
            ("6.00", "4.20", "表1", "1级"),
            ("5.20", "5.30", "表2", "1级"),
            ("5.60", "5.10", "表1、表2", "2级"),
            ("5.20", "4.20", "表1、表2", "3级"),
        ):
            with self.subTest(seasonal=seasonal, full_load=full_load):
                result = self.evaluate_report(seasonal, full_load)
                self.assertEqual(expected, result.ui_conclusion)
                self.assertIn(winner, result.explanation)
                self.assertEqual(
                    {"表1": {"IPLV": ["6.00", "5.60", "5.20"], "COPc": [None, None, "4.20"]},
                     "表2": {"COPc": ["5.30", "5.10", "4.20"], "IPLV": [None, None, "5.20"]}},
                    result.thresholds,
                )
                for table in ("表1", "表2"):
                    self.assertIn(f"GB 19577-2024 {table} 第1源行", result.references["sources"])

    def test_water_capacity_above_300_kw_selects_the_next_source_rows(self):
        for capacity, row, full_load_limit in (("300", 1, "5.30"), ("300.01", 2, "5.80")):
            with self.subTest(capacity=capacity):
                result = self.evaluate_report("5.70", "5.80", capacity=capacity)
                self.assertEqual(result.grade, "1级")
                self.assertEqual(result.thresholds["表2"]["COPc"][0], full_load_limit)
                for table in ("表1", "表2"):
                    self.assertIn(f"GB 19577-2024 {table} 第{row}源行", result.references["sources"])

    def test_wind_capacity_controls_applicability_without_selecting_a_channel(self):
        lower = self.evaluate_report("3.50", "3.40", category=AIR, capacity="50")
        self.assertEqual("3级", lower.grade)
        self.assertIn("GB 19577-2024 表1 第5源行", lower.references["sources"])
        self.assertFalse(any("表2" in ref for ref in lower.references["sources"]))
        upper = self.evaluate_report("3.30", "3.40", category=AIR, capacity="50.001")
        self.assertEqual("1级", upper.grade)
        self.assertIn("GB 19577-2024 表2 第5源行", upper.references["sources"])

    def test_grades_use_rated_metrics_only(self):
        rated = {"labelled_metric": "6.00", "labelled_secondary_metric": "5.30"}
        for measured in ({}, {"measured_metric": "5.19", "measured_secondary_metric": "5.30"},
                         {"measured_metric": "旧列备注", "measured_secondary_metric": ""}):
            with self.subTest(measured=measured):
                self.assertEqual("1级", self.evaluate(**rated, **measured).grade)
        missing = self.evaluate(labelled_metric="6.00", measured_secondary_metric="5.30")
        self.assertEqual("INSUFFICIENT_DATA", missing.evaluation_status)
        self.assertIn("额定COPc", missing.explanation)
        precise = self.evaluate_report("5.2001", "5.30")
        self.assertEqual("INSUFFICIENT_DATA", precise.evaluation_status)
        self.assertIn("EQP-STD-GB19577-004", precise.references["sources"])

    def test_legacy_full_load_input_is_not_reinterpreted_as_seasonal_value(self):
        result = self.evaluate(category=OLD_WATER_FULL_LOAD, labelled_metric="5.30", measured_metric="5.30")
        self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
        self.assertIn("IPLV", result.explanation)
        self.assertIn("GB 19577-2024 表2 第1源行", result.references["sources"])

    def test_product_form_has_no_channel_selector(self):
        spec = self.service.profiles["heat_pump_chiller"]
        categories = spec["fields"][0][-1]
        self.assertEqual(1, categories.count(WATER))
        self.assertEqual(1, categories.count(AIR))
        self.assertNotIn(OLD_WATER_FULL_LOAD, categories)
        fields = spec["visible_fields"]({"category": WATER, "cooling_capacity_kw": "300"})
        self.assertEqual({"category", "cooling_capacity_kw", "labelled_metric",
                          "labelled_secondary_metric", "cooling_input_kw"}, set(fields))
        directly_reported = spec["visible_fields"]({"category": WATER, "cooling_capacity_kw": "300",
                                                    "labelled_secondary_metric": "5.30"})
        self.assertNotIn("cooling_input_kw", directly_reported)

    def test_higher_grades_require_all_third_grade_floors(self):
        for seasonal, full_load in (("5.19", "5.30"), ("6.00", "4.19")):
            with self.subTest(seasonal=seasonal, full_load=full_load):
                result = self.evaluate_report(seasonal, full_load)
                self.assertEqual(("SUCCESS", None, "未达3级"),
                                 (result.evaluation_status, result.grade, result.ui_conclusion))
        cases = (
            ("舒适型/蒸发冷却式", "300", "5.40", "4.00", None, "表1", "COPc"),
            ("数据中心专用型/水冷式", "528", "8.20", "6.00", None, "表1", "COPc"),
            ("低环境温度空气源 / 地板采暖型", "35", "3.60", "2.00", "2.30", "表3", "COPdh"),
            ("数据中心等类似场所用/标准机型", "100", "17.0", "9.0", None, "表7", "EER"),
            ("一体式冷水（热泵）机组 / 蒸发冷却式", "300", "5.40", "4.00", None, "表8", "COPI"),
        )
        for category, capacity, primary, secondary, tertiary, table, metric in cases:
            values = dict(
                labelled_metric=primary, measured_metric=primary,
                labelled_secondary_metric=secondary, measured_secondary_metric=secondary,
                heating_capacity_kw=capacity,
            )
            if tertiary:
                values |= dict(labelled_tertiary_metric=tertiary, measured_tertiary_metric=tertiary)
            with self.subTest(table=table, category=category):
                result = self.evaluate(category, capacity, **values)
                self.assertEqual("1级", result.grade)
                self.assertEqual(secondary, result.thresholds[metric][-1])
                self.assertEqual("未达3级", self.evaluate(category, capacity, **(
                    values | {"labelled_secondary_metric": "1.0"}
                )).ui_conclusion)
                if tertiary:
                    missing = self.evaluate(category, capacity, **(values | {"labelled_tertiary_metric": ""}))
                    self.assertEqual("INSUFFICIENT_DATA", missing.evaluation_status)
                    self.assertIn("额定COPh", missing.explanation)
                    failed = self.evaluate(category, capacity, **(values | {"labelled_tertiary_metric": "2.29"}))
                    self.assertEqual("未达3级", failed.ui_conclusion)

    def test_qt_names_the_active_report_metrics(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication, QComboBox
        from equipeffi.presentation.qt.pages.extended_analysis import ExtendedAnalysisPage

        app = QApplication.instance() or QApplication([])
        with TemporaryDirectory() as directory:
            service = create_extended_analysis_service(paths=AppDataPaths(Path(directory) / "data"))
            page = ExtendedAnalysisPage(service, SimpleNamespace(open_records=lambda **_: None))
            self.addCleanup(page.close)
            page.show()
            app.processEvents()
            page.select_standard("GB 19577-2024")
            inputs = {
                "category": WATER, "cooling_capacity_kw": "300",
                "labelled_metric": "5.20",
                "labelled_secondary_metric": "5.30",
            }
            for field, value in inputs.items():
                widget = page.widgets[field]
                self.assertTrue(page.form.isRowVisible(widget))
                if isinstance(widget, QComboBox):
                    self.assertGreater(widget.findData(value), 0)
                    widget.setCurrentIndex(widget.findData(value))
                else:
                    widget.setText(value)
            primary = page.form.labelForField(page.widgets["labelled_metric"]).text()
            secondary = page.form.labelForField(page.widgets["labelled_secondary_metric"]).text()
            self.assertIn("综合部分负荷性能系数 IPLV", primary)
            self.assertIn("制冷性能系数 COPc", secondary)
            self.assertIn("W/W", primary)
            self.assertIn("W/W", secondary)
            capacity = page.widgets["cooling_capacity_kw"]
            capacity.clear()
            self.assertFalse(page.form.isRowVisible(page.widgets["labelled_metric"]))
            capacity.setText("300")
            self.assertTrue(page.form.isRowVisible(page.widgets["labelled_metric"]))
            self.assertEqual("5.20", page.widgets["labelled_metric"].text())
            self.assertEqual("5.30", page.widgets["labelled_secondary_metric"].text())
            self.assertFalse(page.form.isRowVisible(page.widgets["labelled_tertiary_metric"]))
            page.button.click()
            self.assertEqual("1级", page.result.text().splitlines()[0])
            record = service.records.load_record(page.record_id)
            self.assertIn("最终为1级（表2）", record.result_snapshot["explanation"])
            kind = page.widgets["category"]
            kind.setCurrentIndex(kind.findData("低环境温度空气源 / 地板采暖型"))
            page.widgets["heating_capacity_kw"].setText("35")
            self.assertTrue(page.form.isRowVisible(page.widgets["labelled_tertiary_metric"]))
            tertiary = page.form.labelForField(page.widgets["labelled_tertiary_metric"]).text()
            self.assertIn("名义制热性能系数 COPh", tertiary)
            self.assertIn("W/W", tertiary)
            self.assertEqual("", page.widgets["labelled_metric"].text())
            self.assertEqual("", page.widgets["labelled_secondary_metric"].text())

    def test_excel_latest_channels_and_legacy_volume(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            paths = AppDataPaths(root / "data")
            service = create_extended_analysis_service(paths=paths)
            batch = create_batch_evaluation_service(paths=paths, extended=service)
            for template, category, primary, expected in (
                (V69ExtendedTemplateResource(), OLD_WATER_FULL_LOAD, "5.30", "无法判定"),
                (V610ExtendedTemplateResource(), WATER, "5.20", "1级"),
            ):
                version = template.identity["template_version"]
                with self.subTest(version=version):
                    sheet_name = "热泵和冷水机组"
                    entry = next(item for item in template.entry["sheets"] if item["sheet_name"] == sheet_name)
                    columns = {item["field_id"]: item["column"] for item in entry["fields"]}
                    source, output = root / f"{version}-input.xlsx", root / f"{version}-result.xlsx"
                    inputs = {
                        "device_name": "空调样例", "quantity": 2, "category_id": sheet_name,
                        "category": category, "cooling_capacity_kw": "300",
                        "labelled_metric": primary, "measured_metric": primary,
                    }
                    if version == "V6.10":
                        inputs |= {"labelled_secondary_metric": "5.30", "measured_secondary_metric": "5.30"}
                    with closing(load_workbook(template.template_path)) as workbook:
                        for key, value in inputs.items():
                            workbook[sheet_name][f"{columns[key]}4"] = value
                        workbook.save(source)
                    run = batch.evaluate_workbook(source, destination=output, as_of=date(2026, 11, 25))
                    self.assertEqual("", run.batch_record_error)
                    self.assertEqual({expected: 2}, run.summary.conclusion_quantities)
                    stored = batch.open_batch_record(run.batch_record_id)
                    self.assertEqual(version, stored.template_version)
                    row, = stored.summary["extended_row_evidence"][sheet_name]
                    self.assertIn("GB 19577-2024 表1 第1源行", row["sources"])
                    self.assertIn("GB 19577-2024 表2 第1源行", row["sources"])
                    with closing(load_workbook(output, read_only=True)) as workbook:
                        self.assertEqual(expected, workbook[sheet_name][f"{columns['conclusion']}4"].value)
