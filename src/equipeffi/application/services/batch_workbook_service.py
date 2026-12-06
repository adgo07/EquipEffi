"""Shared application workflow for batch input, output paths and history."""
from contextlib import contextmanager
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
import hashlib
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from time import monotonic
from typing import Any, Callable
from uuid import uuid4

from ..lifecycle import BatchRecordSnapshot
from ..ports.batch_workbook import BatchRowOutcome, BatchWorkbookUserError
from .record_history_service import BatchRecordHistoryService


class BatchCancelled(Exception):
    """The batch stopped before writing any result."""


class BatchProgress:
    """Coordinate cancellation and progress without depending on a GUI."""

    def __init__(self, report: Callable[[int, int, float | None, bool], None]):
        self._report = report
        self._lock = Lock()
        self._cancelled = False
        self._saving = False
        self._started = self._updated = 0.0
        self._total = self._completed = 0

    def request_cancel(self) -> bool:
        with self._lock:
            if self._saving:
                return False
            self._cancelled = True
            return True

    def check_cancelled(self) -> None:
        with self._lock:
            if self._cancelled:
                raise BatchCancelled

    def start_rows(self, total: int) -> None:
        self.check_cancelled()
        self._total = total
        self._started = self._updated = monotonic()
        self._report(0, total, None, False)

    def row_completed(self) -> None:
        self.check_cancelled()
        self._completed += 1
        current = monotonic()
        if current - self._updated >= 0.25 or self._completed == self._total:
            remaining = (current - self._started) * (self._total - self._completed) / self._completed
            self._report(self._completed, self._total, remaining, False)
            self._updated = current

    def begin_save(self) -> None:
        with self._lock:
            if self._cancelled:
                raise BatchCancelled
            self._saving = True
        self._report(self._completed, self._total, None, True)

def _chunks(handle):
    return iter(lambda: handle.read(1024 * 1024), b"")


def _sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in _chunks(handle):
            digest.update(chunk)
    return digest.hexdigest().upper()


def publish_batch_file(temporary: Path, destination: Path, *, overwrite: bool = False) -> None:
    """Publish a complete file atomically, with exclusive creation by default."""
    if overwrite:
        os.replace(temporary, destination)
    elif os.name == "nt":
        os.rename(temporary, destination)
    else:
        os.link(temporary, destination)


@contextmanager
def source_snapshot(source: Path, *, progress: BatchProgress | None = None):
    """Capture once; every workbook port opens the same private copy."""
    with TemporaryDirectory(prefix="equipeffi-workbook-") as directory:
        snapshot = Path(directory) / source.name
        digest = hashlib.sha256()
        with source.open("rb") as original, snapshot.open("wb") as copy:
            before = os.fstat(original.fileno())
            for chunk in _chunks(original):
                if progress is not None:
                    progress.check_cancelled()
                copy.write(chunk)
                digest.update(chunk)
            after = os.fstat(original.fileno())
            if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                raise BatchWorkbookUserError("读取时输入工作簿发生变化，请重新选择文件。")
        if progress is not None:
            progress.check_cancelled()
        yield snapshot, digest.hexdigest().upper()


def parse_quantity(value: Any) -> tuple[Decimal | None, str | None]:
    """解析并校验「数量」：必填、正整数、> 0（Owner 规则 8）。

    Excel 的 Data Validation **只是辅助**，用户可以直接粘贴绕过它，因此软件
    必须自己执行同一条规则。空白**不得**默认按 1 处理。

    返回 ``(数量, None)`` 或 ``(None, 原因)``。
    """

    if value in (None, ""):
        return None, "缺少数量"
    text = str(value).strip()
    try:
        number = Decimal(text)
    except (InvalidOperation, ValueError, TypeError):
        return None, f"数量应为正整数（当前为「{text}」）"
    if not number.is_finite():
        return None, f"数量应为正整数（当前为「{text}」）"
    if number != number.to_integral_value():
        return None, f"数量应为正整数，不得为小数（当前为「{text}」）"
    if number <= 0:
        return None, f"数量应为大于 0 的正整数（当前为「{text}」）"
    return number, None


