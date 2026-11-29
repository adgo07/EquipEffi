"""新增设备工作表的列来自同一应用字段定义。"""
from ...application.ports.batch_workbook import BatchSourceRow, BatchSourceWorkbook
from .boiler_sheet_contract import column_letter
from .ooxml_reader import OOXMLWorkbook, OOXMLReadError

_LEGACY_PUMP_FIELDS = (
    ("head_at_rated_flow", "额定流量下扬程", "m"),
    ("grade3_efficiency_allowance", "产品标准规定的三级效率扣减值", "百分点"),
)
_RETAINED_CHILLER_FIELDS = frozenset({
    "measured_metric", "measured_secondary_metric", "measured_tertiary_metric",
})
_RETAINED_PUMP_FIELDS = frozenset({"hydraulic_acceptance_grade1", "hydraulic_acceptance_grade23"})
_DOWNLOAD_CHILLER_LABELS = {
    "labelled_metric": "能效指标", "labelled_secondary_metric": "附加指标1",
    "labelled_tertiary_metric": "附加指标2",
}

STANDARD_SHEETS = {"GB 28381-2026": "鼓风机", "GB 32030-2022": "潜水电泵",
                   "GB/T 36561-2018": "热处理设备", "GB 19577-2024": "热泵和冷水机组",
                   "GB 29541-2013": "热泵热水机", "GB 37479-2019": "风管送风式空调",
                   "GB 19576-2019": "单元式空调", "GB 21454-2021": "多联式空调"}


def profile_sheet(key, profile):
    if profile["standard"] == "GB 19761-2020":
        return "轴流通风机" if "axial" in key else "离心通风机"
    return STANDARD_SHEETS[profile["standard"]]


def sheet_fields(profiles):
    columns = [("device_name", "设备名称", ""), ("quantity", "数量", "台"), ("category_id", "类别", "")]
    for profile in profiles.values():
        for key, label, unit, _ in profile["fields"]:
            if (key, label, unit) not in columns:
                columns.append((key, label, unit))
    columns += [("conclusion", "评价结论", ""), ("reason", "评价说明", "")]
    return [dict(column=column_letter(i), label=label, unit=unit, field_id=key,
                 role="result" if key in ("conclusion", "reason") else "input")
            for i, (key, label, unit) in enumerate(columns, 1)]


def header(field):
    return field["label"] + (f"（{field['unit']}）" if field["unit"] else "")


def is_retained_chiller_field(contract, field):
    return (contract.get("sheet_id") == "heat_pump_chiller"
            and field["field_id"] in _RETAINED_CHILLER_FIELDS)


def is_retained_field(contract, field):
    return ((contract["sheet_id"] == "heat_pump_chiller" and field.get("field_id") in _RETAINED_CHILLER_FIELDS)
            or (contract["sheet_id"] == "submersible_pump" and field.get("field_id") in _RETAINED_PUMP_FIELDS))


def input_fields(contract):
    return tuple(field for field in contract["fields"]
                 if field["role"] == "input" and not is_retained_chiller_field(contract, field))


def download_header(contract, field):
    if is_retained_field(contract, field):
        return header(field) + "（保留）"
    if contract["sheet_id"] == "heat_pump_chiller" and field["field_id"] in _DOWNLOAD_CHILLER_LABELS:
        return _DOWNLOAD_CHILLER_LABELS[field["field_id"]]
    return header(field)


