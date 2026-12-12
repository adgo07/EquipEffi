"""锅炉同核Application及不可变历史；不新增持久化结构。"""
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
from typing import Any
from uuid import uuid4
from ..lifecycle import RecordSnapshot, snapshot_value, stable_fingerprint
from ...domain.devices.boiler.input_contract import (
    BY_ID, CONDENSING_HEATS, CONDENSING_EFFICIENCY_WARNING_PCT, CONTRACT, STANDARD_CODE, requires_design_limit,
)
from ...domain.devices.boiler.calculator import exact_decimal, PROFILE_ID
RESULT_CONTRACT_VERSION = "boiler-result.v1"


def _threshold_display_projection(thresholds):
    return {key: value.get("display_text")
            for key, value in thresholds.items()}


@dataclass(frozen=True)
class BoilerAnalysisRequest:
    values: dict[str, Any]
    as_of: date = field(default_factory=date.today)
    standard_code: str | None = None


@dataclass(frozen=True)
class BoilerAnalysisResult:
    product_category: str
    as_of: date
    evaluation_status: str | None
    grade: str | None
    ui_conclusion: str
    thresholds: dict[str, Any]
    explanation: str
    missing_fields: tuple[str, ...]
    trace: Any
    raw_values: dict[str, Any]
    references: dict[str, Any]
    standard_code: str = STANDARD_CODE
    support_status: str = "IMPLEMENTED"
    minimum_limit: dict[str, Any] = field(default_factory=dict)
    reason_codes: tuple[str, ...] = ()
    invalid_fields: tuple[str, ...] = ()
    input_warnings: tuple[str, ...] = ()

    @property
    def thresholds_display(self) -> dict[str, str | None]:
        return _threshold_display_projection(self.thresholds)

    @property
    def finalizable(self) -> bool:
        return self.evaluation_status in {
            "SUCCESS", "OUT_OF_STANDARD_SCOPE", "INSUFFICIENT_DATA"}

    def as_snapshot(self) -> dict[str, Any]:
        result = snapshot_value(asdict(self))
        result["as_of"] = self.as_of.isoformat()
        result["finalizable"] = self.finalizable
        return result


@dataclass(frozen=True)
class BoilerAnalysisOutcome:
    result: BoilerAnalysisResult
    record: RecordSnapshot | None
    record_status: str
    record_error: str = ""


ORGANIC_NOTICE = (
    "原类别未说明换热方式。请核对系统图，在新版模板中改选仅换热或余热回收的具体类别，"
    "按需补填设计热效率，勿按水介质锅炉填报。"
)


REASONS = {"CATEGORY_INVALID": "请选择锅炉类别。", "CONTRACT_INVALID": "输入模板版本不支持，请下载最新模板并复制填报数据。",
           "INPUT_INVALID": "请补充或修正必要参数。", "OTHER_CATEGORY": "所选类别不在本标准范围。",
           "CATEGORY_UNCERTAIN": "设备类别不确定，无法判定。", "NOT_OPEN": ORGANIC_NOTICE,
           "RANGE_EXCLUDED": "已知额定参数不在本标准范围。", "MIXED_FUEL": "混烧或燃料不能唯一归类，无法判定；请向维护者提供具体燃料和工况资料。",
           "COAL_MISMATCH": "煤种与煤质未匹配当前燃烧方式的表分支，无法判定。",
           "DESIGN_LIMIT_NONPOSITIVE": "设计限定值必须大于0。"}


def get_boiler_input_contract(): return CONTRACT


def boiler_numeric_text_issue(text):
    try:
        exact_decimal(text, numeric_profile_id=PROFILE_ID)
    except ValueError as e:
        return str(e)
    return None


