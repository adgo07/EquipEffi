"""GB/T 25409—2025 §4.2–4.3 exact source-point expectations."""

from fractions import Fraction
import unittest

from equipeffi.domain.devices.extended.small_pump_points import (
    lookup_small_pump_efficiency,
    small_pump_input_conflict,
)


class SmallPumpProductPoints(unittest.TestCase):
    def test_table_one_to_four_examples(self):
        # §4.2 examples, followed by table 1–4 printed source coordinates.
        samples = (
            ("QDX1.5-32-0.75", "QDX和QD", 1, "7.8", "16", "10"),
            ("QX15-7-0.55", "QX和Q", 1, "49.2", "14", "9"),
            ("QY100-9-4H", "QY", 2, "56.4", "8", "12"),
            ("QXN500-7.5-15H", "其他", 2, "67.3", "18", "12"),
            ("QY250-5-5.5Z", "QY", 3, "57.7", "11", "13"),
            ("Q250-5-5.5Z", "QX和Q", 3, "61.6", "11", "13"),
            ("QS25-42/3-5.5", "QS", 4, "50.0", "53", "15"),
            ("QXN20-90/5-9.2", "其他", 4, "50.4", "84", "16"),
        )
        # §4.2 examples with apparent non-tabular Q/H/stages are valid model
        # formats, but only the exact points in the source tables can be used.
        for model, variant, table, efficiency, row, page in samples:
            with self.subTest(model=model):
                point = lookup_small_pump_efficiency(
                    dict(pump_model=model, pump_variant=variant, thrust_disc_sliding_bearing="否")
                )
                self.assertIsNotNone(point)
                self.assertEqual((point.table, point.efficiency), (table, Fraction(efficiency)))
                self.assertEqual(point.corrected_efficiency, Fraction(efficiency))
                self.assertIn(f"表{table} 序{row} PDF{page}", " ".join(point.references))

    def test_table_four_merged_flow_does_not_join_different_stages(self):
        for stages, source, value in (("4", "66", "49.6"), ("5", "67", "51.6")):
            with self.subTest(stages=stages):
                point = lookup_small_pump_efficiency(
                    dict(pump_model=f"Q15-95/{stages}-7.5", pump_variant="QX和Q")
                )
                self.assertEqual(point.efficiency, Fraction(value))
                self.assertIn(f"表4 序{source} PDF16", " ".join(point.references))
                self.assertIsNone(point.corrected_efficiency)

    def test_last_rows_special_precision_and_star_are_preserved(self):
        samples = (
            ("QS40-21-4", "QS", 1, "51.01", "51", "11"),
            ("QXN800-7-22H", "其他", 2, "69.2", "23", "12"),
            ("Q1000-5-22Z", "QX和Q", 3, "68.2", "33", "13"),
            ("Q80-26/2-9.2", "QX和Q", 4, "62.78", "90", "16"),
            ("Q40-110/4-22", "QX和Q", 4, "60.8", "125", "17"),
            ("Q40-115/3-22", "QX和Q", 4, "58.2", "126", "17"),
            ("QXN40-115/4-22", "其他", 4, "55.5", "127", "18"),
            ("Q60-90/3-22", "QX和Q", 4, "63.7", "128", "18"),
            ("QY65-84/4-22", "QY", 4, "57.0", "129", "18"),
            ("QS100-52/2-22", "QS", 4, "58.2", "130", "18"),
        )
        for model, variant, table, value, number, page in samples:
            with self.subTest(model=model):
                point = lookup_small_pump_efficiency(dict(pump_model=model, pump_variant=variant))
                self.assertEqual(point.efficiency, Fraction(value))
                self.assertIn(f"表{table} 序{number} PDF{page}", " ".join(point.references))
        point = lookup_small_pump_efficiency(dict(pump_model="Q1000-5-22Z", pump_variant="QX和Q"))
        self.assertEqual(point.motor_poles, 4)
        multi = lookup_small_pump_efficiency(dict(pump_model="QS100-52/2-22", pump_variant="QS"))
        self.assertEqual(multi.motor_poles, 2)

    def test_missing_and_mismatched_product_facts_never_select_neighbour(self):
        cases = (
            dict(pump_model="QY1.5-12-0.25", pump_variant="QY"),
            dict(pump_model="QXR15-7-0.55", pump_variant="QXR"),
            dict(pump_model="QXN20-90/3-9.2", pump_variant="其他"),
            dict(pump_model="QX15.01-7-0.55", pump_variant="QX和Q"),
            dict(pump_model="QX15-7-0.55", pump_variant="QY"),
            dict(pump_model="QX15-7-0.55", pump_variant="QX和Q", rated_power="0.75"),
            dict(pump_model="QX15-7-0.55", pump_variant="QX和Q", specified_head="7.00001"),
            dict(pump_variant="QX和Q", rated_power="0.55", specified_head="7", specified_flow="15"),
            dict(pump_variant="QY", rated_power="5.5", specified_head="5"),
            dict(pump_variant="QY", rated_power="5.5", specified_head="5", specified_flow="250"),
        )
        for inputs in cases:
            with self.subTest(inputs=inputs):
                self.assertIsNone(lookup_small_pump_efficiency(inputs))

    def test_confirmed_point_without_code_and_thrust_disc_adjustment(self):
        # Table 1 row 51. No other table matches QS at the three rated coordinates.
        inputs = dict(pump_variant="QS", rated_power="4.0", specified_flow="40", specified_head="21")
        confirmed = lookup_small_pump_efficiency(inputs | {"thrust_disc_sliding_bearing": "是"})
        self.assertEqual(confirmed.efficiency, Fraction("51.01"))
        self.assertEqual(confirmed.corrected_efficiency, Fraction("49.01"))
        self.assertEqual(confirmed.pack_sha256, "b5ef3fb4e1309cfbe6a7c77f6de60bfdc16603bffc0a996aa000f7b4e1adebf6")
        self.assertIn("4.3.4", " ".join(confirmed.references))
        absent = lookup_small_pump_efficiency(inputs)
        self.assertEqual(absent.efficiency, Fraction("51.01"))
        self.assertIsNone(absent.corrected_efficiency)


    def test_conflict_distinguishes_explicit_mismatch_from_no_table_match(self):
        baseline = dict(pump_model="QX15-7-0.55", pump_variant="QX和Q")
        self.assertIsNone(small_pump_input_conflict(baseline | {"specified_flow": "15.0"}))
        self.assertIn("额定功率", small_pump_input_conflict(baseline | {"rated_power": "0.75"}))
        self.assertIn("规定流量", small_pump_input_conflict(baseline | {"specified_flow": "15.01"}))
        self.assertIn("规定扬程", small_pump_input_conflict(baseline | {"specified_head": "7.01"}))
        self.assertIn("型式", small_pump_input_conflict(baseline | {"pump_variant": "QXR"}))
        self.assertIsNone(small_pump_input_conflict(baseline | {"pump_model": "现场型号-无完整标记"}))
