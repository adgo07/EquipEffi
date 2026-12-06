"""Explicit standard routing for the shared Qt/Excel motor product flow."""
from dataclasses import replace
from copy import deepcopy
from ..lifecycle import snapshot_value
from .motor_analysis_service import (
    motor_efficiency_warnings,
    HV_STANDARD, PMSM_STANDARD, STANDARD_CODE, MotorAnalysisService, MotorAnalysisResult,
    is_pmsm_category, motor_correction_hint, motor_power_efficiency_message,
)
from ...domain.devices.motor.product_input_contract import (
    MOTOR_PRODUCT_INPUT_CONTRACT, MOTOR_V5_REVISION, MotorProductInputContract, RATED_ACTIVE_INPUT_FIELD,
)
from ...domain.devices.motor_hv.input_contract import HV_CATEGORY_ID, HV_FIELDS
from ...domain.devices.motor.rated_efficiency import RATED_ACTIVE_INPUT


_REASONS = {
    "MISSING_FIELD": "缺少必要参数，请补充所列字段。", "INPUT_INVALID": "输入数值无效，请核对字段范围和单位。",
    "CATEGORY_INVALID": "请选择已登记的高压电动机类别。", "OTHER_CATEGORY": "所选类别不在本标准范围。",
    "CATEGORY_UNCERTAIN": "设备类别不确定，无法判定。", "FREQUENCY_OUT_OF_SCOPE": "额定频率不是50 Hz，不在本标准范围。",
    "VOLTAGE_OUT_OF_SCOPE": "额定电压不在3000、3300、6000、10000 V表定范围。",
    "COOLING_OUT_OF_SCOPE": "冷却代码无对应表。", "NO_POLE_COLUMN": "所选表没有该极数列。",
    "NO_THRESHOLD": "所选表、极数及功率无有效阈值；不补值或外推。",
}


class MotorHvAnalysisService(MotorAnalysisService):
    standard_code = HV_STANDARD
    standard_version = "2024"
    support_status = "SUPPORTED"
    rule_profile = "motor_hv"
    ruleset_version = "GB30254-A.3/motor-hv-rule.v1"

    @property
    def input_contract(self):
        return MOTOR_PRODUCT_INPUT_CONTRACT

    def evaluate(self, request):
        if request.standard_code != HV_STANDARD:
            raise ValueError("高压电动机请求标准不一致")
        values = deepcopy(request.values)
        if values.get("input_contract_revision") not in (None, "", "motor-input.v4", MOTOR_V5_REVISION):
            raise ValueError("高压电动机仅接受motor-input.v4或motor-input.v5契约")
        for key in ("rated_voltage_kv", "measured_efficiency_pct"):
            if values.get(key) not in (None, ""):
                raise ValueError("高压额定输入不得混用旧kV或实测效率字段")
        evaluated = self._calculator.evaluate(values, self._pack)
        refs = snapshot_value(evaluated.references) | {
            "standard_code": HV_STANDARD, "standard_year": "2024", "canonical_version": "A.3",
            "canonical_package_hash": self._pack_sha256, "pack_id": "gb30254_2024_candidate",
            "result_contract_version": "motor-result.v1", "rule_version": "motor-hv-rule.v1",
            "source_identity": deepcopy(self._pack.get("source_files", {})),
        }
        thresholds = {key: dict(value, state="AVAILABLE", display_text=value["display"])
                      for key, value in evaluated.thresholds.items()}
        trace = dict(refs, table_no=refs.get("table_number"),
                     rated_output_power_kw=snapshot_value(values.get("rated_output_power_kw")),
                     power_endpoints=refs.get("endpoint_power_kw", []))
        trace["sources"] = [{"source_sheet": cell.split("!")[0], "source_cell": cell.split("!")[-1]}
            for row in refs.get("source_cells", ()) for cell in row]
        normalized = {key: value.strip() if isinstance(value, str) else value
                      for key, value in values.items()}
        # Record the effective exact parsed numeric values separately from raw
        # lexical evidence. This uses the same declared ingress as Calculator.
        from ...domain.devices.motor_hv.calculator import _ExactProfile, PROFILE_ID
        ingress = _ExactProfile(PROFILE_ID)
        exact_inputs = {}
        for key in ("rated_voltage_v", "rated_frequency_hz", "rated_output_power_kw", "poles", "rated_efficiency_pct"):
            if normalized.get(key) not in (None, ""):
                try:
                    number = ingress.parse(normalized[key])
                    exact_inputs[key] = {"numerator": str(number.numerator), "denominator": str(number.denominator)}
                except ValueError:
                    pass  # Text frequency and rejected input retain their raw evidence.
        normalized["normalized_numeric_values"] = exact_inputs
        normalized["input_contract_revision"] = values.get("input_contract_revision") or "motor-input.v4"
        normalized["input_units"] = {"rated_voltage_v": "V", "rated_frequency_hz": "Hz",
            "rated_output_power_kw": "kW", "poles": "count", "rated_efficiency_pct": "percent_point"}
        if RATED_ACTIVE_INPUT in normalized:
            normalized["input_units"][RATED_ACTIVE_INPUT] = "kW"
        if power_basis := refs.get("rated_efficiency_from_power"):
            exact_inputs[RATED_ACTIVE_INPUT] = power_basis["input_power_kw"]
            exact_inputs["rated_efficiency_pct"] = power_basis["efficiency_exact"]
        normalized["raw_input"] = deepcopy(values)
        labels = {field.field_id: field.label for field in HV_FIELDS} | {"category_id": "设备类别"}
        explanation = "；".join(_REASONS.get(code, code) for code in evaluated.reason_codes)
        if evaluated.missing_fields:
            explanation += " 缺少：" + "、".join(labels.get(key, key) for key in evaluated.missing_fields)
        if evaluated.invalid_fields:
            fields = {field.field_id: field for field in HV_FIELDS}
            fields[RATED_ACTIVE_INPUT] = RATED_ACTIVE_INPUT_FIELD
            explanation += " " + "；".join((refs.get("rated_efficiency_power_error") or motor_correction_hint(fields.get(key)))
                                           if key == RATED_ACTIVE_INPUT else motor_correction_hint(fields.get(key))
                                           for key in evaluated.invalid_fields) + "。"
        if (evaluated.evaluation_status == "SUCCESS" and thresholds
                and refs.get("method") == "LINEAR_INTERPOLATION"):
            explanation += "插值限值显示为两位小数，等级按未修约值比较。"
        warnings = motor_efficiency_warnings(values, evaluated.evaluation_status)
        return MotorAnalysisResult(
            product_category=next((item.label for item in self.input_contract.categories
                if item.category_id == normalized.get("category_id")), str(normalized.get("category_id") or "")), as_of=request.as_of,
            evaluation_status=evaluated.evaluation_status, grade=evaluated.grade,
            ui_conclusion=evaluated.ui_conclusion, thresholds=thresholds,
            explanation=" ".join(filter(None, (explanation.strip(), motor_power_efficiency_message(refs), *warnings))),
            input_warnings=warnings,
            missing_fields=evaluated.missing_fields, invalid_fields=evaluated.invalid_fields,
            reason_codes=evaluated.reason_codes, trace=trace,
            raw_values=snapshot_value(normalized), references=refs,
            standard_code=HV_STANDARD, support_status=self.support_status)

    def standard_overview(self):
        return {"standard_code": HV_STANDARD, "name": "高压三相笼型异步电动机能效限定值及能效等级",
            "edition": "2024", "effective_date": "2025-09-01", "support_status": self.support_status,
            "scope_text": "连续工作制的高压三相笼型异步电动机；50 Hz，3000/3300/6000/10000 V。",
            "notes": "按额定效率评价。"}


