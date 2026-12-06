"""Phase 8B：Excel 批量评价（Application 编排层）。

产品语义（Owner Phase 8）
-------------------------
```text
一次 Workbook / 一次离心泵批量评价
        → 一条 batch_record 总结记录
        → 结果 Workbook 保存逐设备详细结果
```

关键边界
--------
- **Excel 不是业务计算引擎**：每一行都调用正式 Application 契约
  `CentrifugalPumpAnalysisService.evaluate()`，不复制任何公式、等级判断或边界规则，
  也**不**绕过 Application 直接调用 Domain evaluator。
- **不得逐行调用 `analyze_and_record()`**：那是"单次分析 + 单条 Record"的产品流程，
  Excel 批量逐行调用它会创建几千条单台 Record。本模块**从不**调用 `finalize`。
- **行级独立**：一行失败不得回滚或中断其他行的合法评价；系统级失败被明确报告。
- **行号映射稳定**：每个结果都带原 Excel 行号，结果按行号排序写回。
- 行启用是语义式的（见 reader）：只填「安装位置」的行会被读取并报告问题。

统计口径（Owner Phase 8B）
--------------------------
- **数量按 Excel「数量」列加权**：某行 数量=20、结论=2级 → 批次汇总「2级 +20 台」。
- 同时分别给出：**数据行数**、**设备数量总计**、**完成正式评价数量**（台）。
- 输入错误按**行**单独统计；若该行数量本身合法，其数量只作辅助信息，
  **不得**伪装成正式评价数量。
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable

from ..ports.batch_workbook import BatchRowOutcome, BatchSourceRow, BatchSourceWorkbook
from ..lifecycle import BatchRecordSnapshot
from .batch_summary_formatter import BATCH_RECORD_FAILURE_TEXT, BATCH_ROW_FAILURE_TEXT
from .batch_workbook_service import (
    BatchEvaluationResult, BatchEvaluationSummary, BatchProgress, BatchRowIssue, BatchWorkbookService,
    _sha256_of, parse_quantity, source_snapshot,
)
from .centrifugal_pump_analysis_service import (
    CentrifugalPumpAnalysisService,
    PUMP_CATEGORIES,
    PumpAnalysisRequest,
    user_conclusion_text,
)

#: 一张 Sheet 承载清水 + 石油化工离心泵（Owner 规则 2）。
PUMP_DEVICE_TYPE = "离心泵"
PUMP_STANDARD_CODE = "GB 19762-2025"
SHEET_NAME = "离心泵"

#: 用户可见正式结论的**固定口径**（用于批次汇总与结果 Workbook）。
CONCLUDED_STATUSES: tuple[str, ...] = ("SUCCESS",)
UNEVALUATED_CONCLUSION = "无法评价"
INVALID_CONCLUSION = "输入错误"

#: 正式 Application 表示"输入不合法"的业务状态；**不是**正式评价结论。
INVALID_INPUT_STATUS = "INVALID_INPUT"
EXECUTION_ERROR_CONCLUSION = "执行失败"


@dataclass
class _BatchProvenance:
    """**单次** batch evaluation 的 provenance 累积器。

    刻意是每次调用新建的局部对象，而不是 service 实例属性（Owner Phase 8 R1 / B4）：
    这样任何相邻批次都不可能复用上一批的 Canonical / Numeric / rule 引用。
    只记录**当前批次真正执行过正式评价**的 Result。
    """

    evaluated: int = 0
    canonical_version: str = ""
    numeric_profile_id: str = ""
    canonical_package_hash: str = ""
    standard_code: str = ""
    standard_year: str = ""
    data_versions: list[str] = field(default_factory=list)
    rule_profiles: list[str] = field(default_factory=list)
    calculator_version: str = ""
    result_contract_version: str = ""

    def observe(self, result) -> None:
        self.evaluated += 1
        references = _version_references(result)
        if not self.canonical_version:
            self.canonical_version = references.get("canonical_version", "")
        if not self.numeric_profile_id:
            self.numeric_profile_id = references.get("numeric_profile_id", "")
        if not self.canonical_package_hash:
            self.canonical_package_hash = references.get("canonical_package_hash", "")
        if not self.standard_code:
            self.standard_code = references.get("standard_code", "")
        if not self.standard_year:
            self.standard_year = references.get("standard_year", "")
        data_version = references.get("data_version", "")
        if data_version and data_version not in self.data_versions:
            self.data_versions.append(data_version)
        rule_profile = references.get("rule_profile", "")
        if rule_profile and rule_profile not in self.rule_profiles:
            self.rule_profiles.append(rule_profile)
        for attribute, key in (
            ("calculator_version", "calculator_version"),
            ("result_contract_version", "result_contract_version"),
        ):
            if not getattr(self, attribute):
                setattr(self, attribute, references.get(key, ""))


def _request_from_row(row: BatchSourceRow, *, as_of: date) -> PumpAnalysisRequest:
    """把 Excel 行投影成正式 Application 请求。

    只使用**正式输入字段**；模板中的旧计算结果列不会进入请求。

    ```text
    设备类别 -> product_category      流量 -> QBEP
    扬程     -> HBEP                  额定转速 -> speed
    泵效率   -> efficiency            单吸/双吸 -> suction
    级数     -> stages
    型号     -> equipment_no          安装位置 -> project_name
    ```

    `设备名称` 是 Excel 载体字段（用于人工识别设备），**不在**正式请求契约中，
    因此不参与业务计算；它仍原样保留在结果 Workbook 与批次来源文件中。
    """

    values = row.values
    return PumpAnalysisRequest(
        product_category=str(values.get("category") or "").strip(),
        as_of=as_of,
        QBEP=values.get("flow", ""),
        HBEP=values.get("head", ""),
        speed=values.get("speed", ""),
        efficiency=values.get("efficiency", ""),
        suction=str(values.get("suction") or "").strip(),
        stages=values.get("stages", ""),
        equipment_no=str(values.get("model") or "").strip(),
        project_name=str(values.get("location") or "").strip(),
    )


class PumpBatchEvaluationService(BatchWorkbookService):
    """把「离心泵」Sheet 的每一行交给正式 Application 评价。"""

    def __init__(self, analysis: CentrifugalPumpAnalysisService, *,
                 reader, writer, batch_repository=None,
                 template_identity: dict[str, str] | None = None, template_resource=None,
                 record_id_factory: Callable[[], str] | None = None, app_version: str = ""):
        super().__init__(reader=reader, writer=writer, batch_repository=batch_repository,
                         template_identity=template_identity, template_resource=template_resource,
                         record_id_factory=record_id_factory, app_version=app_version)
        self.analysis = analysis

    def preflight_workbook(self, source: Path) -> BatchSourceWorkbook:
        source = Path(source)
        with source_snapshot(source) as (snapshot, _):
            workbook = self.reader.read(snapshot)
        if not workbook.rows:
            raise ValueError("没有可评价数据，请填写离心泵Sheet。")
        return replace(workbook, path=str(source))

    # -- 主流程 ------------------------------------------------------------

    def evaluate_workbook(self, source: Path, *, destination: Path | None = None,
                          as_of: date | None = None, persist: bool = True,
                          progress: BatchProgress | None = None):
        """读取 → 逐行正式评价 → 写结果 Workbook → 记一条 batch_record。

        持久化时点（Owner Phase 8B）：必须在「正式批量评价完成 + 结果 Workbook
        已成功生成 + output SHA-256 已取得」**之后**才写 `batch_record`。
        若评价完成但结果文件保存失败 → 向上抛出，**不**写"成功完成"的批次记录。
        若结果文件已生成但批次记录写入失败 → 结果照常返回，并带可读的
        `batch_record_error`，由界面明确告知用户，**不得静默吞错**。
        """

        source = Path(source)
        as_of = as_of or date.today()
        destination = self._output_destination(source, destination)
        if progress is not None:
            progress.check_cancelled()
        with source_snapshot(source, progress=progress) as (snapshot, source_sha):
            workbook = self.reader.read(snapshot)
            if progress is not None:
                progress.start_rows(len(workbook.rows))
            summary = BatchEvaluationSummary(data_row_count=len(workbook.rows))
            outcomes: dict[int, BatchRowOutcome] = {}
            provenance = _BatchProvenance()

            for row in workbook.rows:
                outcome = outcomes[row.row_number] = evaluate_pump_row(
                    self.analysis, row, as_of=as_of, summary=summary, provenance=provenance)
                summary.count_location(row.values.get("location"), PUMP_STANDARD_CODE, outcome)
                if progress is not None:
                    progress.row_completed()

            if progress is not None:
                progress.begin_save()
            result_path = self.writer.write(snapshot, outcomes, destination)
        result_sha = _sha256_of(result_path)

        result = BatchEvaluationResult(
            batch_record_id=self._record_id_factory(),
            source_workbook=str(source),
            source_workbook_sha256=source_sha,
            result_workbook=str(result_path) if result_path else None,
            result_workbook_sha256=result_sha,
            outcomes=[outcomes[key] for key in sorted(outcomes)],
            summary=summary,
            evaluation_date=as_of.isoformat(),
        )
        if persist and self.batch_repository is not None:
            try:
                self._persist(result, provenance, workbook.template_identity)
            except Exception:  # noqa: BLE001 - 明确报告，不中断结果交付
                logging.getLogger(__name__).exception("批次记录保存失败")
                result.batch_record_error = BATCH_RECORD_FAILURE_TEXT
        return result

    # -- 持久化 ------------------------------------------------------------

    def _persist(self, result: BatchEvaluationResult,
                 provenance: "_BatchProvenance",
                 source_template_identity: dict[str, str] | None = None) -> None:
        from ...application.lifecycle import BatchRecordSnapshot

        summary = result.summary
        identity = dict(source_template_identity or self.template_identity)
        # 只允许使用**当前批次**真正执行过正式评价所得的引用；
        # 若本批在进入正式评价前就全部失败，这几个字段保持空，
        # 按现有结构采取最诚实的表示（不伪造 Result、不沿用上一批）。
        references = {
            "canonical_version": provenance.canonical_version,
            "numeric_profile_id": provenance.numeric_profile_id,
            "canonical_package_hash": provenance.canonical_package_hash,
        }
        summary_snapshot = summary.as_dict()
        template_snapshot = {
            "template_id": identity.get("template_id", ""),
            "template_version": identity.get("template_version", ""),
            "asset_sha256": identity.get("asset_sha256", ""),
            "template_contract_revision": identity.get(
                "template_contract_revision", ""),
            "sheet_id": identity.get("sheet_id", ""),
            "sheet_contract_revision": identity.get(
                "sheet_contract_revision", ""),
        }
        # 只从本次 Reader 的结构识别结果传来源；默认模板配置不能代替
        # 输入 Workbook 的身份来源证据。
        identity_source = str(
            (source_template_identity or {}).get("identity_source") or ""
        ).strip()
        template_snapshot["identity_source"] = identity_source
        if layout := (source_template_identity or {}).get("download_layout_revision"):
            template_snapshot["download_layout_revision"] = layout
        summary_snapshot["template"] = template_snapshot
        data_version = (provenance.data_versions[0]
                        if len(provenance.data_versions) == 1 else None)
        summary_snapshot["evaluation_provenance"] = {
            "standard_code": provenance.standard_code or None,
            "standard_year": provenance.standard_year or None,
            # 标准身份由标准号和年份表达；结果引用没有独立 standard_version。
            "standard_version": None,
            "data_version": data_version,
            "data_versions": list(provenance.data_versions),
            "rule_profiles": list(provenance.rule_profiles),
            # _pack_reference 提供 rule_profile，不提供规则集版本。
            "ruleset_version": None,
            "calculator_version": provenance.calculator_version or None,
            "result_contract_version": provenance.result_contract_version or None,
            "canonical_version": provenance.canonical_version or None,
            "canonical_package_hash": provenance.canonical_package_hash or None,
            "numeric_profile_id": provenance.numeric_profile_id or None,
        }
        self.batch_repository.append_batch_record(BatchRecordSnapshot(
            batch_record_id=result.batch_record_id,
            standard_code=PUMP_STANDARD_CODE,
            device_type=PUMP_DEVICE_TYPE,
            sheet_name=SHEET_NAME,
            evaluation_date=result.evaluation_date or date.today().isoformat(),
            source_file_name=Path(result.source_workbook).name,
            source_workbook=result.source_workbook,
            source_workbook_sha256=result.source_workbook_sha256,
            result_workbook=result.result_workbook,
            result_workbook_sha256=result.result_workbook_sha256,
            output_file_name=(Path(result.result_workbook).name
                              if result.result_workbook else ""),
            template_id=identity.get("template_id", ""),
            template_version=identity.get("template_version", ""),
            template_sha256=identity.get("asset_sha256", ""),
            data_row_count=summary.data_row_count,
            total_quantity=summary.total_quantity,
            evaluated_quantity=summary.evaluated_quantity,
            # 兼容既有列（003 引入）：行数口径与"完成正式评价"口径分开。
            total_rows=summary.data_row_count,
            evaluated_count=summary.concluded_rows,
            unevaluated_count=summary.unevaluated_rows,
            invalid_count=(summary.input_error_rows + summary.execution_error_rows),
            summary=summary_snapshot,
            app_version=self.app_version,
            canonical_version=references.get("canonical_version", ""),
            numeric_profile_id=references.get("numeric_profile_id", ""),
            schema_version=4,
            created_at_utc=datetime.now(timezone.utc).isoformat(),
        ))


def evaluate_pump_row(analysis: CentrifugalPumpAnalysisService, row: BatchSourceRow, *,
                      as_of: date, summary: BatchEvaluationSummary,
                      provenance: _BatchProvenance) -> BatchRowOutcome:
    quantity, quantity_error = parse_quantity(row.values.get("quantity"))

    if quantity_error:
        # 输入问题：不属于正式评价结论；按**行**单独统计。
        summary.input_error_rows += 1
        summary.issues.append(BatchRowIssue(
            row.row_number, "INPUT_ERROR", quantity_error, field_label="数量"))
        return BatchRowOutcome(
            row_number=row.row_number, evaluated=False,
            conclusion=INVALID_CONCLUSION, evaluation_status=None, grade=None,
            messages=(quantity_error,), derived={},
            quantity=0, is_input_error=True)

    summary.total_quantity += int(quantity)

    try:
        request = _request_from_row(row, as_of=as_of)
        evaluated = analysis.evaluate(request)
    except Exception:  # noqa: BLE001 - 单行系统异常不得中断整批
        logging.getLogger(__name__).exception("离心泵批量评价执行失败，行%s", row.row_number)
        # 系统执行失败：不属于正式评价结论，且不得伪装成业务结论。
        summary.execution_error_rows += 1
        summary.execution_error_quantity += int(quantity)
        summary.issues.append(BatchRowIssue(
            row.row_number, "EXECUTION_ERROR",
            BATCH_ROW_FAILURE_TEXT, int(quantity)))
        return BatchRowOutcome(
            row_number=row.row_number, evaluated=False,
            conclusion=EXECUTION_ERROR_CONCLUSION, evaluation_status=None,
            grade=None,
            messages=(BATCH_ROW_FAILURE_TEXT,),
            derived={}, quantity=int(quantity), is_execution_error=True)

    provenance.observe(evaluated)
    outcome = _outcome_from_result(row.row_number, evaluated, int(quantity))
    snapshot = evaluated.as_snapshot()
    status = snapshot.get("evaluation_status")

    # `INVALID_INPUT` **不是**正式评价结论（Owner Phase 8 R1 / B2）：
    # 数量本身合法时该行数量仍计入"提交设备总数量"，但**不得**计入
    # evaluated_quantity，也**不得**进入任何正式结论数量。
    if status == INVALID_INPUT_STATUS:
        summary.input_error_rows += 1
        summary.input_error_quantity += int(quantity)
        reason = (str(snapshot.get("explanation") or "").strip()
                  or "输入不合法，未形成正式评价结论")
        issue_fields = {
            "FLOW_INVALID": "flow", "HEAD_INVALID": "head", "SPEED_INVALID": "speed",
            "EFFICIENCY_INVALID": "efficiency", "CATEGORY_UNRESOLVED": "category",
            "SUCTION_INVALID": "suction", "SUCTION_CATEGORY_CONFLICT": "suction",
            "STAGES_INVALID": "stages", "STAGE_CATEGORY_CONFLICT": "stages",
        }
        fields = tuple(dict.fromkeys(issue_fields[code] for code in snapshot.get("issue_codes", ())
                                     if code in issue_fields))
        summary.issues.append(BatchRowIssue(
            row.row_number, "INPUT_ERROR", reason, int(quantity),
            allowed_values=formal_category_names() if fields == ("category",) else ()))
        return replace(
            outcome, conclusion=INVALID_CONCLUSION, is_input_error=True, invalid_fields=fields,
            messages=tuple(dict.fromkeys((*outcome.messages, reason))))

    conclusion = user_conclusion_text(evaluated)
    if status:
        summary.conclusion_rows[conclusion] = (
            summary.conclusion_rows.get(conclusion, 0) + 1)
        summary.conclusion_quantities[conclusion] = (
            summary.conclusion_quantities.get(conclusion, 0) + int(quantity))
        summary.concluded_rows += 1
        summary.evaluated_quantity += int(quantity)
    else:
        # `不确定类别` 与资料不足都**没有** `evaluation_status`：
        # 计入未评价并进入"需要关注"，而不是被静默跳过。
        summary.unevaluated_rows += 1
        summary.unevaluated_quantity += int(quantity)
        reason = str(snapshot.get("explanation") or "").strip() or conclusion
        summary.issues.append(BatchRowIssue(
            row.row_number, "UNEVALUATED", reason, int(quantity)))
    return outcome


def _version_references(result) -> dict[str, str]:
    """从**已产生的正式评价结果**读取标准身份与 pack provenance。

    标准号、标准年份、data_version 与 rule_profile 均按 Result 的正式引用
    语义提取；不存在的独立版本字段不从其他字段推造。取不到时留空。
    """

    if result is None:
        return {}
    references = dict(getattr(result, "references", None) or {})
    standard = dict(references.get("standard") or {})
    out: dict[str, str] = {}
    standard_code = str(
        standard.get("standard_code") or getattr(result, "standard_code", "") or ""
    ).strip()
    if standard_code:
        out["standard_code"] = standard_code
        year_match = re.search(r"[-—](\d{4})$", standard_code)
        if year_match:
            out["standard_year"] = year_match.group(1)
    data_version = str(standard.get("data_version") or "").strip()
    if data_version:
        # canonical_version 是既有批次列；summary 同时以 data_version 保留
        # 正式 pack reference 的原字段语义。
        out["canonical_version"] = data_version
        out["data_version"] = data_version
    profile = str(references.get("numeric_profile_id") or "").strip()
    if profile:
        out["numeric_profile_id"] = profile
    pack_hash = str(standard.get("pack_hash") or "").strip()
    if pack_hash:
        out["canonical_package_hash"] = pack_hash
    rule_profile = str(standard.get("rule_profile") or "").strip()
    if rule_profile:
        out["rule_profile"] = rule_profile
    for key in ("calculator_version", "result_contract_version"):
        value = str(references.get(key) or "").strip()
        if value:
            out[key] = value
    return out


def _outcome_from_result(row_number: int, result,
                         quantity: int = 0) -> BatchRowOutcome:
    """把正式 Application 结果投影成可写回的行结果（纯 Application，不依赖 Excel）。"""

    snapshot = result.as_snapshot()
    derived = dict((result.calculation_trace or {}).get("derived") or {})
    metrics_by_id = dict(getattr(result, "metrics_by_id", None) or {})
    messages: list[str] = []
    missing = snapshot.get("missing_fields") or []
    if missing:
        messages.append("缺少" + "、".join(str(item) for item in missing))
    explanation = str(snapshot.get("explanation") or "").strip()
    if explanation:
        messages.append(explanation)
    for warning in snapshot.get("warnings") or ():
        messages.append(str(warning))
    thresholds = dict(result.thresholds or {})
    return BatchRowOutcome(
        row_number=row_number,
        evaluated=bool(snapshot.get("evaluation_status")),
        conclusion=user_conclusion_text(result),
        evaluation_status=snapshot.get("evaluation_status"),
        grade=snapshot.get("grade"),
        messages=tuple(messages),
        derived=derived,
        thresholds=thresholds,
        metrics_by_id=metrics_by_id,
        quantity=quantity)


def formal_category_names() -> tuple[str, ...]:
    """正式类别枚举（唯一来源：Application 契约）。"""

    return tuple(item.visible_name for item in PUMP_CATEGORIES)
