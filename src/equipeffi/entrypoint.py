"""正式产品命令入口：启动 Qt 桌面 Shell，或执行无界面发布诊断。"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import traceback
from typing import Sequence


def _desktop_status() -> dict[str, object]:
    desktop: dict[str, object] = {"surface": "PySide6 Qt", "available": False}
    try:
        from PySide6 import QtWidgets

        desktop["available"] = hasattr(QtWidgets, "QApplication")
        if not desktop["available"]:
            desktop["error"] = "PySide6.QtWidgets 缺少 QApplication"
    except Exception as exc:
        desktop["error"] = f"{type(exc).__name__}: {exc}"
    return desktop


def _template_status() -> dict[str, object]:
    from .composition import create_template_resource

    template = {"template_id": "", "template_version": "", "available": False, "issues": []}
    try:
        identity, resource = create_template_resource()
        template.update(identity)
        validation = resource.validate()
        template["available"] = validation.is_valid
        template["issues"] = [*validation.issues,
                              *(f"缺少工作表：{sheet}" for sheet in validation.missing_sheets)]
        if not validation.is_valid and not template["issues"]:
            template["issues"].append(validation.message)
    except Exception as exc:
        template["issues"] = [f"{type(exc).__name__}: {exc}"]
    return template


def _runtime_status(*, standards=None, core_only: bool = False) -> dict[str, object]:
    """检查已选标准，按需检查 Qt、统一模板和桌面存储。"""

    from .build_identity import software_build_identity
    from .composition import create_standard_runtime

    runtime = create_standard_runtime(with_persistence=False, standards=standards)
    capabilities = runtime.capability_snapshot()
    pump = next(item for item in capabilities if item["device"] == "pump")
    transformer = next(item for item in capabilities if item["device"] == "transformer")
    compressor = next(item for item in capabilities if item["device"] == "compressor")
    boiler = next(item for item in capabilities if item["device"] == "boiler")
    extended_standards = [item for item in capabilities if item["device"] == "extended" and item["enabled"]]
    extended = {
        "available": bool(extended_standards) and all(item["available"] for item in extended_standards),
        "standards": [item["standard_code"] for item in extended_standards if item["available"]],
    }
    extended_errors = [f'{item["standard_code"]} {item["error"]}'
                       for item in extended_standards if not item["available"]]
    if extended_errors:
        extended["error"] = "、".join(extended_errors)
    motor_standards = [item for item in capabilities if item["device"] == "motor" and item["enabled"]]
    primary_motor = next((item for item in motor_standards if item["available"]), {})
    motor = dict(primary_motor, enabled=bool(motor_standards), available=bool(primary_motor),
                 standards=motor_standards)
    motor_errors = [f'{item["standard_code"]} {item["error"]}'
                    for item in motor_standards if not item["available"]]
    if motor_errors:
        motor["error"] = "、".join(motor_errors)

    scopes = {scope["rule_profile"]: scope for scope in pump.get("scopes", ())}
    profiles = {}
    for name in ("pump_water", "pump_chemical"):
        scope = scopes.get(name, {})
        profile = {"available": bool(scope.get("pack_id")) and scope.get("support_status") == "SUPPORTED",
                   "support_status": scope.get("support_status"), "pack_id": scope.get("pack_id")}
        if "error" in pump:
            profile["error"] = pump["error"]
        profiles[name] = profile

    status = {
        "ready": runtime.ready,
        "pump_profiles": profiles, "transformer": transformer, "motor": motor, "compressor": compressor,
        "boiler": boiler, "extended": extended,
    }
    software_build = software_build_identity()
    if "candidate_build_id" in software_build:
        status["software_build"] = software_build
    # 保持默认桌面发布诊断的字段契约；按标准或仅核心诊断提供完整能力列表。
    if core_only or standards is not None:
        status.update(core_ready=runtime.ready, standards=capabilities)
    if not core_only:
        from .infrastructure.persistence.app_data_paths import AppDataPaths
        from .infrastructure.persistence.storage_diagnostics import check_desktop_storage

        desktop = _desktop_status()
        template = _template_status()
        diagnostic_data = os.environ.get("EQUIPEFFI_STATUS_DATA_DIR")
        paths = AppDataPaths(Path(diagnostic_data)) if diagnostic_data else AppDataPaths.default()
        storage = check_desktop_storage(paths)
        resources_ready = bool(runtime.ready and desktop["available"] and template["available"])
        status.update(desktop=desktop, template=template, storage=storage,
                      resources_ready=resources_ready, ready=resources_ready and storage["available"])
    return status


def _status_file_conflicts_with_database(destination: Path) -> bool:
    from .infrastructure.persistence.app_data_paths import AppDataPaths

    data_directories = [AppDataPaths.default()]
    diagnostic_data = os.environ.get("EQUIPEFFI_STATUS_DATA_DIR")
    if diagnostic_data:
        data_directories.append(AppDataPaths(Path(diagnostic_data)))
    for paths in data_directories:
        for database in (paths.user_db, paths.records_db, paths.catalog_db):
            for suffix in ("", "-journal", "-wal", "-shm"):
                protected = database.with_name(database.name + suffix)
                if destination.resolve() == protected.resolve():
                    return True
                if destination.exists() and protected.exists() and destination.samefile(protected):
                    return True
    return False


_RUNNING = b'{"ready": false, "stage": "running"}\n'


def _start_status_file(path: Path) -> os.stat_result:
    """Allow repeat diagnostics without truncating unrelated user files."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        stream = path.open("x+b")
    except FileExistsError:
        stream = path.open("r+b")
    with stream:
        info = os.fstat(stream.fileno())
        if info.st_nlink != 1 or path.is_symlink():
            raise FileExistsError("诊断报告不能写入链接文件")
        if info.st_size:
            # The CLI emits UTF-8 JSON objects. Avoid loading a workbook or database into memory.
            if not stream.read(256).lstrip().startswith(b"{"):
                raise FileExistsError("已有文件不是 EquipEffi 诊断报告，请选择其他文件名")
            stream.seek(0)
            try:
                previous = json.load(stream)
            except (ValueError, RecursionError):
                previous = None
            if not (isinstance(previous, dict) and isinstance(previous.get("ready"), bool)
                    and ("pump_profiles" in previous or previous.get("stage") in ("running", "runtime_error"))):
                raise FileExistsError("已有文件不是 EquipEffi 诊断报告，请选择其他文件名")
        stream.seek(0)
        stream.write(_RUNNING)
        stream.truncate()
        stream.flush()
        return os.fstat(stream.fileno())


