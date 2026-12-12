"""企业删掉指标后重新提交结果表，旧等级不得进入本次评价或汇总。"""
from collections import Counter
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import load_workbook

from equipeffi.composition import create_batch_evaluation_service, create_extended_analysis_service
from equipeffi.infrastructure.excel.extended_sheets import current_download_contract
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths
from tests.test_all_standard_batch_matrix import BASE_ROWS
from tests.test_extended_product_flow import BASIC_CENTRIFUGAL_FAN, CASES


def _samples(template, profiles):
    # 一次只清掉一个关键指标。变压器保留空载损耗，多联机保留 EER。
    for sample, metric in zip(BASE_ROWS, ("M", "K", "M", "M", "M", "K", "L"), strict=True):
        name, row, conclusion, grade, fields = sample
        yield name, row, conclusion, grade, fields | {"D": 1}, metric

    metrics = {
        "centrifugal_fan": "fan_efficiency",
        "blower_mechanical": "polytropic_efficiency",
        "submersible_large": "pump_unit_efficiency",
        "furnace_comparable_electric": "electricity",
        "unitary_ac": "seer",
        "duct_ac": "eer",
        "multi_split_ac": "apf",
        "heat_pump_water_heater": "cop",
        "heat_pump_chiller": "labelled_metric",
    }
    for _, key, inputs, grade in CASES:
        if key == "centrifugal_fan":
            inputs = BASIC_CENTRIFUGAL_FAN
        elif key == "submersible_small":
            # 采用已有批量矩阵中的大中型样本，小型样本的水力验收等级未在表中提供。
            key = "submersible_large"
            inputs = dict(pump_variant="离心式", rated_power=50, specified_unit_efficiency=60,
                          specified_head=10, head_at_rated_flow=10, pump_unit_efficiency=63)
        entry = next(s for s in template.entry["sheets"] if key in s.get("profiles", ()))
        applicable = {(fid, label, unit) for fid, label, unit, _ in profiles[key]["fields"]}
        columns = {
            f["field_id"]: f["column"] for f in current_download_contract(entry)["fields"]
            if f["field_id"] in ("quantity", "category_id", "conclusion")
            or (f["field_id"], f["label"], f["unit"]) in applicable
        }
        fields = {columns[k]: v for k, v in dict(inputs, quantity=1, category_id=profiles[key]["label"]).items()}
        yield entry["sheet_name"], 4, columns["conclusion"], grade, fields, columns[metrics[key]]


class MissingIndicatorReimport(unittest.TestCase):
    def test_reimport_without_indicator_never_retains_grade(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        paths = AppDataPaths(root / "history")
        extended = create_extended_analysis_service(paths=paths)
        batch = create_batch_evaluation_service(paths=paths, motor_candidate=True, extended=extended)
        template = batch.template_resource
        samples = list(_samples(template, extended.profiles))
        self.assertEqual(16, len(samples))
        source = template.download_to(root / "source.xlsx")
        with closing(load_workbook(source)) as book:
            for name, row, _, _, fields, metric in samples:
                self.assertIn(metric, fields, name)
                for col, value in fields.items():
                    book[name][f"{col}{row}"] = value
            book.save(source)
        first = batch.evaluate_workbook(source, persist=False)
        edited = root / "edited.xlsx"
        with closing(load_workbook(first.result_workbook)) as book:
            for name, row, col, grade, _, metric in samples:
                self.assertEqual(grade, book[name][f"{col}{row}"].value, (name, row))
                book[name][f"{metric}{row}"] = None
            book.save(edited)
        second = batch.evaluate_workbook(edited, persist=False)
        summary = second.summary
        self.assertEqual((16, 16, 0), (summary.data_row_count, summary.total_quantity, summary.execution_error_rows))
        # 输入错误与业务资料不足分别统计。各表的提示语可以不同，但不能出现旧等级。
        self.assertEqual(2, summary.input_error_rows)
        conclusions = Counter()
        with closing(load_workbook(second.result_workbook, read_only=True)) as book:
            guidance = "\n".join(str(row[0] or "") for row in book["评价汇总"].values)
            self.assertIn("资料不足、无法判定、无法评价：共 14 台。", guidance)
            self.assertIn("不计入达标或未达标台数", guidance)
            for name, row, col, _, _, _ in samples:
                with self.subTest(sheet=name, row=row):
                    conclusion = book[name][f"{col}{row}"].value
                    if name in ("空压机", "工业锅炉"):
                        self.assertEqual("输入错误", conclusion)
                    else:
                        self.assertIn(conclusion, ("无法判定", "资料不足", "无法评价"))
                        conclusions[conclusion] += 1
        self.assertEqual(conclusions, summary.conclusion_quantities)
