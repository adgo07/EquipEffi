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
