
from decimal import ROUND_DOWN, getcontext, localcontext
from fractions import Fraction
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch

from equipeffi.domain.devices.extended.air_water import PROFILES, _reference


def evaluate(profile, **values):
    return PROFILES[profile]["evaluate"]({field: str(value) for field, value in values.items()})


class AirWaterCandidateTests(unittest.TestCase):
    def test_resource_reproducible(self):
        root = Path(__file__).resolve().parents[2]
        script = runpy.run_path(str(root / "scripts/build_air_water_reference.py"))
        self.assertEqual(script["derive"](), _reference()[0])

    def test_fan_table_1_equal_included_and_no_right_endpoint_rounding(self):
        values = dict(fan_use="一般用途", double_suction="否", inlet_box="否",
                      size_number=2.5, pressure_coefficient=1.35, specific_speed=50)
        for efficiency, grade in (("61", "1级"), ("60.9999999999999", "2级"), ("43", "3级"), ("42.99", "未达3级")):
            with self.subTest(efficiency=efficiency):
                result = evaluate("centrifugal_fan", fan_efficiency=efficiency, **values)
                self.assertEqual(result["conclusion"], grade)
                self.assertEqual(result["thresholds"], ("61", "58", "43"))
        values["specific_speed"] = 45
        self.assertEqual(evaluate("centrifugal_fan", fan_efficiency=61, **values)["status"], "INSUFFICIENT_DATA")

    def test_fan_table_2_special_and_dash(self):
        values = dict(fan_use="一般用途", double_suction="否", inlet_box="否",
                      size_number=2, pressure_coefficient="0.40", specific_speed=65, fan_efficiency=63)
        self.assertEqual(evaluate("centrifugal_fan", **values)["conclusion"], "3级")
        values.update(size_number=4, pressure_coefficient="0.30", specific_speed=70)
        self.assertEqual(evaluate("centrifugal_fan", **values)["status"], "INSUFFICIENT_DATA")

    def test_fan_single_correction_and_multiple_take_maximum(self):
        values = dict(fan_use="暖通空调离心通风", double_suction="否", inlet_box="否",
                      size_number=2.5, pressure_coefficient=1.35, specific_speed=50, fan_efficiency=60)
        result = evaluate("centrifugal_fan", **values)
        self.assertEqual(result["conclusion"], "1级")
        self.assertEqual(result["references"]["exact_thresholds"], ("60", "57", "40"))
        values.update(inlet_box="是", fan_efficiency="56.5")
        result = evaluate("centrifugal_fan", **values)
        self.assertEqual(("2级", ("57", "54", "39"), ["D01", "D07"]),
                         (result["conclusion"], result["references"]["exact_thresholds"], result["decision_ids"]))
        for facts in (values | {"double_suction": "是"}, values | {"double_suction": "是", "inlet_box": "否"}):
            result = evaluate("centrifugal_fan", **facts)
            self.assertEqual(("UNDETERMINED", ["D01", "D07"]), (result["decision_outcome"], result["decision_ids"]))
            self.assertNotIn("thresholds", result)

    def test_axial_only_determined_configurations(self):
        values = dict(fan_use="一般用途", inlet_box="否", diffuser="否",
                      variable_pitch="是", reversible="否", fan_efficiency=89.5)
        self.assertEqual(evaluate("axial_fan", **values)["conclusion"], "1级")
        values.update(variable_pitch="否", diffuser="是", hub_ratio=0.55, size_number=10, fan_efficiency=69)
        self.assertEqual(evaluate("axial_fan", **values)["conclusion"], "3级")
        values.update(hub_ratio=0.35, size_number=6, fan_efficiency=74)
        result = evaluate("axial_fan", **values)
        self.assertEqual(("3级", ("83", "79", "69"), ["D01", "D04"]),
                         (result["conclusion"], result["thresholds"], result["decision_ids"]))
        values.update(diffuser="否", fan_efficiency=76)
        self.assertEqual(evaluate("axial_fan", **values)["thresholds"], ("76.00", "73.00", "63.00"))
        values.update(variable_pitch="是", reversible="是", fan_efficiency=83)
        self.assertEqual(evaluate("axial_fan", **values)["conclusion"], "3级")
        values["inlet_box"] = "是"
        self.assertEqual(evaluate("axial_fan", **values)["decision_outcome"], "UNDETERMINED")

    def test_fan_table_4_uses_unit_efficiency(self):
        values = dict(fan_motor="三相单速且低于6极", size_number=2, pressure_coefficient=1.4, specific_speed=50)
        result = evaluate("centrifugal_fan_external_rotor", unit_efficiency=40, **values)
        self.assertEqual(result["thresholds"], ("43", "40", "30"))
        self.assertEqual(result["conclusion"], "2级")
        self.assertEqual(evaluate("centrifugal_fan_external_rotor", fan_efficiency=40, **values)["status"], "INSUFFICIENT_DATA")
        uncertain = evaluate("centrifugal_fan_external_rotor", fan_motor="不确定类别")
        self.assertEqual(("INSUFFICIENT_DATA", ["D01"]), (uncertain["decision_outcome"], uncertain["decision_ids"]))

    def test_turbine_outside_or_scope(self):
        values = dict(medium_use="一般用途空气", inlet_flow=500, discharge_pressure=29, pressure_ratio="1.30",
                      polytropic_efficiency="82.10")
        self.assertEqual(evaluate("blower_mechanical", **values)["conclusion"], "1级")
        values["pressure_ratio"] = "1.29"
        self.assertEqual(evaluate("blower_mechanical", **values)["status"], "OUT_OF_STANDARD_SCOPE")
        del values["pressure_ratio"]
        self.assertEqual(evaluate("blower_mechanical", **values)["status"], "INSUFFICIENT_DATA")

    def test_blower_interpolations_and_ambient_context(self):
        with localcontext() as context:
            context.prec = 3
            context.rounding = ROUND_DOWN
            first = evaluate("blower_mechanical", medium_use="一般用途空气", inlet_flow=750,
                             discharge_pressure=30, polytropic_efficiency=80.49)
            second = evaluate("blower_screw", medium_use="其他用途空气", standard_flow=9.5,
                              pressure_rise="124.11", specific_energy=195)
        self.assertEqual(first["conclusion"], "2级")
        self.assertEqual(second["conclusion"], "2级")
        self.assertEqual(Fraction(first["references"]["exact_thresholds"][0]), Fraction("82.35") + Fraction(3, 17))
        self.assertIn("第5章、附录A", second["references"]["sources"])
        self.assertGreater(getcontext().prec, 3)

    def test_blower_exact_comparison_lower_is_better(self):
        values = dict(medium_use="一般用途空气", standard_flow=1, pressure_rise="14.7", inlet_temperature=45)
        for metric, grade in (("40.95", "2级"), ("40.9500001", "3级"), ("46.1", "3级"), ("46.11", "未达3级")):
            with self.subTest(metric=metric):
                self.assertEqual(evaluate("blower_roots_negative", specific_energy=metric, **values)["conclusion"], grade)
        values["inlet_temperature"] = "45.01"
        self.assertEqual(evaluate("blower_roots_negative", specific_energy=39, **values)["status"], "OUT_OF_STANDARD_SCOPE")

    def test_blower_dash_at_point_and_missing_corner(self):
        for flow in ("2", "2.25"):
            result = evaluate("blower_screw", medium_use="一般用途空气", standard_flow=flow, pressure_rise="39.2",
                              specific_energy=70)
            self.assertEqual(result["status"], "INSUFFICIENT_DATA")
            self.assertIn("EQP-STD-GB28381-005", result["references"]["sources"])
            self.assertEqual(("UNDETERMINED", ["D08"]), (result["decision_outcome"], result["decision_ids"]))

    def test_pump_added_percentage_points_and_power_endpoint(self):
        values = dict(pump_variant="QXR", specified_unit_efficiency=60, grade3_efficiency_allowance=2,
                      pump_unit_efficiency=61.5, hydraulic_acceptance_grade1="1B", hydraulic_acceptance_grade23="2B")
        self.assertEqual(evaluate("submersible_small", rated_power=3, **values)["conclusion"], "1级")
        self.assertEqual(evaluate("submersible_small", rated_power="3.00001", **values)["conclusion"], "2级")
        self.assertEqual(evaluate("submersible_small", rated_power=23, **values)["status"], "INSUFFICIENT_DATA")

    def test_pump_source_dash_keeps_grade_three(self):
        result = evaluate("submersible_sewage", pump_variant="旋流式", rated_power=101,
                          specified_unit_efficiency=60, pump_unit_efficiency=58,
                          specified_head=10, head_at_rated_flow=9.4)
        self.assertEqual(result["conclusion"], "3级")
        self.assertEqual(result["references"]["exact_thresholds"], (None, None, "573/10"))

    def test_large_and_sewage_head_requirements(self):
        for profile, variant, head, below in (
            ("submersible_large", "离心式", "9.8", "9.79"),
            ("submersible_sewage", "轴流式", "9.4", "9.39"),
        ):
            with self.subTest(profile=profile):
                values = dict(pump_variant=variant, rated_power=50, pump_unit_efficiency=90,
                              specified_unit_efficiency=70, grade3_efficiency_allowance=2, specified_head=10)
                result = evaluate(profile, head_at_rated_flow=head, **values)
                self.assertEqual(result["conclusion"], "1级")
                result = evaluate(profile, head_at_rated_flow=below, **values)
                self.assertEqual(result["conclusion"], "3级")
                result = evaluate(profile, **values)
                self.assertEqual(result["status"], "INSUFFICIENT_DATA")

    def test_pump_grade_three_derives_allowance_and_compares_applicable_head(self):
        for profile, variant, boundary, below in (
            ("submersible_large", "离心式", "9.4", "9.3999"),
            ("submersible_large", "混流式（导叶）", "9", "8.9999"),
            ("submersible_sewage", "旋流式", "9.4", "9.3999"),
            ("submersible_sewage", "轴流式", "9", "8.9999"),
        ):
            with self.subTest(profile=profile, variant=variant):
                values = dict(
                    pump_variant=variant, rated_power=50, specified_unit_efficiency=60,
                    pump_unit_efficiency="57.3", specified_head=10,
                )
                self.assertEqual(evaluate(profile, **values)["status"], "INSUFFICIENT_DATA")
                for head, grade in ((boundary, "3级"), (below, "未达3级"), ("12", "3级")):
                    result = evaluate(profile, head_at_rated_flow=head, grade3_efficiency_allowance="任意旧值", **values)
                    self.assertEqual(result["conclusion"], grade)
                    self.assertEqual(result["references"]["exact_thresholds"][2], "573/10")
                values["pump_unit_efficiency"] = "57.2999999999"
                self.assertEqual(evaluate(profile, **values)["conclusion"], "未达3级")
                visible = PROFILES[profile]["visible_fields"]({})
                self.assertIn("head_at_rated_flow", visible)
                self.assertNotIn("grade3_efficiency_allowance", visible)

    def test_large_axial_uses_two_distinct_points(self):
        values = dict(
            pump_variant="轴流式", rated_power=50, specified_unit_efficiency=60,
            specified_head=10, head_at_rated_flow="9.6",
        )
        self.assertEqual(evaluate("submersible_large", pump_unit_efficiency=90, **values)["conclusion"], "1级")
        for efficiency, head in (("57.3", "9.6"), ("90", "9.5999")):
            with self.subTest(efficiency=efficiency, head=head):
                result = evaluate("submersible_large", pump_unit_efficiency=efficiency, **(values | {"head_at_rated_flow": head}))
                self.assertEqual(result["status"], "INSUFFICIENT_DATA")
                self.assertIn("EQP-STD-GB32030-002", result["references"]["sources"])
                self.assertEqual(result["references"]["exact_thresholds"][2], "573/10")
                self.assertEqual(("INSUFFICIENT_DATA", ["D05"]), (result["decision_outcome"], result["decision_ids"]))
        values = dict(pump_variant="轴流式", rated_power=315, specified_unit_efficiency=78,
                      specified_head="6.8", specified_flow=7960, pump_unit_efficiency="74.49")
        for measured, expected in (("7323.2", "3级"), ("7323.19999999999", "未达3级"), ("7330", "3级")):
            with self.subTest(measured=measured):
                result = evaluate("submersible_large", flow_at_specified_head=measured, **values)
                self.assertEqual(expected, result["conclusion"])
        self.assertEqual("3级", evaluate("submersible_large", flow_at_specified_head="7323.2",
                                        **(values | {"specified_head": ""}))["conclusion"])
        higher = values | {"pump_unit_efficiency": "79.5", "flow_at_specified_head": "7330"}
        self.assertEqual("INSUFFICIENT_DATA", evaluate("submersible_large", **higher)["decision_outcome"])
        self.assertEqual("1级", evaluate("submersible_large", head_at_rated_flow="6.528", **higher)["conclusion"])
        self.assertEqual("3级", evaluate("submersible_large", head_at_rated_flow="6.5279999999", **higher)["conclusion"])

    def test_well_grade_three_uses_drop_and_report(self):
        values = dict(pump_variant="充水式", rated_power=10, rated_motor_efficiency=90, specified_pump_efficiency=80)
        good = evaluate("submersible_well", pump_unit_efficiency=74, hydraulic_acceptance_grade1="1B", **values)
        third = evaluate("submersible_well", pump_unit_efficiency="68.4", hydraulic_acceptance_grade23="2B", **values)
        missing = evaluate("submersible_well", pump_unit_efficiency="68.4", **values)
        self.assertEqual(good["conclusion"], "1级")
        self.assertEqual(third["references"]["exact_thresholds"][2], "342/5")
        self.assertEqual(("3级", ["D02"]), (third["conclusion"], third["decision_ids"]))
        self.assertEqual(missing["decision_outcome"], "INSUFFICIENT_DATA")
        self.assertIn("EQP-STD-GB32030-001", third["references"]["sources"])

    def test_mixed_grade_three_uses_drop_and_report(self):
        facts = dict(pump_variant="蜗壳式", rated_power=45, pump_model="250QHW750-14-45",
                     specified_flow=750, specified_head=14, hydraulic_acceptance_grade23="2B")
        result = evaluate("submersible_mixed", pump_unit_efficiency="63.175", **facts)
        self.assertEqual(("3级", ["D02"], "2527/40"),
                         (result["conclusion"], result["decision_ids"], result["references"]["exact_thresholds"][2]))
        self.assertEqual("未达3级", evaluate("submersible_mixed", pump_unit_efficiency="63.1749999", **facts)["conclusion"])

    def test_dynamic_grade_three_rejects_inverted_thresholds(self):
        from equipeffi.domain.devices.extended import air_water

        wrong_rule = air_water.decision("D02") | {"grade3_efficiency_relative_drop": "-0.05"}
        with patch.object(air_water, "decision", return_value=wrong_rule):
            with self.assertRaisesRegex(ValueError, "扣减比例须大于0"):
                air_water.standard_pack("GB 32030-2022")
            result = evaluate("submersible_well", pump_variant="充水式", rated_power=15,
                              rated_motor_efficiency=90, specified_pump_efficiency=80,
                              pump_unit_efficiency=80, hydraulic_acceptance_grade1="1B")
        self.assertEqual(("UNDETERMINED", "无法判定"), (result["decision_outcome"], result["conclusion"]))
        self.assertIn("三级限值高于", result["reason"])

    def test_input_outcomes_not_conflated(self):
        incomplete = evaluate("submersible_small", pump_variant="QXR")
        invalid = evaluate("submersible_small", pump_variant="QXR", rated_power="NaN")
        out = evaluate("centrifugal_fan", fan_use="空调用管道型、箱型或无蜗壳")
        self.assertEqual(incomplete["status"], "INSUFFICIENT_DATA")
        self.assertEqual(invalid["status"], "INVALID_INPUT")
        self.assertEqual(out["status"], "OUT_OF_STANDARD_SCOPE")
