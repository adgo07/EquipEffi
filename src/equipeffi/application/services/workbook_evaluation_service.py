"""统一工作簿编排：各专业服务评价，一次写出，一次追加批次记录。"""
from __future__ import annotations

from contextlib import nullcontext
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timezone
from functools import partial
import logging
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from ..lifecycle import BatchRecordSnapshot, snapshot_value
from ..standard_runtime import extended_support_status
from ..ports.batch_workbook import BatchRowOutcome, BatchWorkbookUserError
from ..ports.unified_workbook import UnifiedSourceWorkbook
from .batch_summary_formatter import BATCH_RECORD_FAILURE_TEXT, BATCH_ROW_FAILURE_TEXT, display_explanation
from .batch_workbook_service import (
    BatchEvaluationResult, BatchEvaluationSummary, BatchProgress, BatchRowIssue,
    _sha256_of, parse_quantity, source_snapshot,
)
from .record_history_service import BatchRecordHistoryService
from .pump_batch_evaluation_service import PUMP_STANDARD_CODE, _BatchProvenance, evaluate_pump_row
from .transformer_analysis_service import TransformerAnalysisRequest
from .transformer_basis_formatter import format_transformer_basis_lines
from .motor_analysis_service import (
    HV_CATEGORY_ID, HV_STANDARD, PMSM_STANDARD, is_pmsm_category, motor_power_efficiency_evidence,
)
from ...domain.devices.motor.rated_efficiency import RATED_ACTIVE_INPUT
from .motor_pmsm_analysis_service import pmsm_input_units
from ...domain.devices.motor.input_contract import MOTOR_CATEGORIES

_PMSM_BATCH_IDENTITY = (
    "standard_id", "standard_code", "standard_year", "canonical_version", "canonical_package_hash", "pack_id",
    "pack_sha256", "source_identity", "numeric_contract_version", "numeric_profile_id", "numeric_profile_version",
    "calculator_version", "rule_version", "ruleset_version", "result_contract_version",
)
_PMSM_SOURCE_FACTS = ("source_cell", "source_text", "power_kw", "axis", "pdf_page", "excluded_by_issue")
# Row snapshots link to this sheet-level identity by a zero-based index.
_EXTENDED_BATCH_IDENTITY = (
    "standard_code", "standard_year", "canonical_version", "pack_sha256", "source_sha256",
    "numeric_profile_id", "calculator_version", "calculator_sha256", "rule_version",
)


def _pmsm_lookup_snapshot(lookup):
    facts = {key: value for key, value in lookup.items() if key != "source_cells"}
    cells = lookup.get("source_cells")
    if cells:
        facts["source_sheet"] = cells[0]["source_sheet"]
        facts["source_cells"] = [{key: cell[key] for key in _PMSM_SOURCE_FACTS if key in cell} for cell in cells]
    return facts


@dataclass
class WorkbookEvaluationSummary(BatchEvaluationSummary):
    batch_record_id: str = ""
    app_version: str = ""
    source_file_name: str = ""
    project_name: str = ""
    processed_at: str = ""
    evaluation_date: str = ""
    lifecycle_warnings: tuple[str, ...] = ()
    sheets: list[dict[str, Any]] = field(default_factory=list)
    unprocessed_sheets: tuple[str, ...] = ()
    compatibility_messages: tuple[str, ...] = ()
    unprocessed_rows: dict[str, tuple[int, ...]] = field(default_factory=dict)

    def as_dict(self):
        return super().as_dict() | {
            "batch_record_id": self.batch_record_id, "app_version": self.app_version,
            "project_name": self.project_name,
            "source_file_name": self.source_file_name, "processed_at": self.processed_at,
            "evaluation_date": self.evaluation_date,
            "schema_version": 2, "sheets": snapshot_value(self.sheets),
            "boiler_minimum_limit": getattr(self, "boiler_minimum_limit", {}),
            "unprocessed_sheets": list(self.unprocessed_sheets),
            "compatibility_messages": list(self.compatibility_messages),
            "lifecycle_warnings": list(self.lifecycle_warnings),
            "unprocessed_rows": {name: list(rows) for name, rows in self.unprocessed_rows.items()}}


_MOTOR_STANDARD = "GB 18613-2020"
_MOTOR_DEVICE_TYPES = {_MOTOR_STANDARD: "motor_lv", HV_STANDARD: "motor_hv",
                       PMSM_STANDARD: "motor_pmsm"}
_LOW_VOLTAGE_CATEGORIES = frozenset(item.category_id for item in MOTOR_CATEGORIES)