def _finish_status_file(path: Path, initial: os.stat_result, payload: str) -> None:
    with path.open("r+b") as stream:
        current = os.fstat(stream.fileno())
        if (not os.path.samestat(initial, current) or current.st_nlink != 1
                or stream.read(len(_RUNNING) + 1) != _RUNNING):
            raise OSError("诊断期间目标文件已变化，请选择其他文件名")
        stream.seek(0)
        stream.write((payload + "\n").encode("utf-8"))
        stream.truncate()


def _report_status_file_error(path: Path, error: OSError) -> int:
    if sys.stderr is not None:
        message = f"无法写入诊断报告 {path}：{error}"
        encoding = getattr(sys.stderr, "encoding", None)
        if encoding:
            message = message.encode(encoding, errors="backslashreplace").decode(encoding)
        print(message, file=sys.stderr)
    return 1


def main(argv: Sequence[str] | None = None) -> int:
    argv = list(sys.argv[1:]) if argv is None else list(argv)
    parser = argparse.ArgumentParser(
        description="EquipEffi 设备能效分析桌面程序"
    )
    parser.add_argument("--motor-candidate", action="store_true",
                        help="兼容旧入口，启用GB18613电动机（本版本默认启用）")
    parser.add_argument("--standard", action="append", metavar="标准号",
                        help="只启用指定标准，例如 GB18613-2020。可重复指定。")
    parser.add_argument("--core-only", action="store_true",
                        help="与 --status 一起使用，仅检查单台分析标准")
    parser.add_argument("--qt", action="store_true", help="启动 PySide6 Qt 桌面程序")
    parser.add_argument("--gui", action="store_true", help="启动 PySide6 Qt 桌面程序（--qt 别名）")
    parser.add_argument("--status", action="store_true", help="无界面检查 Qt、统一模板、设备标准包和数据目录可用性")
    parser.add_argument(
        "--status-file",
        type=Path,
        help="将 --status 的 JSON 写入 UTF-8 文件（适用于无控制台启动）",
    )
    args = parser.parse_args(argv)
    if args.motor_candidate:
        os.environ["EQUIPEFFI_ENABLE_MOTOR_CANDIDATE"] = "1"

    if args.core_only and not args.status:
        parser.error("--core-only 只能与 --status 同时使用")
    selection = {}
    if args.standard is not None:
        from .composition import resolve_standard_code

        try:
            selection["standards"] = tuple(resolve_standard_code(code) for code in args.standard)
        except ValueError as exc:
            parser.error(str(exc))

    if args.status_file is not None and not args.status:
        parser.error("--status-file 只能与 --status 同时使用")
    status_file = args.status_file.expanduser() if args.status_file is not None else None
    if status_file is not None:
        try:
            if _status_file_conflicts_with_database(status_file):
                parser.error("诊断报告不能写入应用数据库文件，请选择其他文件名")
        except OSError as exc:
            return _report_status_file_error(status_file, exc)

    desktop_requested = args.qt or args.gui
    if desktop_requested and args.status:
        parser.error("--qt/--gui 不能与 --status 同时使用")
    if args.status:
        if args.core_only:
            selection["core_only"] = True
        if status_file is not None:
            try:
                initial = _start_status_file(status_file)
            except OSError as exc:
                return _report_status_file_error(status_file, exc)
        try:
            status = _runtime_status(**selection)
        except Exception as exc:
            status = {
                "ready": False,
                "stage": "runtime_error",
                "error": f"{type(exc).__name__}: {exc}",
                "traceback": traceback.format_exc(),
            }
        payload = json.dumps(status, ensure_ascii=False, indent=2)
        if status_file is not None:
            try:
                _finish_status_file(status_file, initial, payload)
            except OSError as exc:
                return _report_status_file_error(status_file, exc)
        if sys.stdout is not None:
            # Frozen Windows apps can inherit a redirected stream using the
            # system ANSI code page. JSON escapes preserve every unencodable
            # character; the dedicated status file always remains UTF-8.
            encoding = getattr(sys.stdout, "encoding", None)
            if encoding:
                try:
                    payload.encode(encoding)
                except UnicodeEncodeError:
                    payload = json.dumps(status, ensure_ascii=True, indent=2)
            print(payload)
        return 0 if status["ready"] else 1
    if desktop_requested or not argv or args.motor_candidate or args.standard is not None:
        from .composition import launch_qt

        return launch_qt(**selection)
    parser.error("请使用 --qt/--gui 启动桌面程序，或使用 --status 检查运行环境")


if __name__ == "__main__":
    raise SystemExit(main())
