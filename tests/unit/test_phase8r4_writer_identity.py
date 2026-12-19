"""Phase 8 R4 — Writer 身份解析与输出完整性（诊断 D01～D04 回归）。

被诊断为 BLOCKED 的 head 为
`5fea7fa0b79789d49277c504b0913266518416da`。本轮不再"按已知反例逐项扩展正则"，
而是把身份判定集中到真正的 XML 词法/命名空间模型，并用**独立解析器**做
输入 → 输出校验。

覆盖的独立发现：

```text
D01/P1  合法单引号属性 r='U4' 绕过唯一性门禁 -> 重复 U4 被当成成功
D02/P1  属性命名空间被抹掉（r 与 e:r 合并）-> 重复坐标 + 正式限值静默丢失
D03/P2  namespace 门禁误拒绝合法扩展内容（extLst 内同名 e:t）
D04/P2  磁盘写失败留下最终文件名的残缺 Workbook
```

每个测试在被 BLOCKED 的 head 上都必须失败。
"""
from __future__ import annotations

import errno
import os
import re
import shutil
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path
from xml.etree import ElementTree

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import openpyxl

from equipeffi.infrastructure.excel.ooxml_reader import CorruptOOXMLReadError
from equipeffi.infrastructure.excel.pump_result_writer import default_namespace_uri
from equipeffi.infrastructure.excel.pump_workbook_reader import (
    PUMP_SHEET,
    V6PumpWorkbookReader,
)
from equipeffi.infrastructure.excel.result_invariants import (
    CellFact,
    InvariantViolation,
    assert_main_namespace_paths,
    assert_unique_references,
    parse_cells_with_expat,
)
from equipeffi.infrastructure.excel.template_resource import WorkbookTemplateResource
from equipeffi.infrastructure.excel.xml_model import MAIN_NS, parse_elements

FIRST_DATA_ROW = 4
AS_OF = date(2026, 8, 23)
OTHER_NS = "urn:independent"
MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"
TEMPLATE_NOTES_SHEET = "模板说明"
BATCH_NOTES_LABELS = (
    "本次批量处理说明", "模板版本", "处理时间", "已读取工作表",
    "未接通工作表", "统计口径", "未产出结论工作表及提示", "软件区域标识",
)
BATCH_NOTES_OUTPUT_CELLS = {
    f"{column}{row}"
    for row in range(27, 35)
    for column in ("A", "B")
}


def sheet_target(archive: zipfile.ZipFile, sheet_name: str = PUMP_SHEET) -> str:
    workbook = archive.read("xl/workbook.xml").decode("utf-8")
    rels = archive.read("xl/_rels/workbook.xml.rels").decode("utf-8")
    targets: dict[str, str] = {}
    for element in re.findall(r"<Relationship\b[^>]*>", rels):
        rid = re.search(r'Id="([^"]*)"', element)
        target = re.search(r'Target="([^"]*)"', element)
        if rid and target:
            targets[rid.group(1)] = target.group(1)
    for element in re.findall(r"<sheet\b[^>]*>", workbook):
        if f'name="{sheet_name}"' not in element:
            continue
        rid = re.search(r'[A-Za-z0-9]+:id="([^"]*)"', element).group(1)
        target = targets[rid].lstrip("/")
        return target if target.startswith("xl/") else f"xl/{target}"
    raise AssertionError(f"找不到 {sheet_name} sheet")


