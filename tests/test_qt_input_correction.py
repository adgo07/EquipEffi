"""Qt regression for rejected rated power and same-source batch correction."""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from openpyxl import load_workbook
from PySide6.QtCore import QCoreApplication, QEvent, QMimeData, QPoint, QTimer, Qt
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMenu, QScrollArea, QTableView

from equipeffi.composition import (
    create_batch_evaluation_service,
    create_extended_analysis_service,
    create_motor_analysis_service,
    create_pump_analysis_service,
    create_settings_runtime,
    create_transformer_analysis_service,
)
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths
from equipeffi.infrastructure.persistence.sqlite_batch_record_repository import SqliteBatchRecordRepository
from equipeffi.infrastructure.runtime_logging import close_logging
from equipeffi.presentation.qt.shell import MainWindow


class QtInputCorrectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.paths = AppDataPaths(self.root / "history")
        settings, logger = create_settings_runtime(paths=self.paths)
        self.addCleanup(close_logging, logger)
        self.extended = create_extended_analysis_service(paths=self.paths)
        self.batch = create_batch_evaluation_service(
            paths=self.paths, motor_candidate=True, extended=self.extended,
        )
        self.pump = create_pump_analysis_service(paths=self.paths)
        self.window = MainWindow(
            settings, self.pump,
            transformer=create_transformer_analysis_service(paths=self.paths),
            motor=create_motor_analysis_service(paths=self.paths),
            extended=self.extended, batch=self.batch, data_location=self.paths.root,
        )
        self.addCleanup(self.close_window)
        self.window.show()
        self.window.activateWindow()
        QTest.qWait(30)

    def close_window(self):
        self.window.batch_page.wait_for_run(120000)
        self.window.close()
        self.window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()

    def count_single_records(self):
        with closing(sqlite3.connect(self.paths.records_db)) as connection:
            return connection.execute("SELECT COUNT(*) FROM record").fetchone()[0]

    def choose(self, combo, value):
        index = combo.findData(value)
        self.assertGreaterEqual(index, 0, value)
        combo.setCurrentIndex(index)

    def verify_rejected_power(self, power, button, result, *, old_value, corrected_value, conclusion="1级"):
        power.setText(old_value)
        power.setCursorPosition(len(old_value))
        QTest.keyClicks(power, "abc")
        self.assertEqual(power.text(), old_value)
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        self.assertIn("额定", power.numeric_error.text())
        self.assertIn("十进制", power.numeric_error.text())
        self.assertIn("清空或全选后重填", power.numeric_error.text())
        self.assertTrue(power.numeric_error.isVisible())
        self.assertTrue(power.hasFocus())
        self.assertIn("未形成分析记录", result.text())
        self.assertEqual(self.count_single_records(), 0)

        power.selectAll()
        QTest.keyClicks(power, "-5")
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        self.assertIn("负数", power.numeric_error.text())
        self.assertIn("大于0", power.numeric_error.text())
        self.assertIn("未形成分析记录", result.text())
        self.assertEqual(self.count_single_records(), 0)

        power.selectAll()
        QTest.keyClicks(power, "12x3")
        self.assertEqual(power.text(), "123")
        QTest.keyClick(power, Qt.Key.Key_Backspace)
        self.assertEqual(power.text(), "12")
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        self.assertIn("十进制", power.numeric_error.text())
        self.assertIn("未形成分析记录", result.text())
        self.assertEqual(self.count_single_records(), 0)

        power.selectAll()
        QTest.keyClicks(power, corrected_value)
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        self.assertEqual(power.text(), corrected_value)
        self.assertTrue(power.numeric_error.isHidden())
        self.assertTrue(result.text().startswith(conclusion))
        self.assertEqual(self.count_single_records(), 1)

    def test_standard_search_accepts_pasted_codes_and_workbook_sheet_names(self):
        self.window.open_standards()
        page = self.window.standards_page
        code = "GB 19762-2025"
        page.standard_workbooks = {code: ("企业泵台账",)}
        for text in ("gb19762-2025", "ＧＢ　１９７６２—２０２５", "企业泵台账"):
            with self.subTest(text=text):
                page.search.setText(text)
                self.assertEqual(page.table.rowCount(), 1)
                self.assertEqual(page.table.item(0, 0).text(), code)
                self.assertEqual(page.search.text(), text)

    def test_locked_stage_replaces_rejected_input_and_rejected_edit_marks_result_stale(self):
        self.window.open_analysis(standard_code="GB 19762-2025")
        page = self.window.analysis_page
        self.choose(page.category, "多级清水离心泵")
        QTest.keyClicks(page.stages, "2x")
        self.assertTrue(page.stages.numeric_error.isVisible())
        self.choose(page.category, "单级单吸清水离心泵")
        self.assertFalse(page.stages.isEnabled())
        self.assertTrue(page.stages.numeric_error.isHidden())
        for key, value in dict(QBEP="100", HBEP="50", speed="2900", efficiency="90").items():
            page.point_inputs[key].setText(value)
        page.evaluate_button.click()
        self.assertEqual(page.conclusion.text(), "1级")
        self.assertTrue(page.view_record_button.isVisible())
        self.assertTrue(page.stale_label.isHidden())

        efficiency = page.point_inputs["efficiency"]
        QTest.keyClicks(efficiency, "x")
        self.assertEqual(efficiency.text(), "90")
        self.assertTrue(efficiency.numeric_error.isVisible())
        self.assertTrue(page.stale_label.isVisible())
        self.assertTrue(page.view_record_button.isHidden())
        page.evaluate_button.click()
        self.assertEqual(self.count_single_records(), 1)

    def test_motor_rejects_invalid_power_without_using_retained_old_value(self):
        self.window.open_analysis(standard_code="GB 18613-2020")
        page = self.window.motor_analysis_page
        self.choose(page.category, "three_phase_induction")
        fields = {
            "rated_voltage_v": "380", "rated_frequency_hz": "50",
            "poles": "2", "rated_efficiency_pct": "94",
        }
        for key, value in fields.items():
            page.field_inputs[key].setText(value)
        self.verify_rejected_power(
            page.field_inputs["rated_output_power_kw"], page.evaluate_button, page.conclusion,
            old_value="5.5", corrected_value="11",
        )
        for key, value in fields.items():
            self.assertEqual(page.field_inputs[key].text(), value)
        self.assertEqual(page.last_record_status, "SAVED")
        record = self.pump.open_record(page.last_saved_record_id)
        self.assertEqual(record.input_snapshot["rated_output_power_kw"], "11")
        for key, value in fields.items():
            self.assertEqual(record.input_snapshot[key], value)

    def test_switching_pump_category_restores_its_own_inputs(self):
        self.window.open_analysis(standard_code="GB 32030-2022")
        page = self.window.extended_page
        self.choose(page.category, "submersible_small")
        self.choose(page.widgets["pump_variant"], "QXR")
        page.widgets["pump_unit_efficiency"].setText("61.5")
        page.category.setCurrentIndex(0)
        self.choose(page.category, "submersible_small")
        self.assertEqual(page.widgets["pump_variant"].currentData(), "QXR")
        self.assertEqual(page.widgets["pump_unit_efficiency"].text(), "61.5")
        self.assertEqual(self.count_single_records(), 0)

    def test_extended_pump_retains_classification_and_saves_only_corrected_result(self):
        self.window.open_analysis(standard_code="GB 32030-2022")
        page = self.window.extended_page
        self.choose(page.category, "submersible_small")
        self.choose(page.widgets["pump_variant"], "QXR")
        page.widgets["specified_unit_efficiency"].setText("60")
        page.widgets["pump_unit_efficiency"].setText("61.5")
        self.verify_rejected_power(
            page.widgets["rated_power"], page.button, page.result,
            old_value="4", corrected_value="3", conclusion="无法判定",
        )
        record = self.extended.records.load_record(page.record_id)
        self.assertEqual(record.input_snapshot["rated_power"], "3")
        self.assertEqual(record.input_snapshot["pump_variant"], "QXR")
        self.assertEqual(record.input_snapshot["pump_unit_efficiency"], "61.5")
        self.assertIsNone(record.grade)
        self.assertIn("达到1级效率限值", page.result.text())

    def test_extended_result_survives_save_failure_and_can_be_retried(self):
        self.window.open_analysis(standard_code="GB 19761-2020")
        page = self.window.extended_page
        self.choose(page.category, "centrifugal_fan")
        page.widgets["size_number"].setText("6")
        with patch.object(self.extended.records, "append_record", side_effect=sqlite3.OperationalError("read-only")):
            page.button.click()
        self.assertIn("无法判定", page.result.text())
        self.assertIn("历史记录保存失败", page.result.text())
        self.assertIsNone(page.record_id)
        self.assertTrue(page.record.isHidden())
        self.assertEqual(self.extended.records.list_records(), [])
        page.button.click()
        self.assertTrue(page.record_id)
        self.assertIsNotNone(self.extended.records.load_record(page.record_id))
        with patch.object(self.extended, "evaluate", side_effect=RuntimeError("calculation failed")):
            page.button.click()
        self.assertIn("分析未能完成", page.result.text())
        self.assertIn("本次未形成记录", page.result.text())
        self.assertNotIn("无法判定", page.result.text())
        self.assertIsNone(page.record_id)

    def test_mouse_selection_and_context_menu_paste_replace_rejected_input(self):
        self.window.open_analysis(standard_code="GB 18613-2020")
        page = self.window.motor_analysis_page
        self.choose(page.category, "three_phase_induction")
        for key, value in {
            "rated_voltage_v": "380", "rated_frequency_hz": "50",
            "poles": "2", "rated_efficiency_pct": "94",
        }.items():
            page.field_inputs[key].setText(value)
        power = page.field_inputs["rated_output_power_kw"]
        page.findChild(QScrollArea).ensureWidgetVisible(power)
        power.setFocus()
        QTest.keyClicks(power, "12x3")
        self.assertEqual(power.text(), "123")
        self.assertIn("清空或全选后重填", power.numeric_error.text())
        clipboard = self.app.clipboard()
        offscreen = self.app.platformName() == "offscreen"
        previous = QMimeData()
        if not offscreen and (original := clipboard.mimeData()):
            for mime_type in original.formats():
                previous.setData(mime_type, original.data(mime_type))

        def paste():
            if offscreen:
                menu = power.createStandardContextMenu()
                action = next(action for action in menu.actions() if action.objectName() == "edit-paste")
                action.trigger()
                menu.deleteLater()
                return
            position = QPoint(10, power.height() // 2)
            clicked = []

            def click_menu_action():
                menu = self.app.activePopupWidget()
                if isinstance(menu, QMenu):
                    for action in menu.actions():
                        if action.objectName() == "edit-paste":
                            QTest.mouseClick(menu, Qt.MouseButton.LeftButton,
                                             pos=menu.actionGeometry(action).center())
                            clicked.append(True)
                            return
                    menu.close()

            QTimer.singleShot(25, click_menu_action)
            event = QContextMenuEvent(
                QContextMenuEvent.Reason.Mouse, position, power.mapToGlobal(position),
            )
            self.app.sendEvent(power, event)
            QTest.qWait(50)
            self.assertEqual(clicked, [True])

        try:
            # A partial paste must not make the earlier rejected input valid.
            power.setCursorPosition(len(power.text()))
            clipboard.setText("4")
            paste()
            self.assertEqual(power.text(), "1234")
            self.assertIn("清空或全选后重填", power.numeric_error.text())
            QTest.mouseClick(page.evaluate_button, Qt.MouseButton.LeftButton)
            self.assertEqual(self.count_single_records(), 0)

            # Clicking a numeric word selects the whole field without keyboard shortcuts.
            position = QPoint(10, power.height() // 2)
            QTest.mouseDClick(power, Qt.MouseButton.LeftButton, pos=position)
            self.assertEqual(power.selectedText(), "1234")
            clipboard.setText("11")
            paste()
            self.assertEqual(power.text(), "11")
            self.assertTrue(power.numeric_error.isHidden())
            QTest.mouseClick(page.evaluate_button, Qt.MouseButton.LeftButton)
            self.assertEqual(page.conclusion.text(), "1级")
            self.assertEqual(self.count_single_records(), 1)
        finally:
            if offscreen:
                clipboard.clear()
            elif clipboard.ownsClipboard() and clipboard.text() in {"4", "11"}:
                clipboard.setMimeData(previous)

    def test_batch_points_to_original_workbook_and_reloads_corrected_rows(self):
        page = self.window.batch_page
        self.window.open_batch()
        source = self.root / "输入.xlsx"
        self.batch.template_resource.download_to(source)
        with closing(load_workbook(source)) as workbook:
            sheet = workbook["电动机"]
            for row, power in ((4, "文字"), (5, -2)):
                for column, value in {
                    "B": f"电机-{row}", "D": 1, "F": "three_phase_induction", "G": 380,
                    "H": 50, "J": power, "K": 2, "M": 94,
                }.items():
                    sheet[f"{column}{row}"] = value
            workbook.save(source)
        original_bytes = source.read_bytes()
        page.set_source(source)
        page.target_edit.setText(str(self.root / "首次结果.xlsx"))
        QTest.mouseClick(page.run_button, Qt.MouseButton.LeftButton)
        self.assertTrue(page.wait_for_run(120000))
        first = page.last_result
        self.assertIsNotNone(first)
        self.assertEqual(first.summary.input_error_rows, 2)
        self.assertIn("请按问题清单修改输入工作簿", page.issue_label.text())
        self.assertIn("2 条", page.view_issues_button.text())

        def inspect_issues(dialog):
            model = dialog.findChild(QTableView).model()
            self.assertEqual(model.rowCount(), 2)
            self.assertEqual({model.index(i, 1).data() for i in range(2)}, {"4", "5"})
            for i in range(2):
                self.assertEqual(model.index(i, 0).data(), "电动机")
                self.assertIn("额定", model.index(i, 4).data())

        with patch.object(QDialog, "exec", inspect_issues):
            page.view_issues_button.click()
        QTest.mouseClick(page.extra_toggle, Qt.MouseButton.LeftButton)
        self.assertTrue(page.open_source_button.isVisible())
        with patch.object(page, "_try_open_path", return_value=True) as open_path:
            QTest.mouseClick(page.open_source_button, Qt.MouseButton.LeftButton)
        self.assertEqual(open_path.call_args.args[0], source)
        self.assertEqual(source.read_bytes(), original_bytes)

        with closing(load_workbook(source)) as workbook:
            sheet = workbook["电动机"]
            sheet["J4"], sheet["J5"] = 11, 11
            workbook.save(source)
        corrected_bytes = source.read_bytes()
        QTest.mouseClick(page.retry_button, Qt.MouseButton.LeftButton)
        self.assertTrue(page.wait_for_run(120000))
        self.assertTrue(page.run_button.isEnabled())
        page.target_edit.setText(str(self.root / "修正结果.xlsx"))
        QTest.mouseClick(page.run_button, Qt.MouseButton.LeftButton)
        self.assertTrue(page.wait_for_run(120000))
        second = page.last_result
        self.assertIsNotNone(second)
        self.assertEqual(second.summary.input_error_rows, 0)
        self.assertTrue(page.open_source_button.isHidden())
        with closing(load_workbook(self.root / "修正结果.xlsx", read_only=True)) as workbook:
            sheet = workbook["电动机"]
            self.assertEqual([sheet["Q4"].value, sheet["Q5"].value], ["1级", "1级"])
            self.assertEqual([sheet["G4"].value, sheet["G5"].value], [380, 380])
        self.assertEqual(source.read_bytes(), corrected_bytes)
        records = SqliteBatchRecordRepository(self.paths.records_db).list_batch_records()
        self.assertEqual(
            {record.batch_record_id for record in records},
            {first.batch_record_id, second.batch_record_id},
        )
        self.assertEqual(len(records), 2)
        self.assertEqual(self.count_single_records(), 0)
