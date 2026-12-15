"""Phase 2 唯一正式应用切片；仅管理 UI/运行设置。"""
from ..ports.settings_repository import SettingsRepository


class SettingsService:
    KEYS = frozenset({"window.geometry", "window.state", "log.level", "last.directory"})
    LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})

    def __init__(self, repository: SettingsRepository, *, history_copy=None, records_path=None):
        self._repository = repository
        self._history_copy = history_copy
        self._records_path = records_path

    def export_history(self, destination):
        self._history_copy(self._records_path, destination)

    def restore_history_copy(self, source, directory):
        # 只恢复到空目录，保持运行中的数据库不变。
        if any(directory.iterdir()):
            raise ValueError("请选择空目录")
        self._history_copy(source, directory / self._records_path.name)

    def get(self, key: str, default: str = "") -> str:
        self._check_key(key)
        value = self._repository.get(key)
        return default if value is None else value

    def set(self, key: str, value: str) -> None:
        self._check_key(key)
        if not isinstance(value, str):
            raise TypeError("设置值必须为字符串")
        if key == "log.level" and value not in self.LEVELS:
            raise ValueError("日志级别无效")
        self._repository.set(key, value)

    @classmethod
    def _check_key(cls, key: str) -> None:
        if key not in cls.KEYS:
            raise ValueError("本阶段只允许应用设置，不能保存业务数据")
