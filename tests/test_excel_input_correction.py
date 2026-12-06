"""真实 V6.10 工作簿中跨设备混合输入的纠错提示。"""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import load_workbook

from equipeffi.composition import create_batch_evaluation_service, create_extended_analysis_service
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths


class ExcelInputCorrectionTest(unittest.TestCase):
    def test_mixed_device_rows_keep_inputs_and_explain_how_to_correct_errors(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            paths = AppDataPaths(root / "history")
            extended = create_extended_analysis_service(paths=paths)
            batch = create_batch_evaluation_service(paths=paths, motor_candidate=True, extended=extended)
            template = batch.template_resource
            source = root / "多表录入.xlsx"
            template.download_to(source)
            pump_contract = next(sheet for sheet in template.entry["sheets"] if sheet["sheet_name"] == "潜水电泵")
            pump = {field["field_id"]: field["column"] for field in pump_contract["fields"]}
            good_inputs = {
                "电动机": dict(D=1, F="three_phase_induction", G=380, H=50, J=11, K=2, M=94),
                "空压机": dict(D=2, F="一般用喷油回转空气压缩机", G=1.5, I=0.3, J="风冷", K=5.8),
                "潜水电泵": {
                    pump[key]: value for key, value in dict(
                        quantity=3, category_id=extended.profiles["submersible_large"]["label"],
                        pump_variant="离心式", rated_power=50, specified_unit_efficiency=60,
                        specified_head=10, head_at_rated_flow=10, pump_unit_efficiency=63,
                    ).items()
                },
            }
            bad_inputs = (
                ("电动机", "J5", "功率待查", "功率", "大于 0"),
                ("空压机", "G5", -1.5, "功率", "大于 0"),
                ("潜水电泵", f"{pump['rated_power']}5", "看不清", "额定功率", "大于 0"),
                ("潜水电泵", f"{pump['rated_power']}6", -3, "额定功率", "大于 0"),
                ("潜水电泵", f"{pump['rated_power']}7", "=1+2", "额定功率", "固定值"),
                ("潜水电泵", f"{pump['quantity']}8", 1.5, "数量", "正整数"),
            )
            header_values = {}
            with closing(load_workbook(source)) as workbook:
                for sheet, inputs in good_inputs.items():
                    header_values[sheet] = tuple(cell.value for cell in workbook[sheet][3])
                    for row in sorted({4} | {int(address[-1]) for name, address, *_ in bad_inputs if name == sheet}):
                        for col, value in inputs.items():
                            workbook[sheet][f"{col}{row}"] = value
                for sheet, address, value, *_ in bad_inputs:
                    workbook[sheet][address] = value
                workbook.save(source)
            source_sha256 = sha256(source.read_bytes()).hexdigest()

            run = batch.evaluate_workbook(source)

            self.assertFalse(run.batch_record_error)
            self.assertEqual(sha256(source.read_bytes()).hexdigest(), source_sha256)
            self.assertEqual((run.summary.data_row_count, run.summary.input_error_rows), (9, 6))
            self.assertEqual((run.summary.concluded_rows, run.summary.evaluated_quantity), (3, 6))
            self.assertEqual((run.summary.execution_error_rows, run.summary.input_error_quantity), (0, 12))
            issues = {
                (issue.sheet_name, issue.row_number): issue for issue in run.summary.issues
                if issue.kind == "INPUT_ERROR"
            }
            result_columns = {"电动机": ("Q", "T"), "空压机": ("O", "R"),
                              "潜水电泵": (pump["conclusion"], pump["reason"])}
            with closing(load_workbook(run.result_workbook, data_only=False)) as result:
                for sheet, (conclusion, _) in result_columns.items():
                    self.assertEqual(result[sheet][f"{conclusion}4"].value, "1级")
                    self.assertEqual(tuple(cell.value for cell in result[sheet][3]), header_values[sheet])
                for sheet, address, original, field, requirement in bad_inputs:
                    row = int(address[-1])
                    with self.subTest(sheet=sheet, address=address):
                        self.assertEqual(result[sheet][address].value, original)
                        self.assertEqual(result[sheet][f"{result_columns[sheet][0]}{row}"].value,
                                         "输入错误")
                        diagnostic = issues[sheet, row]
                        self.assertEqual((address,), diagnostic.cells)
                        self.assertEqual((str(original),), diagnostic.current_values)
                        issue = diagnostic.reason
                        self.assertIn(requirement, issue)
                        self.assertIn(field, issue)
                        description = result[sheet][f"{result_columns[sheet][1]}{row}"].value
                        self.assertIn(f"「{sheet}」第{row}行", description)
                        self.assertIn(issue, description)
                        if field != "数量":
                            self.assertIn(address, description)
                            self.assertIn("kW", description)
                self.assertIn("输入错误 6 行", result["模板说明"]["B32"].value)
                overview = result["模板说明"]["B33"].value
                for sheet in result_columns:
                    self.assertIn(f"「{sheet}」第5行", overview)
                self.assertIn("说明", overview)
