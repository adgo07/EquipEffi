"""正式产品运行时装配入口。"""
from __future__ import annotations

from collections.abc import Iterable
from functools import partial
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING

from .application.services.record_history_service import BatchRecordHistoryService, RecordHistoryService
from .application.standard_runtime import StandardCapability, StandardRuntime, extended_support_status, resolve_registered_code
if TYPE_CHECKING:
    from .infrastructure.standards.json_repository import JsonStandardRepository


def _default_project_root() -> Path:
    """Locate the source/project root for a checkout or an installed package."""

    here = Path(__file__).resolve()
    for candidate in (here.parent, *here.parents):
        if (candidate / "standard_manifest.json").is_file():
            return candidate
        if (candidate / "src/equipeffi/standard_manifest.json").is_file():
            return candidate
    return Path.cwd().resolve()


def _create_standard_repository(project_root: Path | None = None) -> JsonStandardRepository:
    """Create a fresh standard repository using the shared package-first rule."""
    from .infrastructure.standards.json_repository import JsonStandardRepository

    root = Path(project_root).resolve() if project_root is not None else _default_project_root()
    package_manifest = Path(__file__).resolve().parent / "standard_manifest.json"
    if package_manifest.is_file():
        return JsonStandardRepository(package_manifest.parent, manifest=package_manifest)
    return JsonStandardRepository(root)


def create_settings_runtime(*, paths=None, stream=None):
    """唯一 Phase 2 切片装配；不实例化旧 SQLite 空桩或评价服务。"""
    from . import __version__
    from .application.services.settings_service import SettingsService
    from .config.logging import LoggingConfig
    from .infrastructure.persistence.app_data_paths import AppDataPaths
    from .infrastructure.persistence.migrations import migrate_user_database
    from .infrastructure.persistence.sqlite_settings_repository import SqliteSettingsRepository
    from .infrastructure.runtime_logging import configure_logging

    paths = paths if paths is not None else AppDataPaths.default()
    migrate_user_database(paths.user_db, app_version=__version__)
    service = SettingsService(SqliteSettingsRepository(paths.user_db))
    logger = configure_logging(LoggingConfig(paths.logs_dir, service.get("log.level", "INFO")), stream=stream)
    return service, logger


def create_records_runtime(*, paths=None):
    """Phase 3 记录运行时：迁移并装配 records.sqlite 的 Workspace / Record 仓储。

    与 `create_settings_runtime` 的 `user.sqlite` 迁移链**完全独立**；records 使用
    自己的 forward-only runner 与自己的历史表。
    """

    from . import __version__
    from .infrastructure.persistence.app_data_paths import AppDataPaths
    from .infrastructure.persistence.records_migrations import migrate_records_database
    from .infrastructure.persistence.sqlite_records_repository import (
        SqliteRecordRepository,
        SqliteWorkspaceRepository,
    )

    paths = paths if paths is not None else AppDataPaths.default()
    migrate_records_database(paths.records_db, app_version=__version__)
    return (
        SqliteWorkspaceRepository(paths.records_db),
        SqliteRecordRepository(paths.records_db),
    )


def _build_pump(workspaces, records):
    from . import __version__
    from .application.services.centrifugal_pump_analysis_service import (
        CentrifugalPumpAnalysisService,
    )

    repository = _create_standard_repository()

    return CentrifugalPumpAnalysisService(repository, workspaces, records, version=__version__)


def _build_transformer(_workspaces, records):
    """GB20052正式同核入口；只读取派生包，不依赖标准原件。"""
    from . import __version__
    from .application.services.transformer_analysis_service import TransformerAnalysisService
    from .domain.devices.transformer.calculator import TransformerCalculator
    from .infrastructure.standards.transformer_repository import load_transformer_pack

    pack, digest = load_transformer_pack()
    return TransformerAnalysisService(pack, TransformerCalculator(), records=records,
                                      pack_sha256=digest, app_version=__version__)


