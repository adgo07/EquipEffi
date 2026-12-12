"""独立体验审查的固定旧版填报文件，贯穿导入、评价、写出、历史回读。"""
from contextlib import closing
from dataclasses import replace
from datetime import date
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import load_workbook

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from equipeffi.composition import create_batch_evaluation_service, create_pump_analysis_service
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths
from equipeffi.presentation.qt.pages.batch import BatchPage
from equipeffi.presentation.qt.pages.records import RecordsPage


FIXTURE = Path(__file__).resolve().parent / "fixtures/source_evidence/nameplates-169.xlsx"


class BatchDeliveryAcceptance(unittest.TestCase):
    def test_original_mixed_batch_reconciles_and_preserves_nameplate_results(self):
        digest = sha256(FIXTURE.read_bytes()).hexdigest()
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = AppDataPaths(root / "history")
            batch = create_batch_evaluation_service(paths=paths)
            source = batch.preflight_workbook(FIXTURE)
            counts = batch.preflight_counts(source)
            self.assertEqual(169, sum(item.known_quantity for item in counts.values()))
            self.assertEqual(0, sum(item.invalid_quantity_rows for item in counts.values()))
            self.assertEqual(16, len({code for item in counts.values() for code in item.standards}))
            self.assertEqual(3, len(counts["电动机"].standards))
            self.assertEqual(9, counts["工业锅炉"].known_quantity)
            sheet = source.sheets["离心泵"]
            row = sheet.rows[0]
            invalid = replace(row, values=row.values | {"quantity": "待核"})
            small = replace(source, sheets={"离心泵": replace(sheet, rows=(invalid,))})
            check = batch.preflight_counts(small)["离心泵"]
            self.assertEqual((check.known_quantity, check.invalid_quantity_rows, len(check.standards)), (0, 1, 1))
            report = batch.evaluate_workbook(FIXTURE, as_of=date(2026, 12, 6), destination=root / "交付.xlsx")
            balance = "本批 169 台 = 形成正式结论 149 台 + 输入错误 19 台 + 未形成正式结论 1 台 + 执行失败 0 台"
            unknown = "无法评价 1 台（未执行计算，计入未形成正式结论）"
            app = QApplication.instance() or QApplication([])
            page = BatchPage(batch)
            self.addCleanup(page.deleteLater)
            page._on_finished(report)
            self.assertEqual(balance, page.coverage_label.text())
            self.assertIn(unknown, page.summary_label.text().splitlines())
            self.assertTrue(all(box.isHidden() for box in page.preparation_boxes))
            page.resize(720, 640)
            page.show()
            app.processEvents()
            table = page.result_table
            self.assertGreaterEqual(table.columnWidth(5), table.horizontalHeader().sectionSizeHint(5))
            self.assertGreater(table.horizontalScrollBar().maximum(), 0)
            page.hide()
            history = RecordsPage(create_pump_analysis_service(paths=paths), batch=batch)
            self.addCleanup(history.deleteLater)
            self.assertEqual([balance, unknown], history.batch_list.item(0, 3).text().splitlines())
            detail = history.show_batch_record(report.batch_record_id)
            self.assertEqual([balance, unknown], detail.splitlines()[:2])
            advice = [line for line in page.summary_label.text().splitlines()
                      if line.startswith(("统计提示：", "资料不足、无法判定：", "不在范围、不适用：",
                                          "输入错误：", "未形成正式结论："))]
            self.assertEqual(len(advice), 5)
            self.assertIn("形成正式结论的台数不等于达标台数", advice[0])
            self.assertIn("资料不足、无法判定：共 37 台。", advice[1])
            self.assertIn("不在范围、不适用：共 23 台。", advice[2])
            for line in advice:
                self.assertIn(line, detail.splitlines())
            issue_text = next(line for line in history.inputs_detail.text().splitlines()
                              if line.startswith("潜水电泵!D6（结构型式）"))
            self.assertIn("当前值「QY」", issue_text)
            self.assertIn("允许值「旋流式、轴流式、混流式、其他式、不确定类别」", issue_text)
            app.processEvents()
            live = report.summary.as_dict()
            saved = batch.open_batch_record(report.batch_record_id).summary
            uncertain_issues = [issue for issue in live["issues"] if issue["kind"] == "UNEVALUATED"]
            self.assertEqual(1, len(uncertain_issues))
            uncertain_issue = uncertain_issues[0]
            self.assertEqual(("离心泵", 1), (uncertain_issue["sheet_name"], uncertain_issue["quantity"]))
            self.assertIn("结论为「无法评价」", uncertain_issue["reason"])
            self.assertIn("未执行计算", uncertain_issue["reason"])
            for summary in (live, saved):
                self.assertEqual((169, 149, 19, 1, 0), tuple(summary[k] for k in (
                    "total_quantity", "evaluated_quantity", "input_error_quantity",
                    "unevaluated_quantity", "execution_error_quantity")))
                self.assertEqual((130, 114, 15, 1, 0), tuple(summary[k] for k in (
                    "data_row_count", "concluded_rows", "input_error_rows", "unevaluated_rows", "execution_error_rows")))
                self.assertEqual(149, sum(summary["conclusion_quantities"].values()))
                self.assertEqual(32, summary["conclusion_quantities"]["无法判定"])
                self.assertNotIn("无法评价", summary["conclusion_quantities"])
                self.assertEqual(uncertain_issues, [issue for issue in summary["issues"] if issue["kind"] == "UNEVALUATED"])
                self.assertTrue(any("GB 28381-2026" in text and "2027-04-01" in text
                                    for text in summary["lifecycle_warnings"]))
                errors = [issue for issue in summary["issues"] if issue["kind"] == "INPUT_ERROR"]
                self.assertEqual(15, len(errors))
                expected = {
                    "变压器": {8: ["F8"], 13: ["F13"]},
                    "潜水电泵": {n: [f"D{n}"] for n in (5, 6, 7, 8, 10)},
                    "工业锅炉": {4: ["J4", "K4"], 5: ["G5"], 6: ["J6", "K6"], 7: ["F7"],
                             8: ["G8"], 9: ["G9"], 10: ["J10", "K10"], 11: ["K11"]},
                }
                with closing(load_workbook(FIXTURE, read_only=True)) as source:
                    for issue in errors:
                        sheet, row = issue["sheet_name"], issue["row"]
                        cells = expected[sheet][row]
                        self.assertEqual(cells, issue["cells"])
                        self.assertEqual([str(source[sheet][cell].value) for cell in cells],
                                         issue["current_values"])
                        if cells[0][0] in {"D", "F", "G"}:
                            self.assertTrue(issue["allowed_values"])
                            self.assertNotIn(issue["current_values"][0], issue["allowed_values"])
                        else:
                            self.assertEqual(1, issue["reason"].count("清空"))
                from equipeffi.application.services.batch_summary_formatter import batch_balance_lines
                self.assertTrue(any("9 台均为输入错误，已计入本批 19 台输入错误" in line
                                    for line in batch_balance_lines(summary)))
                boiler = next(s for s in summary["sheets"] if s["sheet_name"] == "工业锅炉")
                self.assertEqual((8, 9, 0), (boiler["data_row_count"], boiler["input_error_quantity"],
                                             boiler["evaluated_quantity"]))
            with closing(load_workbook(report.result_workbook)) as book:
                self.assertEqual("评价汇总", book.active.title)
                self.assertEqual("评价汇总", book.sheetnames[0])
                values = [cell for row in book.active.values for cell in row if isinstance(cell, str)]
                self.assertEqual(balance, book.active["A2"].value)
                self.assertEqual(unknown, book.active["A3"].value)
                for line in advice:
                    self.assertIn(line, values)
                located = next(cell for cell in book.active["A"] if cell.value == "潜水电泵!D6")
                self.assertEqual("'潜水电泵'!D6", located.hyperlink.location)
                self.assertEqual("QY", book.active[f"C{located.row}"].value)
                self.assertEqual("旋流式、轴流式、混流式、其他式、不确定类别", book.active[f"D{located.row}"].value)
                self.assertTrue(any("未产出结论" in cell and "工业锅炉" in cell for cell in values))
                self.assertEqual(["输入错误", "输入错误"], [book["变压器"][cell].value for cell in ("R8", "R13")])
                pump = book["离心泵"]
                row_number = uncertain_issue["row"]
                self.assertEqual("无法评价", pump[f"X{row_number}"].value)
                self.assertEqual(uncertain_issue["reason"], pump[f"AA{row_number}"].value)
        self.assertEqual(digest, sha256(FIXTURE.read_bytes()).hexdigest())
