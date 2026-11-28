"""Read and search immutable analysis records across all devices."""
from __future__ import annotations

from ..lifecycle import AnalysisError, BatchRecordSnapshot, RecordPage, RecordQuery, RecordSnapshot
from ..lifecycle.ports import BatchRecordRepository, RecordRepository


class RecordHistoryService:
    def __init__(self, records: RecordRepository | None):
        self._records = records

    def list_records(self, limit: int = 200) -> list[RecordSnapshot]:
        return self._records.list_records(limit) if self._records is not None else []

    def search_records(self, query: RecordQuery | None = None) -> RecordPage:
        effective = query or RecordQuery()
        if self._records is None:
            return RecordPage(records=(), total=0, offset=effective.offset, limit=effective.limit)
        return self._records.search_records(effective)

    def record_categories(self) -> tuple[str, ...]:
        if self._records is None:
            return ()
        values = self._records.distinct_values("product_category")
        return tuple(sorted(value for value in values if value))

    def open_record(self, record_id: str) -> RecordSnapshot:
        if self._records is None:
            raise AnalysisError("未装配 Record 仓储，无法打开历史记录")
        snapshot = self._records.load_record(record_id)
        if snapshot is None:
            raise AnalysisError(f"正式记录不存在: {record_id}")
        return snapshot


class BatchRecordHistoryService:
    def __init__(self, records: BatchRecordRepository | None):
        self._records = records

    def list_batch_records(self, limit: int = 50, *, keyword: str = "") -> list[BatchRecordSnapshot]:
        if self._records is None:
            return []
        if keyword.strip():
            return self._records.list_batch_records(limit=limit, keyword=keyword.strip())
        return self._records.list_batch_records(limit=limit)

    def open_batch_record(self, batch_record_id: str) -> BatchRecordSnapshot:
        if self._records is None:
            raise AnalysisError("未装配批次记录仓储，无法打开历史批次")
        snapshot = self._records.load_batch_record(batch_record_id)
        if snapshot is None:
            raise AnalysisError(f"批次记录不存在: {batch_record_id}")
        return snapshot
