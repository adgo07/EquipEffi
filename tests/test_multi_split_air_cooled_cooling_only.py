"""GB 21454—2021 表1小容量风冷单冷机的双指标分级。"""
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


AS_OF = date(2026, 11, 25)
PROFILE = "multi_split_ac"
CASE = {"category_id": PROFILE, "category": "风冷单冷", "cooling_capacity_w": "14000"}


class AirCooledCoolingOnlyTests(unittest.TestCase):
    def setUp(self):
        self.service = create_extended_analysis_service(with_persistence=False)

    def evaluate(self, **changes):
        return self.service.evaluate(ExtendedRequest(CASE | changes, AS_OF))

    def test_both_metrics_must_reach_the_same_grade(self):
        # GB 21454 PDF4 表1首行及表注。两指标分别低一档时都取等级较低项。
        for seer, eer_min, expected in (
            ("5.50", "3.60", "1级"),
            ("5.50", "2.90", "2级"),
            ("5.10", "3.60", "2级"),
            ("5.10", "2.90", "2级"),
            ("4.80", "2.10", "3级"),
            ("5.50", "2.09", "未达3级"),
            ("4.79", "3.60", "未达3级"),
        ):
            with self.subTest(seer=seer, eer_min=eer_min):
                result = self.evaluate(seer=seer, eer_min=eer_min)
                self.assertEqual(expected, result.ui_conclusion)
                self.assertEqual({"SEER": ["5.50", "5.10", "4.80"], "EERmin": ["3.60", "2.90", "2.10"]},
                                 result.thresholds)
                self.assertIn("EQP-STD-GB21454-001", str(result.references))

    def test_missing_either_metric_and_capacity_switch(self):
        for values, missing in (({"eer_min": "3.60"}, "SEER"), ({"seer": "5.50"}, "EERmin")):
            with self.subTest(missing=missing):
                result = self.evaluate(**values)
                self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
                self.assertIn(f"请填写{missing}", result.explanation)
        result = self.evaluate(cooling_capacity_w="14000.01", seer="5.10", eer_min="无效旧填写")
        self.assertEqual("1级", result.grade)
        self.assertEqual({"SEER": ["5.10", "4.70", "4.40"]}, result.thresholds)

    def test_water_cooled_cooling_only_uses_table_three_metric(self):
        result = self.evaluate(category="水冷 / 水环式", water_cooling_mode="单冷型",
                               cooling_capacity_w="28000", iplv_c="6.20")
        self.assertEqual("2级", result.grade)
        self.assertIn("D06", result.explanation)
        self.assertIn("EQP-STD-GB21454-001", str(result.references))

    def test_precision_gate_and_other_table_routes_retain_sources(self):
        for fields, status, grade, source in (
            ({"seer": "5.495", "eer_min": "3.60"},
             "INSUFFICIENT_DATA", None, "GB 21454-2021 表1 第1源行"),
            ({"seer": "5.50", "eer_min": "3.60", "eer": "2.09"},
             "SUCCESS", "1级", "GB 21454-2021 表1 第1源行"),
            ({"category": "风冷热泵", "cooling_capacity_w": "50000", "apf": "4.50"},
             "SUCCESS", "1级", "GB 21454-2021 表2 第3源行"),
            ({"category": "水冷 / 地埋管式", "water_cooling_mode": "单冷型",
              "cooling_capacity_w": "46000", "cooling_input_w": "10000"},
             "SUCCESS", "1级", "GB 21454-2021 表3 第3源行"),
        ):
            with self.subTest(fields=fields):
                result = self.evaluate(**fields)
                self.assertEqual((result.evaluation_status, result.grade), (status, grade))
                self.assertIn(source, result.references["sources"])
                self.assertTrue(result.references["pack_sha256"])

    def test_early_exits_preserve_available_standard_evidence(self):
        for fields, expected, source in (
            ({"category": "其他类别"}, "OUT_OF_STANDARD_SCOPE", "GB 21454-2021"),
            ({"category": "不存在"}, "INVALID_INPUT", "GB 21454-2021"),
            ({"cooling_capacity_w": ""}, "INSUFFICIENT_DATA", "GB 21454-2021"),
            ({"cooling_capacity_w": "错误"}, "INVALID_INPUT", "GB 21454-2021"),
            ({"seer": "", "eer_min": "3.60"}, "INSUFFICIENT_DATA", "GB 21454-2021 表1 第1源行"),
            ({"seer": "0", "eer_min": "3.60"}, "INVALID_INPUT", "GB 21454-2021 表1 第1源行"),
            ({"seer": "5.50", "eer_min": "错误"}, "INVALID_INPUT", "GB 21454-2021 表1 第1源行"),
            ({"category": "水冷 / 地埋管式", "eer": "4.60"}, "INSUFFICIENT_DATA", "GB 21454-2021 表3 第3源行"),
        ):
            with self.subTest(fields=fields):
                result = self.evaluate(**fields)
                self.assertEqual((result.evaluation_status, result.grade), (expected, None))
                self.assertIn(source, result.references["sources"])

    def test_qt_shows_and_uses_only_the_applicable_metrics(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication
        from equipeffi.presentation.qt.pages.extended_analysis import ExtendedAnalysisPage

        app = QApplication.instance() or QApplication([])
        with TemporaryDirectory() as directory:
            service = create_extended_analysis_service(paths=AppDataPaths(Path(directory) / "data"))
            page = ExtendedAnalysisPage(service, SimpleNamespace())
            try:
                page.show()
                page.select_standard("GB 21454-2021")
                page.category.setCurrentIndex(page.category.findData(PROFILE))
                category = page.widgets["category"]
                category.setCurrentIndex(category.findData("风冷单冷"))
                page.widgets["cooling_capacity_w"].setText("14000")
                app.processEvents()
                self.assertTrue(page.form.isRowVisible(page.widgets["seer"]))
                self.assertTrue(page.form.isRowVisible(page.widgets["eer_min"]))
                page.widgets["seer"].setText("5.50")
                page.widgets["eer_min"].setText("2.90")
                QTest.mouseClick(page.button, Qt.MouseButton.LeftButton)
                self.assertEqual("2级", page.result.text().splitlines()[0])
                page.widgets["seer"].setText("5.495")
                page.widgets["eer_min"].setText("3.60")
                QTest.mouseClick(page.button, Qt.MouseButton.LeftButton)
                self.assertEqual("资料不足", page.result.text().splitlines()[0])
                self.assertIn("请提供按标准处理至2位小数的SEER", page.result.text())
                page.widgets["cooling_capacity_w"].setText("14001")
                app.processEvents()
                self.assertTrue(page.form.isRowVisible(page.widgets["seer"]))
                self.assertFalse(page.form.isRowVisible(page.widgets["eer_min"]))
            finally:
                page.close()

    def test_v69_workbook_passes_both_metrics_to_the_same_rule(self):
        self.check_workbook(V69ExtendedTemplateResource())

    def test_current_download_passes_both_metrics_to_the_same_rule(self):
        self.check_workbook(V610ExtendedTemplateResource())

    def check_workbook(self, template):
        entry = next(sheet for sheet in template.entry["sheets"] if PROFILE in sheet.get("profiles", ()))
        columns = {f["field_id"]: f["column"] for f in entry["fields"]}
        with TemporaryDirectory() as directory:
            workspace = Path(directory)
            paths = AppDataPaths(workspace / "data")
            source, output = workspace / "input.xlsx", workspace / "output.xlsx"
            template.download_to(source)
            with closing(load_workbook(source)) as workbook:
                sheet = workbook[entry["sheet_name"]]
                for number, capacity, seer, eer_min in (
                    (4, 14000, "5.50", "2.90"), (5, 14000, "5.50", None),
                    (6, 14001, "5.50", None), (7, 14000, 5.495, 3.60),
                    (8, 14000, "5.495", "3.60"), (9, 14000, "5.500", "3.600"),
                ):
                    for key, value in {
                        "quantity": 1,
                        "device_name": f"表1样例{number}",
                        "category_id": self.service.profiles[PROFILE]["label"],
                        "category": "风冷单冷",
                        "cooling_capacity_w": capacity,
                        "seer": seer,
                        "eer_min": eer_min,
                    }.items():
                        sheet[f"{columns[key]}{number}"] = value
                workbook.save(source)
            service = create_batch_evaluation_service(paths=paths, motor_candidate=True,
                                                      extended=create_extended_analysis_service(paths=paths))
            report = service.evaluate_workbook(source, destination=output, as_of=AS_OF)
            outcomes = {item["outcome"].row_number: item["outcome"] for item in report.outcomes}
            individual = self.evaluate(seer="5.495", eer_min="3.60")
            self.assertEqual(individual.evaluation_status, "INSUFFICIENT_DATA")
            for row in (7, 8):
                outcome = outcomes[row]
                self.assertEqual(outcome.evaluation_status, individual.evaluation_status)
                self.assertEqual(outcome.grade, individual.grade)
                self.assertEqual(outcome.thresholds, individual.thresholds)
                self.assertEqual(outcome.derived["evaluation_provenance"], individual.references)
            with closing(load_workbook(output, read_only=True)) as workbook:
                sheet = workbook[entry["sheet_name"]]
                for number, expected in ((4, "2级"), (5, "无法判定"), (6, "1级"),
                                         (7, "资料不足"), (8, "资料不足"), (9, "1级")):
                    self.assertEqual(expected, sheet[f"{columns['conclusion']}{number}"].value)


if __name__ == "__main__":
    unittest.main()