def read_extended(book, name, contract, profiles, identity):
    fields = contract["fields"]
    applicable = {k: p for k,p in profiles.items() if profile_sheet(k,p) == name}
    version = identity.get("template_version")
    legacy = version == "V6.8"
    if version in {"V6.8", "V6.9"}:
        from .template_resource import V68_TEMPLATE_ENTRY, V69_TEMPLATE_ENTRY
        frozen = V68_TEMPLATE_ENTRY if legacy else V69_TEMPLATE_ENTRY
        old_contract = next(sheet for sheet in frozen["sheets"] if sheet["sheet_name"] == name)
        expected_fields = old_contract["fields"]
    else:
        expected_fields = sheet_fields(applicable)
    if contract.get("sheet_id") == "heat_pump_chiller" and version == "V6.10":
        # Physical columns in V6.10 retain their positions, including retired inputs.
        def active_layout(columns):
            return [{key: value for key, value in field.items() if key != "column"}
                    for field in columns if not is_retained_chiller_field(contract, field)]

        fields_match = active_layout(expected_fields) == active_layout(fields)
    else:
        fields_match = expected_fields == fields
    if list(applicable) != contract["profiles"] or not fields_match:
        raise OOXMLReadError(f"{name}模板字段与评价输入约定不一致")
    grid = book.rows(name)
    original_headers = [header(f) for f in fields]
    allowed_headers = (original_headers,)
    current_download_headers = None
    if version == "V6.10":
        current_download_headers = [download_header(contract, f) for f in fields]
        allowed_headers += (current_download_headers, [
            header(f) + ("（保留）" if is_retained_chiller_field(contract, f) else "")
            for f in fields
        ])
    actual_headers = list(grid[2][:len(fields)]) if len(grid) >= 3 else []
    if actual_headers not in allowed_headers:
        raise OOXMLReadError(f"{name}列名或单位与模板不一致")
    retained = [(i, f) for i, f in enumerate(fields)
                if is_retained_chiller_field(contract, f)
                or (actual_headers == current_download_headers and is_retained_field(contract, f))]
    inputs = [(i, f) for i, f in enumerate(fields) if f["role"] == "input" and (i, f) not in retained]
    retained_keys = {field["field_id"] for _, field in retained}
    legacy_columns = {(f["field_id"], f["label"], f["unit"]): f["column"] for _, f in inputs
                      if legacy and (f["field_id"], f["label"], f["unit"]) in _LEGACY_PUMP_FIELDS}
    columns = {(f["field_id"], f["label"], f["unit"]): f["column"] for _, f in inputs}
    metadata = book.cell_metadata(name, columns={f["column"] for _,f in inputs})
    by_label = {profiles[k]["label"]: k for k in contract["profiles"]}
    rows = []
    for number, raw in enumerate(grid[3:],4):
        entries = {}
        errors = []
        for i,f in inputs:
            address = f"{f['column']}{number}"
            value = raw[i] if i < len(raw) else ""
            cell = metadata.get(address)
            if cell and (cell.has_formula or cell.cell_type == "e" or cell.is_date or cell.is_percentage):
                errors.append(f"{address}（{header(f)}）请填写固定值，不使用公式、Excel 错误值、日期或百分比格式。")
            if cell and cell.cell_type in ("","n") and cell.raw_value and not cell.has_formula:
                value = cell.raw_value
            if value not in (None, ""):
                entries[(f["field_id"], f["label"], f["unit"])] = value
        if not entries and not errors:
            continue
        label = entries.get(("category_id","类别",""), "")
        key = by_label.get(label) if label or len(by_label) != 1 else next(iter(by_label.values()))
        values = {"category_id": key or label, "quantity": entries.get(("quantity","数量","台"),""),
                  "device_name": entries.get(("device_name","设备名称",""),"")}
        if key:
            for k,l,u,_ in profiles[key]["fields"]:
                # An old rated-flow measurement does not establish head at the
                # prescribed flow. Keep the original in the source snapshot.
                if k not in retained_keys:
                    values[k] = entries.get((k, l, u), "")
        else:
            errors.append(f"{columns['category_id', '类别', '']}{number}（类别）请从本表下拉列表选择设备类别。")
        source_values = dict(values)
        legacy_cells = [
            dict(cell=f"{legacy_columns[field]}{number}", label=field[1], unit=field[2], value=entries[field])
            for field in _LEGACY_PUMP_FIELDS if field in legacy_columns and field in entries
        ]
        legacy_cells.extend(
            dict(cell=f"{field['column']}{number}", label=field["label"], unit=field["unit"], value=raw[i])
            for i, field in retained if i < len(raw) and raw[i] not in (None, "")
        )
        if legacy_cells:
            source_values["legacy_input_cells"] = legacy_cells
        rows.append(BatchSourceRow(number, values, tuple(errors), source_values))
    return BatchSourceWorkbook(str(book.path), tuple(rows), len(grid[3:])-len(rows), identity)