class BoilerAnalysisService:
    def __init__(self, pack, calculator, *, records=None,
                 pack_sha256="", app_version=""):
        self._pack = deepcopy(pack)
        self._calculator = calculator
        self._records = records
        self._pack_sha256 = pack_sha256
        self.app_version = app_version

    standard_code = STANDARD_CODE
    standard_version = "2020"
    rule_profile = "boiler"
    ruleset_version = "GB24500-2020/boiler-grade-rule.v1"
    @property
    def input_contract(self): return CONTRACT

    def evaluate(self, request):
        if request.standard_code not in (None, STANDARD_CODE):
            raise ValueError("锅炉请求标准不一致")
        values = deepcopy(request.values)
        evaluated = self._calculator.evaluate(values, self._pack)
        refs = snapshot_value(evaluated.references) | dict(standard_code=STANDARD_CODE, standard_year="2020", canonical_version="gb24500-2020.owner-20261023.v1",
                                                           canonical_package_hash=self._pack_sha256, pack_id="gb24500_2020_candidate", result_contract_version="boiler-result.v1",
                                                           source_identity=deepcopy(self._pack["source_files"]))
        normalized = snapshot_value(values)
        normalized.update(
            input_contract_revision=CONTRACT.revision_for(values.get("category_id")),
            raw_input=snapshot_value(values))
        if "fuel_source" in evaluated.references:
            normalized.update(fuel=evaluated.references["fuel"], fuel_source=evaluated.references["fuel_source"])
        normalized["normalized_numeric_values"] = {}
        fields = CONTRACT.visible_fields(values.get("category_id"), values)
        for f in fields:
            if f.unit and values.get(f.field_id) not in (None, ""):
                try:
                    x = exact_decimal(
                        values[f.field_id], numeric_profile_id=PROFILE_ID)
                    normalized["normalized_numeric_values"][f.field_id] = {"numerator": str(
                        x.numerator), "denominator": str(x.denominator), "unit": f.unit}
                except ValueError:
                    pass
        explanation = "；".join(REASONS[code] for code in evaluated.reason_codes)
        if evaluated.minimum_limit:
            limit = evaluated.minimum_limit
            label = "设计限定值" if limit["source_kind"] == "OWNER_DESIGN_LIMIT" else "限定值"
            explanation = f"{label} {limit['value']}%；" + ("达到" if limit["met"] else "未达到") + label + "。所填热效率对应以上结论。"
            if limit["source_kind"] == "COMBINED_LIMIT":
                comparison = "达到" if limit["met"] else "未达到"
                explanation = (
                    f"设计热效率 {limit['design_value']}%，表 3 三级值 {limit['table_value']}%，"
                    f"两项均须达到，取较高值 {limit['value']}% 为限定值。本机{comparison}限定值。"
                )
            elif values.get("category_id") == "organic_only":
                verdict = "达标" if limit["met"] else "未达标"
                explanation = (
                    f"热效率 {values['efficiency_pct']}%，设计热效率 {limit['value']}%，{verdict}。"
                    "仅换热按设计热效率判定，不评能效等级。"
                )
        selected = BY_ID.get(values.get("category_id"))
        condensing = selected is not None and selected.heat in CONDENSING_HEATS
        warning = ""
        if evaluated.evaluation_status == "SUCCESS":
            raw = values["efficiency_pct"]
            efficiency = exact_decimal(raw, numeric_profile_id=PROFILE_ID)
            if condensing and efficiency > CONDENSING_EFFICIENCY_WARNING_PCT:
                warning = f"所填热效率 {raw}% 超过 {CONDENSING_EFFICIENCY_WARNING_PCT}%，请核对小数点、百分数单位以及高位或低位热值基准。"
            elif efficiency <= 2:
                warning = f"所填热效率仅为 {raw}%，请核对百分数单位（例如 98% 应填 98）。"
        if warning:
            explanation = f"{explanation} {warning}".strip()
        labels = {"category_id": "设备类别", "design_limit_pct": "设计热效率"}
        labels.update({f.field_id: f.label for f in fields})
        if evaluated.missing_fields:
            explanation += " 缺少：" + \
                "、".join(labels.get(k, k) for k in evaluated.missing_fields)
        if evaluated.invalid_fields:
            active = {f.field_id: f for f in fields}
            corrections = []
            inactive_labels = []
            for key in evaluated.invalid_fields:
                field = active.get(key)
                if key == "fuel":
                    corrections.append("请从该锅炉类别可用的燃料品种中选择" if field else
                                       "燃料品种与所选锅炉类别不一致，请核对类别或清空燃料品种")
                elif key in {"category_id", "input_contract_revision"}:
                    continue  # 已由类别或模板版本错误给出对应提示。
                elif field and field.unit:
                    if key == "efficiency_pct":
                        rule = "大于或等于1的百分数点值" if condensing else "1至100之间的百分数点值"
                    elif key == "vdaf_pct":
                        rule = "0至100之间的数值"
                    elif key in {"qnet_kj_kg", "design_limit_pct"} or (key == "rated_capacity" and field.required):
                        rule = "大于0的数值"
                    else:
                        rule = "非负数值"
                    corrections.append(f"{field.label}（{field.unit}）请填{rule}")
                else:
                    label = next((item.label for category in CONTRACT.categories
                                  for item in CONTRACT.visible_fields(category.category_id)
                                  if item.field_id == key), labels.get(key, "该字段"))
                    inactive_labels.append(label)
            if inactive_labels:
                corrections.append("本类别不填写" + "、".join(inactive_labels) + "，请清空")
            if corrections:
                explanation += " " + "；".join(corrections) + "。"
        category = next(
            (c.label for c in CONTRACT.categories if c.category_id ==
             values.get("category_id")),
            "")
        return BoilerAnalysisResult(category, request.as_of, evaluated.evaluation_status, evaluated.grade, evaluated.ui_conclusion,
                                        snapshot_value(
                                            evaluated.thresholds), explanation, evaluated.missing_fields, refs, normalized, refs,
                                        standard_code=STANDARD_CODE, support_status="IMPLEMENTED" if evaluated.evaluation_status is not None else "MAPPING", minimum_limit=snapshot_value(evaluated.minimum_limit), reason_codes=evaluated.reason_codes, invalid_fields=evaluated.invalid_fields,
            input_warnings=(warning,) if warning else ())

    def standard_overview(self):
        return dict(standard_code=STANDARD_CODE, name="工业锅炉能效限定值及能效等级", edition="2020", effective_date="2021-06-01",
                    support_status="IMPLEMENTED", scope_text="固定式水介质蒸汽、热水及有机热载体锅炉。仅向有机热载体换热时只比较设计热效率。余热回收且使用低热值生物质时，设计值和表列三级值均须达到。电加热只比较限定值。", notes="已实现，待独立验收")

    def _record_ruleset_version(self, references) -> str:
        if references["rule_version"] != "boiler-grade-rule.v1":
            return f"GB24500-2020/{references['rule_version']}"
        return str(self._pack.get("mapping_revision", self.ruleset_version))

    def analyze_and_record(
            self, request: BoilerAnalysisRequest) -> BoilerAnalysisOutcome:
        result = self.evaluate(request)
        if not result.finalizable:
            return BoilerAnalysisOutcome(result, None, "NOT_ELIGIBLE")
        if self._records is None:
            return BoilerAnalysisOutcome(
                result, None, "SAVE_FAILED", "未装配历史记录存储")
        now = datetime.now(timezone.utc).isoformat()
        references = result.references
        inputs = deepcopy(result.raw_values)
        inputs["request_fingerprint"] = stable_fingerprint(
            inputs | {"standard_code": self.standard_code, "as_of": request.as_of.isoformat()})
        record = RecordSnapshot(
            record_id=f"BO-{uuid4().hex}", workspace_id=None,
            standard_code=self.standard_code, standard_version=self.standard_version,
            device_type=self.rule_profile, product_category=result.product_category,
            rule_profile=self.rule_profile, as_of=request.as_of.isoformat(),
            evaluation_status=str(result.evaluation_status), grade=result.grade,
            ui_conclusion=result.ui_conclusion, input_snapshot=inputs,
            result_snapshot=result.as_snapshot(), reference_snapshot=deepcopy(references),
            ruleset_version=self._record_ruleset_version(references),
            calculator_version=str(references["calculator_version"]),
            numeric_profile_id=str(references["numeric_profile_id"]),
            canonical_version=str(references["canonical_version"]),
            canonical_package_hash=self._pack_sha256,
            result_contract_version=RESULT_CONTRACT_VERSION,
            schema_version=1, created_at_utc=now, finalized_at_utc=now)
        try:
            self._records.append_record(record)
        except Exception as error:
            return BoilerAnalysisOutcome(
                result, None, "SAVE_FAILED", f"{type(error).__name__}: {error}")
        return BoilerAnalysisOutcome(result, record, "SAVED")


def boiler_result_headline(conclusion, grade, minimum_limit):
    """展示原等级与独立的限定值比较，禁止按显示值重新判定。"""
    if grade and minimum_limit and minimum_limit.get("met") is False:
        kind = minimum_limit.get("source_kind")
        if kind == "OWNER_DESIGN_LIMIT":
            return f"{conclusion}，未达到设计限定值"
        if kind == "COMBINED_LIMIT":
            return f"{conclusion}，未达到限定值"
    return conclusion


def boiler_requires_design_limit(category, qnet):
    return requires_design_limit(category, qnet)