class MotorProductService:
    def __init__(self, low_voltage, high_voltage, permanent_magnet):
        self.low_voltage = low_voltage
        self.high_voltage = high_voltage
        self.permanent_magnet = permanent_magnet
        self._services = {
            code: service
            for code, service in (
                (STANDARD_CODE, low_voltage), (HV_STANDARD, high_voltage),
                (PMSM_STANDARD, permanent_magnet),
            )
            if service is not None
        }
        primary = next(iter(self._services.values()))
        self.app_version = primary.app_version
        self._records = primary._records
        self.input_contract = MOTOR_PRODUCT_INPUT_CONTRACT
        if len(self._services) < 3:
            self.input_contract = MotorProductInputContract()
            self.input_contract.categories = tuple(
                item for item in MOTOR_PRODUCT_INPUT_CONTRACT.categories
                if self._category_standard(item.category_id) in self._services
            )

    @staticmethod
    def _category_standard(category):
        if is_pmsm_category(category):
            return PMSM_STANDARD
        if category == HV_CATEGORY_ID:
            return HV_STANDARD
        return STANDARD_CODE

    def _route(self, request):
        category = request.values.get("category_id")
        declared = request.standard_code
        implied = self._category_standard(category)
        if implied == PMSM_STANDARD and declared not in (None, PMSM_STANDARD):
            raise ValueError("明确选择的标准与永磁电动机类别不一致")
        if implied == HV_STANDARD and declared not in (None, HV_STANDARD, PMSM_STANDARD):
            raise ValueError("明确选择的标准与高压类别不一致")
        standard = declared if declared is not None else implied
        service = self._services.get(standard)
        if service is None:
            raise ValueError(f"电动机标准未启用或不可用：{standard}")
        return service, replace(request, standard_code=standard)

    def evaluate(self, request):
        service, routed = self._route(request)
        return service.evaluate(routed)

    def analyze_and_record(self, request):
        service, routed = self._route(request)
        return service.analyze_and_record(routed)

    def standard_overview(self):
        return next(iter(self._services.values())).standard_overview()

    def standard_overviews(self):
        return [service.standard_overview() for service in self._services.values()]