def _build_motor_lv(_workspaces, records):
    from . import __version__
    from .application.services.motor_analysis_service import MotorAnalysisService
    from .domain.devices.motor.calculator import Gb18613MotorCalculator
    from .infrastructure.standards.motor_repository import load_motor_pack

    pack, digest = load_motor_pack()
    return MotorAnalysisService(pack, Gb18613MotorCalculator(), records=records,
                                pack_sha256=digest, app_version=__version__)


def _build_compressor(_workspaces, records):
    from . import __version__
    from .application.services.compressor_analysis_service import CompressorAnalysisService
    from .domain.devices.compressor.calculator import Gb19153CompressorCalculator
    from .infrastructure.standards.compressor_repository import load_compressor_pack
    pack, digest = load_compressor_pack()
    return CompressorAnalysisService(pack, Gb19153CompressorCalculator(), records=records,
                                     pack_sha256=digest, app_version=__version__)


def _build_boiler(_workspaces, records):
    from . import __version__
    from .application.services.boiler_analysis_service import BoilerAnalysisService
    from .domain.devices.boiler.calculator import Gb24500BoilerCalculator
    from .infrastructure.standards.boiler_repository import load_boiler_pack

    pack, digest = load_boiler_pack()
    return BoilerAnalysisService(pack, Gb24500BoilerCalculator(), records=records,
                                 pack_sha256=digest, app_version=__version__)


def motor_candidate_enabled() -> bool:
    """兼容旧开关；默认开放电机，显式 0 保留旧版关闭行为。"""
    import os
    return os.environ.get("EQUIPEFFI_ENABLE_MOTOR_CANDIDATE", "1") == "1"


def _build_motor_hv(_workspaces, records):
    from . import __version__
    from .application.services.motor_product_service import MotorHvAnalysisService
    from .domain.devices.motor_hv.calculator import Gb30254MotorCalculator
    from .infrastructure.standards.motor_hv_repository import load_motor_hv_pack

    pack, digest = load_motor_hv_pack()
    return MotorHvAnalysisService(pack, Gb30254MotorCalculator(), records=records,
                                  pack_sha256=digest, app_version=__version__)


def _build_motor_pmsm(_workspaces, records):
    from . import __version__
    from .application.services.motor_pmsm_analysis_service import MotorPmsmAnalysisService
    from .domain.devices.motor_pmsm.calculator import Gb30253MotorCalculator
    from .infrastructure.standards.motor_pmsm_repository import load_motor_pmsm_pack

    return MotorPmsmAnalysisService(load_motor_pmsm_pack(), Gb30253MotorCalculator(),
                                    records=records, app_version=__version__)


# Product registrations are independent of the raw data manifest. A pack in
# the manifest does not by itself have a user-facing evaluation service.
_PUMP = "GB 19762-2025"
_TRANSFORMER = "GB 20052-2024"
_MOTOR_LV = "GB 18613-2020"
_MOTOR_HV = "GB 30254-2024"
_MOTOR_PMSM = "GB 30253-2024"
_COMPRESSOR = "GB 19153-2019"
_BOILER = "GB 24500-2020"
_MOTOR_STANDARDS = (_MOTOR_LV, _MOTOR_HV, _MOTOR_PMSM)
_EXTENDED_FAMILIES = {
    "GB 19761-2020": "air_water",
    "GB 28381-2026": "air_water",
    "GB 32030-2022": "air_water",
    "GB 19576-2019": "climate",
    "GB 37479-2019": "climate",
    "GB 21454-2021": "climate",
    "GB 29541-2013": "climate",
    "GB 19577-2024": "climate",
    "GB/T 36561-2018": "furnace",
}


