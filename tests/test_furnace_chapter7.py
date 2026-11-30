"""Source boundaries and unresolved cases for GB/T 36561—2018 Chapter 7."""

from decimal import localcontext
from fractions import Fraction
import unittest

from equipeffi.domain.devices.extended.furnace import (
    PROFILES,
    SOURCE,
    EvaluationProblem,
    appendix_mass,
    formula_3_mass,
)


def evaluate(indicator, **values):
    return PROFILES[f"furnace_{indicator}"]["evaluate"](values)


class ChapterSevenTest(unittest.TestCase):
    def test_source_tables_preserve_rows_and_branches(self):
        self.assertEqual(sum(map(len, SOURCE["table_8"].values())), 26)
        self.assertEqual(len(SOURCE["table_9"]), 5)
        self.assertEqual(sum(map(len, SOURCE["table_10"].values())), 10)
        self.assertEqual(sum(len(rows) for group in SOURCE["table_11"].values() for rows in group.values()), 16)
        self.assertEqual(sum(map(len, SOURCE["table_12"].values())), 10)
        self.assertEqual(SOURCE["table_9"][2][1:5], [586, 9211, 1400, 2200])

    def test_table8_comparison_is_inclusive_and_context_independent(self):
        for consumption, grade in (
            ("329.9999999999999999999999999999999", "一等"),
            ("330", "一等"),
            ("330.0000000000000000000000000000001", "二等"),
            ("390", "二等"),
            ("390.0001", "三等"),
            ("470", "三等"),
            ("470.0001", "等外"),
        ):
            with self.subTest(consumption=consumption), localcontext() as context:
                context.prec = 3
                outcome = evaluate(
                    "comparable_electric", furnace="传送式连续炉", electricity=consumption, equivalent_mass="1"
                )
                self.assertEqual(outcome["conclusion"], grade)

    def test_table8_reported_comparable_consumption_by_heating_method(self):
        for metric, kind, reported, expected in (
            ("electric", "传送式连续炉", "330", "一等"),
            ("electric", "传送式连续炉", "390.00001", "三等"),
            ("electric", "辊底炉", "300", "无法判定"),
            ("fuel", "辊底炉", "60", "无法判定"),
            ("fuel", "辊底炉", "59.9999", "一等"),
        ):
            with self.subTest(metric=metric, kind=kind, reported=reported):
                result = evaluate("comparable_" + metric, furnace=kind, reported_consumption=reported)
                self.assertEqual(result["conclusion"], expected)
                self.assertIn("报告", result["reason"])
        facts = dict(furnace="传送式连续炉", reported_consumption="330", electricity="660", equivalent_mass="2")
        result = evaluate("comparable_electric", **facts)
        self.assertEqual(result["conclusion"], "一等")
        facts["equivalent_mass"] = "1"
        self.assertEqual(evaluate("comparable_electric", **facts)["status"], "INVALID_INPUT")
        facts.pop("equivalent_mass")
        self.assertEqual(evaluate("comparable_electric", **facts)["conclusion"], "一等")
        self.assertEqual(evaluate("comparable_electric", furnace="箱式炉", reported_consumption="330")["status"],
                         "INSUFFICIENT_DATA")
        self.assertEqual(evaluate("comparable_fuel", furnace="辊底炉", reported_consumption="-1")["status"],
                         "INVALID_INPUT")

    def test_table8_strict_original_boundaries(self):
        for consumption, conclusion in (("299.9999", "一等"), ("300", "无法判定"), ("300.0001", "二等")):
            with self.subTest(consumption=consumption):
                outcome = evaluate("comparable_electric", furnace="辊底炉", electricity=consumption, equivalent_mass="1")
                self.assertEqual(outcome["conclusion"], conclusion)
                self.assertEqual(outcome["thresholds"]["一等"], "<300 kW·h/t")
                self.assertEqual("D18" in outcome["decision_ids"], consumption == "300")
        arguments = dict(furnace="台车炉", electricity="390", equivalent_mass="1")
        boundary = evaluate("comparable_electric", **arguments, rated_power="65")
        self.assertEqual(boundary["decision_outcome"], "UNDETERMINED")
        self.assertEqual(boundary["decision_ids"], ["D18"])
        self.assertEqual(evaluate("comparable_electric", **arguments, rated_power="65.0001")["conclusion"], "一等")

    def test_table8_power_and_temperature_routes(self):
        for kind, key, rated, first in (
            ("箱式多用炉", "rated_power", "45", 540),
            ("箱式多用炉", "rated_power", "45.01", 480),
            ("箱式多用炉", "rated_power", "75", 480),
            ("箱式多用炉", "rated_power", "75.01", 440),
            ("井式中温炉", "rated_power", "125", 420),
            ("井式中温炉", "rated_power", "125.01", 400),
            ("井式回火炉", "rated_power", "36", 210),
            ("井式气体渗碳（氮）炉", "rated_power", "35", 1400),
            ("井式气体渗碳（氮）炉", "rated_power", "75", 1000),
            ("箱式炉", "rated_power", "15", 400),
            ("箱式炉", "rated_power", "30.01", 350),
            ("热处理电热浴炉", "rated_temperature", "350", 165),
            ("热处理电热浴炉", "rated_temperature", "700", 300),
            ("热处理电热浴炉", "rated_temperature", "1000", 650),
            ("热处理电热浴炉", "rated_temperature", "1000.01", 680),
        ):
            with self.subTest(kind=kind, rated=rated):
                outcome = evaluate("comparable_electric", furnace=kind, electricity=str(first), equivalent_mass="1", **{key: rated})
                self.assertEqual(outcome["thresholds"]["一等"], f"≤{first} kW·h/t")
                self.assertEqual(outcome["conclusion"], "一等")

    def test_table9_fuel_arithmetic_and_approved_first_generator_gas_band(self):
        details = dict(furnace="辊底炉", fuel="天然气", equivalent_mass="66", fuel_heat="36000")
        # The fuel energy and equivalent mass give exactly 60 kgce/t at 2930.8 m³.
        outcome = evaluate("comparable_fuel", **details, fuel_volume="2930.8")
        self.assertEqual(outcome["conclusion"], "无法判定")
        self.assertIn("012", "".join(outcome["references"]))
        self.assertEqual(evaluate("comparable_fuel", **details, fuel_volume="2930.7999")["conclusion"], "一等")
        self.assertEqual(evaluate("comparable_fuel", **details, fuel_volume="2930.8001")["conclusion"], "二等")
        arguments = dict(furnace="辊底炉", fuel="发生炉煤气", fuel_volume="325", equivalent_mass="1")
        for heat in ("5234", "5500", "5652"):
            outcome = evaluate("comparable_fuel", **arguments, fuel_heat=heat)
            self.assertEqual(outcome["conclusion"], "一等")
            self.assertEqual(outcome["decision_ids"], ["D11"])
        self.assertIn("57.94066466", evaluate("comparable_fuel", **arguments, fuel_heat="5500")["reason"])
        outcome = evaluate("comparable_fuel", **arguments, fuel_heat="5652.01")
        self.assertEqual(outcome["status"], "INSUFFICIENT_DATA")
        self.assertIn("002", outcome["reason"])

    def test_exceeding_grade_three_has_one_decision_outcome_across_routes(self):
        for indicator, facts, conclusion in (
            ("comparable_electric", dict(furnace="辊底炉", reported_consumption="520.0001"), "等外"),
            ("comparable_electric", dict(furnace="辊底炉", electricity="520.0001", equivalent_mass="1"), "等外"),
            ("comparable_fuel", dict(furnace="辊底炉", reported_consumption="170.0001"), "等外"),
            ("idle_loss", dict(furnace="箱式炉", rated_power="50", special_furnace="否",
                               rated_temperature="950", idle_loss_ratio_percent="26.0001"), "超出三等限值"),
            ("idle_loss", dict(furnace="箱式炉", rated_power="50", special_furnace="否",
                               rated_temperature="750", idle_loss_ratio_percent="23.4001"), "超出三等限值"),
        ):
            with self.subTest(indicator=indicator, facts=facts):
                outcome = evaluate(indicator, **facts)
                self.assertEqual((outcome["conclusion"], outcome["decision_outcome"]), (conclusion, "NONCOMPLIANT"))

    def test_numeric_validation_and_missing_fields(self):
        arguments = dict(furnace="传送式连续炉", electricity="330")
        self.assertEqual(evaluate("comparable_electric", **arguments)["status"], "INSUFFICIENT_DATA")
        for invalid in ("0", "-1", "NaN", "Infinity", "1_2", "1,000"):
            with self.subTest(invalid=invalid):
                self.assertEqual(evaluate("comparable_electric", **arguments, equivalent_mass=invalid)["status"], "INVALID_INPUT")

    def test_7_2_separates_concordance_from_energy_grading(self):
        for heating, reference in (("电加热", "GB/T 17358"), ("燃料加热", "GB/T 19944")):
            with self.subTest(heating=heating):
                details = dict(furnace="真空热处理炉", heating=heating, benchmark="10")
                outcome = evaluate("product_energy", **details, actual="10")
                self.assertIn(reference, outcome["references"])
                self.assertEqual(outcome["conclusion"], "符合")
                self.assertEqual(evaluate("product_energy", **details, actual="10.001")["conclusion"], "不符合")
        self.assertIn("001", evaluate("product_energy", furnace="表8所列或路由未核实的炉型")["reason"])
        outcome = evaluate("product_energy", furnace="箱式炉", actual="405", benchmark="400", heating="电加热")
        self.assertEqual((outcome["conclusion"], outcome["decision_outcome"], outcome["decision_ids"]),
                         ("不适用", "NOT_APPLICABLE", ["D10"]))
        self.assertEqual(evaluate("comparable_electric", furnace="箱式炉", rated_power="30",
                                  reported_consumption="420")["conclusion"], "二等")

    def test_table10_separate_measuring_points_and_upper_temperature(self):
        outcome = evaluate("surface_rise", furnace="间歇式电阻炉", rated_temperature="950", shell_rise="40", door_rise="65")
        self.assertEqual(outcome["conclusion"], "炉壳温升：一等；炉门或炉盖温升：三等")
        outcome = evaluate("surface_rise", furnace="真空电阻炉（外热式）", rated_temperature="1000", door_rise="60")
        self.assertEqual(outcome["conclusion"], "炉壳温升：资料不足；炉门或炉盖温升：三等")
        self.assertEqual(evaluate("surface_rise", furnace="真空电阻炉（外热式）", rated_temperature="1000.001")["status"], "OUT_OF_STANDARD_SCOPE")
        self.assertEqual(evaluate("surface_rise", furnace="连续式炉", rated_temperature="800")["status"], "OUT_OF_STANDARD_SCOPE")

    def test_table11_time_limits_and_smaller_shared_endpoint_band(self):
        arguments = dict(furnace="箱式炉", rated_temperature="950", large_volume="否")
        self.assertEqual(evaluate("heatup_time", **arguments, heated_volume="0.19", heatup_time="0.5")["conclusion"], "符合")
        self.assertEqual(evaluate("heatup_time", **arguments, heated_volume="0.201", heatup_time="1.000001")["conclusion"], "不符合")
        for endpoint, outcome_text, limit in (("0.2", "不符合", "0.5"), ("1", "符合", "1")):
            outcome = evaluate("heatup_time", **arguments, heated_volume=endpoint, heatup_time="0.75")
            self.assertEqual(outcome["conclusion"], outcome_text)
            self.assertEqual(outcome["thresholds"]["升温时间"], f"≤{limit} h")
            self.assertEqual(outcome["decision_ids"], ["D16"])
        self.assertEqual(evaluate("heatup_time", furnace="井式炉", rated_temperature="950", large_volume="否", heated_volume="0.2", heatup_time="1")["conclusion"], "符合")
        self.assertEqual(evaluate("heatup_time", furnace="底装料立式多用炉", large_volume="否", heatup_time="2")["conclusion"], "符合")
        self.assertIn("商定", evaluate("heatup_time", furnace="底装料立式多用炉", large_volume="是")["reason"])
        arguments["rated_temperature"] = "950.000000000000000000000000000001"
        self.assertEqual(evaluate("heatup_time", **arguments, heated_volume="0.19", heatup_time="0.5")["status"], "OUT_OF_STANDARD_SCOPE")

    def test_table12_separate_power_rules_and_temperature_boundaries(self):
        arguments = dict(furnace="台车炉", rated_power="65", idle_power="13", special_furnace="否")
        self.assertEqual(evaluate("idle_loss", **arguments, rated_temperature="950")["conclusion"], "一等")
        for temperature, expected, reason in (("799.9", "二等", "0.9"), ("800", "无法判定", "不触发"),
                                               ("1050", "无法判定", "不触发"), ("1050.1", "一等", "1.15")):
            with self.subTest(temperature=temperature):
                outcome = evaluate("idle_loss", **arguments, rated_temperature=temperature)
                self.assertEqual(outcome["conclusion"], expected)
                self.assertIn(reason, outcome["reason"])
        revised = evaluate("idle_loss", furnace="箱式炉", rated_power="50", idle_power="10",
                           special_furnace="否", rated_temperature="750")
        self.assertEqual(revised["thresholds"], {"一等": "≤18 %", "二等": "≤20.7 %", "三等": "≤23.4 %"})
        self.assertEqual(revised["conclusion"], "二等")
        self.assertIn("20%", revised["reason"])
        self.assertEqual(revised["decision_ids"], ["D13"])
        for kind, rated, idle in (("真空电阻炉", "40", "9.2"), ("连续式电阻炉", "60", "18")):
            with self.subTest(kind=kind):
                outcome = evaluate("idle_loss", furnace=kind, rated_power=rated, idle_power=idle, special_furnace="否", rated_temperature="950")
                self.assertEqual(outcome["conclusion"], "一等")

    def test_appendix_a1_and_formula_3_add_multiple_groups(self):
        details = dict(qualified_mass="10", process="正火、光亮淬火", equipment="引进国外成套机组", workpiece_type="小型轴承内外套")
        second = dict(details, qualified_mass="1", workpiece_type="大、中型轴承内外套")
        self.assertEqual(appendix_mass("A.1", [details, second]), Fraction("19.656"))
        coefficients = {f"k{number}": "1" for number in range(1, 13)}
        self.assertEqual(formula_3_mass([dict(coefficients, qualified_mass="7"), dict(coefficients, qualified_mass="2", k3="1.5")]), 10)
        del coefficients["k2"]
        with self.assertRaisesRegex(EvaluationProblem, "K2"):
            formula_3_mass([dict(coefficients, qualified_mass="5")])

    def test_loading_fractions_from_original_quantities(self):
        base = dict(qualified_mass="10", process="退火", hold_time="10",
                    loaded_volume_m3="3", work_zone_volume_m3="4",
                    load_mass_kg="299.999", rated_load_mass_kg="1000")
        self.assertEqual(appendix_mass("A.4", [base]), Fraction("19.5"))
        self.assertEqual(appendix_mass("A.4", [dict(base, load_mass_kg="300")]), 13)
        self.assertEqual(appendix_mass("A.4", [dict(base, loaded_volume_m3="2.999999")]), 13)
        for changed in (dict(work_zone_volume_m3="0"), dict(loaded_volume_m3="5"),
                        dict(load_mass_kg="", loading_weight="29.9999"), dict(loading_volume="74")):
            with self.subTest(changed=changed), self.assertRaises(EvaluationProblem):
                appendix_mass("A.4", [base | changed])
        bath = dict(furnace="电热浴炉", qualified_mass="10", piece_weight="2",
                    workshop="工具、模具专业生产厂或热处理专业厂")
        for heated, expected in (("0.99999", "5"), ("1", "10"), ("1.00001", "10")):
            outcome = evaluate("equivalent_mass", **bath, heated_piece_mass_kg=heated)
            self.assertEqual(outcome["equivalent_mass"], expected)
            self.assertIn("单件加热部分重量", outcome["reason"])
        self.assertEqual(evaluate("equivalent_mass", **bath, heated_piece_mass_kg="3")["status"], "INVALID_INPUT")

    def test_appendix_loading_coefficient_thresholds_differ_by_furnace(self):
        group = dict(qualified_mass="10", process="退火", hold_time="10", loading_volume="75", loading_weight="29.999")
        self.assertEqual(appendix_mass("A.4", [group]), Fraction("19.5"))
        group["loading_weight"] = "30"
        self.assertEqual(appendix_mass("A.4", [group]), 13)
        group["hold_time"] = "20"
        self.assertEqual(appendix_mass("A.4", [group]), 17)
        outcome = evaluate("comparable_electric", **(group | dict(furnace="井式中温炉", rated_power="75",
                           qualified_mass="1", electricity="750")))
        self.assertEqual((outcome["conclusion"], outcome["equivalent_mass"], outcome["decision_ids"]),
                         ("一等", "1.7", ["D12", "D14"]))
        details = dict(group, process="淬火+回火", process_temperature="500", auxiliary="是", loading_weight="49.999")
        self.assertEqual(appendix_mass("A.8", [details]), Fraction("27.625"))
        details["loading_weight"] = "50"
        self.assertEqual(appendix_mass("A.8", [details]), Fraction("21.25"))

    def test_appendix_casing_and_tempering_boundaries(self):
        group = dict(qualified_mass="10", process="渗碳", case_depth="0.8", piece_weight="0.21")
        self.assertEqual(appendix_mass("A.2", [group]), 30)
        for mass in ("0.07", "0.10", "0.20"):
            self.assertEqual(appendix_mass("A.2", [dict(group, piece_weight=mass)]), 48)
        with self.assertRaisesRegex(EvaluationProblem, "010"):
            appendix_mass("A.2", [dict(group, process="光亮淬火")])
        for depth, mass in (("0.4", 9), ("0.400001", 12)):
            self.assertEqual(appendix_mass("A.6", [dict(group, process="气体渗氮", case_depth=depth)]), mass)
        group = dict(qualified_mass="10", process="工具、模具回火", loading_volume="50", loading_weight="30")
        self.assertEqual(appendix_mass("A.5", [dict(group, process_temperature="350")]), Fraction("7.8"))
        self.assertEqual(appendix_mass("A.5", [dict(group, process_temperature="500")]), 13)
        with self.assertRaisesRegex(EvaluationProblem, "005"):
            appendix_mass("A.7", [dict(group, process="回火", process_temperature="500")])

    def test_appendix_cover_hood_and_bath_formulas(self):
        group = dict(
            qualified_mass="10", process="正火、退火、中温淬火", piece_size="300",
            loading_volume="50", loading_weight="30", workshop="工具、模具专业生产厂或热处理专业厂",
        )
        self.assertEqual(appendix_mass("A.9", [group, dict(group, piece_size="301")]), 22)
        mass_outcome = evaluate("equivalent_mass", furnace="罩式炉", **group)
        self.assertIn("006", "".join(mass_outcome["references"]))
        facts = group | dict(furnace="罩式炉", qualified_mass="1", electricity="330")
        derived = evaluate("comparable_electric", **facts)
        self.assertEqual((derived["conclusion"], derived["equivalent_mass"], derived["decision_ids"]), ("一等", "1", ["D12"]))
        self.assertEqual(evaluate("comparable_electric", **facts, equivalent_mass="0.8")["conclusion"], "三等")
        self.assertEqual(evaluate("comparable_electric", **facts, reported_consumption="370")["conclusion"], "二等")
        self.assertEqual(appendix_mass("A.10", [dict(group, piece_weight="0.3", heated_fraction="50")]), 12)
        self.assertEqual(appendix_mass("A.10", [dict(group, piece_weight="0.30001", heated_fraction="49.99")]), 5)

    def test_appendix_alloy_steel_blank_stays_local_to_table_a11(self):
        group = dict(
            qualified_mass="10", process="等温退火、球化退火", piece_size="300", material="合金钢",
            loading_volume="50", loading_weight="30", workshop="工具、模具专业生产厂或热处理专业厂",
        )
        self.assertEqual(appendix_mass("A.7", [group]), 12)
        self.assertEqual(appendix_mass("A.9", [dict(group, material="高碳钢")]), 12)
        outcome = evaluate("equivalent_mass", furnace="罩式炉", **group)
        self.assertEqual(outcome["status"], "INSUFFICIENT_DATA")
        self.assertIn("013", outcome["reason"])
        self.assertEqual(outcome["decision_ids"], ["D19"])
        self.assertEqual(evaluate("comparable_electric", furnace="罩式炉", electricity="330", **group,
                                  equivalent_mass="1")["decision_ids"], ["D12"])

    def test_appendix_missing_coefficient_does_not_override_reported_mass(self):
        for furnace, process, details, identifier in (
            ("箱式多用炉", "光亮淬火", dict(rated_power="45", piece_weight="0.30"), "D17"),
            ("箱式炉", "回火", dict(rated_power="30", process_temperature="500"), "D15"),
        ):
            with self.subTest(furnace=furnace):
                facts = dict(furnace=furnace, process=process, qualified_mass="1", electricity="330", **details)
                outcome = evaluate("comparable_electric", **facts)
                self.assertEqual(outcome["status"], "INSUFFICIENT_DATA")
                self.assertIn(identifier, outcome["decision_ids"])
                with_report = evaluate("comparable_electric", **facts, equivalent_mass="1")
                self.assertEqual(with_report["conclusion"], "一等")
                self.assertNotIn(identifier, with_report["decision_ids"])

    def test_appendix_a3_energy_does_not_assert_grade(self):
        values = dict(electricity="100", unmetered_atmosphere="是", fuel_mode="按质量计量", fuel_heat="36000", fuel_quantity="2")
        outcome = evaluate("appendix_energy", **values)
        self.assertEqual(outcome["energy"], "129")
        self.assertEqual(outcome["conclusion"], "已计算附录总耗能量")
        self.assertIn("006", "".join(outcome["references"]))
        values = dict(electricity="500", unmetered_atmosphere="是", fuel_mode="无燃料")
        self.assertEqual(evaluate("appendix_energy", **values)["energy"], "575")
        main = evaluate("comparable_electric", furnace="箱式多用炉", rated_power="45", equivalent_mass="1", **values)
        self.assertEqual(main["conclusion"], "一等")
        self.assertIn("500 kW·h/t", main["reason"])

    def test_dynamic_inputs_follow_the_selected_furnace(self):
        electric = PROFILES["furnace_comparable_electric"]["visible_fields"]
        self.assertNotIn("rated_power", electric({"furnace": "传送式连续炉"}))
        self.assertIn("rated_temperature", electric({"furnace": "热处理电热浴炉"}))
        self.assertIn("rated_power", electric({"furnace": "台车炉"}))
        self.assertNotIn("electricity", electric({"furnace": "台车炉", "reported_consumption": "380"}))
        fuel = PROFILES["furnace_comparable_fuel"]["visible_fields"]
        self.assertIn("fuel_volume", fuel({"furnace": "辊底炉"}))
        self.assertNotIn("fuel_volume", fuel({"furnace": "辊底炉", "reported_consumption": "55"}))
        idle = PROFILES["furnace_idle_loss"]["visible_fields"]
        self.assertIn("idle_power", idle({"special_furnace": "否"}))
        self.assertNotIn("idle_power", idle({"special_furnace": "否", "idle_loss_ratio_percent": "20"}))
        mass = PROFILES["furnace_equivalent_mass"]["visible_fields"]
        bath = mass({"furnace": "电热浴炉"})
        self.assertIn("heated_piece_mass_kg", bath)
        self.assertNotIn("heated_fraction", bath)
        self.assertNotIn("process", bath)
        hardening = mass({"furnace": "箱式多用炉", "process": "渗碳"})
        self.assertIn("case_depth", hardening)
        self.assertNotIn("process_temperature", hardening)
        heatup = PROFILES["furnace_heatup_time"]["visible_fields"]
        self.assertNotIn("heated_volume", heatup({"furnace": "底装料立式多用炉"}))


if __name__ == "__main__":
    unittest.main()
