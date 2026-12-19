"""面向用户的显示文案（Qt 侧薄转发，Phase 5 G03 / Phase 8 统一来源）。

**Phase 8 起本模块不再定义业务文案**：唯一来源是 Application 契约
`centrifugal_pump_analysis_service`（Qt 白名单允许导入的契约模块），
这样 Qt 与 Excel 的用户可见结论**不可能**各自漂移。

`support_status` 是**发布门禁维度**，与 `evaluation_status`（业务判定）互不冒充。
UI 只显示中文文案，不泄露内部英文枚举值。

`NOT_IN_RELEASE_SCOPE` 枚举**继续保留**：它仍用于

- Phase 3/4 期间已固化的历史 Record（快照里存的就是当时的值，显示即为当时事实）；
- 其他未发布 Profile（如高压、永磁电动机）；
- 已登记的发布表面 deviation（遗留 JSON / Web / V4 等非正式入口）。
"""
from __future__ import annotations

import re
from typing import Any

from ...application.services.centrifugal_pump_analysis_service import (
    GB19762_STANDARD_CODE,
    ISSUE_CODE_LABELS,
    SUPPORT_STATUS_LABELS,
    USER_CONCLUSION_FALLBACK,
    USER_CONCLUSION_UNCERTAIN_CATEGORY,
    USER_FACING_ISSUE_KIND_LABELS,
    USER_FACING_STATUS_LABELS,
    format_metric,
    issue_code_texts,
    support_status_text,
    user_conclusion_from_snapshot,
    user_conclusion_text,
    user_grade_text,
    user_facing_issue_kind,
    user_facing_status,
)

TESTING_SUPPORT_NOTICE = "已接入的设备类别可评价并给出结论，尚待完成正式验收，结果请人工复核。"


def saved_standard_code(record) -> str:
    """兼容旧记录的空标准号及国标编号的常见排版，保留其他标准原文。"""
    code = getattr(record, "standard_code", None) or ""
    parts = re.fullmatch(r"GB\s*([0-9]+)\s*[-—–－]\s*([0-9]+)", code.strip())
    if parts and f"GB {parts[1]}-{parts[2]}" == GB19762_STANDARD_CODE:
        return GB19762_STANDARD_CODE
    return code


def saved_record_conclusion(record, result=None) -> str:
    """显示保存时的结论，保留旧泵记录的历史文案转换。"""
    stored = record.ui_conclusion
    if stored and saved_standard_code(record) != GB19762_STANDARD_CODE:
        return stored
    if result is None:
        result = getattr(record, "result_snapshot", None)
    snapshot = result or {"evaluation_status": record.evaluation_status, "grade": record.grade}
    return user_conclusion_from_snapshot(snapshot, stored)


__all__ = [
    "saved_record_conclusion",
    "saved_standard_code",
    "ISSUE_CODE_LABELS",
    "SUPPORT_STATUS_LABELS",
    "USER_CONCLUSION_FALLBACK",
    "USER_CONCLUSION_UNCERTAIN_CATEGORY",
    "USER_FACING_ISSUE_KIND_LABELS",
    "USER_FACING_STATUS_LABELS",
    "format_metric",
    "issue_code_texts",
    "support_status_text",
    "user_conclusion_text",
    "user_grade_text",
    "user_facing_issue_kind",
    "user_facing_status",
]


def format_display_number(value: Any, *, name: str = "") -> str:
    """兼容旧调用点：转发到共享的 `format_metric`。"""

    return format_metric(value, name=name)
