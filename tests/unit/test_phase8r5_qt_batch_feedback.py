"""批量评价页面完成状态、重跑与快捷打开失败反馈回归。"""
from __future__ import annotations

import os
from contextlib import contextmanager
import csv
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QThread, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QLineEdit, QMessageBox, QTableView

import openpyxl

from equipeffi.composition import create_batch_evaluation_service
from equipeffi.infrastructure.excel.pump_workbook_reader import PUMP_SHEET
from equipeffi.infrastructure.excel.template_resource import WorkbookTemplateResource
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths
from equipeffi.infrastructure.persistence.records_migrations import (
    migrate_records_database,
)
from equipeffi.infrastructure.persistence.sqlite_batch_record_repository import (
    SqliteBatchRecordRepository,
)
from equipeffi.presentation.qt.pages.batch import BatchPage


class QtBatchFeedbackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.paths = AppDataPaths(self.root / "app")
        migrate_records_database(self.paths.records_db, app_version="test")
        self.batch = create_batch_evaluation_service(paths=self.paths)
        self.page = BatchPage(self.batch)
        self.addCleanup(self.page.deleteLater)
        self.source = self._make_input()

    def _make_input(self) -> Path:
        path = self.root / "输入.xlsx"
        WorkbookTemplateResource().download_to(path)
        workbook = openpyxl.load_workbook(path)
        sheet = workbook[PUMP_SHEET]
        for column, value in dict(
            B="泵-A", C="M-A", D=1, E="1号车间",
            F="单级单吸清水离心泵", G=100, H=50, I=2900,
            J=45, K="单吸", L=1, M=78,
        ).items():
            sheet[f"{column}4"] = value
        workbook.save(path)
        workbook.close()
        return path

    def _finish_run(self) -> None:
        self.assertTrue(self.page.wait_for_run(120000), "后台批量任务应结束")
        self.app.processEvents()

    def test_template_download_confirms_only_replacing_existing_workbooks(self):
        dialog = "equipeffi.presentation.qt.pages.batch.QFileDialog.getSaveFileName"
        question = "equipeffi.presentation.qt.pages.batch.QMessageBox.question"
        before = self.source.read_bytes()
        with patch(dialog, return_value=(str(self.source), "")), \
                patch(question, return_value=QMessageBox.StandardButton.No) as confirm:
            self.assertIsNone(self.page.export_blank_template())
            confirm.assert_called_once()
        self.assertEqual(self.source.read_bytes(), before)
        with patch(dialog, return_value=(str(self.source), "")), \
                patch(question, return_value=QMessageBox.StandardButton.Yes):
            self.assertTrue(self.source.samefile(self.page.export_blank_template()))
        self.assertNotEqual(self.source.read_bytes(), before)
        with patch(dialog, return_value=(str(self.paths.records_db), "")), \
                patch(question) as confirm:
            self.assertIsNone(self.page.export_blank_template())
            confirm.assert_not_called()
        self.assertIn(".xlsx", self.page.template_status.text())
        self.assertIn("V6.10 填报版", self.page.template_label.text())
        self.assertIn("15 张设备表", self.page.template_label.text())

    def test_complete_issue_export_including_rows_after_tenth(self):
        from equipeffi.application.services.batch_workbook_service import BatchRowIssue

        issues = [BatchRowIssue(row, "INPUT_ERROR", "缺少数量", sheet_name=PUMP_SHEET, field_label="数量")
                  for row in range(4, 10004)]
        examples = ["=1+2", "  ＋1", "\t说明", "\r说明", "\n说明", "\uFEFF@字段", "说明,有逗号"]
        for issue, reason in zip(issues, examples):
            issue.reason = reason
        self.page.last_result = SimpleNamespace(
            source_workbook=str(self.source), summary=SimpleNamespace(issues=issues))

        def inspect_issue_dialog(dialog):
            model = dialog.findChild(QTableView).model()
            self.assertIs(model.sourceModel().rows, issues)
            self.assertEqual(model.rowCount(), 10000)
            dialog.findChild(QLineEdit).setText("10003")
            QTest.qWait(250)
            self.assertEqual(model.rowCount(), 1)
            self.assertEqual(model.index(0, 1).data(), "10003")

        with patch.object(QDialog, "exec", inspect_issue_dialog):
            self.page._view_issues()
        destination = self.root / "问题清单.csv"
        with patch("equipeffi.presentation.qt.pages.batch.QFileDialog.getSaveFileName",
                   return_value=(str(destination), "")):
            self.page._export_issues()
        with destination.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows), 10000)
        self.assertTrue({"单元格", "当前值", "允许值"}.issubset(rows[0]))
        self.assertEqual((rows[-1]["工作表"], rows[-1]["行号"], rows[-1]["字段"]),
                         (PUMP_SHEET, "10003", "数量"))
        self.assertEqual([row["原因"] for row in rows[:len(examples)]],
                         ["'" + value for value in examples[:-1]] + [examples[-1]])

    def test_issue_export_exposes_no_partial_file_if_serialization_fails(self):
        from equipeffi.application.services.batch_workbook_service import BatchRowIssue

        self.page.last_result = SimpleNamespace(
            source_workbook=str(self.source),
            summary=SimpleNamespace(issues=[BatchRowIssue(5, "INPUT_ERROR", "缺少数量")]))
        target = self.root / "问题清单.csv"
        with patch("equipeffi.presentation.qt.pages.batch.QFileDialog.getSaveFileName",
                   return_value=(str(target), "")), patch(
                       "equipeffi.presentation.qt.pages.batch.csv.writer") as csv_writer:
            csv_writer.return_value.writerow.side_effect = [None, OSError("disk full")]
            self.page._export_issues()
        self.assertFalse(target.exists())
        self.assertEqual(list(self.root.glob(".equipeffi-csv-*")), [])
        self.assertIn("无法导出问题清单", self.page.issue_export_status.text())
        target.write_bytes(b"existing result")
        with patch("equipeffi.presentation.qt.pages.batch.QFileDialog.getSaveFileName",
                   return_value=(str(target), "")):
            self.page._export_issues()
        self.assertEqual(target.read_bytes(), b"existing result")
        self.assertEqual(list(self.root.glob(".equipeffi-csv-*")), [])
        self.assertIn("该文件已存在", self.page.issue_export_status.text())

    def test_result_table_splits_standards_and_keeps_sheet_filter_while_sorting(self):
        def counts(quantity, grade):
            return {"data_row_count": 1, "total_quantity": quantity,
                    "evaluated_quantity": quantity, "input_error_rows": 0, "execution_error_rows": 0,
                    "conclusion_quantities": {grade: quantity}}

        motor = {
            "sheet_name": "电动机", "data_row_count": 2, "standard_code": "MULTI",
            "standard_summaries": {"GB 18613-2020": counts(4, "1级"), "GB 30254-2024": counts(12, "2级")},
        }
        pump = {
            "sheet_name": PUMP_SHEET, "standard_code": "GB 19762-2025", "data_row_count": 1,
            "standard_summaries": {"GB 19762-2025": counts(10**20, "3级")},
        }
        summary = SimpleNamespace(sheets=[motor, pump])
        self.page._render_result_table(summary)
        table = self.page.result_table
        self.assertEqual(table.rowCount(), 3)
        self.page.sheet_filter.setCurrentText("电动机")
        table.sortItems(2, Qt.SortOrder.DescendingOrder)
        visible = list(range(table.rowCount()))
        self.assertEqual([table.item(row, 1).text() for row in visible],
                         ["GB 30254-2024", "GB 18613-2020"])
        self.assertEqual([table.item(row, 2).text() for row in visible], ["12", "4"])
        fan_sheets = [
            {"sheet_name": name, "data_row_count": 1,
             "standard_summaries": {"GB 19761-2020": counts(quantity, grade)}}
            for name, quantity, grade in (("离心通风机", 4, "1级"), ("轴流通风机", 7, "2级"))
        ]
        self.page._render_result_table(SimpleNamespace(sheets=fan_sheets))
        self.assertEqual(table.rowCount(), 1)
        self.assertEqual([table.item(0, column).text() for column in (1, 2, 3, 5)],
                         ["GB 19761-2020", "11", "11", "1级 4　2级 7"])
        self.page.sheet_filter.setCurrentText("离心通风机")
        self.assertEqual(table.item(0, 2).text(), "4")

    def test_location_view_preserves_historical_totals_without_inventing_standard(self):
        legacy_summary = SimpleNamespace(location_quantities={"旧车间": 2}, location_unspecified_quantity=3)
        self.page.last_result = SimpleNamespace(summary=legacy_summary)
        with patch.object(self.page, "_show_details_table") as show:
            self.page._view_locations()
        _, headers, rows, _ = show.call_args.args
        self.assertEqual(rows, [
            ("整批", "旧车间", "未记录", 2, None, None),
            ("整批", "（未填写）", "未记录", 3, None, None),
        ])
        self.assertNotIn("1级", headers)

    def test_location_view_displays_standard_and_grade_with_missing_position_separate(self):
        counts = {"total_quantity": 8, "input_error_quantity": 1, "execution_error_quantity": 2,
                  "conclusion_quantities": {"1级": 5}}
        summary = SimpleNamespace(location_standard_summaries={
            "一号车间": {"GB 19762-2025": counts},
            "": {"": {"total_quantity": 3, "input_error_quantity": 3, "execution_error_quantity": 0}},
        })
        self.page.last_result = SimpleNamespace(summary=summary)
        with patch.object(self.page, "_show_details_table") as show:
            self.page._view_locations()
        _, headers, rows, _ = show.call_args.args
        self.assertEqual(headers[-1], "1级")
        self.assertEqual(rows, [
            ("整批", "一号车间", "GB 19762-2025", 8, 1, 2, 5),
            ("整批", "（未填写）", "标准未确定", 3, 3, 0, None),
        ])

    def test_async_completion_replaces_progress_and_persists_batch_record(self):
        destination = self.root / "异步结果.xlsx"
        self.page.set_source(self.source)
        self.page.target_edit.setText(str(destination))

        self.page.start_run()
        self.assertTrue(self.page.busy)
        self._finish_run()

        result = self.page.last_result
        self.assertIsNotNone(result)
        self.assertTrue(destination.exists())
        self.assertFalse(self.page.busy)
        self.assertTrue(self.page.run_button.isEnabled())
        self.assertTrue(self.page.open_result_button.isEnabled())
        self.assertTrue(self.page.open_folder_button.isEnabled())
        self.assertIn("批量评价已完成", self.page.check_label.text())
        self.assertNotIn("正在批量评价", self.page.check_label.text())
        self.assertTrue(result.batch_record_saved)

        records = SqliteBatchRecordRepository(self.paths.records_db).list_batch_records()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].batch_record_id, result.batch_record_id)
        self.assertTrue(all(box.isHidden() for box in self.page.preparation_boxes))
        self.page.retry_button.click()
        self._finish_run()
        self.assertTrue(self.page.result_box.isHidden())
        self.assertTrue(all(not box.isHidden() for box in self.page.preparation_boxes))
        records = SqliteBatchRecordRepository(self.paths.records_db).list_batch_records()
        self.assertEqual(len(records), 1)

    def test_new_run_waits_until_previous_thread_finishes(self):
        self.page.set_source(self.source)
        first = self.root / "第一次.xlsx"
        self.page.target_edit.setText(str(first))
        result = self.page.run()
        self.assertIsNotNone(result)

        entered = threading.Event()
        release = threading.Event()

        class HeldThread(QThread):
            def run(self):
                entered.set()
                release.wait(10)

        previous = HeldThread(self.page)
        previous.finished.connect(self.page._on_thread_finished)
        self.page._thread = previous
        self.page._worker = object()
        self.page._set_busy(True, "正在批量评价…")
        previous.start()
        try:
            self.assertTrue(entered.wait(2), "前一线程应进入可控收尾窗口")
            self.page._on_finished(result)

            self.assertTrue(self.page.busy)
            self.assertIn("批量评价已完成", self.page.check_label.text())
            self.assertFalse(self.page.run_button.isEnabled())
            self.page.target_edit.setText(str(self.root / "第二次.xlsx"))
            self.assertIsNone(self.page.start_run())
            self.assertIs(self.page._thread, previous)
            self.assertTrue(previous.isRunning())
        finally:
            release.set()
            self.assertTrue(previous.wait(2000), "前一线程应能正常收尾")
            self.app.processEvents()

        self.assertIsNone(self.page._thread)
        self.assertFalse(self.page.busy)
        self.assertTrue(self.page.run_button.isEnabled())
        next_thread = self.page.start_run()
        self.assertIsNotNone(next_thread)
        self._finish_run()
        self.assertTrue((self.root / "第二次.xlsx").exists())

    def test_rerun_disables_previous_result_actions_until_new_output_is_ready(self):
        self.page.set_source(self.source)
        first = self.root / "第一次.xlsx"
        self.page.target_edit.setText(str(first))
        self.assertIsNotNone(self.page.run())
        self.assertTrue(self.page.open_result_button.isEnabled())
        self.assertTrue(self.page.open_folder_button.isEnabled())

        destination = self.root / "第二次.xlsx"
        self.page.target_edit.setText(str(destination))
        entered = threading.Event()
        release = threading.Event()
        original = self.batch.evaluate_workbook

        def blocked(*args, **kwargs):
            entered.set()
            if not release.wait(10):
                raise RuntimeError("test worker release timeout")
            return original(*args, **kwargs)

        with patch.object(self.batch, "evaluate_workbook", side_effect=blocked):
            try:
                self.page.start_run()
                self.assertTrue(entered.wait(2), "worker 应开始执行")
                self.assertTrue(self.page.busy)
                self.assertIsNone(self.page.last_result)
                self.assertFalse(self.page.open_result_button.isEnabled())
                self.assertFalse(self.page.open_folder_button.isEnabled())
            finally:
                release.set()
            self._finish_run()

        self.assertTrue(destination.exists())
        self.assertTrue(self.page.open_result_button.isEnabled())
        self.assertTrue(self.page.open_folder_button.isEnabled())
        self.assertIn("批量评价已完成", self.page.check_label.text())

    def test_async_failure_clears_progress_and_keeps_result_actions_disabled(self):
        self.page.set_source(self.source)
        self.page.target_edit.setText(str(self.root / "旧结果.xlsx"))
        self.assertIsNotNone(self.page.run())
        self.assertTrue(self.page.open_result_button.isEnabled())

        def boom(*_args, **_kwargs):
            raise RuntimeError("模拟批量失败")

        self.page.target_edit.setText(str(self.root / "失败结果.xlsx"))
        with patch.object(self.batch, "evaluate_workbook", side_effect=boom):
            self.page.start_run()
            self._finish_run()

        self.assertFalse(self.page.busy)
        self.assertTrue(self.page.run_button.isEnabled())
        self.assertIsNone(self.page.last_result)
        self.assertFalse(self.page.open_result_button.isEnabled())
        self.assertFalse(self.page.open_folder_button.isEnabled())
        self.assertIn("批量评价失败", self.page.check_label.text())
        self.assertNotIn("正在批量评价", self.page.check_label.text())
        self.assertNotIn("RuntimeError", self.page.summary_label.text())

    def test_open_uses_injected_launch_context_and_restores_after_failure(self):
        active = []

        @contextmanager
        def launch_context():
            active.append(True)
            try:
                yield
            finally:
                active.pop()

        page = BatchPage(self.batch, external_launch_context=launch_context)
        self.addCleanup(page.deleteLater)

        def open_path(path):
            self.assertEqual(active, [True])
            raise OSError("external launcher failed")

        with patch("equipeffi.presentation.qt.pages.batch._open_path", side_effect=open_path):
            self.assertFalse(page._try_open_path(self.source))
        self.assertEqual(active, [])

    def test_open_failures_explain_manual_recovery_paths(self):
        self.page.set_source(self.source)
        self.page.target_edit.setText(str(self.root / "打开失败.xlsx"))
        self.assertIsNotNone(self.page.run())
        result = self.page.result_path()
        self.assertIsNotNone(result)
        self.assertEqual(self.page.check_label.textFormat(), Qt.TextFormat.PlainText)
        self.assertTrue(
            self.page.check_label.textInteractionFlags()
            & Qt.TextInteractionFlag.TextSelectableByMouse
        )

        with patch(
            "equipeffi.presentation.qt.pages.batch._open_path",
            return_value=False,
        ) as open_path:
            self.assertFalse(self.page.open_result())
            self.assertIn("文件关联或访问权限", self.page.check_label.text())
            self.assertIn(str(result), self.page.check_label.text())

            self.assertFalse(self.page.open_result_folder())
            self.assertIn("文件资源管理器地址栏", self.page.check_label.text())
            self.assertIn(str(result.parent), self.page.check_label.text())

        self.assertEqual(open_path.call_count, 2)
        self.assertEqual(open_path.call_args_list[0].args[0], result)
        self.assertEqual(open_path.call_args_list[1].args[0], result.parent)


if __name__ == "__main__":
    unittest.main()