def _build_extended(code, _workspaces, records):
    from .application.services.extended_analysis import ExtendedAnalysisService
    from .domain.devices.extended.reference_data import load_standard_data, rule_identity

    family_name = _EXTENDED_FAMILIES[code]
    if family_name == "climate":
        from .domain.devices.extended import climate

        key = next(key for key, (standard, _) in climate.STANDARDS.items() if standard == code)
        filename = climate.RESOURCE
        digest = climate.standard_pack(key)
        profiles = {key: climate.profile_for(key)}
    elif family_name == "air_water":
        from .domain.devices.extended import air_water

        filename = air_water.RESOURCE
        digest = air_water.standard_pack(code)
        profiles = {key: profile for key, profile in air_water.PROFILES.items()
                    if profile["standard"] == code}
    else:
        from .domain.devices.extended import furnace

        filename = "gbt36561_2018_chapter7.json"
        _, digest = load_standard_data(filename)
        profiles = furnace.PROFILES.copy()
    from .domain.devices.extended.grading_decisions import verify_standard_decisions

    verify_standard_decisions(code)
    identity = {"canonical_version": filename, "pack_sha256": digest, **rule_identity(code)}
    return ExtendedAnalysisService(profiles, records, dict.fromkeys(profiles, identity))


def _extended_product(services, records):
    profiles, packs = {}, {}
    for service in services:
        if profiles.keys() & service.profiles.keys():
            raise ValueError("扩展设备类别标识重复")
        profiles.update(service.profiles)
        packs.update(service.packs)
    if profiles:
        from .application.services.extended_analysis import ExtendedAnalysisService

        return ExtendedAnalysisService(profiles, records, packs)
    return None


_STANDARD_FACTORIES = {
    _PUMP: ("pump", "SUPPORTED", _build_pump),
    _TRANSFORMER: ("transformer", "SUPPORTED", _build_transformer),
    _MOTOR_LV: ("motor", "SUPPORTED", _build_motor_lv),
    _MOTOR_HV: ("motor", "SUPPORTED", _build_motor_hv),
    _MOTOR_PMSM: ("motor", "SUPPORTED", _build_motor_pmsm),
    _COMPRESSOR: ("compressor", "SUPPORTED", _build_compressor),
    _BOILER: ("boiler", "IMPLEMENTED", _build_boiler),
    **{code: ("extended", extended_support_status(code), partial(_build_extended, code))
       for code in _EXTENDED_FAMILIES},
}


def resolve_standard_code(code: str) -> str:
    return resolve_registered_code(code, _STANDARD_FACTORIES)


def _motor_product(services):
    if all(service is None for service in services):
        return None
    from .application.services.motor_product_service import MotorProductService

    return MotorProductService(*services)


def create_standard_runtime(*, paths=None, with_persistence: bool = True,
                            standards: Iterable[str] | str | None = None,
                            motor_candidate: bool | None = None) -> StandardRuntime:
    """Load the selected product standards with no desktop or Excel imports.

    Omit standards to use the established product defaults. An explicit
    selection takes precedence over the legacy motor switch.
    """
    reject_disabled_motor = False
    if standards is None:
        motor_enabled = motor_candidate_enabled() if motor_candidate is None else motor_candidate
        selected = {code for code in _STANDARD_FACTORIES
                    if motor_enabled or code not in _MOTOR_STANDARDS}
        reject_disabled_motor = not motor_enabled
    else:
        requested = (standards,) if isinstance(standards, str) else standards
        selected = {resolve_standard_code(code) for code in requested}

    workspaces = records = batch_records = None
    if with_persistence:
        from .infrastructure.persistence.app_data_paths import AppDataPaths
        from .infrastructure.persistence.sqlite_batch_record_repository import SqliteBatchRecordRepository

        paths = paths if paths is not None else AppDataPaths.default()
        workspaces, records = create_records_runtime(paths=paths)
        batch_records = SqliteBatchRecordRepository(paths.records_db)
    services = {}
    capabilities = []
    for code, (device, support_status, build) in _STANDARD_FACTORIES.items():
        if code not in selected:
            capabilities.append(StandardCapability(
                code, device, support_status, enabled=False, available=False, reason="当前未启用"))
            continue
        try:
            service = build(workspaces, records)
            overview = service.standard_overview()
            if device == "pump":
                scopes = overview["scopes"]
                if not scopes or not all(scope.get("pack_id") and scope.get("support_status") == "SUPPORTED"
                                         for scope in scopes):
                    raise RuntimeError("离心泵标准包未通过支持状态检查")
            elif device == "extended":
                if not overview["supported_categories"]:
                    raise RuntimeError("缺少已登记的设备类别")
            elif not service.input_contract.categories:
                raise RuntimeError("缺少已登记的设备类别")
        except Exception as exc:
            capabilities.append(StandardCapability(
                code, device, support_status, enabled=True, available=False,
                reason=f"{type(exc).__name__}: {exc}"))
            continue
        services[code] = service
        capabilities.append(StandardCapability(
            code, device, support_status, enabled=True, available=True, overview=overview))

    return StandardRuntime(
        capabilities=tuple(capabilities), records=RecordHistoryService(records),
        batch_records=BatchRecordHistoryService(batch_records),
        pump=services.get(_PUMP), transformer=services.get(_TRANSFORMER),
        motor=_motor_product(tuple(services.get(code) for code in _MOTOR_STANDARDS)),
        compressor=services.get(_COMPRESSOR),
        boiler=services.get(_BOILER),
        extended=_extended_product((services[code] for code in _EXTENDED_FAMILIES if code in services), records),
        reject_disabled_motor=reject_disabled_motor,
        _services=MappingProxyType(services),
    )


