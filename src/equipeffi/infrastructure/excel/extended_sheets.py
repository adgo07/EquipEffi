"""新增设备工作表的列来自同一应用字段定义。"""
from decimal import Context, Decimal, InvalidOperation, ROUND_HALF_EVEN

from ...application.ports.batch_workbook import BatchSourceRow, BatchSourceWorkbook
from ...domain.devices.extended.air_water import AXIAL_FLOW_AT_SPECIFIED_HEAD
from .boiler_sheet_contract import column_letter
from .ooxml_reader import OOXMLReadError

_LEGACY_PUMP_FIELDS = (
    ("head_at_rated_flow", "额定流量下扬程", "m"),
    ("grade3_efficiency_allowance", "产品标准规定的三级效率扣减值", "百分点"),
)
_RETAINED_CHILLER_FIELDS = frozenset({
    "measured_metric", "measured_secondary_metric", "measured_tertiary_metric",
})
_RETAINED_PUMP_FIELDS = frozenset({"hydraulic_acceptance_grade1", "hydraulic_acceptance_grade23"})
_OLD_LARGE_TABLE_FIELDS = frozenset({
    "pump_basis_source", "pump_supply_voltage", "pump_supply_frequency", "pump_motor_synchronous_speed",
    "pump_large_motor_kind", "pump_large_construction", "pump_large_motor_fill", "pump_large_specific_speed",
    "pump_large_vfd", "thrust_disc_sliding_bearing", "pump_large_cooling_loop",
})
_OLD_RETIRED_PUMP_FIELDS = _OLD_LARGE_TABLE_FIELDS - {
    "pump_basis_source", "pump_supply_voltage", "pump_supply_frequency", "pump_motor_synchronous_speed",
    "thrust_disc_sliding_bearing",
}
_CURRENT_PUMP_CHOICES = {"pump_basis_source", "pump_large_motor_kind", "small_pump_motor_basis"}
_DEVICE_IDENTITY_FIELDS = (("model", "型号"), ("location", "安装位置"))
_DOWNLOAD_CHILLER_LABELS = {
    "labelled_metric": "能效指标", "labelled_secondary_metric": "附加指标1",
    "labelled_tertiary_metric": "附加指标2",
}
_FURNACE_DOWNLOAD_HEADERS = {
    "C": "评价项目",
    "H": "统计期总耗电量（kW·h，按标准边界统计）",
    "I": "合格工件总折合重量（t）",
    "P": "实际单位产品能耗（与基准值同口径、同单位）",
    "Q": "综合工艺能耗基准值",
    "W": "空炉损耗功率比（%，与空炉损耗功率二选一）",
}
_CURRENT_DOWNLOAD_LAYOUT = "v6.10-guided.v6"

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
            if key in profile.get("workbook_shared_fields", ()):
                continue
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
    return (field.get("retired", False)
            or (contract["sheet_id"] == "heat_pump_chiller" and field.get("field_id") in _RETAINED_CHILLER_FIELDS)
            or (contract["sheet_id"] == "submersible_pump" and field.get("field_id") in _RETAINED_PUMP_FIELDS))


def input_fields(contract):
    return tuple(field for field in contract["fields"]
                 if field["role"] == "input" and not field.get("retired") and not is_retained_chiller_field(contract, field))


def download_header(contract, field, *, legacy=False):
    if legacy and is_retained_field(contract, field):
        return header(field) + "（保留）"
    if contract["sheet_id"] == "heat_pump_chiller" and field["field_id"] in _DOWNLOAD_CHILLER_LABELS:
        return _DOWNLOAD_CHILLER_LABELS[field["field_id"]]
    if not legacy and contract["sheet_id"] == "heat_treatment":
        return _FURNACE_DOWNLOAD_HEADERS.get(field["column"], header(field))
    return header(field)


def _previous_download_contract(contract):
    """The earlier V6.10 export used P for the distinct axial-pump flow point."""
    if contract["sheet_id"] != "submersible_pump":
        return contract
    key, label, unit, _ = AXIAL_FLOW_AT_SPECIFIED_HEAD
    fields = [field if field["field_id"] != "hydraulic_acceptance_grade1" else
              dict(field, field_id=key, label=label, unit=unit) for field in contract["fields"]]
    return dict(contract, fields=fields)


def basic_input_profiles():
    from ...domain.devices.extended.air_water import PROFILES as air_water
    from ...domain.devices.extended.furnace import PROFILES as furnace

    return air_water | furnace


