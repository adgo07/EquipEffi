"""Regression coverage for selected standards, input bytes and exclusive output."""
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from openpyxl import load_workbook
from openpyxl.workbook.defined_name import DefinedName

from equipeffi.application.services.pump_batch_evaluation_service import PumpBatchEvaluationService
from equipeffi.composition import create_batch_evaluation_service, create_pump_analysis_service
from equipeffi.domain.devices.motor_hv.input_contract import HV_CATEGORY
from equipeffi.infrastructure.excel import template_resource
from equipeffi.infrastructure.excel.boiler_workbook_reader import BoilerWorkbookReader
from equipeffi.infrastructure.excel.extended_sheets import current_download_contract
from equipeffi.infrastructure.excel.ooxml_reader import OOXMLReadError, OOXMLWorkbook
from equipeffi.infrastructure.excel.pump_result_writer import (
    PumpResultWorkbookWriter, ResultWorkbookWriteError, publish_result_workbook,
)
from equipeffi.infrastructure.excel.pump_workbook_reader import V6PumpWorkbookReader
from equipeffi.infrastructure.excel.template_resource import (
    TEMPLATE_MANIFEST, TemplateResourceError, V61TransformerTemplateResource,
    V6TemplateResource,
)
from equipeffi.infrastructure.excel.unified_workbook_reader import (
    CompressorWorkbookReader, MotorWorkbookReader, TransformerWorkbookReader,
)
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
        self.source.unlink(missing_ok=True)
        template.download_to(self.source)
        workbook = load_workbook(self.source)
        try:
            for name, cells in entries.items():
                for address, value in cells.items():
                    workbook[name][address] = value
            workbook.save(self.source)
        finally:
            workbook.close()

    def test_batch_validates_once_per_snapshot_and_rechecks_replaced_input(self):
        service = create_batch_evaluation_service(paths=self.paths)
        self._prepare(service.template_resource, {"离心泵": {"D4": 2, "F4": "其他类别"}})
        with (
            patch.object(template_resource, "validate_v6_template",
                         wraps=template_resource.validate_v6_template) as validation,
            patch.object(V6TemplateResource, "validate", autospec=True,
                         side_effect=V6TemplateResource.validate) as base_validation,
        ):
            current = service.evaluate_workbook(self.source, destination=self.output, persist=False)
            validation.assert_called_once()
            base_validation.assert_called_once()
            checked = validation.call_args.args[0]
            self.assertNotEqual(checked, self.source)
            self.assertFalse(checked.exists())
            self.assertEqual(current.summary.total_quantity, 2)

            self._prepare(V61TransformerTemplateResource(), {"离心泵": {"D4": 3, "F4": "其他类别"}})
            historical = service.preflight_workbook(self.source)
            self.assertEqual(validation.call_count, 2)
            self.assertEqual(historical.template_identity["template_version"], "V6.1")
            self.assertEqual(historical.sheets["离心泵"].rows[0].values["quantity"], 3)

            workbook = load_workbook(self.source)
            try:
                workbook["变压器"]["F3"] = "错误表头"
                workbook.save(self.source)
            finally:
                workbook.close()
            with self.assertRaisesRegex(OOXMLReadError, "变压器 F 列"):
                service.preflight_workbook(self.source)
            self.assertEqual(validation.call_count, 3)

    def test_independent_sheet_readers_check_workbook_after_batch(self):
        service = create_batch_evaluation_service(paths=self.paths)
        self._prepare(service.template_resource, {"离心泵": {"D4": 1, "F4": "其他类别"}})
        service.preflight_workbook(self.source)
        workbook = load_workbook(self.source)
        try:
            workbook["离心泵"]["F3"] = "错误表头"
            workbook["电动机"]["F3"] = "错误表头"
            workbook.save(self.source)
        finally:
            workbook.close()
        for reader in (V6PumpWorkbookReader(), TransformerWorkbookReader(), MotorWorkbookReader(),
                       BoilerWorkbookReader(), CompressorWorkbookReader()):
            with self.subTest(reader=type(reader).__name__):
                with self.assertRaisesRegex(OOXMLReadError, "F ?列"):
                    reader.read(self.source)
        with self.assertRaisesRegex(ResultWorkbookWriteError, "电动机F列表头"):
            service.writer.write(self.source, {}, self.output)

    def test_template_export_guards_history_resources_and_existing_workbooks(self):
        service = self._batch("GB 19762-2025")
        self._prepare(service.template_resource, {"离心泵": {"D4": 1, "F4": "其他类别"}})
        result = service.evaluate_workbook(self.source, destination=self.output)
        self.assertTrue(result.batch_record_saved)
        database = self.paths.records_db
        disguised = self.folder / "database.xlsx"
        disguised.write_bytes(database.read_bytes())
        for target in (database, disguised, service.template_resource.template_path,
                       service.template_resource.template_path.with_name("其他资源.xlsx")):
            before = target.read_bytes() if target.exists() else None
            with self.subTest(target=target):
                with self.assertRaises(TemplateResourceError):
                    service.export_blank_template(target, overwrite=True)
                self.assertEqual(before, target.read_bytes() if target.exists() else None)
        self.assertEqual(len(service.list_batch_records()), 1)
        before = self.source.read_bytes()
        with self.assertRaises(FileExistsError):
            service.export_blank_template(self.source)
        self.assertEqual(self.source.read_bytes(), before)
        service.export_blank_template(self.source, overwrite=True)
        self.assertNotEqual(self.source.read_bytes(), before)

    def test_layout_marker_history_compatibility_and_unknown_revision(self):
        service = self._batch("GB 19762-2025")
        resource = service.template_resource
        self._prepare(resource, {"离心泵": {"D4": 1, "F4": "其他类别"}})
        marker = TEMPLATE_MANIFEST["identity_markers"]["download_layout_revision"]
        workbook = load_workbook(self.source)
        try:
            for revision in (resource.identity["download_layout_revision"], "unmarked"):
                if revision == "unmarked":
                    del workbook.defined_names[marker]
                    workbook.save(self.source)
                output = self.folder / f"{revision}.xlsx"
                result = service.evaluate_workbook(self.source, destination=output)
                record = service.open_batch_record(result.batch_record_id)
                self.assertEqual(record.template_version, "V6.10")
                self.assertEqual(record.summary["template"]["download_layout_revision"], revision)
                self.assertEqual(record.source_workbook_sha256, sha256(self.source.read_bytes()).hexdigest().upper())
        finally:
            workbook.close()
        self._prepare(resource, {"离心泵": {"D4": 1, "F4": "其他类别"}})
        workbook = load_workbook(self.source)
        try:
            workbook.defined_names[marker].attr_text = '"v6.10-future.v99"'
            workbook.save(self.source)
        finally:
            workbook.close()
        with self.assertRaisesRegex(ValueError, "不支持模板布局修订 v6.10-future.v99"):
            service.preflight_workbook(self.source)
        workbook = load_workbook(resource.template_path)
        try:
            layout = resource.identity["download_layout_revision"]
            workbook.defined_names.add(DefinedName(marker, attr_text=f'"{layout}"'))
            workbook.save(self.source)
        finally:
            workbook.close()
        with self.assertRaisesRegex(ValueError, "电动机U列表头与声明的模板布局不一致"):
            service.preflight_workbook(self.source)
        self.assertEqual(len(service.list_batch_records()), 2)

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

    def test_blower_current_and_prior_marked_workbooks(self):
        service = self._batch("GB 28381-2026")
        resource = service.template_resource
        base = next(s for s in resource.entry["sheets"] if s["sheet_name"] == "鼓风机")
        fields = current_download_contract(base)["fields"]
        columns = {f["field_id"]: f["column"] for f in fields}
        values = dict(quantity=1, category_id="螺杆鼓风机", medium_use="一般用途空气", standard_flow=9.5,
                      pressure_rise=124.11, blower_input_kw=32.5, blower_actual_flow=10)
        self._prepare(resource, {"鼓风机": {columns[k] + "4": v for k, v in values.items()}})
        current = service.evaluate_workbook(self.source, destination=self.output)
        self.assertEqual("2级", current.outcomes[0]["outcome"].grade)
        workbook = load_workbook(self.source)
        try:
            sheet = workbook["鼓风机"]
            first_new = sheet[columns["blower_head"] + "3"].column
            sheet.delete_cols(first_new, sheet.max_column - first_new + 1)
            sheet[columns["specific_energy"] + "4"] = 195
            marker = TEMPLATE_MANIFEST["identity_markers"]["download_layout_revision"]
            fan = workbook["离心通风机"]
            first_new = next(cell.column for cell in fan[3] if cell.value and "最高效率点进口绝对滞止压力" in cell.value)
            fan.delete_cols(first_new, fan.max_column - first_new + 1)
            workbook.defined_names[marker].attr_text = '"v6.10-guided.v2"'
            workbook.save(self.source)
        finally:
            workbook.close()
        previous = service.evaluate_workbook(self.source, destination=self.folder / "previous.xlsx")
        self.assertEqual("2级", previous.outcomes[0]["outcome"].grade)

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

    def test_legacy_motor_switch_downloads_current_template_with_other_standards(self):
        with patch.dict(os.environ, {"EQUIPEFFI_ENABLE_MOTOR_CANDIDATE": "0"}):
            service = create_batch_evaluation_service(paths=self.paths)
        self.assertIsNone(service.motor)
        self.assertEqual(service.template_identity["template_version"], "V6.10")
        template = service.template_resource
        fan = service.extended.profiles["centrifugal_fan"]
        contract = next(sheet for sheet in template.entry["sheets"] if sheet["sheet_name"] == "离心通风机")
        columns = {field["field_id"]: field["column"] for field in current_download_contract(contract)["fields"]}
        fan_cells = {columns[key] + "4": value for key, value in BASIC_CENTRIFUGAL_FAN.items()}
        fan_cells.update({"A4": "离心风机", "B4": 2, "C4": fan["label"]})
        self._prepare(template, {
            "离心通风机": fan_cells,
            "空压机": {"D4": 3, "F4": "一般用喷油回转空气压缩机", "G4": 1.5,
                         "I4": 0.3, "J4": "风冷", "K4": 5.8},
            "工业锅炉": {"D4": 4, "F4": "固定式水介质蒸汽锅炉／生物质", "G4": "生物质", "H4": 10,
                          "I4": 0.1, "J4": 8000, "L4": 88, "O4": 90},
        })
        result = service.evaluate_workbook(self.source, destination=self.output)
        self.assertEqual(result.summary.conclusion_quantities, {"1级": 9})
        self.assertEqual({item["sheet_name"] for item in result.outcomes}, {"离心通风机", "空压机", "工业锅炉"})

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
                parked = self.folder / f"original{index}.xlsx"

                def replace_source(request):
                    replacement = self.folder / "replacement.xlsx"
                    replacement.write_bytes(b"new file contents")
                    # Windows can reject an overwrite rename even when both files are closed.
                    # Moving the live input out still detects an open handle during evaluation.
                    self.source.rename(parked)
                    replacement.rename(self.source)
                    return evaluate(request)

                output_path = self.folder / f"out{index}.xlsx"
                with patch.object(service.analysis, "evaluate", side_effect=replace_source) as callback:
                    result = service.evaluate_workbook(self.source, destination=output_path, persist=False)
                callback.assert_called_once()
                self.assertEqual(result.summary.execution_error_rows, 0, [issue.reason for issue in result.summary.issues])
                self.assertEqual(parked.read_bytes(), before)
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
