from decimal import Decimal, ROUND_DOWN, localcontext
import unittest

from equipeffi.domain.devices.extended.climate import PROFILES, TABLES


class ClimateCandidateTests(unittest.TestCase):
    def evaluate(self, profile, **values):
        return PROFILES[profile]["evaluate"](values)

    def test_unitary_capacity_and_special_metrics(self):
        base = dict(category="普通风冷单冷", static_pressure_pa="0", seer="4.49")
        for capacity, expected in (
            ("6999.999", "不在范围"), ("7000", "2级"), ("14000", "2级"), ("14000.001", "1级"),
        ):
            with self.subTest(capacity=capacity):
                self.assertEqual(
                    self.evaluate("unitary_ac", **base, cooling_capacity_w=capacity)["conclusion"],
                    expected,
                )
        result = self.evaluate("unitary_ac", category="恒温恒湿", static_pressure_pa="0", cop="4")
        self.assertEqual("INSUFFICIENT_DATA", result["status"])
        self.assertEqual("1级", self.evaluate(
            "unitary_ac", category="恒温恒湿", static_pressure_pa="0", aeer="4.00",
        )["conclusion"])

    def test_duct_fresh_air_limit_and_explicit_rounding(self):
        base = dict(category="全新风机组 / 风冷式 / 小焓差", cooling_capacity_w="4500")
        for actual, grade in (("2.9949", "低于能效限定值"), ("2.995", "3级"), ("3.399", "1级")):
            with self.subTest(actual=actual), localcontext() as context:
                context.prec = 1
                context.rounding = ROUND_DOWN
                result = self.evaluate("duct_ac", **base, static_pressure_pa="1", eer=actual)
                self.assertEqual(grade, result["conclusion"])
                self.assertIn("EQP-STD-GB37479-001", result["references"]["sources"])
        self.assertEqual(
            "OUT_OF_STANDARD_SCOPE",
            self.evaluate("duct_ac", **base, static_pressure_pa="0", eer="10")["status"],
        )

    def test_water_heater_static_and_circulation_boundaries(self):
        base = dict(heat_source="空气源", heating_method="静态加热")
        for rated in ("9.999", "10", "10.001"):
            with self.subTest(rated=rated):
                result = self.evaluate(
                    "heat_pump_water_heater", **base, unit_type="普通型",
                    heating_capacity_kw=rated, cop="3.995",
                )
                self.assertEqual("2级", result["conclusion"])
                self.assertIn("达到节能评价值", result["reason"])
                result = self.evaluate(
                    "heat_pump_water_heater", **base, unit_type="低温型",
                    heating_capacity_kw=rated, cop="5",
                )
                self.assertEqual("OUT_OF_STANDARD_SCOPE", result["status"])

        for rated, pump, expectation in (
            ("9.999", "", "5级"), ("10", "提供水泵", "4级"), ("10", "不提供水泵", "5级"),
        ):
            with self.subTest(rated=rated, pump=pump):
                result = self.evaluate(
                    "heat_pump_water_heater", heat_source="空气源", unit_type="普通型",
                    heating_method="循环加热", heating_capacity_kw=rated, with_pump=pump, cop="3.8",
                )
                self.assertEqual(expectation, result["conclusion"])

    def test_multi_split_requires_only_applicable_report_metrics(self):
        result = self.evaluate("multi_split_ac", category="风冷单冷", cooling_capacity_w="14000",
                               seer="5.50", eer_min="3.60")
        self.assertEqual("1级", result["conclusion"])
        self.assertIn("EQP-STD-GB21454-001", result["references"]["sources"])
        result = self.evaluate("multi_split_ac", category="风冷单冷", cooling_capacity_w="14001",
                               seer="5.1")
        self.assertEqual("1级", result["conclusion"])

        base = dict(category="风冷热泵", cooling_capacity_w="14000", apf="5.20")
        for eer_min, expected in (("3.5", "1级"), ("2.79", "3级"), ("1.99", "低于能效限定值")):
            self.assertEqual(expected, self.evaluate("multi_split_ac", **base, eer_min=eer_min)["conclusion"])
        result = self.evaluate("multi_split_ac", **base, eer_min="2.795")
        self.assertIn("EQP-STD-GB21454-002", result["references"]["sources"])
        for capacity, expected in (("18000", "低于能效限定值"), ("18001", "1级")):
            result = self.evaluate(
                "multi_split_ac", category="低环境温度空气源", heating_capacity_w=capacity,
                hspf="3.4", cop_minus12="2.20", cop_minus20="1.79",
            )
            self.assertEqual(expected, result["conclusion"])
        for mode, expected in (("单冷型", "1级"), ("热泵型", "1级")):
            result = self.evaluate(
                "multi_split_ac", category="水冷 / 地下水式", water_cooling_mode=mode, eer="5.00",
            )
            self.assertEqual(expected, result["conclusion"])

    def test_chiller_corresponding_capacity_and_both_reported_values(self):
        for category in ("冷热水型/单热型/地埋管式", "冷热水型/单热型/地表水式"):
            base = dict(category=category, labelled_metric="4.70", measured_metric="4.70")
            self.assertEqual("1级", self.evaluate(
                "heat_pump_chiller", **base, heating_capacity_kw="260",
            )["conclusion"])
            self.assertEqual("2级", self.evaluate(
                "heat_pump_chiller", **base, heating_capacity_kw="260.001",
            )["conclusion"])
        result = self.evaluate(
            "heat_pump_chiller", category="水源高温热泵 / H1b",
            labelled_metric="4.50", measured_metric="4.19",
        )
        self.assertEqual("1级", result["conclusion"])
        result = self.evaluate(
            "heat_pump_chiller", category="间接蒸发冷却复合式 / 外冷式",
            cooling_capacity_kw="100", labelled_metric="15.99", measured_metric="16.0",
        )
        self.assertIn("EQP-STD-GB19577-004", result["references"]["sources"])

    def test_chiller_incomplete_metrics_keep_source_values(self):
        for category, capacity, issue in (
            ("舒适型/水冷式（表1季节或部分负荷通道）", {"cooling_capacity_kw": "300"}, "002"),
            ("舒适型/水冷式（表2满负荷通道）", {"cooling_capacity_kw": "300"}, "002"),
            ("低环境温度空气源 / 地板采暖型", {"heating_capacity_kw": "35"}, "002"),
            ("饱和蒸汽压力0.4 MPa", {}, "001"),
        ):
            with self.subTest(category=category):
                result = self.evaluate("heat_pump_chiller", category=category, **capacity)
                self.assertEqual("INSUFFICIENT_DATA", result["status"])
                self.assertIn(f"EQP-STD-GB19577-{issue}", result["references"]["sources"])
                self.assertTrue(result["thresholds"])
        self.assertEqual(
            {"表1": {"IPLV": ["6.00", "5.60", "5.20"], "COPc": [None, None, "4.20"]},
             "表2": {"COPc": ["5.30", "5.10", "4.20"], "IPLV": [None, None, "5.20"]}},
            self.evaluate(
                "heat_pump_chiller", category="舒适型/水冷式（表2满负荷通道）",
                cooling_capacity_kw="300",
            )["thresholds"],
        )
        self.assertEqual(
            "INSUFFICIENT_DATA",
            self.evaluate(
                "heat_pump_chiller", category="舒适型/风冷式（表2满负荷通道）", cooling_capacity_kw="50",
            )["status"],
        )

    def test_invalid_values_and_missing_values_are_distinct(self):
        base = dict(category="普通风冷单冷", static_pressure_pa="0", cooling_capacity_w="8000")
        for metric in ("NaN", "-1", "Infinity", "unknown"):
            self.assertEqual("INVALID_INPUT", self.evaluate("unitary_ac", **base, seer=metric)["status"])
        self.assertEqual("INSUFFICIENT_DATA", self.evaluate("unitary_ac", **base)["status"])
        self.assertEqual("低于能效限定值", self.evaluate("unitary_ac", **base, seer="2.89999")["conclusion"])

    def test_visible_fields_follow_the_same_lookup(self):
        multi_split = PROFILES["multi_split_ac"]["visible_fields"]
        self.assertEqual(["category"], multi_split({}))
        self.assertEqual(
            ["category", "cooling_capacity_w", "apf", "eer_min"],
            multi_split({"category": "风冷热泵", "cooling_capacity_w": "14000"}),
        )
        self.assertEqual(
            ["category", "cooling_capacity_w", "apf"],
            multi_split({"category": "风冷热泵", "cooling_capacity_w": "14000.01"}),
        )
        self.assertEqual(
            ["category", "water_cooling_mode", "eer", "cooling_capacity_w", "cooling_input_w"],
            multi_split({"category": "水冷 / 地下水式", "water_cooling_mode": "热泵型"}),
        )
        self.assertEqual(
            ["category", "water_cooling_mode", "eer"],
            multi_split({"category": "水冷 / 地下水式", "water_cooling_mode": "单冷型", "eer": "5.00"}),
        )
        water_heater = PROFILES["heat_pump_water_heater"]["visible_fields"]
        values = {"heat_source": "空气源", "unit_type": "普通型", "heating_method": "循环加热"}
        self.assertIn("with_pump", water_heater({**values, "heating_capacity_kw": "10"}))
        self.assertNotIn("with_pump", water_heater({**values, "heating_capacity_kw": "9.9"}))
        chiller = PROFILES["heat_pump_chiller"]["visible_fields"]
        self.assertEqual(
            ["category", "design_condition", "labelled_metric", "heating_capacity_kw", "heating_input_kw"],
            chiller({"category": "水源高温热泵 / H1a"}),
        )
        self.assertEqual(
            ["category", "heating_capacity_kw", "labelled_metric",
             "labelled_secondary_metric", "low_temperature_capacity_kw", "low_temperature_input_kw",
             "labelled_tertiary_metric", "heating_input_kw"],
            chiller({"category": "低环境温度空气源 / 地板采暖型", "heating_capacity_kw": "35"}),
        )

    def test_pack_covers_all_mapped_source_rows(self):
        expected = {
            "unitary_ac": (13, 13), "duct_ac": (22, 22), "multi_split_ac": (16, 16),
            "heat_pump_water_heater": (9, 9), "heat_pump_chiller": (69, 78),
        }
        for profile, categories in TABLES.items():
            rows = [row for category_rows in categories.values() for row in category_rows]
            self.assertEqual(expected[profile], (len({(r["table"], r["row"]) for r in rows}), len(rows)))
            for category_rows in categories.values():
                for row in category_rows:
                    for grades in row["metrics"].values():
                        self.assertTrue(all(
                            value is None or (isinstance(value, str) and Decimal(value).is_finite())
                            for value in grades
                        ))


if __name__ == "__main__":
    unittest.main()
