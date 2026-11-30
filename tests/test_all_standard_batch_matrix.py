"""用同一工作簿验证16个标准的结果、汇总、回读与历史规则身份。"""
from contextlib import closing
from datetime import date
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import load_workbook

from equipeffi.application.services.extended_analysis import ExtendedRequest
from equipeffi.composition import create_batch_evaluation_service, create_extended_analysis_service
from equipeffi.infrastructure.excel.extended_sheets import current_download_contract
from equipeffi.infrastructure.excel.template_resource import V68ExtendedTemplateResource, V69ExtendedTemplateResource
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths
from tests.test_extended_product_flow import BASIC_CENTRIFUGAL_FAN, CASES

# GB19762表3；GB20052表4；GB18613表1；GB30254表6；GB30253低压变频；
# GB19153表1；GB24500表3低热值设计限定值。数量逐行累加，检出按行代替按台的汇总。
BASE_ROWS = (
    ("离心泵", 4, "X", "1级", dict(F="单级单吸清水离心泵", G=900, H=25, I=1480, K="单吸", L=1, M=87)),
    ("变压器", 4, "R", "1级", dict(F="35kV油浸式三相双绕组有载调压电力变压器", G=12500, J=5930, K=51020)),
    ("电动机", 4, "Q", "1级", dict(F="three_phase_induction", G=380, H=50, J=11, K=2, M=94)),
    ("电动机", 5, "Q", "2级", dict(F="gb30254_cage_induction", G=10000, H=50, I="IC411", J=500, K=6, M=94.5)),
    ("电动机", 6, "Q", "1级", dict(F="gb30253_lv_vfd", G=380, J=0.65, L=550, M=82.125)),
    ("空压机", 4, "O", "1级", dict(F="一般用喷油回转空气压缩机", G=1.5, I=0.3, J="风冷", K=5.8)),
    ("工业锅炉", 4, "P", "1级", dict(F="固定式水介质蒸汽锅炉／生物质", G="生物质", H=10, I=0.1, J=8000, L=88, O=90)),
)


class AllStandardBatchMatrix(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        paths = AppDataPaths(self.root / "history")
        self.extended = create_extended_analysis_service(paths=paths)
        self.batch = create_batch_evaluation_service(paths=paths, motor_candidate=True, extended=self.extended)

    def test_corrected_pump_record_distinguishes_old_code_even_with_same_lookup_table(self):
        values = dict(category_id="submersible_large", pump_variant="离心式", rated_power=50,
                      specified_unit_efficiency=60, pump_unit_efficiency="57.5",
                      specified_head=10, head_at_rated_flow=10, grade3_efficiency_allowance=2)
        result, record_id = self.extended.analyze_and_record(ExtendedRequest(values, date(2026, 11, 25)))
        self.assertEqual(result.ui_conclusion, "3级")
        record = self.extended.records.load_record(record_id)
        self.assertNotEqual(record.calculator_version, "air-water-candidate.v1")
        self.assertNotEqual(record.ruleset_version, "air-water-candidate.v1")
        self.assertEqual(result.references["calculator_version"], record.calculator_version)
        self.assertEqual(result.references["rule_version"], record.ruleset_version)

    def test_legacy_and_current_workbooks_remain_independently_readable(self):
        for version, template in (("V6.8", V68ExtendedTemplateResource()), ("V6.9", V69ExtendedTemplateResource()), ("V6.10", self.batch.template_resource)):
            with self.subTest(version=version):
                self.assertEqual(version, template.identity["template_version"])
                self.check_workbook(template, version)

    def check_workbook(self, template, version):
        path = self.root / f"matrix-{version}.xlsx"
        template.download_to(path)
        expected = []
        with closing(load_workbook(path)) as workbook:
            for quantity, (sheet, row, column, grade, fields) in enumerate(BASE_ROWS, 1):
                for letter, value in (fields | {"D": quantity}).items():
                    workbook[sheet][f"{letter}{row}"] = value
                expected.append((sheet, f"{column}{row}", grade, quantity))
            for index, (_, key, inputs, grade) in enumerate(CASES, 8):
                # 这个大中型样例来自表2，可同时写入旧版和新版模板。
                if key == "submersible_small":
                    key = "submersible_large"
                    inputs = dict(pump_variant="离心式", rated_power=50, specified_unit_efficiency=60,
                                  specified_head=10, head_at_rated_flow=10, pump_unit_efficiency=63)
                    # V6.8 labelled the measurement at rated flow, with no
                    # evidence that it was taken at the prescribed flow.
                    grade = "无法判定" if version == "V6.8" else "1级"
                profile = self.extended.profiles[key]
                entry = next(s for s in template.entry["sheets"] if key in s.get("profiles", ()))
                if version == "V6.10":
                    entry = current_download_contract(entry)
                    if key == "centrifugal_fan":
                        inputs = BASIC_CENTRIFUGAL_FAN
                name = entry["sheet_name"]
                applicable = {(k, label, unit) for k, label, unit, _ in profile["fields"]}
                for field in entry["fields"]:
                    fid = field["field_id"]
                    if fid == "conclusion":
                        expected.append((name, field["column"] + "4", grade, index))
                    value = {"quantity": index, "category_id": profile["label"]}.get(fid)
                    if (fid, field["label"], field["unit"]) in applicable:
                        value = inputs.get(fid)
                    if value is not None:
                        workbook[name][field["column"] + "4"] = value
                # The old document retains its own label and original value.
                if key == "submersible_large":
                    for f in entry["fields"]:
                        if f["field_id"] == "head_at_rated_flow":
                            workbook[name][f["column"] + "4"] = 10
            workbook.save(path)

        digest = sha256(path.read_bytes()).digest()
        run = self.batch.evaluate_workbook(path)
        self.assertFalse(run.batch_record_error)
        self.assertEqual(sha256(path.read_bytes()).digest(), digest)
        self.assertEqual((run.summary.data_row_count, run.summary.total_quantity), (16, 136))
        self.assertEqual((run.summary.input_error_rows, run.summary.execution_error_rows), (0, 0))
        totals = {}
        with closing(load_workbook(run.result_workbook, read_only=True, data_only=True)) as result:
            for name, cell, grade, quantity in expected:
                self.assertEqual(result[name][cell].value, grade, (name, cell))
                totals[grade] = totals.get(grade, 0) + quantity
        self.assertEqual(run.summary.conclusion_quantities, totals)
        record = self.batch.open_batch_record(run.batch_record_id)
        self.assertEqual((record.template_version, record.standard_code), (version, "MULTI"))
        self.assertEqual(record.source_workbook_sha256.lower(), digest.hex())