def _motor_standard(row):
    category = (row.source_values or row.values).get("category_id")
    if is_pmsm_category(category):
        return PMSM_STANDARD
    if category == HV_CATEGORY_ID:
        return HV_STANDARD
    return _MOTOR_STANDARD if category in _LOW_VOLTAGE_CATEGORIES else ""


@dataclass(frozen=True)
class SheetPreflightCounts:
    known_quantity: int
    invalid_quantity_rows: int
    standards: tuple[str, ...]


@dataclass(frozen=True)
class _SheetRoute:
    sheet_id: str
    standard_devices: dict[str, str]
    handler: Callable
    service: Any
    row_standard: Callable | None = None


@dataclass
class _SheetBatch:
    summary: BatchEvaluationSummary
    references: list[dict[str, Any]] = field(default_factory=list)
    pump_provenance: _BatchProvenance = field(default_factory=_BatchProvenance)


class WorkbookEvaluationService:
    """通过已装配的标准服务评价统一模板中的工作表。"""

    def __init__(self, analysis=None, transformer=None, *, motor=None, compressor=None,
                 boiler=None, extended=None, extended_sheets=None,
                 selected_standard_codes=None, available_standard_codes=None, effective_dates=None,
                 reject_disabled_motor: bool = False, workbook_scope=nullcontext,
                 reader, writer, batch_repository=None,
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
        self._workbook_scope = workbook_scope
        self._effective_dates = effective_dates or {}
        self.analysis = analysis
        self.transformer = transformer
        self.motor = motor
        self.compressor = compressor
        self.boiler = boiler
        self.extended = extended
        self._routes = {
            "离心泵": _SheetRoute("centrifugal_pump", {PUMP_STANDARD_CODE: "离心泵"},
                               self._pump_row, analysis),
            "变压器": _SheetRoute("transformer", {"GB 20052-2024": "transformer"},
                               lambda row, as_of, batch, _evidence: self._transformer_row(
                                   row, as_of, batch.summary, batch.references), transformer),
            "空压机": _SheetRoute("compressor", {"GB 19153-2019": "compressor"},
                               self._compressor_row, compressor),
            "工业锅炉": _SheetRoute("industrial_boiler", {"GB 24500-2020": "boiler"},
                               self._boiler_row, boiler),
            "电动机": _SheetRoute("motor", _MOTOR_DEVICE_TYPES, self._motor_row, motor, _motor_standard),
        }
        self._routes.update({
            name: _SheetRoute(sheet_id, {code: device}, self._extended_row, extended)
            for name, (sheet_id, code, device) in (extended_sheets or {}).items()
        })
        self._reject_disabled_motor = reject_disabled_motor or (
            selected_standard_codes is None and motor is None)
        service_codes = {code for route in self._routes.values() if route.service is not None
                         for code in route.standard_devices}
        self._selected_codes = frozenset(service_codes if selected_standard_codes is None
                                         else selected_standard_codes)
        self._available_codes = self._selected_codes.intersection(service_codes)
        if available_standard_codes is not None:
            self._available_codes = self._available_codes.intersection(available_standard_codes)

    @property
    def standard_workbooks(self) -> dict[str, tuple[str, ...]]:
        return {
            code: tuple(name for name, route in self._routes.items() if code in route.standard_devices)
            for code in self._available_codes
        }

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

    def preflight_counts(self, workbook: UnifiedSourceWorkbook) -> dict[str, SheetPreflightCounts]:
        """核对本次已读取的输入行，不执行评价或新增记录。"""
        counts = {}
        for name, sheet in workbook.sheets.items():
            if not sheet.rows:
                continue
            known_quantity = invalid_rows = 0
            standards = set()
            route = self._routes[name]
            for row in sheet.rows:
                quantity, error = parse_quantity(row.values.get("quantity"))
                if error:
                    invalid_rows += 1
                else:
                    known_quantity += int(quantity)
                code = route.row_standard(row) if route.row_standard else next(iter(route.standard_devices))
                if code:
                    standards.add(code)
            counts[name] = SheetPreflightCounts(known_quantity, invalid_rows, tuple(sorted(standards)))
        return counts

    def preflight_workbook(self, source: Path) -> UnifiedSourceWorkbook:
        source = Path(source)
        with source_snapshot(source) as (snapshot, _), self._workbook_scope(snapshot):
            workbook = self._read_workbook(snapshot)
        return replace(workbook, path=str(source), sheets={
            name: replace(sheet, path=str(source)) for name, sheet in workbook.sheets.items()
        })

    def _read_workbook(self, source: Path) -> UnifiedSourceWorkbook:
        selected_sheets = frozenset(
            name for name, route in self._routes.items()
            if self._available_codes.intersection(route.standard_devices))
        read_selected = getattr(self.reader, "read_selected", None)
        workbook = (read_selected(source, selected_sheets) if read_selected is not None
                    else self.reader.read(source))
        workbook = self._selected_workbook(workbook)

        if self._reject_disabled_motor and (
                workbook.unprocessed_rows.get("电动机")
                or getattr(workbook.sheets.get("电动机"), "rows", ())):
            raise BatchWorkbookUserError("本配置未启用电动机分析，不能评价「电动机」工作表。")
        if not any(sheet.rows for sheet in workbook.sheets.values()):
            message = "没有可评价数据，请检查已启用标准对应工作表中的输入。"
            raise BatchWorkbookUserError(" ".join((message, *workbook.compatibility_messages)))
        return workbook

    def _selected_workbook(self, workbook):
        sheets = {}
        skipped = dict(workbook.unprocessed_rows)
        unprocessed = list(workbook.unprocessed_sheets)
        messages = list(workbook.compatibility_messages)
        for name, row_numbers in skipped.items():
            route = self._routes.get(name)
            reason = self._skip_reason(route and self._selected_codes.intersection(route.standard_devices))
            messages.append(self._skipped_message(name, row_numbers, reason))
        for name, sheet in workbook.sheets.items():
            route = self._routes.get(name)
            standard_codes = route.standard_devices if route else ()
            available = self._available_codes.intersection(standard_codes)
            if not available:
                unprocessed.append(name)
                if sheet.rows:
                    skipped[name] = tuple(row.row_number for row in sheet.rows)
                    reason = self._skip_reason(self._selected_codes.intersection(standard_codes))
                    messages.append(self._skipped_message(name, skipped[name], reason))
                continue
            if route.row_standard is None:
                sheets[name] = sheet
                continue
            rows = []
            skipped_by_standard = {}
            for row in sheet.rows:
                code = route.row_standard(row)
                if code and code not in available:
                    skipped_by_standard.setdefault(code, []).append(row.row_number)
                else:
                    rows.append(row)
            if skipped_by_standard:
                skipped[name] = tuple(sorted(
                    number for numbers in skipped_by_standard.values() for number in numbers))
                for code, numbers in skipped_by_standard.items():
                    reason = f"{code} {self._skip_reason(self._selected_codes.intersection({code}))}"
                    messages.append(self._skipped_message(name, numbers, reason))
            if sheet.rows and not rows:
                unprocessed.append(name)
                continue
            sheets[name] = replace(sheet, rows=tuple(rows))
        return replace(workbook, sheets=sheets, unprocessed_sheets=tuple(unprocessed),
                       compatibility_messages=tuple(messages), unprocessed_rows=skipped)

    @staticmethod
    def _skip_reason(selected_codes):
        return "所选标准不可用" if selected_codes else "标准未选用"

    @staticmethod
    def _skipped_message(name, numbers, reason):
        sample = "、".join(str(number) for number in numbers[:5])
        if len(numbers) > 5:
            sample += "等"
        return f"「{name}」第 {sample} 行共 {len(numbers)} 行未评价（{reason}），原样保留。"

    def evaluate_workbook(self, source: Path, *, destination: Path | None = None,
                          as_of: date | None = None, persist: bool = True,
                          progress: BatchProgress | None = None):
        source = Path(source)
        destination = self._output_destination(source, destination)
        as_of = as_of or date.today()
        persist_evidence = persist and self.batch_repository is not None
        evidence = {"motor": [], "compressor": []} if persist_evidence else {}
        boiler_evidence = []
        extended_evidence = {}
        if progress is not None:
            progress.check_cancelled()
        with (
            source_snapshot(source, progress=progress) as (snapshot, source_sha),
            self._workbook_scope(snapshot),
        ):
            workbook = self._read_workbook(snapshot)
            if progress is not None:
                progress.start_rows(sum(len(sheet.rows) for sheet in workbook.sheets.values()))
            total = WorkbookEvaluationSummary(
                unprocessed_sheets=workbook.unprocessed_sheets,
                compatibility_messages=workbook.compatibility_messages,
                unprocessed_rows=workbook.unprocessed_rows)
            by_sheet = {}
            for name, sheet in workbook.sheets.items():
                route = self._routes[name]
                batch = _SheetBatch(BatchEvaluationSummary(data_row_count=len(sheet.rows)))
                row_evidence = evidence.get(route.sheet_id)
                if route.sheet_id == "industrial_boiler":
                    row_evidence = boiler_evidence
                elif route.service is self.extended and persist_evidence and sheet.rows:
                    row_evidence = extended_evidence.setdefault(name, [])
                outcomes = by_sheet[name] = {}
                standard_summaries = {}
                single_standard = next(iter(route.standard_devices)) if route.row_standard is None else ""
                for row in sheet.rows:
                    first_issue = len(batch.summary.issues)
                    outcome = outcomes[row.row_number] = route.handler(row, as_of, batch, row_evidence)
                    if len(outcome.invalid_fields) == 1:
                        field = outcome.invalid_fields[0]
                        for issue in batch.summary.issues[first_issue:]:
                            if issue.kind == "INPUT_ERROR":
                                issue.field_label = sheet.field_labels.get(field, "")
                    code = route.row_standard(row) if route.row_standard else single_standard
                    location = row.values.get("location")
                    batch.summary.count_location(location, code, outcome)
                    total.count_location(location, code, outcome)
                    self._count_by_standard(standard_summaries, code, outcome)
                    if progress is not None:
                        progress.row_completed()
                locate_issues = getattr(self.reader, "locate_input_issues", None)
                if locate_issues and batch.summary.issues:
                    locate_issues(snapshot, name, sheet, outcomes, batch.summary.issues)
                for issue in batch.summary.issues:
                    issue.sheet_name = name
                self._add_summary(total, batch.summary)
                total.sheets.append(batch.summary.as_dict() | {
                    "sheet_name": name,
                    "sheet_id": route.sheet_id,
                    "template": sheet.template_identity,
                    "standard_summaries": standard_summaries,
                    "evaluation_provenance": batch.references or self._pump_references(batch.pump_provenance),
                } | self._standard_summary(route, standard_summaries))
            used_codes = {code for sheet_summary in total.sheets for code in sheet_summary["standard_summaries"]}
            total.lifecycle_warnings = tuple(
                f"{code} 尚未实施（实施日期 {effective}）"
                for code, effective in sorted(self._effective_dates.items())
                if code in used_codes and effective and as_of.isoformat() < effective
            )
            total.boiler_row_evidence = boiler_evidence
            total.boiler_minimum_limit = self._boiler_summary(boiler_evidence)
            if progress is not None:
                progress.begin_save()
            total.batch_record_id = self._record_id_factory()
            total.app_version = self.app_version
            total.source_file_name = source.name
            total.project_name = workbook.project_name
            total.processed_at = datetime.now(timezone.utc).isoformat()
            total.evaluation_date = as_of.isoformat()
            result_path = self.writer.write(snapshot, by_sheet, destination, batch_summary=total.as_dict())
        result = BatchEvaluationResult(
            batch_record_id=total.batch_record_id, source_workbook=str(source),
            source_workbook_sha256=source_sha, result_workbook=str(result_path),
            result_workbook_sha256=_sha256_of(result_path), summary=total,
            evaluation_date=as_of.isoformat(),
            outcomes=[{"sheet_name": name, "outcome": outcome}
                      for name, rows in by_sheet.items() for outcome in rows.values()])
        if persist and self.batch_repository is not None:
            try:
                self._persist_workbook(result, workbook.template_identity, evidence.get("motor"),
                                       evidence.get("compressor"), extended_evidence)
            except Exception:
                logging.getLogger(__name__).exception("批次记录保存失败")
                result.batch_record_error = BATCH_RECORD_FAILURE_TEXT
        return result

    @staticmethod
    def _count_by_standard(groups, code, outcome):
        stats = groups.get(code)
        if stats is None:
            stats = groups[code] = {
                "data_row_count": 0, "total_quantity": 0, "evaluated_quantity": 0,
                "concluded_rows": 0, "unevaluated_rows": 0, "unevaluated_quantity": 0,
                "input_error_rows": 0, "input_error_quantity": 0,
                "execution_error_rows": 0, "execution_error_quantity": 0, "conclusion_quantities": {},
            }
        stats["data_row_count"] += 1
        stats["total_quantity"] += outcome.quantity
        if outcome.is_input_error:
            stats["input_error_rows"] += 1
            stats["input_error_quantity"] += outcome.quantity
        elif outcome.is_execution_error:
            stats["execution_error_rows"] += 1
            stats["execution_error_quantity"] += outcome.quantity
        elif not outcome.evaluated:
            stats["unevaluated_rows"] += 1
            stats["unevaluated_quantity"] += outcome.quantity
        else:
            stats["concluded_rows"] += 1
            stats["evaluated_quantity"] += outcome.quantity
            distribution = stats["conclusion_quantities"]
            distribution[outcome.conclusion] = distribution.get(outcome.conclusion, 0) + outcome.quantity

    @staticmethod
    def _add_summary(total, summary):
        for key in ("data_row_count", "total_quantity", "evaluated_quantity",
                    "concluded_rows", "unevaluated_rows", "input_error_rows",
                    "execution_error_rows", "input_error_quantity", "unevaluated_quantity", "execution_error_quantity"):
            setattr(total, key, getattr(total, key) + getattr(summary, key))
        for key in ("conclusion_quantities", "conclusion_rows"):
            target = getattr(total, key)
            for label, count in getattr(summary, key).items():
                target[label] = target.get(label, 0) + count
        total.issues.extend(summary.issues)
        total.testing_standards.update(summary.testing_standards)

    @staticmethod
    def _standard_summary(route, standard_summaries):
        if route.row_standard is None:
            code, device = next(iter(route.standard_devices.items()))
            return {"standard_code": code, "device_type": device}
        codes = [code for code in standard_summaries if code]
        if len(codes) == 1:
            code, device = codes[0], route.standard_devices[codes[0]]
        else:
            code, device = ("MULTI", "MULTI") if codes else ("", route.sheet_id)
        return {"standard_code": code, "requested_standard_codes": codes,
                "unidentified_category_rows": standard_summaries.get("", {}).get("data_row_count", 0),
                "device_type": device}

    @staticmethod
    def _pump_references(provenance):
        if not provenance.evaluated:
            return []
        return [{
            "standard_code": provenance.standard_code or None,
            "standard_year": provenance.standard_year or None,
            "standard_version": None,
            "data_version": provenance.data_versions[0] if len(provenance.data_versions) == 1 else None,
            "data_versions": list(provenance.data_versions),
            "rule_profiles": list(provenance.rule_profiles),
            "ruleset_version": None,
            "result_contract_version": provenance.result_contract_version or None,
            "canonical_version": provenance.canonical_version,
            "canonical_package_hash": provenance.canonical_package_hash,
            "numeric_profile_id": provenance.numeric_profile_id,
            "calculator_version": provenance.calculator_version,
        }]

    def _pump_row(self, row, as_of, batch, _evidence):
        return evaluate_pump_row(self.analysis, row, as_of=as_of, summary=batch.summary,
                                 provenance=batch.pump_provenance)

    @staticmethod
    def _boiler_summary(evidence):
        summary = {"rows": {}, "quantities": {}}
        for item in evidence:
            limit = item.get("minimum_limit")
            if limit and not item["is_input_error"] and not item["is_execution_error"]:
                label = "达到限定值" if limit["met"] else "未达到限定值"
                for key, amount in (("rows", 1), ("quantities", item["quantity"])):
                    counts = summary[key]
                    counts[label] = counts.get(label, 0) + amount
        return summary

    def _boiler_row(self, row, as_of, batch, row_evidence):
        from .boiler_analysis_service import BoilerAnalysisRequest
        evidence = {"row": row.row_number, "raw_input": snapshot_value(row.source_values or row.values)}
        outcome = self._device_row(row, as_of, batch.summary, batch.references, self.boiler,
                                   BoilerAnalysisRequest, lambda trace: [], evidence=evidence)
        evidence.update(evaluation_status=outcome.evaluation_status, conclusion=outcome.conclusion,
            grade=outcome.grade, quantity=outcome.quantity, is_input_error=outcome.is_input_error,
            is_execution_error=outcome.is_execution_error, messages=list(outcome.messages))
        row_evidence.append(evidence)
        outcome.derived["boiler_o_source"] = snapshot_value(row.values.get("excel_o_source") or {})
        outcome.derived["minimum_limit"] = evidence.get("minimum_limit", {})
        return outcome

    def _compressor_row(self, row, as_of, batch, row_evidence):
        from .compressor_analysis_service import CompressorAnalysisRequest
        evidence = {"row": row.row_number, "raw_input": snapshot_value(row.source_values or row.values)} if row_evidence is not None else None
        outcome = self._device_row(row, as_of, batch.summary, batch.references, self.compressor,
                                   CompressorAnalysisRequest, lambda trace: [], evidence=evidence)
        if evidence is not None:
            evidence.update(evaluation_status=outcome.evaluation_status, conclusion=outcome.conclusion,
                grade=outcome.grade, quantity=outcome.quantity, is_input_error=outcome.is_input_error,
                is_execution_error=outcome.is_execution_error, messages=list(outcome.messages))
            row_evidence.append(evidence)
        return outcome

    def _transformer_row(self, row, as_of, summary, references):
        return self._device_row(row, as_of, summary, references, self.transformer,
                                TransformerAnalysisRequest, format_transformer_basis_lines)

    def _motor_row(self, row, as_of, batch, motor_evidence):
        from .motor_analysis_service import MotorAnalysisRequest
        from .motor_basis_formatter import format_motor_basis_lines
        evidence = None
        source = row.source_values or row.values
        category = source.get("category_id")
        pmsm = is_pmsm_category(category)
        code = _motor_standard(row) or next(
            code for code in _MOTOR_DEVICE_TYPES if code in self._available_codes)
        if motor_evidence is not None and (pmsm or row.values.get(RATED_ACTIVE_INPUT) not in (None, "")):
            evidence = {"row": row.row_number, "category_id": category, "raw_input": snapshot_value(source),
                        "standard_code": code}
            if pmsm:
                evidence["input_units"] = pmsm_input_units(category)
        request_type = partial(MotorAnalysisRequest, standard_code=code)
        outcome = self._device_row(row, as_of, batch.summary, batch.references, self.motor,
                                   request_type, format_motor_basis_lines, evidence=evidence)
        if row.input_warnings:
            outcome.messages += row.input_warnings
            batch.summary.issues.append(BatchRowIssue(row.row_number, "INPUT_WARNING",
                                                      " ".join(row.input_warnings), outcome.quantity))
        if evidence is not None:
            evidence.update(evaluation_status=outcome.evaluation_status, conclusion=outcome.conclusion,
                            grade=outcome.grade, quantity=outcome.quantity,
                            is_input_error=outcome.is_input_error, is_execution_error=outcome.is_execution_error)
            if outcome.is_input_error or outcome.is_execution_error:
                evidence["messages"] = list(outcome.messages)
            if power_basis := outcome.derived.get("rated_efficiency_from_power"):
                evidence["rated_efficiency_from_power"] = power_basis
            if pmsm or power_basis:
                motor_evidence.append(evidence)
        return outcome

    def _extended_row(self, row, as_of, batch, row_evidence):
        from .extended_analysis import ExtendedRequest

        evidence = {} if row_evidence is not None else None
        outcome = self._device_row(row, as_of, batch.summary, batch.references, self.extended,
                                   ExtendedRequest, lambda trace: [], evidence=evidence, extended=True)
        if evidence is not None:
            category = row.values.get("category_id")
            evidence.update(
                row=outcome.row_number,
                category_id=category if category in self.extended.profiles else None,
                quantity=outcome.quantity,
                evaluation_status=outcome.evaluation_status,
                conclusion=outcome.conclusion,
                grade=outcome.grade,
            )
            legacy_cells = (row.source_values or {}).get("legacy_input_cells")
            if legacy_cells:
                evidence["legacy_input_cells"] = legacy_cells
            numeric_ingress = (row.source_values or {}).get("excel_numeric_ingress")
            if numeric_ingress:
                evidence["excel_numeric_ingress"] = numeric_ingress
            row_evidence.append(evidence)
        return outcome

    def _device_row(self, row, as_of, summary, references, service, request_type, basis_formatter, *,
                    evidence=None, extended=False):
        quantity, error = parse_quantity(row.values.get("quantity"))
        if row.input_errors:
            summary.input_error_rows += 1
            quantity = int(quantity) if not error else 0
            summary.total_quantity += quantity
            summary.input_error_quantity += quantity
            reason = "；".join(row.input_errors)
            summary.issues.append(BatchRowIssue(row.row_number, "INPUT_ERROR", reason, quantity or None))
            return BatchRowOutcome(row.row_number, False, "输入错误", "INVALID_INPUT", None,
                                   messages=row.input_errors, quantity=quantity, is_input_error=True)
        if error:
            summary.input_error_rows += 1
            summary.issues.append(BatchRowIssue(row.row_number, "INPUT_ERROR", error, field_label="数量"))
            return BatchRowOutcome(row.row_number, False, "输入错误", "INVALID_INPUT", None,
                                   messages=(error,), is_input_error=True)
        quantity = int(quantity)
        summary.total_quantity += quantity
        try:
            result = service.evaluate(request_type(row.values, as_of))
        except Exception:
            logging.getLogger(__name__).exception("设备批量评价执行失败，行%s", row.row_number)
            summary.execution_error_rows += 1
            summary.execution_error_quantity += quantity
            reason = BATCH_ROW_FAILURE_TEXT
            summary.issues.append(BatchRowIssue(row.row_number, "EXECUTION_ERROR", reason, quantity))
            return BatchRowOutcome(row.row_number, False, "执行失败", None, None,
                                   messages=(reason,), quantity=quantity, is_execution_error=True)
        status = result.evaluation_status
        if evidence is not None and result.standard_code == "GB 24500-2020":
            evidence.update(normalized_input=result.raw_values, thresholds=result.thresholds,
                minimum_limit=result.minimum_limit, references=result.references)
        if evidence is not None and not extended:
            evidence["reason_codes"] = list(result.reason_codes)
        if status == "INVALID_INPUT":
            summary.input_error_rows += 1
            summary.input_error_quantity += quantity
            summary.issues.append(BatchRowIssue(
                row.row_number, "INPUT_ERROR", result.explanation, quantity))
            invalid_field = result.details.get("invalid_field") if extended else None
            invalid_fields = getattr(result, "invalid_fields", ())
            if invalid_field:
                invalid_fields = (invalid_field,)
            options = result.details.get("allowed_values", ()) if extended else ()
            contract = getattr(service, "input_contract", None)
            if invalid_fields == ("category_id",) and contract:
                choices = (contract.workbook_categories(row.values.get("input_contract_revision"))
                           if service is self.boiler else contract.categories)
                options = tuple(item.label for item in choices)
            elif invalid_fields == ("standard_conditions",) and service is self.transformer:
                options = tuple(item.label for item in contract.condition_options(row.values["category_id"]))
            elif len(invalid_fields) == 1 and service in (self.boiler, self.compressor):
                options = tuple(label for _, label in contract.options(row.values.get("category_id"), invalid_fields[0]))
            summary.issues[-1].allowed_values = tuple(options)
            return BatchRowOutcome(row.row_number, False, "输入错误", status, None,
                                   messages=(result.explanation,), quantity=quantity,
                                   invalid_fields=tuple(invalid_fields),
                                   is_input_error=True)
        conclusion = result.ui_conclusion
        if status:
            summary.conclusion_rows[conclusion] = summary.conclusion_rows.get(conclusion, 0) + 1
            summary.conclusion_quantities[conclusion] = summary.conclusion_quantities.get(conclusion, 0) + quantity
            summary.concluded_rows += 1
            summary.evaluated_quantity += quantity
        else:
            summary.unevaluated_rows += 1
            summary.unevaluated_quantity += quantity
            summary.issues.append(BatchRowIssue(
                row.row_number, "UNEVALUATED", result.explanation, quantity))
        if warnings := getattr(result, "input_warnings", ()):
            summary.issues.append(BatchRowIssue(row.row_number, "INPUT_WARNING", " ".join(warnings), quantity))
        # A legal terminal result can carry standard/package provenance even
        # when it needed no table lookup and therefore has no trace.
        finalizable = getattr(
            result, "finalizable",
            status in {"SUCCESS", "OUT_OF_STANDARD_SCOPE", "INSUFFICIENT_DATA"})
        reference = result.references
        if reference.get("standard_code") == "GB 24500-2020":
            reference = {key: reference[key] for key in ("standard_code", "standard_year", "canonical_version", "canonical_package_hash",
                "pack_id", "pack_sha256", "numeric_contract_version", "numeric_profile_id", "calculator_version", "rule_version",
                "result_contract_version", "source_identity", "assessment_scope")}
        if reference.get("standard_code") == "GB 19153-2019":
            if evidence is not None:
                evidence.update(normalized_input=result.raw_values, thresholds=result.thresholds,
                    lookup={key: reference[key] for key in ("table_number", "selected_power_kw", "selected_pressure_mpa", "cooling_method", "source_cells") if key in reference},
                    pack_sha256=reference["pack_sha256"], assessment_scope=reference["assessment_scope"])
            reference = {key: reference[key] for key in ("standard_code", "standard_year", "canonical_version", "canonical_package_hash",
                "pack_id", "pack_sha256", "numeric_contract_version", "numeric_profile_id", "calculator_version", "rule_version",
                "result_contract_version", "source_identity", "assessment_scope")}
        if reference.get("standard_code") == PMSM_STANDARD:
            reference = {key: reference[key] for key in _PMSM_BATCH_IDENTITY}
            if evidence is not None:
                evidence.update(
                    pack_sha256=reference["pack_sha256"], branch=result.references.get("branch"),
                    table_numbers=result.references.get("table_numbers", []),
                    thresholds={key: {"exact": value["exact"], "display": value["display_text"]}
                                for key, value in result.thresholds.items()},
                    standard_issues=result.references["standard_issues"],
                    grade_lookups={key: _pmsm_lookup_snapshot(lookup)
                                   for key, lookup in result.references.get("grade_lookups", {}).items()},
                )
        derived = {}
        if result.standard_code in _MOTOR_DEVICE_TYPES and (power_basis := motor_power_efficiency_evidence(result.trace)):
            derived["rated_efficiency_from_power"] = power_basis
        if finalizable and reference:
            if extended:
                derived["evaluation_provenance"] = reference
                reference = {key: reference[key] for key in _EXTENDED_BATCH_IDENTITY if key in reference}
            if reference not in references:
                references.append(reference)
            if extended and evidence is not None:
                facts = result.references
                evidence.update(provenance_index=references.index(reference), sources=facts.get("sources", []))
                evidence["decision_outcome"] = result.details["decision_outcome"]
                if facts.get("decisions"):
                    evidence["decision_ids"] = [rule["id"] for rule in facts["decisions"]]
                    evidence["decision_sha256"] = [rule["sha256"] for rule in facts["decisions"]]
                if "exact_thresholds" in facts:
                    evidence["exact_thresholds"] = facts["exact_thresholds"]
                elif "graph_threshold_bounds" in facts:
                    evidence["graph_threshold_bounds"] = facts["graph_threshold_bounds"]
                    evidence["thresholds"] = result.thresholds
                elif result.thresholds:
                    evidence["thresholds"] = result.thresholds
                if "parameter_derivation" in result.details:
                    evidence["parameter_derivation"] = result.details["parameter_derivation"]
                if "comparison_values" in result.details:
                    evidence["comparison_values"] = result.details["comparison_values"]
        support = extended_support_status(result.standard_code) if extended else result.support_status
        if support == "IMPLEMENTED":
            summary.testing_standards.add(result.standard_code)
        messages = tuple(message for message in (
            display_explanation(result.explanation) if extended else result.explanation, *basis_formatter(result.trace))
            if message)
        return BatchRowOutcome(
            row.row_number, bool(status), conclusion, status, result.grade,
            messages=messages, derived=derived,
            thresholds=result.thresholds, quantity=quantity)

    def _persist_workbook(self, result, identity, motor_evidence=None, compressor_evidence=None,
                          extended_evidence=None):
        summary = result.summary
        active = [sheet for sheet in summary.sheets if sheet["data_row_count"]]
        single = active[0] if len(active) == 1 else None
        sheet_codes = {sheet["standard_code"] for sheet in active}
        standard_code = next(iter(sheet_codes)) if len(sheet_codes) == 1 else ("MULTI" if active else "")
        refs = [ref for sheet in active for ref in sheet["evaluation_provenance"]]
        reference = refs[0] if refs and all(ref == refs[0] for ref in refs) else {}
        mixed_standards = standard_code == "MULTI"
        multiple_sheets = len(active) > 1
        canonical_versions = {ref.get("canonical_version", "") for ref in refs}
        numeric_profiles = {ref.get("numeric_profile_id", "") for ref in refs}
        canonical_version = next(iter(canonical_versions)) if len(canonical_versions) == 1 else ""
        numeric_profile = next(iter(numeric_profiles)) if len(numeric_profiles) == 1 else ""
        payload = summary.as_dict() | {"template": dict(identity)}
        if getattr(summary, "boiler_row_evidence", None):
            payload["boiler_row_evidence"] = summary.boiler_row_evidence
        if motor_evidence:
            pmsm_evidence = [row for row in motor_evidence if row["standard_code"] == PMSM_STANDARD]
            power_evidence = [row for row in motor_evidence if "rated_efficiency_from_power" in row]
            if pmsm_evidence:
                payload["motor_pmsm_row_evidence"] = pmsm_evidence
            if power_evidence:
                payload["motor_power_row_evidence"] = power_evidence
        if compressor_evidence:
            payload["compressor_row_evidence"] = compressor_evidence
        if extended_evidence:
            payload["extended_row_evidence"] = snapshot_value(extended_evidence)
        if single or (reference and not mixed_standards):
            payload["evaluation_provenance"] = reference
        self.batch_repository.append_batch_record(BatchRecordSnapshot(
            batch_record_id=result.batch_record_id,
            standard_code=standard_code,
            device_type=single["device_type"] if single else ("MULTI" if multiple_sheets else ""),
            sheet_name=single["sheet_name"] if single else ("MULTI" if multiple_sheets else ""),
            evaluation_date=result.evaluation_date, source_workbook=result.source_workbook,
            source_workbook_sha256=result.source_workbook_sha256,
            source_file_name=Path(result.source_workbook).name,
            result_workbook=result.result_workbook,
            result_workbook_sha256=result.result_workbook_sha256,
            output_file_name=Path(result.result_workbook).name,
            template_id=identity.get("template_id", ""),
            template_version=identity.get("template_version", ""),
            template_sha256=identity.get("asset_sha256", ""),
            total_rows=summary.data_row_count, evaluated_count=summary.concluded_rows,
            unevaluated_count=summary.unevaluated_rows,
            invalid_count=summary.input_error_rows + summary.execution_error_rows,
            data_row_count=summary.data_row_count, total_quantity=summary.total_quantity,
            evaluated_quantity=summary.evaluated_quantity, summary=payload,
            app_version=self.app_version,
            canonical_version="MULTI" if mixed_standards else canonical_version,
            numeric_profile_id="MULTI" if mixed_standards else numeric_profile,
            schema_version=4, created_at_utc=summary.processed_at))