def _with_device_identity(contract):
    fields = list(contract["fields"])
    for key, label in _DEVICE_IDENTITY_FIELDS:
        if key == "model" and contract["sheet_id"] == "submersible_pump":
            continue  # 产品型号 already exists and may determine the pump's evaluation inputs.
        fields.append(dict(column=column_letter(len(fields) + 1), field_id=key, label=label,
                           unit="", role="input", identity_metadata=True))
    return dict(contract, fields=fields)


def current_download_contract(contract, profiles=None, *, include_identity=True):
    """Keep existing column addresses and add the current Application input fields."""
    contract = _previous_download_contract(contract)
    if contract.get("contract_revision") != "extended-input.v1":
        return contract
    if profiles is None:
        if contract["sheet_id"] == "heat_treatment":
            from ...domain.devices.extended.furnace import PROFILES as profiles
        else:
            from ...domain.devices.extended.air_water import PROFILES as profiles
    selected = [profiles[key] for key in contract["profiles"] if key in profiles]
    if not selected:
        # Exporting an all-device blank must not open unrelated climate rule packs.
        from ...domain.devices.extended.climate import WORKBOOK_ADDITIONS
        for key in contract["profiles"]:
            if added := WORKBOOK_ADDITIONS.get(key):
                selected.append({"fields": added, "new_workbook_fields": tuple(field[0] for field in added)})
    retired = {key for profile in selected for key in profile.get("legacy_workbook_fields", ())}
    active = {key for profile in selected for key, *_ in profile["fields"]
              if key not in profile.get("legacy_workbook_fields", ())}
    fields = [dict(field, retired=True) if field.get("field_id") in retired - active else field
              for field in contract["fields"]]
    if contract["sheet_id"] == "submersible_pump":
        options = {key: [] for key in _CURRENT_PUMP_CHOICES}
        for profile in selected:
            for key, _, _, choices in profile["fields"]:
                if key in options:
                    options[key].extend(choice for choice in choices if choice not in options[key])
        fields = [dict(field, choices=tuple(options[field["field_id"]]), replace_validation=True)
                  if field["field_id"] in options and options[field["field_id"]] else field for field in fields]
    existing = {(field["field_id"], field["label"], field["unit"]) for field in fields}
    additions = {}
    for profile in selected:
        for key, label, unit, choices in profile["fields"]:
            identity = (key, label, unit)
            if key in profile.get("new_workbook_fields", ()) and identity not in existing:
                options = additions.setdefault(identity, [])
                options.extend(choice for choice in choices if choice not in options)
    for (key, label, unit), choices in additions.items():
        fields.append(dict(column=column_letter(len(fields) + 1), field_id=key, label=label, unit=unit,
                           role="input", new_input=True, choices=tuple(choices)))
    current = dict(contract, fields=fields)
    return _with_device_identity(current) if include_identity else current


def _old_guided_pump_contract(previous, current):
    base_fields = [dict(field, retired=True) if field["field_id"] in _OLD_RETIRED_PUMP_FIELDS else field
                   for field in previous["fields"]]
    added_suction = [field for field in current["fields"] if field["field_id"] == "small_pump_impeller_suction"]
    return dict(previous, fields=[*base_fields, *added_suction], old_guided_pump=True)