class R4TestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from equipeffi.composition import create_batch_evaluation_service
        from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths
        from equipeffi.infrastructure.persistence.records_migrations import (
            migrate_records_database,
        )

        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.root = Path(self.tmp.name)
        self.paths = AppDataPaths(self.root / "app")
        migrate_records_database(self.paths.records_db, app_version="test")
        self.batch = create_batch_evaluation_service(paths=self.paths)
        self.source = self.make_source()
        self.addCleanup(self.tmp.cleanup)

    @staticmethod
    def water(**overrides) -> dict:
        row = dict(B="水泵", C="M-001", D=1, E="1号车间", F="单级单吸清水离心泵",
                   G=100, H=50, I=2900, J=45, K="单吸", L=1, M=78)
        row.update(overrides)
        return row

    def make_source(self) -> Path:
        path = self.root / "输入.xlsx"
        WorkbookTemplateResource().download_to(path)
        workbook = openpyxl.load_workbook(path)
        sheet = workbook[PUMP_SHEET]
        for column, value in self.water().items():
            sheet[f"{column}{FIRST_DATA_ROW}"] = value
        workbook.save(path)
        workbook.close()
        return path

    def mutate(self, name: str, transform) -> Path:
        """在**不改动业务输入**的前提下改写「离心泵」Sheet 的 XML 文本。"""

        destination = self.root / name
        shutil.copy(self.source, destination)
        with zipfile.ZipFile(destination) as archive:
            entries = [(info, archive.read(info.filename))
                       for info in archive.infolist()]
            target = sheet_target(archive)
        with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
            for info, data in entries:
                if info.filename == target:
                    data = transform(data.decode("utf-8")).encode("utf-8")
                archive.writestr(info, data)
        return destination

    def cells_of(self, workbook: Path) -> list[CellFact]:
        with zipfile.ZipFile(workbook) as archive:
            xml = archive.read(sheet_target(archive)).decode("utf-8")
        return parse_cells_with_expat(xml)

    @staticmethod
    def sheet_cell_values(sheet) -> dict[str, object]:
        return {
            cell.coordinate: cell.value
            for row in sheet.iter_rows()
            for cell in row
            if cell.value is not None
        }

    def result_of(self, source: Path, name: str):
        return self.batch.evaluate_workbook(
            source, destination=self.root / name, as_of=AS_OF, persist=True)

    # ==================================================================
    # D01 — 合法单引号属性不得绕过唯一性门禁
    # ==================================================================

    def test_D01_single_quoted_reference_is_recognised(self):
        """`r='U4'`（单引号）必须被识别为**同一个** U4，不得重复坐标。"""

        source = self.mutate("d01.xlsx", lambda xml: re.sub(
            r'<c r="U4"', "<c r='U4'", xml, count=1))
        with zipfile.ZipFile(source) as archive:
            self.assertIn("r='U4'",
                          archive.read(sheet_target(archive)).decode("utf-8"))
        # 前置：正式 Reader 仍能读到这一行
        self.assertEqual(len(V6PumpWorkbookReader().read(source).rows), 1)

        result = self.result_of(source, "d01_out.xlsx")
        cells = self.cells_of(result.result_workbook)
        self.assertEqual([fact.reference for fact in cells].count("U4"), 1,
                         "U4 必须恰好一次（不得因单引号而重复）")
        values = {fact.reference: fact.text for fact in cells}
        self.assertTrue(values["U4"].strip(), "U4 限值必须写出")
        self.assertEqual(values["X4"], "2级")

    def test_D01_single_quote_with_reordered_attributes(self):
        """属性顺序 + 单引号同时出现也必须正确。"""

        def reorder_attributes(xml: str) -> str:
            reordered, changes = re.subn(
                r'<c r="U4"(?P<attributes> [^>]+?)(?P<end>/?>)',
                lambda match: (f"<c{match['attributes']} r='U4'{match['end']}"),
                xml, count=1)
            self.assertEqual(changes, 1)
            xpath = f".//{{{MAIN_NS}}}c[@r='U4']"
            original = ElementTree.fromstring(xml).find(xpath).attrib
            changed = ElementTree.fromstring(reordered).find(xpath).attrib
            self.assertEqual(original, changed, "属性重排应保留全部属性值")
            self.assertEqual(list(original)[0], "r")
            self.assertEqual(list(changed)[-1], "r")
            return reordered

        source = self.mutate("d01b.xlsx", reorder_attributes)
        result = self.result_of(source, "d01b_out.xlsx")
        values = [fact.text for fact in self.cells_of(result.result_workbook)
                  if fact.reference == "U4"]
        self.assertEqual(len(values), 1)
        self.assertTrue(values[0].strip(), "U4 限值必须写出")

    # ==================================================================
    # D02 — 属性命名空间身份
    # ==================================================================

    def test_D02_extension_attribute_does_not_shadow_the_reference(self):
        """`e:r="ZZ999"` 与无命名空间的 `r="U4"` 是**两个不同属性**。

        旧实现按 local-name 取属性，后者覆盖前者，于是真正的 U4 被漏掉：
        输出出现重复坐标，且正式 Reader reopen 后 U4 为空。
        """

        def add_extension_attribute(xml: str) -> str:
            xml = re.sub(
                r"<worksheet\b",
                f'<worksheet xmlns:e="{OTHER_NS}" xmlns:mc="{MC_NS}"'
                ' mc:Ignorable="e"', xml, count=1)
            return re.sub(r'<c r="U4"', '<c r="U4" e:r="ZZ999"', xml, count=1)

        source = self.mutate("d02.xlsx", add_extension_attribute)
        result = self.result_of(source, "d02_out.xlsx")

        values = [fact.text for fact in self.cells_of(result.result_workbook)
                  if fact.reference == "U4"]
        self.assertEqual(len(values), 1, "不得出现重复坐标")
        self.assertTrue(values[0].strip(), "正式 U4 限值不得丢失")
        # 正式 OOXML Reader reopen 后 U4 必须有值
        reopened = V6PumpWorkbookReader().read(result.result_workbook)
        self.assertEqual(len(reopened.rows), 1)
        sheet = openpyxl.load_workbook(result.result_workbook)[PUMP_SHEET]
        self.assertIsNotNone(sheet[f"U{FIRST_DATA_ROW}"].value)

    def test_D02_extension_namespace_attribute_is_preserved(self):
        """扩展属性本身必须原样保留（只读判定，不改用户内容）。"""

        def add_declared_extension_attribute(xml: str) -> str:
            xml = re.sub(r"<worksheet\b",
                         f'<worksheet xmlns:e="{OTHER_NS}"', xml, count=1)
            return re.sub(r'<c r="U4"', '<c r="U4" e:r="ZZ999"', xml, count=1)

        source = self.mutate("d02b.xlsx", add_declared_extension_attribute)
        result = self.result_of(source, "d02b_out.xlsx")
        with zipfile.ZipFile(result.result_workbook) as archive:
            out = archive.read(sheet_target(archive)).decode("utf-8")
        self.assertIn('e:r="ZZ999"', out, "扩展属性必须保留")

    # ==================================================================
    # D03 — 合法扩展内容不得被误拒
    # ==================================================================

    def test_D03_extension_payload_in_own_namespace_is_accepted(self):
        """`extLst` 内独立命名空间的同名元素不构成命名空间错误。"""

        def add_extension(xml: str) -> str:
            xml = re.sub(
                r"<worksheet\b",
                f'<worksheet xmlns:e="{OTHER_NS}" xmlns:mc="{MC_NS}"'
                ' mc:Ignorable="e"', xml, count=1)
            xml, changes = re.subn(
                r'(<row r="4"[^>]*>.*?)(</row>)',
                r'\1<e:c r="U4">row extension</e:c>\2', xml, count=1)
            self.assertEqual(changes, 1)
            extension = (
                '<extLst><ext uri="{EQUIPEFFI-EXT}">'
                "<e:t>sentinel</e:t><e:c>not-a-cell</e:c></ext></extLst>")
            return xml.replace("</worksheet>", extension + "</worksheet>")

        source = self.mutate("d03.xlsx", add_extension)
        self.assertEqual(len(V6PumpWorkbookReader().read(source).rows), 1)

        result = self.result_of(source, "d03_out.xlsx")
        with zipfile.ZipFile(result.result_workbook) as archive:
            out = archive.read(sheet_target(archive)).decode("utf-8")
        self.assertIn("sentinel", out, "合法扩展 payload 必须保留")
        root = ElementTree.fromstring(out)
        # `extLst` / `ext` 本身是 SpreadsheetML 元素；只有 payload 在扩展命名空间
        containers = list(root.iter("{" + MAIN_NS + "}extLst"))
        self.assertEqual(len(containers), 1, "扩展容器必须保留")
        payloads = list(root.iter("{" + OTHER_NS + "}t"))
        self.assertEqual(len(payloads), 1,
                         "扩展内的 e:t 必须留在它自己的命名空间")
        self.assertEqual(payloads[0].text, "sentinel")
        namespaced_row_cell = root.find(
            f"{{{MAIN_NS}}}sheetData/{{{MAIN_NS}}}row[@r='4']/{{{OTHER_NS}}}c")
        self.assertIsNotNone(namespaced_row_cell)
        self.assertEqual(namespaced_row_cell.text, "row extension")
        # 扩展容器**内部**不得把 payload 搬进 MAIN_NS
        # （工作表别处的 `{MAIN_NS}t` 是结果文本的合法 inline string，不在此列）
        for element in containers[0].iter():
            with self.subTest(element=element.tag):
                self.assertFalse(
                    element.tag.startswith("{" + MAIN_NS + "}")
                    and element.tag.endswith("}t") and element.text == "sentinel",
                    "扩展 payload 不得被改写进 SpreadsheetML 命名空间")

    # ==================================================================
    # 嵌套 prefix 重绑定（词法作用域）
    # ==================================================================

    def test_nested_prefix_rebinding_keeps_the_extension_namespace(self):
        """后代重绑定同一前缀时，扩展 payload 必须留在**它的**命名空间。"""

        def add_rebinding(xml: str) -> str:
            extension = (
                '<x:extLst><x:ext uri="{NESTED}">'
                f'<x:payload xmlns:x="{OTHER_NS}">sentinel</x:payload>'
                "</x:ext></x:extLst>")
            if "</x:worksheet>" not in xml:
                raise AssertionError("夹具必须是 x: 前缀形式")
            return xml.replace("</x:worksheet>", extension + "</x:worksheet>", 1)

        def prefix_all(xml: str) -> str:
            """把该 sheet 的元素整体前缀化为 x:（保语义：原本都在 MAIN_NS）。"""

            xml = re.sub(r"<(/?)([A-Za-z_][\w.-]*)(?=[\s/>])", r"<\1x:\2", xml)
            # 根上：去掉原默认 xmlns，改为声明 xmlns:x=MAIN_NS
            def fix_root(match):
                tag = re.sub(r'\sxmlns="[^"]*"', "", match.group(0))
                return tag[:-1].rstrip() + f' xmlns:x="{MAIN_NS}">'

            return re.sub(r"<x:worksheet\b[^>]*>", fix_root, xml, count=1)

        source = self.mutate("nested.xlsx", lambda xml: add_rebinding(prefix_all(xml)))
        result = self.result_of(source, "nested_out.xlsx")
        with zipfile.ZipFile(result.result_workbook) as archive:
            out = archive.read(sheet_target(archive)).decode("utf-8")
        root = ElementTree.fromstring(out)
        payloads = list(root.iter("{" + OTHER_NS + "}payload"))
        self.assertEqual(len(payloads), 1, "嵌套重绑定的 payload 必须保留")
        self.assertEqual(payloads[0].text, "sentinel")
        self.assertEqual(list(root.iter("{" + MAIN_NS + "}payload")), [],
                         "payload 不得被改写进 SpreadsheetML 命名空间")

    def test_case_a_unprefixed_extension_remains_no_namespace(self):
        """无默认 namespace 时，裸 <payload> 不得因 Writer 补 xmlns 而进入 MAIN_NS。"""

        def prefix_main_and_add_bare_extension(xml: str) -> str:
            xml = re.sub(r"<(/?)([A-Za-z_][\w.-]*)(?=[\s/>])", r"<\1x:\2", xml)

            def fix_root(match):
                tag = re.sub(r'\sxmlns="[^"]*"', "", match.group(0))
                return tag[:-1].rstrip() + f' xmlns:x="{MAIN_NS}">'

            xml = re.sub(r"<x:worksheet\b[^>]*>", fix_root, xml, count=1)
            extension = (
                '<x:extLst><x:ext uri="{NO-DEFAULT-EXT}">'
                '<payload kind="independent">sentinel</payload>'
                '</x:ext></x:extLst>')
            return xml.replace("</x:worksheet>", extension + "</x:worksheet>", 1)

        source = self.mutate("bare_extension.xlsx", prefix_main_and_add_bare_extension)
        with zipfile.ZipFile(source) as archive:
            before_xml = archive.read(sheet_target(archive)).decode("utf-8")
        before_root = ElementTree.fromstring(before_xml)
        self.assertEqual(len(list(before_root.iter("payload"))), 1)
        self.assertEqual(list(before_root.iter("{" + MAIN_NS + "}payload")), [])

        result = self.result_of(source, "bare_extension_out.xlsx")
        with zipfile.ZipFile(result.result_workbook) as archive:
            out = archive.read(sheet_target(archive)).decode("utf-8")
        root = ElementTree.fromstring(out)

        payloads = list(root.iter("payload"))
        self.assertEqual(len(payloads), 1,
                         "原本无命名空间的 payload 必须继续无命名空间")
        self.assertEqual(payloads[0].text, "sentinel")
        self.assertEqual(payloads[0].attrib.get("kind"), "independent")
        self.assertEqual(list(root.iter("{" + MAIN_NS + "}payload")), [],
                         "payload 不得被补加的默认命名空间污染")
        self.assertIn('xmlns=""', out,
                      "A 情况必须为无命名空间扩展子树建立显式边界")
        self.assertEqual(len(self.batch.batch_repository.list_batch_records()), 1)

    # ==================================================================
    # 唯一性门禁与输入保真
    # ==================================================================

    def test_duplicate_coordinate_still_fails_closed(self):
        def duplicate(xml: str) -> str:
            match = re.search(r'<c r="U4"[^>]*/>|<c r="U4"[^>]*>.*?</c>', xml)
            return xml[:match.end()] + match.group(0) + xml[match.end():]

        source = self.mutate("dup.xlsx", duplicate)
        destination = self.root / "dup_out.xlsx"
        with self.assertRaises(CorruptOOXMLReadError):
            self.batch.evaluate_workbook(source, destination=destination,
                                         as_of=AS_OF, persist=True)
        self.assertFalse(destination.exists())
        self.assertEqual(len(self.batch.batch_repository.list_batch_records()), 0)

    def test_user_input_cells_are_never_rewritten(self):
        result = self.result_of(self.source, "preserve_out.xlsx")
        before = {fact.reference: fact.text for fact in self.cells_of(self.source)}
        after = {fact.reference: fact.text
                 for fact in self.cells_of(result.result_workbook)}
        for reference, value in before.items():
            column = "".join(ch for ch in reference if ch.isalpha())
            if column in ("N", "O", "P", "Q", "R", "S", "T", "U", "V", "W",
                          "X", "AA"):
                continue
            with self.subTest(reference=reference):
                self.assertEqual(after[reference], value)

    def test_high_precision_input_survives(self):
        literal = "100.12345678901234567890123456789012345"
        source = self.mutate("precision.xlsx", lambda xml: re.sub(
            r'<c r="G4"[^>]*>.*?</c>|<c r="G4"[^>]*/>',
            f'<c r="G4" s="226"><v>{literal}</v></c>', xml, count=1))
        result = self.result_of(source, "precision_out.xlsx")
        with zipfile.ZipFile(result.result_workbook) as archive:
            out = archive.read(sheet_target(archive)).decode("utf-8")
        self.assertIn(literal, out, "用户输入精度必须逐字节保留")

    def test_summary_and_evaluated_sheet_preserve_all_unrelated_parts(self):
        source_bytes = self.source.read_bytes()
        result = self.result_of(self.source, "parts_out.xlsx")
        self.assertEqual(self.source.read_bytes(), source_bytes)
        with zipfile.ZipFile(self.source) as archive:
            before = {name: archive.read(name) for name in archive.namelist()}
            allowed_changed_parts = {
                "xl/workbook.xml", "xl/_rels/workbook.xml.rels", "[Content_Types].xml",
                sheet_target(archive, PUMP_SHEET),
                sheet_target(archive, TEMPLATE_NOTES_SHEET),
            }
        with zipfile.ZipFile(result.result_workbook) as archive:
            after = {info.filename: archive.read(info.filename)
                     for info in archive.infolist()}
            summary_part = sheet_target(archive, "评价汇总")
        self.assertNotIn(summary_part, before)
        self.assertEqual(set(before) | {summary_part}, set(after))
        changed = {name for name in before if before[name] != after[name]}
        self.assertEqual(
            changed, allowed_changed_parts,
            "仅允许已评价设备表、模板说明及登记汇总页所需的包清单变化")

        input_workbook = openpyxl.load_workbook(self.source, data_only=False)
        result_workbook = openpyxl.load_workbook(result.result_workbook, data_only=False)
        try:
            self.assertEqual(result_workbook.sheetnames, ["评价汇总", *input_workbook.sheetnames],
                             "新增汇总首页后原有工作表顺序保持一致")
            for sheet_name in input_workbook.sheetnames:
                if sheet_name == PUMP_SHEET:
                    continue
                before_cells = self.sheet_cell_values(input_workbook[sheet_name])
                after_cells = self.sheet_cell_values(result_workbook[sheet_name])
                if sheet_name == TEMPLATE_NOTES_SHEET:
                    before_cells = {
                        ref: value for ref, value in before_cells.items()
                        if ref not in BATCH_NOTES_OUTPUT_CELLS
                    }
                    after_cells = {
                        ref: value for ref, value in after_cells.items()
                        if ref not in BATCH_NOTES_OUTPUT_CELLS
                    }
                    notes = result_workbook[sheet_name]
                    for row, expected in enumerate(BATCH_NOTES_LABELS, start=27):
                        with self.subTest(sheet=sheet_name, row=row):
                            self.assertEqual(notes[f"A{row}"].value, expected)
                with self.subTest(sheet=sheet_name):
                    self.assertEqual(
                        after_cells, before_cells,
                        "除模板说明!A27:B34外，其他Sheet的单元格内容必须保持不变")
        finally:
            input_workbook.close()
            result_workbook.close()

    # ==================================================================
    # D04 — 原子提交：失败不得留下残缺文件
    # ==================================================================

    def test_D04_disk_failure_leaves_no_partial_file(self):
        """落盘中途失败：目标不存在、无临时残留、无成功 batch_record。"""

        import equipeffi.infrastructure.excel.unified_result_writer as writer_module
        from unittest.mock import patch

        destination = self.root / "d04_out.xlsx"
        original_writestr = writer_module.ZipFile.writestr
        result_writes = 0
        disk_full = OSError(errno.ENOSPC, "No space left on device")

        def fail_while_writing_result(archive, item, data, compress_type=None,
                                      compresslevel=None):
            nonlocal result_writes
            archive_path = Path(archive.filename)
            if archive.mode == "w" and archive_path.parent == destination.parent:
                result_writes += 1
                if result_writes == 2:
                    raise disk_full
            return original_writestr(archive, item, data, compress_type,
                                     compresslevel)

        with patch.object(writer_module.ZipFile, "writestr",
                          new=fail_while_writing_result):
            with self.assertRaises(OSError) as failure:
                self.batch.evaluate_workbook(
                    self.source, destination=destination, as_of=AS_OF,
                    persist=True)

        self.assertEqual(result_writes, 2, "应在实际结果 ZIP 写入时触发故障")
        self.assertIs(failure.exception, disk_full)
        self.assertFalse(destination.exists(), "不得留下残缺结果文件")
        leftovers = [p.name for p in self.root.iterdir()
                     if p.name.startswith(".")]
        self.assertEqual(leftovers, [], "不得留下临时文件")
        self.assertEqual(len(self.batch.batch_repository.list_batch_records()), 0,
                         "写失败不得保存成功 batch_record")

    def test_existing_destination_is_not_silently_overwritten(self):
        destination = self.root / "exists_out.xlsx"
        self.batch.evaluate_workbook(self.source, destination=destination,
                                     as_of=AS_OF, persist=False)
        from equipeffi.infrastructure.excel.pump_result_writer import (
            ResultWorkbookExistsError,
        )

        with self.assertRaises(ResultWorkbookExistsError):
            self.batch.evaluate_workbook(self.source, destination=destination,
                                         as_of=AS_OF, persist=False)

    # ==================================================================
    # 独立不变量本身
    # ==================================================================

    def test_independent_parser_rejects_duplicate_coordinates(self):
        xml = (f'<worksheet xmlns="{MAIN_NS}"><sheetData><row r="4">'
               '<c r="U4"><v>1</v></c><c r="U4"><v>2</v></c>'
               "</row></sheetData></worksheet>")
        with self.assertRaises(InvariantViolation):
            assert_unique_references(xml)

    def test_independent_namespace_gate_accepts_prefixed_paths_and_extensions(self):
        xml = (f'<x:worksheet xmlns:x="{MAIN_NS}" xmlns="{OTHER_NS}"'
               f' xmlns:mc="{MC_NS}" xmlns:e="urn:outer-extension" mc:Ignorable="e">'
               '<x:sheetData><x:row r="4"><x:c r="U4"><x:v>1</x:v></x:c>'
               '<e:c r="U4"/>'
               '<e:c xmlns:e="urn:inner-extension" mc:Ignorable="e" r="U4"/>'
               '<e:c r="X4"/>'
               '</x:row></x:sheetData>'
               '<x:extLst><x:ext uri="urn:test">'
               '<sheetData><row><c><v>extension</v></c></row></sheetData>'
               '</x:ext></x:extLst></x:worksheet>')
        assert_main_namespace_paths(xml)
        self.assertEqual([(fact.reference, fact.text)
                          for fact in parse_cells_with_expat(xml)], [("U4", "1")])

    def test_independent_namespace_gate_rejects_wrong_namespace_in_core_path(self):
        xml = (f'<x:worksheet xmlns:x="{MAIN_NS}" xmlns="{OTHER_NS}">'
               '<x:sheetData><x:row r="4">'
               '<x:c r="U4"><x:v>1</x:v></x:c>'
               '<x:c r="X4" t="inlineStr"><x:is><x:t>2级</x:t></x:is></x:c>'
               '</x:row></x:sheetData></x:worksheet>')
        for tag in ("sheetData", "row", "c", "v", "is", "t"):
            with self.subTest(tag=tag):
                wrong_namespace = re.sub(rf"(</?)x:{tag}\b", rf"\1{tag}", xml)
                with self.assertRaisesRegex(InvariantViolation, f"/{tag} "):
                    assert_main_namespace_paths(wrong_namespace)

    def test_independent_namespace_gate_resolves_ignorable_prefixes_by_scope(self):
        xml = (f'<x:worksheet xmlns:x="{MAIN_NS}" xmlns:mc="{MC_NS}"'
               ' xmlns:e="urn:outer-extension" mc:Ignorable="e">'
               '<x:sheetData><x:row xmlns:e="urn:inner-extension" r="4">'
               '<x:c r="U4"><x:v>1</x:v></x:c><e:c r="U4"/>'
               '</x:row></x:sheetData></x:worksheet>')
        with self.assertRaisesRegex(InvariantViolation, "/c .*urn:inner-extension"):
            assert_main_namespace_paths(xml)

    def test_identity_model_separates_namespaced_attributes(self):
        xml = (f'<worksheet xmlns="{MAIN_NS}" xmlns:e="{OTHER_NS}">'
               '<sheetData><row r="4"><c r="U4" e:r="ZZ999"/></row>'
               "</sheetData></worksheet>")
        cell = next(element for element in parse_elements(xml)
                    if element.local == "c")
        self.assertEqual(cell.attribute_value("r"), "U4")
        self.assertEqual(cell.attribute_value("r", OTHER_NS), "ZZ999")

    def test_default_namespace_uri_distinguishes_the_three_cases(self):
        for default, expected in ((None, None), (MAIN_NS, MAIN_NS),
                                  (OTHER_NS, OTHER_NS)):
            declaration = "" if default is None else f' xmlns="{default}"'
            xml = (f"<worksheet{declaration}><sheetData/></worksheet>")
            with self.subTest(default=default):
                self.assertEqual(default_namespace_uri(xml), expected)


if __name__ == "__main__":
    unittest.main()
