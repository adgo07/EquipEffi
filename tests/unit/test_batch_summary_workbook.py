"""验证汇总页勾稽、可定位、单文件重评与旧版模板兼容。"""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from openpyxl import load_workbook
from openpyxl.workbook.defined_name import DefinedName

from equipeffi.infrastructure.excel.batch_summary_sheet import SUMMARY_MARKER
from equipeffi.infrastructure.excel.template_resource import V61TransformerTemplateResource, validate_template_for_io
from equipeffi.infrastructure.excel.unified_result_writer import UnifiedResultWorkbookWriter


class BatchSummaryWorkbookTests(unittest.TestCase):
    def test_older_workbook_with_local_names_and_repeat_evaluation(self):
        with TemporaryDirectory() as temp:
            source = Path(temp) / "旧模板.xlsx"
            source.write_bytes(V61TransformerTemplateResource().template_path.read_bytes())
            with closing(load_workbook(source)) as book:
                device = book["变压器"]
                device.defined_names.add(DefinedName("原始局部名", attr_text="'变压器'!$J$4"))
                book.active = book.sheetnames.index("变压器")
                book.save(source)
                original_names = book.sheetnames
            counts = dict(data_row_count=1, total_quantity=3, evaluated_quantity=0,
                          input_error_rows=1, input_error_quantity=3, execution_error_rows=0,
                          execution_error_quantity=0, unevaluated_quantity=0, conclusion_quantities={})
            sheet = dict(counts, sheet_name="变压器", standard_summaries={"GB 20052": counts})
            summary = dict(counts, sheets=[sheet], batch_record_id="批次甲", app_version="0.2.2",
                           processed_at="2026-12-06T16:00:00+08:00", source_file_name=source.name,
                           lifecycle_warnings=["该标准尚未实施"],
                           issues=[dict(sheet_name="变压器", row=4, cells=["J4","K4"], current_values=["12","32"],
                                        allowed_values=["A", "B"], reason="请检查损耗", field_label="损耗")])
            previous = source
            for batch in ("批次甲", "批次乙"):
                summary["batch_record_id"] = batch
                result = Path(temp) / f"{batch}.xlsx"
                UnifiedResultWorkbookWriter().write(previous, {}, result, batch_summary=summary)
                self.assertTrue(validate_template_for_io(result).is_valid)
                with closing(load_workbook(result)) as book:
                    self.assertEqual(["评价汇总", *original_names], book.sheetnames)
                    self.assertIn("原始局部名", book["变压器"].defined_names)
                    self.assertIn(SUMMARY_MARKER, book.defined_names)
                    self.assertEqual("评价汇总", book.active.title)
                    grid = list(book.active.values)
                    self.assertIn(batch, [row[1] for row in grid])
                    processed_at = next(row[1] for row in grid if row[0] == "处理时间")
                    self.assertTrue(processed_at.endswith("（本地时间）"))
                    self.assertEqual(processed_at, book["模板说明"]["B29"].value)
                    self.assertIn("该标准尚未实施", [row[0] for row in grid])
                    self.assertIn("输入错误 3", grid[1][0])
                    self.assertIn("未产出结论 · 变压器（1 行 / 3 台）", [row[0] for row in grid])
                    self.assertIn(("GB 20052", 3, 0), [row[:3] for row in grid])
                    self.assertEqual("已读取工作表", book["模板说明"]["A30"].value)
                    self.assertIn("未产出结论工作表：变压器", book["模板说明"]["B33"].value)
                    for addr, value in (("J4", "12"), ("K4", "32")):
                        cell = next(c for c in book.active["A"] if c.value == "变压器!" + addr)
                        self.assertEqual("'变压器'!" + addr, cell.hyperlink.location)
                        self.assertEqual(value, book.active[f"C{cell.row}"].value)
                with ZipFile(previous) as before, ZipFile(result) as after:
                    extra = set(after.namelist()) - set(before.namelist())
                    self.assertEqual(int(previous == source), len(extra))
                    self.assertEqual(before.read("xl/styles.xml"), after.read("xl/styles.xml"))
                previous = result
            with closing(load_workbook(result)) as book:
                del book.defined_names[SUMMARY_MARKER]
                book.save(result)
            self.assertFalse(validate_template_for_io(result).is_valid)
