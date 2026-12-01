"""独立复核 JB/T 11916 与 GB/T 24674 规定机组效率。"""

from contextlib import closing
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import load_workbook

from equipeffi.composition import create_batch_evaluation_service, create_extended_analysis_service
from equipeffi.infrastructure.excel.extended_sheets import current_download_contract
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths

from equipeffi.domain.devices.extended.air_water import PROFILES
from equipeffi.domain.devices.extended.reference_data import load_standard_data
from equipeffi.domain.devices.extended.large_pump_points import derive_centrifugal_basis
from equipeffi.domain.devices.extended.sewage_pump_points import lookup_sewage_basis


def large(**changes):
    inputs = dict(construction="蜗壳式", flow=800, power=30, speed=1500,
                  specific_speed=120, voltage=380, motor_fill="干式",
                  has_vfd=False, has_thrust_bearing=False, has_cooling_loop=False)
    return derive_centrifugal_basis(**(inputs | changes))


def sewage(**changes):
    inputs = dict(variant="旋流式", flow=7, head=7, power=Fraction("0.75"),
                  speed=3000, voltage=220, stages=1, has_cutter=False, blade_angle=None)
    return lookup_sewage_basis(**(inputs | changes))


class LargeProductPointTests(unittest.TestCase):
    def test_volute_800_matches_the_printed_motor_flow_and_zero_correction(self):
        # PDF7 表1 P30/n1500 = 92.3，PDF21 表A.1 A/Q800 = 85，PDF23 表A.4 n_s120 = 0。
        result = large()
        self.assertEqual(result.value, Fraction("77.455"))
        self.assertTrue(any("表1" in source and "1500" in source for source in result.sources))
        self.assertTrue(any("表A.1" in source and "800" in source for source in result.sources))
        self.assertTrue(any("表A.4" in source and "120" in source for source in result.sources))
        self.assertEqual(large(has_vfd=True).value, Fraction("73.53225"))
        self.assertEqual(large(has_thrust_bearing=True).value, Fraction("75.455"))
        self.assertEqual(large(has_cooling_loop=True).value, Fraction("74.455"))

    def test_guide_vane_and_filled_motors_use_their_separate_values(self):
        # PDF7 表1 P55/n1500 = 93.5，PDF21 表A.1 B/Q100 = 75.5，PDF23 n_s80 = 3.0。
        inputs = dict(construction="导叶式", flow=100, power=55, specific_speed=80, voltage=660)
        self.assertEqual(large(**inputs).value, Fraction("66.7875"))
        self.assertEqual(large(**inputs, motor_fill="充油式").value, Fraction("63.1625"))
        self.assertEqual(large(**inputs, motor_fill="充水式").value, Fraction("62.4375"))

    def test_between_points_dashes_and_unreviewed_corrections_do_not_produce_values(self):
        for changes in (dict(flow=801), dict(specific_speed=125), dict(power=31), dict(voltage=3000),
                        dict(speed=600), dict(has_thrust_bearing=True, has_cooling_loop=True)):
            with self.subTest(changes=changes):
                result = large(**changes)
                self.assertIsNone(result.value)
                self.assertTrue(result.reason)


