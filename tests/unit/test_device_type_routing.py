from __future__ import annotations

import unittest

from equipeffi.application.services.motor_analysis_service import MotorAnalysisRequest
from equipeffi.composition import create_motor_analysis_service
from equipeffi.domain.evaluation.device_types import (
    PUBLIC_DEVICE_NAMES, PUBLIC_DEVICE_TYPES, profiles_for_public_type, resolve_device_type,
)


class DeviceTypeRoutingTests(unittest.TestCase):
    def test_registry_contains_fifteen_public_device_types(self):
        self.assertEqual(len(PUBLIC_DEVICE_TYPES), 15)
        self.assertEqual(PUBLIC_DEVICE_NAMES["motor"], "电动机")
        self.assertEqual(PUBLIC_DEVICE_NAMES["centrifugal_pump"], "离心泵")
        self.assertEqual(PUBLIC_DEVICE_NAMES["centrifugal_fan"], "离心通风机")
        self.assertEqual(PUBLIC_DEVICE_NAMES["axial_fan"], "轴流通风机")

    def test_gb18613_requires_explicit_standard_and_category(self):
        with self.assertRaisesRegex(ValueError, "明确选择"):
            resolve_device_type("motor", {
                "category": "三相异步电动机（一般用途）", "rated_voltage": "0.4"})
        routed = resolve_device_type("motor", {
            "standard_code": "GB 18613-2020", "category_id": "three_phase_induction"})
        self.assertEqual(routed.internal_device_type, "motor_lv")
        with self.assertRaisesRegex(ValueError, "明确选择标准"):
            resolve_device_type("motor", {"category_id": "three_phase_induction"})
        self.assertEqual(profiles_for_public_type("motor"), ("motor_lv", "motor_hv", "motor_pmsm"))

    def test_existing_high_voltage_and_pmsm_routes_remain_intact(self):
        self.assertEqual(resolve_device_type("motor", {
            "category": "变频调速永磁同步电动机", "rated_voltage": "0.38"}).internal_device_type,
            "motor_pmsm")
        self.assertEqual(resolve_device_type("motor", {
            "category": "高压三相异步电动机", "rated_voltage": "6"}).internal_device_type,
            "motor_hv")

    def test_pump_and_fan_profiles_route_without_ambiguity(self):
        self.assertEqual(resolve_device_type("centrifugal_pump", {
            "category": "单级单吸清水离心泵"}).internal_device_type, "pump_water")
        self.assertEqual(resolve_device_type("centrifugal_pump", {
            "category": "单级石油化工离心泵"}).internal_device_type, "pump_chemical")
        self.assertEqual(resolve_device_type("centrifugal_fan", {}).internal_device_type, "fan")
        self.assertEqual(resolve_device_type("axial_fan", {}).internal_device_type, "fan")

    def test_fan_type_rejects_conflicting_category(self):
        with self.assertRaises(ValueError):
            resolve_device_type("centrifugal_fan", {"category": "轴流通风机"})
        with self.assertRaises(ValueError):
            resolve_device_type("axial_fan", {"category": "离心通风机"})

    def test_gb18613_interpolation_compares_full_precision_and_names_the_source(self):
        service = create_motor_analysis_service(with_persistence=False)
        result = service.evaluate(MotorAnalysisRequest({
            "category_id": "three_phase_induction", "rated_voltage_kv": "0.38",
            "rated_frequency_hz": "50", "rated_output_power_kw": "0.14", "poles": "4",
            "measured_efficiency_pct": "71.43",
        }))
        self.assertEqual((result.evaluation_status, result.grade), ("SUCCESS", "3"))
        self.assertEqual(result.references["pack_id"], "gb18613_2020_v2")
        self.assertEqual(result.thresholds["grade_2"]["display_text"], "71.43")
        self.assertEqual(result.trace[0]["table_id"], "GB18613-T01")


if __name__ == "__main__":
    unittest.main()