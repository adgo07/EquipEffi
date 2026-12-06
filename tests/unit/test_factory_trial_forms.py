"""Small-window controls and home navigation for the factory trial."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication, QScrollArea

from equipeffi.composition import create_settings_runtime, create_standard_runtime
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths
from equipeffi.infrastructure.runtime_logging import close_logging
from equipeffi.presentation.qt.pages.home import HomePage
from equipeffi.presentation.qt.shell import MainWindow


class FactoryTrialFormsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def dispose(self, widget):
        widget.close()
        widget.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_small_shell_keeps_actions_visible_and_accepts_category_only_results(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        paths = AppDataPaths(Path(directory.name))
        settings, logger = create_settings_runtime(paths=paths)
        self.addCleanup(close_logging, logger)
        runtime = create_standard_runtime(paths=paths)
        window = MainWindow(settings, runtime=runtime, data_location=paths.root)
        self.addCleanup(self.dispose, window)
        window.resize(800, 600)
        window.show()

        cases = (
            ("GB 19762-2025", window.analysis_page, "不确定类别", False),
            ("GB 20052-2024", window.transformer_analysis_page, "UNCERTAIN_CATEGORY", False),
            ("GB 18613-2020", window.motor_analysis_page, "UNCERTAIN_CATEGORY", True),
            ("GB 19153-2019", window.compressor_analysis_page, "UNCERTAIN_CATEGORY", True),
            ("GB 24500-2020", window.boiler_analysis_page, "UNCERTAIN_CATEGORY", True),
            ("GB 19577-2024", window.extended_page, "其他类别", True),
        )
        for code, page, category, records_category_only in cases:
            with self.subTest(code=code):
                window.open_analysis(standard_code=code)
                self.app.processEvents()
                extended = page is window.extended_page
                button = page.button if extended else page.evaluate_button
                scroll = page.findChild(QScrollArea)
                self.assertTrue(button.isVisibleTo(window))
                self.assertFalse(scroll.isAncestorOf(button))
                self.assertTrue(window.rect().contains(button.mapTo(window, button.rect().bottomRight())))
                selection = page.widgets["category"] if extended else page.category
                option = selection.findData(category)
                self.assertGreaterEqual(option, 0)
                selection.setCurrentIndex(option)
                button.click()
                record_id = page.record_id if extended else page.last_saved_record_id
                if records_category_only:
                    self.assertEqual(runtime.records.open_record(record_id).standard_code, code)
                else:
                    self.assertIsNone(record_id)
                    expected = "无法评价" if code == "GB 19762-2025" else "无法判定"
                    self.assertEqual(page.conclusion.text(), expected)
        self.assertEqual(len(runtime.records.list_records()), 4)

    def test_home_batch_shortcut_uses_latest_saved_snapshot_and_reports_reload_errors(self):
        navigator = Mock()
        history = Mock()
        history.list_batch_records.return_value = []
        page = HomePage(None, navigator, batch_history=history)
        self.addCleanup(self.dispose, page)
        self.assertIn("暂无", page.recent_batch_status.text())
        self.assertTrue(page.recent_batch_button.isHidden())
        self.assertTrue(page.task_buttons[2].property("recommendedAction"))
        self.assertFalse(page.task_buttons[1].isCheckable())

        history.list_batch_records.return_value = [SimpleNamespace(
            batch_record_id="batch-1", source_file_name="轧制线.xlsx", evaluation_date="2026-12-02", total_quantity=14)]
        page.refresh()
        history.list_batch_records.assert_called_with(limit=1)
        self.assertIn("轧制线.xlsx", page.recent_batch_status.text())
        self.assertIn("14 台", page.recent_batch_status.text())
        page.recent_batch_button.click()
        navigator.open_batch_record.assert_called_once_with("batch-1")

        history.list_batch_records.side_effect = OSError("unable to open the database")
        with self.assertLogs("equipeffi.qt.home", level="ERROR"):
            page.refresh()
        self.assertIn("无法读取", page.recent_batch_status.text())
        self.assertTrue(page.recent_batch_button.isHidden())
        self.assertFalse(page.retry_button.isHidden())
