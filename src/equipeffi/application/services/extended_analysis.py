"""已接入的扩展设备共用单台和批量评价入口。"""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
import re
from uuid import uuid4

from ..standard_runtime import extended_support_status
from ..lifecycle import RecordSnapshot
from ...domain.devices.extended.grading_decisions import decision


_THREE_GRADE_CLIMATE_STANDARDS = {
    "GB 19576-2019", "GB 37479-2019", "GB 21454-2021", "GB 19577-2024",
}


def _user_conclusion(code, status, conclusion):
    if status == "INVALID_INPUT":
        return "输入错误"
    if status == "OUT_OF_STANDARD_SCOPE":
        return "不在范围"
    if code in _THREE_GRADE_CLIMATE_STANDARDS:
        if status == "INSUFFICIENT_DATA":
            return "无法判定"
        if status == "SUCCESS" and conclusion == "低于能效限定值":
            return "未达3级"
    return conclusion


class DecisionOutcome(str, Enum):
    GRADED = "GRADED"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
    UNDETERMINED = "UNDETERMINED"
    NONCOMPLIANT = "NONCOMPLIANT"
    NOT_APPLICABLE = "NOT_APPLICABLE"
    COMPLIANT = "COMPLIANT"
    CALCULATED = "CALCULATED"
    INVALID_INPUT = "INVALID_INPUT"


def _decision_outcome(result, status, conclusion, grade):
    if status == "INVALID_INPUT":
        return "INVALID_INPUT"
    if result.get("decision_outcome"):
        return result["decision_outcome"]
    if status == "OUT_OF_STANDARD_SCOPE":
        return "NOT_APPLICABLE"
    if status == "INSUFFICIENT_DATA":
        return "INSUFFICIENT_DATA"
    if grade:
        return "GRADED"
    if conclusion in {"不符合", "未达3级", "低于能效限定值"}:
        return "NONCOMPLIANT"
    if conclusion == "符合":
        return "COMPLIANT"
    return "CALCULATED"


def _invalid_supplied_value(profile, inputs):
    validate_number = profile.get("validate_number")
    if validate_number is None:
        return None
    applicable = profile.get("validation_fields")
    active = set(applicable(inputs)) if applicable else inputs
    accepted_aliases = profile.get("accepted_aliases", {})
    for field_definition in profile["fields"]:
        key, label, _, choices = field_definition
        if key not in active or not inputs[key]:
            continue
        if choices:
            if inputs[key] not in choices and inputs[key] not in accepted_aliases.get(key, ()):
                return key, f"{label}的选项无效。", tuple(choices)
        else:
            problem = validate_number(inputs, field_definition)
            if problem:
                return key, problem, ()
    return None


@dataclass
class ExtendedRequest:
    values: dict
    as_of: date


@dataclass
class ExtendedResult:
    standard_code: str
    ui_conclusion: str
    explanation: str
    evaluation_status: str
    grade: str | None
    thresholds: object
    references: dict
    trace: dict = field(default_factory=dict)
    details: dict = field(default_factory=dict)

    @property
    def display_explanation(self) -> str:
        """单台和工作簿共用展示文案，记录快照保留完整决定编号。"""
        return re.sub(r" 依据 D\d+(?:、D\d+)*。", "", self.explanation)

    @property
    def input_warnings(self) -> tuple[str, ...]:
        return tuple(self.details.get("warnings", ()))


class ExtendedRecordSaveError(RuntimeError):
    """评价已完成，记录未保存。调用方仍可展示本次计算结果。"""

    def __init__(self, result: ExtendedResult, reason: str):
        super().__init__(reason)
        self.result = result


