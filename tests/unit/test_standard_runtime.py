from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from equipeffi.application.services.motor_analysis_service import MotorAnalysisRequest
from equipeffi.application.services.transformer_analysis_service import TransformerAnalysisRequest
from equipeffi.composition import create_batch_evaluation_service, create_standard_runtime
from equipeffi.entrypoint import main
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths


class StandardRuntimeTests(unittest.TestCase):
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
        self.assertEqual(failed.support_status, "IMPLEMENTED")
        self.assertIn("完整性校验失败", failed.reason)
        self.assertTrue(runtime.capability_for("GB18613").available)
        self.assertTrue(runtime.capability_for("GB20052").available)
        self.assertIsNone(runtime.motor.high_voltage)
        with self.assertRaisesRegex(ValueError, "GB 30254-2024"):
            runtime.motor.evaluate(MotorAnalysisRequest(
                {"category_id": "gb30254_cage_induction"}, standard_code="GB 30254-2024"))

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
            self.assertEqual(batch.template_identity["template_version"], "V6.6")
            self.assertIsNone(batch.motor)
            self.assertIsNotNone(batch.compressor)

        output = StringIO()
        with redirect_stdout(output):
            main(["--status", "--standard", "GB19153-2019"])
        status = json.loads(output.getvalue())
        self.assertEqual(status["template"]["template_version"], "V6.6")
        self.assertTrue(status["compressor"]["available"])
        self.assertFalse(status["motor"]["enabled"])

    def test_qt_launch_accepts_same_standard_selection(self):
        with patch("equipeffi.composition.launch_qt", return_value=0) as launch:
            self.assertEqual(main(["--qt", "--standard", "GB20052-2024"]), 0)
        launch.assert_called_once_with(standards=("GB 20052-2024",))