@dataclass
class BatchRowIssue:
    """批量结果中需要关注的一行。"""

    row_number: int
    kind: str          # INPUT_ERROR / INPUT_WARNING / EXECUTION_ERROR / UNEVALUATED
    reason: str
    quantity: int | None = None
    sheet_name: str = ""
    field_label: str = ""
    cells: tuple[str, ...] = ()
    current_values: tuple[str, ...] = ()
    allowed_values: tuple[str, ...] = ()

    def as_dict(self) -> dict:
        result = {"row": self.row_number, "kind": self.kind,
                  "reason": self.reason, "quantity": self.quantity}
        if self.sheet_name:
            result["sheet_name"] = self.sheet_name
        if self.field_label:
            result["field_label"] = self.field_label
        for key in ("cells", "current_values", "allowed_values"):
            if values := getattr(self, key):
                result[key] = list(values)
        return result


@dataclass
class BatchEvaluationSummary:
    """一次批量评价的可序列化总结（`batch_record.summary_json` 的内容）。

    两个维度**分开**记录，不得混用：

    ```text
    行维度：data_row_count / concluded_rows / input_error_rows / execution_error_rows
    数量维度（台）：total_quantity / evaluated_quantity / conclusion_quantities
    ```
    """

    data_row_count: int = 0
    total_quantity: int = 0
    evaluated_quantity: int = 0
    concluded_rows: int = 0
    unevaluated_rows: int = 0
    input_error_rows: int = 0
    execution_error_rows: int = 0
    #: 正式结论 → 台数（**数量加权**）。
    conclusion_quantities: dict[str, int] = field(default_factory=dict)
    #: 正式结论 → 行数（辅助口径）。
    conclusion_rows: dict[str, int] = field(default_factory=dict)
    #: 输入错误行的合法数量（**辅助信息**，不计入正式评价数量）。
    input_error_quantity: int = 0
    execution_error_quantity: int = 0
    unevaluated_quantity: int = 0
    issues: list[BatchRowIssue] = field(default_factory=list)
    testing_standards: set[str] = field(default_factory=set)
    location_quantities: dict[str, int] = field(default_factory=dict)
    location_unspecified_quantity: int = 0
    location_standard_summaries: dict[str, dict[str, dict[str, Any]]] = field(default_factory=dict)

    def count_location(self, location: Any, standard_code: str, outcome: BatchRowOutcome) -> None:
        quantity = outcome.quantity
        if quantity <= 0:
            return
        label = str(location).strip() if location is not None else ""
        if label:
            self.location_quantities[label] = self.location_quantities.get(label, 0) + quantity
        else:
            self.location_unspecified_quantity += quantity
        standards = self.location_standard_summaries.setdefault(label, {})
        counts = standards.get(standard_code)
        if counts is None:
            counts = standards[standard_code] = {
                "total_quantity": 0, "input_error_quantity": 0,
                "execution_error_quantity": 0, "unevaluated_quantity": 0, "conclusion_quantities": {},
            }
        counts["total_quantity"] += quantity
        if outcome.is_input_error:
            counts["input_error_quantity"] += quantity
        elif outcome.is_execution_error:
            counts["execution_error_quantity"] += quantity
        elif not outcome.evaluated:
            counts["unevaluated_quantity"] += quantity
        else:
            conclusions = counts["conclusion_quantities"]
            conclusions[outcome.conclusion] = conclusions.get(outcome.conclusion, 0) + quantity

    def as_dict(self) -> dict:
        summary = {
            "data_row_count": self.data_row_count,
            "total_quantity": self.total_quantity,
            "evaluated_quantity": self.evaluated_quantity,
            "concluded_rows": self.concluded_rows,
            "unevaluated_rows": self.unevaluated_rows,
            "input_error_rows": self.input_error_rows,
            "execution_error_rows": self.execution_error_rows,
            "conclusion_quantities": dict(sorted(self.conclusion_quantities.items())),
            "conclusion_rows": dict(sorted(self.conclusion_rows.items())),
            "input_error_quantity": self.input_error_quantity,
            "execution_error_quantity": self.execution_error_quantity,
            "unevaluated_quantity": self.unevaluated_quantity,
            "issues": [issue.as_dict() for issue in self.issues],
            **({"testing_standards": sorted(self.testing_standards)} if self.testing_standards else {}),
            **({"location_quantities": dict(sorted(self.location_quantities.items()))}
               if self.location_quantities else {}),
            **({"location_unspecified_quantity": self.location_unspecified_quantity}
               if self.location_unspecified_quantity else {}),
        }
        if self.location_standard_summaries:
            summary["location_standard_summaries"] = {
                location: {
                    code: counts | {"conclusion_quantities": dict(sorted(counts["conclusion_quantities"].items()))}
                    for code, counts in sorted(standards.items())
                }
                for location, standards in sorted(self.location_standard_summaries.items())
            }
        return summary


