"""GB/T 2816—2014 规定点泵效率与GB 32030—2022井用判级的独立复核。"""
from collections import Counter
from contextlib import closing
from datetime import date
from importlib.resources import files
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import load_workbook

from equipeffi.application.services.extended_analysis import ExtendedRequest
from equipeffi.composition import create_batch_evaluation_service, create_extended_analysis_service
from equipeffi.infrastructure.excel.template_resource import V69ExtendedTemplateResource
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths


# 表1原页的数据行从页内第一个型号开始计数。
PDF_ROWS = (
    (5, 1, "75QJ1-20", "1", "20", "2850", "30", "0.25", "71"),
    (6, 1, "100QJ3.2-189", "3.5", "189", "2850", "48", "4", "96"),
    (6, 2, "100QJ3.2-243", "3.5", "243", "2850", "48", "5.5", "96"),
    (6, 3, "100QJ3.2-342", "3.5", "342", "2850", "48", "7.5", "96"),
    (29, 23, "400QJ400-80", "400", "80", "2900", "75", "140", "377"),
    (29, 33, "400QJ400-80", "400", "80", "1450", "76", "140", "377"),
    (30, 5, "400QJ500-120", "500", "120", "2900", "75", "280", "377"),
    (30, 15, "400QJ500-120", "500", "120", "1450", "77", "250", "377"),
    (31, 13, "500QJ1000-108", "1000", "108", "1450", "77", "450", "460"),
)


