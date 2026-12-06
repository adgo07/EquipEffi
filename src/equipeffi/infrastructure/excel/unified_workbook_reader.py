"""Unified V6 through V6.5 workbook input adapter."""
from __future__ import annotations

from dataclasses import replace
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re
from typing import Any

from ...application.ports.batch_workbook import BatchSourceRow, BatchSourceWorkbook
from ...application.ports.unified_workbook import (
    UnifiedSourceWorkbook,
    UnifiedWorkbookReader as UnifiedWorkbookReaderPort,
)
from ...domain.devices.transformer.input_contract import (
    TRANSFORMER_CATEGORIES,
    condition_options,
)
from ...domain.devices.motor.input_contract import (
    MOTOR_CATEGORIES,
)
from ...domain.devices.motor.product_input_contract import MOTOR_PRODUCT_INPUT_CONTRACT, MOTOR_V5_REVISION
from ...domain.devices.motor_hv.input_contract import HV_CATEGORY_ID
from ...domain.devices.motor_pmsm.input_contract import BRANCHES
from .ooxml_reader import OOXMLReadError, OOXMLWorkbook
from .pump_workbook_reader import V6PumpWorkbookReader
from .template_resource import (
    MOTOR_SHEET_CONTRACT,
    MOTOR_V63_SHEET_CONTRACT,
    MOTOR_V64_SHEET_CONTRACT,
    MOTOR_V65_SHEET_CONTRACT,
    MOTOR_POWER_FIELD,
    has_motor_power_column,
    TEMPLATE_MANIFEST,
    TRANSFORMER_SHEET_CONTRACT,
    validate_template_for_io,
)

TRANSFORMER_SHEET = str(TRANSFORMER_SHEET_CONTRACT["sheet_name"])
_CATEGORY_BY_LABEL = {item.label: item for item in TRANSFORMER_CATEGORIES}
_CATEGORY_BY_ID = {item.category_id: item for item in TRANSFORMER_CATEGORIES}
_MOTOR_CATEGORY_BY_LABEL = {item.label: item for item in MOTOR_CATEGORIES}
_MOTOR_V65_CATEGORY_IDS = {value: category.category_id for category in MOTOR_PRODUCT_INPUT_CONTRACT.categories
                           for value in (category.category_id, category.label)}
_PMSM_CATEGORY_INPUTS = {"H": "rated_frequency_hz", "I": "cooling_method", "K": "poles",
                         "L": "rated_speed_rpm"}
_NON_DEVICE_SHEET_IDS = {"configuration", "instructions", "template_notes"}
_TRANSFORMER_INPUT_FIELDS = {
    str(field["column"]): field
    for field in TRANSFORMER_SHEET_CONTRACT["fields"]
    if field.get("role") == "input"
}
_MOTOR_INPUT_FIELDS = {
    str(field["column"]): field
    for field in MOTOR_SHEET_CONTRACT["fields"]
    if field.get("role") == "input"
}
_MOTOR_V63_INPUT_FIELDS = {
    str(field["column"]): field
    for field in MOTOR_V63_SHEET_CONTRACT["fields"]
    if field.get("role") == "input"
}
_DATE_SENSITIVE_INPUT_COLUMNS = frozenset({
    "D", "F", "G", "H", "I", "J", "K", "V", "W", "X", "Y",
})
_MOTOR_DATE_SENSITIVE_INPUT_COLUMNS = frozenset({"D", "F", "G", "H", "I", "J", "K", "L", "M"})


def _column_index(letters: str) -> int:
    value = 0
    for char in letters.upper():
        value = value * 26 + ord(char) - ord("A") + 1
    return value - 1


def _cell(row: list[Any], column: str) -> Any:
    index = _column_index(column)
    if index >= len(row):
        return ""
    value = row[index]
    return "" if value is None else value


def _is_blank(values: dict[str, Any]) -> bool:
    return not any(value not in (None, "") for value in values.values())


def _power_input_error(value: Any, address: str, label: str) -> str | None:
    text = "" if value is None else str(value).strip()
    if not text:
        return None
    try:
        power = Decimal(text)
    except InvalidOperation:
        power = None
    if power is not None and power.is_finite() and power > 0:
        return None
    return f"{address}（{label}）请填写大于 0 的有限数值，单位 kW。"


