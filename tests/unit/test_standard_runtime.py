from contextlib import redirect_stdout
from copy import deepcopy
from datetime import date
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from equipeffi.application.services.extended_analysis import ExtendedRequest
from equipeffi.application.services.motor_analysis_service import MotorAnalysisRequest
from equipeffi.application.services.transformer_analysis_service import TransformerAnalysisRequest
from equipeffi.composition import create_batch_evaluation_service, create_standard_runtime
from equipeffi.entrypoint import main
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths


class StandardRuntimeTests(unittest.TestCase):
    def test_each_registered_standard_can_be_used_on_its_own(self):
        standards = (
            "GB 19762-2025", "GB 20052-2024", "GB 18613-2020", "GB 30254-2024",
            "GB 30253-2024", "GB 19153-2019", "GB 24500-2020", "GB 19761-2020",
            "GB 28381-2026", "GB 32030-2022", "GB 19576-2019", "GB 37479-2019",
            "GB 21454-2021", "GB 29541-2013", "GB 19577-2024", "GB/T 36561-2018",
        )
        for code in standards:
            with self.subTest(code=code):
                runtime = create_standard_runtime(standards=code, with_persistence=False)
                self.assertTrue(runtime.ready, runtime.capability_for(code).reason)
                self.assertEqual({item.display_code for item in runtime.capabilities if item.available}, {code})
                self.assertEqual(runtime.capability_for(code).support_status,
                                 "IMPLEMENTED" if code == "GB 24500-2020" else "SUPPORTED")
                runtime.service_for(code)
                if runtime.extended:
                    self.assertEqual({profile["standard"] for profile in runtime.extended.profiles.values()}, {code})

    def test_shared_climate_pack_fault_only_disables_the_affected_standard(self):
        from equipeffi.domain.devices.extended import reference_data

        original_data = reference_data._shared_data
        tables, digest = original_data("climate_candidate.json")
        changed = deepcopy(tables)
        changed["heat_pump_chiller"].clear()
        reference_data.load_standard_section.cache_clear()
        self.addCleanup(reference_data.load_standard_section.cache_clear)
        with patch.object(reference_data, "_shared_data", return_value=(changed, digest)):
            runtime = create_standard_runtime(standards=("GB19577", "GB19576"), with_persistence=False)
            self.assertFalse(runtime.ready)
            self.assertIn("分区完整性检查失败", runtime.capability_for("GB19577").reason)
            service = runtime.service_for("GB19576")
            result = service.evaluate(ExtendedRequest({
                "category_id": "unitary_ac", "category": "普通风冷单冷",
                "static_pressure_pa": "0", "cooling_capacity_w": "7000", "seer": "4.49",
            }, date(2026, 11, 28)))
            self.assertEqual(result.ui_conclusion, "2级")
            rejected = service.evaluate(ExtendedRequest({"category_id": "heat_pump_chiller"}, date(2026, 11, 28)))
            self.assertEqual(rejected.evaluation_status, "INVALID_INPUT")

    def test_fan_can_assemble_when_submersible_reference_is_missing(self):
        from equipeffi.domain.devices.extended import air_water

        with patch.object(air_water, "load_standard_data", side_effect=FileNotFoundError("潜水泵附表")) as load:
            fan_only = create_standard_runtime(standards="GB19761", with_persistence=False)
            self.assertTrue(fan_only.ready)
            load.assert_not_called()
            runtime = create_standard_runtime(standards=("GB32030", "GB19761"), with_persistence=False)
        self.assertFalse(runtime.capability_for("GB32030").available)
        self.assertIn("潜水泵附表", runtime.capability_for("GB32030").reason)
        self.assertTrue(runtime.capability_for("GB19761").available)

    def test_transformer_only_records_can_be_reopened_with_other_standards_selected(self):
        with TemporaryDirectory() as directory, patch(
            "equipeffi.composition._create_standard_repository"
        ) as pump, patch(
            "equipeffi.infrastructure.standards.motor_repository.load_motor_pack"
        ) as motor:
            paths = AppDataPaths(Path(directory))
            runtime = create_standard_runtime(paths=paths, standards="GB20052—2024")
            pump.assert_not_called()
            motor.assert_not_called()
            self.assertTrue(runtime.ready)
            service = runtime.service_for("GB20052")
            outcome = service.analyze_and_record(TransformerAnalysisRequest({
                "category_id": "GB20052-T03", "capacity_kva": "3150",
                "no_load_loss_w": "1700", "load_loss_w": "20700",
            }))
            self.assertEqual(outcome.result.ui_conclusion, "1级")
            self.assertEqual(outcome.record_status, "SAVED")
            self.assertEqual(runtime.records.open_record(outcome.record.record_id), outcome.record)

            other_runtime = create_standard_runtime(paths=paths, standards=("GB19153-2019",))
            self.assertIsNone(other_runtime.transformer)
            self.assertEqual(other_runtime.records.search_records().total, 1)
            self.assertEqual(other_runtime.records.open_record(outcome.record.record_id), outcome.record)

    def test_low_voltage_only_skips_other_motor_pack_loads(self):
        with patch("equipeffi.infrastructure.standards.motor_hv_repository.load_motor_hv_pack") as hv, patch(
            "equipeffi.infrastructure.standards.motor_pmsm_repository.load_motor_pmsm_pack"
        ) as pmsm:
            runtime = create_standard_runtime(standards=("GB 18613-2020",), with_persistence=False)
        hv.assert_not_called()
        pmsm.assert_not_called()
        self.assertTrue(runtime.ready)
        self.assertEqual([item["standard_code"] for item in runtime.motor.standard_overviews()],
                         ["GB 18613-2020"])
        service = runtime.service_for("GB18613")
        request = MotorAnalysisRequest({
            "category_id": "three_phase_induction", "rated_output_power_kw": "0.14",
            "rated_voltage_kv": "0.38", "rated_frequency_hz": "50", "poles": "4",
            "measured_efficiency_pct": "71.43",
        })
        self.assertEqual(service.evaluate(request).ui_conclusion, "3级")
        self.assertEqual(runtime.motor.evaluate(request).as_snapshot(), service.evaluate(request).as_snapshot())
        with self.assertRaisesRegex(RuntimeError, "GB 30254-2024.*未启用"):
            runtime.service_for("GB30254")

    def test_broken_selected_pack_reports_its_failure_without_stopping_other_standards(self):
        with patch("equipeffi.infrastructure.standards.motor_hv_repository.load_motor_hv_pack",
                   side_effect=ValueError("完整性校验失败")):
            runtime = create_standard_runtime(standards=("GB30254", "GB18613", "GB20052"),
                                              with_persistence=False)
        self.assertFalse(runtime.ready)
        failed = runtime.capability_for("GB30254-2024")
        self.assertTrue(failed.enabled)
        self.assertFalse(failed.available)
        self.assertEqual(failed.support_status, "SUPPORTED")
        self.assertIn("完整性校验失败", failed.reason)
        self.assertTrue(runtime.capability_for("GB18613").available)
        self.assertTrue(runtime.capability_for("GB20052").available)
        self.assertIsNone(runtime.motor.high_voltage)
        with self.assertRaisesRegex(ValueError, "GB 30254-2024"):
            runtime.motor.evaluate(MotorAnalysisRequest(
                {"category_id": "gb30254_cage_induction"}, standard_code="GB 30254-2024"))

    def test_motor_diagnostics_identify_partial_failure(self):
        from equipeffi.entrypoint import _runtime_status

        with patch("equipeffi.infrastructure.standards.motor_hv_repository.load_motor_hv_pack",
                   side_effect=ValueError("完整性校验失败")):
            status = _runtime_status(standards=("GB30254", "GB18613"), core_only=True)
        self.assertFalse(status["ready"])
        self.assertTrue(status["motor"]["available"])
        self.assertIn("GB 30254-2024", status["motor"]["error"])
        self.assertNotIn("GB 18613", status["motor"]["error"])

    def test_offline_capabilities_are_detached_and_serializable(self):
        runtime = create_standard_runtime(with_persistence=False)
        snapshot = runtime.capability_snapshot()
        decoded = json.loads(json.dumps(snapshot, allow_nan=False))
        self.assertEqual(len(decoded), 16)
        self.assertEqual([item["standard_code"] for item in decoded if item["support_status"] == "IMPLEMENTED"],
                         ["GB 24500-2020"])
        pump = next(item for item in snapshot if item["device"] == "pump")
        pump["scopes"][0]["pack_id"] = None
        self.assertTrue(runtime.capability_for("GB19762").overview["scopes"][0]["pack_id"])

    def test_all_offline_services_work_without_desktop_excel_or_database(self):
        program = """
import sys
for module in ("PySide6", "openpyxl", "sqlite3", "equipeffi.presentation",
               "equipeffi.infrastructure.excel", "equipeffi.infrastructure.persistence"):
    sys.modules[module] = None
from equipeffi.composition import create_standard_runtime
runtime = create_standard_runtime(with_persistence=False, motor_candidate=True)
for item in runtime.capability_snapshot():
    runtime.service_for(item["standard_code"])
"""
        subprocess.run([sys.executable, "-c", program], check=True)

    def test_core_only_status_runs_without_qt_or_excel_imports(self):
        program = """
import importlib.abc
import sys

class NoAdapters(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.startswith(("PySide6", "openpyxl", "equipeffi.infrastructure.excel",
                                "equipeffi.presentation", "equipeffi.infrastructure.standards.motor_hv_repository",
                                "equipeffi.infrastructure.standards.motor_pmsm_repository")):
            raise AssertionError(fullname)

sys.meta_path.insert(0, NoAdapters())
from equipeffi.entrypoint import main
raise SystemExit(main(["--status", "--core-only", "--standard", "GB18613-2020"]))
"""
        child = subprocess.run([sys.executable, "-c", program], encoding="utf-8",
                               env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                               capture_output=True, check=True)
        status = json.loads(child.stdout)
        self.assertTrue(status["ready"])
        self.assertNotIn("desktop", status)
        self.assertNotIn("template", status)
        self.assertEqual([item["standard_code"] for item in status["standards"] if item["available"]],
                         ["GB 18613-2020"])

    def test_compressor_only_uses_template_containing_compressor(self):
        with TemporaryDirectory() as directory:
            paths = AppDataPaths(Path(directory))
            batch = create_batch_evaluation_service(paths=paths, standards=("GB19153-2019",))
            self.assertEqual(batch.template_identity["template_version"], "V6.10")
            self.assertIsNone(batch.motor)
            self.assertIsNotNone(batch.compressor)

        output = StringIO()
        with redirect_stdout(output):
            main(["--status", "--standard", "GB19153-2019"])
        status = json.loads(output.getvalue())
        self.assertEqual(status["template"]["template_version"], "V6.10")
        self.assertTrue(status["compressor"]["available"])
        self.assertFalse(status["motor"]["enabled"])

    def test_qt_launch_accepts_same_standard_selection(self):
        with patch("equipeffi.composition.launch_qt", return_value=0) as launch:
            self.assertEqual(main(["--qt", "--standard", "GB20052-2024"]), 0)
        launch.assert_called_once_with(standards=("GB 20052-2024",))
