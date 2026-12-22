"""Excel writer regressions for large and sparse worksheets, without elapsed-time gates."""
from unittest import TestCase
from unittest.mock import patch
from xml.etree import ElementTree

from equipeffi.application.ports.batch_workbook import BatchRowOutcome
from equipeffi.infrastructure.excel import xml_model, worksheet_patch
from equipeffi.infrastructure.excel.pump_result_writer import (
    ResultWorkbookWriteError, normalise_namespace, plan_namespace,
)
from equipeffi.infrastructure.excel.unified_result_writer import (
    patch_boiler_sheet_xml, patch_compressor_sheet_xml, patch_motor_sheet_xml,
)


MAIN = xml_model.MAIN_NS
MOTOR_XML = (
    f'<worksheet xmlns="{MAIN}" xmlns:e="urn:extra"><cols>'
    '<col min="14" max="16" outlineLevel="1" hidden="1"/>'
    '<col min="17" max="20" style="7" collapsed="1"/></cols><sheetData>'
    '<row r="4"><c r="N4" s="11"/><c r="O4" s="11"/><c r="P4" s="11"/></row>'
    '<row r="5"><c r="M5"><v>94.0550000000000000000001</v></c></row>'
    '<row r="6"><c r="M6"><v>94.055</v></c><c r="O6" e:r="extra"/>'
    '<c r="R6" t="inlineStr"><is><t>原备注</t></is></c></row>'
    '<row r="7"><c r="M7"><v>94.054999</v></c></row>'
    '<row r="8"><c r="N8" s="22"/><c r="O8" s="22"/><c r="P8" s="22"/></row>'
    '</sheetData></worksheet>'
)


def outcome(row):
    return BatchRowOutcome(row, True, "1级", "SUCCESS", "1", thresholds={
        "grade_1": {"state": "AVAILABLE", "method": "LINEAR_INTERPOLATION", "display_text": "94.06"},
        "grade_2": {"state": "AVAILABLE", "method": "DIRECT", "display_text": "92.1"},
    })


class WorkbookWriterPerformanceTests(TestCase):
    def test_boiler_and_compressor_apply_result_styles_in_one_pass(self):
        xml = (f'<worksheet xmlns="{MAIN}"><cols><col min="12" max="16" style="7"/>'
               '<col min="13" max="14" style="8"/></cols><sheetData>'
               '<row r="10003"><c r="B10003" s="5"/><c r="N10003" s="0"/>'
               '<c r="O10003" s="12"><v>88</v></c></row></sheetData></worksheet>')
        for writer, last in ((patch_compressor_sheet_xml, "R"), (patch_boiler_sheet_xml, "S")):
            with self.subTest(writer=writer.__name__):
                with patch.object(worksheet_patch, "parse_elements", wraps=xml_model.parse_elements) as parse:
                    result = writer(xml, {10003: outcome(10003)})
                    self.assertEqual(parse.call_count, 1)
                styles = {c.get("r"): c.get("s") for c in ElementTree.fromstring(result).iter(f"{{{MAIN}}}c")}
                self.assertEqual(styles["M10003"], "8")
                self.assertEqual(styles["N10003"], "0")
                self.assertEqual(styles["O10003"], "12")
                self.assertEqual(styles[last + "10003"], "0")

    def test_namespace_plan_reads_only_root_and_retains_extension_scope(self):
        rows = "".join(f'<ss:row r="{i}"><ss:c r="A{i}"/></ss:row>' for i in range(1, 101))
        xml = (f'<?xml version="1.0"?><!-- <not-a-root/> --><ss:worksheet xmlns:ss="{MAIN}">'
               f'<ss:sheetData>{rows}</ss:sheetData><ss:extLst>'
               '<payload>保留</payload><ss:ext xmlns:ss="urn:other"/></ss:extLst></ss:worksheet>')
        with patch.object(xml_model, "_parse_tag_attributes", wraps=xml_model._parse_tag_attributes) as read:
            self.assertTrue(plan_namespace(xml).needs_default)
            self.assertEqual(read.call_count, 1)
        result = ElementTree.fromstring(normalise_namespace(xml))
        self.assertEqual(len(result.findall(f".//{{{MAIN}}}row")), 100)
        self.assertEqual(result.findtext(".//payload"), "保留")
        self.assertIsNotNone(result.find(".//{urn:other}ext"))

    def test_motor_fills_sparse_results_and_applies_styles_from_original_sheet_in_one_pass(self):
        styles = {"11": {"LINEAR_INTERPOLATION": "13"}, "22": {"LINEAR_INTERPOLATION": "23"}}
        with patch.object(worksheet_patch, "parse_elements", wraps=xml_model.parse_elements) as parse:
            xml = patch_motor_sheet_xml(MOTOR_XML, {i: outcome(i) for i in (7, 5, 6)},
                                        threshold_style_map=styles, expand=True)
            self.assertEqual(parse.call_count, 1)
        sheet = ElementTree.fromstring(xml)
        cells = {c.get("r"): c for c in sheet.iter(f"{{{MAIN}}}c")}
        self.assertEqual(sheet.find(f".//{{{MAIN}}}col").get("hidden"), "0")
        self.assertIn('<c r="M5"><v>94.0550000000000000000001</v></c>', xml)
        self.assertIn('<c r="R6" t="inlineStr"><is><t>原备注</t></is></c>', xml)
        self.assertEqual(cells["O6"].get("{urn:extra}r"), "extra")
        for number, direct, interpolated in ((5, "11", "13"), (6, "11", "13"), (7, "22", "23")):
            self.assertEqual(cells[f"N{number}"].get("s"), interpolated)
            self.assertEqual(cells[f"O{number}"].get("s"), direct)
            self.assertEqual(cells[f"Q{number}"].get("s"), "7")
            self.assertEqual(cells[f"T{number}"].get("s"), "7")

    def test_motor_refuses_duplicate_coordinates_and_missing_interpolation_format(self):
        with self.assertRaisesRegex(ResultWorkbookWriteError, "重复"):
            patch_motor_sheet_xml(MOTOR_XML.replace('<row r="5">', '<row r="5"><c r="M5"/>'), {5: outcome(5)})
        with self.assertRaisesRegex(ResultWorkbookWriteError, "插值"):
            patch_motor_sheet_xml(MOTOR_XML, {5: outcome(5)})