class WellPumpProductPointTests(unittest.TestCase):
    def setUp(self):
        self.service = create_extended_analysis_service(with_persistence=False)

    def evaluate(self, **values):
        return self.service.evaluate(ExtendedRequest({
            "category_id": "submersible_well", "pump_variant": "充水式", "rated_power": "140",
            "rated_motor_efficiency": "90", "pump_unit_efficiency": "95",
            "hydraulic_acceptance_grade1": "1U", "hydraulic_acceptance_grade23": "2U", **values,
        }, date(2026, 11, 25)))

    def test_transcription_matches_source_pages_and_conflict_coordinates(self):
        path = files("equipeffi").joinpath("resources", "standards", "gbt2816_2014_well_pump_points.json")
        pack = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual("GB/T 2816-2014", pack["standard"])
        self.assertEqual("a206c64d83564b1364abd114c1d72c1c6d6f871f62c743fd2676c36b0e9899a9", pack["source_sha256"])
        self.assertEqual(list(range(5, 32)), [page["pdf_page"] for page in pack["pages"]])
        self.assertEqual(1130, sum(len(page["rows"]) for page in pack["pages"]))
        self.assertEqual(9, sum(count > 1 for count in Counter(
            row[1] for page in pack["pages"] for row in page["rows"]
        ).values()))
        by_page_and_row = {
            (page["pdf_page"], row[0]): tuple(row) for page in pack["pages"] for row in page["rows"]
        }
        for page, row, *values in PDF_ROWS:
            with self.subTest(page=page, row=row):
                self.assertEqual((row, *values), by_page_and_row[page, row])

    def test_exact_model_and_complete_point_use_pump_efficiency_times_motor_efficiency(self):
        # GB/T 2816 PDF5 表1首行泵效率30%，独立电机资料80%示例。GB 32030 单相档+3.5/1.8。
        values = {"pump_variant": "单相", "rated_power": "0.25", "rated_motor_efficiency": "80",
                  "hydraulic_acceptance_grade1": "1B", "hydraulic_acceptance_grade23": "2B",
                  "pump_unit_efficiency": "27.5", "basis_standard_version": "GB/T 2816-2014、GB/T 2818-2014"}
        for route in ({"pump_model": " ７５ｑｊ１－２０ "}, {"specified_flow": "1", "specified_head": "20"}):
            with self.subTest(route=route):
                result = self.evaluate(**values, **route)
                self.assertEqual("1级", result.grade, result.explanation)
                self.assertEqual(("27.50", "25.80", None), result.thresholds)
                refs = str(result.references)
                self.assertIn("GB/T 2818-2014", refs)
                self.assertIn("表1，PDF 5，本页第1条", refs)
                self.assertIn("gbt2816_2014_well_pump_points.json", result.references["source_sha256"])
        result = self.evaluate(**(values | {"rated_motor_efficiency": "", "pump_model": "75QJ1-20"}))
        self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
        self.assertIn("电动机额定效率", result.explanation)

    def test_duplicate_model_with_same_power_requires_speed(self):
        for route in ({"pump_model": "400QJ400-80"}, {"specified_flow": "400", "specified_head": "80"}):
            with self.subTest(route=route):
                ambiguous = self.evaluate(**route)
                self.assertEqual("INSUFFICIENT_DATA", ambiguous.evaluation_status)
                self.assertIn("转速", ambiguous.explanation)
                for speed, grade, limit in (("2900", "1级", "70.00"), ("1450", "2级", "70.90")):
                    result = self.evaluate(**route, pump_rated_speed=speed, pump_unit_efficiency="70.5")
                    self.assertEqual(grade, result.grade)
                    self.assertEqual(limit, result.thresholds[0])

    def test_duplicate_model_with_different_power_can_be_disambiguated_without_speed(self):
        for power, limit in (("280", "69.50"), ("250", "71.30")):
            with self.subTest(power=power):
                result = self.evaluate(rated_power=power, pump_model="400QJ500-120")
                self.assertEqual("1级", result.grade)
                self.assertEqual(limit, result.thresholds[0])

    def test_equal_efficiency_of_two_frames_does_not_make_a_unique_guarantee_point(self):
        values = dict(rated_power="5.5", specified_flow="8", specified_head="112", pump_rated_speed="2850",
                      hydraulic_acceptance_grade1="1B", hydraulic_acceptance_grade23="2B")
        # PDF6第25条与PDF7第13条是两个机座，虽均为53%仍各自保留行来源。
        ambiguous = self.evaluate(**values)
        self.assertEqual("INSUFFICIENT_DATA", ambiguous.evaluation_status)
        self.assertIn("多个", ambiguous.explanation)
        for model, page_row in (("100QJ8-112", "PDF 6，本页第25条"), ("125QJ8-112", "PDF 7，本页第13条")):
            with self.subTest(model=model):
                result = self.evaluate(**values, pump_model=model)
                self.assertEqual("49.70", result.thresholds[0])
                self.assertIn(page_row, str(result.references))

    def test_mismatching_model_specs_or_report_values_require_reconciliation(self):
        values = {"pump_variant": "单相", "rated_power": "0.25", "pump_model": "75QJ1-20",
                  "hydraulic_acceptance_grade1": "1B", "hydraulic_acceptance_grade23": "2B"}
        for change in ({"specified_flow": "1.01"}, {"specified_head": "21"}, {"rated_power": "0.37"},
                       {"pump_rated_speed": "2900"}, {"specified_pump_efficiency": "31"}):
            with self.subTest(change=change):
                result = self.evaluate(**(values | change))
                self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
                self.assertIn("不一致", result.explanation)

    def test_source_flow_conflict_and_reported_pump_efficiency_fallback(self):
        values = {"rated_power": "4", "hydraulic_acceptance_grade1": "1B", "hydraulic_acceptance_grade23": "2B"}
        for route in ({"pump_model": "100QJ3.2-189"}, {"specified_flow": "3.2", "specified_head": "189"},
                      {"specified_flow": "3.5", "specified_head": "189"}):
            with self.subTest(route=route):
                without_report = self.evaluate(**values, **route)
                self.assertEqual("INSUFFICIENT_DATA", without_report.evaluation_status)
                self.assertIn("EQP-STD-GB32030-004", str(without_report.references))
                self.assertRegex(without_report.explanation, r"3\.2.*3\.5")
                reported = self.evaluate(**values, **route, specified_pump_efficiency="49")
                self.assertEqual("1级", reported.grade)
                self.assertEqual("46.10", reported.thresholds[0])
                self.assertIn("EQP-STD-GB32030-004", str(reported.references))

    def test_outside_table_uses_reported_pump_efficiency_and_keeps_grade_three_pending(self):
        result = self.evaluate(pump_model="500QJ1000-110", rated_power="450")
        self.assertIsNone(result.grade)
        self.assertIn("规定点泵效率", result.explanation)
        reported = self.evaluate(pump_model="500QJ1000-110", rated_power="450", specified_pump_efficiency="78")
        self.assertEqual(("72.20", "71.20", None), reported.thresholds)
        pending = self.evaluate(pump_model="500QJ1000-108", rated_power="450", pump_unit_efficiency="68")
        self.assertEqual("INSUFFICIENT_DATA", pending.evaluation_status)
        self.assertIn("三级效率容差", pending.explanation)

    def test_workbook_disambiguates_the_same_model_and_power_using_the_reported_speed(self):
        template = V69ExtendedTemplateResource()
        entry = next(item for item in template.entry["sheets"] if item["sheet_name"] == "潜水电泵")
        columns = {field["field_id"]: field["column"] for field in entry["fields"]}
        with TemporaryDirectory() as directory:
            root = Path(directory)
            paths = AppDataPaths(root / "data")
            source, output = root / "input.xlsx", root / "output.xlsx"
            with closing(load_workbook(template.template_path)) as workbook:
                sheet = workbook[entry["sheet_name"]]
                for number, speed in ((4, "2900"), (5, "1450")):
                    values = {
                        "device_name": f"井用样例{number}", "quantity": 1, "category_id": "井用潜水电泵",
                        "pump_variant": "充水式", "rated_power": "140", "pump_model": "400QJ400-80",
                        "pump_rated_speed": speed, "rated_motor_efficiency": "90", "pump_unit_efficiency": "70.5",
                        "hydraulic_acceptance_grade1": "1U", "hydraulic_acceptance_grade23": "2U",
                    }
                    for field, value in values.items():
                        sheet[f"{columns[field]}{number}"] = value
                workbook.save(source)
            service = create_batch_evaluation_service(paths=paths, motor_candidate=True,
                                                      extended=create_extended_analysis_service(paths=paths))
            service.evaluate_workbook(source, destination=output, as_of=date(2026, 11, 25))
            with closing(load_workbook(output, read_only=True)) as workbook:
                sheet = workbook[entry["sheet_name"]]
                for number, grade, limit in ((4, "1级", "70.00"), (5, "2级", "70.90")):
                    self.assertEqual(grade, sheet[f"{columns['conclusion']}{number}"].value)
                    self.assertIn(limit, sheet[f"{columns['reason']}{number}"].value)


if __name__ == "__main__":
    unittest.main()
