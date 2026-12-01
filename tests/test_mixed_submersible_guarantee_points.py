"""用 JB/T 10608—2017 PDF 6～9 页独立复核混流查表项目。"""
from contextlib import closing
from datetime import date
from dataclasses import replace
from decimal import Decimal
from importlib.resources import files
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from openpyxl import load_workbook

from equipeffi.application.services.extended_analysis import ExtendedRequest
from equipeffi.composition import create_batch_evaluation_service, create_extended_analysis_service
from equipeffi.domain.devices.extended import mixed_submersible
from equipeffi.infrastructure.excel.template_resource import V69ExtendedTemplateResource
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths


# 逐原页按效率列抄录，横向合并值逐序号展开。
PDF_EFFICIENCIES = {
    (1, 6): """51.0 53.0 54.0 54.0 51.5 56.5 57.0 58.0 57.5 57.0 59.0
        60.5 61.0 62.0 60.0 62.5 63.5 66.5 63.5 66.0 66.0 66.0 64.0 64.0
        66.5 68.0 68.0 67.5 65.5 65.5 68.0 69.0 69.0""",
    (1, 7): """68.0 68.0 68.5 69.5 70.5 70.0 70.0 70.0 70.0 70.5 71.0
        71.0 71.5 72.5 72.5 72.5""",
    (2, 7): "61.5 63.5 64.0 64.0 62.5 64.5 65.5 65.5 62.5 62.5 64.0 67.0 67.0 67.0 66.0",
    (2, 8): """64.5 65.5 67.0 68.0 67.5 68.0 67.0 68.0 69.0 69.5 69.5 68.0
        68.0 71.0 71.5 71.5 67.0 68.0 72.0 72.0 70.0 68.5 70.0 72.5 73.0
        72.5 70.5 73.5 73.5 74.0 72.0 72.5 73.0 73.0 73.5""",
    (2, 9): "74.5 74.0 73.5 73.5 74.0 74.0 74.0",
}

# 第二次按各表型号列、流量(m³/h)、扬程(m)和额定输出功率(kW)独立读取。
# 型号与数值规格一致的行用一次独立读取的规格表示两列，例外在表2序36单列核对。
PDF_MODELS = {
    (1, 6): """100:90-4.6-2.2 90-8-4 90-12-5.5 120-15-11
        150:170-3-3 200-5-5.5 210-8-7.5 210-13-15 190-15-15
        200:370-3-5.5 320-5-7.5 350-7-11 350-12-22 350-14-22
        250:600-4.2-15 650-7-22 700-11-37 750-14-45
        300:900-5.5-22 900-9-37 900-12-45 950-14.5-55
        350:900-4.6-18.5 1100-6.2-30 1470-6-37 1100-10-45 1250-10.5-55 1150-15-75
        400:1700-5.7-45 2500-7-75 1900-10-75 2200-10.5-110 2000-12-110""",
    (1, 7): """400:1800-14.5-110
        500:2700-6.2-75 2700-8-90 2600-10-110 2650-12-132 2500-15.7-160 2750-19.2-220
        600:3900-5.5-90 4500-7-132 4500-9-160 4800-10-200 3900-11.5-185
        4000-13-220 4000-15-250 4300-16-280 3900-22.5-355""",
    (2, 7): """300:900-5-22 900-9-37 900-12-55 1000-15.8-75
        350:1100-4.5-22 1300-7.8-45 1100-9-45 1150-15-75
        400:1750-4.7-37 1350-6.4-37 1650-7.5-55 2100-9.5-90 1080-11-55 930-13-55 1700-15-110""",
    (2, 8): """500:2200-5.8-55 2300-7.5-75 2150-10.2-90 2450-12.5-132 2400-15.5-160 2500-20-220
        600:2900-6-75 3200-9-132 2500-12-132 3200-14.6-200 3200-20.5-280
        700:3400-6-90 3366-9-132 4200-12-220 4600-16-315 4250-22-400
        800:6000-6-160 6100-7.8-200 6200-12-315 6200-15-400 6200-22-560
        900:7500-7-220 7500-9-280 7600-12.5-400 7600-15.5-500 8100-22-710
        1000:9000-7.5-280 11000-11.2-500 11000-15.8-710 10500-23-1000
        1200:13000-9.2-500 12500-12.2-630 13500-14.5-800 13000-21.5-1120 1400:19200-9-710""",
    (2, 9): """1400:20500-12-1000 19000-16-1250 19500-20-1600
        1600:28500-8.6-1000 28500-10.8-1250 24000-20.5-2000 28000-15.5-1800""",
}


def expected_rows():
    sequence = {1: 0, 2: 0}
    for (table, page), points in PDF_MODELS.items():
        pump_type = "QHW" if table == 1 else "QHD"
        for point, efficiency in zip(points.split(), PDF_EFFICIENCIES[table, page].split(), strict=True):
            if ":" in point:
                outlet, point = point.split(":")
            q, h, p = point.split("-")
            sequence[table] += 1
            row = sequence[table]
            model = f"{outlet}{pump_type}{point}"
            yield table, page, row, model, "6100" if (table, row) == (2, 36) else q, h, p, efficiency


