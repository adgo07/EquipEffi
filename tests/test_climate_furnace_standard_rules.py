"""Clause and source-row expectations at the extended Application boundary."""

from datetime import date
import unittest

from equipeffi.application.services.extended_analysis import ExtendedRequest
from equipeffi.composition import create_extended_analysis_service


class ClimateAndFurnaceStandardRules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = create_extended_analysis_service(with_persistence=False)

    def evaluate(self, profile, **values):
        return self.application.evaluate(
            ExtendedRequest(dict(category_id=profile, **values), date(2026, 11, 25))
        )

    def test_unitary_special_scope_and_table_one(self):
        # §1 and Table 1 continuation, printed p. 2, source rows 7–13.
        cases = (
            ("机房风冷", "aeer", "4.00"),
            ("机房水冷", "aeer", "4.20"),
            ("机房乙二醇经济冷却", "aeer", "3.90"),
            ("机房风冷双冷源", "aeer", "3.60"),
            ("机房水冷双冷源", "aeer", "4.10"),
            ("通讯基站", "cop", "3.20"),
            ("恒温恒湿", "aeer", "4.00"),
        )
        for index, (category, metric, value) in enumerate(cases, 7):
            with self.subTest(category=category):
                result = self.evaluate("unitary_ac", category=category, **{metric: value})
                self.assertEqual(result.ui_conclusion, "1级")
                self.assertIn(f"GB 19576-2019 表1 第{index}源行", result.references["sources"])

    def test_unitary_ordinary_pressure_and_water_cooled_capacity(self):
        # Printed pp. 1–2. Source rows 5 and 6 are printed in upper/lower order.
        for capacity, pressure, expected in (
            ("14000", "0", "1级"), ("14000.001", "0", "3级"),
            ("6999.99", "0", "不在范围"), ("14000", "0.01", "不在范围"),
            ("14000", "", "无法评价"),
        ):
            with self.subTest(capacity=capacity, pressure=pressure):
                result = self.evaluate(
                    "unitary_ac", category="普通水冷", cooling_capacity_w=capacity,
                    static_pressure_pa=pressure, iplv="4.00",
                )
                self.assertEqual(result.ui_conclusion, expected)
        result = self.evaluate("unitary_ac", category="通讯基站", static_pressure_pa="1", cop="3.20")
        self.assertEqual(result.evaluation_status, "INSUFFICIENT_DATA")

    def test_duct_tables_one_and_two_boundaries_and_rounding(self):
        # §1, Tables 1–2 and the approved §5.1 / measured rounding interpretations.
        cases = (
            ("风管送风机组 / 水冷式", "14000", "iplv", "3.40", "3级", "表1 第9源行"),
            ("风管送风机组 / 水冷式", "14000.01", "iplv", "3.30", "3级", "表1 第10源行"),
            ("全新风机组 / 风冷式 / 小焓差", "4500", "eer", "2.995", "3级", "表2 第1源行"),
            ("全新风机组 / 风冷式 / 大焓差", "7100", "eer", "3.00", "1级", "表2 第6源行"),
            ("全新风机组 / 风冷式 / 大焓差", "7100.01", "eer", "2.80", "1级", "表2 第7源行"),
            ("全新风机组 / 水冷式（水环式） / 小焓差", "14000", "eer", "4.70", "1级", "表2 第9源行"),
            ("全新风机组 / 水冷式（水环式） / 大焓差", "14000", "eer", "4.40", "1级", "表2 第11源行"),
        )
        for category, capacity, metric, value, expected, source in cases:
            with self.subTest(category=category, capacity=capacity):
                result = self.evaluate(
                    "duct_ac", category=category, cooling_capacity_w=capacity,
                    static_pressure_pa="25", **{metric: value},
                )
                self.assertEqual(result.ui_conclusion, expected)
                self.assertIn(f"GB 37479-2019 {source}", result.references["sources"])

    def test_multi_split_tables_one_to_four(self):
        # §§4.2–4.5. A dash for EERmin over 14 kW is an exemption.
        for data, expected in (
            (dict(category="风冷单冷", cooling_capacity_w="14000", seer="5.50", eer_min="3.60"), "无法评价"),
            (dict(category="风冷单冷", cooling_capacity_w="14001", seer="5.10"), "1级"),
            (dict(category="风冷热泵", cooling_capacity_w="14000", apf="5.20", eer_min="2.79"), "3级"),
            (dict(category="风冷热泵", cooling_capacity_w="14000", apf="5.20", eer_min="2.795"), "无法评价"),
            (dict(category="水冷 / 地下水式", water_cooling_mode="单冷型", eer="5.00"), "无法评价"),
            (dict(category="水冷 / 地下水式", water_cooling_mode="热泵型", eer="5.00"), "1级"),
            (dict(category="低环境温度空气源", heating_capacity_w="18000", hspf="3.4",
                  cop_minus12="2.20", cop_minus20="1.79"), "低于能效限定值"),
            (dict(category="低环境温度空气源", heating_capacity_w="18001", hspf="3.4",
                  cop_minus12="2.20", cop_minus20="1.79"), "1级"),
        ):
            with self.subTest(data=data):
                self.assertEqual(self.evaluate("multi_split_ac", **data).ui_conclusion, expected)

    def test_water_heater_low_temperature_table_one_routes(self):
        # §§4.1–4.2, Table 1 rows 3, 7–9. At exactly 10 kW use the upper group.
        for capacity, method, pump, cop, expected, row in (
            ("9.99", "一次加热", "", "3.80", "1级", 3),
            ("10", "一次加热", "", "3.80", "2级", 7),
            ("10", "循环加热", "不提供水泵", "3.60", "3级", 8),
            ("10", "循环加热", "提供水泵", "3.595", "2级", 9),
        ):
            with self.subTest(row=row):
                result = self.evaluate(
                    "heat_pump_water_heater", heat_source="空气源", unit_type="低温型",
                    heating_capacity_kw=capacity, heating_method=method, with_pump=pump, cop=cop,
                )
                self.assertEqual(result.ui_conclusion, expected)
                self.assertIn(f"GB 29541-2013 表1 第{row}源行", result.references["sources"])
        result = self.evaluate(
            "heat_pump_water_heater", heat_source="空气源", unit_type="低温型",
            heating_capacity_kw="10", heating_method="循环加热", cop="4",
        )
        self.assertEqual(result.evaluation_status, "INSUFFICIENT_DATA")

    def test_chiller_tables_one_to_eight(self):
        # §§4.2, 5.3 and Tables 1–8. Keep multi-metric cases pending issue 002.
        for table, category, data, expected in (
            (1, "舒适型/水冷式（表1季节或部分负荷通道）", dict(cooling_capacity_kw="300"), "无法评价"),
            (2, "舒适型/水冷式（表2满负荷通道）", dict(cooling_capacity_kw="300"), "无法评价"),
            (3, "低环境温度空气源 / 地板采暖型", dict(heating_capacity_kw="35"), "无法评价"),
            (4, "冷热水型/单热型/地埋管式",
             dict(heating_capacity_kw="260", labelled_metric="4.70", measured_metric="4.70"), "1级"),
            (5, "饱和蒸汽压力0.4 MPa", {}, "无法评价"),
            (6, "水源高温热泵 / H1b", dict(labelled_metric="4.50", measured_metric="4.19"), "3级"),
            (7, "间接蒸发冷却复合式 / 外冷式",
             dict(cooling_capacity_kw="100", labelled_metric="16.0", measured_metric="15.99"), "无法评价"),
            (8, "一体式冷水（热泵）机组 / 冷却塔式", dict(cooling_capacity_kw="100"), "无法评价"),
        ):
            with self.subTest(table=table):
                result = self.evaluate("heat_pump_chiller", category=category, **data)
                self.assertEqual(result.ui_conclusion, expected)
                self.assertTrue(any(f"表{table} " in reference for reference in result.references["sources"]))

    def test_chiller_table_six_design_condition_exclusion(self):
        # Printed p. 5, Table 6 footnote. Design condition can exclude a classified unit.
        for category, labelled in (("水源高温热泵 / H1a", "4.00"), ("循环供水式热泵高温热水机组", "4.10")):
            for condition, expected in (
                ("在规定名义工况范围内", "SUCCESS"),
                ("超出规定名义工况范围", "OUT_OF_STANDARD_SCOPE"),
                ("不确定", "INSUFFICIENT_DATA"),
            ):
                with self.subTest(category=category, condition=condition):
                    result = self.evaluate(
                        "heat_pump_chiller", category=category, design_condition=condition,
                        labelled_metric=labelled, measured_metric=labelled,
                    )
                    self.assertEqual(result.evaluation_status, expected)
                    self.assertIn("GB 19577-2024 表6注", result.references["sources"])

        no_h_code = self.evaluate(
            "heat_pump_chiller", category="循环供水式热泵高温热水机组",
            labelled_metric="4.10", measured_metric="4.10",
        )
        self.assertEqual(no_h_code.evaluation_status, "INSUFFICIENT_DATA")

    def test_furnace_tables_eight_to_eleven_distinct_outcomes(self):
        # Chapter 7.1.2–7.4, printed pp. 8–11. These are separate equipment indicators.
        electric = self.evaluate(
            "furnace_comparable_electric", furnace="传送式连续炉", equivalent_mass="1", electricity="330",
        )
        self.assertEqual(electric.ui_conclusion, "一等")
        fuel = self.evaluate(
            "furnace_comparable_fuel", furnace="罩式炉", equivalent_mass="10",
            fuel="发生炉煤气", fuel_volume="100", fuel_heat="5500",
        )
        self.assertEqual(fuel.evaluation_status, "INSUFFICIENT_DATA")
        self.assertIn("EQP-STD-GBT36561-002", fuel.explanation)
        surface = self.evaluate(
            "furnace_surface_rise", furnace="间歇式电阻炉", rated_temperature="950",
            shell_rise="40", door_rise="65",
        )
        self.assertEqual(surface.ui_conclusion, "炉壳温升：一等；炉门或炉盖温升：三等")
        for time, expected in (("2", "符合"), ("2.000001", "不符合")):
            heatup = self.evaluate(
                "furnace_heatup_time", furnace="底装料立式多用炉", large_volume="否", heatup_time=time,
            )
            self.assertEqual(heatup.ui_conclusion, expected)

    def test_furnace_table_twelve_accepts_reported_percent(self):
        # §7.5, Table 12, printed p. 11. Reported percentage R is the compared indicator.
        base = dict(furnace="箱式炉", rated_power="60", rated_temperature="950", special_furnace="否")
        for reported, expected in (("20", "一等"), ("20.000001", "二等"), ("26", "三等"), ("26.01", "超出三等限值")):
            with self.subTest(reported=reported):
                result = self.evaluate("furnace_idle_loss", **base, idle_loss_ratio_percent=reported)
                self.assertEqual(result.ui_conclusion, expected)
        self.assertEqual(self.evaluate("furnace_idle_loss", **base, idle_power="12").ui_conclusion, "一等")
        self.assertEqual(
            self.evaluate("furnace_idle_loss", **base, idle_loss_ratio_percent="20", idle_power="12").ui_conclusion, "一等",
        )
        invalid_unit = self.evaluate("furnace_idle_loss", **base, idle_loss_ratio_percent="20%")
        self.assertEqual(invalid_unit.evaluation_status, "INVALID_INPUT")
        mismatch = self.evaluate("furnace_idle_loss", **base, idle_loss_ratio_percent="20", idle_power="13")
        self.assertEqual(mismatch.evaluation_status, "INVALID_INPUT")
        self.assertEqual(self.evaluate("furnace_idle_loss", **base).evaluation_status, "INSUFFICIENT_DATA")

    def test_furnace_table_twelve_continued_power_and_pending_temperature(self):
        # Printed p. 12. The vacuum furnace row includes exactly 40 kW, and note 1 is pending.
        base = dict(furnace="真空电阻炉", special_furnace="否", idle_power="9.2")
        for power, temperature, expected in (
            ("39.999", "950", "OUT_OF_STANDARD_SCOPE"),
            ("40", "950", "SUCCESS"),
            ("40", "799.9", "INSUFFICIENT_DATA"),
            ("40", "1050.1", "INSUFFICIENT_DATA"),
        ):
            with self.subTest(power=power, temperature=temperature):
                result = self.evaluate("furnace_idle_loss", **base, rated_power=power, rated_temperature=temperature)
                self.assertEqual(result.evaluation_status, expected)
        self.assertEqual(self.evaluate("furnace_idle_loss", **base, rated_power="40", rated_temperature="950").grade, "一等")
