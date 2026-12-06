"""GB 19761 / GB 28381—2026 的源表与 Application 回归。"""

from contextlib import closing
from datetime import date
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest

from openpyxl import load_workbook

from equipeffi.application.services.extended_analysis import ExtendedRequest
from equipeffi.composition import create_extended_analysis_service
from equipeffi.domain.devices.extended.air_water import _fan_row
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths


STANDARDS = Path(__file__).resolve().parents[1] / "specs/equipment_efficiency/source_standards"
FAN_WORKBOOK = STANDARDS / "gb19761_2020/data/GB19761_2020_表1-4核对工作簿.xlsx"
BLOWER_WORKBOOK = STANDARDS / "gb28381_2026/GB28381_2026_TABLE_VALUES.xlsx"
FAN = {"fan_use": "一般用途", "double_suction": "否", "inlet_box": "否"}
AXIAL = {"fan_use": "一般用途", "inlet_box": "否", "diffuser": "否",
         "variable_pitch": "否", "reversible": "否"}
ROTOR = {"fan_motor": "三相单速且低于6极"}
MEDIUM = {"medium_use": "一般用途空气"}
AS_OF = date(2026, 11, 25)
DELTA = Decimal("0.000001")


def request(category, **values):
    return ExtendedRequest({"category_id": category, **{key: str(value) for key, value in values.items()}}, AS_OF)


def interior(condition):
    if condition == "不适用":
        return Decimal(1)
    number = r"(\d+(?:\.\d+)?)"
    match = re.fullmatch(rf"(?:{number}[<≤])?(?:ψ|γ|ns|No)(?:([<≤>≥]){number})?", condition)
    if not match:
        raise AssertionError(condition)
    lo, op, hi = match.groups()
    if lo and hi:
        return (Decimal(lo) + Decimal(hi)) / 2
    if lo:
        return Decimal(lo) + 1
    return Decimal(hi) / 2 if op in ("<", "≤") else Decimal(hi) + 1


def oracle_number(value):
    return None if value in ("—", None) else Fraction(str(value))


