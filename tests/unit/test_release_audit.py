from __future__ import annotations

from pathlib import Path
import shutil
import json
from hashlib import sha256
import tempfile
import unittest
import zipfile
from unittest.mock import patch

from tools.build_release import (
    REPRODUCIBLE_BUILD_EPOCH,
    build_wheel,
    release_report_path,
    write_release_report,
)
from tools.audit_release import (
    _audit_extended_standards,
    _audit_native_report,
    _audit_pmsm_confirmed_no_data,
    _audit_standard_provenance,
    _audit_transformer_pack,
    _audit_workbooks,
)
from tools.build_release import main as build_release_main
from tools.audit_release import audit_project
from tools.audit_release import ReleaseAudit
from tools.audit_release import main as audit_release_main
from tools.build_portable_bundle import BundleResult
from tools.check_distribution_assets import runtime_asset_members
from equipeffi.infrastructure.excel.template_resource import (
    DEFAULT_V67_TEMPLATE,
    DEFAULT_V610_TEMPLATE,
    V610_TEMPLATE_IDENTITY,
)
from equipeffi.infrastructure.standards.transformer_repository import load_transformer_pack


ROOT = Path(__file__).resolve().parents[2]
BUILD_IDENTITY = {
    "app_version": "0.2.2",
    "candidate_build_id": "abcdef012345-111111111111",
    "git_sha": "abcdef012345" + ("0" * 28),
    "worktree_dirty": False,
}


