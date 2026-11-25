"""已接入的扩展设备共用单台和批量评价入口。"""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from uuid import uuid4

from ..lifecycle import RecordSnapshot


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


class ExtendedAnalysisService:
    def __init__(self, profiles, records=None, packs=None):
        self.packs = packs or {}
        self.profiles = profiles
        self.records = records

    def standard_overviews(self):
        groups = defaultdict(list)
        for spec in self.profiles.values():
            groups[spec["standard"]].append(spec["label"])
        return [dict(standard_code=code, name=NAMES[code], edition=code[-4:],
                     supported_categories=labels, support_status="IMPLEMENTED",
                     effective_date=EFFECTIVE_DATES[code])
                for code, labels in groups.items()]

    def evaluate(self, request):
        values = request.values
        profile = self.profiles.get(values.get("category_id"))
        if profile is None:
            return ExtendedResult("", "输入错误", "请选择已接入的设备类别。", "INVALID_INPUT", None, {}, {})
        inputs = {key: str(values[key] if values.get(key) is not None else "").strip() for key, *_ in profile["fields"]}
        result = profile["evaluate"](inputs)
        conclusion = result["conclusion"]
        status = result.get("status") or {"无法判定": "INSUFFICIENT_DATA", "不在范围": "OUT_OF_STANDARD_SCOPE",
                                          "输入错误": "INVALID_INPUT"}.get(conclusion, "SUCCESS")
        if status == "INVALID_INPUT":
            conclusion = "输入错误"
        elif status == "OUT_OF_STANDARD_SCOPE":
            conclusion = "不在范围"
        code = profile["standard"]
        source = result.get("references") or {}
        refs = dict(source) if isinstance(source, dict) else {"sources": list(source)}
        refs.update(self.packs.get(values["category_id"], {}))
        if "numeric_profile" in result:
            refs.setdefault("numeric_profile_id", result["numeric_profile"])
        refs.update(standard_code=code, standard_year=code[-4:], profile=values["category_id"])
        grade = result.get("grade") or (conclusion if conclusion in {"1级","2级","3级","4级","5级","一等","二等","三等"} else None)
        explanation = result["reason"]
        limits = result.get("thresholds")
        if limits:
            def display(value):
                if isinstance(value, dict):
                    return "；".join(f"{k} {display(v)}" for k,v in value.items())
                if isinstance(value, (tuple,list)):
                    return " / ".join(display(v) for v in value)
                return "—" if value is None else str(value)
            explanation += " 限值：" + display(limits)
        return ExtendedResult(code, conclusion, explanation, status, grade,
                              result.get("thresholds") or {}, refs, details={k: v for k, v in result.items()
                              if k not in {"conclusion","reason","status","grade","references","thresholds"}})

    def analyze_and_record(self, request):
        result = self.evaluate(request)
        if result.evaluation_status not in {"SUCCESS", "OUT_OF_STANDARD_SCOPE", "INSUFFICIENT_DATA"}:
            return result, None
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
                                 thresholds=result.thresholds, details=result.details, fields=[(k,l,u) for k,l,u,_ in profile["fields"]]),
            reference_snapshot=ref, ruleset_version=ref.get("rule_version","candidate.v1"),
            calculator_version=ref.get("calculator_version","candidate.v1"), numeric_profile_id=ref.get("numeric_profile_id",""),
            canonical_version=ref.get("canonical_version",""), canonical_package_hash=ref.get("pack_sha256",""),
            result_contract_version="extended-result.v1", schema_version=1, created_at_utc=now, finalized_at_utc=now)
        self.records.append_record(record)
        return result, record.record_id


# A table's byte hash identifies standard data. A distinct version identifies
# the Python rules that selected and compared it; both travel with each result.
EXTENDED_CALCULATOR_VERSIONS = {
    "GB 19761-2020": "gb19761-2020.v2",
    "GB 28381-2026": "gb28381-2026.v1",
    "GB 32030-2022": "gb32030-2022.v3",
    "GB 19576-2019": "gb19576-2019.v2",
    "GB 37479-2019": "gb37479-2019.v1",
    "GB 21454-2021": "gb21454-2021.v1",
    "GB 29541-2013": "gb29541-2013.v1",
    "GB 19577-2024": "gb19577-2024.v2",
    "GB/T 36561-2018": "gbt36561-2018-chapter7.v2",
}


NAMES = {"GB 19761-2020":"通风机", "GB 28381-2026":"鼓风机", "GB 32030-2022":"潜水电泵",
         "GB 19576-2019":"单元式空气调节机", "GB 37479-2019":"风管送风式空调机组",
         "GB 21454-2021":"多联式空调（热泵）机组", "GB 29541-2013":"热泵热水机",
         "GB 19577-2024":"热泵和冷水机组", "GB/T 36561-2018":"清洁节能热处理装备（第七章）"}



# 各版本主映射登记的实施日期，只用于界面提醒。
EFFECTIVE_DATES = {
    "GB 19761-2020": "2021-06-01", "GB 28381-2026": "2027-04-01",
    "GB 32030-2022": "2024-01-01", "GB/T 36561-2018": "2019-02-01",
    "GB 19576-2019": "2020-11-01", "GB 37479-2019": "2020-11-01",
    "GB 21454-2021": "2022-11-01", "GB 29541-2013": "2013-10-01",
    "GB 19577-2024": "2025-02-01",
}