def resolve_extended_contract(grid, contract, identity, profiles=None):
    """Match every managed header in a known physical layout."""
    name = contract["sheet_name"]
    actual = grid[2] if len(grid) >= 3 else []

    def matches(expected):
        return actual[:len(expected)] == expected

    def matches_download(candidate, *, legacy):
        return matches([download_header(candidate, field, legacy=legacy) for field in candidate["fields"]])

    if identity["template_version"] == "V6.10":
        current = current_download_contract(contract, profiles, include_identity=False)
        download = _with_device_identity(current)
        identity_labels = {label for _, label in _DEVICE_IDENTITY_FIELDS}
        previous = _previous_download_contract(contract)
        new_keys = {"fan_peak_absolute_pa", "fan_peak_kappa", "fan_rotor_kw", "blower_head",
                    "blower_total_head", "blower_input_kw", "blower_mass_flow", "blower_actual_flow",
                    "fan_stagnation_kelvin", "fan_gas_constant", "blower_outlet_m3s", "blower_outlet_density"}
        earlier = dict(current, fields=[f for f in current["fields"] if f["field_id"] not in new_keys])
        layout = identity.get("download_layout_revision")
        old_guided_pump = (_old_guided_pump_contract(previous, current)
                           if contract["sheet_id"] == "submersible_pump" else None)
        if layout not in (None, "unmarked"):
            if layout in ("v6.10-guided.v1", "v6.10-guided.v2") and earlier != current:
                later_labels = {field["label"] for field in current["fields"][len(earlier["fields"]):]}
                if any(isinstance(value, str) and value.rsplit("（", 1)[0] in later_labels
                       for value in actual[len(earlier["fields"]):]):
                    raise OOXMLReadError(f"{name}新增列与声明的旧版模板布局不一致。")
                current = earlier
            if old_guided_pump is not None and layout == "v6.10-guided.v1":
                old_length = len(old_guided_pump["fields"])
                later_labels = {field["label"] for field in current["fields"][old_length:]}
                if any(isinstance(value, str) and value.rsplit("（", 1)[0] in later_labels
                       for value in actual[old_length:]):
                    raise OOXMLReadError(f"{name}新增列与声明的旧版模板布局不一致。")
                current = old_guided_pump
            basic_inputs = current != previous
            if layout in {"v6.10-guided.v4", "v6.10-guided.v5", _CURRENT_DOWNLOAD_LAYOUT}:
                current = download
            elif any(value in identity_labels
                     for value in actual[len(current["fields"]):] if isinstance(value, str)):
                raise OOXMLReadError(f"{name}设备身份列与声明的旧版模板布局不一致。")
            fields = current["fields"]
            if not matches_download(current, legacy=layout != _CURRENT_DOWNLOAD_LAYOUT):
                raise OOXMLReadError(f"{name}表头与声明的模板布局不一致。请下载新模板并复制填报数据。")
            return dict(current, basic_inputs=basic_inputs, fields=[
                dict(field, retired=True) if is_retained_field(current, field) else field for field in fields])
        basic_layouts = [download, current, earlier]
        if old_guided_pump is not None:
            basic_layouts.append(old_guided_pump)
        elif contract["sheet_id"] == "axial_fan":
            basic_layouts.append(dict(current, fields=[
                dict(field, retired=True) if field["field_id"] == "hub_ratio" else field
                for field in current["fields"]]))
        elif contract["sheet_id"] == "centrifugal_fan":
            basic_layouts.append(dict(current, fields=[
                field for field in earlier["fields"] if field["field_id"] != "fan_peak_input_power_kw"]))
        for candidate in basic_layouts:
            fields = candidate["fields"]
            if matches_download(candidate, legacy=True) or (
                candidate is download and matches_download(candidate, legacy=False)
            ):
                if candidate is not download and len(fields) < len(download["fields"]):
                    late_labels = {f["label"] for f in download["fields"][len(fields):]}
                    if any(isinstance(v, str) and (v in late_labels or v.rsplit("（", 1)[0] in late_labels)
                           for v in actual[len(fields):]):
                        raise OOXMLReadError(f"{name}新增基础参数列的单位或顺序与模板不一致")
                business_layout = current if candidate is download else candidate
                return dict(candidate, basic_inputs=business_layout != previous, fields=[
                    dict(field, retired=True) if is_retained_field(candidate, field) else field for field in fields])
        added_labels = {field["label"] for field in download["fields"]
                        if field.get("new_input") or field.get("identity_metadata")}
        if any(isinstance(value, str) and
               (value in added_labels or value.rsplit("（", 1)[0] in added_labels) for value in actual):
            raise OOXMLReadError(f"{name}基础参数列名、单位或顺序与模板不一致")
        for candidate in (previous, contract):
            fields = candidate["fields"]
            if matches_download(candidate, legacy=True):
                return dict(candidate, fields=[
                    dict(field, retired=True) if is_retained_field(candidate, field) else field for field in fields])
        if matches([header(field) + ("（保留）" if is_retained_chiller_field(contract, field) else "")
                    for field in contract["fields"]]):
            return contract
    if matches([header(field) for field in contract["fields"]]):
        return contract
    raise OOXMLReadError(f"{name}列名或单位与模板不一致")


def _excel_numeric_input(raw):
    """Recover Excel's 15-significant-digit input from a stored binary64 decimal."""
    try:
        value = Decimal(raw)
    except InvalidOperation:
        return raw
    if (not value.is_finite() or not -308 <= value.adjusted() <= 308
            or len(value.as_tuple().digits) <= 15 or value == value.to_integral_value()):
        return raw
    context = Context(prec=15, rounding=ROUND_HALF_EVEN)
    normalized = context.normalize(value)
    return raw if normalized == value else format(normalized, "f")


