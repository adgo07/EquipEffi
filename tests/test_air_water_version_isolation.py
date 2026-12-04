"""Verify current product routing and reject legacy data from another edition."""

from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest import TestCase

from equipeffi.application.services.extended_analysis import ExtendedRequest
from equipeffi.composition import create_extended_analysis_service, resolve_standard_code
from equipeffi.domain.common.enums import Conclusion
from equipeffi.domain.evaluation.evaluators.blower import BlowerEvaluator
from equipeffi.domain.evaluation.evaluators.fan import FanEvaluator
from equipeffi.domain.evaluation.evaluators.submersible import SubmersibleEvaluator
from equipeffi.infrastructure.standards.json_repository import JsonStandardRepository


ROOT = Path(__file__).resolve().parents[1]
AS_OF = date(2026, 12, 4)


class AirWaterVersionIsolationTests(TestCase):
    def setUp(self):
        self.compatibility_packs = JsonStandardRepository(ROOT)
        self.application = create_extended_analysis_service(with_persistence=False)

    def evaluate(self, profile, **facts):
        return self.application.evaluate(ExtendedRequest(dict(category_id=profile, **facts), AS_OF))

    def test_blower_2012_geometry_and_2026_flow_use_separate_standards(self):
        legacy = self.compatibility_packs.get_pack("blower")
        legacy_facts = dict(category="单级双支撑低速", impeller_width_mm="8.75",
                            impeller_diameter_mm="350", polytropic_efficiency="68")
        old = BlowerEvaluator().evaluate(legacy_facts, legacy)
        self.assertEqual(old.standard_reference["standard_code"], "GB 28381-2012")
        self.assertEqual(old.conclusion, Conclusion.LIMIT_VALUE)
        self.assertEqual(old.limits, {"限定值": Decimal("68.0"), "节能评价值": Decimal("72.0")})

        result = self.evaluate("blower_mechanical", medium_use="一般用途空气", inlet_flow="500",
                               discharge_pressure="30", polytropic_efficiency="82.10")
        self.assertEqual((result.standard_code, result.grade), ("GB 28381-2026", "1级"))
        self.assertIn("gb28381_2026/table_values.json", result.references["source_sha256"])
        legacy_only = self.evaluate("blower_mechanical", **legacy_facts)
        self.assertEqual((legacy_only.evaluation_status, legacy_only.grade), ("INSUFFICIENT_DATA", None))
        with self.assertRaisesRegex(ValueError, "GB 28381-2012"):
            resolve_standard_code("GB 28381-2012")
        with self.assertRaisesRegex(ValueError, "标准包版次不匹配"):
            BlowerEvaluator().evaluate(legacy_facts, legacy | {"standard_code": "GB 28381-2026"})

    def test_small_pump_2010_appendix_rejects_a_relabelled_product_pack(self):
        legacy = self.compatibility_packs.get_pack("submersible")
        facts = dict(category="小型潜水电泵", subtype="QX和Q", rated_power_kw="3",
                     pump_efficiency="60", efficiency_tolerance="2", flow_m3h="25",
                     specific_speed="120", pump_form="下泵式", motor_efficiency="80")
        appendices = legacy["product_standard_calculation"]
        old = SubmersibleEvaluator().evaluate(facts, legacy)
        self.assertIn("GB/T25409-2010", str(old.lookups))
        with self.assertRaisesRegex(ValueError, "GB/T 25409-2010"):
            SubmersibleEvaluator().evaluate(facts, legacy | {
                "product_standard_calculation": appendices | {"standard_code": "GB/T 25409-2025"},
            })

        current_facts = dict(pump_variant="QY", pump_model="QY20-40/4-4", rated_power="4",
                             specified_flow="20", specified_head="40", pump_unit_efficiency="51",
                             thrust_disc_sliding_bearing="否")
        current = self.evaluate("submersible_small", **current_facts, basis_standard_version="GB/T 25409-2025")
        self.assertIn("机组效率达到2级效率限值", current.explanation)
        self.assertIn("gbt25409_2025_small_pump_points.json", current.references["source_sha256"])

        modern = self.evaluate("submersible_small", **current_facts, basis_standard_version="GB/T 25409-2010")
        self.assertEqual((modern.evaluation_status, modern.grade, modern.thresholds), ("INSUFFICIENT_DATA", None, {}))
        self.assertIn("引用版次", modern.explanation)

    def test_fan_rejects_a_different_standard_and_keeps_product_lookup(self):
        legacy = self.compatibility_packs.get_pack("fan")
        with self.assertRaisesRegex(ValueError, "标准包版次不匹配"):
            FanEvaluator().evaluate({}, legacy | {"standard_code": "GB/T 19761-2020"})

        result = self.evaluate("centrifugal_fan", fan_use="一般用途", double_suction="否", inlet_box="否",
                               size_number="2.5", pressure_coefficient="1.35", specific_speed="50",
                               fan_efficiency="61")
        self.assertEqual((result.standard_code, result.grade), ("GB 19761-2020", "1级"))
        self.assertIn("gb19761_2020/data/table_values.json", result.references["source_sha256"])
