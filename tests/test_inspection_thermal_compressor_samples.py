"""设备监察台账的脱敏参数回归，限值由标准原页独立核对。"""
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from equipeffi.application.services.compressor_analysis_service import CompressorAnalysisRequest
from equipeffi.application.services.extended_analysis import ExtendedRequest
from equipeffi.composition import (
    create_compressor_analysis_service,
    create_extended_analysis_service,
)
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths


class InspectionThermalCompressorSamplesTests(unittest.TestCase):
    def setUp(self):
        sandbox = TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.paths = AppDataPaths(Path(sandbox.name))
        self.evaluation_date = date(2026, 11, 25)

    def test_liquid_cooled_rotary_compressor_meets_second_grade_at_equality(self):
        service = create_compressor_analysis_service(paths=self.paths)
        outcome = service.analyze_and_record(
            CompressorAnalysisRequest(
                {
                    "category_id": "oil_injected_rotary",
                    "rated_motor_output_power_kw": "250",
                    "rated_discharge_pressure_mpa": "1",
                    "cooling_method": "LIQUID",
                    "specific_power_kw_per_m3_min": "6.9",
                },
                self.evaluation_date,
            )
        )

        # GB 19153—2019 表1续表印刷第5页，250 kW / 1.0 MPa 液冷列。
        self.assertEqual(outcome.result.evaluation_status, "SUCCESS")
        self.assertEqual(outcome.result.ui_conclusion, "2级")
        for rank, value, cell in (
            (1, "6.3", "表1!G735"),
            (2, "6.9", "表1!G747"),
            (3, "7.7", "表1!G759"),
        ):
            with self.subTest(rank=rank):
                threshold = outcome.result.thresholds[f"grade_{rank}"]
                self.assertEqual((threshold["value"], threshold["source_cell"]), (value, cell))
        self.assertEqual(outcome.record_status, "SAVED")
        self.assertEqual(outcome.record.grade, "2")

    def test_missing_specific_power_is_reported_without_a_record(self):
        service = create_compressor_analysis_service(paths=self.paths)
        outcome = service.analyze_and_record(
            CompressorAnalysisRequest(
                {
                    "category_id": "oil_injected_rotary",
                    "rated_motor_output_power_kw": "315",
                    "rated_discharge_pressure_mpa": "1",
                    "cooling_method": "LIQUID",
                },
                self.evaluation_date,
            )
        )

        # 台账有容积流量，但 GB 19153—2019 机组比功率需用机组输入功率。
        self.assertEqual(outcome.result.evaluation_status, "INVALID_INPUT")
        self.assertEqual(outcome.result.missing_fields, ("specific_power_kw_per_m3_min",))
        self.assertIsNone(outcome.result.grade)
        self.assertEqual(outcome.record_status, "NOT_ELIGIBLE")
        self.assertIsNone(outcome.record)

    def test_centrifugal_compressor_is_outside_volumetric_standard(self):
        service = create_compressor_analysis_service(paths=self.paths)
        outcome = service.analyze_and_record(
            CompressorAnalysisRequest(
                {
                    "category_id": "OTHER_CATEGORY",
                    "rated_motor_output_power_kw": "6600",
                    "rated_discharge_pressure_mpa": "0.521",
                    "cooling_method": "LIQUID",
                },
                self.evaluation_date,
            )
        )

        # GB 19153—2019 第1章限于列明的容积式空压机。
        self.assertEqual(outcome.result.evaluation_status, "OUT_OF_STANDARD_SCOPE")
        self.assertEqual(outcome.result.reason_codes, ("OTHER_CATEGORY",))
        self.assertIsNone(outcome.result.grade)
        self.assertEqual(outcome.record_status, "SAVED")

    def test_water_cooled_chiller_needs_product_category_and_metric_basis(self):
        service = create_extended_analysis_service(paths=self.paths)
        result, record_id = service.analyze_and_record(
            ExtendedRequest(
                {"category_id": "heat_pump_chiller", "cooling_capacity_kw": "1176"},
                self.evaluation_date,
            )
        )

        # GB 19577—2024 §4.2及表1、2按产品用途与考核通道选择指标。
        # 台账只给螺杆式、液冷和未区分标称或实测的COP，未提供IPLV或产品用途。
        self.assertEqual(result.standard_code, "GB 19577-2024")
        self.assertEqual(result.evaluation_status, "INSUFFICIENT_DATA")
        self.assertIn("产品型式", result.explanation)
        self.assertIsNone(result.grade)
        self.assertFalse(result.thresholds)
        self.assertTrue(record_id)


if __name__ == "__main__":
    unittest.main()
