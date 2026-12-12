"""用真实 Qt、Application 和旧记录库验证有机热载体锅炉的两条评价路径。"""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from equipeffi.composition import create_boiler_analysis_service, create_pump_analysis_service
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths
from equipeffi.presentation.qt.pages.boiler_analysis import BoilerAnalysisPage
from equipeffi.presentation.qt.pages.records import RecordsPage
from tests.unit.test_motor_qt import _dispose_widget


class OrganicBoilerQtTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.paths = AppDataPaths(Path(temp.name))
        self.service = create_boiler_analysis_service(paths=self.paths)
        self.page = BoilerAnalysisPage(self.service)
        self.addCleanup(_dispose_widget, self.page)
        self.page.show()

    def choose(self, category):
        index = self.page.category.findData(category)
        self.assertGreater(index, 0)
        self.page.category.setCurrentIndex(index)
        self.app.processEvents()

    def fill(self, **values):
        for key, value in values.items():
            self.page.field_inputs[key].setText(value)

    def read_history(self, record):
        # 从另一服务打开历史，只看当时的快照，不执行锅炉评价。
        with patch.object(self.service._calculator, "evaluate", side_effect=AssertionError("不得重算")):
            page = RecordsPage(create_pump_analysis_service(paths=self.paths))
            self.addCleanup(_dispose_widget, page)
            detail = page.show_record(record.record_id)
            return detail, page.inputs_detail.text()

    def test_design_only_limit_equal_and_below_without_grade(self):
        self.choose("organic_only")
        self.assertNotIn("rated_capacity", self.page.field_inputs)
        self.assertNotIn("qnet_kj_kg", self.page.field_inputs)
        self.fill(rated_pressure_mpa="3.8", efficiency_pct="88")
        self.page.evaluate_button.click()
        self.assertIsNone(self.page.last_saved_record_id)
        self.assertIn("设计热效率", self.page.field_errors["design_limit_pct"].text())
        for design, expected in (("88", "达到限定值"), ("88.00000000000001", "未达到限定值")):
            with self.subTest(design=design):
                self.fill(design_limit_pct=design)
                self.page.evaluate_button.click()
                record = self.page._last_outcome.record
                self.assertIsNone(record.grade)
                self.assertEqual(record.input_snapshot["input_contract_revision"], "boiler-input.v2")
                self.assertEqual(record.input_snapshot["raw_input"]["input_contract_revision"], "boiler-input.v2")
                self.assertEqual(self.page.conclusion.text(), expected)
                detail, inputs = self.read_history(record)
                self.assertIn("评价结论：" + expected, detail)
                self.assertNotIn("级热效率限值", detail)
                self.assertIn("额定介质出口压力（MPa）：3.8", inputs)
                self.assertIn(f"设计热效率（%）：{design}", inputs)
                self.assertIn(f"设计限定值：{design}%", inputs)
                self.assertNotIn("三级", inputs)

    def test_recovery_uses_two_saved_limits_and_clears_hidden_design_input(self):
        self.choose("organic_recovery_biomass")
        design = self.page.field_inputs["design_limit_pct"]
        self.assertFalse(design.isEnabled())
        self.fill(rated_pressure_mpa="0.1", rated_capacity="7", qnet_kj_kg="8000", efficiency_pct="88")
        self.assertTrue(design.isEnabled())
        self.fill(design_limit_pct="90")
        self.page.evaluate_button.click()
        record = self.page._last_outcome.record
        self.assertEqual(record.ui_conclusion, "1级")
        self.assertEqual(self.page.conclusion.text(), "1级，未达到限定值")
        self.assertIn("两项均须达到", self.page.explanation.text())
        self.assertIn("三级判定采用值 90%", self.page.explanation.text())
        self.fill(design_limit_pct="75", efficiency_pct="79")
        self.page.evaluate_button.click()
        second = self.page._last_outcome.record
        self.assertNotEqual(record.record_id, second.record_id)
        self.assertFalse(second.result_snapshot["minimum_limit"]["met"])
        self.assertEqual(second.result_snapshot["minimum_limit"]["value"], "80")
        self.fill(qnet_kj_kg="8374")
        self.assertFalse(design.isEnabled())
        self.assertEqual(design.text(), "")
        self.page.evaluate_button.click()
        self.assertNotIn("design_limit_pct", self.page._last_outcome.record.input_snapshot["raw_input"])
        detail, inputs = self.read_history(record)
        self.assertIn("评价结论：1级，未达到限定值", detail)
        self.assertIn("三级判定采用值：90%", detail)
        for text in ("额定热功率（MW）：7", "设计热效率：90%", "表列三级值：80%", "限定值：90%"):
            self.assertIn(text, inputs)
        _, second_inputs = self.read_history(second)
        self.assertIn("设计热效率：75%", second_inputs)
        self.assertIn("限定值：80%", second_inputs)

    def test_switching_back_to_water_preserves_original_input_revision(self):
        self.choose("organic_only")
        self.fill(design_limit_pct="90", efficiency_pct="90", rated_pressure_mpa="0.1")
        self.page.evaluate_button.click()
        self.choose("steam_electric")
        self.assertNotIn("design_limit_pct", self.page.field_inputs)
        self.fill(rated_pressure_mpa="0.1", efficiency_pct="97")
        self.page.evaluate_button.click()
        record = self.page._last_outcome.record
        self.assertEqual(record.input_snapshot["input_contract_revision"], "boiler-input.v1")
        self.assertEqual(record.ui_conclusion, "达到限定值")
        _, inputs = self.read_history(record)
        self.assertIn("额定蒸汽压力（MPa）：0.1", inputs)
        self.assertNotIn("设计热效率", inputs)