class SewageProductPointTests(unittest.TestCase):
    def test_table1_motor_phase_pair_and_impeller_column_are_independent(self):
        # PDF6 表1 序3，机组列为 22.6/24.4 与 27.4/29.6，泵列为33.5和40.2。
        for variant, voltage, efficiency in (
            ("旋流式", 220, "22.6"), ("旋流式", 380, "24.4"),
            ("其他式", 220, "27.4"), ("其他式", 660, "29.6"),
        ):
            with self.subTest(variant=variant, voltage=voltage):
                result = sewage(variant=variant, voltage=voltage)
                self.assertEqual(result.value, Fraction(efficiency))
                self.assertTrue(any("表1" in source and "序3" in source for source in result.sources))

    def test_table1_cutting_and_merged_synchronous_speed(self):
        for speed in (1500, 3000):
            result = sewage(variant="其他式", flow=50, head=15, power=Fraction("7.5"),
                            voltage=380, speed=speed, has_cutter=True)
            self.assertEqual(result.value, Fraction("42.5"))  # PDF6 序30 46.5，§4.3.4 −4百分点
            self.assertTrue(any("4.3.4" in source for source in result.sources))
        self.assertIsNone(sewage(variant="其他式", flow=50, head=15, power=Fraction("7.5"),
                                 voltage=380, speed=1000).value)

    def test_table2_zero_angle_distinguishes_low_and_high_voltage(self):
        # PDF11 表2 序46：Q9650、H3，配套200 kW、500 r/min，低压64.7/高压62.3。
        inputs = dict(variant="轴流式", flow=9650, head=3, power=200, speed=500, blade_angle=0)
        self.assertEqual(sewage(**inputs, voltage=660).value, Fraction("64.7"))
        self.assertEqual(sewage(**inputs, voltage=6000).value, Fraction("62.3"))
        for changes in (dict(blade_angle=1), dict(blade_angle=None), dict(has_cutter=True)):
            self.assertIsNone(sewage(**(inputs | changes), voltage=660).value)

    def test_table1_other_impeller_at_row78_keeps_the_printed_51_3_percent(self):
        source = sewage(variant="其他式", flow=800, head=10, power=75, voltage=380, speed=1000)
        self.assertEqual(source.value, Fraction("51.3"))
        self.assertTrue(any("PDF 8" in location and "序78" in location for location in source.sources))

    def test_unresolved_points_dashes_and_stage_variants_use_report_only(self):
        for changes in (dict(flow=8), dict(stages=2), dict(voltage=1000),
                        dict(flow=3000, head=6, power=132, speed=1000, voltage=380)):
            with self.subTest(changes=changes):
                result = sewage(**changes)
                self.assertIsNone(result.value)
                self.assertTrue(result.reason)

    def test_multistage_uses_unique_single_stage_flow_without_matching_total_head_or_power(self):
        result = sewage(variant="其他式", flow=3, head=20, power=5, speed=None, stages=2)
        # 同流量、同型式只有表1序1，规定总扬程和实际装机功率进入主标准判级。
        self.assertEqual(result.value, Fraction("21.3"))
        self.assertTrue(any("4.3.2" in source for source in result.sources))
        self.assertTrue(any("序1，" in source for source in result.sources))
        multiple = sewage(variant="其他式", flow=7, head=20, power=5, speed=None, stages=2)
        self.assertIsNone(multiple.value)
        self.assertIn("不同参考值", multiple.reason)

    def test_changed_speed_requires_a_single_printed_point_with_original_speed(self):
        result = sewage(variant="其他式", flow=50, head=15, power=Fraction("7.5"),
                        speed=1000, voltage=380, has_cutter=True, speed_changed=True)
        self.assertEqual(result.value, Fraction("42.5"))
        self.assertTrue(any("4.3.7" in source and "1000" in source for source in result.sources))
        unknown = sewage(variant="轴流式", flow=4500, head=Fraction("3.8"), power=132,
                         speed=750, voltage=380, blade_angle=0, speed_changed=True)
        self.assertIsNone(unknown.value)


class CheckedPageCoverageTests(unittest.TestCase):
    def test_jbt11916_motor_flow_and_speed_tables_include_the_last_printed_columns(self):
        data, _ = load_standard_data("jbt11916_2025_centrifugal_basis.json")
        motor = data["motor_table"]
        self.assertEqual((len(motor["efficiency_percent"]), motor["synchronous_rpm"][-1]), (17, "250"))
        self.assertEqual(motor["efficiency_percent"]["375"], ["95.0", "95.1", "95.0", "94.9",
                                                              "94.8", "94.6", "94.3", "94.0", "93.0"])
        self.assertEqual(len(data["flow_table"]["rows"]), 22)
        self.assertEqual(data["flow_table"]["rows"][-1], ["10000", "90", "88"])
        self.assertEqual(len(data["specific_speed_table"]["rows"]), 22)
        self.assertEqual(data["specific_speed_table"]["rows"][-1], ["350", "4.5"])

    def test_gbt24674_each_page_final_row_and_independent_blank_speed_cells(self):
        data, _ = load_standard_data("gbt24674_2021_sewage_pump_points.json")
        expected = {
            "1": {6: (32, [["35.6"], ["40"]]), 7: (64, [["48.6"], ["52.7"]]),
                  8: (94, [["56.0"], ["61.0"]]), 9: (128, [None, ["63.2"]]),
                  10: (138, [None, ["63.2"]])},
            "2": {10: (15, [["61.1"]]), 11: (48, [["65.7", "63.2"]]),
                  12: (79, [["65.7"]]), 13: (103, [["65.0"]])},
        }
        for table, pages in expected.items():
            rows = data["tables"][table]
            self.assertEqual(len(rows), max(serial for serial, _ in pages.values()))
            last_rows = {row[0]: (row[1], row[7:]) for row in rows}
            self.assertEqual(last_rows, pages)
        blanks = {row[1] for row in data["tables"]["2"] if not row[6]}
        self.assertEqual(blanks, {33, 44, 56, 63, 68})
        known_missing = sewage(variant="轴流式", flow=4500, head=Fraction("3.8"), power=132,
                               speed=750, voltage=380, blade_angle=0)
        self.assertIsNone(known_missing.value)

    def test_gbt24674_table3_keeps_phases_empty_values_and_final_column(self):
        data, _ = load_standard_data("gbt24674_2021_sewage_pump_points.json")
        table = data["motor_table"]
        rows = {power: (page, values) for page, power, *values in table["rows"]}
        self.assertEqual(len(rows), 34)
        self.assertEqual(table["synchronous_rpm"][-1], "250")
        self.assertEqual(rows["0.75"][1][0], ["72.0", "77.4"])
        self.assertIsNone(rows["1.8"][1][3])
        self.assertEqual(rows["375"], (16, [
            ["95.0"], ["95.1"], ["95.0"], ["94.9"], ["94.8"], ["94.6"], ["94.3"], ["94.0"], ["93.0"],
        ]))


