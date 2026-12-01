"""GB/T 2816—2014 规定点泵效率与GB 32030—2022井用判级的独立复核。"""
from collections import Counter
from contextlib import closing
from datetime import date
from fractions import Fraction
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
                self.assertEqual(("27.50", "25.80", "22.80"), result.thresholds)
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

    def test_outside_table_uses_reported_pump_efficiency_and_qualified_grade_three(self):
        result = self.evaluate(pump_model="500QJ1000-110", rated_power="450")
        self.assertIsNone(result.grade)
        self.assertIn("规定点泵效率", result.explanation)
        reported = self.evaluate(pump_model="500QJ1000-110", rated_power="450", specified_pump_efficiency="78")
        self.assertEqual(("72.20", "71.20", "66.69"), reported.thresholds)
        grade3 = self.evaluate(pump_model="500QJ1000-108", rated_power="450", pump_unit_efficiency="68")
        self.assertEqual("3级", grade3.grade)
        self.assertEqual("13167/200", grade3.references["exact_thresholds"][2])

    def test_annex_graph_keeps_reading_interval_and_guarantee_point_conditions(self):
        common = dict(pump_variant="单相", rated_power="0.25", rated_motor_efficiency="80",
                      pump_model="75QJ1.5-19", hydraulic_acceptance_grade1="1B",
                      hydraulic_acceptance_grade23="2B")
        above = self.evaluate(**common, pump_unit_efficiency="34")
        self.assertEqual("1级", above.grade, above.explanation)
        self.assertEqual(("31.10～33.50", "29.40～31.80", "26.22～28.50"), above.thresholds)
        self.assertNotIn("exact_thresholds", above.references)
        self.assertIn("图A.1", str(above.references))
        self.assertIn("gbt2816_2014_annex_a_curves.json", above.references["source_sha256"])
        near = self.evaluate(**common, pump_unit_efficiency="32")
        self.assertIsNone(near.grade)
        self.assertIn("原图", near.explanation)
        missing = self.evaluate(**(common | {"hydraulic_acceptance_grade1": "", "hydraulic_acceptance_grade23": ""}))
        self.assertIsNone(missing.grade)
        self.assertIsNone(self.evaluate(**common, specified_flow="1.8").grade)
        report = self.evaluate(**common, specified_pump_efficiency="36", pump_unit_efficiency="32.3")
        self.assertEqual("1级", report.grade)
        self.assertIn("exact_thresholds", report.references)

    def test_annex_boundaries_survive_reopening_a_saved_analysis(self):
        with TemporaryDirectory() as tmp:
            paths = AppDataPaths(Path(tmp))
            service = create_extended_analysis_service(paths=paths)
            request = ExtendedRequest(dict(category_id="submersible_well", pump_variant="单相",
                                           rated_power="0.25", rated_motor_efficiency="80",
                                           pump_model="75QJ1.5-19", pump_unit_efficiency="32",
                                           hydraulic_acceptance_grade1="1B", hydraulic_acceptance_grade23="2B"),
                                      date(2026, 12, 1))
            result, record_id = service.analyze_and_record(request)
            stored = create_extended_analysis_service(paths=paths).records.load_record(record_id)
            self.assertEqual(result.grade, stored.grade)
            self.assertEqual(result.ui_conclusion, stored.ui_conclusion)
            self.assertEqual([list(pair) for pair in result.references["graph_threshold_bounds"]],
                             stored.reference_snapshot["graph_threshold_bounds"])
            self.assertNotIn("exact_thresholds", stored.reference_snapshot)

    def test_motor_tables_and_single_phase_note(self):
        from fractions import Fraction as F
        from equipeffi.domain.devices.extended.well_submersible import well_motor_guarantee
        cases = [
            # GB/T 2818 PDF10,13,14. Powers/efficiencies come from the printed cells.
            ("YQS100-0.25", "充水式", "0.25", None, "", "51", 4),
            ("YQSY75-0.25", "充油式", "0.25", None, "", "53", 5),
            ("YQSP125-2.2", "屏蔽式", "2.2", None, "", "74", 6),
            ("YQSＤＰ100－2.2", "单相", "2.2", None, "普通单相", "66", 7),
            ("YQSDP100-2.2", "单相", "2.2", None, "单相电容运转", "67.98", 7),
            ("YQSDG75-0.25", "单相", "0.25", None, "普通单相", "56", 7),
        ]
        for model, variant, kw, speed, kind, expected, table in cases:
            with self.subTest(model=model, kind=kind):
                row = well_motor_guarantee(model, variant, F(kw), speed, None, 50, kind, None)
                self.assertEqual(F(expected), row.value, row.reason)
                self.assertIn(f"表{table}", str(row.sources))
        for model, variant, kw, rpm, kind in (
            ("YQSDP100-2.2", "单相", "2.2", None, ""),
            ("YQS250-75", "充水式", "75", None, ""),
            ("YQSY250-9.2", "充油式", "9.2", 3000, ""),
            ("YQS500-355", "充水式", "355", 1500, ""),
            ("YQSDP100-2.2", "充水式", "2.2", 3000, ""),
        ):
            self.assertIsNone(well_motor_guarantee(model, variant, F(kw), rpm, None, 50, kind, None).value)
        mismatch = well_motor_guarantee("YQS100-0.25", "充水式", F("0.25"), None, 380, 50, "", F(52))
        self.assertIsNone(mismatch.value)
        self.assertIn("不一致", mismatch.reason)

    def test_pump_and_motor_model_keep_independent_frame_and_efficiency(self):
        # Pump frame 75, motor frame 100. Table 1 of GB/T 2816 gives 30%,
        # table 4 of GB/T 2818 gives 51%. The unit baseline is 15.3%.
        direct = self.evaluate(pump_model="75QJ1-20", well_motor_model="YQS100-0.25", rated_power="0.25",
                               rated_motor_efficiency="", hydraulic_acceptance_grade1="1B",
                               hydraulic_acceptance_grade23="2B")
        self.assertEqual("1级", direct.grade, direct.explanation)
        self.assertEqual(Fraction("14.535"), Fraction(direct.references["exact_thresholds"][2]))
        self.assertIn("gbt2818_2014_motor_guarantees.json", direct.references["source_sha256"])
        self.assertIn("gbt2816_2014_well_pump_points.json", direct.references["source_sha256"])

    def test_current_workbook_resolves_motor_nameplate_and_preserves_evidence(self):
        from equipeffi.infrastructure.excel.extended_sheets import current_download_contract
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = AppDataPaths(root / "data")
            single = create_extended_analysis_service(paths=paths)
            batch = create_batch_evaluation_service(paths=paths, extended=single)
            source = batch.export_blank_template(root / "blank.xlsx")
            contract = next(s for s in batch.template_resource.entry["sheets"] if s["sheet_name"] == "潜水电泵")
            fields = current_download_contract(contract)["fields"]
            data = dict(category_id="submersible_well", pump_model="75QJ1-20", well_motor_model="YQS100-0.25",
                        rated_power="0.25", pump_variant="充水式", pump_unit_efficiency="20")
            direct, rid = single.analyze_and_record(ExtendedRequest(data, date(2026, 12, 1)))
            self.assertIsNotNone(rid)
            self.assertIn("达到1级效率限值", direct.explanation)
            with closing(load_workbook(source)) as book:
                sheet = book[contract["sheet_name"]]
                row = data | dict(quantity=1, device_name="井用电机铭牌", category_id="井用潜水电泵")
                for field in fields:
                    if field["field_id"] in row:
                        sheet[f"{field['column']}4"] = row[field["field_id"]]
                book.save(source)
            run = batch.evaluate_workbook(source, destination=root / "result.xlsx", as_of=date(2026, 12, 1))
            self.assertEqual("", run.batch_record_error)
            self.assertEqual(0, run.summary.input_error_rows)
            evidence, = batch.open_batch_record(run.batch_record_id).summary["extended_row_evidence"]["潜水电泵"]
            self.assertEqual(tuple(evidence["exact_thresholds"]), direct.references["exact_thresholds"])
            self.assertIn("GB/T 2818-2014 表4", str(evidence["sources"]))

    def test_annex_frames_speed_and_no_extrapolation(self):
        from fractions import Fraction
        from equipeffi.domain.devices.extended.well_submersible import resolve_well_pump_efficiency
        def lookup(frame, q, speed=None):
            return resolve_well_pump_efficiency(model=f"{frame}QJ{q}-999", flow=None, head=None,
                                                power=Fraction(10), speed=speed, reported=None)
        examples = ((75, 1.5), (100, 2), (125, 10), (150, 20), (175, 30), (200, 50),
                    (225, 60), (250, 100), (300, 200), (500, 400), (400, 400))
        for figure, (frame, flow) in enumerate(examples, 1):
            speed = {10: 1450, 11: 2900}.get(figure)
            result = lookup(frame, flow, speed)
            self.assertIsNotNone(result.bounds, (frame, flow, result.reason))
            self.assertIn(f"图A.{figure}，", str(result.sources))
        for args in ((75, 2.1), (75, 0.9), (500, 400), (500, 400, 2900), (400, 400, 1500)):
            self.assertIsNone(lookup(*args).bounds)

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
