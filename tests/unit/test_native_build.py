from __future__ import annotations

import ast
from contextlib import nullcontext, redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
import zipfile
from types import SimpleNamespace
from unittest.mock import patch

from tools.build_native import (
    _build_subprocess_environment,
    build_native,
    build_native_command,
    main,
    package_native,
    run_native_status,
)
from tools.check_distribution_assets import runtime_asset_paths


ROOT = Path(__file__).resolve().parents[2]


class NativeBuildTests(unittest.TestCase):
    def test_windows_build_environment_drops_inherited_native_tool_paths(self):
        inherited = {
            "Path": (
                r"C:\Users\builder\poppler\Library\bin;"
                r"C:\Program Files\Git\cmd;"
                r"C:\BuildTools\other-native-bin"
            ),
            "WINDIR": r"C:\Windows",
            "PYTHONPATH": r"C:\build-env\Lib\site-packages",
            "CUSTOM_BUILD_FLAG": "preserved",
        }
        original_path = inherited["Path"]

        result = _build_subprocess_environment(
            python_path=r"C:\selected-python\python.exe",
            environ=inherited,
            platform_name="nt",
        )

        self.assertEqual(
            result["PATH"],
            r"C:\selected-python;C:\Windows\System32;C:\Windows",
        )
        self.assertNotIn("Path", result)
        self.assertEqual(result["PYTHONPATH"], inherited["PYTHONPATH"])
        self.assertEqual(result["CUSTOM_BUILD_FLAG"], "preserved")
        self.assertEqual(inherited["Path"], original_path)
        for blocked_entry in ("poppler", "git", "other-native-bin"):
            self.assertNotIn(blocked_entry, result["PATH"].lower())

    def test_non_windows_build_environment_preserves_existing_path(self):
        inherited = {
            "PATH": "/opt/build/bin:/opt/poppler/bin:/usr/bin",
            "PYTHONPATH": "/opt/build/site-packages",
        }

        result = _build_subprocess_environment(
            python_path="/opt/python/bin/python",
            environ=inherited,
            platform_name="posix",
        )

        self.assertEqual(result, inherited)

    def test_native_status_smoke_uses_utf8_for_child_and_json_decode(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            executable = root / "build-output" / "dist" / "equipeffi" / "equipeffi.exe"
            entry = root / "tools" / "native_entrypoint.py"
            entry.parent.mkdir()
            entry.write_text("# entrypoint", encoding="utf-8")
            status_payload = {
                "ready": True,
                "desktop": {"surface": "PySide6 Qt", "available": True},
                "template": {"template_id": "V6测试模板", "available": True},
                "pump_profiles": {"pump_water": {}, "pump_chemical": {}},
            }

            def fake_run(command, **kwargs):
                if command[0] == "fake-pyinstaller":
                    self.assertEqual(kwargs["env"], {"PATH": "controlled"})
                    generated = ast.parse(Path(command[1]).read_text(encoding="utf-8"))
                    identity = ast.literal_eval(generated.body[1].value.args[0])
                    status_payload["software_build"] = {**identity, "app_version": "0.2.2"}
                    executable.parent.mkdir(parents=True)
                    executable.write_bytes(b"native executable")
                    return SimpleNamespace(returncode=0)
                self.assertEqual(command[:2], [str(executable), "--status"])
                self.assertEqual(command[2], "--status-file")
                self.assertEqual(Path(command[3]).parent.parent, root / "build-output" / "native-diagnostics")
                self.assertNotIn("capture_output", kwargs)
                self.assertEqual(kwargs["stderr"], subprocess.STDOUT)
                self.assertEqual(kwargs["env"]["PYTHONIOENCODING"], "utf-8")
                self.assertEqual(Path(kwargs["env"]["EQUIPEFFI_STATUS_DATA_DIR"]).parent, Path(command[3]).parent)
                kwargs["stdout"].write(b"diagnostic process output")
                Path(command[3]).write_text(
                    json.dumps(status_payload, ensure_ascii=False), encoding="utf-8"
                )
                return SimpleNamespace(
                    returncode=0,
                    stdout="this must not be parsed as the status JSON",
                    stderr="",
                )

            with (
                patch("tools.build_native.build_native_command",
                      return_value=(["fake-pyinstaller", str(entry)], executable)),
                patch("tools.build_native._source_state", return_value=("f" * 40, " M src/equipeffi/entrypoint.py")),
                patch("tools.build_native._build_tool_versions", return_value={"python": "3.12.14"}),
                patch(
                    "tools.build_native._build_subprocess_environment",
                    return_value={"PATH": "controlled"},
                ) as environment_mock,
                patch("tools.build_native.build_lock", return_value=nullcontext()),
                patch("tools.build_native.audit_artifact", return_value=SimpleNamespace(is_valid=True, errors=[])),
                patch("tools.build_native.subprocess.run", side_effect=fake_run),
            ):
                result = build_native(root, tool="fake-pyinstaller")
                environment_mock.assert_called_once_with(python_path=None)
            process_logs = list(Path(result["status_diagnostics"]).glob("*/process.log"))
            self.assertEqual(len(process_logs), 1)
            self.assertEqual(process_logs[0].read_bytes(), b"diagnostic process output")

        self.assertTrue(result["status_ready"])
        self.assertTrue(result["qt_environment"]["template_available"])
        self.assertEqual(result["software_build"], status_payload["software_build"])
        self.assertTrue(result["software_build"]["worktree_dirty"])
        self.assertTrue(result["software_build"]["candidate_build_id"].startswith("ffffffffffff-dirty-"))
        self.assertEqual(result["build_tool_versions"], {"python": "3.12.14"})

    def test_native_status_failure_preserves_raw_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            diagnostics = root / "diagnostics"

            def timeout(command, **kwargs):
                Path(command[-1]).write_text('{"ready": false, "stage": "running"}', encoding="utf-8")
                kwargs["stdout"].write(b"native launch log")
                raise subprocess.TimeoutExpired(command, kwargs["timeout"])

            with patch("tools.build_native.subprocess.run", side_effect=timeout):
                with self.assertRaisesRegex(RuntimeError, "已进入应用诊断"):
                    run_native_status(root / "equipeffi.exe", root, diagnostics=diagnostics)
            directory, = diagnostics.iterdir()
            self.assertEqual(json.loads((directory / "status.json").read_text(encoding="utf-8"))["stage"], "running")
            self.assertEqual((directory / "process.log").read_bytes(), b"native launch log")

    def test_main_fails_and_preserves_report_without_zip_when_status_is_not_ready(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            zip_path = root / "native.zip"
            report_path = root / "native-report.json"
            failed_result = {
                "executable": str(root / "equipeffi.exe"),
                "status_ready": False,
                "status_smoke_error": "QtWidgets 加载失败",
            }
            stdout = io.StringIO()
            with (
                patch("tools.build_native.build_native", return_value=failed_result),
                patch("tools.build_native.package_native") as package_mock,
                redirect_stdout(stdout),
            ):
                exit_code = main(
                    [
                        "--root",
                        str(root),
                        "--output-dir",
                        str(root / "build"),
                        "--zip-output",
                        str(zip_path),
                        "--report",
                        str(report_path),
                    ]
                )

            self.assertEqual(exit_code, 1)
            package_mock.assert_not_called()
            self.assertFalse(zip_path.exists())
            output_payload = json.loads(stdout.getvalue())
            report_payload = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertEqual(output_payload["status_smoke_error"], "QtWidgets 加载失败")
            self.assertIn("未生成 native ZIP", output_payload["package_error"])
            self.assertEqual(report_payload, output_payload)

    def test_windows_command_adds_only_declared_runtime_resources(self):
        with tempfile.TemporaryDirectory() as tmp:
            command, executable = build_native_command(
                ROOT,
                Path(tmp),
                tool="pyinstaller.exe",
                path_separator=";",
            )
        self.assertIn("--onedir", command)
        self.assertIn("--windowed", command)
        self.assertIn("--collect-submodules", command)
        data_args = [command[index + 1] for index, item in enumerate(command[:-1]) if item == "--add-data"]
        expected_args = set()
        package = ROOT / "src" / "equipeffi"
        for asset in runtime_asset_paths(ROOT):
            relative_parent = asset.relative_to(package).parent.as_posix()
            destination = f"equipeffi/{relative_parent}" if relative_parent != "." else "equipeffi"
            expected_args.add(f"{asset};{destination}")
        self.assertEqual(set(data_args), expected_args)
        self.assertEqual(len(data_args), len(expected_args))
        self.assertFalse(any("resources;equipeffi/resources" in item for item in command))
        self.assertIn(str(ROOT / "tools" / "native_entrypoint.py"), command)
        self.assertEqual(executable.name, "equipeffi.exe")

    def test_linux_command_uses_colon_and_platform_launcher_name(self):
        command, executable = build_native_command(
            ROOT,
            ROOT / "tmp" / "native-test",
            tool="pyinstaller",
            path_separator=":",
        )
        data_args = [command[index + 1] for index, item in enumerate(command[:-1]) if item == "--add-data"]
        self.assertTrue(any(f"{ROOT / 'src' / 'equipeffi' / 'standard_manifest.json'}:equipeffi" == item for item in data_args))
        self.assertTrue(any(f"{ROOT / 'src' / 'equipeffi' / 'resources' / 'standards' / 'pump.json'}:" in item for item in data_args))
        self.assertEqual(executable.name, "equipeffi")
        self.assertNotEqual(executable.suffix.lower(), ".exe")
        self.assertNotIn("--windowed", command)

    def test_native_package_is_stable_and_contains_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bundle = root / "dist" / "equipeffi"
            bundle.mkdir(parents=True)
            (bundle / "equipeffi.exe").write_bytes(b"launcher")
            (bundle / "_internal").mkdir()
            (bundle / "_internal" / "data.json").write_bytes(b"data")
            report = root / "native-windows-build.json"
            report.write_text("{}", encoding="utf-8")
            first = package_native(bundle / "equipeffi.exe", root / "one.zip", report=report)
            second = package_native(bundle / "equipeffi.exe", root / "two.zip", report=report)
            self.assertEqual(first["sha256"], second["sha256"])
            self.assertEqual(first["members"], second["members"])
            with zipfile.ZipFile(root / "one.zip") as archive:
                self.assertIn("equipeffi/equipeffi.exe", archive.namelist())
                self.assertIn("equipeffi/_internal/data.json", archive.namelist())
                self.assertIn("native-windows-build.json", archive.namelist())


if __name__ == "__main__":
    unittest.main()