def _transformer_values(row: list[Any]) -> dict[str, Any]:
    category_label = _cell(row, "F")
    category = _CATEGORY_BY_LABEL.get(str(category_label)) if category_label else None
    category_id = category.category_id if category else category_label
    raw_condition = _cell(row, "H")
    standard_conditions = raw_condition
    if category is not None and raw_condition not in (None, ""):
        option = next((item for item in condition_options(category.category_id)
                       if item.label == str(raw_condition)), None)
        if option is not None:
            standard_conditions = option.condition_id

    values: dict[str, Any] = {
        "device_name": _cell(row, "B"),
        "model": _cell(row, "C"),
        "quantity": _cell(row, "D"),
        "location": _cell(row, "E"),
        "category_id": category_id,
        "capacity_kva": _cell(row, "G"),
        "standard_conditions": standard_conditions,
        "no_load_loss_w": _cell(row, "J"),
        "load_loss_w": _cell(row, "K"),
        "photo": _cell(row, "S"),
        "fill_note": _cell(row, "T"),
        "hv_rated_voltage_kv": _cell(row, "V"),
        "lv_rated_voltage_kv": _cell(row, "W"),
        "uk_hl_rated_percent": _cell(row, "X"),
        "uk_ml_rated_percent": _cell(row, "Y"),
    }
    impedance = _cell(row, "I")
    if category is not None and category.table_no in {23, 24, 27, 28}:
        values["uk_hm_rated_percent"] = impedance
    else:
        values["uk_rated_percent"] = impedance
    return values


def _value_key_for_column(column: str, values: dict[str, Any]) -> str | None:
    field = _TRANSFORMER_INPUT_FIELDS.get(column)
    if field is None:
        return None
    if column != "I":
        return str(field.get("field_id") or "") or None
    category = _CATEGORY_BY_ID.get(str(values.get("category_id", "")))
    if category is not None and category.table_no in {23, 24, 27, 28}:
        return "uk_hm_rated_percent"
    return "uk_rated_percent"


def _source_input_errors_by_row(cell_metadata) -> dict[int, tuple[tuple[str, str], ...]]:
    grouped: dict[int, list[tuple[str, str]]] = {}
    for reference, metadata in cell_metadata.items():
        match = re.fullmatch(r"([A-Z]+)([1-9][0-9]*)", reference)
        if match is None:
            continue
        column = match.group(1)
        row_number = int(match.group(2))
        field = _TRANSFORMER_INPUT_FIELDS.get(column)
        if field is None:
            continue
        label = str(field.get("label") or column)
        address = f"{column}{row_number}（{label}）"
        if metadata.has_formula:
            grouped.setdefault(row_number, []).append(
                (column, f"{address}含有公式，请填写固定输入值后重试。"))
        if metadata.cell_type == "e":
            detail = f"（{metadata.raw_value}）" if metadata.raw_value else ""
            grouped.setdefault(row_number, []).append(
                (column, f"{address}含有Excel错误值{detail}，请修正后重试。"))
        if (metadata.is_date and column in _DATE_SENSITIVE_INPUT_COLUMNS
                and metadata.raw_value != ""):
            grouped.setdefault(row_number, []).append(
                (column, f"{address}被识别为日期或时间格式，请填写固定业务值后重试。"))
    return {row: tuple(errors) for row, errors in grouped.items()}


def _motor_values(row: list[Any]) -> dict[str, Any]:
    raw_category = _cell(row, "F")
    category = _MOTOR_CATEGORY_BY_LABEL.get(str(raw_category)) if raw_category else None
    category_id = category.category_id if category else raw_category

    raw_basis = _cell(row, "I")

    return {
        "device_name": _cell(row, "B"),
        "model": _cell(row, "C"),
        "quantity": _cell(row, "D"),
        "location": _cell(row, "E"),
        "category_id": category_id,
        "rated_voltage_kv": _cell(row, "G"),
        "rated_frequency_hz": _cell(row, "H"),
        # Preserve the selected display label; Domain input_contract performs
        # the controlled-label to stable-status conversion and records the raw.
        "efficiency_basis_status": raw_basis,
        "efficiency_basis_raw": raw_basis,
        "rated_output_power_kw": _cell(row, "J"),
        # H and K are passed through unchanged. The Application contract owns
        # frequency scope and positive-even pole validation/table coverage.
        "poles": _cell(row, "K"),
        "max_nameplate_speed_rpm": _cell(row, "L"),
        "measured_efficiency_pct": _cell(row, "M"),
        "photo": _cell(row, "R"),
        "user_note": _cell(row, "S"),
    }


def _motor_v63_values(row: list[Any]) -> dict[str, Any]:
    raw_category = _cell(row, "F")
    category = _MOTOR_CATEGORY_BY_LABEL.get(str(raw_category)) if raw_category else None
    category_id = category.category_id if category else raw_category
    return {
        "device_name": _cell(row, "B"),
        "model": _cell(row, "C"),
        "quantity": _cell(row, "D"),
        "location": _cell(row, "E"),
        "category_id": category_id,
        "rated_voltage_v": _cell(row, "G"),
        "rated_frequency_hz": _cell(row, "H"),
        "efficiency_basis_status": "RATED_NAMEPLATE",
        "input_contract_revision": "motor-input.v3",
        "rated_output_power_kw": _cell(row, "J"),
        "poles": _cell(row, "K"),
        "max_nameplate_speed_rpm": _cell(row, "L"),
        "rated_efficiency_pct": _cell(row, "M"),
        "photo": _cell(row, "R"),
        "user_note": _cell(row, "S"),
    }


