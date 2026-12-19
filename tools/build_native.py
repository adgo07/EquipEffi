"""构建可审计的桌面原生发布目录。

本工具只负责调用目标机已有的 PyInstaller，不下载依赖、不修改标准数据，
并把包内 JSON/XLSX 资源显式加入构建命令。当前支持在 Windows/Linux 上构建
对应平台的 onedir 目录；构建完成后通过打包后的 ``--status`` 检查 Qt/V6 和正式泵服务。
"""
from __future__ import annotations

import argparse
from contextlib import nullcontext
import hashlib
import json
import ntpath
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from uuid import uuid4
import zipfile
from typing import Mapping, Sequence

try:
    from .build_lock import build_lock
    from .check_distribution_assets import audit_artifact, runtime_asset_paths
except ImportError:  # direct execution
    from build_lock import build_lock
    from check_distribution_assets import audit_artifact, runtime_asset_paths


ROOT = Path(__file__).resolve().parents[1]


def _source_state(root: Path) -> tuple[str, str]:
    def git(*args: str) -> str:
        return subprocess.run(
            ["git", "--no-optional-locks", "-c", "core.quotepath=true", *args], cwd=root, check=True,
            capture_output=True, text=True, encoding="utf-8", timeout=30,
        ).stdout.rstrip("\n")

    sha = git("rev-parse", "--verify", "HEAD")
    return sha, git("status", "--porcelain=v1", "--untracked-files=all")


def sha256_stream(stream) -> str:
    return hashlib.file_digest(stream, "sha256").hexdigest()


def native_sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return sha256_stream(stream)


def _native_zip_info(name: str) -> zipfile.ZipInfo:
    """生成固定时间戳的ZIP条目，保证相同构建输入得到相同封装结果。"""

    info = zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.create_system = 3
    info.external_attr = (0o755 if name.endswith(".sh") else 0o644) << 16
    return info


def package_native(
    executable: Path,
    output: Path,
    *,
    report: Path | None = None,
) -> dict[str, object]:
    """将PyInstaller onedir目录封装为可复现ZIP并返回清单摘要。

    ``executable``决定要封装的目录；目录名（通常为``equipeffi``）保留为
    ZIP顶层目录。构建报告可选地放在ZIP根目录，便于审计工具直接读取。
    """

    executable = Path(executable).resolve()
    bundle_root = executable.parent
    output = Path(output).resolve()
    if not executable.is_file():
        raise FileNotFoundError(f"原生启动文件不存在：{executable}")
    if output.is_relative_to(bundle_root):
        raise ValueError("原生ZIP输出不能放在待封装的onedir目录内")
    if report is not None:
        report = Path(report).resolve()
        if not report.is_file():
            raise FileNotFoundError(f"原生构建报告不存在：{report}")
    files = sorted(path for path in bundle_root.rglob("*") if path.is_file())
    archive_files: list[tuple[str, Path]] = [
        (f"{bundle_root.name}/{path.relative_to(bundle_root).as_posix()}", path)
        for path in files
    ]
    if report is not None:
        archive_files.append((report.name, report))
    archive_files.sort(key=lambda item: item[0])
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.name + ".tmp")
    with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name, path in archive_files:
            archive.writestr(_native_zip_info(name), path.read_bytes())
    temporary.replace(output)
    with zipfile.ZipFile(output) as archive:
        with archive.open(f"{bundle_root.name}/{executable.name}") as stream:
            executable_sha256 = sha256_stream(stream)
    return {
        "path": str(output),
        "members": [name for name, _ in archive_files],
        "sha256": native_sha256(output),
        "executable_sha256": executable_sha256,
    }


def _data_arg(source: Path, target: str, *, path_separator: str) -> str:
    return f"{source}{path_separator}{target}"


