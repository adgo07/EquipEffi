from __future__ import annotations

from pathlib import Path
import ast
from importlib.util import resolve_name
import unittest

from equipeffi.domain.evaluation.device_types import (
    PUBLIC_DEVICE_NAMES,
    PUBLIC_DEVICE_TYPES,
    PUBLIC_INTERNAL_PROFILES,
    profiles_for_public_type,
)
from equipeffi.domain.evaluation.evaluator_registry import EVALUATOR_FACTORIES


def modules_from_ast(tree, package: str) -> list[str]:
    modules = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level:
                module = resolve_name("." * node.level + module, package)
            modules.extend(module + "." + alias.name for alias in node.names)
    return modules


def imported_modules(path: Path, source_root: Path) -> list[str]:
    relative = path.relative_to(source_root).with_suffix("")
    package = ".".join(relative.parts[:-1])
    return modules_from_ast(ast.parse(path.read_text(encoding="utf-8-sig")), package)


class ArchitectureBoundaryTests(unittest.TestCase):
    ROOT = Path(__file__).resolve().parents[2]

    def test_core_layers_do_not_import_optional_ui_web_or_excel(self):
        for layer in ("domain", "application"):
            forbidden = ["equipeffi.infrastructure", "equipeffi.presentation", "PySide6", "sqlite3", "openpyxl", "tkinter", "http.server"]
            if layer == "domain":
                forbidden.append("equipeffi.application")
            directory = self.ROOT / "src" / "equipeffi" / layer
            for path in directory.rglob("*.py"):
                for module in imported_modules(path, self.ROOT / "src"):
                    for token in forbidden:
                        with self.subTest(path=path.relative_to(self.ROOT), module=module):
                            self.assertFalse(module == token or module.startswith(token + "."))

    def test_qt_has_only_settings_and_analysis_application_contracts(self):
        """Qt 只能经应用契约访问核心。

        Phase 3 起允许 Qt 导入统一离心泵分析契约
        (`centrifugal_pump_analysis_service`) 与设置服务 (`settings_service`)；
        Phase 8 起追加允许**批量评价契约** (`pump_batch_evaluation_service`)——
        「批量评价」是正式一级页面，它必须调用该 Application 契约，且该契约
        自身只依赖 Protocol 端口（不 import Infrastructure），因此不破坏
        "Qt 不得触碰 Infrastructure / Domain" 的边界。
        批量进度、取消及可读文件错误也由 Application 定义，Qt 只依赖这里列出的类型。
        标准能力与历史查询使用设备无关的标准运行契约和 Lifecycle 模型。
        仍禁止导入 Domain、Infrastructure、presentation.api 与装配层。
        """

        allowed_application_prefixes = (
            "equipeffi.application.lifecycle",
            "equipeffi.application.standard_runtime",
            "equipeffi.application.services.settings_service",
            "equipeffi.application.services.centrifugal_pump_analysis_service",
            "equipeffi.application.services.pump_batch_evaluation_service",
            "equipeffi.application.services.batch_workbook_service.BatchCancelled",
            "equipeffi.application.services.batch_workbook_service.BatchProgress",
            "equipeffi.application.services.batch_workbook_service.publish_batch_file",
            "equipeffi.application.ports.batch_workbook.BatchWorkbookUserError",
            "equipeffi.application.ports.batch_workbook.CorruptBatchWorkbookError",
            "equipeffi.application.ports.batch_workbook.UnsupportedBatchWorkbookError",
            "equipeffi.application.services.transformer_analysis_service",
            "equipeffi.application.services.motor_analysis_service",
            "equipeffi.application.services.compressor_analysis_service",
            "equipeffi.application.services.boiler_analysis_service",
            "equipeffi.application.services.extended_analysis",
            "equipeffi.application.services.motor_basis_formatter",
            "equipeffi.application.services.batch_summary_formatter",
        )
        directory = self.ROOT / "src/equipeffi/presentation/qt"
        for path in directory.rglob("*.py"):
            for module in imported_modules(path, self.ROOT / "src"):
                with self.subTest(path=path, module=module):
                    self.assertFalse(module.startswith(("equipeffi.infrastructure", "equipeffi.domain", "equipeffi.presentation.api", "equipeffi.composition")))
                    if module.startswith("equipeffi.application"):
                        with self.subTest(path=path, module=module):
                            self.assertTrue(
                                any(module == prefix or module.startswith(prefix + ".")
                                    for prefix in allowed_application_prefixes),
                                f"{module} 不是允许的 Application 契约",
                            )

    def test_ast_resolves_relative_imports_and_ignores_comments(self):
        source = '# import sqlite3\nfrom ...infrastructure import persistence\nimport PySide6.QtCore as qt\n'
        self.assertEqual(modules_from_ast(ast.parse(source), "equipeffi.application.services"),
                         ["equipeffi.infrastructure.persistence", "PySide6.QtCore"])

    def test_public_device_names_follow_registry_order(self):
        self.assertEqual(tuple(PUBLIC_DEVICE_NAMES), PUBLIC_DEVICE_TYPES)
        self.assertEqual(tuple(PUBLIC_DEVICE_NAMES[code] for code in PUBLIC_DEVICE_TYPES),
                         tuple(PUBLIC_DEVICE_NAMES.values()))

    def test_registry_contains_exact_internal_profiles(self):
        # Transformer evaluation has its own Application/Calculator path and is
        # intentionally absent from the retired generic compatibility registry.
        self.assertEqual(len(EVALUATOR_FACTORIES), 16)
        self.assertEqual(set(EVALUATOR_FACTORIES), {
            "motor_lv", "motor_hv", "motor_pmsm", "compressor",
            "pump_water", "pump_chemical", "fan", "blower", "submersible",
            "boiler", "heat_treatment", "heat_pump_chiller",
            "heat_pump_water_heater", "duct_ac", "unitary_ac", "multi_split_ac",
        })

    def test_presentation_does_not_construct_json_standard_repository(self):
        """标准仓库只由应用装配层构造，避免GUI形成第二套装配路径。"""
        presentation = self.ROOT / "src" / "equipeffi" / "presentation"
        for path in presentation.rglob("*.py"):
            source = path.read_text(encoding="utf-8")
            with self.subTest(path=path.relative_to(self.ROOT)):
                self.assertNotIn("infrastructure.standards.json_repository", source)
                self.assertNotIn("JsonStandardRepository(", source)

    def test_desktop_product_shell_uses_the_shared_application_factory(self):
        """正式桌面 Shell 必须经共享装配层构造服务，不得自带第二套装配。"""

        composition = self.ROOT / "src" / "equipeffi" / "composition.py"
        source = composition.read_text(encoding="utf-8")
        self.assertIn("def launch_qt(", source)
        self.assertIn("create_settings_runtime(", source)
        self.assertIn("create_pump_analysis_service(", source)

    def test_application_and_presentation_use_profile_query_not_mapping_constant(self):
        for directory in (
            self.ROOT / "src" / "equipeffi" / "application",
            self.ROOT / "src" / "equipeffi" / "presentation",
        ):
            for path in directory.rglob("*.py"):
                source = path.read_text(encoding="utf-8")
                with self.subTest(path=path.relative_to(self.ROOT)):
                    self.assertNotIn("PUBLIC_INTERNAL_PROFILES", source)

    def test_profile_query_preserves_the_single_routing_mapping(self):
        for public_type, expected in PUBLIC_INTERNAL_PROFILES.items():
            with self.subTest(public_type=public_type):
                self.assertEqual(profiles_for_public_type(public_type), expected)
        self.assertEqual(profiles_for_public_type("变压器"), ("transformer",))
        self.assertEqual(profiles_for_public_type("unknown"), ())

    def test_runtime_build_identity_exposes_the_package_version(self):
        from equipeffi import __version__
        from equipeffi.build_identity import software_build_identity

        self.assertEqual(software_build_identity()["app_version"], __version__)

    def test_root_entrypoint_only_forwards_to_package_entrypoint(self):
        """根入口不能形成第二套服务装配或参数解析路径。"""
        source = (self.ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("from equipeffi.entrypoint import main as package_main", source)
        self.assertNotIn("EvaluationService(", source)
        self.assertNotIn("JsonStandardRepository(", source)
        self.assertNotIn("EVALUATOR_FACTORIES", source)
        self.assertNotIn("V4WorkbookReaderImpl", source)


if __name__ == "__main__":
    unittest.main()