class ReleaseAuditTests(unittest.TestCase):
    def test_provenance_warning_uses_the_record_source_location(self):
        packs = [
            dict(device_type="workbook", record_count=1, records_with_id_and_page=0,
                 records_with_id_and_location=1),
            dict(device_type="missing", record_count=1, records_with_id_and_page=0,
                 records_with_id_and_location=0),
        ]
        warnings = []
        with patch("tools.audit_standard_provenance.audit", return_value={"packs": packs}):
            _audit_standard_provenance(Path("src"), warnings, {})
        self.assertEqual(warnings, ["标准来源追溯尚未覆盖全部记录（非阻断）：missing"])

    @classmethod
    def setUpClass(cls):
        cls._wheel_fixture = tempfile.TemporaryDirectory()
        temp_root = Path(cls._wheel_fixture.name)
        project = temp_root / "project"
        package = project / "src" / "equipeffi"
        package.parent.mkdir(parents=True)
        shutil.copytree(ROOT / "src" / "equipeffi", package)
        for name in ("pyproject.toml", "MANIFEST.in", "README.md"):
            shutil.copy2(ROOT / name, project / name)
        cls.current_wheel = build_wheel(project, temp_root / "dist")

    @classmethod
    def tearDownClass(cls):
        cls._wheel_fixture.cleanup()

    def test_pmsm_confirmed_no_data_audit_rejects_accidental_value(self):
        """用户确认的三处空值被重建脚本误填时，发布审计必须阻断。"""
        source = ROOT / "src" / "equipeffi" / "resources" / "standards" / "gb30253_2024_pdf_verified_v1.json"
        payload = json.loads(source.read_text(encoding="utf-8"))
        table = next(item for item in payload["tables"] if item["table_no"] == 1)
        row = next(item for item in table["rows"] if item.get("power_kw") == 55.0)
        row["efficiency"]["2"][5] = 0.0
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "equipeffi" / "resources" / "standards"
            target.mkdir(parents=True)
            (target / source.name).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            errors: list[str] = []
            checks: dict[str, object] = {}
            _audit_pmsm_confirmed_no_data(root, errors, checks)
        self.assertFalse(checks["pmsm_confirmed_no_data"]["is_valid"])
        self.assertTrue(errors)

    def test_write_release_report_uses_delivery_directory_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp).resolve() / "final_20260830_test"
            report = write_release_report({"is_valid": True, "marker": "ok"}, output)

            self.assertEqual(report, output / "发布审计_20260830_test.json")
            self.assertEqual(release_report_path(output), report)
            self.assertEqual(
                json.loads(report.read_text(encoding="utf-8")),
                {"is_valid": True, "marker": "ok"},
            )

    def test_build_wheel_uses_offline_reproducible_arguments(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            def fake_run(command, **kwargs):
                self.assertIn("--no-index", command)
                self.assertIn("--no-build-isolation", command)
                self.assertEqual(kwargs["check"], True)
                self.assertEqual(kwargs["env"]["SOURCE_DATE_EPOCH"], REPRODUCIBLE_BUILD_EPOCH)
                (output / "equipeffi-0.2.1-py3-none-any.whl").write_bytes(b"wheel")

            with patch("tools.build_release.subprocess.run", side_effect=fake_run):
                result = build_wheel(output, output)
            self.assertEqual(result.name, "equipeffi-0.2.1-py3-none-any.whl")

    def test_build_wheel_clears_stale_setuptools_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            output = root / "dist"
            stale = root / "build" / "lib" / "stale-resource.bin"
            stale.parent.mkdir(parents=True)
            stale.write_bytes(b"old")

            def fake_run(command, **kwargs):
                self.assertFalse((root / "build").exists())
                (output / "equipeffi-0.2.1-py3-none-any.whl").write_bytes(b"wheel")

            with patch("tools.build_release.subprocess.run", side_effect=fake_run):
                result = build_wheel(root, output)
            self.assertEqual(result.read_bytes(), b"wheel")

    def test_source_and_bundled_wheel_pass_release_audit(self):
        result = audit_project(ROOT, wheel=self.current_wheel)
        self.assertTrue(result.is_valid, result.errors)
        self.assertEqual(result.checks["manifest_pack_count"], 17)
        self.assertEqual(result.checks["elimination_catalog"]["source_entry_count"], 413)
        self.assertEqual(result.checks["elimination_catalog"]["industry_source_item_count"], 11)
        self.assertEqual(result.checks["elimination_catalog"]["industry_resource_rule_count"], 13)
        self.assertFalse(result.checks["elimination_catalog"]["industry_catalog_complete"])
        self.assertEqual(result.checks["elimination_catalog"]["industry_resource_rule_count"], 13)
        self.assertEqual(result.checks["elimination_catalog"]["industry_missing_rule_ids"], [])
        self.assertEqual(result.checks["elimination_catalog"]["industry_extra_rule_ids"], [])
        self.assertEqual(result.checks["elimination_catalog"]["industry_duplicate_rule_ids"], [])
        self.assertEqual(result.checks["pmsm_status"], "active")
        self.assertTrue(result.checks["pmsm_confirmed_no_data"]["is_valid"])
        self.assertEqual(
            result.checks["pmsm_confirmed_no_data"]["actual_no_data_indexes"],
            [5, 12, 19],
        )
        self.assertEqual(result.checks["wheel_missing_members"], [])
        self.assertEqual(result.checks["extended_missing_resources"], [])
        self.assertEqual(sum(s == "SUPPORTED" for s in result.checks["extended_standards"].values()), 6)
        self.assertEqual(set(result.checks["wheel_status"]["extended"]["standards"]), {
            "GB 19761-2020", "GB 28381-2026", "GB 32030-2022",
            "GB 19576-2019", "GB 37479-2019", "GB 21454-2021",
            "GB 29541-2013", "GB 19577-2024", "GB/T 36561-2018",
        })
        self.assertTrue(result.checks["wheel_distribution_asset_audit"]["is_valid"])
        self.assertEqual(
            result.checks["wheel_headless_stdout"],
            "headless-v6.10-all-device-sheets-ok",
        )
        self.assertTrue(result.checks["wheel_status"]["ready"])
        self.assertTrue(result.checks["wheel_status"]["desktop"]["available"])
        self.assertEqual(result.checks["wheel_status"]["template"]["template_version"], "V6.10")
        self.assertEqual(result.checks["wheel_status"]["transformer"]["support_status"], "SUPPORTED")
        self.assertEqual(
            result.checks["transformer_pack"]["counts"],
            {"tables": 35, "threshold_rows": 589, "threshold_values": 3534},
        )
        self.assertEqual(result.checks["transformer_implementation"]["support_status"], "SUPPORTED")
        self.assertTrue(result.checks["template"]["is_valid"])
        self.assertEqual(result.checks["template_identity"], V610_TEMPLATE_IDENTITY)
        self.assertTrue(result.checks["legacy_v6_pump_template"]["is_valid"])
        self.assertEqual(result.checks["pump_profiles"].keys(), {"pump_water", "pump_chemical"})
        self.assertEqual(result.checks["pump_integer_stage_validation"], {"pump_water": "INVALID_INPUT", "pump_chemical": "INVALID_INPUT"})
        self.assertEqual(result.checks["pump_range_miss_context"], {"pump_water": True, "pump_chemical": True})

    def test_current_template_gate_requires_v610_and_keeps_legacy_templates_readable(self):
        warnings: list[str] = []
        checks: dict[str, object] = {}
        template_dir = ROOT / "src" / "equipeffi" / "resources" / "templates"
        errors: list[str] = []

        _audit_workbooks(errors, warnings, checks, template_dir / DEFAULT_V610_TEMPLATE)

        self.assertEqual(errors, [])
        self.assertEqual(checks["template_identity"]["template_version"], "V6.10")
        self.assertEqual(set(checks["template_unified_sheets"]), {
            "离心泵", "变压器", "电动机", "空压机", "工业锅炉",
            "离心通风机", "轴流通风机", "鼓风机", "潜水电泵",
            "单元式空调", "风管送风式空调", "多联式空调", "热泵热水机",
            "热泵和冷水机组", "热处理设备",
        })
        self.assertEqual(checks["template_nonempty_device_sheets"], [])
        self.assertEqual(set(checks["legacy_unified_templates"]), {f"V6.{i}" for i in range(1, 10)})
        self.assertTrue(all(item["is_valid"] for item in checks["legacy_unified_templates"].values()))
        self.assertEqual(set(checks["legacy_unified_templates"]["V6.7"]["sheets"]),
                         {"离心泵", "变压器", "电动机", "空压机", "工业锅炉"})
        self.assertTrue(checks["legacy_v6_pump_template"]["is_valid"])
        self.assertEqual(
            checks["legacy_v6_pump_template"]["identity"]["template_version"],
            "V6-20261005",
        )

        legacy_errors: list[str] = []
        legacy_checks: dict[str, object] = {}
        _audit_workbooks(legacy_errors, warnings, legacy_checks,
                         template_dir / DEFAULT_V67_TEMPLATE)
        self.assertTrue(any("V6.10产品版本" in error for error in legacy_errors))
        self.assertTrue(legacy_checks["legacy_v6_pump_template"]["is_valid"])

    def test_extended_standards_missing_resource_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            errors: list[str] = []
            checks: dict[str, object] = {}
            _audit_extended_standards(Path(tmp), errors, checks)
        self.assertIn("resources/standards/air_water_candidate.json", checks["extended_missing_resources"])
        self.assertTrue(any("扩展设备标准资源缺失" in error for error in errors))

    def test_legacy_v61_exception_is_reported_and_v6_audit_continues(self):
        errors = []
        checks = {}
        template = ROOT / "src/equipeffi/resources/templates" / DEFAULT_V610_TEMPLATE
        with patch("tools.audit_release.V61TransformerTemplateResource",
                   side_effect=OSError("unreadable legacy template")):
            _audit_workbooks(errors, [], checks, template)
        self.assertTrue(any("旧V6.1变压器模板兼容检查异常: OSError" in error for error in errors))
        self.assertTrue(checks["legacy_v6_pump_template"]["is_valid"])
        json.dumps({"errors": errors, "checks": checks}, ensure_ascii=False)

    def test_transformer_release_audit_rejects_threshold_count_drift(self):
        pack, digest = load_transformer_pack()
        pack["counts"]["threshold_values"] -= 1
        errors: list[str] = []
        checks: dict[str, object] = {}

        with patch("tools.audit_release.load_transformer_pack", return_value=(pack, digest)):
            _audit_transformer_pack(errors, checks)

        self.assertTrue(any("35表阈值计数不匹配" in error for error in errors))
        self.assertEqual(
            checks["transformer_pack"]["counts"],
            {"tables": 35, "threshold_rows": 589, "threshold_values": 3534},
        )

    def test_build_release_portable_output_builds_and_embeds_zipapp(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            wheel = root / "equipeffi-0.2.1-py3-none-any.whl"
            zipapp = root / "portable.pyz"
            portable = root / "portable.zip"
            audit = ReleaseAudit(is_valid=True, errors=(), warnings=(), checks={})
            built_portable = BundleResult(path=portable, members=(), sha256="hash")
            with patch("tools.build_release.build_wheel", return_value=wheel), patch(
                "tools.build_release.audit_project", return_value=audit
            ), patch("tools.build_release.build_zipapp", return_value=zipapp) as build_pyz, patch(
                "tools.build_release.build_bundle", return_value=built_portable
            ) as build_zip, patch(
                "tools.build_release.validate_portable_bundle",
                return_value={"is_valid": True, "errors": [], "checks": {}},
            ) as validate_zip:
                wheel.write_bytes(b"wheel")
                code = build_release_main([
                    "--root", str(root), "--output-dir", str(root),
                    "--portable-output", str(portable), "--zipapp-output", str(zipapp),
                ])
            self.assertEqual(code, 0)
            build_pyz.assert_called_once_with(root, zipapp)
            build_zip.assert_called_once_with(wheel, portable, root=root, zipapp=zipapp)
            validate_zip.assert_called_once_with(portable)

    def test_audit_cli_can_write_machine_readable_report(self):
        audit = ReleaseAudit(is_valid=True, errors=(), warnings=(), checks={"marker": "ok"})
        with tempfile.TemporaryDirectory() as tmp, patch("tools.audit_release.audit_project", return_value=audit), patch(
            "builtins.print"
        ):
            output = Path(tmp) / "audit.json"
            code = audit_release_main(["--root", str(ROOT), "--output", str(output)])
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(output.read_text(encoding="utf-8")), {
                "is_valid": True,
                "errors": [],
                "warnings": [],
                "checks": {"marker": "ok"},
            })

    def test_audit_can_validate_native_build_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            executable = root / "equipeffi.exe"
            executable.write_bytes(b"stub")
            report = root / "native.json"
            report.write_text(json.dumps({
                "platform": "windows",
                "executable": "equipeffi.exe",
                "qt_capable": True,
                "presentation_mode": "pyside6_qt",
                "status_ready": True,
                "sha256": sha256(b"stub").hexdigest(),
                "software_build": BUILD_IDENTITY,
                "git_status_porcelain": "",
            }), encoding="utf-8")
            with patch("tools.audit_release.run_native_status", return_value={"software_build": BUILD_IDENTITY}):
                result = audit_project(ROOT, native_report=report)
            self.assertTrue(result.is_valid, result.errors)
            self.assertEqual(result.checks["native_build"]["presentation_mode"], "pyside6_qt")

    def test_audit_validates_native_package_hash_and_entrypoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            executable = root / "equipeffi" / "equipeffi.exe"
            executable.parent.mkdir()
            executable.write_bytes(b"stub")
            package = root / "equipeffi.zip"
            def write_package(launcher):
                with zipfile.ZipFile(package, "w") as archive:
                    archive.writestr("equipeffi/equipeffi.exe", launcher)
                    for member, source in runtime_asset_members(ROOT).items():
                        archive.write(source, member)
                    return archive.namelist()

            members = write_package(b"stub")
            package_hash = sha256(package.read_bytes()).hexdigest()
            launcher_hash = sha256(b"stub").hexdigest()
            report = root / "native.json"
            payload = {
                "platform": "windows",
                "executable": "equipeffi/equipeffi.exe",
                "qt_capable": True,
                "presentation_mode": "pyside6_qt",
                "status_ready": True,
                "sha256": launcher_hash,
                "software_build": BUILD_IDENTITY,
                "git_status_porcelain": "",
                "package": {
                    "path": "equipeffi.zip", "sha256": package_hash, "members": members,
                    "executable_sha256": launcher_hash,
                },
            }

            def audit_native(expected_git_sha=None):
                report.write_text(json.dumps(payload), encoding="utf-8")
                errors, checks = [], {}
                _audit_native_report(report, errors, [], checks, ROOT, expected_git_sha=expected_git_sha)
                return errors, checks["native_build"]

            with patch("tools.audit_release.run_native_status",
                       return_value={"software_build": BUILD_IDENTITY}) as status:
                errors, checks = audit_native()
                self.assertFalse(errors, errors)
                self.assertEqual(checks["package"]["actual_sha256"], package_hash)
                self.assertEqual(checks["package"]["executable_sha256"], launcher_hash)

                executable.write_bytes(b"replacement")
                errors, _ = audit_native()
                self.assertTrue(any("原生启动文件 SHA-256" in error for error in errors), errors)
                status.assert_called_once()

                executable.write_bytes(b"stub")
                errors, _ = audit_native("f" * 40)
                self.assertTrue(any("Git SHA 与验收目标不一致" in error for error in errors), errors)

                write_package(b"replacement")
                payload["package"]["sha256"] = sha256(package.read_bytes()).hexdigest()
                errors, _ = audit_native()
                self.assertTrue(any("原生ZIP内启动文件 SHA-256" in error for error in errors), errors)

                write_package(b"stub")
                payload["package"]["sha256"] = package_hash
                status.return_value = {
                    "software_build": {**BUILD_IDENTITY, "candidate_build_id": "abcdef012345-222222222222"},
                }
                errors, _ = audit_native()
                self.assertTrue(any("构建身份与旁车报告不一致" in error for error in errors), errors)


if __name__ == "__main__":
    unittest.main()
