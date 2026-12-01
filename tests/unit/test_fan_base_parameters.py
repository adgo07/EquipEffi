"""GB 19761 基础量、选行以及旧工作簿值的边界回归。"""

from datetime import date
from decimal import Decimal, localcontext
import unittest

from equipeffi.application.services.extended_analysis import ExtendedAnalysisService, ExtendedRequest
from equipeffi.domain.devices.extended.air_water import PROFILES


CENTRIFUGAL = dict(
    fan_use="一般用途", double_suction="否", inlet_box="否", fan_single_stage="是",
    fan_nominal_impeller_diameter_mm="600", fan_tip_diameter_mm="600",
    fan_shaft_speed_rpm="1450", fan_inlet_flow_m3h="7200", fan_total_pressure_pa="1200",
    fan_inlet_density_kg_m3="1.2", fan_compressibility_factor="0.99", fan_efficiency="85",
)
AXIAL = dict(
    fan_use="一般用途", inlet_box="否", diffuser="否", variable_pitch="否", reversible="否",
    fan_nominal_impeller_diameter_mm="600", fan_hub_section="子午加速型",
    fan_hub_diameter_mm="240", fan_axial_impeller_diameter_mm="600", fan_efficiency="76",
)


class FanBaseParametersTests(unittest.TestCase):
    def evaluate(self, category, values):
        request = ExtendedRequest({"category_id": category, **values}, date(2026, 11, 30))
        return ExtendedAnalysisService(PROFILES).evaluate(request)

    def test_centrifugal_single_and_double_suction_use_their_own_equations(self):
        for suction, grade_limits, speed, ref in (
            ("否", ("85", "80", "75"), "56.141038", "式(6)"),
            ("是", ("83.00", "78.00", "70.00"), "39.697708", "式(7)"),
        ):
            with self.subTest(suction=suction):
                result = self.evaluate("centrifugal_fan", CENTRIFUGAL | {"double_suction": suction})
                self.assertEqual(("1级", grade_limits), (result.grade, result.thresholds))
                self.assertIn("压力系数约 0.47708905", result.explanation)
                self.assertIn(f"比转速约 {speed}", result.explanation)
                self.assertTrue(any(ref in source for source in result.references["sources"]))

    def test_stagnation_pressure_difference_is_interchangeable_with_direct_pressure(self):
        direct = self.evaluate("centrifugal_fan", CENTRIFUGAL)
        pair = dict(fan_total_pressure_pa="", fan_inlet_stagnation_pressure_pa="-300",
                    fan_outlet_stagnation_pressure_pa="900")
        derived = self.evaluate("centrifugal_fan", CENTRIFUGAL | pair)
        self.assertEqual((direct.grade, direct.thresholds), (derived.grade, derived.thresholds))
        self.assertEqual("1200", derived.details["parameter_derivation"]["total_pressure_pa"]["value"])
        for changes, expected in (({"fan_total_pressure_pa": "1199"}, "INVALID_INPUT"),
                                  ({"fan_outlet_stagnation_pressure_pa": "-301"}, "INVALID_INPUT"),
                                  ({"fan_outlet_stagnation_pressure_pa": ""}, "INSUFFICIENT_DATA")):
            with self.subTest(changes=changes):
                self.assertEqual(expected, self.evaluate("centrifugal_fan", CENTRIFUGAL | pair | changes).evaluation_status)

    def test_compressibility_requires_reported_factor_even_at_low_pressure(self):
        facts = CENTRIFUGAL | {"fan_compressibility_factor": "1"}
        result = self.evaluate("centrifugal_fan", facts)
        self.assertEqual("SUCCESS", result.evaluation_status)
        self.assertEqual({"value": "1", "source": "最高效率点设备技术资料"},
                         result.details["parameter_derivation"]["compressibility_factor"])
        result = self.evaluate("centrifugal_fan", facts | {"fan_compressibility_factor": ""})
        self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
        self.assertIn("压缩性修正系数", result.explanation)

    def test_gb1236_peak_inputs_determine_factor_density_and_grade(self):
        facts = CENTRIFUGAL | dict(fan_compressibility_factor="", fan_efficiency="",
                                   fan_peak_absolute_pa="101300", fan_peak_kappa="1.4",
                                   fan_peak_input_power_kw="2.97")
        result = self.evaluate("centrifugal_fan", facts)
        self.assertEqual("2级", result.grade)
        self.assertIn("0.99620381", result.explanation)
        density = self.evaluate("centrifugal_fan", facts | dict(
            fan_inlet_density_kg_m3="", fan_stagnation_kelvin="293.15", fan_gas_constant="287.05"))
        self.assertEqual("2级", density.grade)
        self.assertIn("Rw", density.details["parameter_derivation"]["inlet_density"]["source"])
        self.assertEqual("INVALID_INPUT", self.evaluate("centrifugal_fan", facts | {"fan_peak_kappa": "1"}).evaluation_status)
        external = dict(fan_motor="三相单速且低于6极", fan_peak_input_power_kw="2.97")
        result = self.evaluate("centrifugal_fan_external_rotor", facts | external)
        self.assertIn("叶轮机械输入功率", result.explanation)

    def test_old_inputs_are_accepted_only_when_no_new_evidence_is_supplied(self):
        legacy = dict(fan_use="一般用途", double_suction="否", inlet_box="否", size_number="2.5",
                      pressure_coefficient="1.35", specific_speed="50", fan_efficiency="61")
        self.assertEqual("1级", self.evaluate("centrifugal_fan", legacy).grade)
        partial = self.evaluate("centrifugal_fan", legacy | {"fan_shaft_speed_rpm": "1450", "_legacy_fan_input": "yes"})
        self.assertEqual("INSUFFICIENT_DATA", partial.evaluation_status)
        self.assertIsNone(partial.grade)
        multistage = self.evaluate("centrifugal_fan", CENTRIFUGAL | {"fan_single_stage": "否"})
        self.assertEqual("UNDETERMINED", multistage.details["decision_outcome"])
        self.assertIn("单级", multistage.explanation)

    def test_incomplete_legacy_workbook_names_the_original_missing_field(self):
        centrifugal = dict(fan_use="一般用途", double_suction="否", inlet_box="否", size_number="2.5",
                           fan_efficiency="61", _legacy_fan_input="yes")
        result = self.evaluate("centrifugal_fan", centrifugal)
        self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
        self.assertIn("请填写最高效率点压力系数", result.explanation)
        axial = dict(fan_use="一般用途", inlet_box="否", diffuser="否", variable_pitch="否", reversible="否",
                     size_number="6", fan_efficiency="76", _legacy_fan_input="yes")
        result = self.evaluate("axial_fan", axial)
        self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
        self.assertIn("请填写轮毂比", result.explanation)

    def test_table4_uses_exact_specific_speed_at_its_closed_boundary_and_unit_efficiency(self):
        facts = CENTRIFUGAL | dict(fan_motor="三相单速且低于6极", fan_nominal_impeller_diameter_mm="250",
                                   fan_tip_diameter_mm="250", fan_shaft_speed_rpm="500",
                                   fan_total_pressure_pa="58.87339441", fan_compressibility_factor="1",
                                   unit_efficiency="51")
        # 1.2 × pF/ρ = 2.77⁴ and q = 0.383645² give exactly ns = 50.
        for flow, limits, grade in (
            ("529.86054968999999999999999999999", ("51", "48", "35"), "1级"),
            ("529.86054969", ("51", "48", "35"), "1级"),
            ("529.86054969000000000000000000001", ("52", "49", "36"), "2级"),
        ):
            with self.subTest(flow=flow):
                result = self.evaluate("centrifugal_fan_external_rotor", facts | {"fan_inlet_flow_m3h": flow})
                self.assertEqual((grade, limits), (result.grade, result.thresholds))
                self.assertIn("机组效率", result.explanation)
                speed = result.details["parameter_derivation"]["approximations"]["specific_speed"]
                self.assertEqual(Decimal(50), Decimal(speed))

    def test_centrifugal_efficiency_uses_peak_impeller_power_and_total_flow(self):
        calculated = CENTRIFUGAL | {"fan_efficiency": "", "fan_peak_input_power_kw": "2.97"}
        for suction, limits in (("否", ("85", "80", "75")), ("是", ("83.00", "78.00", "70.00"))):
            with self.subTest(suction=suction):
                result = self.evaluate("centrifugal_fan", calculated | {"double_suction": suction})
                self.assertEqual(("2级", limits), (result.grade, result.thresholds))
                self.assertEqual("80", result.details["parameter_derivation"]["efficiency"]["value"])
                self.assertIn("同点资料计算效率约 80%", result.explanation)
        below = self.evaluate("centrifugal_fan", calculated | {"fan_peak_input_power_kw": "2.970000001"})
        self.assertEqual("3级", below.grade)
        direct = self.evaluate("centrifugal_fan", calculated | {"fan_efficiency": "85"})
        self.assertEqual("1级", direct.grade)
        self.assertNotIn("efficiency", direct.details["parameter_derivation"])
        invalid = self.evaluate("centrifugal_fan", calculated | {"fan_peak_input_power_kw": "1"})
        self.assertEqual("INVALID_INPUT", invalid.evaluation_status)
        self.assertIn("同点资料算得的效率", invalid.explanation)

    def test_table4_uses_peak_motor_input_power(self):
        pressure = Decimal("58.87339441")
        flow = Decimal("0.147183486025")
        power = flow * pressure / 500
        facts = CENTRIFUGAL | dict(fan_motor="三相单速且低于6极", fan_nominal_impeller_diameter_mm="250",
                                   fan_tip_diameter_mm="250", fan_shaft_speed_rpm="500",
                                   fan_total_pressure_pa=str(pressure), fan_inlet_flow_m3h=str(flow * 3600),
                                   fan_compressibility_factor="1", fan_peak_input_power_kw=str(power))
        result = self.evaluate("centrifugal_fan_external_rotor", facts)
        self.assertEqual("2级", result.grade)
        evidence = result.details["parameter_derivation"]["efficiency"]
        self.assertEqual(("unit_efficiency", "50"), (evidence["metric"], evidence["value"]))
        self.assertIn("Pe", evidence["formula"])

    def test_pressure_bands_can_differ_at_the_same_displayed_value(self):
        facts = CENTRIFUGAL | dict(fan_tip_diameter_mm="600", fan_shaft_speed_rpm="1000",
                                   fan_inlet_flow_m3h="4800", fan_compressibility_factor="1")
        for pressure, limits in (("532.9586376588253654169", ("86", "81", "72")),
                                 ("532.9586376588253654171", ("85", "80", "75"))):
            with self.subTest(pressure=pressure):
                result = self.evaluate("centrifugal_fan", facts | {"fan_total_pressure_pa": pressure})
                self.assertEqual(limits, result.thresholds)
                self.assertIn("压力系数约 0.45000000", result.explanation)

    def test_pressure_band_without_a_certain_comparison_returns_undetermined(self):
        with localcontext() as context:
            context.prec = 95
            pi_interval_midpoint = Decimal("3.141592653589793238462643383279502884197169399375105820974944592307816406286208995")
            pressure = str(54 * pi_interval_midpoint**2)
        facts = CENTRIFUGAL | dict(fan_shaft_speed_rpm="1000", fan_inlet_flow_m3h="4800",
                                   fan_compressibility_factor="1", fan_total_pressure_pa=pressure)
        result = self.evaluate("centrifugal_fan", facts)
        self.assertEqual("UNDETERMINED", result.details["decision_outcome"])
        self.assertIn("无法确认适用表行", result.explanation)

    def test_axial_uses_corresponding_diameters_at_the_hub_ratio_boundary(self):
        for diameter, limits in (("239.99999999999999999", ("76.00", "73.00", "63.00")),
                                 ("240", ("78.00", "75.00", "66.00"))):
            with self.subTest(diameter=diameter):
                result = self.evaluate("axial_fan", AXIAL | {"fan_hub_diameter_mm": diameter})
                self.assertEqual(limits, result.thresholds)
                self.assertEqual("轮毂出口", result.details["parameter_derivation"]["hub_ratio"]["section"])
        for contradiction in ({"size_number": "7"}, {"fan_hub_diameter_mm": "600"}):
            self.assertEqual("INVALID_INPUT", self.evaluate("axial_fan", AXIAL | contradiction).evaluation_status)
        self.assertEqual("INSUFFICIENT_DATA", self.evaluate("axial_fan", AXIAL | {"fan_hub_section": ""}).evaluation_status)

    def test_axial_hub_ratio_from_technical_data_does_not_require_diameters(self):
        supplied = {key: value for key, value in AXIAL.items()
                    if key not in {"fan_hub_section", "fan_hub_diameter_mm", "fan_axial_impeller_diameter_mm"}}
        supplied["hub_ratio"] = "0.4"
        direct = self.evaluate("axial_fan", supplied)
        calculated = self.evaluate("axial_fan", AXIAL)
        self.assertEqual((calculated.grade, calculated.thresholds), (direct.grade, direct.thresholds))
        self.assertEqual({"source": "设备技术资料", "value": "2/5"},
                         direct.details["parameter_derivation"]["hub_ratio"])
        previous = supplied | {"fan_nominal_impeller_diameter_mm": "", "size_number": "6",
                               "_legacy_fan_input": "yes"}
        self.assertEqual(direct.thresholds, self.evaluate("axial_fan", previous).thresholds)

    def test_axial_complete_hub_ratio_sources_are_compared_at_full_precision(self):
        consistent = self.evaluate("axial_fan", AXIAL | {"hub_ratio": "0.4"})
        self.assertEqual(("78.00", "75.00", "66.00"), consistent.thresholds)
        conflict = self.evaluate("axial_fan", AXIAL | {"hub_ratio": "0.39999999999999999999"})
        self.assertEqual("INVALID_INPUT", conflict.evaluation_status)
        self.assertIn("资料轮毂比与所填尺寸计算值不一致", conflict.explanation)
        invalid = self.evaluate("axial_fan", AXIAL | {"hub_ratio": "1"})
        self.assertEqual("INVALID_INPUT", invalid.evaluation_status)
        self.assertIn("轮毂比应小于1", invalid.explanation)

    def test_axial_fixed_threshold_paths_do_not_require_geometry(self):
        common = dict(fan_use="一般用途", inlet_box="否", diffuser="否", variable_pitch="是", fan_efficiency="90")
        self.assertEqual("1级", self.evaluate("axial_fan", common).grade)
        alternate = common | {"diffuser": "是", "variable_pitch": "否", "reversible": "否"}
        self.assertEqual("1级", self.evaluate("axial_fan", alternate).grade)
