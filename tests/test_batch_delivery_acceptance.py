"""独立体验审查的固定旧版填报文件，贯穿导入、评价、写出、历史回读。"""
from contextlib import closing
from dataclasses import replace
from datetime import date
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import load_workbook

from equipeffi.composition import create_batch_evaluation_service
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths


FIXTURE = Path(__file__).resolve().parents[1] / "docs/trials/batch_delivery_review_20261206/nameplates-169.xlsx"


class BatchDeliveryAcceptance(unittest.TestCase):
    def test_original_mixed_batch_reconciles_and_preserves_nameplate_results(self):
        digest = sha256(FIXTURE.read_bytes()).hexdigest()
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            batch = create_batch_evaluation_service(paths=AppDataPaths(root / "history"))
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
            live = report.summary.as_dict()
            saved = batch.open_batch_record(report.batch_record_id).summary
            for summary in (live, saved):
                self.assertEqual((169, 149, 19, 1, 0), tuple(summary[k] for k in (
                    "total_quantity", "evaluated_quantity", "input_error_quantity",
                    "unevaluated_quantity", "execution_error_quantity")))
                self.assertEqual((130, 114, 15, 1, 0), tuple(summary[k] for k in (
                    "data_row_count", "concluded_rows", "input_error_rows", "unevaluated_rows", "execution_error_rows")))
                self.assertEqual(149, sum(summary["conclusion_quantities"].values()))
                self.assertEqual(32, summary["conclusion_quantities"]["无法判定"])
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
                self.assertTrue(any("169" in cell and "149" in cell and "19" in cell for cell in values))
                self.assertTrue(any("未产出结论" in cell and "工业锅炉" in cell for cell in values))
                self.assertEqual(["输入错误", "输入错误"], [book["变压器"][cell].value for cell in ("R8", "R13")])
        self.assertEqual(digest, sha256(FIXTURE.read_bytes()).hexdigest())
