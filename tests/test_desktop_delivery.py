"""下载布局、项目快照、队列、备份和标准说明的交付回归。"""
import csv
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from openpyxl import load_workbook

from equipeffi.application.services.batch_workbook_service import BatchProgress
from equipeffi.composition import create_batch_evaluation_service, create_extended_analysis_service
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths
from equipeffi.infrastructure.persistence.history_backup import copy_history
from equipeffi.presentation.qt.pages.batch import _run_queue
from equipeffi.presentation.qt.pages.standard_guides import GUIDES


class DesktopDeliveryTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.paths = AppDataPaths(self.root / "history")

    def test_project_print_and_online_copy(self):
        batch = create_batch_evaluation_service(paths=self.paths, motor_candidate=True,
                                               extended=create_extended_analysis_service(paths=self.paths))
        path = batch.template_resource.download_to(self.root / "company.xlsx")
        with closing(load_workbook(path)) as book:
            sheets = [sheet for sheet in book if sheet.print_title_rows]
            self.assertEqual(len(sheets), 15)
            for sheet in sheets:
                self.assertEqual(sheet.print_title_rows.replace("$", ""), "1:3")
                self.assertEqual(sheet.print_title_cols.replace("$", ""), "A:B")
                self.assertTrue(sheet.sheet_properties.pageSetUpPr.fitToPage)
                self.assertEqual(sheet.page_setup.orientation, "landscape")
                self.assertEqual(sheet.page_setup.fitToHeight, 0)
                self.assertIn("&P", sheet.oddFooter.right.text)
            self.assertGreater(book["热处理设备"].page_setup.fitToWidth, 1)
            self.assertFalse(book["模板说明"]["B3"].protection.locked)
            book["模板说明"]["B3"] = "青舟试验 & <甲>"
            for key, value in dict(D=1, F="three_phase_induction", G=380, H=50, J=11, K=2, M=94).items():
                book["电动机"][key + "104"] = value
            book.save(path)
        report = batch.evaluate_workbook(path)
        with closing(load_workbook(report.result_workbook)) as book:
            self.assertIn("$U$104", str(book["电动机"].print_area))
            summary = book["评价汇总"]
            self.assertEqual(summary.page_setup.fitToWidth, 1)
            self.assertIn(f"${summary.max_row}", str(summary.print_area))
            self.assertIn("青舟试验 & <甲>", [c.value for c in summary["B"]])
        record, = batch.list_batch_records(keyword="青舟试验")
        self.assertEqual(record.batch_record_id, report.batch_record_id)
        backup = self.root / "copy.sqlite"
        copy_history(self.paths.records_db, backup)
        with closing(sqlite3.connect(backup)) as handle:
            self.assertEqual(handle.execute("SELECT count(*) FROM batch_record").fetchone()[0], 1)
        with self.assertRaises(FileExistsError):
            copy_history(self.paths.records_db, backup)

    def test_queue_failure_does_not_hide_success_or_interpret_formulas(self):
        batch = Mock()
        result = Mock(batch_record_id="test", result_workbook="out.xlsx", batch_record_saved=True)
        result.summary.project_name = "=1+2"
        batch.evaluate_workbook.side_effect = [ValueError("failed"), result]
        paths = [self.root / "one.xlsx", self.root / "two.xlsx"]
        _run_queue(batch, paths, self.root, progress=BatchProgress(lambda *_: None))
        with next(self.root.glob("*.csv")).open(encoding="utf-8-sig") as stream:
            rows = list(csv.reader(stream))
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[2][1], "'=1+2")
        self.assertEqual(rows[2][3], "test")

    def test_cancel_queue_keeps_completed_index(self):
        batch = Mock()
        progress = BatchProgress(lambda *_: None)
        def stop(*args, **kwargs):
            progress.request_cancel()
            return Mock(batch_record_id="saved", result_workbook="saved.xlsx")
        batch.evaluate_workbook.side_effect = stop
        _run_queue(batch, [self.root / "a.xlsx", self.root / "b.xlsx"], self.root, progress=progress)
        self.assertEqual(batch.evaluate_workbook.call_count, 1)
        text = next(self.root.glob("*.csv")).read_text("utf-8-sig")
        self.assertIn("saved.xlsx", text)
        self.assertIn("未运行", text)

    def test_all_guides_distinguish_boundary_and_reference(self):
        self.assertEqual(len(GUIDES), 16)
        for code, guide in GUIDES.items():
            self.assertTrue(all(guide), code)
            self.assertIn("表", guide.basis, code)
            self.assertIn("GB/T", guide.references, code)
