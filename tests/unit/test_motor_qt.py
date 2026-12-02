"""电机Qt与真实Application的条件字段和快照验证。"""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import tempfile
import unittest
from pathlib import Path
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication, QComboBox, QLineEdit, QGroupBox
from equipeffi.application.services.motor_analysis_service import MotorAnalysisRequest
from equipeffi.composition import create_motor_analysis_service, create_pump_analysis_service
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths
from equipeffi.presentation.qt.pages.motor_analysis import MotorAnalysisPage
from equipeffi.presentation.qt.pages.records import RecordsPage


def _dispose_widget(widget) -> None:
    """Close the widget and flush deferred C++ destruction before the next test."""
    if widget is None:
        return
    try:
        widget.close()
    except RuntimeError:  # already destroyed
        return
    widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    QCoreApplication.processEvents()


class MotorQtTests(unittest.TestCase):
    def test_text_frequency_and_unlisted_even_poles_are_scope_results(self):
        with tempfile.TemporaryDirectory() as directory:
            service = create_motor_analysis_service(paths=AppDataPaths(Path(directory)))
            page = MotorAnalysisPage(service)
            try:
                page.category.setCurrentIndex(page.category.findData("three_phase_induction"))
                self.assertIsInstance(page.field_inputs["poles"], QLineEdit)
                for key, value in dict(rated_voltage_v="380", rated_frequency_hz="5～120",
                                       rated_output_power_kw="0.14", poles="4",
                                       rated_efficiency_pct="71.43").items():
                    page.field_inputs[key].setText(value)
                self.assertEqual(page.evaluate().ui_conclusion, "不在范围")
                self.assertEqual(page.last_record_status, "SAVED")
                page.field_inputs["rated_frequency_hz"].setText("50")
                page.field_inputs["poles"].setText("10")
                self.assertEqual(page.evaluate().ui_conclusion, "不在范围")
                self.assertEqual(page.last_record_status, "SAVED")
                page.field_inputs["poles"].setText("3")
                self.assertIsNone(page.evaluate())
                self.assertIsNone(page.last_saved_record_id)
                self.assertIn("正偶数", page.field_inputs["poles"].numeric_error.text())
                self.assertNotEqual(page.last_record_status, "SAVED")
            finally:
                _dispose_widget(page)

    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def test_motor_identity_and_explicit_categories(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = AppDataPaths(Path(directory))
            service = create_motor_analysis_service(paths=paths)
            page = MotorAnalysisPage(service)
            try:
                categories = (page.category.itemText(i) for i in range(1, page.category.count()))
                self.assertTrue(all("GB " in label for label in categories))
                page.category.setCurrentIndex(page.category.findData("three_phase_induction"))
                self.assertIsNone(page.evaluate())
                self.assertIn("请先填写设备资料", page.conclusion.text())
                self.assertIsNone(page.last_saved_record_id)
                identity = dict(project_name="工厂抽查", equipment_no="M-02", location="轧制线")
                for key, value in identity.items():
                    page.identity_inputs[key].setText(f"  {value}  ")
                page.category.setCurrentIndex(page.category.findData("UNCERTAIN_CATEGORY"))
                self.assertEqual(page.evaluate().evaluation_status, "INSUFFICIENT_DATA")
                snapshot = service._records.load_record(page.last_saved_record_id).input_snapshot
                self.assertEqual({key: snapshot[key] for key in identity}, identity)
            finally:
                _dispose_widget(page)

    def test_category_fields_and_real_history(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = AppDataPaths(Path(directory))
            service = create_motor_analysis_service(paths=paths)
            page = MotorAnalysisPage(service)
            records = None
            default_history = None
            try:
                page.category.setCurrentIndex(page.category.findData("ac_fan_capacitor_run"))
                self.assertNotIn("max_nameplate_speed_rpm", page.field_inputs)
                page.category.setCurrentIndex(page.category.findData("ac_fan_brushless_dc"))
                self.assertIn("max_nameplate_speed_rpm", page.field_inputs)
                page.category.setCurrentIndex(page.category.findData("three_phase_induction"))
                for condition in ("单速", "封闭自扇冷", "N设计", "连续工作制"):
                    self.assertIn(condition, page.scope_hint.text())
                self.assertFalse(page.scope_hint.isHidden())
                for key, value in dict(rated_voltage_v="380", rated_frequency_hz="50",
                                       rated_output_power_kw="0.14", poles="4",
                                       rated_efficiency_pct="71.43").items():
                    widget = page.field_inputs[key]
                    if isinstance(widget, QComboBox):
                        index = next(i for i in range(widget.count()) if str(widget.itemData(i)) == value)
                        widget.setCurrentIndex(index)
                    else:
                        widget.setText(value)
                result = page.evaluate()
                self.assertEqual(result.ui_conclusion, "3级")
                self.assertEqual(page.last_record_status, "SAVED")
                self.assertIn("71.43", page.thresholds_label.text())
                records = RecordsPage(create_pump_analysis_service(paths=paths), motor=service)
                text = records.show_record(page._last_outcome.record.record_id)
                self.assertIn("3级", text)
                self.assertIn("71.43", text)
                default_history = RecordsPage(create_pump_analysis_service(paths=paths))
                self.assertTrue(any("三相异步电动机" in default_history.list.item(row, 1).text()
                                    for row in range(default_history.list.rowCount())))
                self.assertFalse(any("three_phase_induction" in default_history.list.item(row, 1).text()
                                     for row in range(default_history.list.rowCount())))
                restored = default_history.show_record(page._last_outcome.record.record_id)
                self.assertIn("三相异步电动机", restored)
                self.assertNotIn("three_phase_induction", restored)
                self.assertNotIn("AS_DECLARED_BY_FIELD", restored)
                self.assertIn("额定效率", restored)
                self.assertIn("额定电压（V）：380", restored)
                self.assertNotIn("efficiency_basis_status", page.field_inputs)
                self.assertNotIn("实测效率与口径", [group.title() for group in page.findChildren(QGroupBox)])
                self.assertTrue(page.fields_group.isAncestorOf(page.field_inputs["rated_efficiency_pct"]))
                self.assertNotIn("保存时软件状态：测试支持", restored)
                self.assertEqual(result.support_status, "SUPPORTED")
                snapshot = default_history.service.open_record(page._last_outcome.record.record_id)
                default_history._render_technical(snapshot, snapshot.result_snapshot)
                self.assertIn("支持状态：正式支持", default_history.technical.text())
                self.assertNotIn("支持状态：—", default_history.technical.text())
                # Render an older immutable snapshot with the current product services.
                from copy import deepcopy
                from dataclasses import replace
                from hashlib import sha256
                old_result = deepcopy(snapshot.result_snapshot)
                old_result["support_status"] = "IMPLEMENTED"
                older = replace(snapshot, record_id="legacy-" + snapshot.record_id,
                                result_snapshot=old_result)
                service._records.append_record(older)
                database_before = sha256(paths.records_db.read_bytes()).hexdigest()
                restored = default_history.show_record(older.record_id)
                self.assertIn("保存时软件状态：测试支持", restored)
                self.assertEqual(default_history.service.open_record(older.record_id), older)
                self.assertEqual(sha256(paths.records_db.read_bytes()).hexdigest(), database_before)
            finally:
                _dispose_widget(default_history)
                _dispose_widget(records)
                _dispose_widget(page)

    def test_legacy_record_keeps_measured_label_and_kv_without_recalculation(self):
        from hashlib import sha256
        with tempfile.TemporaryDirectory() as directory:
            paths = AppDataPaths(Path(directory))
            service = create_motor_analysis_service(paths=paths)
            outcome = service.analyze_and_record(MotorAnalysisRequest(dict(
                category_id="three_phase_induction", rated_voltage_kv="0.38", rated_frequency_hz="50",
                rated_output_power_kw="0.14", poles="4", measured_efficiency_pct="71.43")))
            page = RecordsPage(create_pump_analysis_service(paths=paths), motor=service)
            try:
                before = sha256(paths.records_db.read_bytes()).hexdigest()
                text = page.show_record(outcome.record.record_id)
                self.assertIn("额定电压（kV）：0.38", text)
                self.assertIn("实测效率", text)
                self.assertEqual(sha256(paths.records_db.read_bytes()).hexdigest(), before)
            finally:
                _dispose_widget(page)
    def test_candidate_shell_routes_motor_and_displays_standard(self):
        from equipeffi.composition import create_settings_runtime, create_transformer_analysis_service
        from equipeffi.presentation.qt.shell import MainWindow
        from equipeffi.infrastructure.runtime_logging import close_logging
        with tempfile.TemporaryDirectory() as directory:
            paths = AppDataPaths(Path(directory))
            settings, logger = create_settings_runtime(paths=paths)
            window = None
            try:
                window = MainWindow(settings, create_pump_analysis_service(paths=paths),
                                    transformer=create_transformer_analysis_service(paths=paths),
                                    motor=create_motor_analysis_service(paths=paths))
                self.assertIn("电动机能效分析", window.windowTitle())
                self.assertNotIn("验收候选", window.windowTitle())
                self.assertEqual(window.standards_page.table.item(2, 0).text(), "GB 18613-2020")
                window.open_analysis(standard_code="GB 18613-2020")
                self.assertIs(window.device_analysis_page.pages.currentWidget(), window.motor_analysis_page)
                window.standards_page.open_detail(2)
                self.assertIn("电动机能效", window.standards_page.detail_heading.text())
                self.assertEqual(window.standards_page.table.item(2, 4).text(), "正式支持")
                window.open_analysis(standard_code="GB 30254-2024")
                self.assertIs(window.device_analysis_page.pages.currentWidget(), window.motor_analysis_page)
                self.assertEqual(window.motor_analysis_page.category.currentData(), "gb30254_cage_induction")
                window.open_analysis(standard_code="UNKNOWN")
                self.assertEqual(window.pages.currentWidget(), window.standards_page)
                window.open_analysis(standard_code="GB 18613-2020")
                self.assertIn("GB 18613", window.motor_analysis_page.standard_title.text())
            finally:
                _dispose_widget(window)
                close_logging(logger)
