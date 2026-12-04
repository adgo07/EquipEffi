"""Historical GB 24500 input and result adapter for the shared calculator."""

from copy import deepcopy
from decimal import Decimal
from typing import Any

from ...common.enums import Conclusion
from ...common.models import EvaluationResult
from ...devices.boiler.calculator import PROFILE_ID, Gb24500BoilerCalculator, capacity_bucket, exact_decimal
from ...devices.boiler.input_contract import BY_ID, CATEGORIES, COAL_QUALITY_HEATS, CONDENSING_HEATS
from ..decimal_math import decimal
from .shared import _active_or_unable, _attach_lookup_trace, _result, _value, out_of_scope, unable


_CATEGORY_LABELS = {category.label: category.category_id for category in CATEGORIES}
_COMBUSTION = {
    "层状燃烧燃煤": "layer_coal", "流化床燃烧燃煤": "fluid_coal", "生物质锅炉": "biomass",
    "电加热锅炉": "electric", "电锅炉": "electric",
    "混烧": "mixed", "混烧锅炉": "mixed", "混烧／燃料不能唯一归类": "mixed",
}
_CHAMBER_HEATS = CONDENSING_HEATS | {"gas", "oil", "chamber_coal"}
_NUMERIC_FIELDS = {
    "rated_pressure_mpa": ("rated_pressure_mpa", "额定压力", "额定蒸汽压力", "额定出水压力"),
    "qnet_kj_kg": ("qnet_kj_kg", "lower_heating_value_kjkg", "收到基低位发热量"),
    "vdaf_pct": ("vdaf_pct", "volatile_matter_percent", "vdaf", "干燥无灰基挥发分"),
    "efficiency_pct": ("efficiency_pct", "design_efficiency", "设计热效率"),
    "design_limit_pct": ("design_limit_pct", "设计限定值", "设计热效率（三级下限）"),
}
_FIELD_LABELS = {
    "rated_capacity": "蒸发量或热功率", "rated_pressure_mpa": "额定压力",
    "qnet_kj_kg": "收到基低位发热量", "vdaf_pct": "干燥无灰基挥发分",
    "efficiency_pct": "设计热效率", "design_limit_pct": "设计限定值",
    "fuel": "燃料品种", "category_id": "设备类别", "input_contract_revision": "输入契约版本",
}
_REASONS = {
    "CATEGORY_INVALID": "请选择有效的锅炉类别",
    "CONTRACT_INVALID": "锅炉输入契约版本无效",
    "OTHER_CATEGORY": "所选类别不在本标准范围",
    "CATEGORY_UNCERTAIN": "设备类别不确定，无法判定",
    "NOT_OPEN": "有机热载体锅炉尚未开放",
    "RANGE_EXCLUDED": "已知额定参数不在本标准范围",
    "MIXED_FUEL": "混烧或燃料不能唯一归类，无法判定",
    "COAL_MISMATCH": "煤种与煤质未匹配当前燃烧方式的表分支，无法判定",
    "DESIGN_LIMIT_NONPOSITIVE": "设计限定值必须大于0",
}
_CONDENSING_LABELS = {
    "室燃冷凝锅炉": "冷凝", "室燃燃烧锅炉（燃气冷凝）": "冷凝",
    "室燃燃烧锅炉（燃气非冷凝）": "非冷凝", "室燃非冷凝锅炉": "非冷凝",
}
_CONDENSING_TOKENS = {
    **dict.fromkeys(("是", "冷凝", "冷凝式", "yes", "y", "true", "1"), "冷凝"),
    **dict.fromkeys(("否", "非冷凝", "无冷凝", "no", "n", "false", "0"), "非冷凝"),
}


def _legacy_numeric(value: Any) -> Any:
    # Older API clients can send JSON numbers. Preserve the available decimal
    # lexeme before entering the exact-profile calculator.
    return str(value) if isinstance(value, float) else value


