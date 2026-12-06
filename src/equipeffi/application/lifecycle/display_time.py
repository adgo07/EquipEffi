"""桌面界面与导出文件的本地时间显示。"""
from datetime import datetime, timezone


def format_saved_time(value: str, *, include_zone: bool = True) -> str:
    """仅转换显示；UTC快照保留原值，无法解析的旧记录不猜测。"""
    if not value:
        return "未记录"
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        return stamp.astimezone().strftime("%Y-%m-%d %H:%M:%S") + ("（本地时间）" if include_zone else "")
    except (ValueError, OverflowError, OSError):
        return value