def build_native_command(
    root: Path = ROOT,
    output_dir: Path | None = None,
    *,
    tool: str | Sequence[str] = "pyinstaller",
    name: str = "equipeffi",
    path_separator: str | None = None,
) -> tuple[list[str], Path]:
    """返回不执行的PyInstaller命令和预期exe/启动文件路径。"""

    root = Path(root).resolve()
    destination = (Path(output_dir) if output_dir else root / "dist" / "native").resolve()
    # 不能直接把带相对导入的 equipeffi/entrypoint.py 当脚本交给
    # PyInstaller；独立包装器先以包方式导入它。
    entry = root / "tools" / "native_entrypoint.py"
    package = root / "src" / "equipeffi"
    manifest = package / "standard_manifest.json"
    resources = package / "resources"
    if not entry.is_file() or not manifest.is_file() or not resources.is_dir():
        raise FileNotFoundError("源码包缺少PyInstaller包装器、standard_manifest.json或resources目录")
    separator = path_separator or (";" if __import__("os").name == "nt" else ":")
    distpath = destination / "dist"
    workpath = destination / "build"
    specpath = destination / "spec"
    tool_prefix = [tool] if isinstance(tool, str) else list(tool)
    command = [
        *tool_prefix,
        "--noconfirm",
        "--clean",
        "--onedir",
        *(["--windowed"] if separator == ";" else []),
        "--name",
        name,
        "--distpath",
        str(distpath),
        "--workpath",
        str(workpath),
        "--specpath",
        str(specpath),
        "--paths",
        str(root / "src"),
        "--collect-submodules",
        "equipeffi",
        str(entry),
    ]
    for asset in runtime_asset_paths(root):
        relative = asset.relative_to(package).parent.as_posix()
        destination = f"equipeffi/{relative}" if relative != "." else "equipeffi"
        command.extend(["--add-data", _data_arg(asset, destination, path_separator=separator)])
    executable = distpath / name / (f"{name}.exe" if separator == ";" else name)
    return command, executable


def _build_subprocess_environment(
    *,
    python_path: str | None = None,
    environ: Mapping[str, str] | None = None,
    platform_name: str | None = None,
) -> dict[str, str]:
    """为PyInstaller构建子进程构造环境，Windows下隔离PATH中的外部DLL目录。"""

    environment = dict(os.environ if environ is None else environ)
    if (platform_name or os.name) != "nt":
        return environment

    windows_root = environment.get("WINDIR") or environment.get("SystemRoot")
    if not windows_root:
        raise RuntimeError("Windows原生构建需要WINDIR或SystemRoot环境变量")

    selected_python = python_path or sys.executable
    python_directory = ntpath.dirname(ntpath.abspath(selected_python))
    candidates = (
        python_directory,
        ntpath.join(windows_root, "System32"),
        windows_root,
    )
    path_entries: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        normalized = ntpath.normpath(candidate)
        key = ntpath.normcase(normalized)
        if normalized and key not in seen:
            seen.add(key)
            path_entries.append(normalized)

    # 仅收窄PATH；PYTHONPATH、代理、编码等其他构建环境仍原样传递。
    # 避免PyInstaller从Poppler/Git等外部native工具目录误收集DLL并覆盖系统依赖。
    for key in tuple(environment):
        if key.upper() == "PATH" and key != "PATH":
            del environment[key]
    environment["PATH"] = ";".join(path_entries)
    return environment


def run_native_status(
    executable: Path, root: Path, *, diagnostics: Path | None = None,
) -> dict[str, object]:
    """运行实际 EXE 并通过 UTF-8 文件读取无控制台诊断。"""
    if diagnostics is None:
        evidence = tempfile.TemporaryDirectory(prefix="native-status-", dir=executable.parent.parent)
    else:
        diagnostics.mkdir(parents=True, exist_ok=True)
        evidence = nullcontext(tempfile.mkdtemp(prefix="status-", dir=diagnostics))
    with evidence as status_dir:
        directory = Path(status_dir)
        status_file = directory / "status.json"
        profile = directory / "data"
        environment = dict(
            os.environ, PYTHONIOENCODING="utf-8", EQUIPEFFI_STATUS_DATA_DIR=str(profile),
        )
        environment.pop("PYTHONPATH", None)
        log_path = directory / "process.log"
        try:
            # Windowed exe 通过状态文件通信。常规文件不会因后代进程持有
            # PIPE 描述符而拖住父程序的 communicate。
            with log_path.open("wb") as log:
                process = subprocess.run(
                    [str(executable), "--status", "--status-file", str(status_file)],
                    cwd=root, check=False, stdin=subprocess.DEVNULL,
                    stdout=log, stderr=subprocess.STDOUT, env=environment, timeout=120,
                )
        except subprocess.TimeoutExpired as exc:
            stage = "已进入应用诊断，尚未正常退出" if status_file.is_file() else "应用未写入启动状态"
            raise RuntimeError(f"打包后的 --status 超时（{stage}）；诊断目录：{directory}") from exc

        if status_file.is_file():
            payload = json.loads(status_file.read_text(encoding="utf-8"))
        else:
            payload = {}
        if process.returncode or not status_file.is_file():
            detail = payload.get("error") if isinstance(payload, dict) else None
            raise RuntimeError(
                f"打包后的 --status 失败（返回码 {process.returncode}）："
                f"{detail or '请查看状态文件和进程日志'}；诊断目录：{directory}"
            )
        if not isinstance(payload, dict) or payload.get("ready") is not True:
            raise RuntimeError(f"打包后的 --status 未就绪；诊断目录：{directory}")
        return payload