@dataclass
class BatchEvaluationResult:
    batch_record_id: str
    source_workbook: str
    source_workbook_sha256: str
    result_workbook: str | None
    result_workbook_sha256: str | None
    outcomes: list[Any] = field(default_factory=list)
    summary: BatchEvaluationSummary = field(default_factory=BatchEvaluationSummary)
    evaluation_date: str = ""
    #: 结果 Workbook 已生成但批次记录写入失败时，这里带可读原因（不得静默吞错）。
    batch_record_error: str = ""

    @property
    def records_created(self) -> int:
        """Excel 批量评价产生的**单台 Record** 数——恒为 0（Owner 规则 9）。"""

        return 0

    @property
    def batch_record_saved(self) -> bool:
        return not self.batch_record_error


class BatchWorkbookService:
    def __init__(self, *, reader, writer, batch_repository=None,
                 template_identity: dict[str, str] | None = None, template_resource=None,
                 record_id_factory: Callable[[], str] | None = None, app_version: str = ""):
        self.reader = reader
        self.writer = writer
        self.batch_repository = batch_repository
        self.template_identity = dict(template_identity or {})
        self.template_resource = template_resource
        self.app_version = app_version
        self._record_id_factory = record_id_factory or (
            lambda: f"BATCH-{uuid4().hex[:12]}")

    @property
    def template_device_sheet_count(self) -> int | None:
        return getattr(self.template_resource, "device_sheet_count", None)

    def list_batch_records(self, limit: int = 50, *, keyword: str = "") -> list[BatchRecordSnapshot]:
        return BatchRecordHistoryService(self.batch_repository).list_batch_records(limit, keyword=keyword)

    def open_batch_record(self, batch_record_id: str) -> BatchRecordSnapshot:
        return BatchRecordHistoryService(self.batch_repository).open_batch_record(batch_record_id)

    def export_blank_template(self, destination: Path, *, overwrite: bool = False) -> Path:
        if self.template_resource is None:
            raise RuntimeError("未装配正式模板资源，无法输出空白模板")
        return Path(self.template_resource.download_to(Path(destination), overwrite=overwrite))

    def default_destination(self, source: Path) -> Path:
        return Path(self.writer.default_destination(Path(source)))

    def _output_destination(self, source: Path, destination: Path | None) -> Path:
        target = self.default_destination(source) if destination is None else Path(destination)
        if source.resolve() == target.resolve():
            raise BatchWorkbookUserError("结果工作簿不得覆盖原始输入文件。")
        try:
            if source.samefile(target):
                raise BatchWorkbookUserError("结果工作簿不得覆盖原始输入文件。")
        except FileNotFoundError:
            pass
        return target
