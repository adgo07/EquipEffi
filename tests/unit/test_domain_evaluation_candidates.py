from __future__ import annotations

import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from equipeffi.domain.common.enums import ComparisonDirection, EliminationScope
from equipeffi.application.services.motor_analysis_service import MotorAnalysisRequest, MotorAnalysisService
from equipeffi.domain.devices.motor.calculator import Gb18613MotorCalculator
from equipeffi.infrastructure.standards.motor_repository import load_motor_pack
from equipeffi.domain.evaluation.decimal_math import bracket, linear_interpolate
from equipeffi.domain.evaluation.elimination import EliminationMatcher
from equipeffi.domain.evaluation.grading import grade_three
from equipeffi.infrastructure.standards.json_repository import JsonStandardRepository, StandardPackError

ROOT = Path(__file__).resolve().parents[2]


class DomainEvaluationCandidateTests(unittest.TestCase):
    def test_decimal_interpolation_forbids_extrapolation_and_non_finite_values(self):
        value, factor = linear_interpolate(5, 0, 0, 10, 100)
        self.assertEqual((value, str(factor)), (50, "0.5"))
        with self.assertRaises(ValueError):
            bracket([{"x": 0}, {"x": 10}], "x", 11)
        for value in ("NaN", "Infinity", Decimal("NaN"), Decimal("sNaN"), Decimal("Infinity"), Decimal("-Infinity")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                linear_interpolate(value, 0, 0, 1, 1)
            with self.subTest(value=value), self.assertRaises(ValueError):
                grade_three(value, (90, 80, 70), ComparisonDirection.GREATER_OR_EQUAL)

    def test_motor_percentage_candidate_results(self):
        pack, digest = load_motor_pack()
        service = MotorAnalysisService(
            pack, Gb18613MotorCalculator(), pack_sha256=digest)
        values = {
            "category_id": "three_phase_induction",
            "rated_output_power_kw": "7.5",
            "rated_voltage_kv": "0.38",
            "rated_frequency_hz": "50",
            "poles": "4",
            "measured_efficiency_pct": "98",
        }
        result = service.evaluate(MotorAnalysisRequest(values))
        self.assertEqual(result.evaluation_status, "SUCCESS")
        self.assertEqual((result.grade, result.ui_conclusion), ("1", "1级"))
        self.assertEqual(result.raw_values["measured_efficiency_pct"], "98")

        fractional = service.evaluate(MotorAnalysisRequest(
            dict(values, measured_efficiency_pct="0.98")))
        self.assertEqual(fractional.evaluation_status, "INVALID_INPUT")
        self.assertEqual(fractional.invalid_fields, ("measured_efficiency_pct",))

        legacy_fields = service.evaluate(MotorAnalysisRequest({
            "category_id": "three_phase_induction", "rated_power_kw": "7.5",
            "rated_voltage_kv": "0.38", "rated_frequency_hz": "50",
            "poles": "4", "rated_efficiency": "98",
        }))
        self.assertEqual(legacy_fields.evaluation_status, "INSUFFICIENT_DATA")
        self.assertEqual(legacy_fields.missing_fields, ("rated_output_power_kw",))
        self.assertIsNone(legacy_fields.grade)

        legacy_label = service.evaluate(MotorAnalysisRequest({
            "category": "三相异步电动机（一般用途）", "rated_power_kw": "7.5",
            "rated_voltage_v": 380, "rated_frequency_hz": "50",
            "poles": 4, "rated_efficiency": "98",
        }))
        self.assertEqual(legacy_label.evaluation_status, "INVALID_INPUT")
        self.assertEqual(legacy_label.invalid_fields, ("category_id",))
        self.assertIn("INPUT_INVALID", legacy_label.reason_codes)

    def test_old_pmsm_pack_is_rejected_and_standard_files_are_packaged(self):
        manifest_path = ROOT / "src/equipeffi/standard_manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        entry = next(item for item in manifest["packs"] if item["device_type"] == "motor_pmsm")
        entry["pack_id"] = "old"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "manifest.json"
            path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(StandardPackError):
                JsonStandardRepository(ROOT, manifest=path).get_pack("motor_pmsm")
        base = ROOT / "src/equipeffi"
        for item in manifest["packs"]:
            source = (base / item["source"]).resolve()
            with self.subTest(device_type=item["device_type"]):
                self.assertTrue(source.is_file(), source)
                self.assertEqual(source.suffix, ".json")
                self.assertTrue(str(source).startswith(str(base.resolve())))

    def test_industry_elimination_matcher_preserves_controlled_motor_conditions(self):
        matcher = EliminationMatcher()
        scope = EliminationScope.INDUSTRY_ONLY
        missing = matcher.match("motor_lv", {"model": "YBF160M-4"}, scope)
        self.assertTrue(missing.possible)
        self.assertIn("frame_size_mm", missing.detail["missing_conditions"])
        hit = matcher.match("motor_lv", {"model": "YBF160M-4", "frame_size_mm": 160,
                                         "rated_voltage": 0.38}, scope)
        self.assertTrue(hit.matched)
        self.assertTrue(matcher.match("motor_lv", {"model": "YB160M-4", "frame_size_mm": 160,
                                                     "rated_voltage_v": "380/660"}, scope).matched)
        self.assertTrue(matcher.match("motor_lv", {"model": "YB160M-4", "frame_size_mm": 160,
                                                     "rated_voltage_v": "0.38/0.66kV"}, scope).matched)
        self.assertFalse(matcher.match("motor_lv", {"model": "YB2-160M-4", "frame_size_mm": 160,
                                                      "rated_voltage_v": 380}, scope).matched)
        self.assertFalse(matcher.match("motor_lv", {"model": "YBF180M-4", "frame_size_mm": 180,
                                                      "rated_voltage_v": 380}, scope).matched)
        self.assertFalse(matcher.match("pump_water", {"model": "BLA-100"}, scope).matched)

    def test_user_supplied_industry_rules_keep_controlled_entry_ids(self):
        matcher = EliminationMatcher()
        cases = (
            ("motor_lv", {"model": "YB160M-4", "frame_size_mm": 160, "rated_voltage_v": 660}, "IND2024-MOTOR-YB"),
            ("motor_lv", {"model": "YBF160M-4", "frame_size_mm": 160, "rated_voltage_v": 380}, "IND2024-MOTOR-YBF"),
            ("motor_lv", {"model": "YBK355M-4", "frame_size_mm": 355, "rated_voltage_v": "660/1140"}, "IND2024-MOTOR-YBK"),
            ("pump_water", {"model": "B-100"}, "IND2024-PUMP-BA"),
            ("pump_chemical", {"model": "F-100"}, "IND2024-PUMP-F"),
            ("pump_water", {"model": "JD-100"}, "IND2024-PUMP-JD"),
            ("compressor", {"model": "3W-0.9/7"}, "IND2024-COMPRESSOR-3W"),
            ("pump_water", {"model": "GC-8"}, "IND2024-PUMP-BOILER-FEED"),
            ("pump_water", {"model": "DG270-140"}, "IND2024-PUMP-BOILER-FEED"),
            ("boiler", {"model": "BOILER-1", "category": "燃煤固定炉排锅炉"}, "IND2024-BOILER-FIXED-GRATE"),
            ("compressor", {"model": "L-10/7"}, "IND2024-COMPRESSOR-L10"),
            ("fan", {"model": "8-18-11", "category": "离心通风机"}, "IND2024-FAN-HIGH-PRESSURE"),
            ("boiler", {"model": "BOILER-2", "fuel": "煤", "evaporation_tph": 10}, "IND2024-BOILER-COAL-10T"),
            ("boiler", {"model": "BOILER-3", "fuel": "生物质成型燃料", "evaporation_tph": 2}, "IND2024-BOILER-BIOMASS-2T"),
        )
        for device_type, values, expected in cases:
            with self.subTest(expected=expected):
                decision = matcher.match(device_type, values, EliminationScope.INDUSTRY_ONLY)
                self.assertTrue(decision.matched, decision.detail)
                self.assertEqual(decision.detail["entry_id"], expected)

    def test_catalog_entries_and_year_voltage_boundaries_remain_exact(self):
        matcher = EliminationMatcher()
        self.assertGreaterEqual(len(matcher.entries), 110)
        self.assertEqual({item.batch for item in matcher.entries if item.batch},
                         {"第一批", "第二批", "第三批", "第四批"})
        self.assertTrue(any(not item.batch for item in matcher.entries))
        scope = EliminationScope.MOTOR_BATCHES_1_4
        self.assertTrue(matcher.match("transformer", {"model": "S9-100"}, scope).possible)
        self.assertTrue(matcher.match("transformer", {"model": "S9-100", "production_year": 1997}, scope).matched)
        self.assertFalse(matcher.match("transformer", {"model": "S9-100", "production_year": 1998}, scope).matched)
        self.assertTrue(matcher.match("motor_hv", {"model": "JK133-2", "rated_voltage_v": 6000}, scope).matched)
        newer = matcher.match("motor_lv", {"model": "Y2-80M1-2", "production_year": 2004}, scope)
        self.assertFalse(newer.matched or newer.possible)
        self.assertFalse(matcher.match("transformer", {"model": "S8X-100"}, scope).matched)


if __name__ == "__main__":
    unittest.main()
