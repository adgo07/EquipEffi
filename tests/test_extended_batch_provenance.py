"""扩展标准批量结果的逐行来源与批次历史关联。"""

from contextlib import closing
from dataclasses import replace
from fractions import Fraction
from hashlib import sha256
from importlib.resources import files
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from openpyxl import load_workbook

from equipeffi.application.services.extended_analysis import ExtendedRequest
from equipeffi.composition import create_batch_evaluation_service, create_extended_analysis_service
from equipeffi.infrastructure.excel.template_resource import V68ExtendedTemplateResource
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths

from tests.test_extended_product_flow import CASES, EVALUATION_DATE


FAN_CODE, FAN_ID, FAN, _ = CASES[0]
ROTOR_ID = "centrifugal_fan_external_rotor"
ROTOR = dict(fan_motor="三相单速且低于6极", size_number="2", pressure_coefficient="1.4",
             specific_speed="50", unit_efficiency="40")
AXIAL = dict(fan_use="一般用途", inlet_box="否", diffuser="否", variable_pitch="是",
             reversible="否", fan_efficiency="89.5")


class ExtendedBatchProvenanceTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        paths = AppDataPaths(self.root / "data")
        self.extended = create_extended_analysis_service(paths=paths)
        self.batch = create_batch_evaluation_service(paths=paths, motor_candidate=True, extended=self.extended)
        self.sheets = {
            category: entry for entry in self.batch.template_resource.entry["sheets"]
            if entry["contract_revision"] == "extended-input.v1"
            for category in entry["profiles"]
        }

    def fill(self, workbook, category, row, quantity, values, *, name="测试设备"):
        entry = self.sheets[category]
        profile = self.extended.profiles[category]
        sheet = workbook[entry["sheet_name"]]
        sheet[f"A{row}"], sheet[f"B{row}"], sheet[f"C{row}"] = name, quantity, profile["label"]
        columns = {(item["field_id"], item["label"], item["unit"]): item["column"]
                   for item in entry["fields"]}
        for key, label, unit, _ in profile["fields"]:
            if key in values:
                sheet[f"{columns[(key, label, unit)]}{row}"] = values[key]

    def assert_row_evidence(self, report, record, sheet_name, number, category, quantity, expected):
        outcomes = {(item["sheet_name"], item["outcome"].row_number): item["outcome"]
                    for item in report.outcomes}
        outcome = outcomes[sheet_name, number]
        audit = next(row for row in record.summary["extended_row_evidence"][sheet_name]
                     if row["row"] == number)
        self.assertEqual(audit["category_id"], category)
        self.assertEqual((audit["quantity"], audit["evaluation_status"], audit["conclusion"]),
                         (quantity, expected.evaluation_status, expected.ui_conclusion))
        self.assertEqual((outcome.quantity, outcome.evaluation_status, outcome.conclusion),
                         (quantity, expected.evaluation_status, expected.ui_conclusion))
        self.assertEqual(outcome.derived["evaluation_provenance"], expected.references)
        self.assertEqual(outcome.thresholds, expected.thresholds)
        self.assertEqual(audit["sources"], list(expected.references.get("sources", ())))
        if "exact_thresholds" in expected.references:
            self.assertEqual(audit["exact_thresholds"], list(expected.references["exact_thresholds"]))
        elif expected.thresholds:
            self.assertEqual(audit["thresholds"], expected.thresholds)
        sheet = next(item for item in record.summary["sheets"] if item["sheet_name"] == sheet_name)
        refs = sheet["evaluation_provenance"][audit["provenance_index"]]
        for key in ("standard_code", "canonical_version", "pack_sha256", "calculator_version",
                    "calculator_sha256", "numeric_profile_id", "source_sha256"):
            self.assertEqual(refs.get(key), expected.references.get(key), key)
        self.assertNotIn("sources", refs)
        self.assertNotIn("exact_thresholds", refs)
        return refs

    def test_all_nine_standards_with_mixed_grades_pending_and_error_rows(self):
        source = self.root / "mixed.xlsx"
        chiller_sheet = self.sheets["heat_pump_chiller"]["sheet_name"]
        fansheet = self.sheets[FAN_ID]["sheet_name"]
        with closing(load_workbook(self.batch.template_resource.template_path)) as workbook:
            for _, category, values, _ in CASES:
                self.fill(workbook, category, 4, 2, values)
            self.fill(workbook, FAN_ID, 5, 3, FAN | {"fan_efficiency": "58"})
            self.fill(workbook, ROTOR_ID, 6, 4, ROTOR)
            self.fill(workbook, ROTOR_ID, 7, 5, ROTOR | {"fan_motor": "三相6极及以上"})
            self.fill(workbook, FAN_ID, 8, 6, FAN | {"fan_efficiency": "-1"})
            _, category, values, _ = CASES[-1]
            self.fill(workbook, category, 5, 7, values, name="故障模拟行")
            workbook.save(source)

        evaluate = self.extended.evaluate

        def fail_one_row(request):
            if request.values.get("device_name") == "故障模拟行":
                raise RuntimeError("simulated calculation failure")
            return evaluate(request)

        with patch.object(self.extended, "evaluate", side_effect=fail_one_row):
            with self.assertLogs("equipeffi.application.services.workbook_evaluation_service", level="ERROR"):
                report = self.batch.evaluate_workbook(source, as_of=EVALUATION_DATE)
        self.assertEqual(report.batch_record_error, "")
        self.assertEqual((report.summary.data_row_count, report.summary.total_quantity,
                          report.summary.evaluated_quantity, report.summary.input_error_quantity),
                         (14, 43, 30, 6))
        self.assertEqual((report.summary.input_error_rows, report.summary.execution_error_rows), (1, 1))
        record = self.batch.open_batch_record(report.batch_record_id)
        self.assertEqual((record.standard_code, record.invalid_count), ("MULTI", 2))
        self.assertNotIn("extended_row_evidence", self.batch.list_batch_records()[0].summary)
        self.assertEqual(self.extended.records.list_records(), [])

        for expected_code, category, values, grade in CASES:
            request = ExtendedRequest({"category_id": category, **values}, EVALUATION_DATE)
            expected, record_id = self.extended.analyze_and_record(request)
            with self.subTest(standard=expected_code):
                self.assertEqual((expected.standard_code, expected.grade), (expected_code, grade))
                sheet_name = self.sheets[category]["sheet_name"]
                refs = self.assert_row_evidence(report, record, sheet_name, 4, category, 2, expected)
                individual = self.extended.records.load_record(record_id)
                resource = files("equipeffi").joinpath("resources", "standards", individual.canonical_version)
                self.assertEqual(individual.canonical_package_hash, sha256(resource.read_bytes()).hexdigest())
                self.assertEqual(individual.canonical_package_hash, refs["pack_sha256"])
                self.assertEqual(individual.calculator_version, refs["calculator_version"])
                self.assertEqual(individual.reference_snapshot["sources"],
                                 next(item for item in record.summary["extended_row_evidence"][sheet_name]
                                      if item["row"] == 4)["sources"])

        for row, category, values, quantity, conclusion in (
            (5, FAN_ID, FAN | {"fan_efficiency": "58"}, 3, "2级"),
            (6, ROTOR_ID, ROTOR, 4, "2级"),
            (7, ROTOR_ID, ROTOR | {"fan_motor": "三相6极及以上"}, 5, "无法判定"),
        ):
            expected = evaluate(ExtendedRequest({"category_id": category, **values}, EVALUATION_DATE))
            with self.subTest(sheet=fansheet, row=row):
                self.assertEqual(expected.ui_conclusion, conclusion)
                self.assert_row_evidence(report, record, fansheet, row, category, quantity, expected)
        fan_summary = next(item for item in record.summary["sheets"] if item["sheet_name"] == fansheet)
        self.assertEqual(len(fan_summary["evaluation_provenance"]), 1)
        for sheet, row, status, error_code, failure in (
            (fansheet, 8, "INVALID_INPUT", "INPUT_ERROR", "输入错误"),
            (chiller_sheet, 5, None, "EXECUTION_ERROR", "执行失败"),
        ):
            evidence = next(item for item in record.summary["extended_row_evidence"][sheet] if item["row"] == row)
            self.assertEqual((evidence["evaluation_status"], evidence["conclusion"]), (status, failure))
            self.assertNotIn("provenance_index", evidence)
            self.assertNotIn("sources", evidence)
            self.assertTrue(any((issue["sheet_name"], issue["row"], issue["kind"]) == (sheet, row, error_code)
                                for issue in record.summary["issues"]))
        with closing(load_workbook(report.result_workbook, read_only=True, data_only=True)) as workbook:
            for entry in (self.sheets[FAN_ID], self.sheets[CASES[-1][1]]):
                column = next(field["column"] for field in entry["fields"] if field["field_id"] == "conclusion")
                sheet = entry["sheet_name"]
                for row in record.summary["extended_row_evidence"][sheet]:
                    self.assertEqual(workbook[sheet][f"{column}{row['row']}"].value, row["conclusion"])

    def test_v68_pump_legacy_cells_remain_traceable_without_affecting_grading(self):
        template = V68ExtendedTemplateResource()
        entry = next(s for s in template.entry["sheets"] if s["sheet_name"] == "潜水电泵")
        columns = {item["field_id"]: item["column"] for item in entry["fields"]}
        source = self.root / "legacy-v68.xlsx"
        with closing(load_workbook(template.template_path)) as workbook:
            sheet = workbook["潜水电泵"]
            for row, efficiency in ((4, "57.3"), (5, "57.29999999999")):
                inputs = dict(device_name="旧列设备", quantity=2, category_id="大中型潜水电泵",
                              pump_variant="离心式", rated_power="30", specified_unit_efficiency="60",
                              specified_head="10", head_at_rated_flow="9.4", pump_unit_efficiency=efficiency,
                              grade3_efficiency_allowance="1.2500")
                for key, value in inputs.items():
                    sheet[f"{columns[key]}{row}"] = value
            workbook.save(source)
        result = self.batch.evaluate_workbook(source, as_of=EVALUATION_DATE)
        self.assertEqual(result.batch_record_error, "")
        stored = self.batch.open_batch_record(result.batch_record_id)
        self.assertEqual(stored.template_version, "V6.8")
        first, second = stored.summary["extended_row_evidence"]["潜水电泵"]
        self.assertEqual((first["evaluation_status"], second["conclusion"]),
                         ("INSUFFICIENT_DATA", "未达3级"))
        for number, item in ((4, first), (5, second)):
            self.assertEqual(item["exact_thresholds"], ["63", "123/2", "573/10"])
            self.assertEqual(item["legacy_input_cells"], [
                dict(cell=f"{columns['head_at_rated_flow']}{number}", label="额定流量下扬程",
                     unit="m", value="9.4"),
                dict(cell=f"{columns['grade3_efficiency_allowance']}{number}",
                     label="产品标准规定的三级效率扣减值", unit="百分点", value="1.2500"),
            ])

    def test_product_energy_benchmark_preserves_more_than_display_precision(self):
        category = "furnace_product_energy"
        benchmark = "1.0000000000000000000000000001"
        inputs = dict(furnace="真空热处理炉", heating="电加热", benchmark=benchmark,
                      actual="1.0000000000000000000000000002")
        source = self.root / "furnace-benchmark.xlsx"
        with closing(load_workbook(self.batch.template_resource.template_path)) as workbook:
            self.fill(workbook, category, 4, 1, inputs)
            workbook.save(source)
        result = self.batch.evaluate_workbook(source, as_of=EVALUATION_DATE)
        stored = self.batch.open_batch_record(result.batch_record_id)
        details, = stored.summary["extended_row_evidence"][self.sheets[category]["sheet_name"]]
        self.assertEqual(details["conclusion"], "不符合")
        self.assertEqual(Fraction(details["exact_thresholds"]["综合工艺能耗基准值"]), Fraction(benchmark))

    def test_two_fan_sheets_share_one_standard_and_distinct_row_sources(self):
        source = self.root / "fans.xlsx"
        with closing(load_workbook(self.batch.template_resource.template_path)) as workbook:
            self.fill(workbook, FAN_ID, 4, 1, FAN)
            self.fill(workbook, "axial_fan", 4, 2, AXIAL)
            workbook.save(source)
        report = self.batch.evaluate_workbook(source, as_of=EVALUATION_DATE)
        self.assertEqual(report.batch_record_error, "")
        record = self.batch.open_batch_record(report.batch_record_id)
        self.assertEqual((record.standard_code, record.sheet_name), (FAN_CODE, "MULTI"))
        self.assertEqual(record.canonical_version, "air_water_candidate.json")
        self.assertEqual(record.numeric_profile_id, "EQUIPEFFI_AIR_WATER_EXACT_RATIO_V1")
        sheets = ("离心通风机", "轴流通风机")
        self.assertEqual(set(record.summary["extended_row_evidence"]), set(sheets))
        self.assertNotEqual(*(record.summary["extended_row_evidence"][sheet][0]["sources"] for sheet in sheets))

        old_summary = {"schema_version": 2, "conclusion_quantities": {"1级": 3}, "issues": []}
        previous = replace(record, batch_record_id="BA-earlier-v68", standard_code="MULTI",
                           template_version="V6.8", summary=old_summary)
        self.batch.batch_repository.append_batch_record(previous)
        listed = {item.batch_record_id: item for item in self.batch.list_batch_records()}
        self.assertEqual(listed[previous.batch_record_id].summary, old_summary)
        self.assertEqual(self.batch.open_batch_record(previous.batch_record_id), previous)


if __name__ == "__main__":
    unittest.main()