def _motor_v64_values(row):
    from ...domain.devices.motor_hv.input_contract import MOTOR_PRODUCT_INPUT_CONTRACT
    result = _motor_v63_values(row)
    raw = _cell(row, "F")
    option = next((c for c in MOTOR_PRODUCT_INPUT_CONTRACT.categories if raw in (c.category_id, c.label)), None)
    result["category_id"] = option.category_id if option else raw
    result["cooling_method"] = _cell(row, "I")
    result["input_contract_revision"] = "motor-input.v4"
    return result


def _motor_v65_values(row):
    values = _motor_v63_values(row)
    raw_category = _cell(row, "F")
    category = _MOTOR_V65_CATEGORY_IDS.get(raw_category, raw_category)
    values.update(category_id=category, cooling_method=_cell(row, "I"),
                  input_contract_revision=MOTOR_V5_REVISION)
    branch = BRANCHES.get(category)
    if branch:
        values["category_raw"] = raw_category
        values.pop("efficiency_basis_status")
        values.pop("max_nameplate_speed_rpm")
        if not branch.pole_axis:
            values["rated_speed_rpm"] = _cell(row, "L")
        allowed = {field.field_id for field in branch.fields}
        for field_id in _PMSM_CATEGORY_INPUTS.values():
            if field_id not in allowed:
                values.pop(field_id, None)
    return values


def _motor_v64_source_input_errors_by_row(metadata):
    ordinary = {key: value for key, value in metadata.items() if not key.startswith("I")}
    grouped = _motor_v63_source_input_errors_by_row(ordinary)
    for ref, value in metadata.items():
        if re.fullmatch(r"I[1-9][0-9]*", ref) and (value.has_formula or value.cell_type == "e" or value.is_date):
            row = int(ref[1:])
            grouped[row] = grouped.get(row, ()) + (("I", f"{ref}（冷却方式）请填写固定IC代码，不接受公式、错误或日期。"),)
    return grouped


def _motor_source_input_errors_by_row(cell_metadata) -> dict[int, tuple[tuple[str, str], ...]]:
    grouped: dict[int, list[tuple[str, str]]] = {}
    for reference, metadata in cell_metadata.items():
        match = re.fullmatch(r"([A-Z]+)([1-9][0-9]*)", reference)
        if match is None:
            continue
        column = match.group(1)
        row_number = int(match.group(2))
        field = _MOTOR_INPUT_FIELDS.get(column)
        if field is None:
            continue
        label = str(field.get("label") or column)
        address = f"{column}{row_number}（{label}）"
        if metadata.has_formula:
            grouped.setdefault(row_number, []).append(
                (column, f"{address}含有公式，请填写固定输入值后重试。"))
        if metadata.cell_type == "e":
            detail = f"（{metadata.raw_value}）" if metadata.raw_value else ""
            grouped.setdefault(row_number, []).append(
                (column, f"{address}含有Excel错误值{detail}，请修正后重试。"))
        if (metadata.is_date and column in _MOTOR_DATE_SENSITIVE_INPUT_COLUMNS
                and metadata.raw_value != ""):
            grouped.setdefault(row_number, []).append(
                (column, f"{address}被识别为日期或时间格式，请填写固定业务值后重试。"))
        if (column == "M" and metadata.is_percentage
                and metadata.raw_value != ""):
            grouped.setdefault(row_number, []).append((
                column,
                f"{address}使用了百分比单元格格式，请取消该格式并按普通数值填写"
                "（例如90，不要输入90%）。"))
    return {row: tuple(errors) for row, errors in grouped.items()}


