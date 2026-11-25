"""GB 19577 §4.2 automatic comparison through the product entry point."""

from datetime import date
import unittest

from equipeffi.application.services.extended_analysis import ExtendedRequest
from equipeffi.composition import create_extended_analysis_service


WATER = "舒适型/水冷式"
AIR = "舒适型/风冷式"
OLD_WATER_FULL_LOAD = "舒适型/水冷式（表2满负荷通道）"


class ChillerAutomaticChannelTests(unittest.TestCase):
    def setUp(self):
        self.service = create_extended_analysis_service(with_persistence=False)

    def evaluate(self, category=WATER, capacity="300", **values):
        return self.service.evaluate(ExtendedRequest({
            "category_id": "heat_pump_chiller", "category": category, "cooling_capacity_kw": capacity,
            **values,
        }, date(2026, 11, 25)))

    def evaluate_report(self, seasonal, full_load, **options):
        return self.evaluate(
            labelled_metric=seasonal, measured_metric=seasonal,
            labelled_copc=full_load, measured_copc=full_load, **options,
        )

    def test_either_channel_can_win_and_both_sources_are_retained(self):
        # Independent GB 19577 Table 1 row 1 and Table 2 row 1 at 300 kW.
        for seasonal, full_load, winner, expected in (
            ("6.00", "4.20", "表1", "1级"),
            ("5.20", "5.30", "表2", "1级"),
            ("5.60", "5.10", "表1、表2", "2级"),
            ("5.20", "4.20", "表1、表2", "3级"),
        ):
            with self.subTest(seasonal=seasonal, full_load=full_load):
                result = self.evaluate_report(seasonal, full_load)
                self.assertEqual(expected, result.ui_conclusion)
                self.assertIn(winner, result.explanation)
                self.assertEqual(
                    {"表1": {"IPLV": ["6.00", "5.60", "5.20"], "COPc": [None, None, "4.20"]},
                     "表2": {"COPc": ["5.30", "5.10", "4.20"], "IPLV": [None, None, "5.20"]}},
                    result.thresholds,
                )
                for table in ("表1", "表2"):
                    self.assertIn(f"GB 19577-2024 {table} 第1源行", result.references["sources"])

    def test_wind_capacity_controls_applicability_without_selecting_a_channel(self):
        lower = self.evaluate_report("3.50", "3.40", category=AIR, capacity="50")
        self.assertEqual("3级", lower.grade)
        self.assertIn("GB 19577-2024 表1 第5源行", lower.references["sources"])
        self.assertFalse(any("表2" in ref for ref in lower.references["sources"]))
        upper = self.evaluate_report("3.30", "3.40", category=AIR, capacity="50.001")
        self.assertEqual("1级", upper.grade)
        self.assertIn("GB 19577-2024 表2 第5源行", upper.references["sources"])

    def test_both_reported_values_are_required_for_each_metric(self):
        result = self.evaluate(
            labelled_metric="6.00", measured_metric="5.60", labelled_copc="5.30", measured_copc="5.10",
        )
        self.assertEqual("2级", result.grade)
        missing = self.evaluate(labelled_metric="6.00", measured_metric="6.00", labelled_copc="5.30")
        self.assertEqual("INSUFFICIENT_DATA", missing.evaluation_status)
        self.assertIn("实测COPc", missing.explanation)
        precise = self.evaluate_report("5.2001", "5.30")
        self.assertEqual("INSUFFICIENT_DATA", precise.evaluation_status)
        self.assertIn("EQP-STD-GB19577-004", precise.references["sources"])

    def test_legacy_full_load_input_is_not_reinterpreted_as_seasonal_value(self):
        result = self.evaluate(category=OLD_WATER_FULL_LOAD, labelled_metric="5.30", measured_metric="5.30")
        self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
        self.assertIn("IPLV", result.explanation)
        self.assertIn("GB 19577-2024 表2 第1源行", result.references["sources"])

    def test_product_form_has_no_channel_selector(self):
        spec = self.service.profiles["heat_pump_chiller"]
        categories = spec["fields"][0][-1]
        self.assertEqual(1, categories.count(WATER))
        self.assertEqual(1, categories.count(AIR))
        self.assertNotIn(OLD_WATER_FULL_LOAD, categories)
        fields = spec["visible_fields"]({"category": WATER, "cooling_capacity_kw": "300"})
        self.assertEqual({"category", "cooling_capacity_kw", "labelled_metric", "measured_metric",
                          "labelled_copc", "measured_copc"}, set(fields))