def _exact_legacy_number(value: Any):
    return exact_decimal(_legacy_numeric(value), numeric_profile_id=PROFILE_ID)


def _trace_text(value: Any) -> str:
    return "" if value is None else str(value)


def _append_reference(result, evaluated, pack):
    result.standard_reference.update(deepcopy(evaluated.references))
    result.standard_reference.update(
        legacy_pack_id=pack.get("pack_id", ""),
        legacy_data_version=pack.get("data_version", ""),
        pack_id="gb24500_2020_candidate",
        data_version=pack["calculator_pack"]["mapping_revision"],
        canonical_package_hash=pack["calculator_pack_hash"],
        source_identity=deepcopy(pack["calculator_pack"]["source_files"]),
        minimum_limit=evaluated.minimum_limit,
    )
    result.support_status = "MAPPING" if evaluated.evaluation_status is None else "IMPLEMENTED"
    result.evaluation_status = evaluated.evaluation_status
    result.grade = evaluated.grade
    result.issue_codes = list(evaluated.reason_codes)
    return result


class BoilerEvaluator:
    def __init__(self):
        self._calculator = Gb24500BoilerCalculator()

    def evaluate(self, values: dict[str, Any], pack: dict[str, Any]) -> EvaluationResult:
        if result := _active_or_unable(values, pack):
            return result

        record_id = str(values.get("record_id", ""))
        combustion = _trace_text(_value(values, "combustion_method", "燃烧方式"))
        fuel = _trace_text(_value(values, "fuel", "燃料品种"))
        fuel_class = _trace_text(_value(values, "fuel_class", "燃料类别"))
        category_text = _trace_text(_value(values, "category", "设备类别"))
        category_id = _trace_text(_value(values, "category_id")) or _CATEGORY_LABELS.get(category_text)
        category = BY_ID.get(category_id)
        condensing_raw = _value(values, "condensing", "是否冷凝")
        condensing = _CONDENSING_TOKENS.get(str(condensing_raw).strip().lower())
        evaporation = _value(values, "evaporation_tph", "蒸发量")
        thermal_power = _value(values, "thermal_power_mw", "热功率")
        normalized = {
            field: _legacy_numeric(_value(values, *aliases)) for field, aliases in _NUMERIC_FIELDS.items()
        }
        capacity = _value(values, "rated_capacity")
        condition_values = {
            "combustion_method": combustion, "fuel": fuel, "fuel_class": fuel_class,
            "evaporation_tph": _trace_text(evaporation), "thermal_power_mw": _trace_text(thermal_power),
            "lower_heating_value_kjkg": _trace_text(normalized["qnet_kj_kg"]),
            "condensing": _trace_text(condensing_raw),
        }
        if normalized["vdaf_pct"] is not None:
            condition_values["volatile_matter_percent"] = str(normalized["vdaf_pct"])
        if normalized["rated_pressure_mpa"] is not None:
            condition_values["rated_pressure_mpa"] = str(normalized["rated_pressure_mpa"])
        for key in ("category_id", "rated_capacity"):
            if values.get(key) not in (None, ""):
                condition_values[key] = str(values[key])
        try:
            actual = {"设计热效率_%": decimal(normalized["efficiency_pct"])}
        except ValueError:
            actual = {}

        legacy_table = next((table for table in pack.get("tables", ()) if table["type"] == combustion), None)
        legacy_condensing = _CONDENSING_LABELS.get(category_text)
        category_condensing = legacy_condensing
        if category and category.heat in CONDENSING_HEATS | {"gas"}:
            category_condensing = "非冷凝" if category.heat == "gas" else "冷凝"

        def unresolved(reason, missing=None, match_status="标准行未命中", *, candidates=None, scope=False, **details):
            result = out_of_scope(record_id, pack, reason) if scope else unable(record_id, pack, reason, missing)
            result.actual_metrics.update(actual)
            result.evaluation_status = "OUT_OF_STANDARD_SCOPE" if scope else "INVALID_INPUT"
            result.support_status = "IMPLEMENTED"
            result.trace[0].update(query_conditions=dict(condition_values), **details)
            if candidates is not None:
                table_name = legacy_table["name"] if legacy_table else "表1～表4"
                lookup = {
                    "step_type": "精确查表", "table": table_name, "source_clause": "表1～表4",
                    "query_conditions": dict(condition_values), "match_status": match_status, **details,
                }
                if legacy_table:
                    selected = list(candidates)
                    lookup.update(
                        source_page=legacy_table["source_page"],
                        data_ids=[row["data_id"] for row in selected],
                        candidate_rows=[{key: row.get(key, "") for key in ("data_id", "fuel", "class", "q_cond", "v_cond")}
                                        for row in selected],
                    )
                else:
                    lookup["candidate_tables"] = [
                        {key: table.get(key, "") for key in ("name", "type", "source_page")}
                        for table in candidates
                    ]
                _attach_lookup_trace(result, pack, table_name, [lookup])
            return result

        legacy_category_id = _CATEGORY_LABELS.get(category_text)
        if legacy_category_id and category_id != legacy_category_id:
            return unresolved("新旧设备类别不一致", ["设备类别"])
        if category and category.heat:
            combustion_heats = (_CHAMBER_HEATS if combustion == "室燃锅炉" else {_COMBUSTION.get(combustion)})
            if combustion and category.heat not in combustion_heats:
                return unresolved("设备类别与燃烧方式冲突", ["设备类别", "燃烧方式"])
            if legacy_condensing and (category.heat not in CONDENSING_HEATS | {"gas"}
                                      or legacy_condensing != category_condensing):
                return unresolved("新旧设备类别的冷凝条件冲突", ["设备类别", "是否冷凝"])

        for field, aliases in _NUMERIC_FIELDS.items():
            supplied = [values[key] for key in aliases if values.get(key) not in (None, "")]
            if len(supplied) > 1:
                label = _FIELD_LABELS[field]
                try:
                    conflict = len({_exact_legacy_number(value) for value in supplied}) > 1
                except ValueError:
                    return unresolved(f"{label}含无效数值", [label])
                if conflict:
                    return unresolved(f"新旧{label}不一致", [label], supplied_values={
                        key: str(values[key]) for key in aliases if values.get(key) not in (None, "")
                    })

        try:
            d = _exact_legacy_number(evaporation) if evaporation is not None else None
            q = _exact_legacy_number(thermal_power) if thermal_power is not None else None
        except ValueError:
            return unresolved("蒸发量或热功率不是有效数值", ["蒸发量或热功率"])
        if any(value <= 0 for value in (d, q) if value is not None):
            return unresolved("蒸发量和热功率必须为正数", ["蒸发量或热功率"])

        conflicting_rows = [row for row in (legacy_table or {}).get("rows", ())
                            if row["fuel"] == fuel and row["class"] in {"冷凝", "非冷凝"}]
        if condensing_raw is not None and condensing is None:
            return unresolved("是否冷凝不是有效枚举值", ["是否冷凝"])
        if category_condensing and condensing and category_condensing != condensing:
            return unresolved("设备类别与是否冷凝字段冲突", ["设备类别/是否冷凝"], "类别与是否冷凝冲突",
                              candidates=conflicting_rows, category_condensing=category_condensing,
                              condensing=str(condensing_raw), candidate_count=len(conflicting_rows))
        condensing = condensing or category_condensing
        if fuel_class in {"冷凝", "非冷凝"} and condensing and fuel_class != condensing:
            return unresolved("是否冷凝与燃料类别相互冲突，无法唯一匹配标准行", ["是否冷凝", "燃料类别"],
                              "冷凝条件冲突", candidates=conflicting_rows, candidate_count=len(conflicting_rows))
        condensing = condensing or (fuel_class if fuel_class in {"冷凝", "非冷凝"} else None)

        if category_id is None:
            heat = _COMBUSTION.get(combustion)
            if fuel in {"混烧", "混合燃料", "混烧／燃料不能唯一归类"}:
                heat = "mixed"
            elif combustion == "室燃锅炉":
                if fuel == "天然气":
                    if condensing is None:
                        return unresolved("请明确天然气锅炉是否冷凝", ["是否冷凝"], "标准行多重命中",
                                          candidates=conflicting_rows)
                    heat = "gas_condensing_lower" if condensing == "冷凝" else "gas"
                else:
                    heat = {"燃油": "oil", "煤": "chamber_coal"}.get(fuel)
            if not combustion:
                return unresolved("缺少工业锅炉判定参数", ["燃烧方式"])
            if heat is None:
                if legacy_table:
                    return unresolved("燃料未匹配当前燃烧方式", ["燃料品种"], candidates=())
                return unresolved("燃烧方式不在标准表", match_status="燃烧方式未命中",
                                  candidates=pack.get("tables", ()), scope=True)
            if evaporation is None and thermal_power is None:
                return unresolved("缺少工业锅炉判定参数", ["蒸发量或热功率"])
            form = "steam" if evaporation is not None else "hot_water"
            category_id = f"{form}_{heat}"
            category = BY_ID[category_id]

        if category:
            historical_capacity = evaporation if category.form == "steam" else thermal_power
            if capacity is None:
                capacity = historical_capacity
            elif historical_capacity is not None:
                try:
                    conflict = _exact_legacy_number(capacity) != (d if category.form == "steam" else q)
                except ValueError:
                    return unresolved("额定容量不是有效数值", ["蒸发量或热功率"])
                if conflict:
                    return unresolved("新旧额定容量不一致", ["蒸发量或热功率"])
            if category.heat in COAL_QUALITY_HEATS and fuel_class and fuel.startswith(("烟煤", "无烟煤")):
                if fuel in {"烟煤", "无烟煤"}:
                    fuel += fuel_class
                elif not fuel.endswith(fuel_class):
                    return unresolved("燃料品种与燃料类别冲突", ["燃料品种", "燃料类别"])
            if category.heat == "electric" and fuel == "电力":
                fuel = "电"
            # Historical boiler forms could capture fuel properties even for
            # categories whose limits do not use them. Keep them in the query
            # trace and translate only fields relevant to the matched category.
            if category.heat not in COAL_QUALITY_HEATS:
                if category.heat != "biomass" and "qnet_kj_kg" not in values:
                    normalized["qnet_kj_kg"] = None
                if "vdaf_pct" not in values:
                    normalized["vdaf_pct"] = None

        normalized.update(category_id=category_id, rated_capacity=_legacy_numeric(capacity), fuel=fuel)
        if "input_contract_revision" in values:
            normalized["input_contract_revision"] = values["input_contract_revision"]
        if category and category.heat in {"layer_coal", "biomass"} and d is not None and q is not None:
            if capacity_bucket(category.heat, "steam", d) != capacity_bucket(category.heat, "hot_water", q):
                capacity_candidates = [row for row in (legacy_table or {}).get("rows", ())
                                       if row["fuel"] == condition_values["fuel"] and row["class"] == (fuel_class or "")]
                link = {"data_id": capacity_candidates[0]["data_id"]} if len(capacity_candidates) == 1 else {}
                return unresolved("蒸发量和热功率对应的标准容量列不一致，无法唯一选择指标",
                                  ["蒸发量或热功率"], "容量列不一致", candidates=capacity_candidates, **link)
        evaluated = self._calculator.evaluate(normalized, pack["calculator_pack"])
        reason = next(iter(evaluated.reason_codes), "")
        refs = evaluated.references
        if evaluated.evaluation_status != "SUCCESS":
            fields = evaluated.missing_fields or evaluated.invalid_fields
            labels = [_FIELD_LABELS.get(field, field) for field in fields]
            if reason == "INPUT_INVALID":
                explanation = "缺少工业锅炉判定参数" if evaluated.missing_fields else "请核对工业锅炉参数"
                if "efficiency_pct" in fields:
                    explanation += "，设计热效率应填写有效百分数点值（非冷凝为1～100）"
                explanation += "：" + "、".join(labels)
            else:
                explanation = _REASONS[reason]
            legacy_rows = [row for row in (legacy_table or {}).get("rows", ())
                           if row.get("fuel") == condition_values["fuel"]
                           and (not fuel_class or row.get("class") == fuel_class)]
            if reason == "NOT_OPEN":
                result = EvaluationResult(record_id, Conclusion.NOT_IN_RELEASE_SCOPE, explanation=explanation)
            else:
                result = unresolved(explanation, labels, scope=evaluated.evaluation_status == "OUT_OF_STANDARD_SCOPE",
                                    candidates=legacy_rows if legacy_table else None)
            return _append_reference(result, evaluated, pack)

        limits = {f"{key.removeprefix('grade_')}级热效率_%": Decimal(item["value"])
                  for key, item in evaluated.thresholds.items()}
        comparisons = [
            {"level": key.removesuffix("热效率_%"), "actual": str(normalized["efficiency_pct"]),
             "threshold": str(threshold), "direction": ">=", "passed": passed}
            for (key, threshold), passed in zip(limits.items(), evaluated.grade_comparisons.values())
        ]
        calculated = {}
        lookup = {"query_conditions": condition_values, "match_status": "命中"}
        if evaluated.thresholds:
            table_number = refs["table_number"]
            table = f"表{table_number}"
            clause = "表1～表4"
            source_cells = deepcopy(refs["source_cells"])
            first = source_cells[0]
            q_condition = first["qnet_condition"].replace("Qnet,v,ar", "Q")
            v_condition = first["vdaf_condition"].replace("Vdaf", "V")
            lookup.update(step_type="精确查表", source_cells=source_cells, q_condition=q_condition,
                          v_condition=v_condition, thresholds=[str(value) for value in limits.values()])
            # These IDs are only legacy links. Use the matched canonical branch
            # for selection, and keep its source cells alongside the old ID.
            branch = int(first["branch"].split("-B", 1)[1])
            if table_number == 4:
                branch = {1: 1, 2: 2, 4: 3, 5: 4}.get(branch)
            historical = next((item for item in pack.get("tables", ()) if item["name"] == table), None)
            if historical:
                lookup["source_page"] = historical["source_page"]
                if branch and branch <= len(historical["rows"]):
                    lookup["data_id"] = historical["rows"][branch - 1]["data_id"]
            if capacity is not None:
                basis = "D(t/h)" if category.form == "steam" else "Q(MW)"
                lookup.update(capacity_basis=basis, capacity_value=str(capacity))
                calculated["容量判定基准"] = basis
        else:
            limit = evaluated.minimum_limit
            table = clause = limit["clause"]
            threshold = Decimal(limit["value"])
            limits["能效限定值_%"] = threshold
            calculated["电加热锅炉能效限定值_%"] = threshold
            comparisons.append({"level": "能效限定值", "actual": str(normalized["efficiency_pct"]),
                                "threshold": str(threshold), "direction": ">=", "passed": limit["met"]})
            lookup.update(step_type="固定门槛", source_cell=limit["source_cell"], threshold=str(threshold),
                          direction=">=", matching="电加热锅炉")
            historical = pack.get("electric_boiler_limit", {})
            for key in ("source_page", "data_id"):
                if key in historical:
                    lookup[key] = historical[key]
        lookup.update(table=table, source_clause=clause)
        result = _result(values, pack, Conclusion(evaluated.ui_conclusion), actual, calculated,
                         limits, comparisons, table, [lookup], clause=clause)
        return _append_reference(result, evaluated, pack)