class ExtendedAnalysisService:
    def __init__(self, profiles, records=None, packs=None):
        self.packs = packs or {}
        self.profiles = profiles
        self.records = records

    def standard_overviews(self):
        groups = defaultdict(list)
        for spec in self.profiles.values():
            groups[spec["standard"]].append(spec["label"])
        return [dict(standard_code=code, name=NAMES[code], standard_name=STANDARD_NAMES[code], edition=code[-4:],
                     supported_categories=labels, support_status=extended_support_status(code),
                     scope_text=("已接入第7章的以下分项：" + "、".join(labels)
                                 if code == "GB/T 36561-2018" else ""),
                     effective_date=EFFECTIVE_DATES[code])
                for code, labels in groups.items()]

    def standard_overview(self):
        overview, = self.standard_overviews()
        return overview

    def evaluate(self, request):
        values = request.values
        profile = self.profiles.get(values.get("category_id"))
        if profile is None:
            return ExtendedResult("", "输入错误", "请选择已接入的设备类别。", "INVALID_INPUT", None, {}, {})
        inputs = {key: str(values[key] if values.get(key) is not None else "").strip() for key, *_ in profile["fields"]}
        if profile.get("legacy_workbook_fields") and values.get("_legacy_fan_input") == "yes":
            inputs["_legacy_fan_input"] = "yes"
        result = profile["evaluate"](inputs)
        conclusion = result["conclusion"]
        status = result.get("status") or {"无法判定": "INSUFFICIENT_DATA", "不在范围": "OUT_OF_STANDARD_SCOPE",
                                          "输入错误": "INVALID_INPUT"}.get(conclusion, "SUCCESS")
        if status in ("SUCCESS", "INSUFFICIENT_DATA", "INVALID_INPUT"):
            problem = _invalid_supplied_value(profile, inputs)
            if problem:
                key, reason, options = problem
                status = "INVALID_INPUT"
                result = {"reason": reason, "references": result.get("references"), "invalid_field": key, "allowed_values": options}
        code = profile["standard"]
        conclusion = _user_conclusion(code, status, conclusion)
        source = result.get("references") or {}
        refs = dict(source) if isinstance(source, dict) else {"sources": list(source)}
        refs.update(self.packs.get(values["category_id"], {}))
        if "exact_thresholds" in result:
            refs["exact_thresholds"] = result["exact_thresholds"]
        if "numeric_profile" in result:
            refs.setdefault("numeric_profile_id", result["numeric_profile"])
        refs.update(standard_code=code, standard_year=code[-4:], profile=values["category_id"])
        grade = result.get("grade") or (conclusion if conclusion in {"1级","2级","3级","4级","5级","一等","二等","三等"} else None)
        outcome = DecisionOutcome(_decision_outcome(result, status, conclusion, grade)).value
        identifiers = tuple(dict.fromkeys(result.get("decision_ids", ())))
        if identifiers:
            decisions = [decision(identifier) for identifier in identifiers]
            refs["decisions"] = decisions
        if identifiers or result.get("decision_outcome"):
            conclusion = {"NOT_APPLICABLE": "不适用", "UNDETERMINED": "无法判定",
                          "INSUFFICIENT_DATA": "资料不足"}.get(outcome, conclusion)
        result["decision_outcome"] = outcome
        explanation = result["reason"]
        if identifiers:
            explanation += " 依据 " + "、".join(identifiers) + "。"
        limits = result.get("thresholds")
        if limits:
            def display(value):
                if isinstance(value, dict):
                    return "；".join(f"{k} {display(v)}" for k,v in value.items())
                if isinstance(value, (tuple,list)):
                    return " / ".join(display(v) for v in value)
                return "—" if value is None else str(value)
            explanation += " 限值：" + display(limits)
        warnings = result.get("warnings", ())
        if warnings:
            explanation += "\n核对提醒：" + " ".join(warnings)
        return ExtendedResult(code, conclusion, explanation, status, grade,
                              result.get("thresholds") or {}, refs, details={k: v for k, v in result.items()
                              if k not in {"conclusion","reason","status","grade","references","thresholds","exact_thresholds"}})

    def analyze_and_record(self, request):
        result = self.evaluate(request)
        if result.evaluation_status not in {"SUCCESS", "OUT_OF_STANDARD_SCOPE", "INSUFFICIENT_DATA"}:
            return result, None
        if self.records is None:
            raise ExtendedRecordSaveError(result, "未装配历史记录存储")
        now = datetime.now(timezone.utc).isoformat()
        key = request.values["category_id"]
        profile = self.profiles[key]
        ref = result.references
        record = RecordSnapshot(
            record_id=f"EQ-{uuid4().hex}", workspace_id=None, standard_code=result.standard_code,
            standard_version=result.standard_code[-4:], device_type="extended", product_category=profile["label"],
            rule_profile=key, as_of=request.as_of.isoformat(), evaluation_status=result.evaluation_status,
            grade=result.grade, ui_conclusion=result.ui_conclusion, input_snapshot=dict(request.values),
            result_snapshot=dict(ui_conclusion=result.ui_conclusion, explanation=result.explanation,
                                 support_status=extended_support_status(result.standard_code),
                                 thresholds=result.thresholds, details=result.details, fields=[(k,l,u) for k,l,u,_ in profile["fields"]]),
            reference_snapshot=ref, ruleset_version=ref.get("rule_version","candidate.v1"),
            calculator_version=ref.get("calculator_version","candidate.v1"), numeric_profile_id=ref.get("numeric_profile_id",""),
            canonical_version=ref.get("canonical_version",""), canonical_package_hash=ref.get("pack_sha256",""),
            result_contract_version="extended-result.v1", schema_version=1, created_at_utc=now, finalized_at_utc=now)
        try:
            self.records.append_record(record)
        except Exception as exc:
            raise ExtendedRecordSaveError(result, "历史记录写入失败") from exc
        return result, record.record_id


NAMES = {"GB 19761-2020":"通风机", "GB 28381-2026":"鼓风机", "GB 32030-2022":"潜水电泵",
         "GB 19576-2019":"单元式空气调节机", "GB 37479-2019":"风管送风式空调机组",
         "GB 21454-2021":"多联式空调（热泵）机组", "GB 29541-2013":"热泵热水机",
         "GB 19577-2024":"热泵和冷水机组", "GB/T 36561-2018":"清洁节能热处理装备（第七章）"}

STANDARD_NAMES = {
    "GB 19761-2020": "通风机能效限定值及能效等级",
    "GB 28381-2026": "鼓风机能效限定值及能效等级",
    "GB 32030-2022": "潜水电泵能效限定值及能效等级",
    "GB 19576-2019": "单元式空气调节机能效限定值及能效等级",
    "GB 37479-2019": "风管送风式空调机组能效限定值及能效等级",
    "GB 21454-2021": "多联式空调（热泵）机组能效限定值及能效等级",
    "GB 29541-2013": "热泵热水机（器）能效限定值及能效等级",
    "GB 19577-2024": "热泵和冷水机组能效限定值及能效等级",
    "GB/T 36561-2018": "清洁节能热处理装备技术要求及评价体系",
}



# 各版本主映射登记的实施日期，只用于界面提醒。
EFFECTIVE_DATES = {
    "GB 19761-2020": "2021-06-01", "GB 28381-2026": "2027-04-01",
    "GB 32030-2022": "2024-01-01", "GB/T 36561-2018": "2019-02-01",
    "GB 19576-2019": "2020-11-01", "GB 37479-2019": "2020-11-01",
    "GB 21454-2021": "2022-11-01", "GB 29541-2013": "2013-10-01",
    "GB 19577-2024": "2025-02-01",
}
