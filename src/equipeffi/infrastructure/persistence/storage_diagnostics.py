"""Read-only inspection of the storage used during desktop startup."""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import stat

from .app_data_paths import AppDataPaths
from .migrations import USER_MIGRATIONS
from .records_migrations import RECORDS_HISTORY_TABLE, RECORDS_MIGRATIONS


def _check(path: Path, state: str, message: str, **details) -> dict:
    return dict(path=str(path), state=state, available=state != "unavailable", message=message, **details)


def _stat(path: Path):
    try:
        return path.stat()
    except FileNotFoundError:
        if path.is_symlink():
            raise OSError(f"{path} 指向不存在的位置。")
        return None


def _verify_write_access(path: Path, *, directory: bool, missing: bool = False) -> None:
    # os.access on Windows checks file attributes, not the directory ACL.
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        open_handle = kernel.CreateFileW
        open_handle.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
        open_handle.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        # OPEN_EXISTING only acquires a handle. The directory access bits are
        # FILE_ADD_FILE / FILE_ADD_SUBDIRECTORY, and the file bit is FILE_WRITE_DATA.
        access = 0x0004 if missing else 0x0002
        flags = 0x02000000 if directory else 0
        handle = open_handle(str(path.resolve()), access, 0x0007, None, 3, flags, None)
        if handle == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        kernel.CloseHandle(handle)
    elif not os.access(path, os.W_OK | (os.X_OK if directory else 0)):
        raise PermissionError(f"{path} 不可写入。")


def _directory_status(path: Path) -> dict:
    try:
        existing = path.absolute()
        info = _stat(existing)
        while info is None:
            if existing.parent == existing:
                return _check(path, "unavailable", "数据目录所在的磁盘或网络位置不可用。")
            existing = existing.parent
            info = _stat(existing)
        if not stat.S_ISDIR(info.st_mode):
            return _check(path, "unavailable", f"{existing} 已被文件占用，请先移开该文件。")
        missing = existing != path.absolute()
        _verify_write_access(existing, directory=True, missing=missing)
        if missing:
            return _check(path, "create_on_startup", "首次启动时将创建数据目录。")
        return _check(path, "ready", "数据目录可用。")
    except OSError as exc:
        return _check(path, "unavailable", "无法访问数据目录，请检查目录是否存在及当前账号的写入权限。",
                      error=str(exc))


def _database_status(path: Path, label: str, history_table: str, migrations, required_tables: dict) -> dict:
    max_version = len(migrations)
    metadata = {"supported_schema_version": max_version}
    try:
        info = _stat(path)
        if info is None:
            return _check(path, "create_on_startup", f"{label}将在首次启动时创建。", **metadata)
        if not stat.S_ISREG(info.st_mode):
            return _check(path, "unavailable", f"{label}的位置被目录或其他文件类型占用，请检查该路径。", **metadata)
        _verify_write_access(path, directory=False)
        for suffix in ("-wal", "-journal"):
            sidecar = _stat(path.with_name(path.name + suffix))
            if sidecar is not None and sidecar.st_size:
                return _check(path, "unavailable", f"{label}有尚未检查的事务日志。请关闭其他软件实例后启动应用。",
                              **metadata)
        # immutable prevents SQLite from creating locks, journals or WAL sidecars.
        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro&immutable=1", uri=True)) as connection:
            tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            history = (connection.execute(
                f"SELECT schema_version, migration_id, checksum FROM {history_table} ORDER BY schema_version"
            ).fetchall() if history_table in tables else [])
        versions = [row[0] for row in history]
        if any(not isinstance(version, int) or version < 1 for version in versions):
            return _check(path, "unavailable", f"{label}的版本记录无效，请备份原数据库并联系维护人员。",
                          **metadata)
        version = max(versions, default=0)
        metadata["schema_version"] = version
        if version > max_version:
            return _check(path, "unavailable", f"{label}由较新的软件版本创建，请使用支持此数据库版本的软件。",
                          **metadata)
        expected = [(item.schema_version, item.migration_id, item.checksum) for item in migrations[:version]]
        if history != expected or any(first <= version and table not in tables
                                      for table, first in required_tables.items()):
            return _check(path, "unavailable", f"{label}的结构或升级记录有异常，请备份原数据库并联系维护人员。",
                          **metadata)
        if not version and tables - {history_table}:
            return _check(path, "unavailable", f"{label}已有数据表但缺少升级记录，请备份原数据库并联系维护人员。",
                          **metadata)
        if version < max_version:
            return _check(path, "upgrade_on_startup", f"{label}将在启动时升级。", **metadata)
        return _check(path, "ready", f"{label}可用。", **metadata)
    except OSError as exc:
        return _check(path, "unavailable", f"无法写入{label}，请检查文件的写入权限及是否被其他程序占用。",
                      error=str(exc), **metadata)
    except sqlite3.Error as exc:
        return _check(path, "unavailable", f"无法读取{label}，请备份原数据库并联系维护人员。",
                      error=str(exc), **metadata)


def check_desktop_storage(paths: AppDataPaths) -> dict:
    """Report readiness without creating directories, files, or schema migrations."""
    directory = _directory_status(paths.root)
    database_paths = {"settings": paths.user_db, "history": paths.records_db}
    if directory["available"]:
        databases = {
            "settings": _database_status(database_paths["settings"], "设置数据库", "migration_history",
                                         USER_MIGRATIONS, {"settings": 1}),
            "history": _database_status(database_paths["history"], "分析记录数据库", RECORDS_HISTORY_TABLE,
                                        RECORDS_MIGRATIONS, {"workspace": 1, "record": 1, "batch_record": 3}),
        }
    else:
        databases = {name: _check(path, "unavailable", "请先解决数据目录问题。")
                     for name, path in database_paths.items()}
    return {"available": directory["available"] and all(db["available"] for db in databases.values()),
            "data_directory": directory, "databases": databases}