def read_extended(book, name, contract, profiles, identity):
    applicable = {k: p for k,p in profiles.items() if profile_sheet(k,p) == name}
    version = identity.get("template_version")
    legacy = version == "V6.8"
    if version in {"V6.8", "V6.9"}:
        from .template_resource import V68_TEMPLATE_ENTRY, V69_TEMPLATE_ENTRY
        frozen = V68_TEMPLATE_ENTRY if legacy else V69_TEMPLATE_ENTRY
        old_contract = next(sheet for sheet in frozen["sheets"] if sheet["sheet_name"] == name)
        expected_fields = old_contract["fields"]
    else:
        expected_fields = sheet_fields({
            profile_id: dict(profile, fields=tuple(
                field for field in profile["fields"]
                if field[0] not in (*profile.get("new_workbook_fields", ()), AXIAL_FLOW_AT_SPECIFIED_HEAD[0])))
            for profile_id, profile in applicable.items()})
    fields = contract["fields"]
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
    contract = resolve_extended_contract(grid, contract, identity, applicable)
    fields = contract["fields"]
    retained = [(i, f) for i, f in enumerate(fields)
                if is_retained_chiller_field(contract, f) or f.get("retired")]
    inputs = [(i, f) for i, f in enumerate(fields) if f["role"] == "input" and (i, f) not in retained]
    identity_fields = [(f["field_id"], f["label"], f["unit"]) for _, f in inputs if f.get("identity_metadata")]
    legacy_columns = {(f["field_id"], f["label"], f["unit"]): f["column"] for _, f in inputs
                      if legacy and (f["field_id"], f["label"], f["unit"]) in _LEGACY_PUMP_FIELDS}
    columns = {(f["field_id"], f["label"], f["unit"]): f["column"] for _, f in inputs}
    metadata = book.cell_metadata(name, columns={f["column"] for _,f in inputs})
    by_label = {profiles[k]["label"]: k for k in contract["profiles"]}
    rows = []
    for number, raw in enumerate(grid[3:],4):
        entries = {}
        errors = []
        numeric_ingress = []
        for i,f in inputs:
            address = f"{f['column']}{number}"
            value = raw[i] if i < len(raw) else ""
            cell = metadata.get(address)
            if cell and (cell.has_formula or cell.cell_type == "e" or cell.is_date or cell.is_percentage):
                errors.append(f"{address}（{header(f)}）请填写固定值，不使用公式、Excel 错误值、日期或百分比格式。")
            if cell and cell.cell_type in ("","n") and cell.raw_value and not cell.has_formula:
                value = cell.raw_value if f.get("identity_metadata") else _excel_numeric_input(cell.raw_value)
                if value != cell.raw_value:
                    numeric_ingress.append(dict(cell=address, raw=cell.raw_value, value=value))
            if value not in (None, ""):
                entries[(f["field_id"], f["label"], f["unit"])] = value
        if not entries and not errors:
            continue
        label = entries.get(("category_id","类别",""), "")
        key = by_label.get(label) if label or len(by_label) != 1 else next(iter(by_label.values()))
        values = {"category_id": key or label, "quantity": entries.get(("quantity","数量","台"),""),
                  "device_name": entries.get(("device_name","设备名称",""),"")}
        values.update({field[0]: entries[field] for field in identity_fields if field in entries})
        excluded_profile_fields = ()
        if key:
            profile = profiles[key]
            if contract.get("basic_inputs"):
                excluded_profile_fields = profile.get("legacy_workbook_fields", ())
                if key == "submersible_large" and contract.get("old_guided_pump"):
                    excluded_profile_fields = _OLD_LARGE_TABLE_FIELDS
            elif profile["standard"] == "GB 19761-2020":
                values["_legacy_fan_input"] = "yes"
            for k,l,u,_ in profile["fields"]:
                # An old rated-flow measurement does not establish head at the
                # prescribed flow. Keep the original in the source snapshot.
                if (k, l, u) in columns and k not in excluded_profile_fields:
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
        legacy_cells.extend(
            dict(cell=f"{columns[field]}{number}", label=field[1], unit=field[2], value=value)
            for field, value in entries.items() if field[0] in excluded_profile_fields
        )
        if legacy_cells:
            source_values["legacy_input_cells"] = legacy_cells
        if numeric_ingress:
            source_values["excel_numeric_ingress"] = numeric_ingress
        rows.append(BatchSourceRow(number, values, tuple(errors), source_values))
    labels = {}
    for _, field in inputs:
        labels.setdefault(field["field_id"], set()).add(field["label"])
    return BatchSourceWorkbook(
        str(book.path), tuple(rows), len(grid[3:]) - len(rows), identity,
        input_fields=tuple(f for _, f in inputs),
        field_labels={key: next(iter(names)) for key, names in labels.items() if len(names) == 1})
