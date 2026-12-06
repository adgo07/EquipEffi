"""验证正式评价使用选定标准，并校验旧版数据能否适用。"""

from datetime import date
from unittest import TestCase

from equipeffi.application.services.extended_analysis import ExtendedRequest
from equipeffi.composition import create_extended_analysis_service, resolve_standard_code


AS_OF = date(2026, 12, 4)


class AirWaterVersionIsolationTests(TestCase):
    def setUp(self):
        self.application = create_extended_analysis_service(with_persistence=False)

    def evaluate(self, profile, **facts):
        return self.application.evaluate(ExtendedRequest(dict(category_id=profile, **facts), AS_OF))

    def test_blower_2026_flow_cannot_use_2012_geometry_inputs(self):
        legacy_facts = dict(category="单级双支撑低速", impeller_width_mm="8.75",
                            impeller_diameter_mm="350", polytropic_efficiency="68")
        result = self.evaluate("blower_mechanical", medium_use="一般用途空气", inlet_flow="500",
                               discharge_pressure="30", polytropic_efficiency="82.10")
        self.assertEqual((result.standard_code, result.grade), ("GB 28381-2026", "1级"))
        self.assertIn("gb28381_2026/table_values.json", result.references["source_sha256"])
        legacy_only = self.evaluate("blower_mechanical", **legacy_facts)
        self.assertEqual((legacy_only.evaluation_status, legacy_only.grade), ("INSUFFICIENT_DATA", None))
        with self.assertRaisesRegex(ValueError, "GB 28381-2012"):
            resolve_standard_code("GB 28381-2012")

    def test_small_pump_requires_2025_reference_edition(self):
        current_facts = dict(pump_variant="QY", pump_model="QY20-40/4-4", rated_power="4",
                             specified_flow="20", specified_head="40", pump_unit_efficiency="51",
                             thrust_disc_sliding_bearing="否")
        current = self.evaluate("submersible_small", **current_facts, basis_standard_version="GB/T 25409-2025")
        self.assertIn("机组效率达到2级效率限值", current.explanation)
        self.assertIn("gbt25409_2025_small_pump_points.json", current.references["source_sha256"])

        old_basis = self.evaluate("submersible_small", **current_facts, basis_standard_version="GB/T 25409-2010")
        self.assertEqual((old_basis.evaluation_status, old_basis.grade, old_basis.thresholds), ("INSUFFICIENT_DATA", None, {}))
        self.assertIn("引用版次", old_basis.explanation)

    def test_fan_keeps_product_lookup_for_2020_edition(self):
        result = self.evaluate("centrifugal_fan", fan_use="一般用途", double_suction="否", inlet_box="否",
                               size_number="2.5", pressure_coefficient="1.35", specific_speed="50",
                               fan_efficiency="61")
        self.assertEqual((result.standard_code, result.grade), ("GB 19761-2020", "1级"))
        self.assertIn("gb19761_2020/data/table_values.json", result.references["source_sha256"])
