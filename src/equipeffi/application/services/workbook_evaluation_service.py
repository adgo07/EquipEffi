"""统一工作簿编排：各专业服务评价，一次写出，一次追加批次记录。"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
import logging
from typing import Any

from ..lifecycle import BatchRecordSnapshot
from ..ports.batch_workbook import BatchRowOutcome
from .pump_batch_evaluation_service import (
    BatchEvaluationResult, BatchEvaluationSummary, BatchRowIssue,
    PumpBatchEvaluationService, _BatchProvenance, _sha256_of, parse_quantity,
)
from .transformer_analysis_service import TransformerAnalysisRequest, snapshot_value
from .transformer_basis_formatter import format_transformer_basis_lines
from .motor_analysis_service import HV_CATEGORY_ID, HV_STANDARD, PMSM_STANDARD, is_pmsm_category
from .motor_pmsm_analysis_service import pmsm_input_units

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
    sheets: list[dict[str, Any]] = field(default_factory=list)
    unprocessed_sheets: tuple[str, ...] = ()
    compatibility_messages: tuple[str, ...] = ()

    def as_dict(self):
        return super().as_dict() | {
            "schema_version": 2, "sheets": snapshot_value(self.sheets),
            "boiler_minimum_limit": getattr(self, "boiler_minimum_limit", {}),
            "unprocessed_sheets": list(self.unprocessed_sheets),
            "compatibility_messages": list(self.compatibility_messages)}


class WorkbookEvaluationService(PumpBatchEvaluationService):
    """保留泵逐行评价行为；变压器通过独立的同核应用服务评价。"""

    def __init__(self, analysis, transformer, *, motor=None, compressor=None, boiler=None, extended=None, extended_sheets=None, **kwargs):
        super().__init__(analysis, **kwargs)
        self.transformer = transformer
        self.motor = motor
        self.compressor = compressor
        self.extended = extended
        self.boiler = boiler
        self._devices = {
            "离心泵": ("centrifugal_pump", "GB 19762-2025", "离心泵"),
            "变压器": ("transformer", "GB 20052-2024", "transformer"),
            "工业锅炉": ("industrial_boiler", "GB 24500-2020", "boiler"),
            "空压机": ("compressor", "GB 19153-2019", "compressor"),
            "电动机": ("motor", "GB 18613-2020", "motor_lv"),
        }

        self._devices.update(extended_sheets or {})

    def evaluate_workbook(self, source: Path, *, destination: Path | None = None,
                          as_of: date | None = None, persist: bool = True):
        source = Path(source)
        as_of = as_of or date.today()
        workbook = self.reader.read(source)
        if not any(sheet.rows for sheet in workbook.sheets.values()):
            raise ValueError("没有可评价数据；未接通Sheet的内容未评价。" + " ".join(workbook.compatibility_messages))
        if self.motor is None and getattr(workbook.sheets.get("电动机"), "rows", ()):
            raise ValueError("本配置未启用电动机分析，不能评价电动机Sheet。")
        total = WorkbookEvaluationSummary(unprocessed_sheets=workbook.unprocessed_sheets, compatibility_messages=workbook.compatibility_messages)
        by_sheet = {}
        pmsm_evidence = [] if persist and self.batch_repository is not None else None
        boiler_evidence = []
        compressor_evidence = [] if persist and self.batch_repository is not None else None
        extended_evidence = {} if persist and self.batch_repository is not None else None
        for name, sheet in workbook.sheets.items():
            summary = BatchEvaluationSummary(data_row_count=len(sheet.rows))
            provenance = _BatchProvenance()
            references: list[dict[str, Any]] = []
            rows = {}
            for row in sheet.rows:
                if name == "离心泵":
                    rows[row.row_number] = self._evaluate_row(
                        row, as_of=as_of, summary=summary, provenance=provenance)
                elif name == "变压器":
                    rows[row.row_number] = self._transformer_row(
                        row, as_of, summary, references)
                elif name == "工业锅炉":
                    rows[row.row_number] = self._boiler_row(row, as_of, summary, references, boiler_evidence)
                elif name == "空压机":
                    rows[row.row_number] = self._compressor_row(row, as_of, summary, references, compressor_evidence)
                elif name == "电动机":
                    rows[row.row_number] = self._motor_row(row, as_of, summary, references, pmsm_evidence)
                else:
                    if self.extended is None or name not in self._devices:
                        raise ValueError(f"未登记的批量处理设备：{name}")
                    sheet_evidence = extended_evidence.setdefault(name, []) if extended_evidence is not None else None
                    rows[row.row_number] = self._extended_row(row, as_of, summary, references, sheet_evidence)
            by_sheet[name] = rows
            for issue in summary.issues:
                issue.sheet_name = name
            for key in ("data_row_count", "total_quantity", "evaluated_quantity",
                        "concluded_rows", "unevaluated_rows", "input_error_rows",
                        "execution_error_rows", "input_error_quantity"):
                setattr(total, key, getattr(total, key) + getattr(summary, key))
            for key in ("conclusion_quantities", "conclusion_rows"):
                target = getattr(total, key)
                for label, count in getattr(summary, key).items():
                    target[label] = target.get(label, 0) + count
            total.issues.extend(summary.issues)
            if name == "离心泵" and provenance.evaluated:
                references = [{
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
                    "calculator_version": provenance.calculator_version}]
            total.sheets.append(summary.as_dict() | {
                "sheet_name": name,
                "sheet_id": self._devices[name][0],
                "standard_code": self._devices[name][1],
                "device_type": self._devices[name][2],
                "template": sheet.template_identity,
                "evaluation_provenance": references,
            })
            if name == "电动机":
                from ...domain.devices.motor.input_contract import MOTOR_CATEGORIES
                low_categories = {c.category_id for c in MOTOR_CATEGORIES}
                requested_codes = []
                for row in sheet.rows:
                    category = (row.source_values or row.values).get("category_id")
                    code = (PMSM_STANDARD if is_pmsm_category(category) else HV_STANDARD if category == HV_CATEGORY_ID
                            else "GB 18613-2020" if category in low_categories else "")
                    requested_codes.append(code)
                codes = list(dict.fromkeys(code for code in requested_codes if code))
                total.sheets[-1]["standard_code"] = codes[0] if len(codes) == 1 else "MULTI" if codes else ""
                total.sheets[-1]["requested_standard_codes"] = codes
                total.sheets[-1]["unidentified_category_rows"] = requested_codes.count("")
                device_types = {HV_STANDARD: "motor_hv", "GB 18613-2020": "motor_lv", PMSM_STANDARD: "motor_pmsm"}
                total.sheets[-1]["device_type"] = device_types[codes[0]] if len(codes) == 1 else "MULTI" if codes else "motor"
        total.boiler_row_evidence = boiler_evidence
        total.boiler_minimum_limit = {"rows": {}, "quantities": {}}
        for item in boiler_evidence:
            limit = item.get("minimum_limit")
            if limit and not item.get("is_input_error") and not item.get("is_execution_error"):
                label = "达到限定值" if limit["met"] else "未达到限定值"
                for key, amount in (("rows", 1), ("quantities", item["quantity"])):
                    target = total.boiler_minimum_limit[key]
                    target[label] = target.get(label, 0) + amount
        destination = destination or self.writer.default_destination(source)
        result_path = self.writer.write(source, by_sheet, Path(destination),
                                        batch_summary=total.as_dict())
        result = BatchEvaluationResult(
            batch_record_id=self._record_id_factory(), source_workbook=str(source),
            source_workbook_sha256=_sha256_of(source), result_workbook=str(result_path),
            result_workbook_sha256=_sha256_of(result_path), summary=total,
            evaluation_date=as_of.isoformat(),
            outcomes=[{"sheet_name": name, "outcome": outcome}
                      for name, rows in by_sheet.items() for outcome in rows.values()])
        if persist and self.batch_repository is not None:
            try:
                self._persist_workbook(result, workbook.template_identity, pmsm_evidence, compressor_evidence,
                                       extended_evidence)
            except Exception as error:
                result.batch_record_error = f"{type(error).__name__}: {error}"
        return result

    def _boiler_row(self, row, as_of, summary, references, row_evidence):
        from .boiler_analysis_service import BoilerAnalysisRequest
        evidence = {"row": row.row_number, "raw_input": snapshot_value(row.source_values or row.values)}
        outcome = self._device_row(row, as_of, summary, references, self.boiler,
                                   BoilerAnalysisRequest, lambda trace: [], evidence=evidence)
        evidence.update(evaluation_status=outcome.evaluation_status, conclusion=outcome.conclusion,
            grade=outcome.grade, quantity=outcome.quantity, is_input_error=outcome.is_input_error,
            is_execution_error=outcome.is_execution_error, messages=list(outcome.messages))
        row_evidence.append(evidence)
        outcome.derived["boiler_o_source"] = snapshot_value(row.values.get("excel_o_source") or {})
        outcome.derived["minimum_limit"] = evidence.get("minimum_limit", {})
        return outcome

    def _compressor_row(self, row, as_of, summary, references, row_evidence=None):
        from .compressor_analysis_service import CompressorAnalysisRequest
        evidence = {"row": row.row_number, "raw_input": snapshot_value(row.source_values or row.values)} if row_evidence is not None else None
        outcome = self._device_row(row, as_of, summary, references, self.compressor,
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

    def _motor_row(self, row, as_of, summary, references, pmsm_evidence=None):
        from .motor_analysis_service import MotorAnalysisRequest
        from .motor_basis_formatter import format_motor_basis_lines
        evidence = None
        source = row.source_values or row.values
        category = source.get("category_id")
        if pmsm_evidence is not None and is_pmsm_category(category):
            evidence = {"row": row.row_number, "category_id": category, "raw_input": snapshot_value(source),
                        "input_units": pmsm_input_units(category), "standard_code": PMSM_STANDARD}
        outcome = self._device_row(row, as_of, summary, references, self.motor,
                                   MotorAnalysisRequest, format_motor_basis_lines, evidence=evidence)
        if evidence is not None:
            evidence.update(evaluation_status=outcome.evaluation_status, conclusion=outcome.conclusion,
                            grade=outcome.grade, quantity=outcome.quantity,
                            is_input_error=outcome.is_input_error, is_execution_error=outcome.is_execution_error)
            if outcome.is_input_error or outcome.is_execution_error:
                evidence["messages"] = list(outcome.messages)
            pmsm_evidence.append(evidence)
        return outcome

    def _extended_row(self, row, as_of, summary, references, row_evidence):
        from .extended_analysis import ExtendedRequest

        evidence = {} if row_evidence is not None else None
        outcome = self._device_row(row, as_of, summary, references, self.extended,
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
            summary.issues.append(BatchRowIssue(row.row_number, "INPUT_ERROR", error))
            return BatchRowOutcome(row.row_number, False, "输入错误", "INVALID_INPUT", None,
                                   messages=(error,), is_input_error=True)
        quantity = int(quantity)
        summary.total_quantity += quantity
        try:
            result = service.evaluate(request_type(row.values, as_of))
        except Exception as error:
            logging.getLogger(__name__).exception("设备批量评价执行失败，行%s", row.row_number)
            summary.execution_error_rows += 1
            reason = f"执行失败：{type(error).__name__}"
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
            if invalid_field is None and len(invalid_fields) == 1:
                invalid_field = invalid_fields[0]
            return BatchRowOutcome(row.row_number, False, "输入错误", status, None,
                                   messages=(result.explanation,), quantity=quantity,
                                   derived={"invalid_field": invalid_field} if invalid_field else {},
                                   is_input_error=True)
        if status:
            summary.concluded_rows += 1
            summary.evaluated_quantity += quantity
        else:
            summary.unevaluated_rows += 1
            summary.issues.append(BatchRowIssue(
                row.row_number, "UNEVALUATED", result.explanation, quantity))
        conclusion = result.ui_conclusion
        summary.conclusion_rows[conclusion] = summary.conclusion_rows.get(conclusion, 0) + 1
        summary.conclusion_quantities[conclusion] = summary.conclusion_quantities.get(conclusion, 0) + quantity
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
        if finalizable and reference:
            if extended:
                derived["evaluation_provenance"] = reference
                reference = {key: reference[key] for key in _EXTENDED_BATCH_IDENTITY if key in reference}
            if reference not in references:
                references.append(reference)
            if extended and evidence is not None:
                facts = result.references
                evidence.update(provenance_index=references.index(reference), sources=facts.get("sources", []))
                if "exact_thresholds" in facts:
                    evidence["exact_thresholds"] = facts["exact_thresholds"]
                elif result.thresholds:
                    evidence["thresholds"] = result.thresholds
        messages = tuple(message for message in (
            result.explanation, *basis_formatter(result.trace))
            if message)
        return BatchRowOutcome(
            row.row_number, bool(status), conclusion, status, result.grade,
            messages=messages, derived=derived,
            thresholds=result.thresholds, quantity=quantity)

    def _persist_workbook(self, result, identity, pmsm_evidence=None, compressor_evidence=None,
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
        if pmsm_evidence:
            payload["motor_pmsm_row_evidence"] = pmsm_evidence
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
            schema_version=4, created_at_utc=datetime.now(timezone.utc).isoformat()))
