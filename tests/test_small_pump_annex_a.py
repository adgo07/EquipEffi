"""GB/T 25409—2025 §4.3.3 and Annex A through the single-device service."""
from datetime import date
from fractions import Fraction
import unittest

from equipeffi.application.services.extended_analysis import ExtendedRequest
from equipeffi.composition import create_extended_analysis_service


ANNEX_EXAMPLE = {
    "category_id": "submersible_small",
    "pump_variant": "QS",
    "pump_model": "QS25-24/2-3",
    "rated_power": "3",
    "pump_unit_efficiency": "48.4993",
    "small_pump_motor_basis": "三相异步／充水式／2极",
    "pump_large_specific_speed": "136.8",
    "thrust_disc_sliding_bearing": "否",
    "hydraulic_acceptance_grade1": "1B",
    "hydraulic_acceptance_grade23": "2B",
}


class SmallPumpAnnexAApplicationTests(unittest.TestCase):
    def setUp(self):
        self.service = create_extended_analysis_service(with_persistence=False)

    def evaluate(self, **updates):
        return self.service.evaluate(ExtendedRequest(ANNEX_EXAMPLE | updates, date(2026, 11, 25)))

    def test_original_example_remains_exact_through_grade_comparison(self):
        # A.2.2, A.1 row Q25 multistage, A.3 zero band, table 5 water/2-pole.
        # 67.7 × 70.9 / 100 − 1.5 = 46.4993; 46.5 is the example's display.
        for metric, grade in (("48.499299", "2级"), ("48.4993", "1级")):
            with self.subTest(metric=metric):
                result = self.evaluate(pump_unit_efficiency=metric)
                self.assertEqual(grade, result.grade)
                self.assertEqual(("48.50", "47.50"), result.thresholds[:2])
                self.assertEqual(Fraction("48.4993"), Fraction(result.references["exact_thresholds"][0]))
                references = result.references
                for label in ("表A.1", "表A.3", "表5", "式(A.2)"):
                    self.assertIn(label, str(references["sources"]))
                self.assertIn("gbt25409_2025_small_pump_annex_a.json", references["source_sha256"])
                self.assertIn("gbt25409_2025_small_pump_points.json", references["source_sha256"])

    def test_zero_band_boundary_and_discrete_point(self):
        for ns in ("120", "210", "220"):
            with self.subTest(ns=ns):
                result = self.evaluate(pump_large_specific_speed=ns)
                expected = "48.2866" if ns == "220" else "48.4993"
                self.assertEqual(Fraction(expected), Fraction(result.references["exact_thresholds"][0]))
        result = self.evaluate(pump_large_specific_speed="210.00001")
        self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
        self.assertIn("比转", result.explanation)

    def test_confirmed_bearing_correction_is_applied_after_equation(self):
        result = self.evaluate(thrust_disc_sliding_bearing="是")
        self.assertEqual(Fraction("46.4993"), Fraction(result.references["exact_thresholds"][0]))
        self.assertIn("4.3.4", str(result.references["sources"]))
        for updates in ({"thrust_disc_sliding_bearing": ""}, {"small_pump_motor_basis": "三相异步（按型号和表点）"}):
            with self.subTest(updates=updates):
                result = self.evaluate(**updates)
                self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
        result = self.evaluate(small_pump_motor_basis="三相异步／干式／2极")
        self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
        self.assertIn("不一致", result.explanation)

    def test_explicit_point_wins_and_basic_table_dash_is_preserved(self):
        table_point = self.evaluate(
            pump_variant="其他", rated_power="15", pump_model="QXN500-7.5-15H",
            small_pump_motor_basis="三相异步／干式／4极", pump_large_specific_speed="435.2",
            pump_unit_efficiency="69", small_pump_semi_open_impeller="是",
        )
        self.assertIn("表2 序18", str(table_point.references["sources"]))
        self.assertNotIn("gbt25409_2025_small_pump_annex_a.json", table_point.references["source_sha256"])
        table_dash = self.evaluate(
            pump_variant="QX和Q", rated_power="0.25", pump_model="QX1.5-12-0.25",
            small_pump_motor_basis="三相异步／干式／2极", pump_large_specific_speed="40",
        )
        self.assertEqual("INSUFFICIENT_DATA", table_dash.evaluation_status)
        self.assertNotIn("gbt25409_2025_small_pump_annex_a.json", table_dash.references["source_sha256"])

    def test_mixed_impeller_and_internal_mount_corrections(self):
        # Off-table head, with the same exact A.1 flow, zero band and motor row as A.2.3.
        inputs = dict(pump_variant="其他", rated_power="15", pump_model="QXN500-7.6-15H",
                      small_pump_motor_basis="三相异步／干式／4极", pump_large_specific_speed="431",
                      pump_unit_efficiency="72")
        for bearing, half_open, expected in (
            ("否", "是", "70.8322"), ("否", "否", "72.8322"), ("是", "是", "68.8322"),
        ):
            with self.subTest(bearing=bearing, half_open=half_open):
                result = self.evaluate(**inputs, thrust_disc_sliding_bearing=bearing,
                                       small_pump_semi_open_impeller=half_open)
                self.assertEqual(Fraction(expected), Fraction(result.references["exact_thresholds"][0]))
        result = self.evaluate(**inputs)
        self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
        self.assertIn("半开式", result.explanation)

    def test_axial_upper_dry_correction_and_graph_only_gap(self):
        inputs = dict(pump_variant="QX和Q", rated_power="5.5", pump_model="Q250-5.5-5.5Z",
                      small_pump_motor_basis="三相异步／干式／2极", pump_unit_efficiency="70")
        result = self.evaluate(**inputs, pump_large_specific_speed="800")
        # 76.6 × 87/100 − 2 − 3 + 3.5 = 65.142.
        self.assertEqual(Fraction("65.142"), Fraction(result.references["exact_thresholds"][0]))
        result = self.evaluate(**inputs, pump_large_specific_speed="834")
        self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
        self.assertIn("比转", result.explanation)

    def test_report_basis_remains_available_for_graph_only_models(self):
        result = self.evaluate(pump_large_specific_speed="210.00001", specified_unit_efficiency="46.5")
        self.assertEqual(Fraction("48.5"), Fraction(result.references["exact_thresholds"][0]))
        self.assertIn("用户资料的规定机组效率", str(result.references["sources"]))
