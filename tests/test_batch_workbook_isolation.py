"""Regression coverage for selected standards, input bytes and exclusive output."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from openpyxl import load_workbook

from equipeffi.application.services.pump_batch_evaluation_service import PumpBatchEvaluationService
from equipeffi.composition import create_batch_evaluation_service, create_pump_analysis_service
from equipeffi.domain.devices.motor_hv.input_contract import HV_CATEGORY
from equipeffi.infrastructure.excel.extended_sheets import current_download_contract
from equipeffi.infrastructure.excel.ooxml_reader import OOXMLWorkbook
from equipeffi.infrastructure.excel.pump_result_writer import PumpResultWorkbookWriter, publish_result_workbook
from equipeffi.infrastructure.excel.pump_workbook_reader import V6PumpWorkbookReader
from equipeffi.infrastructure.excel.template_resource import V61TransformerTemplateResource
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths
from tests.test_extended_product_flow import BASIC_CENTRIFUGAL_FAN


class BatchWorkbookIsolationTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.paths = AppDataPaths(self.folder / "data")
        self.source = self.folder / "input.xlsx"
        self.output = self.folder / "output.xlsx"

    def _batch(self, standard):
        return create_batch_evaluation_service(paths=self.paths, standards=standard)

    def _prepare(self, template, entries):
        template.download_to(self.source)
        workbook = load_workbook(self.source)
        try:
            for name, cells in entries.items():
                for address, value in cells.items():
                    workbook[name][address] = value
            workbook.save(self.source)
        finally:
            workbook.close()

    def test_transformer_only_uses_selected_sheet_and_preserves_pump(self):
        service = self._batch("GB 20052-2024")
        category = service.transformer.input_contract.categories[2]
        self._prepare(V61TransformerTemplateResource(), {
            "离心泵": {"D4": 2, "F4": "其他类别"},
            "变压器": {"D4": 3, "F4": category.label, "G4": 3150, "J4": 1700, "K4": 20700},
        })
        with patch.object(V6PumpWorkbookReader, "read", side_effect=AssertionError("泵未选用")):
            preflight = service.preflight_workbook(self.source)
            self.assertEqual(preflight.path, str(self.source))
            self.assertEqual(service.default_destination(self.source).parent, self.source.parent)
            self.assertEqual(set(preflight.sheets), {"变压器"})
            self.assertEqual(preflight.unprocessed_rows, {"离心泵": (4,)})
            result = service.evaluate_workbook(self.source, destination=self.output)
        self.assertEqual(result.summary.conclusion_quantities, {"1级": 3})
        self.assertIn("标准未选用", result.summary.compatibility_messages[-1])
        record = service.open_batch_record(result.batch_record_id)
        self.assertEqual(record.standard_code, "GB 20052-2024")
        self.assertEqual(record.summary["unprocessed_rows"], {"离心泵": [4]})
        with OOXMLWorkbook(self.source) as original, OOXMLWorkbook(self.output) as output:
            part = original._sheets["离心泵"]
            self.assertEqual(original.archive.read(part), output.archive.read(part))

    def test_low_voltage_motor_only_skips_high_voltage_rows_in_same_sheet(self):
        service = self._batch("GB 18613-2020")
        self._prepare(service.template_resource, {
            "离心泵": {"D4": 2, "F4": "其他类别"},
            "电动机": {
                "D4": 1, "F4": "三相异步电动机（一般用途或一般用途防爆）",
                "G4": "380", "H4": "50", "J4": "0.14", "K4": "4", "M4": "71.43",
                "D5": 9, "F5": HV_CATEGORY.label, "G5": "3000", "H5": "50", "I5": "IC01",
                "J5": "211", "K5": "2", "M5": "94.055",
            },
        })
        result = service.evaluate_workbook(self.source, destination=self.output)
        self.assertEqual(result.summary.data_row_count, 1)
        self.assertEqual(result.summary.total_quantity, 1)
        self.assertEqual(result.summary.unprocessed_rows, {"离心泵": (4,), "电动机": (5,)})
        self.assertEqual(service.open_batch_record(result.batch_record_id).standard_code, "GB 18613-2020")
        self.assertIn("GB 30254-2024", result.summary.compatibility_messages[-1])
        output = load_workbook(self.output, data_only=True)
        try:
            self.assertTrue(output["电动机"]["Q4"].value)
            self.assertIsNone(output["电动机"]["Q5"].value)
            self.assertEqual(output["电动机"]["M5"].value, "94.055")
        finally:
            output.close()

    def test_extended_standard_reads_both_fan_sheets_and_preserves_another_standard(self):
        service = self._batch("GB 19761-2020")
        fan_id = "centrifugal_fan"
        template = service.template_resource
        fan_contract = next(sheet for sheet in template.entry["sheets"] if fan_id in sheet.get("profiles", ()))
        fan_contract = current_download_contract(fan_contract)
        fan_profile = service.extended.profiles[fan_id]
        columns = {(field["field_id"], field["label"], field["unit"]): field["column"]
                   for field in fan_contract["fields"]}
        fan_cells = {"A4": "离心风机", "B4": 2, "C4": fan_profile["label"]}
        fan_cells.update({
            columns[key, label, unit] + "4": BASIC_CENTRIFUGAL_FAN[key]
            for key, label, unit, _ in fan_profile["fields"] if key in BASIC_CENTRIFUGAL_FAN
        })
        axial_contract = next(sheet for sheet in template.entry["sheets"] if sheet["sheet_name"] == "轴流通风机")
        axial_profile = service.extended.profiles[axial_contract["profiles"][0]]
        self._prepare(template, {
            fan_contract["sheet_name"]: fan_cells,
            "轴流通风机": {"A4": "轴流风机", "B4": 3, "C4": axial_profile["label"]},
            "潜水电泵": {"A4": "待评水泵", "B4": 10, "C4": "大中型潜水电泵"},
        })
        preflight = service.preflight_workbook(self.source)
        self.assertEqual(set(preflight.sheets), {"离心通风机", "轴流通风机"})
        self.assertEqual(preflight.unprocessed_rows, {"潜水电泵": (4,)})
        result = service.evaluate_workbook(self.source, destination=self.output)
        self.assertEqual(result.summary.data_row_count, 2)
        self.assertEqual(result.summary.total_quantity, 5)
        fan_outcome = next(item["outcome"] for item in result.outcomes
                           if item["sheet_name"] == fan_contract["sheet_name"])
        self.assertEqual(fan_outcome.grade, "1级")
        record = service.open_batch_record(result.batch_record_id)
        self.assertEqual(record.standard_code, "GB 19761-2020")
        self.assertEqual(record.summary["unprocessed_rows"], {"潜水电泵": [4]})
        with OOXMLWorkbook(self.source) as original, OOXMLWorkbook(self.output) as output:
            part = original._sheets["潜水电泵"]
            self.assertEqual(original.archive.read(part), output.archive.read(part))

    def test_legacy_motor_switch_can_evaluate_transformer_if_pump_unavailable(self):
        with patch("equipeffi.composition._create_standard_repository",
                   side_effect=ValueError("泵标准包不可用")):
            service = create_batch_evaluation_service(paths=self.paths, motor_candidate=False)
        category = service.transformer.input_contract.categories[2]
        self._prepare(service.template_resource, {
            "离心泵": {"D4": 2, "F4": "其他类别"},
            "变压器": {"D4": 3, "F4": category.label, "G4": 3150, "J4": 1700, "K4": 20700},
        })
        result = service.evaluate_workbook(self.source, destination=self.output)
        self.assertEqual(result.summary.conclusion_quantities, {"1级": 3})
        self.assertEqual(result.summary.unprocessed_rows, {"离心泵": (4,)})
        self.assertIn("所选标准不可用", result.summary.compatibility_messages[-1])

    def _pump_services(self):
        yield PumpBatchEvaluationService(create_pump_analysis_service(with_persistence=False),
                                         reader=V6PumpWorkbookReader(), writer=PumpResultWorkbookWriter())
        yield self._batch("GB 19762-2025")

    def test_input_replaced_during_evaluation_uses_original_bytes_in_both_services(self):
        for index, service in enumerate(self._pump_services()):
            with self.subTest(service=type(service).__name__):
                self._prepare(V61TransformerTemplateResource(), {
                    "离心泵": {"D4": 2, "F4": "其他类别"},
                })
                before = self.source.read_bytes()
                evaluate = service.analysis.evaluate

                def replace_source(request):
                    replacement = self.folder / "replacement.xlsx"
                    replacement.write_bytes(b"new file contents")
                    replacement.replace(self.source)
                    return evaluate(request)

                output_path = self.folder / f"out{index}.xlsx"
                with patch.object(service.analysis, "evaluate", side_effect=replace_source):
                    result = service.evaluate_workbook(self.source, destination=output_path, persist=False)
                self.assertEqual(result.source_workbook, str(self.source))
                self.assertEqual(result.source_workbook_sha256, sha256(before).hexdigest().upper())
                self.assertEqual(result.result_workbook_sha256, sha256(output_path.read_bytes()).hexdigest().upper())
                self.assertEqual(result.summary.total_quantity, 2)
                with OOXMLWorkbook(output_path) as output:
                    self.assertEqual(output.rows("离心泵")[3][3], 2)
                self.assertEqual(self.source.read_bytes(), b"new file contents")

    def test_both_services_preserve_source_and_competing_output(self):
        for index, service in enumerate(self._pump_services()):
            with self.subTest(service=type(service).__name__):
                self._prepare(V61TransformerTemplateResource(), {
                    "离心泵": {"D4": 2, "F4": "其他类别"},
                })
                before = self.source.read_bytes()
                with self.assertRaisesRegex(ValueError, "不得覆盖"):
                    service.evaluate_workbook(self.source, destination=self.source)
                destination = self.folder / f"collision{index}.xlsx"

                def competing_write(temporary, target, *, overwrite):
                    target.write_bytes(b"competing result")
                    return publish_result_workbook(temporary, target, overwrite=overwrite)

                module = type(service.writer).__module__
                with patch(f"{module}.publish_result_workbook", side_effect=competing_write):
                    with self.assertRaises(FileExistsError):
                        service.evaluate_workbook(self.source, destination=destination)
                self.assertEqual(self.source.read_bytes(), before)
                self.assertEqual(destination.read_bytes(), b"competing result")
                self.assertFalse(list(self.folder.glob("*.equipeffi-tmp")))
                self.assertEqual(service.list_batch_records(), [])