class FanBlowerStandardOracles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.service = create_extended_analysis_service(with_persistence=False)

    def evaluate(self, category, **values):
        return self.service.evaluate(request(category, **values))

    def test_guarantee_point_inputs_match_reported_metrics_in_all_six_tables(self):
        turbine = dict(discharge_pressure=50, **MEDIUM)
        cases = [
            ("blower_mechanical", turbine | dict(inlet_flow=750), "polytropic_efficiency", "80.49",
             dict(blower_head="80.49", blower_total_head=100)),
            ("blower_axial", turbine | dict(inlet_flow=60000), "polytropic_efficiency", "81.3",
             dict(blower_head="81.3", blower_total_head=100)),
            ("blower_suspended", turbine | dict(inlet_flow=500), "overall_efficiency", "72",
             dict(blower_head=45, blower_mass_flow=".16", blower_input_kw=10)),
            ("blower_suspended", turbine | dict(inlet_flow=500), "overall_efficiency", "72",
             dict(blower_head=45, blower_outlet_m3s=".1", blower_outlet_density="1.6", blower_input_kw=10)),
            ("blower_screw", MEDIUM | dict(standard_flow="9.5", pressure_rise="124.11"), "specific_energy",
             "195", dict(blower_input_kw="32.5", blower_actual_flow=10)),
        ]
        for category in ("blower_roots_positive", "blower_roots_negative"):
            cases.append((category, MEDIUM | dict(standard_flow=1, pressure_rise="9.8", inlet_temperature=20),
                          "specific_energy", "30", dict(blower_input_kw="0.5", blower_actual_flow=1)))
        for category, base, key, direct, basis in cases:
            with self.subTest(category=category, basis=basis):
                expected = self.evaluate(category, **base, **{key: direct})
                derived = self.evaluate(category, **base, **basis)
                self.assertIsNotNone(derived.grade)
                self.assertEqual(expected.grade, derived.grade)
                self.assertEqual(Fraction(direct), Fraction(derived.details["parameter_derivation"]["value"]))
                partial = dict(basis)
                partial.pop(next(iter(basis)))
                self.assertEqual("INSUFFICIENT_DATA", self.evaluate(category, **base, **partial).evaluation_status)

    def assert_limits(self, result, limits):
        exact = tuple(oracle_number(text) for text in result.references["exact_thresholds"])
        self.assertEqual(exact, tuple(map(oracle_number, limits)))

    def assert_cutoffs(self, category, facts, metric, limits, *, lower_is_better=False):
        for value in (*map(lambda x: Decimal(str(x)), limits),
                      Decimal(str(limits[-1])) + (DELTA if lower_is_better else -DELTA)):
            result = self.evaluate(category, **facts, **{metric: value})
            matches = [
                index for index, item in enumerate(limits, 1)
                if (value <= Decimal(str(item)) if lower_is_better else value >= Decimal(str(item)))
            ]
            self.assertEqual(result.evaluation_status, "SUCCESS", result.explanation)
            self.assertEqual(result.ui_conclusion, f"{matches[0]}级" if matches else "未达3级")
            self.assert_limits(result, limits)

    def test_all_fan_rows_and_correct_efficiency_for_each_table(self):
        with closing(load_workbook(FAN_WORKBOOK, read_only=True, data_only=True)) as workbook:
            row_counts = []
            for table in range(1, 5):
                rows = tuple(workbook[f"表{table}"].iter_rows(min_row=5, max_col=9, values_only=True))
                row_counts.append(len(rows))
                for row, (_, condition, speed, wheel, grade3, grade2, grade1, _, _) in enumerate(rows, 5):
                    with self.subTest(table=table, row=row):
                        limits = grade1, grade2, grade3
                        point = tuple(map(interior, (condition, speed, wheel)))
                        # 表3基础值逐行核对。产品按 D04 选取适用行再施加修正。
                        if table == 3:
                            actual, trace, table = _fan_row((3,), *map(Fraction, point))
                            self.assertEqual(3, table)
                            self.assertEqual(tuple(map(oracle_number, actual)), tuple(map(oracle_number, limits)))
                            self.assertIn(f"表3!E{row}:G{row}", trace)
                            continue
                        if table == 4:
                            key, base, metric = "centrifugal_fan_external_rotor", ROTOR, "unit_efficiency"
                        else:
                            key, base, metric = "centrifugal_fan", FAN, "fan_efficiency"
                        facts = base | dict(zip(("pressure_coefficient", "specific_speed", "size_number"), point))
                        if grade1 == "—":
                            result = self.evaluate(key, **facts, **{metric: "80"})
                            self.assertEqual(result.evaluation_status, "INSUFFICIENT_DATA")
                            self.assertIsNone(result.grade)
                            self.assertIn(f"表{table}!E{row}:G{row}", result.references["sources"][0])
                        else:
                            self.assert_cutoffs(key, facts, metric, limits)
            # 独立源工作簿的记录数防止漏读合并或特殊表头展开行。
            self.assertEqual(row_counts, [24, 49, 12, 50])

    def test_all_blower_source_points_with_inclusive_limits_and_dash(self):
        profiles = (
            "blower_mechanical", "blower_axial", "blower_suspended",
            "blower_roots_positive", "blower_roots_negative", "blower_screw",
        )
        effective = blanks = 0
        with closing(load_workbook(BLOWER_WORKBOOK, read_only=True, data_only=True)) as workbook:
            for table, profile in enumerate(profiles, 1):
                rows = tuple(workbook[f"表{table}"].values)
                if table <= 3:
                    for number, row in enumerate(rows[4:], 5):
                        metric = "overall_efficiency" if table == 3 else "polytropic_efficiency"
                        with self.subTest(table=table, row=number):
                            self.assert_cutoffs(
                                profile, MEDIUM | {"inlet_flow": row[0], "discharge_pressure": "30"}, metric, row[1:4],
                            )
                        effective += 3
                    continue
                width = {4: 10, 5: 9, 6: 14}[table]
                for index in range(4, len(rows), 3):
                    for column, header in enumerate(rows[3][2:2 + width], 2):
                        facts = MEDIUM | {
                            "standard_flow": rows[index][0], "pressure_rise": header.split()[0], "inlet_temperature": "45",
                        }
                        limits = tuple(rows[index + level][column] for level in range(3))
                        with self.subTest(table=table, flow=facts["standard_flow"], pressure=facts["pressure_rise"]):
                            if "—" in limits:
                                result = self.evaluate(profile, **facts, specific_energy="50")
                                self.assertEqual(result.evaluation_status, "INSUFFICIENT_DATA")
                                self.assertIsNone(result.grade)
                                self.assertIn("EQP-STD-GB28381-005", result.references["sources"])
                                blanks += 3
                            else:
                                self.assert_cutoffs(profile, facts, "specific_energy", limits, lower_is_better=True)
                                effective += 3
        self.assertEqual((effective, blanks), (2847, 123))

    def test_printed_appendix_examples_without_using_rounded_example_values(self):
        # A.1 (PDF 22): 630 和 800 m³/h 两源点。A.2 (PDF 22–23):
        # 8/10 m³/min 与 98/127.4 kPa 四源点。分数为按源值手工化简结果。
        inputs = (
            ("blower_mechanical", MEDIUM | {
                "inlet_flow": "750", "discharge_pressure": "30", "polytropic_efficiency": "80.49",
            }, ("28059/340", "26699/340", "25339/340")),
            ("blower_screw", MEDIUM | {
                "standard_flow": "9.5", "pressure_rise": "124.11", "specific_energy": "195",
            }, ("1632277/8400", "1713823/8400", "1795463/8400")),
        )
        for key, facts, limits in inputs:
            with self.subTest(category=key):
                result = self.evaluate(key, **facts)
                self.assertEqual(result.ui_conclusion, "2级")
                self.assert_limits(result, limits)
                self.assertIn("第5章、附录A", result.references["sources"])

    def test_explicit_table4_exclusion_explains_what_is_missing(self):
        category = "centrifugal_fan_external_rotor"
        facts = {"pressure_coefficient": "1.55", "specific_speed": "50", "size_number": "2", "unit_efficiency": "40"}
        for motor in ("三相6极及以上", "单相", "三相多速"):
            with self.subTest(motor=motor):
                result = self.evaluate(category, **facts, fan_motor=motor)
                self.assertEqual(result.evaluation_status, "INSUFFICIENT_DATA")
                self.assertIsNone(result.grade)
                self.assertIn("不适用表4", result.explanation)
                self.assertIn("其他适用路径", result.explanation)
                self.assertIn("第4章a)6)", result.references["sources"])
        unknown = self.evaluate(category, **facts, fan_motor="不确定类别")
        self.assertEqual(unknown.evaluation_status, "INSUFFICIENT_DATA")
        self.assertIn("核对外转子电动机型式", unknown.explanation)

    def test_turbo_blower_scope_can_derive_whole_unit_ratio_from_absolute_total_pressures(self):
        profiles = (
            ("blower_mechanical", "500", "polytropic_efficiency"),
            ("blower_axial", "60000", "polytropic_efficiency"),
            ("blower_suspended", "500", "overall_efficiency"),
        )
        for category, flow, efficiency_field in profiles:
            common = MEDIUM | {"inlet_flow": flow, efficiency_field: "84"}
            historical = self.evaluate(category, **common, pressure_ratio="1.3")
            self.assertEqual(historical.evaluation_status, "SUCCESS")
            for discharge, gauge, expected, ratio in (
                ("131.69", "29.999", "SUCCESS", "13/10"),
                ("131.689999", "29.999", "OUT_OF_STANDARD_SCOPE", None),
                ("303.9", "", "SUCCESS", "3"),
                ("303.900001", "", "INSUFFICIENT_DATA", None),
                ("303.900001", "30", "SUCCESS", None),
            ):
                with self.subTest(category=category, discharge=discharge, gauge=gauge):
                    result = self.evaluate(
                        category, **common, discharge_pressure=gauge,
                        blower_inlet_absolute_pressure="101.3",
                        blower_discharge_absolute_pressure=discharge,
                    )
                    self.assertEqual(result.evaluation_status, expected)
                    if expected == "SUCCESS":
                        self.assertEqual(result.grade, historical.grade)
                        self.assertEqual(result.thresholds, historical.thresholds)
                    evidence = result.details["derived_pressure_ratio"]
                    self.assertEqual(evidence["exact_value"], str(Fraction(discharge) / Fraction("101.3")))
                    if ratio:
                        self.assertEqual(evidence["exact_value"], ratio)
                    self.assertIn("GB 28381—2026 第3章引用 GB/T 4975—2018 第4.9～4.11条",
                                  result.references["sources"])

    def test_turbo_blower_accepts_legacy_and_gauge_values_and_validates_absolute_inputs(self):
        category = "blower_mechanical"
        common = MEDIUM | {"inlet_flow": "500", "polytropic_efficiency": "84"}
        for pressures, expected, warning in (
            ({"blower_inlet_absolute_pressure": "100"}, "INSUFFICIENT_DATA", None),
            ({"blower_inlet_absolute_pressure": "100", "pressure_ratio": "1.3"}, "SUCCESS", "只填了一项"),
            ({"blower_discharge_absolute_pressure": "130", "discharge_pressure": "30"}, "SUCCESS", "只填了一项"),
            ({"discharge_pressure": "30"}, "SUCCESS", None),
            ({"blower_inlet_absolute_pressure": "0", "blower_discharge_absolute_pressure": "130"}, "INVALID_INPUT", None),
            ({"blower_inlet_absolute_pressure": "100", "blower_discharge_absolute_pressure": "-130"}, "INVALID_INPUT", None),
            ({"blower_inlet_absolute_pressure": "100", "blower_discharge_absolute_pressure": "130",
              "pressure_ratio": "1.30"}, "SUCCESS", None),
            ({"blower_inlet_absolute_pressure": "100", "blower_discharge_absolute_pressure": "130",
              "pressure_ratio": "1.2"}, "SUCCESS", "整机压比 1.2 与绝对全压力计算值有差异"),
        ):
            with self.subTest(pressures=pressures):
                result = self.evaluate(category, **common, **pressures)
                self.assertEqual(result.evaluation_status, expected)
                if warning:
                    self.assertIn(warning, result.explanation)
                else:
                    self.assertFalse(result.input_warnings)

    def test_turbo_blower_record_keeps_pressure_ratio_and_reports_precision_difference(self):
        with TemporaryDirectory() as directory:
            service = create_extended_analysis_service(paths=AppDataPaths(Path(directory) / "data"))
            result, record_id = service.analyze_and_record(request(
                "blower_mechanical", **MEDIUM, inlet_flow="500", polytropic_efficiency="84",
                blower_inlet_absolute_pressure="101.3", blower_discharge_absolute_pressure="131.690001",
                pressure_ratio="1.3",
            ))
            self.assertEqual(result.evaluation_status, "SUCCESS")
            snapshot = service.records.load_record(record_id)
            self.assertEqual(snapshot.input_snapshot["blower_discharge_absolute_pressure"], "131.690001")
            evidence = snapshot.result_snapshot["details"]["derived_pressure_ratio"]
            self.assertEqual(evidence["exact_value"], str(Fraction("131.690001") / Fraction("101.3")))
            self.assertEqual(evidence["reported_value"], "1.3")
            self.assertIn("整机压比 约", snapshot.result_snapshot["explanation"])
            self.assertIn("范围核对采用计算值", snapshot.result_snapshot["explanation"])

    def test_centrifugal_pressure_endpoints_keep_the_published_table_intervals(self):
        for pressure, speed, cells, thresholds in (
            ("0.95", "10", "表1!E21:G21", ("75", "70", "62")),
            ("0.949999", "10", "表2!E7:G7", ("81", "78", "69")),
            ("0.25", "70", "表2!E53:G53", ("86", "81", "72")),
        ):
            with self.subTest(pressure=pressure):
                result = self.evaluate("centrifugal_fan", **FAN, pressure_coefficient=pressure,
                                       specific_speed=speed, size_number="10", fan_efficiency="90")
                self.assertEqual(result.thresholds, thresholds)
                self.assertTrue(result.references["sources"][0].startswith(cells))
        below = self.evaluate("centrifugal_fan", **FAN, pressure_coefficient="0.249999",
                              specific_speed="70", size_number="10", fan_efficiency="90")
        self.assertEqual((below.grade, below.thresholds), (None, {}))

    def test_axial_hub_ratio_point_three_starts_the_next_table_band(self):
        for hub_ratio, cells, thresholds in (
            ("0.299999", "表3!E6:G6", ("74.00", "71.00", "60.00")),
            ("0.30", "表3!E9:G9", ("76.00", "73.00", "63.00")),
        ):
            with self.subTest(hub_ratio=hub_ratio):
                result = self.evaluate("axial_fan", **AXIAL, hub_ratio=hub_ratio, size_number="5",
                                       fan_efficiency="90")
                self.assertEqual(result.thresholds, thresholds)
                self.assertTrue(result.references["sources"][0].startswith(cells))

    def test_scope_endpoints_and_pending_branches(self):
        mechanical = MEDIUM | {"inlet_flow": "500", "polytropic_efficiency": "82.1"}
        for gauge, ratio, expected in (
            ("29.999", "1.3", "SUCCESS"),
            ("29.999", "1.2999", "OUT_OF_STANDARD_SCOPE"),
            ("29.999", "", "INSUFFICIENT_DATA"),
            ("200", "", "SUCCESS"),
            ("200.0001", "3.0001", "OUT_OF_STANDARD_SCOPE"),
        ):
            result = self.evaluate("blower_mechanical", **mechanical, discharge_pressure=gauge, pressure_ratio=ratio)
            self.assertEqual(result.evaluation_status, expected)
        exact = self.evaluate("blower_roots_negative", **MEDIUM, standard_flow="1", pressure_rise="14.7",
                              inlet_temperature="45", specific_energy="40.95")
        self.assertEqual(exact.ui_conclusion, "2级")
        outside = self.evaluate("blower_roots_negative", **MEDIUM, standard_flow="1", pressure_rise="14.7",
                                inlet_temperature="45.0001", specific_energy="40.95")
        self.assertEqual(outside.evaluation_status, "OUT_OF_STANDARD_SCOPE")
        gap = self.evaluate("blower_screw", **MEDIUM, standard_flow="2.25", pressure_rise="39.2", specific_energy="70")
        self.assertIn("EQP-STD-GB28381-005", gap.references["sources"])

        fan = FAN | {"pressure_coefficient": "0.4", "specific_speed": "65", "size_number": "2", "fan_efficiency": "63"}
        self.assertEqual(self.evaluate("centrifugal_fan", **fan).ui_conclusion, "3级")
        self.assertEqual(self.evaluate("centrifugal_fan", **(fan | {"size_number": "1.999999"})).evaluation_status,
                         "INSUFFICIENT_DATA")
        collision = self.evaluate("centrifugal_fan", **(fan | {
            "fan_use": "暖通空调离心通风", "double_suction": "是",
        }))
        self.assertEqual("无法判定", collision.ui_conclusion)
        self.assertIn("EQP-STD-GB19761-001", collision.references["sources"])
        known = AXIAL | {"hub_ratio": "0.55", "size_number": "10", "diffuser": "是", "fan_efficiency": "69"}
        self.assertEqual(self.evaluate("axial_fan", **known).ui_conclusion, "3级")
        designated = self.evaluate("axial_fan", **(known | {"hub_ratio": "0.35", "size_number": "6"}))
        self.assertEqual("3级", designated.ui_conclusion)
        self.assertIn("EQP-STD-GB19761-002", designated.references["sources"])
        adjusted = self.evaluate("axial_fan", **(AXIAL | {"variable_pitch": "是", "fan_efficiency": "89.5"}))
        self.assert_limits(adjusted, ("89.5", "87", "82"))
        self.assertEqual(adjusted.ui_conclusion, "1级")

    def test_terminal_classification_saved_and_invalid_input_rejected(self):
        with TemporaryDirectory() as directory:
            service = create_extended_analysis_service(paths=AppDataPaths(Path(directory) / "data"))
            cases = (
                ("axial_fan", AXIAL | {"diffuser": "是", "hub_ratio": "0.35", "size_number": "6", "fan_efficiency": "90"},
                 "SUCCESS", True),
                ("blower_screw", MEDIUM | {"standard_flow": "2.25", "pressure_rise": "39.2", "specific_energy": "70"},
                 "INSUFFICIENT_DATA", True),
                ("blower_mechanical", MEDIUM | {"inlet_flow": "500", "discharge_pressure": "30", "polytropic_efficiency": "82.1"},
                 "SUCCESS", True),
                ("blower_mechanical", MEDIUM | {"inlet_flow": "499.99", "discharge_pressure": "30", "polytropic_efficiency": "82.1"},
                 "OUT_OF_STANDARD_SCOPE", True),
                ("blower_mechanical", MEDIUM | {"inlet_flow": "-1", "discharge_pressure": "30", "polytropic_efficiency": "82.1"},
                 "INVALID_INPUT", False),
            )
            for category, facts, expected, saved in cases:
                with self.subTest(category=category, status=expected):
                    result, record_id = service.analyze_and_record(request(category, **facts))
                    self.assertEqual(result.evaluation_status, expected)
                    self.assertEqual(bool(record_id), saved)
                    if saved:
                        snapshot = service.records.load_record(record_id)
                        self.assertEqual(snapshot.evaluation_status, expected)
                        self.assertEqual(snapshot.rule_profile, category)
                        self.assertEqual(snapshot.reference_snapshot["numeric_profile_id"], result.references["numeric_profile_id"])
            self.assertEqual(len(service.records.list_records()), 4)


if __name__ == "__main__":
    unittest.main()
