"""真实三设备编排、精确阈值与候选边界；不替代WPS交互验收。"""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from openpyxl import load_workbook
from equipeffi.composition import (create_batch_evaluation_service,
    create_motor_analysis_service, create_template_resource, motor_candidate_enabled)
from equipeffi.application.services.motor_analysis_service import MotorAnalysisRequest
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths
from equipeffi.infrastructure.persistence.sqlite_batch_record_repository import SqliteBatchRecordRepository


class MotorProductFlowTests(unittest.TestCase):
    def setUp(self):
        environment = patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop("EQUIPEFFI_ENABLE_MOTOR_CANDIDATE", None)

    def test_rated_power_route_compares_full_values_and_preserves_source(self):
        facts = (
            (dict(category_id="three_phase_induction", rated_voltage_v="380", rated_frequency_hz="50",
                  poles="4", rated_output_power_kw="0.14"), "0.196", "71.43", "3"),
            (dict(category_id="gb30254_cage_induction", rated_voltage_v="3000", rated_frequency_hz="50",
                  poles="2", cooling_method="IC01", rated_output_power_kw="200"), "212.77", "94.00", "2"),
            (dict(category_id="gb30253_lv_vfd", rated_voltage_v="380", rated_speed_rpm="550",
                  rated_output_power_kw="0.65"), "0.79", "82.28", "1"),
        )
        with tempfile.TemporaryDirectory() as directory:
            service = create_motor_analysis_service(paths=AppDataPaths(Path(directory)))
            for values, active_input, display, grade in facts:
                with self.subTest(category=values["category_id"]):
                    outcome = service.analyze_and_record(MotorAnalysisRequest(
                        values | {"rated_efficiency_pct": "", "rated_active_input_power_kw": active_input}))
                    self.assertEqual((outcome.result.grade, outcome.record_status), (grade, "SAVED"))
                    self.assertIn(f"{display}%", outcome.result.explanation)
                    self.assertIn("rated_active_input_power_kw", outcome.record.input_snapshot)
                    comparison_trace = outcome.result.trace
                    if isinstance(comparison_trace, list):
                        comparison_trace = comparison_trace[0]
                    self.assertEqual(comparison_trace["rated_efficiency_from_power"]["display_text"], display)
                    self.assertEqual(service.evaluate(MotorAnalysisRequest(values)).evaluation_status,
                                     "INSUFFICIENT_DATA")
                    invalid = service.analyze_and_record(MotorAnalysisRequest(
                        values | {"rated_active_input_power_kw": "0.001"}))
                    self.assertEqual(invalid.result.invalid_fields, ("rated_active_input_power_kw",))
                    self.assertIsNone(invalid.record)
            hv, _, display, _ = facts[1]
            direct = service.evaluate(MotorAnalysisRequest(
                hv | {"rated_efficiency_pct": display, "rated_active_input_power_kw": "0.001"}))
            self.assertEqual(direct.grade, "1")
            self.assertNotIn("rated_efficiency_from_power", direct.trace)
            brushless = dict(category_id="ac_fan_brushless_dc", rated_output_power_kw="0.075",
                             max_nameplate_speed_rpm="1400", rated_active_input_power_kw="0.1")
            self.assertEqual(service.evaluate(MotorAnalysisRequest(brushless)).invalid_fields,
                             ("rated_active_input_power_kw",))

    def test_environment_disabled_batch_keeps_pump_transformer_and_rejects_motor(self):
        from equipeffi.infrastructure.excel.template_resource import V62MotorTemplateResource

        with tempfile.TemporaryDirectory() as directory, patch.dict(
                os.environ, {"EQUIPEFFI_ENABLE_MOTOR_CANDIDATE": "0"}):
            paths = AppDataPaths(Path(directory) / "data")
            batch = create_batch_evaluation_service(paths=paths)
            source = Path(directory) / "legacy.xlsx"
            self.assertEqual(batch.template_identity["template_version"], "V6.10")
            identity, legacy_template = create_template_resource(legacy=True)
            self.assertEqual(identity["template_version"], "V6.1")
            legacy_template.download_to(source)
            workbook = load_workbook(source)
            for sheet, quantity in (("离心泵", 2), ("变压器", 3)):
                workbook[sheet]["D4"] = quantity
                workbook[sheet]["F4"] = "其他类别"
            workbook.save(source)
            workbook.close()
            result = batch.evaluate_workbook(source)
            self.assertEqual(result.summary.total_quantity, 5)
            self.assertEqual(result.summary.conclusion_quantities, {"不在范围": 5})
            self.assertEqual(result.batch_record_error, "")
            output = load_workbook(result.result_workbook, data_only=True)
            self.assertEqual(output["离心泵"]["X4"].value, "不在范围")
            self.assertEqual(output["变压器"]["R4"].value, "不在范围")
            output.close()
            saved = batch.batch_repository.list_batch_records()
            self.assertEqual(len(saved), 1)
            record = batch.batch_repository.load_batch_record(result.batch_record_id)
            self.assertEqual(record.summary["total_quantity"], 5)
            self.assertEqual(record.template_version, "V6.1")

            motor_source = Path(directory) / "motor.xlsx"
            V62MotorTemplateResource().download_to(motor_source)
            workbook = load_workbook(motor_source)
            workbook["电动机"]["D4"] = 1
            workbook["电动机"]["F4"] = "其他类别"
            workbook.save(motor_source)
            workbook.close()
            before = motor_source.read_bytes()
            destination = Path(directory) / "rejected.xlsx"
            with self.assertRaisesRegex(ValueError, "未启用"):
                batch.evaluate_workbook(motor_source, destination=destination)
            self.assertFalse(destination.exists())
            self.assertEqual(motor_source.read_bytes(), before)
            self.assertEqual(len(batch.batch_repository.list_batch_records()), 1)

    def test_frequency_range_and_pole_scope_survive_excel_and_history(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = AppDataPaths(Path(directory) / "data")
            batch = create_batch_evaluation_service(paths=paths)
            source = Path(directory) / "feedback.xlsx"
            batch.template_resource.download_to(source)
            workbook = load_workbook(source)
            motor = create_motor_analysis_service(with_persistence=False)
            label = next(c.label for c in motor.input_contract.categories
                         if c.category_id == "three_phase_induction")
            for row, quantity, frequency, poles in ((4, 2, 50, 4), (5, 3, "5~120", 4),
                                                     (6, 4, 50, 10), (7, 5, 50, 3)):
                for column, value in {"D": quantity, "F": label, "G": 380,
                                      "H": frequency, "J": 0.14, "K": poles, "M": 71.43}.items():
                    workbook["电动机"][f"{column}{row}"] = value
            workbook["电动机"]["U7"] = 0.2
            workbook.save(source)
            workbook.close()
            before = source.read_bytes()
            result = batch.evaluate_workbook(source)
            self.assertEqual(source.read_bytes(), before)
            self.assertEqual(result.summary.total_quantity, 14)
            self.assertEqual(result.summary.evaluated_quantity, 9)
            self.assertEqual(result.summary.input_error_quantity, 5)
            row_issues = {issue.kind: issue for issue in result.summary.issues if issue.row_number == 7}
            self.assertEqual(row_issues["INPUT_ERROR"].field_label, "极数")
            self.assertEqual(("K7",), row_issues["INPUT_ERROR"].cells)
            self.assertEqual(("3",), row_issues["INPUT_ERROR"].current_values)
            self.assertIn("U7", row_issues["INPUT_WARNING"].reason)
            self.assertEqual(row_issues["INPUT_WARNING"].field_label, "")
            self.assertEqual(result.summary.conclusion_quantities, {"3级": 2, "不在范围": 7})
            output = load_workbook(result.result_workbook, data_only=True)
            self.assertEqual([output["电动机"][f"Q{r}"].value for r in range(4, 8)],
                             ["3级", "不在范围", "不在范围", "输入错误"])
            self.assertIn("输入错误", output["电动机"]["T7"].value)
            self.assertIn("正偶数", output["电动机"]["T7"].value)
            self.assertEqual(output["电动机"]["H5"].value, "5~120")
            self.assertEqual(output["电动机"]["K6"].value, 10)
            output.close()
            record = SqliteBatchRecordRepository(paths.records_db).load_batch_record(result.batch_record_id)
            self.assertEqual(record.summary["conclusion_quantities"], result.summary.conclusion_quantities)

    def test_candidate_switch_alone_launches_desktop(self):
        from equipeffi.entrypoint import main
        with patch.dict(os.environ, {"EQUIPEFFI_ENABLE_MOTOR_CANDIDATE": "0"}), patch(
                "equipeffi.composition.launch_qt", return_value=0) as launch:
            self.assertEqual(main(["--motor-candidate"]), 0)
            launch.assert_called_once_with()
            self.assertTrue(motor_candidate_enabled())

    def test_motor_defaults_on_and_legacy_environment_remains_compatible(self):
        self.assertTrue(motor_candidate_enabled())
        with patch.dict(os.environ, {"EQUIPEFFI_ENABLE_MOTOR_CANDIDATE": "0"}):
            self.assertFalse(motor_candidate_enabled())
        with patch.dict(os.environ, {"EQUIPEFFI_ENABLE_MOTOR_CANDIDATE": "1"}):
            self.assertTrue(motor_candidate_enabled())

    def test_only_unconnected_legacy_sheet_does_not_create_successful_batch(self):
        from equipeffi.infrastructure.excel.template_resource import V67BoilerTemplateResource

        with tempfile.TemporaryDirectory() as directory:
            paths = AppDataPaths(Path(directory) / "data")
            batch = create_batch_evaluation_service(paths=paths)
            source = Path(directory) / "unsupported.xlsx"
            destination = Path(directory) / "result.xlsx"
            V67BoilerTemplateResource().download_to(source)
            workbook = load_workbook(source)
            workbook["热处理设备"]["B4"] = "保留未接通设备"
            workbook["热处理设备"]["D4"] = 1
            workbook.save(source)
            workbook.close()
            with self.assertRaisesRegex(ValueError, "没有可评价数据"):
                batch.evaluate_workbook(source, destination=destination)
            self.assertFalse(destination.exists())
            self.assertEqual(batch.batch_repository.list_batch_records(), [])

    def test_three_device_batch_and_reimport_preserve_exact_result(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = AppDataPaths(Path(directory) / "data")
            batch = create_batch_evaluation_service(paths=paths)
            source = Path(directory) / "input.xlsx"
            batch.template_resource.download_to(source)
            workbook = load_workbook(source)
            motor = create_motor_analysis_service(with_persistence=False)
            category = next(c for c in motor.input_contract.categories
                            if c.category_id == "three_phase_induction")
            for cell, value in {"D4": 2, "F4": category.label, "G4": 380,
                                "H4": 50, "J4": 0.14, "K4": 4, "M4": 71.43}.items():
                workbook["电动机"][cell] = value
            workbook["离心泵"]["D4"] = 3
            workbook["离心泵"]["F4"] = "其他类别"
            workbook["变压器"]["D4"] = 4
            workbook["变压器"]["F4"] = "其他类别"
            workbook.save(source)
            workbook.close()
            before = source.read_bytes()
            result = batch.evaluate_workbook(source)
            self.assertEqual(source.read_bytes(), before)
            self.assertEqual(result.batch_record_error, "")
            self.assertEqual(result.summary.total_quantity, 9)
            self.assertEqual(result.summary.conclusion_quantities, {"3级": 2, "不在范围": 7})
            output = load_workbook(result.result_workbook, data_only=True)
            self.assertEqual(output["电动机"]["Q4"].value, "3级")
            self.assertEqual(float(output["电动机"]["O4"].value), 71.43)
            self.assertIn("电动机", output["模板说明"]["B30"].value)
            output.close()
            record = SqliteBatchRecordRepository(paths.records_db).load_batch_record(result.batch_record_id)
            self.assertEqual(record.standard_code, "MULTI")
            expected_sheets = {sheet["sheet_name"] for sheet in batch.template_resource.entry["sheets"]
                               if sheet["status"] == "CONNECTED" and sheet.get("header_row")}
            self.assertEqual({sheet["sheet_name"] for sheet in record.summary["sheets"]}, expected_sheets)
            self.assertEqual({sheet["sheet_name"] for sheet in record.summary["sheets"] if sheet["data_row_count"]},
                             {"离心泵", "变压器", "电动机"})
            compressor = next(sheet for sheet in record.summary["sheets"] if sheet["sheet_name"] == "空压机")
            self.assertEqual(compressor["data_row_count"], 0)
            self.assertEqual(compressor["total_quantity"], 0)
            self.assertEqual(compressor["evaluated_quantity"], 0)
            self.assertEqual(compressor["conclusion_quantities"], {})
            self.assertEqual(compressor["conclusion_rows"], {})
            self.assertEqual(compressor["evaluation_provenance"], [])
            from equipeffi.application.services.batch_summary_formatter import format_device_summary_lines
            device_lines = format_device_summary_lines(record.summary["sheets"])
            self.assertEqual(device_lines, format_device_summary_lines(result.summary.sheets))
            for device, code, quantity, conclusion in (
                ("离心泵", "GB 19762-2025", 3, "不在范围"),
                ("变压器", "GB 20052-2024", 4, "不在范围"),
                ("电动机", "GB 18613-2020", 2, "3级"),
            ):
                index = device_lines.index(f"{device}：共 {quantity} 台（数据 1 行）")
                self.assertEqual(device_lines[index + 1], f"{code}：{quantity} 台")
                self.assertEqual(device_lines[index + 2], f"{conclusion} {quantity} 台")
            repeated = batch.evaluate_workbook(Path(result.result_workbook))
            self.assertEqual(repeated.summary.conclusion_quantities, result.summary.conclusion_quantities)
            with self.assertRaisesRegex(ValueError, "未启用"):
                create_batch_evaluation_service(paths=paths, motor_candidate=False).evaluate_workbook(source)

    def test_efficiency_fraction_is_input_error_not_record(self):
        with tempfile.TemporaryDirectory() as directory:
            motor = create_motor_analysis_service(paths=AppDataPaths(Path(directory)))
            values = dict(category_id="three_phase_induction", rated_voltage_kv="0.38",
                          rated_frequency_hz="50", rated_output_power_kw="0.14", poles="4",
                          measured_efficiency_pct="0.85")
            outcome = motor.analyze_and_record(MotorAnalysisRequest(values))
            self.assertEqual(outcome.result.evaluation_status, "INVALID_INPUT")
            self.assertNotEqual(outcome.record_status, "SAVED")
            values["measured_efficiency_pct"] = "71.43"
            accepted = motor.analyze_and_record(MotorAnalysisRequest(values))
            self.assertEqual(accepted.result.ui_conclusion, "3级")
            self.assertEqual(accepted.record_status, "SAVED")
            threshold = accepted.result.thresholds["grade_2"]
            self.assertEqual(threshold["exact"]["numerator"], "2143")
            self.assertEqual(threshold["exact"]["denominator"], "30")