def application_cases():
    common = dict(pump_basis_source="按产品标准表计算", pump_supply_voltage="380",
                  pump_supply_frequency="50")
    cases = (
        ("submersible_large", common | dict(
            pump_variant="离心式", rated_power="30", specified_flow="800", specified_head="10",
            head_at_rated_flow="9.8", pump_unit_efficiency="80.455",
            pump_motor_synchronous_speed="1500", pump_large_motor_kind="低压三相异步",
            pump_large_construction="蜗壳式", pump_large_specific_speed="120",
            pump_large_motor_fill="干式", pump_large_vfd="否", thrust_disc_sliding_bearing="否",
            pump_large_cooling_loop="否",
        ), "jbt11916_2025_centrifugal_basis.json", "80.455", "801"),
        ("submersible_sewage", common | dict(
            pump_variant="旋流式", rated_power="0.75", specified_flow="7", specified_head="7",
            head_at_rated_flow="6.79", pump_unit_efficiency="26.4",
            pump_motor_synchronous_speed="3000", pump_sewage_stages="1", pump_sewage_cutter="否",
        ), "gbt24674_2021_sewage_pump_points.json", "26.4", "8"),
    )
    return cases


class ProductPointApplicationTests(unittest.TestCase):
    def test_sewage_multistage_retains_actual_power_and_design_head_for_rating(self):
        category, inputs, _, _, _ = application_cases()[1]
        values = inputs | {"pump_variant": "其他式", "specified_flow": "3", "rated_power": "9",
                           "specified_head": "20", "head_at_rated_flow": "19.4",
                           "pump_motor_synchronous_speed": "", "pump_sewage_stages": "2",
                           "pump_unit_efficiency": "25.8"}
        result = PROFILES[category]["evaluate"](values)
        self.assertEqual(result["conclusion"], "1级")
        self.assertEqual(Fraction(result["references"]["exact_thresholds"][0]), Fraction("25.8"))
        self.assertEqual(PROFILES[category]["evaluate"](
            values | {"head_at_rated_flow": "19.39"})["conclusion"], "3级")

    def test_sewage_annex_cannot_replace_an_applicable_product_table_value(self):
        category, inputs, filename, _, _ = application_cases()[1]
        evaluate = PROFILES[category]["evaluate"]
        values = inputs | {"pump_unit_efficiency": "15", "specified_pump_efficiency": "10",
                           "rated_motor_efficiency": "77.4", "pump_large_motor_fill": "干式"}
        for mode, speed in (
            ("按附录A效率资料计算", ""),
            ("按附录A和表3无滑动轴承电机计算", "3000"),
            ("按附录A和表3无滑动轴承电机计算", "1500"),
        ):
            with self.subTest(mode=mode, speed=speed):
                blocked = evaluate(values | {"pump_basis_source": mode, "pump_motor_synchronous_speed": speed})
                self.assertEqual(blocked["status"], "INSUFFICIENT_DATA")
                self.assertIn("已有产品标准表值", blocked["reason"])
                self.assertIn(filename, blocked["references"]["source_sha256"])
                self.assertTrue(any("表1" in source and "序3" in source
                                    for source in blocked["references"]["sources"]))
                self.assertNotIn("exact_thresholds", blocked["references"])

        table = evaluate(values)
        changed_speed = evaluate(values | {"pump_basis_source": "按同一表点变更同步转速计算",
                                           "pump_motor_synchronous_speed": "1500"})
        for result in (table, changed_speed):
            self.assertEqual(result["conclusion"], "未达3级")
            self.assertEqual(Fraction(result["references"]["exact_thresholds"][2]), Fraction("23.302"))

    def test_sewage_annex_accepts_verified_curve_value_and_uses_exact_table3_motor_point(self):
        category, inputs, filename, _, _ = application_cases()[1]
        profile = PROFILES[category]
        values = inputs | {
            "pump_basis_source": "按附录A和表3无滑动轴承电机计算", "pump_large_motor_fill": "干式",
            "specified_flow": "8", "specified_head": "9", "head_at_rated_flow": "8.73",
            "specified_pump_efficiency": "42", "pump_unit_efficiency": "33.008",
        }
        # 测试中的42%是外部资料输入，表3序列中的0.75 kW、3000 r/min三相值为77.4%。
        outcome = profile["evaluate"](values)
        self.assertEqual(outcome["conclusion"], "1级")
        refs = outcome["references"]
        self.assertEqual(Fraction(refs["exact_thresholds"][0]), Fraction("33.008"))
        self.assertIn(filename, refs["source_sha256"])
        self.assertTrue(any("图A.2" in source for source in refs["sources"]))
        self.assertIn("specified_pump_efficiency", profile["visible_fields"](values))
        self.assertNotIn("rated_motor_efficiency", profile["visible_fields"](values))
        for changes in (
            {"pump_motor_synchronous_speed": "750"}, {"pump_supply_voltage": "6000"},
            {"specified_pump_efficiency": ""}, {"specified_flow": "7", "specified_head": "7"},
        ):
            self.assertEqual(profile["evaluate"](values | changes)["status"], "INSUFFICIENT_DATA")

        reported = values | {
            "pump_basis_source": "按附录A效率资料计算", "rated_motor_efficiency": "77.4",
            "pump_motor_synchronous_speed": "", "pump_sewage_cutter": "是",
        }
        outcome = profile["evaluate"](reported)
        self.assertEqual(Fraction(outcome["references"]["exact_thresholds"][0]), Fraction("29.008"))
        self.assertIn("rated_motor_efficiency", profile["visible_fields"](reported))

        for changes, expected in (
            ({"pump_large_motor_fill": "充油式"}, "30.908"),
            ({"pump_large_motor_fill": "充水式"}, "31.538"),
            ({"pump_supply_voltage": "220", "pump_large_motor_kind": "普通单相"}, "30.74"),
            ({"pump_supply_voltage": "220", "pump_large_motor_kind": "单相电容运转"}, "32.84"),
        ):
            result = profile["evaluate"](values | changes)
            self.assertEqual(Fraction(result["references"]["exact_thresholds"][0]), Fraction(expected))
        combination = values | {"pump_supply_voltage": "220", "pump_large_motor_kind": "单相电容运转",
                                "pump_large_motor_fill": "充水式"}
        self.assertEqual(profile["evaluate"](combination)["status"], "INSUFFICIENT_DATA")
        self.assertIn("pump_large_motor_kind", profile["visible_fields"](combination))

    def test_sewage_annex_report_and_table3_round_trip_current_download(self):
        category, inputs, filename, _, _ = application_cases()[1]
        values = inputs | {"specified_flow": "8", "specified_head": "9", "head_at_rated_flow": "8.73",
                           "specified_pump_efficiency": "42", "pump_unit_efficiency": "33.008"}
        with TemporaryDirectory() as directory:
            root = Path(directory)
            paths = AppDataPaths(root / "data")
            service = create_extended_analysis_service(paths=paths)
            batch = create_batch_evaluation_service(paths=paths, extended=service, motor_candidate=True)
            sheets = batch.template_resource.entry["sheets"]
            original = next(sheet for sheet in sheets if sheet["sheet_name"] == "潜水电泵")
            contract = current_download_contract(original)
            columns = {(field["field_id"], field["label"], field["unit"]): field["column"]
                       for field in contract["fields"]}
            source = batch.export_blank_template(root / "sewage-annex.xlsx")
            with closing(load_workbook(source)) as workbook:
                sheet = workbook["潜水电泵"]
                spec = service.profiles[category]
                for row, changed in enumerate((
                    {"pump_basis_source": "按附录A和表3无滑动轴承电机计算", "pump_large_motor_fill": "干式"},
                    {"pump_basis_source": "按附录A效率资料计算", "rated_motor_efficiency": "77.4"},
                ), 4):
                    row_values = values | changed
                    sheet[f"A{row}"], sheet[f"B{row}"], sheet[f"C{row}"] = f"设备{row}", 1, spec["label"]
                    for key, label, unit, _ in spec["fields"]:
                        if key in row_values:
                            sheet[f"{columns[(key, label, unit)]}{row}"] = row_values[key]
                workbook.save(source)
            report = batch.evaluate_workbook(source)
            self.assertEqual(report.summary.conclusion_quantities, {"1级": 2})
            record = batch.open_batch_record(report.batch_record_id)
            results = record.summary["extended_row_evidence"]["潜水电泵"]
            self.assertEqual([Fraction(row["exact_thresholds"][0]) for row in results],
                             [Fraction("33.008"), Fraction("33.008")])
            refs = next(sheet["evaluation_provenance"] for sheet in record.summary["sheets"]
                        if sheet["sheet_name"] == "潜水电泵")
            self.assertIn(filename, refs[results[0]["provenance_index"]]["source_sha256"])

    def test_declared_product_point_path_drives_main_standard_and_preserves_the_source(self):
        for profile, inputs, filename, threshold, off_point in application_cases():
            with self.subTest(profile=profile):
                spec = PROFILES[profile]
                visible = spec["visible_fields"]
                self.assertIn("specified_unit_efficiency", visible({}))
                self.assertNotIn("pump_motor_synchronous_speed", visible({}))
                self.assertEqual(profile == "submersible_large", "specified_unit_efficiency" in visible(inputs))
                self.assertEqual(profile == "submersible_sewage", "pump_motor_synchronous_speed" in visible(inputs))
                outcome = spec["evaluate"](inputs)
                self.assertEqual(outcome["conclusion"], "1级")
                refs = outcome["references"]
                self.assertEqual(Fraction(refs["exact_thresholds"][0]), Fraction(threshold))
                self.assertEqual(len(refs["source_sha256"][filename]), 64)
                below = spec["evaluate"](inputs | {"head_at_rated_flow": "1"})
                self.assertEqual(below["conclusion"], "未达3级")
                missing = spec["evaluate"](inputs | {"specified_flow": off_point})
                self.assertEqual(missing["status"], "INSUFFICIENT_DATA")
                self.assertEqual(missing["references"]["source_sha256"][filename], refs["source_sha256"][filename])

    def test_large_report_basis_without_legacy_specific_speed(self):
        category, inputs, filename, _, _ = application_cases()[0]
        inputs = inputs | {"pump_large_specific_speed": ""}
        spec = PROFILES[category]
        thin = spec["evaluate"](inputs)
        self.assertEqual("INSUFFICIENT_DATA", thin["status"])
        self.assertIn("规定机组效率资料", thin["reason"])
        report = spec["evaluate"](inputs | {"specified_unit_efficiency": "77.455"})
        self.assertEqual("1级", report["conclusion"])
        self.assertNotIn(filename, report["references"]["source_sha256"])
        self.assertIn("用户资料的规定机组效率", report["references"]["sources"])

    def test_v69_product_point_grade_and_resource_are_preserved_in_one_batch(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            paths = AppDataPaths(root / "data")
            service = create_extended_analysis_service(paths=paths)
            batch = create_batch_evaluation_service(paths=paths, extended=service, motor_candidate=True)
            resource = batch.template_resource
            sheet_entry = next(sheet for sheet in resource.entry["sheets"] if sheet["sheet_name"] == "潜水电泵")
            columns = {(field["field_id"], field["label"], field["unit"]): field["column"]
                       for field in sheet_entry["fields"]}
            source = root / "product-points.xlsx"
            with closing(load_workbook(resource.template_path)) as workbook:
                sheet = workbook["潜水电泵"]
                for row, (category, values, _, _, _) in enumerate(application_cases(), 4):
                    spec = service.profiles[category]
                    sheet[f"A{row}"], sheet[f"B{row}"], sheet[f"C{row}"] = f"设备{row}", row - 2, spec["label"]
                    for key, label, unit, _ in spec["fields"]:
                        if key in values:
                            sheet[f"{columns[(key, label, unit)]}{row}"] = values[key]
                workbook.save(source)
            report = batch.evaluate_workbook(source)
            self.assertEqual(report.batch_record_error, "")
            self.assertEqual(report.summary.conclusion_quantities, {"1级": 5})
            record = batch.open_batch_record(report.batch_record_id)
            results = record.summary["extended_row_evidence"]["潜水电泵"]
            references = next(sheet["evaluation_provenance"] for sheet in record.summary["sheets"]
                              if sheet["sheet_name"] == "潜水电泵")
            self.assertEqual(len(references), 2)
            for saved, (category, _, filename, limit, _) in zip(results, application_cases(), strict=True):
                self.assertEqual(saved["category_id"], category)
                self.assertEqual(Fraction(saved["exact_thresholds"][0]), Fraction(limit))
                self.assertIn(filename, references[saved["provenance_index"]]["source_sha256"])
            self.assertEqual(service.records.list_records(), [])


if __name__ == "__main__":
    unittest.main()
