"""实测当前离心泵统一模板的读取和正式批量评价。

测量内容（都是**实测**，不预设阈值）：
- 生成后文件大小
- `ooxml_reader` 读取耗时与峰值内存
- 正式批量评价与结果写回耗时、读取与评价覆盖的行数
- 通过 `--trace-batch-memory` 额外采样批量评价与写回期间的 Python 分配峰值

用法::

    python tools/measure_v6_capacity.py --json outputs/pump-capacity.json
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
import tracemalloc
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path

import openpyxl

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from equipeffi.application.services.workbook_evaluation_service import WorkbookEvaluationService
from equipeffi.composition import create_batch_evaluation_service
from equipeffi.infrastructure.excel.ooxml_reader import OOXMLWorkbook
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths

PUMP_SHEET = "离心泵"
FIRST_DATA_ROW = 4
SCENARIOS: tuple[int, ...] = (3, 100, 1000, 10000)

CATEGORY_CYCLE = ("单级单吸清水离心泵", "单级双吸清水离心泵", "管道清水离心泵",
                  "多级清水离心泵", "轻型多级清水离心泵（立式）",
                  "轻型多级清水离心泵（卧式）", "单级石油化工离心泵",
                  "多级石油化工离心泵", "其他类别", "不确定类别")
SUCTION_CYCLE = ("单吸", "双吸")


@dataclass
class Scenario:
    rows: int
    file_size_bytes: int = 0
    read_seconds: float = 0.0
    peak_memory_bytes: int = 0
    rows_read: int = 0
    batch_seconds: float = 0.0
    batch_peak_memory_bytes: int | None = None
    batch_rows: int = 0
    input_error_rows: int = 0
    execution_error_rows: int = 0
    conclusion_rows: dict[str, int] = field(default_factory=dict)
    source_unchanged: bool = False
    notes: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return (self.rows_read == self.batch_rows == self.rows
                and self.execution_error_rows == 0 and self.source_unchanged)

    def as_dict(self) -> dict:
        return {"rows_written": self.rows,
                "file_size_bytes": self.file_size_bytes,
                "read_seconds": round(self.read_seconds, 4),
                "peak_memory_bytes": self.peak_memory_bytes,
                "rows_read": self.rows_read,
                "truncated": min(self.rows_read, self.batch_rows) < self.rows,
                "batch_seconds": round(self.batch_seconds, 4),
                "batch_peak_memory_bytes": self.batch_peak_memory_bytes,
                "batch_rows": self.batch_rows,
                "input_error_rows": self.input_error_rows,
                "execution_error_rows": self.execution_error_rows,
                "conclusion_rows": self.conclusion_rows,
                "source_unchanged": self.source_unchanged,
                "passed": self.passed,
                "notes": self.notes}


def _fill(workbook, rows: int) -> None:
    sheet = workbook[PUMP_SHEET]
    for index in range(rows):
        row = FIRST_DATA_ROW + index
        sheet[f"A{row}"] = index + 1
        sheet[f"B{row}"] = f"设备{index + 1}"
        sheet[f"C{row}"] = f"M-{index + 1:05d}"
        sheet[f"D{row}"] = (index % 5) + 1
        sheet[f"E{row}"] = "1号车间"
        sheet[f"F{row}"] = CATEGORY_CYCLE[index % len(CATEGORY_CYCLE)]
        sheet[f"G{row}"] = 100 + index
        sheet[f"H{row}"] = 30 + (index % 20)
        sheet[f"I{row}"] = 2900
        sheet[f"J{row}"] = 45 + (index % 30)
        sheet[f"K{row}"] = SUCTION_CYCLE[index % 2]
        sheet[f"L{row}"] = 1 if "单级" in CATEGORY_CYCLE[index % len(CATEGORY_CYCLE)] else 2
        sheet[f"M{row}"] = 75 + (index % 15)


def measure(rows: int, workdir: Path, template: Path, service: WorkbookEvaluationService,
            *, trace_batch_memory: bool = False) -> Scenario:
    scenario = Scenario(rows=rows)
    target = workdir / f"pump_{rows}.xlsx"
    workbook = openpyxl.load_workbook(template)
    try:
        _fill(workbook, rows)
        workbook.save(target)
    finally:
        workbook.close()
    scenario.file_size_bytes = target.stat().st_size

    # 冷读（不预热），测量真实读取代价。
    tracemalloc.start()
    start = time.perf_counter()
    try:
        with OOXMLWorkbook(target) as book:
            grid = book.rows(PUMP_SHEET)
        scenario.read_seconds = time.perf_counter() - start
        _, scenario.peak_memory_bytes = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    data_rows = [row for row in grid[FIRST_DATA_ROW - 1:] if row and row[0] not in (None, "")]
    scenario.rows_read = len(data_rows)

    # 关键行内容保真：首行 / 末行都必须读到。
    if data_rows:
        scenario.notes.append(f"first_A={data_rows[0][0]!r}")
        scenario.notes.append(f"last_A={data_rows[-1][0]!r}")
    source_sha = sha256(target.read_bytes()).hexdigest()
    if trace_batch_memory:
        tracemalloc.start()
    try:
        start = time.perf_counter()
        outcome = service.evaluate_workbook(target, destination=workdir / f"result_{rows}.xlsx", persist=False)
        scenario.batch_seconds = time.perf_counter() - start
        if trace_batch_memory:
            _, scenario.batch_peak_memory_bytes = tracemalloc.get_traced_memory()
    finally:
        if trace_batch_memory:
            tracemalloc.stop()
    scenario.batch_rows = outcome.summary.data_row_count
    scenario.input_error_rows = outcome.summary.input_error_rows
    scenario.execution_error_rows = outcome.summary.execution_error_rows
    scenario.conclusion_rows = outcome.summary.conclusion_rows
    scenario.source_unchanged = source_sha == sha256(target.read_bytes()).hexdigest()
    return scenario


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", type=Path, default=None)
    parser.add_argument("--rows", type=int, nargs="+", default=SCENARIOS)
    parser.add_argument("--trace-batch-memory", action="store_true",
                        help="采样批量评价与写回期间的 Python 分配峰值，会增加耗时")
    args = parser.parse_args(argv)
    if any(rows <= 0 for rows in args.rows):
        parser.error("行数必须为正整数")

    results: list[Scenario] = []
    with tempfile.TemporaryDirectory(prefix="equipeffi-pump-capacity-") as temporary:
        workdir = Path(temporary)
        service = create_batch_evaluation_service(paths=AppDataPaths(workdir / "data"))
        template = service.export_blank_template(workdir / "template.xlsx")
        identity = service.template_identity
        template_digest = sha256(template.read_bytes()).hexdigest()
        for rows in args.rows:
            scenario = measure(rows, workdir, template, service,
                               trace_batch_memory=args.trace_batch_memory)
            results.append(scenario)
            batch_peak = ""
            if scenario.batch_peak_memory_bytes is not None:
                batch_peak = f"batch_peak={scenario.batch_peak_memory_bytes/1024/1024:>7.1f} MB "
            print(f"  rows={rows:<6} size={scenario.file_size_bytes/1024:>9.1f} KB "
                  f"read={scenario.read_seconds:>7.3f}s "
                  f"peak={scenario.peak_memory_bytes/1024/1024:>7.1f} MB "
                  f"batch={scenario.batch_seconds:>7.3f}s {batch_peak}"
                  f"read_rows={scenario.rows_read:<6} batch_rows={scenario.batch_rows:<6} "
                  f"passed={scenario.passed}", flush=True)

    passed = all(s.passed for s in results)
    payload = {"template": identity, "template_sha256": template_digest,
               "scenarios": [s.as_dict() for s in results],
               "passed": passed}
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                            encoding="utf-8")
    print()
    print("GATE: " + ("PASS" if passed else "FAIL"))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
