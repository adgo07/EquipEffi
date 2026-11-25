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


class ExtendedAnalysisService:
    def __init__(self, profiles, records=None):
        self.profiles = profiles
        self.records = records

    def standard_overviews(self):
        groups = defaultdict(list)
        for spec in self.profiles.values():
            groups[spec["standard"]].append(spec["label"])
        return [dict(standard_code=code, name=NAMES[code], edition=code[-4:],
                     supported_categories=labels, support_status="IMPLEMENTED",
                     effective_date="2027-04-01" if code == "GB 28381-2026" else None)
                for code, labels in groups.items()]

    def evaluate(self, request):
        values = request.values
        profile = self.profiles[values["category_id"]]
        inputs = {key: str(values[key] if values.get(key) is not None else "").strip() for key, *_ in profile["fields"]}
        result = profile["evaluate"](inputs)
        conclusion = result["conclusion"]
        status = result.get("status") or {"无法判定": "INSUFFICIENT_DATA", "不在范围": "OUT_OF_STANDARD_SCOPE",
                                          "输入错误": "INVALID_INPUT"}.get(conclusion, "SUCCESS")
        code = profile["standard"]
        source = result.get("references") or {}
        refs = dict(source) if isinstance(source, dict) else {"sources": list(source)}
        refs.update(standard_code=code, standard_year=code[-4:], profile=values["category_id"])
        grade = result.get("grade") or (conclusion if conclusion in {"1级","2级","3级","4级","5级","一等","二等","三等"} else None)
        return ExtendedResult(code, conclusion, result["reason"], status, grade,
                              result.get("thresholds") or {}, refs)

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
                                 thresholds=result.thresholds, fields=[(k,l,u) for k,l,u,_ in profile["fields"]]),
            reference_snapshot=ref, ruleset_version=ref.get("rule_version","candidate.v1"),
            calculator_version=ref.get("calculator_version","candidate.v1"), numeric_profile_id=ref.get("numeric_profile_id",""),
            canonical_version=ref.get("canonical_version",""), canonical_package_hash=ref.get("pack_sha256",""),
            result_contract_version="extended-result.v1", schema_version=1, created_at_utc=now, finalized_at_utc=now)
        self.records.append_record(record)
        return result, record.record_id


NAMES = {"GB 19761-2020":"通风机", "GB 28381-2026":"鼓风机", "GB 32030-2022":"潜水电泵",
         "GB 19576-2019":"单元式空气调节机", "GB 37479-2019":"风管送风式空调机组",
         "GB 21454-2021":"多联式空调（热泵）机组", "GB 29541-2013":"热泵热水机",
         "GB 19577-2024":"热泵和冷水机组", "GB/T 36561-2018":"清洁节能热处理装备（第七章）"}