class MixedSubmersibleGuaranteePointTests(unittest.TestCase):
    def setUp(self):
        self.service = create_extended_analysis_service(with_persistence=False)

    def evaluate(self, **values):
        return self.service.evaluate(ExtendedRequest({
            "category_id": "submersible_mixed", "pump_variant": "蜗壳式", "rated_power": "2.2",
            "pump_unit_efficiency": "90", "hydraulic_acceptance_grade1": "1B", **values,
        }, date(2026, 11, 25)))

    def test_pack_matches_each_point_read_from_the_pdf(self):
        path = files("equipeffi").joinpath("resources", "standards", "jbt10608_2017_guarantee_points.json")
        pack = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual("JB/T 10608-2017", pack["standard"])
        self.assertEqual("eb7d34d0c56f435ad3775f175b5179c1d805219ce0d8f8392b97137360a49c91", pack["source_sha256"])
        actual = [
            (table["number"], page["pdf_page"], row, model, q, Decimal(h), p, efficiency)
            for table in pack["tables"] for page in table["pages"]
            for row, model, q, h, p, efficiency in page["rows"]
        ]
        oracle = [
            (table, page, row, model, q, Decimal(h), p, efficiency)
            for table, page, row, model, q, h, p, efficiency in expected_rows()
        ]
        self.assertEqual(106, len(actual))
        self.assertEqual(oracle, actual)
        self.assertEqual(106, len({row[3] for row in actual}))
        self.assertEqual(106, len({(row[0], *row[4:7]) for row in actual}))

    def test_all_unambiguous_rows_supply_the_specified_unit_efficiency(self):
        # GB 32030 表6一级分别按结构和PN段增加固定百分点。
        for table, page, row, model, q, h, p, efficiency in expected_rows():
            if (table, row) == (2, 36):
                continue
            band = sum(Decimal(p) > upper for upper in (22, 100, 185, 355))
            increment = (("3.5", "4.0", "4.5", "4.5", "3.5"), ("3.0", "3.5", "4.0", "3.5", "3.0"))[table - 1][band]
            limit = Decimal(efficiency) + Decimal(increment)
            values = {"pump_variant": "蜗壳式" if table == 1 else "导叶式", "rated_power": p,
                      "mixed_blade_angle": "0", "pump_unit_efficiency": str(limit)}
            for route in ({"pump_model": model}, {"specified_flow": q, "specified_head": h}):
                with self.subTest(table=table, row=row, route=route):
                    result = self.evaluate(**values, **route)
                    self.assertEqual("1级", result.grade, result.explanation)
                    self.assertEqual(limit, Decimal(result.thresholds[0]))
                    trace = str(result.references)
                    self.assertRegex(trace, rf"表{table}\b.*PDF\s*{page}\b.*序{row}\b")

    def test_aliases_must_preserve_the_published_model(self):
        result = self.evaluate(pump_model=" １００ｑｈｗ９０－４．６－２．２ ")
        self.assertEqual("1级", result.grade, result.explanation)
        self.assertEqual(
            "c650359767c1eb9355f1390af2881ac909d15c36c53382d72b125e1aaba4f6fd",
            result.references["source_sha256"]["jbt10608_2017_guarantee_points.json"],
        )
        for model in ("100QHW90-4.6-2.2A", "100QHW90-4.6-2", "100QHW904.62.2"):
            with self.subTest(model=model):
                self.assertIsNone(self.evaluate(pump_model=model).grade)

    def test_type_power_and_point_conflict_prevent_silent_table_lookup(self):
        for changes in (
            {"rated_power": "2.2001"},
            {"specified_flow": "90.0001"},
            {"specified_head": "4.6001"},
            {"pump_variant": "导叶式", "mixed_blade_angle": "0"},
            {"specified_unit_efficiency": "50"},
        ):
            with self.subTest(changes=changes):
                result = self.evaluate(pump_model="100QHW90-4.6-2.2", **changes)
                self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
        result = self.evaluate(pump_model="100QHW90-4.6-2.2", specified_unit_efficiency="51")
        self.assertEqual("1级", result.grade)

    def test_unlisted_or_incomplete_point_uses_an_independently_obtained_efficiency(self):
        for values in ({"specified_flow": "90"}, {"specified_flow": "91", "specified_head": "4.6"},
                       {"pump_model": "100QHW91-4.6-2.2"}, {"pump_model": "Custom-100"}):
            with self.subTest(values=values):
                missing = self.evaluate(**values)
                self.assertEqual("INSUFFICIENT_DATA", missing.evaluation_status)
                reported = self.evaluate(specified_unit_efficiency="51.1", **values)
                self.assertEqual("1级", reported.grade)
                self.assertEqual("54.60", reported.thresholds[0])

    def test_reported_efficiency_does_not_bypass_unlisted_standard_model_conflicts(self):
        for model, values, reason in (
            ("100QHD91-4.6-2.2", {}, "不一致"),
            ("100QHW91-4.6-2.3", {}, "不一致"),
            ("100QHW91-4.6-2.2", {"specified_flow": "90"}, "不一致"),
            ("100QHW91-4.6-2.2", {"specified_head": "4.7"}, "不一致"),
            ("101QHW90-4.6-2.2", {}, "规定点已在表1或表2列出"),
        ):
            with self.subTest(model=model, values=values):
                result = self.evaluate(pump_model=model, specified_unit_efficiency="51.1", **values)
                self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
                self.assertIsNone(result.grade)
                self.assertIn(reason, result.explanation)

    def test_a_duplicate_model_or_guarantee_point_requires_disambiguation(self):
        points, digest = mixed_submersible._guarantee_points()
        first = points[0]
        for duplicate, query in (
            (replace(first, row=999), {"pump_model": first.model}),
            (replace(first, row=999, model="999QHW90-4.6-2.2"),
             {"specified_flow": "90", "specified_head": "4.6"}),
        ):
            with self.subTest(query=query), patch.object(
                mixed_submersible, "_guarantee_points", return_value=((first, duplicate), digest)
            ):
                result = self.evaluate(**query)
                self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
                self.assertIn("匹配多行", result.explanation)

    def test_guide_vane_lookup_requires_documented_zero_setting(self):
        values = {"pump_variant": "导叶式", "rated_power": "22", "pump_model": "300QHD900-5-22"}
        for angle in ("", "2.5", "-2.5"):
            with self.subTest(angle=angle):
                result = self.evaluate(mixed_blade_angle=angle, **values)
                self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
                self.assertIn("角", result.explanation)
                reported = self.evaluate(mixed_blade_angle=angle, specified_unit_efficiency="61", **values)
                self.assertEqual("64.00", reported.thresholds[0])
        self.assertEqual("64.50", self.evaluate(**values, mixed_blade_angle="0").thresholds[0])

    def test_table2_row36_keeps_both_source_values_and_cannot_supply_the_baseline(self):
        values = {"pump_variant": "导叶式", "rated_power": "560", "mixed_blade_angle": "0"}
        for route in ({"pump_model": "800QHD6200-22-560"},
                      {"specified_flow": "6100", "specified_head": "22"},
                      {"specified_flow": "6200", "specified_head": "22"}):
            with self.subTest(route=route):
                result = self.evaluate(**values, **route)
                self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
                self.assertIn("EQP-STD-GB32030-003", str(result.references))
                self.assertRegex(result.explanation, "6100.*6200|6200.*6100")
                reported = self.evaluate(**values, **route, specified_unit_efficiency="71")
                self.assertEqual("1级", reported.grade)
                self.assertEqual("74.00", reported.thresholds[0])
                self.assertIn("EQP-STD-GB32030-003", str(reported.references))

    def test_current_workbook_uses_the_model_and_the_complete_guarantee_point(self):
        template = V69ExtendedTemplateResource()
        entry = next(item for item in template.entry["sheets"] if item["sheet_name"] == "潜水电泵")
        columns = {field["field_id"]: field["column"] for field in entry["fields"]}
        rows = (
            # JB/T 10608 表1序26，基值68.0%，GB 32030 表6蜗壳式一级加4.0点。
            dict(pump_variant="蜗壳式", rated_power="45", pump_unit_efficiency="72",
                 pump_model="350QHW1100-10-45"),
            # JB/T 10608 表2序1，基值61.5%，GB 32030 表6导叶式一级加3.0点。
            dict(pump_variant="导叶式", rated_power="22", pump_unit_efficiency="64.5",
                 specified_flow="900", specified_head="5", mixed_blade_angle="0"),
        )
        with TemporaryDirectory() as directory:
            root = Path(directory)
            paths = AppDataPaths(root / "data")
            source = root / "input.xlsx"
            output = root / "output.xlsx"
            with closing(load_workbook(template.template_path)) as workbook:
                sheet = workbook[entry["sheet_name"]]
                for number, values in enumerate(rows, 4):
                    values = dict(device_name=f"查表样例{number}", quantity=1, category_id="混流潜水电泵",
                                  hydraulic_acceptance_grade1="1B", **values)
                    for key, value in values.items():
                        sheet[f"{columns[key]}{number}"] = value
                workbook.save(source)
            service = create_batch_evaluation_service(paths=paths, motor_candidate=True,
                                                      extended=create_extended_analysis_service(paths=paths))
            service.evaluate_workbook(source, destination=output, as_of=date(2026, 11, 25))
            with closing(load_workbook(output, read_only=True)) as workbook:
                sheet = workbook[entry["sheet_name"]]
                for number, limit in ((4, "72.00"), (5, "64.50")):
                    self.assertEqual("1级", sheet[f"{columns['conclusion']}{number}"].value)
                    self.assertIn(limit, sheet[f"{columns['reason']}{number}"].value)


if __name__ == "__main__":
    unittest.main()
