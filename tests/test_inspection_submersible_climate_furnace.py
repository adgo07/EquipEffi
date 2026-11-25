"""设备监察台账脱敏用例；保留原始指标名称、单位、缺项与产品标准版次。"""
from datetime import date
import unittest

from equipeffi.application.services.extended_analysis import ExtendedRequest
from equipeffi.composition import create_extended_analysis_service


class InspectionSubmersibleClimateFurnaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_extended_analysis_service(with_persistence=False)

    def evaluate(self, profile, **facts):
        return self.app.evaluate(ExtendedRequest({"category_id": profile, **facts}, date(2026, 11, 25)))

    def test_1_1_kw_sewage_pump_motor_ledger_does_not_certify_pump_grade(self):
        # Two 50WQ/E10-16-1.1-Y-PJ units. Motor speed is 2825 r/min.
        # Motor ledger records a class 2 and a dated GB/T 24674-2009 reference,
        # but no pump-unit efficiency, impeller type or confirmed prescribed point.
        result = self.evaluate("submersible_sewage", rated_power="1.1", pump_supply_voltage="380",
                               pump_supply_frequency="50", basis_standard_version="GB/T 24674-2009")
        self.assertEqual(result.evaluation_status, "INSUFFICIENT_DATA")
        self.assertIsNone(result.grade)
        # Even with a separately confirmed impeller and performance, the dated
        # reference must not silently turn into a GB/T 24674-2021 guarantee.
        supplied = self.evaluate("submersible_sewage", pump_variant="其他式", rated_power="1.1",
                                 basis_standard_version="GB/T 24674-2009", specified_unit_efficiency="60",
                                 pump_unit_efficiency="90", specified_head="16", head_at_rated_flow="16")
        self.assertEqual(supplied.evaluation_status, "INSUFFICIENT_DATA")
        self.assertIn("版次", supplied.explanation)

    def test_ordinary_2400_w_unit_is_out_of_scope_even_with_missing_pressure(self):
        # A 2.4 kW row is marked wind-cooled cooling-only. Its source grade column
        # says 3, and neither that nor a generic W/W coefficient establishes SEER.
        for capacity in ("2400", "6999.99"):
            with self.subTest(capacity=capacity):
                result = self.evaluate("unitary_ac", category="普通风冷单冷", cooling_capacity_w=capacity)
                self.assertEqual(result.evaluation_status, "OUT_OF_STANDARD_SCOPE")
                self.assertIsNone(result.grade)
        included = self.evaluate("unitary_ac", category="普通风冷单冷", cooling_capacity_w="7000")
        self.assertEqual(included.evaluation_status, "INSUFFICIENT_DATA")
        out = self.evaluate("unitary_ac", category="普通风冷单冷", static_pressure_pa="1")
        self.assertEqual(out.evaluation_status, "OUT_OF_STANDARD_SCOPE")

    def test_generic_w_per_w_performance_is_not_the_annual_efficiency_metric(self):
        # A RF12WQ unit lists 12 kW and 2.85 in a column headed 性能系数 W/W.
        # Its spreadsheet row gives neither SEER nor static pressure. A source grade of 3
        # cannot supply either input. If pressure is confirmed the SEER remains missing.
        r = self.evaluate("unitary_ac", category="普通风冷单冷", cooling_capacity_w=12000)
        self.assertEqual(r.evaluation_status, "INSUFFICIENT_DATA")
        r = self.evaluate("unitary_ac", category="普通风冷单冷", cooling_capacity_w=12000,
                          static_pressure_pa=0, cop="2.85")
        self.assertEqual(r.evaluation_status, "INSUFFICIENT_DATA")
        self.assertIn("SEER", r.explanation)

    def test_real_multisplit_nameplates_separate_apf_from_iplv_and_old_ledger_grade(self):
        # GB 21454—2021 Table 2. The photographed labels explicitly identify APF,
        # rated cooling capacity and a heating mode. The two MDV plates also show
        # IPLV(C) 8.30 and 9.50 respectively; those figures are not APF.
        for capacity, apf, expected in (
            (90000, "4.45", "1级"), (28000, "4.75", "2级"), (56000, "4.75", "1级")
        ):
            with self.subTest(capacity=capacity):
                r = self.evaluate("multi_split_ac", category="风冷热泵", cooling_capacity_w=capacity, apf=apf)
                self.assertEqual((r.evaluation_status, r.grade), ("SUCCESS", expected))

    def test_unitary_plate_and_ledger_disagree_on_which_metric_was_printed(self):
        # The RF12WQ plate has both cooling (12010 W) and heating, and explicitly
        # prints annual performance 2.85. Static pressure is not readable; no
        # unconditional grade for this unit. Compare only after supplying 0 Pa.
        facts = dict(category="普通风冷热泵", cooling_capacity_w=12010, apf="2.85")
        self.assertEqual(self.evaluate("unitary_ac", **facts).evaluation_status, "INSUFFICIENT_DATA")
        # Table 1 row 3 gives APF thresholds 3.50, 3.10, 2.70.
        self.assertEqual(self.evaluate("unitary_ac", **facts, static_pressure_pa=0).ui_conclusion, "3级")

    def test_box_resistance_furnace_model_alone_is_insufficient_for_table12(self):
        # SK-2-3 is named a box resistance furnace, with "/" in technical columns.
        # The model and laboratory location cannot establish rated power or loss ratio.
        r = self.evaluate("furnace_idle_loss", furnace="箱式炉")
        self.assertEqual(r.evaluation_status, "INSUFFICIENT_DATA")
        self.assertIsNone(r.grade)