def _motor_v63_source_input_errors_by_row(
        cell_metadata) -> dict[int, tuple[tuple[str, str], ...]]:
    grouped: dict[int, list[tuple[str, str]]] = {}
    for reference, metadata in cell_metadata.items():
        match = re.fullmatch(r"([A-Z]+)([1-9][0-9]*)", reference)
        if match is None:
            continue
        column = match.group(1)
        row_number = int(match.group(2))
        if column == "I":
            if metadata.has_formula or metadata.cell_type == "e":
                grouped.setdefault(row_number, []).append((
                    column,
                    f"I{row_number}（已停用字段）在V6.3中必须留空；"
                    "若该值是旧版效率口径信息，请改用V6.2模板导入后再整理。"))
            continue
        field = _MOTOR_V63_INPUT_FIELDS.get(column)
        if field is None:
            continue
        label = str(field.get("label") or column)
        address = f"{column}{row_number}（{label}）"
        if metadata.has_formula:
            grouped.setdefault(row_number, []).append(
                (column, f"{address}含有公式，请填写固定输入值后重试。"))
        if metadata.cell_type == "e":
            detail = f"（{metadata.raw_value}）" if metadata.raw_value else ""
            grouped.setdefault(row_number, []).append(
                (column, f"{address}含有Excel错误值{detail}，请修正后重试。"))
        if (metadata.is_date and column in _MOTOR_DATE_SENSITIVE_INPUT_COLUMNS
                and metadata.raw_value != ""):
            grouped.setdefault(row_number, []).append(
                (column, f"{address}被识别为日期或时间格式，请填写固定业务值后重试。"))
        if (column == "M" and metadata.is_percentage
                and metadata.raw_value != ""):
            grouped.setdefault(row_number, []).append((
                column,
                f"{address}使用了百分比单元格格式，请取消该格式并按普通数值填写"
                "（例如90，不要输入90%）。"))
    return {row: tuple(errors) for row, errors in grouped.items()}


def _motor_value_key_for_column(column: str) -> tuple[str, ...]:
    field = _MOTOR_INPUT_FIELDS.get(column)
    if field is None:
        return ()
    key = str(field.get("field_id") or "")
    if not key:
        return ()
    if column == "I":
        return ("efficiency_basis_status", "efficiency_basis_raw")
    return (key,)


def _motor_v63_value_key_for_column(column: str) -> tuple[str, ...]:
    field = _MOTOR_V63_INPUT_FIELDS.get(column)
    if field is None:
        return ()
    key = str(field.get("field_id") or "")
    return (key,) if key else ()


class TransformerWorkbookReader:
    """读取已登记统一模板的「变压器」Sheet为Application批量输入行。"""

    def read(self, source: Path, *, template_identity: dict[str, str] | None = None
             ) -> BatchSourceWorkbook:
        source = Path(source)
        validation = validate_template_for_io(source)
        if not validation.is_valid:
            raise OOXMLReadError(validation.message)
        if validation.identity.get("template_version") not in {"V6.1", "V6.2", "V6.3", "V6.4", "V6.5", "V6.6", "V6.7", "V6.8", "V6.9", "V6.10"}:
            raise OOXMLReadError(
                "当前工作簿的变压器Sheet尚未接入；请使用V6.1至V6.10模板")

        contract = TRANSFORMER_SHEET_CONTRACT
        input_columns = set(_TRANSFORMER_INPUT_FIELDS)
        with OOXMLWorkbook(source) as workbook:
            grid = workbook.rows(TRANSFORMER_SHEET)
            cell_metadata = workbook.cell_metadata(
                TRANSFORMER_SHEET, columns=input_columns)
        source_errors_by_row = _source_input_errors_by_row(cell_metadata)
        header_index = int(contract["header_row"]) - 1
        if header_index < 0 or header_index >= len(grid):
            raise OOXMLReadError("「变压器」Sheet缺少正式表头行")
        # V61TransformerTemplateResource已对整行表头按Manifest逐列核对。

        rows: list[BatchSourceRow] = []
        blank = 0
        for row_number, raw in enumerate(grid[header_index + 1:],
                                         start=header_index + 2):
            values = _transformer_values(raw)
            source_errors = source_errors_by_row.get(row_number, ())
            for column, _message in source_errors:
                key = _value_key_for_column(column, values)
                if key is not None:
                    values[key] = ""
            if _is_blank(values) and not source_errors:
                blank += 1
                continue
            rows.append(BatchSourceRow(
                row_number=row_number, values=values,
                input_errors=tuple(message for _column, message in source_errors)))

        identity = dict(template_identity or validation.identity or {})
        identity.update({
            "sheet_id": str(contract["sheet_id"]),
            "sheet_contract_revision": str(contract["contract_revision"]),
        })
        if validation.identity_source:
            identity["identity_source"] = validation.identity_source
        return BatchSourceWorkbook(
            path=str(source), rows=tuple(rows), skipped_blank_rows=blank,
            template_identity=identity)


