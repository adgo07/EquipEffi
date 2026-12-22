"""单台设备评价通过留档检查后，共用快照构造和追加操作。"""
from copy import deepcopy
from datetime import date, datetime, timezone
from uuid import uuid4

from ..lifecycle import RecordRepository, RecordSnapshot, stable_fingerprint


def save_analysis_record(
    records: RecordRepository, result, outcome_type, *,
    id_prefix: str, as_of: date, rule_profile: str,
    standard_code: str, standard_version: str, ruleset_version: str,
    calculator_version: str, numeric_profile_id: str, canonical_version: str,
    canonical_package_hash: str, result_contract_version: str,
):
    now = datetime.now(timezone.utc).isoformat()
    day = as_of.isoformat()
    inputs = deepcopy(result.raw_values)
    inputs["request_fingerprint"] = stable_fingerprint(
        inputs | {"standard_code": standard_code, "as_of": day})
    record = RecordSnapshot(
        record_id=f"{id_prefix}-{uuid4().hex}", workspace_id=None,
        standard_code=standard_code, standard_version=standard_version,
        device_type=rule_profile, product_category=result.product_category,
        rule_profile=rule_profile, as_of=day,
        evaluation_status=str(result.evaluation_status), grade=result.grade,
        ui_conclusion=result.ui_conclusion, input_snapshot=inputs,
        result_snapshot=result.as_snapshot(), reference_snapshot=deepcopy(result.references),
        ruleset_version=ruleset_version, calculator_version=calculator_version,
        numeric_profile_id=numeric_profile_id, canonical_version=canonical_version,
        canonical_package_hash=canonical_package_hash,
        result_contract_version=result_contract_version,
        schema_version=1, created_at_utc=now, finalized_at_utc=now)
    try:
        records.append_record(record)
    except Exception as error:
        return outcome_type(result, None, "SAVE_FAILED", f"{type(error).__name__}: {error}")
    return outcome_type(result, record, "SAVED")
