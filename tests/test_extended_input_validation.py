"""已填写的扩展设备值须按当前字段约束校验。"""

from datetime import date
import unittest

from equipeffi.application.services.extended_analysis import ExtendedRecordSaveError, ExtendedRequest
from equipeffi.composition import create_extended_analysis_service


class ExtendedInputValidationTests(unittest.TestCase):
    def setUp(self):
        self.service = create_extended_analysis_service(with_persistence=False)

    def evaluate(self, category_id, **facts):
        return self.service.evaluate(ExtendedRequest({"category_id": category_id, **facts}, date(2026, 11, 25)))

    def test_no_record_repository_preserves_the_computed_result(self):
        request = ExtendedRequest({"category_id": "centrifugal_fan"}, date(2026, 11, 25))
        with self.assertRaises(ExtendedRecordSaveError) as failure:
            self.service.analyze_and_record(request)
        self.assertEqual(failure.exception.result, self.service.evaluate(request))

    def test_malformed_or_out_of_range_values_take_priority_over_missing_fields(self):
        for category, facts, label in (
            ("centrifugal_fan", {"fan_efficiency": "101"}, "通风机效率"),
            ("blower_mechanical", {"inlet_flow": "1,200"}, "进口容积流量"),
            ("submersible_small", {"rated_power": "-3"}, "额定功率"),
            ("submersible_sewage", {"pump_basis_source": "按产品标准表计算",
                                   "pump_sewage_stages": "1.5"}, "泵级数"),
            ("unitary_ac", {"category": "普通风冷单冷", "cooling_capacity_w": "-12"}, "名义制冷量"),
            ("duct_ac", {"category": "风管送风机组 / 风冷式 / 单冷型", "static_pressure_pa": "-1"}, "室内机静压"),
            ("multi_split_ac", {"category": "风冷单冷", "seer": "NaN"}, "SEER"),
            ("heat_pump_water_heater", {"heat_source": "空气源", "heating_method": "循环加热",
                                       "heating_capacity_kw": "0"}, "制热量"),
            ("heat_pump_chiller", {"category": "舒适型/水冷式", "labelled_secondary_metric": "无记录"},
             "标称附加指标1"),
            ("furnace_idle_loss", {"rated_power": "-1"}, "额定功率"),
        ):
            with self.subTest(category=category, facts=facts):
                result = self.evaluate(category, **facts)
                self.assertEqual(("INVALID_INPUT", "输入错误", None),
                                 (result.evaluation_status, result.ui_conclusion, result.grade))
                self.assertIn(label, result.explanation)
                self.assertIn(result.details.get("invalid_field"), facts)

    def test_applicable_optional_fields_cannot_hide_behind_a_successful_basis(self):
        result = self.evaluate(
            "submersible_small", pump_variant="QX和Q", rated_power="0.55",
            specified_unit_efficiency="49.2", rated_motor_efficiency="75.5",
            pump_unit_efficiency="46", hydraulic_acceptance_grade23="2B",
            specified_flow="unknown",
        )
        self.assertEqual("INVALID_INPUT", result.evaluation_status)
        self.assertEqual("specified_flow", result.details.get("invalid_field"))
        self.assertIn("规定流量", result.explanation)

    def test_power_has_a_structured_correction_on_an_incomplete_or_complete_request(self):
        for value in ("待核对", "-3"):
            for facts in ({}, {"pump_variant": "QXR", "pump_unit_efficiency": "61.5",
                               "specified_unit_efficiency": "60", "hydraulic_acceptance_grade1": "1B"}):
                with self.subTest(value=value, facts=facts):
                    request = ExtendedRequest(
                        {"category_id": "submersible_small", "rated_power": value, **facts}, date(2026, 11, 25),
                    )
                    result, record_id = self.service.analyze_and_record(request)
                    self.assertIsNone(record_id)
                    self.assertEqual("INVALID_INPUT", result.evaluation_status)
                    self.assertEqual("rated_power", result.details.get("invalid_field"))
                    self.assertIn("有限数值", result.explanation)
                    self.assertIn("大于 0", result.explanation)

    def test_inactive_fields_and_legacy_aliases_preserve_their_existing_semantics(self):
        result = self.evaluate(
            "multi_split_ac", category="风冷单冷", cooling_capacity_w="14001", seer="5.1",
            eer_min="—", water_cooling_mode="旧值",
        )
        self.assertEqual("1级", result.grade)
        result = self.evaluate(
            "axial_fan", fan_use="一般用途", inlet_box="否", diffuser="否", variable_pitch="是",
            reversible="否", fan_efficiency="89.5", hub_ratio="旧值", size_number="旧值",
        )
        self.assertEqual("1级", result.grade)
        result = self.evaluate(
            "furnace_comparable_electric", furnace="传送式连续炉",
            reported_consumption="330", electricity="未抄表",
        )
        self.assertEqual("一等", result.grade)
        result = self.evaluate("heat_pump_chiller", category="舒适型/水冷式（表2满负荷通道）",
                               cooling_capacity_kw="300", labelled_metric="5.30", measured_metric="5.30")
        self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
        self.assertIn("IPLV", result.explanation)
        result = self.evaluate(
            "submersible_large", pump_variant="离心式", rated_power="50", pump_unit_efficiency="63",
            specified_unit_efficiency="60", specified_head="10", head_at_rated_flow="9.8",
            pump_large_specific_speed="旧值",
        )
        self.assertEqual("1级", result.grade)

    def test_signed_and_zero_inputs_are_preserved(self):
        for category, facts in (
            ("blower_mechanical", {"discharge_pressure": "-2"}),
            ("blower_roots_positive", {"inlet_temperature": "-10"}),
            ("submersible_mixed", {"pump_variant": "导叶式", "mixed_blade_angle": "-5"}),
            ("unitary_ac", {"category": "普通风冷单冷", "static_pressure_pa": "0"}),
            ("furnace_appendix_energy", {"electricity": "0"}),
            ("furnace_idle_loss", {"idle_loss_ratio_percent": "0"}),
        ):
            with self.subTest(category=category):
                result = self.evaluate(category, **facts)
                self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)

    def test_ordinary_efficiency_uses_percentage_points(self):
        for category, key in (("centrifugal_fan", "fan_efficiency"),
                              ("blower_mechanical", "polytropic_efficiency"),
                              ("submersible_small", "pump_unit_efficiency")):
            for value in ("0", "0.82", "100.001"):
                with self.subTest(category=category, value=value):
                    result = self.evaluate(category, **{key: value})
                    self.assertEqual(("INVALID_INPUT", key), (result.evaluation_status, result.details["invalid_field"]))
                    self.assertIn("如82%填82", result.explanation)
            for value in ("1", "100"):
                with self.subTest(category=category, value=value):
                    result = self.evaluate(category, **{key: value})
                    self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)

    def test_climate_metrics_use_their_selected_row_and_never_gate_grade(self):
        facts = dict(heat_source="空气源", unit_type="普通型", heating_method="静态加热", heating_capacity_kw="10")
        for value, conclusion, expected in (
            ("0.82", "低于能效限定值", True), ("1.70", "低于能效限定值", False),
            ("3.39", "低于能效限定值", False), ("4.20", "1级", False),
            ("8.40", "1级", False), ("8.401", "1级", True), ("82", "1级", True),
        ):
            with self.subTest(value=value):
                result = self.evaluate("heat_pump_water_heater", **facts, cop=value)
                self.assertEqual(("SUCCESS", conclusion), (result.evaluation_status, result.ui_conclusion))
                self.assertEqual(expected, "1.7～8.4 W/W" in result.explanation)
        self.assertEqual("INVALID_INPUT", self.evaluate("heat_pump_water_heater", **facts, cop="0").evaluation_status)

        low_temperature = facts | {"unit_type": "低温型", "heating_method": "一次加热", "heating_capacity_kw": "9"}
        ordinary = self.evaluate("heat_pump_water_heater", **facts, cop="8")
        low = self.evaluate("heat_pump_water_heater", **low_temperature, cop="8")
        self.assertEqual([], ordinary.details["warnings"])
        self.assertIn("1.5～7.6 W/W", low.details["warnings"][0])

        seasonal = self.evaluate("unitary_ac", category="普通风冷单冷", static_pressure_pa="0",
                                 cooling_capacity_w="7000", seer="450")
        self.assertEqual("1级", seasonal.grade)
        self.assertIn("1.45～9 Wh/Wh", seasonal.details["warnings"][0])

        chiller = dict(category="舒适型/水冷式", cooling_capacity_kw="300", labelled_metric="11", labelled_secondary_metric="10.60")
        result = self.evaluate("heat_pump_chiller", **chiller)
        self.assertEqual("1级", result.grade)
        self.assertEqual([], result.details["warnings"])
        result = self.evaluate("heat_pump_chiller", **(chiller | {"labelled_secondary_metric": "10.61"}))
        self.assertEqual("1级", result.grade)
        self.assertEqual(1, len(result.details["warnings"]))
        self.assertIn("COPc", result.details["warnings"][0])

    def test_non_numeric_product_identifier_and_free_version_are_legal(self):
        result = self.evaluate("submersible_small", pump_model="QX15-7-0.55",
                               basis_standard_version="GB/T 25409—2025")
        self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