def create_pump_analysis_service(*, paths=None, with_persistence: bool = True):
    """装配统一 GB 19762 离心泵分析服务。"""
    repositories = create_records_runtime(paths=paths) if with_persistence else (None, None)
    return _build_pump(*repositories)


def create_transformer_analysis_service(*, paths=None, with_persistence: bool = True):
    """GB20052 正式同核入口，只读取派生包。"""
    repositories = create_records_runtime(paths=paths) if with_persistence else (None, None)
    return _build_transformer(*repositories)


def create_motor_analysis_service(*, paths=None, with_persistence: bool = True,
                                  standards: Iterable[str] | str | None = None):
    requested = _MOTOR_STANDARDS if standards is None else standards
    codes = (requested,) if isinstance(requested, str) else requested
    selected = tuple(resolve_standard_code(code) for code in codes)
    if not selected or any(code not in _MOTOR_STANDARDS for code in selected):
        raise ValueError("请至少指定一个已登记的电动机标准")
    runtime = create_standard_runtime(paths=paths, with_persistence=with_persistence,
                                      standards=selected)
    if runtime.motor is None:
        details = "、".join(f"{item.display_code} {item.reason}"
                           for item in runtime.capabilities if item.enabled)
        raise RuntimeError(details)
    return runtime.motor


def create_compressor_analysis_service(*, paths=None, with_persistence: bool = True):
    repositories = create_records_runtime(paths=paths) if with_persistence else (None, None)
    return _build_compressor(*repositories)


def create_boiler_analysis_service(*, paths=None, with_persistence: bool = True):
    repositories = create_records_runtime(paths=paths) if with_persistence else (None, None)
    return _build_boiler(*repositories)


def create_extended_analysis_service(*, paths=None, with_persistence: bool = True):
    workspaces, records = create_records_runtime(paths=paths) if with_persistence else (None, None)
    return _extended_product((_build_extended(code, workspaces, records) for code in _EXTENDED_FAMILIES), records)


def create_template_resource(*, legacy: bool = False):
    from .infrastructure.excel.template_resource import (
        V61_TEMPLATE_IDENTITY, V61TransformerTemplateResource,
        V610ExtendedTemplateResource,
    )

    if legacy:
        return V61_TEMPLATE_IDENTITY, V61TransformerTemplateResource()
    resource = V610ExtendedTemplateResource()
    return resource.identity, resource


