"""工业锅炉混合台账中，等级、限定值和未明确换热方式的旧类别必须分开解释。"""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from openpyxl import load_workbook
from PySide6.QtWidgets import QApplication, QLabel

from equipeffi.application.services.batch_summary_formatter import batch_balance_lines
from equipeffi.application.services.boiler_analysis_service import BoilerAnalysisRequest, ORGANIC_NOTICE
from equipeffi.composition import create_batch_evaluation_service, create_boiler_analysis_service, create_pump_analysis_service
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths
from equipeffi.presentation.qt.pages.boiler_analysis import BoilerAnalysisPage
from equipeffi.presentation.qt.pages.batch import BatchPage
from equipeffi.presentation.qt.pages.records import RecordsPage
from tests.test_boiler_product import LOW_ROW, save_input
from tests.unit.test_motor_qt import _dispose_widget


class BoilerManagerTests(unittest.TestCase):
    def test_organic_choices_replace_legacy_category_and_clear_water_result(self):
        app = QApplication.instance() or QApplication([])
        with TemporaryDirectory() as directory:
            service = create_boiler_analysis_service(paths=AppDataPaths(Path(directory)))
            page = BoilerAnalysisPage(service)
            self.addCleanup(_dispose_widget, page)
            page.show()
            page.category.setCurrentIndex(page.category.findData("steam_electric"))
            page.field_inputs["device_name"].setText("锅炉甲")
            page.field_inputs["rated_pressure_mpa"].setText("0.1")
            page.field_inputs["efficiency_pct"].setText("98")
            page.evaluate_button.click()
            self.assertTrue(page.result_group.isVisible())
            self.assertEqual(page.category.findData("ORGANIC_HEAT_CARRIER"), -1)
            self.assertGreater(page.category.findData("organic_recovery_biomass"), 0)
            page.category.setCurrentIndex(page.category.findData("organic_only"))
            app.processEvents()
            self.assertTrue(page.evaluate_button.isEnabled())
            self.assertFalse(page.result_group.isVisible())
            self.assertEqual(page.field_inputs["efficiency_pct"].text(), "")
            self.assertTrue(page.field_inputs["design_limit_pct"].isVisible())
            text = " ".join(w.text() for w in page.fields_group.findChildren(QLabel) if w.isVisible())
            for term in ("额定介质出口压力", "仅换热", "不判能效等级"):
                self.assertIn(term, text)
            self.assertNotIn("未开放", text)
            outcome = service.analyze_and_record(BoilerAnalysisRequest({"category_id": "ORGANIC_HEAT_CARRIER"}))
            self.assertIsNone(outcome.record)
            self.assertEqual(outcome.result.explanation, ORGANIC_NOTICE)
            page.category.setCurrentIndex(page.category.findData("steam_gas"))
            self.assertEqual(page.field_inputs["device_name"].text(), "锅炉甲")
            self.assertTrue(page.evaluate_button.isEnabled())

    def test_mixed_boiler_reconciliation_is_visible_in_excel_and_saved_summary(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            paths = AppDataPaths(root / "data")
            batch = create_batch_evaluation_service(paths=paths)
            source = save_input(root / "input.xlsx", {
                4: LOW_ROW,
                5: dict(D=3, F="固定式水介质蒸汽锅炉／电加热", I="0.1", L=97),
                6: dict(D=4, F="有机热载体锅炉（未开放）", I="0.1", L=98, R="待核对"),
            }, template=batch.template_resource.download_to(root / "blank.xlsx"))
            result = batch.evaluate_workbook(source)
            self.assertEqual(result.summary.unevaluated_quantity, 4)
            self.assertEqual(result.summary.conclusion_quantities, {"1级": 2, "达到限定值": 3})
            snapshot = batch.open_batch_record(result.batch_record_id).summary
            line, = [s for s in batch_balance_lines(snapshot) if s.startswith("工业锅炉限定值核对")]
            self.assertIn("达到限定值 3 台，未达到限定值 2 台", line)
            self.assertIn("请勿相加", line)
            app = QApplication.instance() or QApplication([])
            page = BatchPage(batch)
            self.addCleanup(_dispose_widget, page)
            page._on_finished(result)
            self.assertIn(line, page.summary_label.text())
            history = RecordsPage(create_pump_analysis_service(paths=paths), batch=batch)
            self.addCleanup(_dispose_widget, history)
            self.assertIn(line, history.show_batch_record(result.batch_record_id))
            with closing(load_workbook(result.result_workbook, read_only=True)) as book:
                self.assertIn(line, [row[0] for row in book["评价汇总"].values])
                sheet = book["工业锅炉"]
                self.assertEqual(sheet["P6"].value, "未开放")
                self.assertEqual(sheet["R6"].value, "待核对")
                self.assertIn(ORGANIC_NOTICE, sheet["S6"].value)

    def test_old_snapshots_without_limit_counts_are_not_reconstructed(self):
        for old in ({}, {"boiler_minimum_limit": {"rows": {"达到限定值": 2}}},
                    {"boiler_minimum_limit": "旧记录"}, {"boiler_minimum_limit": {"quantities": None}}):
            self.assertNotIn("工业锅炉限定值核对", " ".join(batch_balance_lines(old)))
