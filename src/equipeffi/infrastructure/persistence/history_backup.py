"""在线导出独立历史数据库，永不覆盖当前数据库或已有备份。"""
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from ...application.services.batch_workbook_service import publish_batch_file


def copy_history(source: Path, destination: Path):
    if not source.is_file():
        raise FileNotFoundError(source)
    if destination.exists():
        raise FileExistsError(destination)
    with TemporaryDirectory(dir=destination.parent, prefix=".history-") as temp:
        staged = Path(temp) / "records.sqlite"
        with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as original:
            tables = {r[0] for r in original.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not {"record", "batch_record"} <= tables:
                raise ValueError("不是包含单台和批次记录的历史备份")
            with closing(sqlite3.connect(staged)) as backup:
                original.backup(backup)
                if backup.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                    raise ValueError("历史数据完整性检查失败")
        publish_batch_file(staged, destination)
