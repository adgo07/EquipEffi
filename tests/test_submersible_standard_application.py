"""GB 32030—2022 原页判例，经单台和 Excel 批量入口验证。"""
from contextlib import closing
from datetime import date
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from openpyxl import load_workbook

from equipeffi.application.services.extended_analysis import ExtendedRequest
from equipeffi.composition import create_batch_evaluation_service, create_extended_analysis_service
from equipeffi.infrastructure.excel.template_resource import V68ExtendedTemplateResource
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths


AS_OF = date(2026, 11, 25)
SMALL = {
    "pump_variant": "QX和Q",
    "rated_power": "0.55",
    "specified_unit_efficiency": "49.2",
    "rated_motor_efficiency": "75.5",
    "basis_standard_version": "GB/T 25409-2025",
    "hydraulic_acceptance_grade23": "2B",
}
MIXED = {
    "pump_variant": "蜗壳式",
    "rated_power": "2.2",
    "specified_unit_efficiency": "51",
    "basis_standard_version": "JB/T 10608-2017",
    "hydraulic_acceptance_grade23": "2B",
}
LARGE = {
    "pump_variant": "离心式",
    "rated_power": "50",
    "specified_unit_efficiency": "60",
    "specified_head": "10",
    "head_at_rated_flow": "9.8",
}
SEWAGE = LARGE | {"pump_variant": "旋流式", "head_at_rated_flow": "9.7"}
WELL = {
    "pump_variant": "充水式",
    "rated_power": "100",
    "rated_motor_efficiency": "90",
    "specified_pump_efficiency": "80",
}