class MotorWorkbookReader:
    """读取V6.2旧口径、V6.3铭牌额定、V6.4高压及V6.5永磁候选电动机输入。"""

    def read(self, source: Path, *, template_identity: dict[str, str] | None = None
             ) -> BatchSourceWorkbook:
        source = Path(source)
        validation = validate_template_for_io(source)
        if not validation.is_valid:
            raise OOXMLReadError(validation.message)
        version = (validation.identity or {}).get("template_version")
        if version == "V6.2":
            contract = MOTOR_SHEET_CONTRACT
            values_from_row = _motor_values
            errors_from_cells = _motor_source_input_errors_by_row
            key_for_column = _motor_value_key_for_column
        elif version == "V6.4":
            contract = MOTOR_V64_SHEET_CONTRACT
            values_from_row = _motor_v64_values
            errors_from_cells = _motor_v64_source_input_errors_by_row
            key_for_column = lambda col: ("cooling_method",) if col == "I" else _motor_v63_value_key_for_column(col)
        elif version in {"V6.5", "V6.6", "V6.7", "V6.8", "V6.9", "V6.10"}:
            contract = MOTOR_V65_SHEET_CONTRACT
            values_from_row = _motor_v65_values
            errors_from_cells = _motor_v64_source_input_errors_by_row
            key_for_column = lambda col: (("cooling_method",) if col == "I" else
                ("max_nameplate_speed_rpm", "rated_speed_rpm") if col == "L" else _motor_v63_value_key_for_column(col))
        elif version == "V6.3":
            contract = MOTOR_V63_SHEET_CONTRACT
            values_from_row = _motor_v63_values
            errors_from_cells = _motor_v63_source_input_errors_by_row
            key_for_column = _motor_v63_value_key_for_column
        else:
            raise OOXMLReadError("电动机Sheet仅在V6.2至V6.5模板中接通")

        input_columns = set(_MOTOR_INPUT_FIELDS if version == "V6.2"
                            else _MOTOR_V63_INPUT_FIELDS) | {"I"}
        with OOXMLWorkbook(source) as workbook:
            grid = workbook.rows(str(contract["sheet_name"]))
            has_input_power = len(grid) >= 3 and has_motor_power_column(version, grid[2])
            if has_input_power:
                input_columns.add("U")
            cell_metadata = workbook.cell_metadata(
                str(contract["sheet_name"]), columns=input_columns)
        source_errors_by_row = errors_from_cells(cell_metadata)
        header_index = int(contract["header_row"]) - 1
        if header_index < 0 or header_index >= len(grid):
            raise OOXMLReadError("「电动机」Sheet缺少正式表头行")

        rows: list[BatchSourceRow] = []
        blank = 0
        for row_number, raw in enumerate(grid[header_index + 1:],
                                         start=header_index + 2):
            values = values_from_row(raw)
            source_errors = list(source_errors_by_row.get(row_number, ()))
            input_warnings = ()
            if has_input_power:
                power = _cell(raw, "U")
                values[MOTOR_POWER_FIELD["field_id"]] = power
                cell = cell_metadata.get(f"U{row_number}")
                invalid_power_cell = cell and (cell.has_formula or cell.cell_type == "e" or
                                               (cell.raw_value and (cell.is_date or cell.is_percentage)))
                if str(_cell(raw, "M")).strip() and (power not in (None, "") or invalid_power_cell):
                    input_warnings = (f"已填写M{row_number}额定效率，本行忽略U{row_number}输入功率。",)
                elif invalid_power_cell:
                    source_errors.append(("U", f"U{row_number}（同工况额定有功输入功率）须填写固定的kW数值。"))
            category = values.get("category_id")
            source_values = dict(values) if version in {"V6.5", "V6.6", "V6.7", "V6.8", "V6.9", "V6.10"} and category in BRANCHES else None
            if input_warnings:
                values.pop(MOTOR_POWER_FIELD["field_id"])
            supplied_category = _cell(raw, "F")
            if version not in {"V6.5", "V6.6", "V6.7", "V6.8", "V6.9", "V6.10"} and _MOTOR_V65_CATEGORY_IDS.get(supplied_category) in BRANCHES:
                source_errors.append(("F", f"F{row_number}永磁电动机类别需要V6.5模板。"))
            elif version in {"V6.2", "V6.3"} and category not in (None, "") and category not in {c.category_id for c in MOTOR_CATEGORIES}:
                source_errors.append(("F", f"F{row_number}类别不属于该模板契约；高压电动机请使用V6.4明确选择。"))
            elif version in {"V6.5", "V6.6", "V6.7", "V6.8", "V6.9", "V6.10"} and category not in (None, "") and supplied_category not in _MOTOR_V65_CATEGORY_IDS:
                source_errors.append(("F", f"F{row_number}类别不属于V6.5模板契约，请从类别列表选择。"))
            branch = BRANCHES.get(category) if version in {"V6.5", "V6.6", "V6.7", "V6.8", "V6.9", "V6.10"} else None
            cooling_allowed = category == HV_CATEGORY_ID or branch is not None and branch.high_voltage
            if (version in {"V6.4", "V6.5", "V6.6", "V6.7", "V6.8", "V6.9", "V6.10"} and not cooling_allowed
                    and _cell(raw, "I") not in (None, "")):
                source_errors.append(("I", f"I{row_number}冷却方式仅用于明确高压类别；低压类别请留空。"))
            if (version == "V6.3" and _cell(raw, "I") not in (None, "")
                    and not any(column == "I" for column, _message in source_errors)):
                source_errors.append((
                    "I",
                    f"I{row_number}（已停用字段）在V6.3中必须留空；"
                    "若该值是旧版效率口径信息，请改用V6.2模板导入后再整理。"))
            if (category not in {"OTHER_CATEGORY", "UNCERTAIN_CATEGORY"}
                    and not any(column == "J" for column, _message in source_errors)):
                problem = _power_input_error(values["rated_output_power_kw"], f"J{row_number}", "额定输出功率")
                if problem:
                    source_errors.append(("J", problem))
                    if source_values is None:
                        source_values = dict(values)
            for column, _message in source_errors:
                if column == "U":
                    values[MOTOR_POWER_FIELD["field_id"]] = ""
                    continue
                for key in key_for_column(column):
                    if version not in {"V6.5", "V6.6", "V6.7", "V6.8", "V6.9", "V6.10"} or key in values:
                        values[key] = ""
            blank_values = values
            if version in {"V6.3", "V6.4", "V6.5", "V6.6", "V6.7", "V6.8", "V6.9", "V6.10"}:
                blank_values = {
                    key: value for key, value in values.items()
                    if key not in {"efficiency_basis_status", "input_contract_revision"}
                }
            if _is_blank(blank_values) and not source_errors:
                blank += 1
                continue
            rows.append(BatchSourceRow(
                row_number=row_number, values=values,
                input_errors=tuple(message for _column, message in source_errors), source_values=source_values,
                input_warnings=input_warnings))

        identity = dict(template_identity or validation.identity or {})
        identity.update({
            "sheet_id": str(contract["sheet_id"]),
            "sheet_contract_revision": str(contract["contract_revision"]),
        })
        if validation.identity_source:
            identity["identity_source"] = validation.identity_source
        return BatchSourceWorkbook(
            path=str(source), rows=tuple(rows), skipped_blank_rows=blank,
            template_identity=identity)


