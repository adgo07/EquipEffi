from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from openpyxl import Workbook, load_workbook

from equipeffi.composition import create_batch_evaluation_service
from equipeffi.infrastructure.excel.ooxml_reader import (
    CorruptOOXMLReadError, OOXMLReadError, OOXMLWorkbook, column_index,
)
from equipeffi.infrastructure.excel.pump_result_writer import ResultWorkbookWriteError, _sheet_target
from equipeffi.infrastructure.excel.template_resource import V69ExtendedTemplateResource
from equipeffi.infrastructure.excel.unified_result_writer import UnifiedResultWorkbookWriter
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths


class ExcelWorkbookIntegrityTests(unittest.TestCase):
    def test_column_indices_at_letter_and_sheet_boundaries(self):
        for letters, expected in (("A", 0), ("Z", 25), ("aa", 26), ("AZ", 51),
                                  ("BA", 52), ("ZZ", 701), ("AAA", 702), ("XFD", 16383)):
            with self.subTest(letters=letters):
                self.assertEqual(column_index(letters), expected)

    def test_ambiguous_or_invalid_coordinates_never_supply_a_quantity(self):
        cases = (
            ('<row r="4"><c r="D4"><v>1</v></c><c r="D4"><v>9</v></c></row>', "重复坐标 D4"),
            ('<row r="4"><c r="D4"/></row><row r="4"><c r="E4"/></row>', "重复行号 4"),
            ('<row r="4"><c r="D5"><v>9</v></c></row>', "行号不符.*D5"),
            ('<row r="4"><c r="D4x"/></row>', "D4x"),
            ('<row r="4"><c r="XFE4"/></row>', "列范围"),
            ('<row r="1048577"/>', "行号无效"),
        )
        with TemporaryDirectory() as temp:
            blank = Path(temp) / "blank.xlsx"
            source = Path(temp) / "input.xlsx"
            book = Workbook()
            book.save(blank)
            book.close()
            with ZipFile(blank) as original:
                for rows, error in cases:
                    with self.subTest(rows=rows), ZipFile(source, "w") as edited:
                        for part in original.namelist():
                            data = original.read(part)
                            if part == "xl/worksheets/sheet1.xml":
                                data = ('<worksheet xmlns="http://schemas.openxmlformats.org/'
                                        f'spreadsheetml/2006/main"><sheetData>{rows}</sheetData></worksheet>')
                            edited.writestr(part, data)
                    with self.subTest(rows=rows), OOXMLWorkbook(source) as xml:
                        with self.assertRaisesRegex(CorruptOOXMLReadError, error):
                            xml.rows("Sheet")

    def test_combined_read_parses_sheet_once_and_preserves_input_types(self):
        with TemporaryDirectory() as temp:
            source = Path(temp) / "input.xlsx"
            book = Workbook()
            book.active["D4"] = 3
            book.active["E4"] = "=D4"
            book.active["F4"] = 0.87
            book.active["F4"].number_format = "0%"
            book.save(source)
            book.close()
            columns = {"E", "F"}
            with OOXMLWorkbook(source) as xml:
                with patch.object(xml.archive, "read", wraps=xml.archive.read) as read:
                    grid, types = xml.rows_with_metadata("Sheet", columns=columns)
                    self.assertEqual(1, sum(c.args[0] == "xl/worksheets/sheet1.xml"
                                            for c in read.call_args_list))
                self.assertEqual(grid, xml.rows("Sheet"))
                self.assertEqual(types, xml.cell_metadata("Sheet", columns=columns))
                self.assertEqual(3, grid[3][3])
                self.assertEqual({"E4", "F4"}, set(types))
                self.assertTrue(types["E4"].has_formula)
                self.assertTrue(types["F4"].is_percentage)

    def test_phonetic_guides_are_not_part_of_the_cell_text(self):
        ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
        with TemporaryDirectory() as temp:
            blank = Path(temp) / "空白.xlsx"
            source = Path(temp) / "含注音.xlsx"
            book = Workbook()
            book.save(blank)
            book.close()
            with ZipFile(blank) as original, ZipFile(source, "w") as changed:
                for part in original.infolist():
                    data = original.read(part)
                    if part.filename == "xl/worksheets/sheet1.xml":
                        data = (f'<worksheet xmlns="{ns}"><sheetData><row r="4">'
                                '<c r="A4" t="s"><v>0</v></c>'
                                '<c r="B4" t="inlineStr"><is><t>其他类别</t>'
                                '<rPh sb="0" eb="2"><t>qítā</t></rPh></is></c>'
                                '</row></sheetData></worksheet>').encode()
                    changed.writestr(part, data)
                changed.writestr("xl/sharedStrings.xml", (
                    f'<sst xmlns="{ns}"><si><r><t>东区</t></r>'
                    '<r><t xml:space="preserve"> 泵房</t></r>'
                    '<rPh sb="0" eb="2"><t>dōngqū</t></rPh></si></sst>'))
            with OOXMLWorkbook(source) as xml:
                self.assertEqual(xml.rows("Sheet")[3], ["东区 泵房", "其他类别"])
                self.assertEqual(xml.column_values("Sheet", "A"), {4: "东区 泵房"})

    def test_shared_string_references_must_point_to_an_existing_item(self):
        ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
        with TemporaryDirectory() as temp:
            blank = Path(temp) / "空白.xlsx"
            source = Path(temp) / "输入.xlsx"
            original_book = Workbook()
            original_book.save(blank)
            original_book.close()
            for index in ("0", "-1", "1", "", "非数字", "0_0"):
                with self.subTest(index=index):
                    with ZipFile(blank) as original, ZipFile(source, "w") as changed:
                        for part in original.infolist():
                            data = original.read(part)
                            if part.filename == "xl/worksheets/sheet1.xml":
                                data = (f'<worksheet xmlns="{ns}"><sheetData><row r="4">'
                                        f'<c r="D4" t="s"><v>{index}</v></c></row>'
                                        '</sheetData></worksheet>').encode()
                            changed.writestr(part, data)
                        changed.writestr("xl/sharedStrings.xml", f'<sst xmlns="{ns}"><si><t>有效文本</t></si></sst>')
                    with OOXMLWorkbook(source) as book:
                        if index == "0":
                            self.assertEqual(book.rows("Sheet")[3][3], "有效文本")
                        else:
                            with self.assertRaisesRegex(OOXMLReadError, "D4.*共享字符串"):
                                book.rows("Sheet")

    def test_boolean_quantity_and_metric_cannot_generate_a_grade(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "输入.xlsx"
            book = load_workbook(V69ExtendedTemplateResource().template_path)
            for number, quantity, power in ((4, True, 5.8), (5, 1, True), (6, 1, 5.8), (7, False, 5.8)):
                values = {"D": quantity, "F": "一般用喷油回转空气压缩机", "G": 1.5,
                          "I": 0.3, "J": "风冷", "K": power}
                for column, value in values.items():
                    book["空压机"][f"{column}{number}"] = value
            book.save(source)
            book.close()
            with OOXMLWorkbook(source) as xml:
                rows = xml.rows("空压机")
                self.assertEqual([rows[n][3] for n in (3, 6)], ["TRUE", "FALSE"])
            batch = create_batch_evaluation_service(paths=AppDataPaths(root / "数据"))
            result = batch.evaluate_workbook(source, destination=root / "结果.xlsx")
            out = load_workbook(result.result_workbook, read_only=True)
            try:
                labels = [out["空压机"][f"O{n}"].value for n in (4, 5, 6, 7)]
                self.assertEqual(labels, ["输入错误", "输入错误", "1级", "输入错误"])
            finally:
                out.close()

    def test_equivalent_dot_segment_target_passes_preflight_and_write(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            normal = root / "普通.xlsx"
            source = root / "相对路径.xlsx"
            book = load_workbook(V69ExtendedTemplateResource().template_path)
            book["离心泵"]["D4"] = 1
            book["离心泵"]["F4"] = "其他类别"
            book.save(normal)
            book.close()
            with ZipFile(normal) as original, ZipFile(source, "w") as target:
                sheet = _sheet_target(original, "离心泵")
                for part in original.infolist():
                    data = original.read(part)
                    if part.filename == "xl/_rels/workbook.xml.rels":
                        absolute = f'Target="/{sheet}"'.encode()
                        self.assertIn(absolute, data)
                        data = data.replace(absolute, f'Target="./{sheet.removeprefix("xl/")}"'.encode())
                    target.writestr(part, data)
            batch = create_batch_evaluation_service(paths=AppDataPaths(root / "数据"))
            self.assertEqual(batch.preflight_workbook(source).sheets["离心泵"].rows[0].row_number, 4)
            result = batch.evaluate_workbook(source, destination=root / "结果.xlsx")
            self.assertEqual(result.summary.conclusion_rows, {"不在范围": 1})

    def test_corrupted_unmodified_part_prevents_publication(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            source = V69ExtendedTemplateResource().template_path
            dest = root / "结果.xlsx"
            dest.write_bytes(b"previous")
            write_part = ZipFile.writestr

            def damaged_write(archive, part, data, *args, **kwargs):
                if part.filename == "xl/styles.xml":
                    data += b" "
                return write_part(archive, part, data, *args, **kwargs)

            with patch.object(ZipFile, "writestr", damaged_write):
                with self.assertRaisesRegex(ResultWorkbookWriteError, "非目标ZIP部件.*styles.xml"):
                    UnifiedResultWorkbookWriter().write(source, {}, dest, overwrite=True)
            self.assertEqual(dest.read_bytes(), b"previous")
            self.assertEqual(list(root.iterdir()), [dest])