class SubmersibleStandardApplicationTests(unittest.TestCase):
    def setUp(self):
        self.service = create_extended_analysis_service(with_persistence=False)

    def evaluate(self, category, values, **updates):
        return self.service.evaluate(ExtendedRequest(
            {"category_id": f"submersible_{category}", **values, **updates}, AS_OF
        ))

    def test_table1_qx_product_tolerance_is_a_ratio_of_specified_efficiency(self):
        # GB/T 25409—2025 表1序14、§5.2.2、表5给出 49.2%、公式及干式二极 75.5%。
        # GB 32030 表1、§5.1.3：49.2 - 49.2 * (0.1003 / (0.755 - 0.02) - 0.067)。
        for metric, conclusion in (
            ("45.7824408", "未达3级"), ("45.7824409", "3级"), ("46", "3级")
        ):
            with self.subTest(metric=metric):
                result = self.evaluate("small", SMALL, pump_unit_efficiency=metric)
                self.assertEqual(conclusion, result.ui_conclusion)
                self.assertEqual(("52.20", "50.70", "45.78"), result.thresholds)

    def test_table1_inflated_manual_allowance_cannot_raise_low_efficiency(self):
        result = self.evaluate("small", SMALL, pump_unit_efficiency="44", grade3_efficiency_allowance="6")
        self.assertIsNone(result.grade)
        self.assertEqual(("52.20", "50.70", "45.78"), result.thresholds)

    def test_small_model_lookup_applies_only_the_confirmed_bearing_variant(self):
        values = SMALL | {"specified_unit_efficiency": "", "pump_model": "QX15-7-0.55",
                          "pump_unit_efficiency": "44"}
        no_bearing = self.evaluate("small", values, thrust_disc_sliding_bearing="否")
        self.assertEqual("未达3级", no_bearing.ui_conclusion)
        self.assertEqual("45.78", no_bearing.thresholds[2])
        self.assertIn("表1 序14 PDF9", str(no_bearing.references))
        self.assertIn("gbt25409_2025_small_pump_points.json", no_bearing.references["source_sha256"])
        with_bearing = self.evaluate("small", values, thrust_disc_sliding_bearing="是")
        self.assertEqual("3级", with_bearing.grade)
        self.assertEqual(("50.20", "48.70"), with_bearing.thresholds[:2])
        unknown = self.evaluate("small", values)
        self.assertEqual("INSUFFICIENT_DATA", unknown.evaluation_status)
        self.assertIn("滑动轴承", unknown.explanation)
        reported_conflict = self.evaluate("small", values, thrust_disc_sliding_bearing="是",
                                          specified_unit_efficiency="49.2")
        self.assertEqual("INSUFFICIENT_DATA", reported_conflict.evaluation_status)
        self.assertIn("不一致", reported_conflict.explanation)
        for evidence in ({"rated_power": "0.75"}, {"specified_head": "7.5"}, {"pump_variant": "QY"}):
            with self.subTest(evidence=evidence):
                conflicting = self.evaluate("small", values, specified_unit_efficiency="49.2", **evidence)
                self.assertEqual("INSUFFICIENT_DATA", conflicting.evaluation_status)
                self.assertIn("不一致", conflicting.explanation)

    def test_table6_inflated_manual_allowance_is_not_standard_evidence(self):
        # JB/T 10608—2017 表1序1：100QHW90-4.6-2.2 的保证效率 51.0%。
        # §4.2.2→GB/T 12785—2014 表7二级效率系数 -5%，不能推得12个百分点。
        result = self.evaluate("mixed", MIXED, pump_unit_efficiency="40", grade3_efficiency_allowance="12")
        self.assertIsNone(result.grade)
        self.assertNotEqual("39.00", result.thresholds[2])

    def test_product_standard_version_is_not_silently_relabelled(self):
        # GB 32030 第2章，产品标准不注日期，试验方法注明2014版。
        for category, inputs, old in (
            ("small", SMALL | {"hydraulic_acceptance_grade1": "1B"}, "GB/T 25409-2010"),
            ("large", LARGE, "JB/T 11916-2014"),
        ):
            with self.subTest(category=category):
                result = self.evaluate(category, inputs, basis_standard_version=old, pump_unit_efficiency="90")
                self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
                self.assertIn("版", result.explanation)
        result = self.evaluate("small", SMALL, pump_unit_efficiency="46")
        for reference in ("GB/T 25409-2025", "GB/T 12785-2014"):
            self.assertIn(reference, str(result.references))

    def test_tables1_2_3_and_6_at_power_endpoints(self):
        # 主标准物理页4～8，固定增量为百分点，等于上限仍归前一行。
        endpoints = [
            ("small", SMALL | {"hydraulic_acceptance_grade1": "1B"}, "3", ("52.20", "50.70"), "1级"),
            ("small", SMALL | {"hydraulic_acceptance_grade1": "1B"}, "3.0001", ("52.70", "51.00"), "2级"),
            ("large", LARGE, "100", ("63.00", "61.50"), "1级"),
            ("large", LARGE, "185", ("63.00", "61.50"), "1级"),
            ("large", LARGE, "185.0001", ("62.50", "61.30"), "1级"),
            ("sewage", SEWAGE, "7.5", ("62.00", "61.00"), "1级"),
            ("sewage", SEWAGE, "7.5001", ("62.50", "61.30"), "1级"),
            ("mixed", MIXED | {"hydraulic_acceptance_grade1": "1B"}, "22", ("54.50", "52.80"), "1级"),
            ("mixed", MIXED | {"hydraulic_acceptance_grade1": "1B"}, "22.0001", ("55.00", "53.30"), "2级"),
            ("mixed", MIXED | {"hydraulic_acceptance_grade1": "1B"}, "355.0001", ("54.50", "52.80"), "1级"),
        ]
        for category, values, power, limits, expected in endpoints:
            with self.subTest(category=category, power=power):
                actual = {"small": "52.2", "large": "63", "sewage": "62.5", "mixed": "54.5"}[category]
                result = self.evaluate(category, values, rated_power=power, pump_unit_efficiency=actual)
                self.assertEqual(limits, result.thresholds[:2])
                self.assertEqual(expected, result.grade)
        for category, values, power in (("small", SMALL, "22.0001"), ("large", LARGE, "22")):
            with self.subTest(category=category, power=power):
                result = self.evaluate(category, values, rated_power=power, pump_unit_efficiency="90")
                self.assertIsNone(result.grade)
                self.assertIn("区间", result.explanation)

    def test_source_dash_does_not_inherit_higher_grade_or_remove_third_grade(self):
        # 表1 QDX/QD 的 3 < PN ≤ 11 一、二级为空，三级仍有通用阈值。
        result = self.evaluate("small", SMALL, pump_variant="QDX和QD", rated_power="11",
                               pump_unit_efficiency="50")
        self.assertEqual((None, None, "45.78"), result.thresholds)
        self.assertEqual("3级", result.grade)
        # 表3 旋流式 PN > 100 同样保留三级。
        result = self.evaluate("sewage", SEWAGE, rated_power="100.0001", pump_unit_efficiency="70")
        self.assertEqual((None, None, "57.30"), result.thresholds)
        self.assertEqual("3级", result.grade)
        # 表4 单相 PN > 11 没有一、二级，采用 D02 三级效率及对应验收标注。
        result = self.evaluate("well", WELL, pump_variant="单相", rated_power="11.0001",
                               pump_unit_efficiency="90", hydraulic_acceptance_grade23="2B")
        self.assertEqual((None, None, "68.40"), result.thresholds)
        self.assertEqual("3级", result.grade)

    def test_tables2_and_3_third_grade_uses_the_particular_product_rule(self):
        # JB/T 11916—2025 §§5.2.2–3；GB/T 24674—2021 §§5.2.4、5.2.6。
        checks = [
            ("large", LARGE, "离心式", "9.4", "9.39999"),
            ("large", LARGE, "混流式（蜗壳）", "9", "8.99999"),
            ("large", LARGE, "混流式（导叶）", "9", "8.99999"),
            ("sewage", SEWAGE, "其他式", "9.4", "9.39999"),
            ("sewage", SEWAGE, "轴流式", "9", "8.99999"),
            ("sewage", SEWAGE, "混流式", "9.4", "9.39999"),
        ]
        for category, inputs, variant, at_limit, below in checks:
            for head, conclusion in ((at_limit, "3级"), (below, "未达3级")):
                with self.subTest(category=category, variant=variant, head=head):
                    result = self.evaluate(category, inputs, pump_variant=variant, pump_unit_efficiency="57.3",
                                           head_at_rated_flow=head, grade3_efficiency_allowance="2")
                    self.assertEqual(("57.30", conclusion), (result.thresholds[2], result.ui_conclusion))
        result = self.evaluate("large", LARGE, pump_variant="轴流式", pump_unit_efficiency="57.3")
        self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
        self.assertIn("EQP-STD-GB32030-002", str(result.references))

    def test_table5_report_requires_the_stated_unilateral_or_bilateral_grade(self):
        # 表4 ηgr=90%×80%=72%。表5按100 kW分流，1B、1U不能互代。
        for power, grade1, grade23, grade, thresholds in (
            ("100", "1B", "", "1级", ("75.00", "73.50")),
            ("100.0001", "1U", "", "1级", ("74.50", "73.30")),
            ("100", "未通过", "2B", "2级", ("75.00", "73.50")),
            ("100.0001", "", "2U", "2级", ("74.50", "73.30")),
        ):
            with self.subTest(power=power, grade1=grade1, grade23=grade23):
                result = self.evaluate("well", WELL, rated_power=power, pump_unit_efficiency="77",
                                       hydraulic_acceptance_grade1=grade1, hydraulic_acceptance_grade23=grade23)
                self.assertEqual(grade, result.grade)
                self.assertEqual(thresholds, result.thresholds[:2])
                self.assertIn("表5", str(result.references))
        for power, acceptance in (("100", "1U"), ("100.0001", "1B"), ("100", "")):
            with self.subTest(power=power, acceptance=acceptance):
                result = self.evaluate("well", WELL, rated_power=power, pump_unit_efficiency="77",
                                       hydraulic_acceptance_grade1=acceptance, head_at_rated_flow="100")
                self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
                self.assertIsNone(result.grade)
                self.assertIn("效率", result.explanation)

    def test_qt_large_axial_displays_two_distinct_inputs_and_saves_d05(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from equipeffi.presentation.qt.pages.extended_analysis import ExtendedAnalysisPage

        app = QApplication.instance() or QApplication([])
        with TemporaryDirectory() as directory:
            service = create_extended_analysis_service(paths=AppDataPaths(Path(directory) / "data"))
            page = ExtendedAnalysisPage(service, SimpleNamespace(open_records=lambda **_: None))
            try:
                page.select_standard("GB 32030-2022")
                page.category.setCurrentIndex(page.category.findData("submersible_large"))
                variant = page.widgets["pump_variant"]
                flow_field = page.widgets["flow_at_specified_head"]
                self.assertFalse(page.form.isRowVisible(page.field_rows["flow_at_specified_head"]))
                variant.setCurrentIndex(variant.findData("轴流式"))
                app.processEvents()
                self.assertTrue(page.form.isRowVisible(page.field_rows["flow_at_specified_head"]))
                self.assertTrue(page.form.isRowVisible(page.field_rows["specified_flow"]))
                self.assertIsNot(flow_field, page.widgets["head_at_rated_flow"])
                for key, value in dict(rated_power="315", pump_unit_efficiency="74.49", specified_unit_efficiency="78",
                                       specified_head="6.8", specified_flow="7960", flow_at_specified_head="7323.2").items():
                    page.widgets[key].setText(value)
                page.evaluate()
                self.assertEqual("3级", page.result.text().splitlines()[0])
                record = service.records.load_record(page.record_id)
                self.assertEqual("7323.2", record.input_snapshot["flow_at_specified_head"])
                self.assertEqual(["D05"], record.result_snapshot["details"]["decision_ids"])
            finally:
                page.close()

    def test_small_and_mixed_hydraulic_report_is_distinct_from_efficiency(self):
        # §§5.1.4、5.5.4 指定1B／2B；普通现场扬程不得替代验收报告。
        for category, values in (("small", SMALL), ("mixed", MIXED)):
            missing = "资料不足" if category == "mixed" else "无法判定"
            for grade1, grade23, expected in (("1B", "", "1级"), ("", "2B", "2级"), ("", "", missing)):
                with self.subTest(category=category, grade1=grade1, grade23=grade23):
                    result = self.evaluate(category, values, pump_unit_efficiency="80",
                                           hydraulic_acceptance_grade1=grade1, hydraulic_acceptance_grade23=grade23,
                                           head_at_rated_flow="100")
                    self.assertEqual(expected, result.ui_conclusion)
            result = self.evaluate(category, values, pump_unit_efficiency="80",
                                   hydraulic_acceptance_grade1="未通过", hydraulic_acceptance_grade23="未通过")
            self.assertIsNone(result.grade)
            self.assertIn("未通过", result.explanation)

    def test_legacy_workbook_retains_only_decisions_independent_of_ambiguous_inputs(self):
        # 旧V6.8载入旧手填扣减及“额定流量下扬程”，未证明为主标准的规定流量点。
        with TemporaryDirectory() as directory:
            paths = AppDataPaths(Path(directory) / "data")
            source = Path(directory) / "input.xlsx"
            output = Path(directory) / "output.xlsx"
            template = V68ExtendedTemplateResource()
            entry = next(item for item in template.entry["sheets"] if item["sheet_name"] == "潜水电泵")
            input_columns = {field["field_id"]: field["column"] for field in entry["fields"] if field["role"] == "input"}
            conclusion_column = next(field["column"] for field in entry["fields"] if field["field_id"] == "conclusion")
            with closing(load_workbook(template.template_path)) as workbook:
                sheet = workbook[entry["sheet_name"]]
                for number, category, values in (
                    (4, "submersible_small", SMALL | {"pump_unit_efficiency": "44", "grade3_efficiency_allowance": "6"}),
                    (5, "submersible_mixed", MIXED | {"pump_unit_efficiency": "40", "grade3_efficiency_allowance": "12"}),
                    (6, "submersible_large", LARGE | {"pump_unit_efficiency": "90"}),
                    (7, "submersible_large", LARGE | {"pump_unit_efficiency": "57.2999"}),
                    (8, "submersible_sewage", SEWAGE | {"pump_unit_efficiency": "90"}),
                    (9, "submersible_sewage", SEWAGE | {"pump_unit_efficiency": "57.2999"}),
                ):
                    row = {"device_name": f"样例{number}", "quantity": 1,
                           "category_id": self.service.profiles[category]["label"]}
                    row.update({key: value for key, value in values.items()
                                if key not in ("hydraulic_acceptance_grade23", "basis_standard_version", "rated_motor_efficiency")})
                    for key, value in row.items():
                        sheet[f"{input_columns[key]}{number}"] = value
                workbook.save(source)
            batch = create_batch_evaluation_service(paths=paths, motor_candidate=True,
                                                    extended=create_extended_analysis_service(paths=paths))
            batch.evaluate_workbook(source, destination=output, as_of=AS_OF)
            with closing(load_workbook(output, read_only=True)) as workbook:
                sheet = workbook[entry["sheet_name"]]
                for number, expected in ((4, "无法判定"), (5, "未达3级"), (6, "无法判定"),
                                         (7, "未达3级"), (8, "无法判定"), (9, "未达3级")):
                    with self.subTest(row=number):
                        self.assertEqual(expected, sheet[f"{conclusion_column}{number}"].value)


if __name__ == "__main__":
    unittest.main()
