"""独立复核 JB/T 11916 与 GB/T 24674 规定机组效率。"""

from fractions import Fraction
import unittest

from equipeffi.domain.devices.extended.air_water import PROFILES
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


class ProductPointApplicationTests(unittest.TestCase):
    def test_declared_product_point_path_drives_main_standard_and_preserves_the_source(self):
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
        for profile, inputs, filename, threshold, off_point in cases:
            with self.subTest(profile=profile):
                spec = PROFILES[profile]
                visible = spec["visible_fields"]
                self.assertIn("specified_unit_efficiency", visible({}))
                self.assertNotIn("pump_motor_synchronous_speed", visible({}))
                self.assertNotIn("specified_unit_efficiency", visible(inputs))
                self.assertIn("pump_motor_synchronous_speed", visible(inputs))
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


if __name__ == "__main__":
    unittest.main()
