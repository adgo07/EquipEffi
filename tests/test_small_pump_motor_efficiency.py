"""GB/T 25409—2025 §5.2.2, §5.3.1, Tables 5 and 6 source cases."""

from fractions import Fraction
import unittest

from equipeffi.domain.devices.extended.small_pump_points import lookup_small_pump_motor_efficiency


class SmallPumpMotorGuarantees(unittest.TestCase):
    def verify_selected(self, power, branch, expected, table):
        point = lookup_small_pump_motor_efficiency(dict(rated_power=power, small_pump_motor_basis=branch))
        self.assertIsNotNone(point)
        self.assertEqual((point.table, point.efficiency), (table, Fraction(expected)))
        self.assertIn(f"表{table}", " ".join(point.references))

    def test_explicit_motor_table_columns_and_exact_power(self):
        for power, branch, expected, table in (
            ("0.55", "三相异步／充油式／2极", "58.0", 5),
            ("0.55", "三相异步／充水式／2极", "56.0", 5),
            ("0.55", "三相异步／干式／2极", "75.5", 5),
            ("0.55", "三相异步／干式／4极", "73.5", 5),
            ("0.25", "单相电容运转异步／干式／2极", "65.0", 6),
            ("0.25", "单相电容运转异步／干式／4极", "60.5", 6),
            ("22", "三相异步／干式／4极", "91.6", 5),
            ("2.2", "单相电容运转异步／干式／2极", "78.5", 6),
        ):
            with self.subTest(branch=branch, power=power):
                self.verify_selected(power, branch, expected, table)

    def test_type_code_and_confirmed_guarantee_point_supply_motor_dimensions(self):
        for model, variant, selection, expected, table in (
            ("QX15-7-0.55", "QX和Q", "三相异步（按型号和表点）", "75.5", 5),
            ("Q1000-5-22Z", "QX和Q", "三相异步（按型号和表点）", "91.6", 5),
            ("QXN40-115/4-22", "其他", "三相异步（按型号和表点）", "91.3", 5),
            ("QDX1.5-12-0.25", "QDX和QD", "单相电容运转异步（按型号和表点）", "65.0", 6),
        ):
            with self.subTest(model=model):
                result = lookup_small_pump_motor_efficiency(
                    dict(pump_model=model, pump_variant=variant, small_pump_motor_basis=selection)
                )
                self.assertEqual((result.table, result.efficiency), (table, Fraction(expected)))

    def test_absent_motor_basis_off_axis_dash_and_explicit_conflict(self):
        qx = dict(pump_model="QX15-7-0.55", pump_variant="QX和Q")
        qdx = dict(pump_model="QDX1.5-12-0.25", pump_variant="QDX和QD")
        for flags in (
            qx,
            qx | {"small_pump_motor_basis": "三相异步／干式／4极"},
            qdx | {"small_pump_motor_basis": "三相异步（按型号和表点）"},
            dict(rated_power="0.6", small_pump_motor_basis="三相异步／干式／2极"),
            dict(rated_power="1.8", small_pump_motor_basis="单相电容运转异步／干式／4极"),
            dict(rated_power="0.55", small_pump_motor_basis="单相电容起动异步"),
        ):
            with self.subTest(flags=flags):
                self.assertIsNone(lookup_small_pump_motor_efficiency(flags))

class SmallPumpMotorApplication(unittest.TestCase):
    def test_third_grade_from_verified_motor_guarantee_and_manual_cross_check(self):
        from datetime import date

        from equipeffi.application.services.extended_analysis import ExtendedRequest
        from equipeffi.composition import create_extended_analysis_service

        application = create_extended_analysis_service(with_persistence=False)
        values = {
            "category_id": "submersible_small", "pump_variant": "QX和Q", "rated_power": "0.55",
            "pump_model": "QX15-7-0.55", "basis_standard_version": "GB/T 25409-2025",
            "thrust_disc_sliding_bearing": "否", "hydraulic_acceptance_grade23": "2B",
            "pump_unit_efficiency": "46", "small_pump_motor_basis": "三相异步（按型号和表点）",
        }

        def evaluate(overrides):
            return application.evaluate(ExtendedRequest(values | overrides, date(2026, 11, 25)))

        correct = evaluate({})
        # Table 1 row 14 base 49.2%; Table 5 dry 2-pole 75.5%. §5.2.2 gives
        # an exact third-grade limit of about 45.78244082%, with 2B acceptance.
        self.assertEqual(correct.ui_conclusion, "3级")
        self.assertIn("表5 PDF19", " ".join(correct.references["sources"]))
        self.assertEqual(evaluate({"pump_unit_efficiency": "45.78"}).ui_conclusion, "未达3级")
        self.assertEqual(evaluate({"rated_motor_efficiency": "75.5"}).ui_conclusion, "3级")
        conflict = evaluate({"rated_motor_efficiency": "76"})
        self.assertEqual(conflict.evaluation_status, "INSUFFICIENT_DATA")
        self.assertIn("报告中的电动机效率保证值与表列保证值不一致", conflict.explanation)
        self.assertEqual(evaluate({"small_pump_motor_basis": ""}).evaluation_status, "INSUFFICIENT_DATA")