def create_batch_evaluation_service(*, paths=None, motor_candidate: bool | None = None,
                                    runtime: StandardRuntime | None = None,
                                    standards: Iterable[str] | str | None = None,
                                    extended=None):
    """装配 Excel 批量入口，复用当前运行时的单台评价服务。"""
    from . import __version__
    from .application.services.workbook_evaluation_service import WorkbookEvaluationService
    from .infrastructure.excel.template_resource import (
        V610_TEMPLATE_ENTRY, snapshot_template_validation,
    )
    from .infrastructure.excel.unified_result_writer import UnifiedResultWorkbookWriter
    from .infrastructure.excel.unified_workbook_reader import UnifiedWorkbookReader
    from .infrastructure.persistence.app_data_paths import AppDataPaths
    from .infrastructure.persistence.sqlite_batch_record_repository import SqliteBatchRecordRepository

    paths = paths if paths is not None else AppDataPaths.default()
    if runtime is not None:
        extended = runtime.extended
    else:
        runtime = create_standard_runtime(paths=paths, standards=standards, motor_candidate=motor_candidate)
        if extended is None or standards is not None:
            extended = runtime.extended
    extended_sheets = {
        sheet["sheet_name"]: (sheet["sheet_id"], sheet["standard"], sheet["sheet_id"])
        for sheet in V610_TEMPLATE_ENTRY["sheets"] if sheet["contract_revision"] == "extended-input.v1"
    }
    template_identity, template_resource = create_template_resource()
    selected = tuple(item.display_code for item in runtime.capabilities if item.enabled)
    available = tuple(item.display_code for item in runtime.capabilities if item.available)
    return WorkbookEvaluationService(
        runtime.pump, runtime.transformer, motor=runtime.motor, compressor=runtime.compressor,
        boiler=runtime.boiler, extended=extended, extended_sheets=extended_sheets,
        reader=UnifiedWorkbookReader(extended_profiles=extended.profiles if extended else None),
        writer=UnifiedResultWorkbookWriter(),
        workbook_scope=snapshot_template_validation,
        batch_repository=SqliteBatchRecordRepository(paths.records_db),
        template_identity=template_identity, template_resource=template_resource,
        effective_dates={item.display_code: item.overview.get("effective_date") for item in runtime.capabilities},
        selected_standard_codes=selected,
        available_standard_codes=available,
        reject_disabled_motor=runtime.reject_disabled_motor,
        app_version=__version__)


def launch_qt(*, paths=None, standards: Iterable[str] | str | None = None) -> int:
    import sys
    from .infrastructure.external_launch import external_launch_environment
    from .infrastructure.persistence.app_data_paths import AppDataPaths
    from .infrastructure.runtime_logging import close_logging, install_exception_hook
    from .presentation.qt.app import run, show_startup_error

    resolved = paths if paths is not None else AppDataPaths.default()
    logger = None
    previous = sys.excepthook
    step = "读取软件设置"
    try:
        settings, logger = create_settings_runtime(paths=resolved)
        install_exception_hook(logger)
        step = "打开分析记录"
        runtime = create_standard_runtime(paths=resolved, standards=standards)
        batch = None
        if any(item.available for item in runtime.capabilities):
            try:
                batch = create_batch_evaluation_service(paths=resolved, runtime=runtime)
            except Exception:
                logger.exception("批量评价入口无法启动")
        step = "打开主窗口"
        return run(settings, logger, runtime=runtime, batch=batch, data_location=resolved.root,
                   external_launch_context=external_launch_environment)
    except Exception as exc:
        if logger is not None:
            logger.exception("启动失败（%s）", step)
        from .infrastructure.persistence.storage_diagnostics import check_desktop_storage

        storage = check_desktop_storage(resolved)
        directory = storage["data_directory"]
        checks = storage["databases"].values() if directory["available"] else (directory,)
        issues = "\n".join(check["message"] for check in checks if not check["available"])
        recovery = ("请保留原数据库文件。" if issues else
                    "请确认软件版本和数据目录访问权限，并保留原数据库文件。")
        message = "\n\n".join(filter(None, (
            f"{step}失败，设备能效分析工具无法启动。",
            issues, f"数据目录\n{resolved.root}", recovery,
        )))
        details = f"{type(exc).__name__}: {exc}"
        if sys.stderr is not None:
            print(f"{message}\n\n{details}", file=sys.stderr)
        show_startup_error(message, details)
        return 1
    finally:
        sys.excepthook = previous
        if logger is not None:
            close_logging(logger)