def _build_tool_versions(python_path: str | None) -> dict[str, str | None]:
    probe = """
import json
import platform
from importlib.metadata import PackageNotFoundError, version

versions = {"python": platform.python_version()}
for package in ("PyInstaller", "PySide6"):
    try:
        versions[package.lower()] = version(package)
    except PackageNotFoundError:
        versions[package.lower()] = None
print(json.dumps(versions))
"""
    result = subprocess.run(
        [python_path or sys.executable, "-c", probe], check=True, capture_output=True,
        text=True, encoding="utf-8", timeout=30,
    )
    return json.loads(result.stdout)


def build_native(
    root: Path = ROOT,
    output_dir: Path | None = None,
    *,
    tool: str | None = None,
    python_path: str | None = None,
    name: str = "equipeffi",
    timeout: int = 600,
) -> dict[str, object]:
    """调用PyInstaller构建当前平台的onedir目录并返回构建摘要。"""

    if python_path:
        selected_tool: str | Sequence[str] = [python_path, "-m", "PyInstaller"]
    else:
        selected_tool = tool or shutil.which("pyinstaller") or ""
    if not selected_tool:
        raise FileNotFoundError("未找到PyInstaller；请在目标平台安装PyInstaller后重试")
    root = Path(root).resolve()
    command, executable = build_native_command(root, output_dir, tool=selected_tool, name=name)
    with build_lock(root, operation="原生构建"):
        git_sha, git_status = _source_state(root)
        build_id = f"{git_sha[:12]}{'-dirty' if git_status else ''}-{uuid4().hex[:12]}"
        identity = {
            "candidate_build_id": build_id,
            "git_sha": git_sha,
            "worktree_dirty": bool(git_status),
        }
        build_output = executable.parents[2]
        build_output.mkdir(parents=True, exist_ok=True)
        tool_versions = _build_tool_versions(python_path)
        entry_index = command.index(str(root / "tools" / "native_entrypoint.py"))
        with tempfile.TemporaryDirectory(prefix="entry-", dir=build_output) as entry_dir:
            source = Path(command[entry_index]).read_text(encoding="utf-8")
            entry = Path(entry_dir) / "native_entrypoint.py"
            entry.write_text(
                "from equipeffi.build_identity import _set_packaged_build_identity\n"
                f"_set_packaged_build_identity({identity!r})\n\n"
                + source,
                encoding="utf-8",
            )
            command[entry_index] = str(entry)
            subprocess.run(
                command, cwd=str(root), check=True, timeout=timeout,
                env=_build_subprocess_environment(python_path=python_path),
            )
        if _source_state(root) != (git_sha, git_status):
            raise RuntimeError("原生构建期间 Git 提交或工作区状态发生变化")
    if not executable.exists():
        raise RuntimeError(f"PyInstaller命令成功但未找到预期启动文件：{executable}")
    asset_audit = audit_artifact(executable.parent, root=Path(root))
    if not asset_audit.is_valid:
        raise RuntimeError("native目录运行资源审计失败: " + "; ".join(asset_audit.errors))
    digest = native_sha256(executable)
    warn_path = executable.parents[2] / "build" / name / f"warn-{name}.txt"
    observed_identity = {}
    diagnostics = build_output / "native-diagnostics"
    try:
        status_payload = run_native_status(executable, root, diagnostics=diagnostics)
        observed_identity = status_payload.get("software_build", {})
        if not isinstance(observed_identity, dict) or any(
            observed_identity.get(key) != value for key, value in identity.items()
        ) or not observed_identity.get("app_version"):
            raise RuntimeError("打包后的 --status 构建身份与当前构建不一致")
        desktop = status_payload.get("desktop", {})
        qt_capable = (
            isinstance(desktop, dict)
            and desktop.get("surface") == "PySide6 Qt"
            and desktop.get("available") is True
        )
        status_ready = qt_capable
        qt_environment = {
            "surface": desktop.get("surface", "") if isinstance(desktop, dict) else "",
            "available": qt_capable,
            "status_ready": status_ready,
            "template_available": status_payload.get("template", {}).get("available") is True,
            "pump_profiles": status_payload.get("pump_profiles", {}),
            "storage_available": status_payload.get("storage", {}).get("available") is True,
        }
        status_error = "" if status_ready else "打包后的 --status 未验证 Qt 可用"
    except Exception as exc:  # 构建可保留诊断结果，由发行审计阻止不完整产物
        qt_capable = False
        status_ready = False
        qt_environment = {"surface": "PySide6 Qt", "available": False, "status_ready": False}
        status_error = f"打包后--status检查失败：{type(exc).__name__}: {exc}"
    return {
        "platform": "windows" if executable.suffix.lower() == ".exe" else "linux",
        "name": name,
        "executable": str(executable),
        "sha256": digest,
        "software_build": {
            **identity,
            "app_version": observed_identity.get("app_version") if isinstance(observed_identity, dict) else None,
        },
        "git_status_porcelain": git_status,
        "build_tool_versions": tool_versions,
        "qt_capable": qt_capable,
        "presentation_mode": "pyside6_qt" if qt_capable else "unavailable",
        "status_ready": status_ready,
        "qt_environment": qt_environment,
        "status_smoke_error": status_error,
        "status_diagnostics": str(diagnostics),
        "warnings_file": str(warn_path) if warn_path.is_file() else "",
        "command": command,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="构建EquipEffi当前平台PyInstaller桌面目录")
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist" / "native")
    parser.add_argument("--tool", default="", help="PyInstaller可执行文件路径；默认从PATH查找")
    parser.add_argument("--python", dest="python_path", default="", help="用指定的 Python 执行 -m PyInstaller，优先于 --tool。两项都省略时从 PATH 查找 pyinstaller")
    parser.add_argument("--name", default="equipeffi")
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("--report", type=Path, help="可选：将构建摘要写入JSON")
    parser.add_argument("--zip-output", type=Path, help="可选：将生成的onedir目录封装为可复现ZIP")
    args = parser.parse_args(argv)
    try:
        result = build_native(
            args.root,
            args.output_dir,
            tool=args.tool or None,
            python_path=args.python_path or None,
            name=args.name,
            timeout=args.timeout,
        )
    except (FileNotFoundError, OSError, subprocess.SubprocessError, RuntimeError) as exc:
        parser.error(str(exc))
    if args.zip_output and result.get("status_ready") is True:
        # 报告作为ZIP旁车文件保留，避免把包含ZIP自身SHA-256的报告再嵌入ZIP
        # 形成循环哈希；`--report`会在下面写入包含package摘要的完整报告。
        result["package"] = package_native(Path(str(result["executable"])), args.zip_output)
        if result["package"]["executable_sha256"] != result["sha256"]:
            parser.error("ZIP 内启动文件 SHA-256 与已验证的原生启动文件不一致")
        package_audit = audit_artifact(Path(str(result["package"]["path"])), root=args.root)
        if not package_audit.is_valid:
            parser.error("native ZIP运行资源审计失败: " + "; ".join(package_audit.errors))
    elif args.zip_output:
        result["package_error"] = "打包后的 --status 未就绪，未生成 native ZIP"
    report = args.report.resolve() if args.report else None
    if report:
        for field in ("executable", "status_diagnostics", "warnings_file"):
            if result.get(field):
                path = Path(str(result[field]))
                if path.is_relative_to(report.parent):
                    result[field] = path.relative_to(report.parent).as_posix()
        if "package" in result:
            package = result["package"]
            package_path = Path(str(package["path"]))
            if package_path.is_relative_to(report.parent):
                package["path"] = package_path.relative_to(report.parent).as_posix()
    payload = json.dumps(result, ensure_ascii=False, indent=2)
    if report:
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(payload + "\n", encoding="utf-8")
    print(payload)
    return 0 if result.get("status_ready") is True else 1


if __name__ == "__main__":
    raise SystemExit(main())