def _populated_input_rows(source: Path, name: str, contract: dict, identity: dict) -> tuple[int, ...]:
    from .extended_sheets import input_fields, resolve_extended_contract

    first_row = int(contract["header_row"]) + 1
    with OOXMLWorkbook(source) as workbook:
        rows = workbook.rows(name)
        if contract.get("contract_revision") == "extended-input.v1":
            try:
                contract = resolve_extended_contract(rows, contract, identity)
            except OOXMLReadError:
                # A deselected sheet is preserved even after edits to its headers.
                pass
        columns = {field["column"] for field in input_fields(contract)}
        if name == "电动机" and len(rows) >= 3 and has_motor_power_column(identity.get("template_version"), rows[2]):
            columns.add("U")
        metadata = workbook.cell_metadata(name, columns=columns)
    populated = {number for number, row in enumerate(rows[first_row - 1:], first_row)
                 if any(_cell(row, column) not in ("", None) for column in columns)}
    for address, cell in metadata.items():
        row_number = int(address.lstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ"))
        if row_number >= first_row and (cell.has_formula or cell.cell_type == "e"):
            populated.add(row_number)
    return tuple(sorted(populated))


class UnifiedWorkbookReader(UnifiedWorkbookReaderPort):
    """按模板Manifest同时读取已接通Sheet，并列明保留未处理Sheet。"""

    def __init__(self, *, extended_profiles=None, pump_reader: V6PumpWorkbookReader | None = None,
                 transformer_reader: TransformerWorkbookReader | None = None,
                 motor_reader: MotorWorkbookReader | None = None):
        self.extended_profiles = extended_profiles or {}
        pump = pump_reader or V6PumpWorkbookReader()
        transformer = transformer_reader or TransformerWorkbookReader()
        motor = motor_reader or MotorWorkbookReader()
        self._sheet_readers = {
            "centrifugal_pump": lambda source, identity: pump.read(source),
            "transformer": lambda source, identity: transformer.read(source, template_identity=identity),
            "industrial_boiler": self._read_boiler,
            "compressor": lambda source, identity: CompressorWorkbookReader().read(
                source, template_identity=identity),
            "motor": lambda source, identity: motor.read(source, template_identity=identity),
        }

    @staticmethod
    def _read_boiler(source, identity):
        from .boiler_workbook_reader import BoilerWorkbookReader
        return BoilerWorkbookReader().read(source, template_identity=identity)

    def locate_input_issues(self, source, name, sheet, outcomes, issues):
        """Resolve diagnostics against the physical layout of this input snapshot."""
        pending = [issue for issue in issues if issue.kind == "INPUT_ERROR"]
        if not pending:
            return
        rows = {row.row_number: row for row in sheet.rows}
        by_column = {f["column"]: f for f in sheet.input_fields if f.get("field_id")}
        if name == "电动机":
            by_column.setdefault("U", MOTOR_POWER_FIELD)
        aliases = {
            "变压器": {"uk_hm_rated_percent": "uk_rated_percent"},
            "空压机": {"rated_input_power_kw": "rated_power_by_category",
                     "rated_motor_output_power_kw": "rated_power_by_category"},
        }.get(name, {})
        with OOXMLWorkbook(source) as book:
            grid = book.rows(name)
            metadata = book.cell_metadata(name, columns=set(by_column))
        for issue in pending:
            row = rows[issue.row_number]
            outcome = outcomes[issue.row_number]
            fields = outcome.derived.get("invalid_fields", ())
            if not fields and issue.field_label == "数量":
                fields = ("quantity",)
            profile = self.extended_profiles.get(row.values.get("category_id"), {})
            profile_fields = {key: (label, unit) for key, label, unit, _ in profile.get("fields", ())}
            columns = []
            for field_id in fields:
                key = aliases.get(field_id, field_id)
                candidates = [c for c, f in by_column.items() if f["field_id"] == key]
                if len(candidates) > 1:
                    candidates = [col for col in candidates
                                  if (by_column[col]["label"], by_column[col].get("unit", "")) == profile_fields.get(key)]
                if len(candidates) == 1:
                    columns.extend(candidates)
            # Source-ingress errors carry their exact address before the explanation.
            for message in row.input_errors:
                match = re.match(r"^([A-Z]+)([1-9][0-9]*)", message)
                if match and int(match[2]) == row.row_number:
                    columns.append(match[1])
            columns = list(dict.fromkeys(columns))
            if not columns:
                continue
            issue.cells = tuple(f"{col}{row.row_number}" for col in columns)
            issue.field_label = "、".join(by_column[col]["label"] for col in columns if col in by_column)
            values = []
            for col, cell in zip(columns, issue.cells):
                meta = metadata.get(cell)
                value = _cell(grid[row.row_number - 1], col)
                if meta and meta.has_formula:
                    value = f"={meta.formula}" if meta.formula else "公式"
                values.append(str(value))
            issue.current_values = tuple(values)
            if (row.input_errors and not profile and not issue.allowed_values
                    and len(columns) == 1 and by_column.get(columns[0], {}).get("field_id") == "category_id"):
                from .extended_sheets import profile_sheet
                issue.allowed_values = tuple(p["label"] for key, p in self.extended_profiles.items()
                                             if profile_sheet(key, p) == name)
            outcome.derived["input_issue"] = issue.as_dict()

    def read(self, source: Path) -> UnifiedSourceWorkbook:
        return self._read(source, selected=None)

    def read_selected(self, source: Path, sheet_names: frozenset[str]) -> UnifiedSourceWorkbook:
        return self._read(source, selected=sheet_names)

    def _read(self, source: Path, selected: frozenset[str] | None) -> UnifiedSourceWorkbook:
        source = Path(source)
        validation = validate_template_for_io(source)
        if not validation.is_valid:
            raise OOXMLReadError(validation.message)
        identity = dict(validation.identity or {})
        if validation.identity_source:
            identity["identity_source"] = validation.identity_source
        version = identity.get("template_version")
        entry = next((item for item in TEMPLATE_MANIFEST["templates"]
                      if item.get("template_id") == identity.get("template_id")
                      and item.get("template_version") == version), None)
        if entry is None:
            raise OOXMLReadError("工作簿模板身份未在Manifest登记")

        sheets: dict[str, BatchSourceWorkbook] = {}
        unprocessed: list[str] = []
        unprocessed_rows: dict[str, tuple[int, ...]] = {}
        for sheet in entry.get("sheets", ()):
            name = str(sheet.get("sheet_name", ""))
            sheet_id = sheet.get("sheet_id")
            if sheet_id in _NON_DEVICE_SHEET_IDS:
                continue
            if sheet.get("status") != "CONNECTED":
                if name in validation.sheet_names:
                    unprocessed.append(name)
                continue
            if selected is not None and name not in selected:
                unprocessed.append(name)
                rows = _populated_input_rows(source, name, sheet, identity)
                if rows:
                    unprocessed_rows[name] = rows
                continue
            if sheet.get("contract_revision") == "extended-input.v1":
                from .extended_sheets import read_extended
                if not self.extended_profiles:
                    raise OOXMLReadError("请使用支持本模板的全设备候选版本。")
                with OOXMLWorkbook(source) as book:
                    sheets[name] = read_extended(book, name, sheet, self.extended_profiles, identity)
            elif reader := self._sheet_readers.get(sheet_id):
                workbook = reader(source, identity)
                sheets[name] = replace(workbook, input_fields=tuple(sheet["fields"]), field_labels={
                    field["field_id"]: field["label"] for field in sheet["fields"]
                    if field.get("role") == "input" and field.get("label")
                })
            elif name in validation.sheet_names:
                unprocessed.append(name)
        if not sheets and selected is None:
            raise OOXMLReadError("工作簿没有可评价的已接通Sheet")
        messages = ()
        if version not in {"V6.6", "V6.7", "V6.8", "V6.9", "V6.10"} and "空压机" in unprocessed:
            with OOXMLWorkbook(source) as book:
                rows = book.rows("空压机")
                active = any(any(_cell(row, col) not in (None, "") for col in ("B","C","D","E","F","G","H","I","J","K","P","Q")) for row in rows[3:])
            if active:
                messages = ("空压机尚未评价，请使用V6.6模板填写空压机数据。",)
        if version not in {"V6.7", "V6.8", "V6.9", "V6.10"} and "工业锅炉" in unprocessed:
            with OOXMLWorkbook(source) as book:
                active = any(any(_cell(row, col) not in (None, "") for col in "BCDEFGHIJKLQR") for row in book.rows("工业锅炉")[3:])
            if active:
                messages += ("旧锅炉字段语义不同，工业锅炉尚未评价，请使用V6.7模板重新填写。",)
        return UnifiedSourceWorkbook(
            path=str(source), sheets=sheets, template_identity=identity,
            unprocessed_sheets=tuple(unprocessed), compatibility_messages=messages,
            unprocessed_rows=unprocessed_rows)


class CompressorWorkbookReader:
    def read(self, source, *, template_identity=None):
        from ...domain.devices.compressor.input_contract import CATEGORIES, CONTRACT, REVISION
        validation = validate_template_for_io(source)
        if not validation.is_valid:
            raise OOXMLReadError(validation.message)
        if validation.identity.get("template_version") not in {"V6.6", "V6.7", "V6.8", "V6.9", "V6.10"}:
            raise OOXMLReadError("空压机批量评价请使用V6.6模板")
        with OOXMLWorkbook(source) as book:
            grid = book.rows("空压机")
            metadata = book.cell_metadata("空压机", columns={"B","C","D","E","F","G","H","I","J","K","P","Q"})
        categories = {value: c for c in CATEGORIES for value in (c.category_id, c.label)}
        rows = []
        blank = 0
        for n, raw in enumerate(grid[3:], 4):
            inputs = {col: _cell(raw, col) for col in ("B","C","D","E","F","G","H","I","J","K","P","Q")}
            errors = []
            invalid_cells = set()
            for col in inputs:
                meta = metadata.get(f"{col}{n}")
                if meta and (meta.has_formula or meta.cell_type == "e" or meta.is_date or meta.is_percentage):
                    invalid_cells.add(col)
                    errors.append(f"{col}{n}请填写固定输入值，不接受公式、错误、日期或百分比格式。")
            if not any(v not in (None, "") for v in inputs.values()) and not errors:
                blank += 1
                continue
            category = categories.get(inputs["F"])
            portable = category is not None and category.table_no is not None and category.table_no >= 5
            values = dict(device_name=inputs["B"], model=inputs["C"], quantity=inputs["D"], location=inputs["E"],
                category_id=category.category_id if category else inputs["F"], volume_flow_m3_min=inputs["H"],
                rated_discharge_pressure_mpa=inputs["I"], specific_power_kw_per_m3_min=inputs["K"],
                photo=inputs["P"], user_note=inputs["Q"], input_contract_revision=REVISION)
            power_key = "rated_input_power_kw" if portable else "rated_motor_output_power_kw"
            values[power_key] = inputs["G"]
            if "G" not in invalid_cells and (category is None or category.table_no is not None):
                fields = CONTRACT.visible_fields(category.category_id) if category else ()
                label = next((field.label for field in fields if field.field_id == power_key), "额定功率")
                problem = _power_input_error(inputs["G"], f"G{n}", label)
                if problem:
                    errors.append(problem)
            if portable:
                if inputs["J"] not in (None, ""):errors.append(f"J{n}直联便携类别不填写冷却方式。")
            else:
                values["cooling_method"] = {"风冷":"AIR", "液冷":"LIQUID", "AIR":"AIR", "LIQUID":"LIQUID"}.get(inputs["J"], inputs["J"])
            rows.append(BatchSourceRow(n, values, input_errors=tuple(errors), source_values=dict(values)))
        identity = dict(template_identity or validation.identity)
        identity.update(sheet_id="compressor", sheet_contract_revision=REVISION)
        return BatchSourceWorkbook(str(source),tuple(rows),blank,identity)
