from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from hashlib import file_digest
import importlib.resources as resources
import json
from pathlib import Path
import re
import shutil
import tempfile
from typing import Any
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from ...domain.devices.motor.input_contract import (
    BASIS_OPTIONS as MOTOR_BASIS_OPTIONS,
    MOTOR_CATEGORIES,
    scope_hint as motor_scope_hint,
    efficiency_basis_hint as motor_efficiency_basis_hint,
    legacy_visible_fields as motor_legacy_visible_fields,
    visible_fields as motor_visible_fields,
)
from ...application.ports.batch_workbook import CorruptBatchWorkbookError
from .ooxml_reader import OOXMLReadError, OOXMLWorkbook


LEGACY_SUMMARY_LABELS = (
    "本次批量处理说明", "模板版本", "处理时间", "已评价Sheet",
    "未评价Sheet", "统计口径", "未评价提示", "软件区域标识",
)
BATCH_SUMMARY_LABELS = (*LEGACY_SUMMARY_LABELS[:3], "已读取工作表", "未接通工作表",
                         "统计口径", "未产出结论工作表及提示", "软件区域标识")

MANIFEST_FILENAME = "TEMPLATE_MANIFEST.json"


def _read_manifest() -> dict[str, Any]:
    """Read the one packaged template release manifest."""

    filesystem_path = Path(__file__).resolve().parents[2] / "resources" / MANIFEST_FILENAME
    if filesystem_path.is_file():
        return json.loads(filesystem_path.read_text(encoding="utf-8"))
    try:
        packaged = resources.files("equipeffi").joinpath("resources", MANIFEST_FILENAME)
        return json.loads(packaged.read_text(encoding="utf-8"))
    except (FileNotFoundError, ModuleNotFoundError, OSError) as exc:
        raise RuntimeError(f"未能读取随包分发的模板清单：{MANIFEST_FILENAME}") from exc


TEMPLATE_MANIFEST = _read_manifest()
LEGACY_V6_TEMPLATE_VERSION = "V6-20261005"
V6_TEMPLATE_ENTRY: dict[str, Any] = next(
    entry for entry in TEMPLATE_MANIFEST["templates"]
    if entry.get("template_id") == TEMPLATE_MANIFEST["formal_windows_v1_template"]
    and entry.get("template_version") == LEGACY_V6_TEMPLATE_VERSION
    and entry.get("status") == "FORMAL"
)
V6_TEMPLATE_IDENTITY: dict[str, str] = {
    "template_id": V6_TEMPLATE_ENTRY["template_id"],
    "template_version": V6_TEMPLATE_ENTRY["template_version"],
    "template_kind": V6_TEMPLATE_ENTRY["template_kind"],
    "filename": V6_TEMPLATE_ENTRY["filename"],
    "source_filename": V6_TEMPLATE_ENTRY["source_filename"],
    "source_sha256": V6_TEMPLATE_ENTRY["source_sha256"],
    "asset_sha256": V6_TEMPLATE_ENTRY["asset_sha256"],
    "generated_by": TEMPLATE_MANIFEST["generated_by"],
    "authorized_modification": V6_TEMPLATE_ENTRY["authorized_modification"]["sheet"],
    "provenance": V6_TEMPLATE_ENTRY["source_provenance"],
    "template_contract_revision": V6_TEMPLATE_ENTRY["template_contract_revision"],
}
DEFAULT_V6_TEMPLATE = V6_TEMPLATE_IDENTITY["filename"]
REQUIRED_V6_SHEETS: tuple[str, ...] = tuple(
    sheet["sheet_name"] for sheet in V6_TEMPLATE_ENTRY["sheets"]
)

# V6.1 is an explicitly selected candidate template. Keep the legacy V6 default
# stable until the product integration and acceptance work is complete.
V61_TEMPLATE_ENTRY: dict[str, Any] = next(
    entry for entry in TEMPLATE_MANIFEST["templates"]
    if entry.get("template_id") == V6_TEMPLATE_IDENTITY["template_id"]
    and entry.get("template_version") == "V6.1"
)
V61_TEMPLATE_IDENTITY: dict[str, str] = {
    "template_id": str(V61_TEMPLATE_ENTRY["template_id"]),
    "template_version": str(V61_TEMPLATE_ENTRY["template_version"]),
    "template_kind": str(V61_TEMPLATE_ENTRY.get("template_kind", "")),
    "template_contract_revision": str(
        V61_TEMPLATE_ENTRY.get("template_contract_revision", "")),
    "filename": str(V61_TEMPLATE_ENTRY.get("filename", "")),
    "asset_sha256": str(V61_TEMPLATE_ENTRY.get("asset_sha256", "")),
    "source_filename": str(V61_TEMPLATE_ENTRY.get("source_filename", "")),
    "source_sha256": str(V61_TEMPLATE_ENTRY.get("source_sha256", "")),
    "source_provenance": str(V61_TEMPLATE_ENTRY.get("source_provenance", "")),
}
DEFAULT_V61_TEMPLATE = V61_TEMPLATE_IDENTITY["filename"]
REQUIRED_V61_SHEETS: tuple[str, ...] = tuple(
    sheet["sheet_name"] for sheet in V61_TEMPLATE_ENTRY["sheets"]
)
V62_TEMPLATE_ID = "equipeffi.device-efficiency.V6.2"
V62_TEMPLATE_ENTRY: dict[str, Any] = next(
    entry for entry in TEMPLATE_MANIFEST["templates"]
    if entry.get("template_version") == "V6.2"
)
if V62_TEMPLATE_ENTRY.get("template_id") != V62_TEMPLATE_ID:
    raise RuntimeError("V6.2模板身份必须使用独立template_id")
V62_TEMPLATE_IDENTITY: dict[str, str] = {
    "template_id": str(V62_TEMPLATE_ENTRY["template_id"]),
    "template_version": str(V62_TEMPLATE_ENTRY["template_version"]),
    "template_kind": str(V62_TEMPLATE_ENTRY.get("template_kind", "")),
    "template_contract_revision": str(
        V62_TEMPLATE_ENTRY.get("template_contract_revision", "")),
    "filename": str(V62_TEMPLATE_ENTRY.get("filename", "")),
    "asset_sha256": str(V62_TEMPLATE_ENTRY.get("asset_sha256", "")),
    "source_filename": str(V62_TEMPLATE_ENTRY.get("source_filename", "")),
    "source_sha256": str(V62_TEMPLATE_ENTRY.get("source_sha256", "")),
    "source_provenance": str(V62_TEMPLATE_ENTRY.get("source_provenance", "")),
}
DEFAULT_V62_TEMPLATE = V62_TEMPLATE_IDENTITY["filename"]
REQUIRED_V62_SHEETS: tuple[str, ...] = tuple(
    sheet["sheet_name"] for sheet in V62_TEMPLATE_ENTRY["sheets"]
)
MOTOR_SHEET_CONTRACT: dict[str, Any] = next(
    sheet for sheet in V62_TEMPLATE_ENTRY["sheets"]
    if sheet.get("sheet_id") == "motor")
V63_TEMPLATE_ID = "equipeffi.device-efficiency.V6.3"
V63_TEMPLATE_ENTRY: dict[str, Any] = next(
    entry for entry in TEMPLATE_MANIFEST["templates"]
    if entry.get("template_version") == "V6.3"
)
if V63_TEMPLATE_ENTRY.get("template_id") != V63_TEMPLATE_ID:
    raise RuntimeError("V6.3模板身份必须使用独立template_id")
V63_TEMPLATE_IDENTITY: dict[str, str] = {
    "template_id": str(V63_TEMPLATE_ENTRY["template_id"]),
    "template_version": str(V63_TEMPLATE_ENTRY["template_version"]),
    "template_kind": str(V63_TEMPLATE_ENTRY.get("template_kind", "")),
    "template_contract_revision": str(
        V63_TEMPLATE_ENTRY.get("template_contract_revision", "")),
    "filename": str(V63_TEMPLATE_ENTRY.get("filename", "")),
    "asset_sha256": str(V63_TEMPLATE_ENTRY.get("asset_sha256", "")),
    "source_filename": str(V63_TEMPLATE_ENTRY.get("source_filename", "")),
    "source_sha256": str(V63_TEMPLATE_ENTRY.get("source_sha256", "")),
    "source_provenance": str(V63_TEMPLATE_ENTRY.get("source_provenance", "")),
}
DEFAULT_V63_TEMPLATE = V63_TEMPLATE_IDENTITY["filename"]
REQUIRED_V63_SHEETS: tuple[str, ...] = tuple(
    sheet["sheet_name"] for sheet in V63_TEMPLATE_ENTRY["sheets"]
)
MOTOR_V63_SHEET_CONTRACT: dict[str, Any] = next(
    sheet for sheet in V63_TEMPLATE_ENTRY["sheets"]
    if sheet.get("sheet_id") == "motor")
V64_TEMPLATE_ENTRY = next(entry for entry in TEMPLATE_MANIFEST["templates"]
                          if entry.get("template_version") == "V6.4")
V64_TEMPLATE_IDENTITY = {key: str(V64_TEMPLATE_ENTRY.get(key, "")) for key in (
    "template_id", "template_version", "template_kind", "template_contract_revision",
    "filename", "asset_sha256", "source_filename", "source_sha256", "source_provenance")}
DEFAULT_V64_TEMPLATE = V64_TEMPLATE_IDENTITY["filename"]
MOTOR_V64_SHEET_CONTRACT = next(sheet for sheet in V64_TEMPLATE_ENTRY["sheets"]
                                if sheet.get("sheet_id") == "motor")
V65_TEMPLATE_ENTRY = next(entry for entry in TEMPLATE_MANIFEST["templates"]
                          if entry.get("template_version") == "V6.5")
V65_TEMPLATE_IDENTITY = {key: str(V65_TEMPLATE_ENTRY.get(key, "")) for key in V64_TEMPLATE_IDENTITY}
DEFAULT_V65_TEMPLATE = V65_TEMPLATE_IDENTITY["filename"]
V66_TEMPLATE_ENTRY = next(entry for entry in TEMPLATE_MANIFEST["templates"] if entry.get("template_version") == "V6.6")
V66_TEMPLATE_IDENTITY = {key: str(V66_TEMPLATE_ENTRY.get(key, "")) for key in V65_TEMPLATE_IDENTITY}
DEFAULT_V66_TEMPLATE = V66_TEMPLATE_IDENTITY["filename"]
COMPRESSOR_SHEET_CONTRACT = next(sheet for sheet in V66_TEMPLATE_ENTRY["sheets"] if sheet.get("sheet_id") == "compressor")
V67_TEMPLATE_ENTRY = next(entry for entry in TEMPLATE_MANIFEST["templates"] if entry.get("template_version") == "V6.7")
V67_TEMPLATE_IDENTITY = {key: str(V67_TEMPLATE_ENTRY.get(key, "")) for key in V66_TEMPLATE_IDENTITY}
DEFAULT_V67_TEMPLATE = V67_TEMPLATE_IDENTITY["filename"]
BOILER_SHEET_CONTRACT = next(sheet for sheet in V67_TEMPLATE_ENTRY["sheets"] if sheet.get("sheet_id") == "industrial_boiler")


MOTOR_V65_SHEET_CONTRACT = next(sheet for sheet in V65_TEMPLATE_ENTRY["sheets"] if sheet.get("sheet_id") == "motor")
MOTOR_POWER_FIELD = {"field_id": "rated_active_input_power_kw", "label": "同工况额定有功输入功率",
                     "unit": "kW", "column": "U", "role": "input", "new_input": True}
MOTOR_POWER_HEADER = f"{MOTOR_POWER_FIELD['label']}\n({MOTOR_POWER_FIELD['unit']})"


def has_motor_power_column(version, header):
    return version == "V6.10" and len(header) > 20 and header[20] == MOTOR_POWER_HEADER
PUMP_SHEET_CONTRACT: dict[str, Any] = next(
    sheet for sheet in V6_TEMPLATE_ENTRY["sheets"]
    if sheet.get("sheet_id") == "centrifugal_pump"
)
PUMP_SHEET = PUMP_SHEET_CONTRACT["sheet_name"]
CONFIG_SHEET = next(
    sheet["sheet_name"] for sheet in V6_TEMPLATE_ENTRY["sheets"]
    if sheet.get("sheet_id") == "configuration"
)
CONFIGURATION_CONTRACT: dict[str, Any] = V6_TEMPLATE_ENTRY["configuration_contract"]
CONFIG_TABLE = CONFIGURATION_CONTRACT["field_dictionary_table"]
TRANSFORMER_SHEET_CONTRACT: dict[str, Any] = next(
    sheet for sheet in V61_TEMPLATE_ENTRY["sheets"]
    if sheet.get("sheet_id") == "transformer")


def input_field_columns(contract: dict[str, Any] | None = None) -> tuple[tuple[str, str], ...]:
    selected = contract or PUMP_SHEET_CONTRACT
    return tuple((field["column"], field["field_id"])
                 for field in selected["fields"]
                 if field.get("role") == "input" and field.get("field_id"))


def _validation_span(reference: str) -> tuple[str, int] | None:
    """Resolve an OOXML validation's contiguous coverage from row four.

    Office clients can split a single sqref at edited cells and serialize its
    areas out of order. Overlapping or adjacent areas keep the same rule.
    """
    column = None
    intervals = []
    for area in reference.split():
        match = re.fullmatch(r"\$?([A-Z]+)\$?([1-9][0-9]{0,6})(?::\$?([A-Z]+)\$?([1-9][0-9]{0,6}))?", area)
        if not match:
            return None
        left, first, right, last = match.groups()
        start, end = int(first), int(last or first)
        if (column and left != column) or (right and right != left) or not 4 <= start <= end <= 1048576:
            return None
        column = left
        intervals.append((start, end))
    last_row = 3
    for start, end in sorted(intervals):
        if start > last_row + 1:
            return None
        last_row = max(last_row, end)
    return (column, last_row) if column else None


def _column_index(letter: str) -> int:
    value = 0
    for char in letter.upper():
        value = value * 26 + ord(char) - ord("A") + 1
    return value - 1


def _validation_operator(node: ElementTree.Element) -> str:
    """SpreadsheetML omits the default between operator on native Excel save."""
    default = "between" if node.get("type") in {"whole", "decimal", "date", "time", "textLength"} else ""
    return node.get("operator", default)


def _cell_position(reference: str) -> tuple[int, int] | None:
    match = re.fullmatch(r"\$?([A-Z]{1,3})\$?([1-9]\d*)",
                         str(reference).strip().upper())
    if match is None:
        return None
    return _column_index(match.group(1)), int(match.group(2))


def sheet_data_layout_issues(
        merged_ranges: tuple[str, ...] | list[str],
        contract: dict[str, Any]) -> tuple[str, ...]:
    """Reject data-area merges that obscure a connected sheet's I/O cells.

    The data area is intentionally unbounded: Table size is not a Reader capacity
    limit, and a missing Table alone does not make an otherwise compatible sheet
    invalid.
    """

    selected = contract
    sheet_name = str(selected.get("sheet_name") or "工作表")
    first_data_row = int(selected["header_row"]) + 1
    fields = [field for field in selected["fields"]
              if field.get("role") in {"input", "result"}]
    affected_columns = {
        _column_index(str(field["column"])): str(field["column"])
        for field in fields
    }
    issues: list[str] = []
    for reference in merged_ranges:
        parts = str(reference).split(":")
        if len(parts) != 2:
            issues.append(f"{sheet_name}数据区合并范围格式无效：{reference!r}")
            continue
        start = _cell_position(parts[0])
        end = _cell_position(parts[1])
        if start is None or end is None:
            issues.append(f"{sheet_name}数据区合并范围格式无效：{reference!r}")
            continue
        min_column, max_column = sorted((start[0], end[0]))
        max_row = max(start[1], end[1])
        if max_row < first_data_row:
            continue
        covered_columns = [
            column for index, column in sorted(affected_columns.items())
            if min_column <= index <= max_column
        ]
        if covered_columns:
            issues.append(
                f"{sheet_name}数据区合并范围 {reference} 覆盖输入/结果列 "
                f"{'、'.join(covered_columns)}（第 {first_data_row} 行起不允许合并）")
    return tuple(issues)


def pump_data_layout_issues(
        merged_ranges: tuple[str, ...] | list[str],
        contract: dict[str, Any] | None = None) -> tuple[str, ...]:
    """Compatibility entry point for the established pump reader and checks."""

    return sheet_data_layout_issues(merged_ranges, contract or PUMP_SHEET_CONTRACT)


def _header_parts(value: Any) -> tuple[str, str, tuple[str, ...]]:
    text = str(value or "").replace("\r", "").strip()
    parts = tuple(part.strip() for part in text.split("\n"))
    label = parts[0] if parts else ""
    unit = parts[1] if len(parts) > 1 else ""
    if (len(unit) >= 2 and unit[0] == "(" and unit[-1] == ")"
            and unit[1:-1].strip()):
        unit = unit[1:-1].strip()
    return label, unit, parts[2:]


def pump_header_issues(header: list[Any], contract: dict[str, Any] | None = None) -> tuple[str, ...]:
    """Compare exact pump header labels and units with the selected sheet contract."""

    selected = contract or PUMP_SHEET_CONTRACT
    issues: list[str] = []
    for field in selected["fields"]:
        column = field["column"]
        index = _column_index(column)
        value = header[index] if index < len(header) else ""
        label, unit, extra = _header_parts(value)
        expected_label = str(field.get("label") or "")
        expected_unit = str(field.get("unit") or "")
        if label != expected_label or unit != expected_unit or extra:
            actual = label + (f" ({unit})" if unit else "")
            expected = expected_label + (f" ({expected_unit})" if expected_unit else "")
            issues.append(f"{column} 列期望「{expected}」，实际为「{actual}」")
    return tuple(issues)
class TemplateResourceError(ValueError):
    """模板资源不存在、损坏或结构不符合模板契约。"""


class CorruptTemplateWorkbookError(TemplateResourceError, CorruptBatchWorkbookError):
    """The outer workbook package or workbook XML is unreadable."""


@dataclass(frozen=True)
class TemplateValidationResult:
    path: str
    sha256: str
    sheet_names: tuple[str, ...]
    missing_sheets: tuple[str, ...]
    is_valid: bool
    message: str
    identity: dict[str, str] | None = None
    sheet_contracts: dict[str, str] | None = None
    identity_source: str = ""
    pump_sheet_contract: dict[str, Any] | None = None
    issues: tuple[str, ...] = ()


def _version_mismatch(base: TemplateValidationResult,
                      expected_version: str) -> TemplateValidationResult:
    actual = (base.identity or {}).get("template_version", "")
    issue = (f"模板版本不匹配：资源要求{expected_version}，实际为{actual or '未知'}")
    issues = tuple(base.issues) + (issue,)
    return TemplateValidationResult(
        path=base.path, sha256=base.sha256, sheet_names=base.sheet_names,
        missing_sheets=base.missing_sheets, is_valid=False,
        message=f"模板不兼容：{issue}", identity=base.identity,
        sheet_contracts=base.sheet_contracts,
        identity_source=base.identity_source,
        pump_sheet_contract=base.pump_sheet_contract,
        issues=issues)


def _workbook_sheet_names(path: Path) -> tuple[str, ...]:
    try:
        with ZipFile(path) as archive:
            xml = archive.read("xl/workbook.xml")
    except (BadZipFile, KeyError) as exc:
        raise CorruptTemplateWorkbookError(f"无法读取Excel工作簿结构：{exc}") from exc
    except OSError as exc:
        raise TemplateResourceError(f"无法访问Excel工作簿：{exc}") from exc
    try:
        root = ElementTree.fromstring(xml)
    except ElementTree.ParseError as exc:
        raise CorruptTemplateWorkbookError(f"Excel工作簿结构XML无效：{exc}") from exc
    namespace = {"main": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    return tuple(str(node.attrib.get("name", "")) for node in root.findall("main:sheets/main:sheet", namespace) if node.attrib.get("name"))


def _workbook_defined_names(path: Path) -> dict[str, tuple[str, ...]]:
    try:
        with ZipFile(path) as archive:
            xml = archive.read("xl/workbook.xml")
        root = ElementTree.fromstring(xml)
    except (BadZipFile, KeyError, OSError, ElementTree.ParseError) as exc:
        raise TemplateResourceError(f"无法读取Excel模板身份标记：{exc}") from exc
    namespace = {"main": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    values: dict[str, list[str]] = {}
    for node in root.findall("main:definedNames/main:definedName", namespace):
        name = str(node.attrib.get("name", ""))
        # Identity markers are workbook-scoped. Local names must not shadow them.
        if name and "localSheetId" not in node.attrib:
            values.setdefault(name, []).append(node.text or "")
    return {name: tuple(items) for name, items in values.items()}


def _matches_config_range(names: dict[str, tuple[str, ...]], name: str, address: str) -> bool:
    """Accept either spelling of a single absolute reference to 配置."""
    return names.get(name) in (("'配置'!" + address,), ("配置!" + address,))


def _defined_name_expressions(path: Path) -> dict[str, tuple[str, ...]]:
    """Return raw workbook-scoped name expressions for contract checks."""
    try:
        with ZipFile(path) as archive:
            root = ElementTree.fromstring(archive.read("xl/workbook.xml"))
    except (BadZipFile, KeyError, OSError, ElementTree.ParseError) as exc:
        raise TemplateResourceError(f"无法读取Excel命名范围：{exc}") from exc
    values: dict[str, list[str]] = {}
    namespace = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    for node in root.findall(f"{{{namespace}}}definedNames/{{{namespace}}}definedName"):
        name = str(node.attrib.get("name", ""))
        if name and "localSheetId" not in node.attrib:
            values.setdefault(name, []).append(node.text or "")
    return {name: tuple(items) for name, items in values.items()}


def _motor_config_issues(path: Path, contract_entry: dict[str, Any]) -> list[str]:
    """Mechanically compare V6.2's dedicated config area to Domain input contract."""
    configuration = contract_entry.get("configuration_contract", {})
    category_cfg = configuration.get("motor_category_enum", {})
    basis_cfg = configuration.get("motor_efficiency_basis_enum", {})
    excel_validation_cfg = configuration.get("motor_excel_validations", {})
    try:
        with OOXMLWorkbook(path) as workbook:
            rows = workbook.rows(str(next(
                sheet["sheet_name"] for sheet in contract_entry["sheets"]
                if sheet.get("sheet_id") == "configuration")))
        names = _defined_name_expressions(path)
    except (OOXMLReadError, TemplateResourceError, KeyError, StopIteration) as exc:
        return [f"无法核对电动机配置契约：{exc}"]

    issues: list[str] = []

    def col_index(column: str) -> int:
        return _column_index(str(column))

    def cell(column: str, row_number: int) -> Any:
        row_index = row_number - 1
        col = col_index(column)
        return rows[row_index][col] if row_index < len(rows) and col < len(rows[row_index]) else ""

    categories = tuple(MOTOR_CATEGORIES)
    motor_contract = next((sheet for sheet in contract_entry.get("sheets", ())
                           if sheet.get("sheet_id") == "motor"), {})
    field_validations = {
        str(field.get("field_id")): field.get("excel_validation")
        for field in motor_contract.get("fields", ())
        if field.get("field_id") and field.get("excel_validation")
    }
    if excel_validation_cfg != field_validations:
        issues.append("Manifest电动机字段校验与电机专属模板配置不一致")

    first_row = int(category_cfg.get("first_row", 2))
    label_col = str(category_cfg.get("column", "EW"))
    id_col = str(category_cfg.get("category_ids_column", "EX"))
    for offset, category in enumerate(categories):
        row_number = first_row + offset
        if cell(label_col, row_number) != category.label:
            issues.append(f"配置!{label_col}{row_number}类别名称与Domain契约不一致")
        if cell(id_col, row_number) != category.category_id:
            issues.append(f"配置!{id_col}{row_number}类别ID与Domain契约不一致")
    for column in (label_col, id_col):
        if any(cell(column, row_number) not in (None, "")
               for row_number in range(first_row + len(categories), len(rows) + 1)):
            issues.append(f"配置!{column}含有Domain之外的电动机类别选项")

    basis_first_row = int(basis_cfg.get("first_row", 2))
    basis_col = str(basis_cfg.get("column", "FG"))
    expected_basis = tuple(label for _code, label in MOTOR_BASIS_OPTIONS)
    actual_basis = tuple(
        value for row_number in range(basis_first_row, len(rows) + 1)
        if (value := cell(basis_col, row_number)) not in (None, ""))
    if actual_basis != expected_basis:
        issues.append(f"配置!{basis_col}效率口径选项与Domain契约不一致")

    expected_names: dict[str, str] = {
        str(category_cfg.get("defined_name", "")):
        f"'配置'!${label_col}${first_row}:${label_col}${first_row + len(categories) - 1}",
        str(category_cfg.get("category_ids_defined_name", "")):
        f"'配置'!${id_col}${first_row}:${id_col}${first_row + len(categories) - 1}",
        str(basis_cfg.get("defined_name", "")):
        f"'配置'!${basis_col}${basis_first_row}:${basis_col}${basis_first_row + len(expected_basis) - 1}",
    }
    for name, expected in expected_names.items():
        expressions = names.get(name, ())
        if len(expressions) != 1 or expressions[0].replace("$", "") != expected.replace("$", ""):
            issues.append(f"电动机专属命名范围 {name} 与配置契约不一致")
    unexpected_motor_names = sorted(
        name for name in names
        if name.startswith("EV_MOTOR_V62_") and name not in expected_names)
    if unexpected_motor_names:
        issues.append("存在Manifest未登记的电动机V6.2命名范围："
                      + "、".join(unexpected_motor_names))
    legacy_motor_names = {
        "EV_MOTOR_CATEGORY", "EV_POLES_LV", "EV_POLES_HV", "EV_POLES_PMSM",
        "EV_MOTOR_VOLTAGE", "EV_COOLING_MOTOR_HV", "EV_COOLING_PMSM",
    }
    retained_legacy = sorted(legacy_motor_names.intersection(names))
    if retained_legacy:
        issues.append("旧电动机定义名仍留在V6.2模板：" + "、".join(retained_legacy))
    return issues


def _motor_manifest_contract_issues(
        contract: dict[str, Any], *,
        fields_for_category=motor_legacy_visible_fields) -> list[str]:
    """Check one motor template revision against its matching Domain projection."""
    issues: list[str] = []
    categories = tuple(MOTOR_CATEGORIES)
    expected_ids = [item.category_id for item in categories]
    expected_categories = [
        {"category_id": item.category_id, "label": item.label,
         "table_no": item.table_no}
        for item in categories
    ]
    if contract.get("category_ids") != expected_ids:
        issues.append("Manifest电动机category_ids与Domain类别契约不一致")
    if contract.get("categories") != expected_categories:
        issues.append("Manifest电动机categories与Domain类别契约不一致")

    fields = {
        str(field.get("field_id")): field for field in contract.get("fields", ())
        if field.get("field_id")
    }
    domain_fields: dict[str, Any] = {}
    for category_id in expected_ids:
        for field in fields_for_category(category_id):
            domain_fields.setdefault(field.field_id, field)
    for field_id, descriptor in domain_fields.items():
        manifest_field = fields.get(field_id)
        if manifest_field is None:
            issues.append(f"Manifest缺少电动机Domain输入字段：{field_id}")
            continue
        if field_id != "user_note":
            if manifest_field.get("label") != descriptor.label:
                issues.append(f"电动机字段{field_id}标签与Domain契约不一致")
            if manifest_field.get("unit") != descriptor.unit:
                issues.append(f"电动机字段{field_id}单位与Domain契约不一致")
        required_categories = [
            category_id for category_id in expected_ids
            if any(item.field_id == field_id and item.required
                   for item in fields_for_category(category_id))
        ]
        if manifest_field.get("required_for_categories") != required_categories:
            issues.append(f"电动机字段{field_id}条件必填与Domain契约不一致")
    if fields.get("poles", {}).get("defined_name_prefix"):
        issues.append("Manifest电动机极数仍声明受控下拉列表")
    return issues


def _transformer_sheet_issues(candidate: Path,
                              contract: dict[str, Any]) -> list[str]:
    issues: list[str] = []
    try:
        with OOXMLWorkbook(candidate) as workbook:
            grid = workbook.rows(str(contract["sheet_name"]))
            merged_ranges = workbook.merged_ranges(str(contract["sheet_name"]))
        issues.extend(sheet_data_layout_issues(merged_ranges, contract))
        header_index = int(contract["header_row"]) - 1
        if header_index < 0 or header_index >= len(grid):
            issues.append("「变压器」Sheet缺少正式表头行")
        else:
            header = grid[header_index]
            for field in contract["fields"]:
                column = str(field["column"])
                index = _column_index(column)
                value = header[index] if index < len(header) else ""
                label, unit, extra = _header_parts(value)
                expected_label = str(field.get("label") or "")
                expected_unit = str(field.get("unit") or "")
                if label != expected_label or unit != expected_unit or extra:
                    expected = expected_label + (f" ({expected_unit})" if expected_unit else "")
                    actual = label + (f" ({unit})" if unit else "")
                    issues.append(f"变压器 {column} 列期望「{expected}」，实际为「{actual}」")
    except (OOXMLReadError, KeyError, TypeError, ValueError) as exc:
        issues.append(f"无法验证变压器 Sheet 契约：{exc}")
    return issues


def _string_name_value(expression: str) -> str | None:
    text = expression.strip()
    if text.startswith("="):
        text = text[1:].strip()
    if len(text) < 2 or text[0] != '"' or text[-1] != '"':
        return None
    return text[1:-1].replace('""', '"')


def _entry_identity(entry: dict[str, Any]) -> dict[str, str]:
    identity = {
        "template_id": str(entry["template_id"]),
        "template_version": str(entry["template_version"]),
        "template_kind": str(entry.get("template_kind", "")),
        "template_contract_revision": str(entry.get("template_contract_revision", "")),
        "filename": str(entry.get("filename", "")),
        "asset_sha256": str(entry.get("asset_sha256") or ""),
    }
    if entry.get("download_layout_revision"):
        identity["download_layout_revision"] = entry.get("declared_download_layout_revision", "unmarked")
    return identity


def identity_defined_names(entry: dict[str, Any]) -> dict[str, str]:
    """Workbook-scoped name/value pairs generated from one manifest entry."""

    markers = TEMPLATE_MANIFEST["identity_markers"]
    values = {
        markers["template_id"]: str(entry["template_id"]),
        markers["template_version"]: str(entry["template_version"]),
        markers["template_contract_revision"]: str(entry["template_contract_revision"]),
    }
    for sheet in entry.get("sheets", ()):
        values[f"{markers['sheet_contract_prefix']}{sheet['sheet_id']}"] = str(
            sheet.get("contract_revision") or "")
    return values


def _resolve_v6_identity(path: Path) -> tuple[dict[str, Any] | None, str, tuple[str, ...]]:
    """Resolve an explicit identity, or permit only the registered legacy structure."""

    try:
        names = _workbook_defined_names(path)
    except TemplateResourceError as exc:
        return None, "", (str(exc),)
    return _resolve_v6_identity_from_names(names)


def _resolve_v6_identity_from_names(
        names: dict[str, tuple[str, ...]]) -> tuple[dict[str, Any] | None, str, tuple[str, ...]]:
    markers = TEMPLATE_MANIFEST["identity_markers"]
    marker_names = {
        markers["template_id"],
        markers["template_version"],
        markers["template_contract_revision"],
    }
    prefixed_markers = [name for name in names
                        if name.startswith(markers["sheet_contract_prefix"])]
    present = marker_names.intersection(names)
    layout_marker = markers["download_layout_revision"]
    has_any_marker = bool(present or prefixed_markers or layout_marker in names)
    if not has_any_marker:
        legacy_entries = [entry for entry in TEMPLATE_MANIFEST["templates"]
                          if entry.get("legacy_import_compatibility") is True
                          and entry.get("input_compatibility") == "ACCEPTED"]
        if len(legacy_entries) == 1:
            return legacy_entries[0], "legacy-structure", ()
        if len(legacy_entries) > 1:
            return None, "legacy-structure", (
                "存在多个允许的无标记 legacy 版本，必须先按其完整结构唯一识别",)
        return None, "", ("工作簿没有版本标记，且此模板版本不允许 legacy 结构识别",)

    issues: list[str] = []
    if present != marker_names:
        missing = sorted(marker_names - present)
        issues.append("模板身份标记不完整，缺少：" + "、".join(missing))
    values: dict[str, str] = {}
    for name in marker_names:
        items = names.get(name, ())
        if len(items) != 1:
            if len(items) > 1:
                issues.append(f"模板身份标记重复：{name}")
            continue
        parsed = _string_name_value(items[0])
        if parsed is None:
            issues.append(f"模板身份标记格式无效：{name}")
        else:
            values[name] = parsed

    if issues:
        return None, "declared", tuple(issues)
    template_id = values[markers["template_id"]]
    template_version = values[markers["template_version"]]
    revision = values[markers["template_contract_revision"]]
    entry = next((item for item in TEMPLATE_MANIFEST["templates"]
                  if item.get("template_id") == template_id
                  and item.get("template_version") == template_version
                  and item.get("input_compatibility") == "ACCEPTED"), None)
    if entry is None:
        return None, "declared", (
            f"不支持的模板身份：{template_id} / {template_version}",)
    if revision != str(entry.get("template_contract_revision") or ""):
        issues.append(
            f"模板契约修订不匹配：声明 {revision}，清单期望 "
            f"{entry.get('template_contract_revision', '')}")
    if layout_marker in names:
        declarations = names[layout_marker]
        layout = _string_name_value(declarations[0]) if len(declarations) == 1 else None
        if layout is None:
            issues.append("模板布局修订标记重复或格式无效。")
        elif layout not in (entry.get("download_layout_revision"), *entry.get("previous_download_layout_revisions", ())):
            issues.append(f"当前软件不支持模板布局修订 {layout}。请更新软件，或下载本软件的模板并复制填报数据。")
        else:
            entry = dict(entry, declared_download_layout_revision=layout)

    expected_sheets = {sheet["sheet_id"]: str(sheet.get("contract_revision") or "")
                       for sheet in entry.get("sheets", ())}
    for sheet_id, expected_revision in expected_sheets.items():
        name = f"{markers['sheet_contract_prefix']}{sheet_id}"
        items = names.get(name, ())
        if len(items) != 1:
            issues.append(f"Sheet 契约标记缺失或重复：{sheet_id}")
            continue
        actual_revision = _string_name_value(items[0])
        if actual_revision != expected_revision:
            if (sheet_id == "motor" and actual_revision == "motor-input.v1"
                    and expected_revision == "motor-input.v2"):
                issues.append(
                    "电动机候选模板已更新，请重新输出空白模板并复制输入数据；旧文件不会被修改。")
            issues.append(
                f"Sheet 契约修订不匹配：{sheet_id} 声明 {actual_revision!r}，"
                f"清单期望 {expected_revision!r}")
    unexpected_sheet_markers = sorted(
        name[len(markers["sheet_contract_prefix"]):]
        for name in prefixed_markers
        if name[len(markers["sheet_contract_prefix"]):] not in expected_sheets)
    if unexpected_sheet_markers:
        issues.append("存在未登记的 Sheet 契约标记：" + "、".join(unexpected_sheet_markers))
    return entry, "declared", tuple(issues)


class V6TemplateResource:
    """正式 V6 统一模板资源（Windows V1 的正式用户模板）。"""

    def __init__(self, resource_dir: Path | None = None,
                 *, template_name: str = DEFAULT_V6_TEMPLATE):
        self._temporary_resource_dir: tempfile.TemporaryDirectory[str] | None = None
        if resource_dir is not None:
            self.resource_dir = Path(resource_dir)
            self.template_path = self.resource_dir / template_name
            return

        filesystem_dir = Path(__file__).resolve().parents[2] / "resources" / "templates"
        filesystem_path = filesystem_dir / template_name
        if filesystem_path.is_file():
            self.resource_dir = filesystem_dir
            self.template_path = filesystem_path
            return

        try:
            bundled = resources.files("equipeffi").joinpath(
                "resources", "templates", template_name)
            if bundled.is_file():
                self._temporary_resource_dir = tempfile.TemporaryDirectory(
                    prefix="equipeffi-template-")
                self.resource_dir = Path(self._temporary_resource_dir.name)
                self.template_path = self.resource_dir / template_name
                self.template_path.write_bytes(bundled.read_bytes())
                return
        except (FileNotFoundError, ModuleNotFoundError, OSError):
            pass
        self.resource_dir = filesystem_dir
        self.template_path = filesystem_path

    def fingerprint(self) -> str:
        if not self.template_path.is_file():
            raise TemplateResourceError(f"内置V6模板不存在：{self.template_path}")
        with self.template_path.open("rb") as source:
            return file_digest(source, "sha256").hexdigest()

    @property
    def identity(self) -> dict[str, str]:
        return dict(V6_TEMPLATE_IDENTITY)

    def validate(self, path: Path | None = None, *,
                 check_pump_sheet: bool = True) -> TemplateValidationResult:
        candidate = path or self.template_path
        sheet_names = _workbook_sheet_names(candidate)
        entry, identity_source, identity_issues = _resolve_v6_identity(candidate)
        contract_entry = entry or V6_TEMPLATE_ENTRY
        expected_sheets = tuple(
            sheet["sheet_name"] for sheet in contract_entry.get("sheets", ())
        ) or REQUIRED_V6_SHEETS
        missing = tuple(sheet for sheet in expected_sheets if sheet not in sheet_names)
        issues = list(identity_issues)
        from .batch_summary_sheet import SUMMARY_MARKER, SUMMARY_TITLE
        signed_output = sheet_names == (SUMMARY_TITLE, *expected_sheets) and (
            _workbook_defined_names(candidate).get(SUMMARY_MARKER)
            in ((f"'{SUMMARY_TITLE}'!$A$1",), (f"{SUMMARY_TITLE}!$A$1",)))
        if sheet_names != expected_sheets and not signed_output:
            issues.append(
                "Sheet 集合或顺序与模板契约不符："
                f"实际 {sheet_names!r}，期望 {expected_sheets!r}")

        pump_contract = next((sheet for sheet in contract_entry.get("sheets", ())
                              if sheet.get("sheet_id") == "centrifugal_pump"), None)
        if pump_contract is None:
            issues.append("模板清单没有离心泵 Sheet 契约")
        elif check_pump_sheet and pump_contract["sheet_name"] in sheet_names:
            try:
                with OOXMLWorkbook(candidate) as workbook:
                    grid = workbook.rows(pump_contract["sheet_name"])
                    merged_ranges = workbook.merged_ranges(
                        pump_contract["sheet_name"])
                issues.extend(pump_data_layout_issues(
                    merged_ranges, pump_contract))
                header_index = int(pump_contract["header_row"]) - 1
                if header_index < 0 or header_index >= len(grid):
                    issues.append(f"离心泵表头行无效：{pump_contract['header_row']}")
                else:
                    issues.extend(pump_header_issues(grid[header_index], pump_contract))
            except (OOXMLReadError, KeyError, TypeError, ValueError) as exc:
                issues.append(f"无法验证离心泵 Sheet 契约：{exc}")

        with candidate.open("rb") as source:
            digest = file_digest(source, "sha256").hexdigest()
        valid = entry is not None and not missing and not issues
        if valid:
            message = "V6模板结构检查通过"
        else:
            details = list(issues)
            if missing:
                details.append("缺少工作表：" + "、".join(missing))
            message = "V6模板不兼容：" + "；".join(details or ["未知模板版本"])
        identity = _entry_identity(entry) if entry is not None else {}
        sheet_contracts = ({
            str(sheet["sheet_id"]): str(sheet.get("contract_revision") or "")
            for sheet in contract_entry.get("sheets", ())
        } if entry is not None else {})
        return TemplateValidationResult(
            str(candidate), digest, sheet_names, missing, valid, message,
            identity=identity, sheet_contracts=sheet_contracts,
            identity_source=identity_source, pump_sheet_contract=pump_contract,
            issues=tuple(issues))

    def download_to(self, destination: Path, *, overwrite: bool = False) -> Path:
        from .pump_result_writer import publish_result_workbook

        destination = Path(destination)
        source = self.template_path.resolve()
        target = destination.resolve()
        if destination.suffix.lower() != ".xlsx" or target.suffix.lower() != ".xlsx":
            raise TemplateResourceError("模板须保存为 .xlsx 工作簿，请选择 .xlsx 文件名。")
        resource_roots = ((Path(__file__).resolve().parents[2] / "resources").resolve(), self.resource_dir.resolve())
        if any(target.is_relative_to(root) for root in resource_roots):
            raise TemplateResourceError("请选择其他保存位置，模板下载不能写入软件资源目录。")
        if not source.is_file():
            raise TemplateResourceError(f"内置V6模板不存在：{source}")
        target.parent.mkdir(parents=True, exist_ok=True)
        existing = self._download_target_stat(target)
        if existing is not None and not overwrite:
            raise FileExistsError(f"工作簿已存在：{target}")
        with tempfile.TemporaryDirectory(prefix=".equipeffi-template-", dir=target.parent) as directory:
            temporary = Path(directory) / target.name
            self._write_download(source, temporary)
            if existing is not None and self._download_target_stat(target) != existing:
                raise TemplateResourceError("目标工作簿已变化，请重新选择保存位置。")
            publish_result_workbook(temporary, target, overwrite=existing is not None)
        return target

    @staticmethod
    def _download_target_stat(target: Path) -> tuple[int, ...] | None:
        try:
            info = target.stat()
        except FileNotFoundError:
            return None
        try:
            valid_workbook = target.is_file() and info.st_nlink == 1 and bool(_workbook_sheet_names(target))
        except TemplateResourceError:
            valid_workbook = False
        if not valid_workbook:
            raise TemplateResourceError("该位置已有其他文件，请选择新的 .xlsx 文件名。")
        return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)

    def _write_download(self, source: Path, target: Path) -> None:
        shutil.copy2(source, target)


class V61TransformerTemplateResource(V6TemplateResource):
    """显式提供 V6.1 候选模板；不改变 V6 资源的默认选择。"""

    def __init__(self, resource_dir: Path | None = None,
                 *, template_name: str = DEFAULT_V61_TEMPLATE):
        super().__init__(resource_dir, template_name=template_name)

    @property
    def identity(self) -> dict[str, str]:
        return dict(V61_TEMPLATE_IDENTITY)

    def validate(self, path: Path | None = None, *,
                 check_pump_sheet: bool = True) -> TemplateValidationResult:
        base = super().validate(path, check_pump_sheet=check_pump_sheet)
        # A caller may use this resource to validate an older source workbook.
        # Its transformer Sheet remains explicitly unprocessed.
        if not base.is_valid:
            return base
        if base.identity.get("template_version") != "V6.1":
            return _version_mismatch(base, "V6.1")

        contract = TRANSFORMER_SHEET_CONTRACT
        candidate = Path(path) if path is not None else self.template_path
        issues = list(base.issues)
        try:
            with OOXMLWorkbook(candidate) as workbook:
                grid = workbook.rows(str(contract["sheet_name"]))
                merged_ranges = workbook.merged_ranges(str(contract["sheet_name"]))
            issues.extend(sheet_data_layout_issues(merged_ranges, contract))
            header_row = int(contract["header_row"]) - 1
            if header_row < 0 or header_row >= len(grid):
                issues.append("「变压器」Sheet 缺少正式表头行")
            else:
                header = grid[header_row]
                for field in contract["fields"]:
                    column = str(field["column"])
                    index = _column_index(column)
                    value = header[index] if index < len(header) else ""
                    label, unit, extra = _header_parts(value)
                    expected_label = str(field.get("label") or "")
                    expected_unit = str(field.get("unit") or "")
                    if (label != expected_label or unit != expected_unit or extra):
                        expected = expected_label + (
                            f" ({expected_unit})" if expected_unit else "")
                        actual = label + (f" ({unit})" if unit else "")
                        issues.append(
                            f"变压器 {column} 列期望「{expected}」，实际为「{actual}」")
        except (OOXMLReadError, KeyError, TypeError, ValueError) as exc:
            issues.append(f"无法验证变压器 Sheet 契约：{exc}")

        is_valid = not issues and not base.missing_sheets
        message = ("V6.1模板结构检查通过" if is_valid else
                   "V6.1模板不兼容：" + "；".join(issues or ["模板结构无效"]))
        return TemplateValidationResult(
            path=base.path, sha256=base.sha256, sheet_names=base.sheet_names,
            missing_sheets=base.missing_sheets, is_valid=is_valid,
            message=message, identity=base.identity,
            sheet_contracts=base.sheet_contracts,
            identity_source=base.identity_source,
            pump_sheet_contract=base.pump_sheet_contract,
            issues=tuple(issues))


class V62MotorTemplateResource(V6TemplateResource):
    """Candidate V6.2 template with a mechanically verified motor contract."""

    def __init__(self, resource_dir: Path | None = None,
                 *, template_name: str = DEFAULT_V62_TEMPLATE):
        super().__init__(resource_dir, template_name=template_name)

    @property
    def identity(self) -> dict[str, str]:
        return dict(V62_TEMPLATE_IDENTITY)

    def validate(self, path: Path | None = None, *,
                 check_pump_sheet: bool = True) -> TemplateValidationResult:
        base = super().validate(path, check_pump_sheet=check_pump_sheet)
        if not base.is_valid:
            return base
        if base.identity.get("template_version") != "V6.2":
            return _version_mismatch(base, "V6.2")

        candidate = Path(path) if path is not None else self.template_path
        issues = list(base.issues)
        transformer_contract = next(
            (sheet for sheet in V62_TEMPLATE_ENTRY["sheets"]
             if sheet.get("sheet_id") == "transformer"), None)
        if transformer_contract is None:
            issues.append("V6.2清单缺少变压器Sheet契约")
        else:
            issues.extend(_transformer_sheet_issues(candidate, transformer_contract))

        motor_contract = MOTOR_SHEET_CONTRACT
        issues.extend(_motor_manifest_contract_issues(motor_contract))
        try:
            with OOXMLWorkbook(candidate) as workbook:
                grid = workbook.rows(str(motor_contract["sheet_name"]))
                merged_ranges = workbook.merged_ranges(str(motor_contract["sheet_name"]))
                motor_part = workbook._sheets[str(motor_contract["sheet_name"])]
                motor_xml = workbook.archive.read(motor_part)
                notes_contract = next(
                    sheet for sheet in V62_TEMPLATE_ENTRY["sheets"]
                    if sheet.get("sheet_id") == "template_notes")
                notes = workbook.rows(str(notes_contract["sheet_name"]))
                instructions_contract = next(
                    sheet for sheet in V62_TEMPLATE_ENTRY["sheets"]
                    if sheet.get("sheet_id") == "instructions")
                instructions = workbook.rows(str(instructions_contract["sheet_name"]))
                configuration_contract = next(
                    sheet for sheet in V62_TEMPLATE_ENTRY["sheets"]
                    if sheet.get("sheet_id") == "configuration")
                configuration_name = str(configuration_contract["sheet_name"])
                config_rows = workbook.rows(configuration_name)
                config_part = workbook._sheets[configuration_name]
            issues.extend(sheet_data_layout_issues(merged_ranges, motor_contract))
            header_index = int(motor_contract["header_row"]) - 1
            if header_index < 0 or header_index >= len(grid):
                issues.append("「电动机」Sheet缺少正式表头行")
            else:
                for field in motor_contract["fields"]:
                    column = str(field["column"])
                    index = _column_index(column)
                    value = grid[header_index][index] if index < len(grid[header_index]) else ""
                    label, unit, extra = _header_parts(value)
                    expected_label = str(field.get("label") or "")
                    expected_unit = str(field.get("unit") or "")
                    if label != expected_label or unit != expected_unit or extra:
                        expected = expected_label + (f" ({expected_unit})" if expected_unit else "")
                        actual = label + (f" ({unit})" if unit else "")
                        issues.append(f"电动机 {column} 列期望「{expected}」，实际为「{actual}」")

            motor_root = ElementTree.fromstring(motor_xml)
            namespace = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
            formulas_in_t = [
                cell.attrib.get("r", "")
                for cell in motor_root.findall(
                    f"{{{namespace}}}sheetData/{{{namespace}}}row/{{{namespace}}}c")
                if re.fullmatch(r"T(?:[4-9]|[1-9][0-9]+)", cell.attrib.get("r", ""))
                and cell.find(f"{{{namespace}}}f") is not None
            ]
            if formulas_in_t:
                issues.append("电动机T列仍含有已退役自动业务公式")

            expected_validation_columns = {"D", "F", "G", "H", "I", "J", "K", "L", "M"}
            validations = motor_root.findall(
                f"{{{namespace}}}dataValidations/{{{namespace}}}dataValidation")
            by_column: dict[str, list[ElementTree.Element]] = {}
            for validation in validations:
                reference = str(validation.attrib.get("sqref", ""))
                match = re.fullmatch(r"([A-Z]+)4:\1(?:[1-9][0-9]*)", reference)
                if match:
                    by_column.setdefault(match.group(1), []).append(validation)
            if set(by_column) != expected_validation_columns or any(
                    len(nodes) != 1 for nodes in by_column.values()):
                issues.append("电动机D:M输入校验范围与九列输入契约不一致")
            else:
                def validation_for(column: str) -> ElementTree.Element | None:
                    return by_column[column][0] if len(by_column.get(column, ())) == 1 else None

                def formula_for(node: ElementTree.Element | None, child: str) -> str:
                    if node is None:
                        return ""
                    found = node.find(f"{{{namespace}}}{child}")
                    return (found.text or "") if found is not None else ""

                requirements = {
                    "D": ("whole", "greaterThan", "0", ""),
                    "F": ("list", "", "EV_MOTOR_V62_CATEGORY", ""),
                    "I": ("list", "", "EV_MOTOR_V62_BASIS", ""),
                    "M": ("decimal", "between", "1", "100"),
                }
                for column, (kind, operator, first, second) in requirements.items():
                    node = validation_for(column)
                    actual = (
                        node.attrib.get("type", "") if node is not None else "",
                        _validation_operator(node) if node is not None else "",
                        formula_for(node, "formula1"), formula_for(node, "formula2"))
                    if actual != (kind, operator, first, second):
                        issues.append(f"电动机{column}列数据验证与输入契约不一致")
                for column in ("G", "J", "L"):
                    node = validation_for(column)
                    if (node is None or node.attrib.get("type") != "decimal"
                            or _validation_operator(node) not in {"greaterThan", "greaterThanOrEqual"}
                            or formula_for(node, "formula1") not in {"0", "0.0"}):
                        issues.append(f"电动机{column}列数据验证不是非负数值输入")
                motor_fields = {
                    str(field.get("field_id")): field
                    for field in motor_contract.get("fields", ())
                    if field.get("field_id")
                }
                for field_id in ("rated_frequency_hz", "poles"):
                    field = motor_fields.get(field_id, {})
                    rule = field.get("excel_validation") or {}
                    column = str(rule.get("column") or field.get("column") or "")
                    node = validation_for(column) if column else None
                    actual = {
                        "type": node.attrib.get("type", "") if node is not None else "",
                        "formula1": formula_for(node, "formula1"),
                        "error_title": node.attrib.get("errorTitle", "") if node is not None else "",
                        "error": node.attrib.get("error", "") if node is not None else "",
                        "prompt_title": node.attrib.get("promptTitle", "") if node is not None else "",
                        "prompt": node.attrib.get("prompt", "") if node is not None else "",
                    }
                    expected = {
                        key: rule.get(key)
                        for key in ("type", "formula1", "error_title", "error",
                                    "prompt_title", "prompt")
                    }
                    if actual != expected:
                        issues.append(f"电动机{column}列数据验证与输入契约不一致")

            fixed_labels = BATCH_SUMMARY_LABELS if base.sheet_names[:1] == ("评价汇总",) else LEGACY_SUMMARY_LABELS
            for offset, expected_label in enumerate(fixed_labels, start=27):
                row_index = offset - 1
                actual = notes[row_index][0] if row_index < len(notes) and notes[row_index] else ""
                if actual != expected_label:
                    issues.append(f"模板说明!A{offset}固定批次说明标签不一致")
            template_detail = (
                notes[20][1]
                if len(notes) > 20 and len(notes[20]) > 1 else "")
            instruction_summary = (
                instructions[13][7]
                if len(instructions) > 13 and len(instructions[13]) > 7 else "")
            for category in MOTOR_CATEGORIES:
                if category.table_no is None:
                    continue
                scope = motor_scope_hint(category.category_id)
                basis = motor_efficiency_basis_hint(category.category_id)
                if scope and scope not in str(template_detail):
                    issues.append(
                        f"模板说明!B21缺少{category.label}适用范围提示")
                if basis and basis not in str(template_detail):
                    issues.append(
                        f"模板说明!B21缺少{category.label}试验口径提示")
                if ((scope and scope not in str(instruction_summary))
                        or (basis and basis not in str(instruction_summary))):
                    issues.append(
                        f"注意事项!H14缺少{category.label}完整说明")
            stale_motor_guidance = (
                "三类标准合并到一张表", "额定电压统一为kV文本档",
                "变频调速永磁同步电动机按90%额定转速",
            )
            if any(text in str(template_detail) for text in stale_motor_guidance):
                issues.append("模板说明!B21仍保留已退役的电动机输入说明")
            # Column G in the hidden config region holds no motor contract. Keep a
            # local reference here to force a parse of the complete config part.
            if not config_rows:
                issues.append("配置Sheet为空，无法验证电动机模板契约")
            if not config_part:
                issues.append("配置Sheet部件缺失")
            issues.extend(_motor_config_issues(candidate, V62_TEMPLATE_ENTRY))
        except (OOXMLReadError, KeyError, TypeError, ValueError,
                ElementTree.ParseError) as exc:
            issues.append(f"无法验证电动机Sheet契约：{exc}")

        is_valid = not issues and not base.missing_sheets
        message = ("V6.2模板结构检查通过" if is_valid else
                   "V6.2模板不兼容：" + "；".join(issues or ["模板结构无效"]))
        return TemplateValidationResult(
            path=base.path, sha256=base.sha256, sheet_names=base.sheet_names,
            missing_sheets=base.missing_sheets, is_valid=is_valid,
            message=message, identity=base.identity,
            sheet_contracts=base.sheet_contracts,
            identity_source=base.identity_source,
            pump_sheet_contract=base.pump_sheet_contract,
            issues=tuple(issues))


def _motor_config_issues_v63(path: Path,
                             contract_entry: dict[str, Any]) -> list[str]:
    """Check only the active V6.3 motor choices; the old basis cells stay inert."""
    configuration = contract_entry.get("configuration_contract", {})
    category_cfg = configuration.get("motor_category_enum", {})
    excel_validation_cfg = configuration.get("motor_excel_validations", {})
    try:
        configuration_name = next(
            sheet["sheet_name"] for sheet in contract_entry["sheets"]
            if sheet.get("sheet_id") == "configuration")
        with OOXMLWorkbook(path) as workbook:
            rows = workbook.rows(configuration_name)
        names = _defined_name_expressions(path)
    except (OOXMLReadError, TemplateResourceError, KeyError, StopIteration) as exc:
        return [f"无法核对V6.3电动机配置契约：{exc}"]

    issues: list[str] = []
    motor_contract = next((sheet for sheet in contract_entry.get("sheets", ())
                           if sheet.get("sheet_id") == "motor"), {})
    field_validations = {
        str(field.get("field_id")): field.get("excel_validation")
        for field in motor_contract.get("fields", ())
        if field.get("field_id") and field.get("excel_validation")
    }
    if excel_validation_cfg != field_validations:
        issues.append("V6.3 Manifest电动机字段校验与模板配置不一致")

    first_row = int(category_cfg.get("first_row", 2))
    label_col = str(category_cfg.get("column", "EW"))
    id_col = str(category_cfg.get("category_ids_column", "EX"))

    def cell(column: str, row_number: int) -> Any:
        row_index = row_number - 1
        column_index = _column_index(column)
        return (rows[row_index][column_index]
                if row_index < len(rows) and column_index < len(rows[row_index]) else "")

    for offset, category in enumerate(MOTOR_CATEGORIES):
        row_number = first_row + offset
        if cell(label_col, row_number) != category.label:
            issues.append(f"配置!{label_col}{row_number}V6.3类别名称与Domain契约不一致")
        if cell(id_col, row_number) != category.category_id:
            issues.append(f"配置!{id_col}{row_number}V6.3类别ID与Domain契约不一致")
    for column in (label_col, id_col):
        if any(cell(column, row_number) not in (None, "")
               for row_number in range(first_row + len(MOTOR_CATEGORIES), len(rows) + 1)):
            issues.append(f"配置!{column}含有Domain之外的V6.3电动机类别选项")

    expected_names = {
        str(category_cfg.get("defined_name", "")):
        f"'配置'!${label_col}${first_row}:${label_col}${first_row + len(MOTOR_CATEGORIES) - 1}",
        str(category_cfg.get("category_ids_defined_name", "")):
        f"'配置'!${id_col}${first_row}:${id_col}${first_row + len(MOTOR_CATEGORIES) - 1}",
    }
    for name, expected in expected_names.items():
        expressions = names.get(name, ())
        if (len(expressions) != 1
                or expressions[0].replace("$", "") != expected.replace("$", "")):
            issues.append(f"V6.3电动机命名范围 {name} 与配置契约不一致")
    stale = sorted(name for name in names
                    if name.startswith("EV_MOTOR_V62_")
                    or name == "EV_MOTOR_V63_BASIS")
    if stale:
        issues.append("V6.3仍含有效的旧版电动机选择命名范围：" + "、".join(stale))
    return issues


class V63MotorTemplateResource(V6TemplateResource):
    """Candidate V6.3 rated-nameplate template with a versioned reader contract."""

    def __init__(self, resource_dir: Path | None = None,
                 *, template_name: str = DEFAULT_V63_TEMPLATE):
        super().__init__(resource_dir, template_name=template_name)

    @property
    def identity(self) -> dict[str, str]:
        return dict(V63_TEMPLATE_IDENTITY)

    def validate(self, path: Path | None = None, *,
                 check_pump_sheet: bool = True) -> TemplateValidationResult:
        base = V6TemplateResource.validate(
            self, path, check_pump_sheet=check_pump_sheet)
        if not base.is_valid:
            return base
        if base.identity.get("template_version") != "V6.3":
            return _version_mismatch(base, "V6.3")

        candidate = Path(path) if path is not None else self.template_path
        issues = list(base.issues)
        transformer_contract = next(
            (sheet for sheet in V63_TEMPLATE_ENTRY["sheets"]
             if sheet.get("sheet_id") == "transformer"), None)
        if transformer_contract is None:
            issues.append("V6.3清单缺少变压器Sheet契约")
        else:
            issues.extend(_transformer_sheet_issues(candidate, transformer_contract))
        motor_contract = MOTOR_V63_SHEET_CONTRACT
        issues.extend(_motor_manifest_contract_issues(
            motor_contract, fields_for_category=motor_visible_fields))

        try:
            with OOXMLWorkbook(candidate) as workbook:
                grid = workbook.rows(str(motor_contract["sheet_name"]))
                merged_ranges = workbook.merged_ranges(str(motor_contract["sheet_name"]))
                motor_part = workbook._sheets[str(motor_contract["sheet_name"])]
                motor_xml = workbook.archive.read(motor_part)
                notes_contract = next(
                    sheet for sheet in V63_TEMPLATE_ENTRY["sheets"]
                    if sheet.get("sheet_id") == "template_notes")
                notes = workbook.rows(str(notes_contract["sheet_name"]))
                instructions_contract = next(
                    sheet for sheet in V63_TEMPLATE_ENTRY["sheets"]
                    if sheet.get("sheet_id") == "instructions")
                instructions = workbook.rows(str(instructions_contract["sheet_name"]))
                configuration_contract = next(
                    sheet for sheet in V63_TEMPLATE_ENTRY["sheets"]
                    if sheet.get("sheet_id") == "configuration")
                configuration_name = str(configuration_contract["sheet_name"])
                config_rows = workbook.rows(configuration_name)
                config_part = workbook._sheets[configuration_name]
            issues.extend(sheet_data_layout_issues(merged_ranges, motor_contract))
            header_index = int(motor_contract["header_row"]) - 1
            if header_index < 0 or header_index >= len(grid):
                issues.append("「电动机」Sheet缺少正式表头行")
            else:
                for field in motor_contract["fields"]:
                    column = str(field["column"])
                    index = _column_index(column)
                    value = grid[header_index][index] if index < len(grid[header_index]) else ""
                    label, unit, extra = _header_parts(value)
                    expected_label = str(field.get("label") or "")
                    expected_unit = str(field.get("unit") or "")
                    if label != expected_label or unit != expected_unit or extra:
                        expected = expected_label + (f" ({expected_unit})" if expected_unit else "")
                        actual = label + (f" ({unit})" if unit else "")
                        issues.append(f"V6.3电动机 {column} 列期望「{expected}」，实际为「{actual}」")

            motor_root = ElementTree.fromstring(motor_xml)
            namespace = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
            formulas_in_t = [
                cell.attrib.get("r", "")
                for cell in motor_root.findall(
                    f"{{{namespace}}}sheetData/{{{namespace}}}row/{{{namespace}}}c")
                if re.fullmatch(r"T(?:[4-9]|[1-9][0-9]+)", cell.attrib.get("r", ""))
                and cell.find(f"{{{namespace}}}f") is not None
            ]
            if formulas_in_t:
                issues.append("V6.3电动机T列仍含有已退役自动业务公式")

            expected_validation_columns = {"D", "F", "G", "H", "J", "K", "L", "M"}
            validations = motor_root.findall(
                f"{{{namespace}}}dataValidations/{{{namespace}}}dataValidation")
            by_column: dict[str, list[ElementTree.Element]] = {}
            for validation in validations:
                reference = str(validation.attrib.get("sqref", ""))
                match = re.fullmatch(r"([A-Z]+)4:\1(?:[1-9][0-9]*)", reference)
                if match:
                    by_column.setdefault(match.group(1), []).append(validation)
            if set(by_column) != expected_validation_columns or any(
                    len(nodes) != 1 for nodes in by_column.values()):
                issues.append("V6.3电动机输入校验列不是D、F、G、H、J、K、L、M")
            else:
                def validation_for(column: str) -> ElementTree.Element | None:
                    return by_column[column][0] if len(by_column.get(column, ())) == 1 else None

                def formula_for(node: ElementTree.Element | None, child: str) -> str:
                    if node is None:
                        return ""
                    found = node.find(f"{{{namespace}}}{child}")
                    return (found.text or "") if found is not None else ""

                requirements = {
                    "D": ("whole", "greaterThan", "0", ""),
                    "F": ("list", "", "EV_MOTOR_V63_CATEGORY", ""),
                    "G": ("decimal", "greaterThanOrEqual", "0", ""),
                    "M": ("decimal", "between", "1", "100"),
                }
                for column, (kind, operator, first, second) in requirements.items():
                    node = validation_for(column)
                    actual = (
                        node.attrib.get("type", "") if node is not None else "",
                        _validation_operator(node) if node is not None else "",
                        formula_for(node, "formula1"), formula_for(node, "formula2"))
                    if actual != (kind, operator, first, second):
                        issues.append(f"V6.3电动机{column}列数据验证与输入契约不一致")
                for column in ("J", "L"):
                    node = validation_for(column)
                    expected_operator = "greaterThan" if column == "J" else "greaterThanOrEqual"
                    if (node is None or node.attrib.get("type") != "decimal"
                            or _validation_operator(node) != expected_operator
                            or formula_for(node, "formula1") not in {"0", "0.0"}):
                        issues.append(f"V6.3电动机{column}列数据验证不是有效数值输入")
                for field_id in ("rated_frequency_hz", "poles"):
                    field = next((item for item in motor_contract["fields"]
                                  if item.get("field_id") == field_id), {})
                    rule = field.get("excel_validation") or {}
                    column = str(rule.get("column") or field.get("column") or "")
                    node = validation_for(column) if column else None
                    actual = {
                        "type": node.attrib.get("type", "") if node is not None else "",
                        "formula1": formula_for(node, "formula1"),
                        "error_title": node.attrib.get("errorTitle", "") if node is not None else "",
                        "error": node.attrib.get("error", "") if node is not None else "",
                        "prompt_title": node.attrib.get("promptTitle", "") if node is not None else "",
                        "prompt": node.attrib.get("prompt", "") if node is not None else "",
                    }
                    expected = {
                        key: rule.get(key)
                        for key in ("type", "formula1", "error_title", "error",
                                    "prompt_title", "prompt")
                    }
                    if actual != expected:
                        issues.append(f"V6.3电动机{column}列数据验证与输入契约不一致")

            fixed_labels = BATCH_SUMMARY_LABELS if base.sheet_names[:1] == ("评价汇总",) else LEGACY_SUMMARY_LABELS
            for offset, expected_label in enumerate(fixed_labels, start=27):
                row_index = offset - 1
                actual = notes[row_index][0] if row_index < len(notes) and notes[row_index] else ""
                if actual != expected_label:
                    issues.append(f"V6.3模板说明!A{offset}固定批次说明标签不一致")
            template_detail = (
                notes[20][1] if len(notes) > 20 and len(notes[20]) > 1 else "")
            instruction_summary = (
                instructions[13][7]
                if len(instructions) > 13 and len(instructions[13]) > 7 else "")
            for category in MOTOR_CATEGORIES:
                if category.table_no is None:
                    continue
                scope = motor_scope_hint(category.category_id)
                if scope and scope not in str(template_detail):
                    issues.append(f"V6.3模板说明!B21缺少{category.label}适用范围提示")
                if scope and scope not in str(instruction_summary):
                    issues.append(f"V6.3注意事项!H14缺少{category.label}范围摘要")
            if "按kV填写" in str(template_detail) or "实测效率口径" in str(template_detail):
                issues.append("V6.3模板说明仍保留已退役的单位或效率口径输入说明")
            if "按kV填写" in str(instruction_summary) or "实测效率口径" in str(instruction_summary):
                issues.append("V6.3注意事项仍保留已退役的单位或效率口径输入说明")
            if not config_rows or not config_part:
                issues.append("配置Sheet为空或部件缺失，无法验证V6.3电动机契约")
            issues.extend(_motor_config_issues_v63(candidate, V63_TEMPLATE_ENTRY))
        except (OOXMLReadError, KeyError, TypeError, ValueError,
                ElementTree.ParseError) as exc:
            issues.append(f"无法验证V6.3电动机Sheet契约：{exc}")

        is_valid = not issues and not base.missing_sheets
        message = ("V6.3模板结构检查通过" if is_valid else
                   "V6.3模板不兼容：" + "；".join(issues or ["模板结构无效"]))
        return TemplateValidationResult(
            path=base.path, sha256=base.sha256, sheet_names=base.sheet_names,
            missing_sheets=base.missing_sheets, is_valid=is_valid,
            message=message, identity=base.identity,
            sheet_contracts=base.sheet_contracts,
            identity_source=base.identity_source,
            pump_sheet_contract=base.pump_sheet_contract,
            issues=tuple(issues))


def validate_v6_template(path: Path, *, check_pump_sheet: bool = True
                         ) -> TemplateValidationResult:
    """Validate any accepted unified V6 generation with its own Sheet contracts."""
    entry, _, _ = _resolve_v6_identity(path)
    version = entry.get("template_version") if entry else None
    if version == "V6.1":
        return V61TransformerTemplateResource().validate(
            path, check_pump_sheet=check_pump_sheet)
    if version == "V6.2":
        return V62MotorTemplateResource().validate(
            path, check_pump_sheet=check_pump_sheet)
    if version == "V6.3":
        return V63MotorTemplateResource().validate(
            path, check_pump_sheet=check_pump_sheet)
    if version == "V6.4":
        return V64MotorTemplateResource().validate(path, check_pump_sheet=check_pump_sheet)
    if version == "V6.10":
        return V610ExtendedTemplateResource().validate(path, check_pump_sheet=check_pump_sheet)
    if version == "V6.9":
        return V69ExtendedTemplateResource().validate(path, check_pump_sheet=check_pump_sheet)
    if version == "V6.8":
        return V68ExtendedTemplateResource().validate(path, check_pump_sheet=check_pump_sheet)
    if version == "V6.7":
        return V67BoilerTemplateResource().validate(path, check_pump_sheet=check_pump_sheet)
    if version == "V6.6":
        return V66CompressorTemplateResource().validate(path, check_pump_sheet=check_pump_sheet)
    if version == "V6.5":
        return V65MotorTemplateResource().validate(path, check_pump_sheet=check_pump_sheet)
    return V6TemplateResource().validate(path, check_pump_sheet=check_pump_sheet)


@dataclass
class _SnapshotValidation:
    path: Path
    result: TemplateValidationResult | None = None


_snapshot_validation: ContextVar[_SnapshotValidation | None] = ContextVar(
    "workbook_snapshot_validation", default=None)


@contextmanager
def snapshot_template_validation(path: Path):
    """Scope validation reuse to the private input copy for one operation."""
    state = _SnapshotValidation(path)
    token = _snapshot_validation.set(state)
    try:
        yield
    finally:
        state.result = None
        _snapshot_validation.reset(token)


def snapshot_template_result(path: Path) -> TemplateValidationResult | None:
    state = _snapshot_validation.get()
    return state.result if state is not None and state.path == path else None


def validate_template_for_io(path: Path) -> TemplateValidationResult:
    """Reuse the batch's structure check; independent callers validate afresh."""
    path = Path(path)
    result = snapshot_template_result(path)
    if result is not None:
        return result
    result = validate_v6_template(path, check_pump_sheet=False)
    state = _snapshot_validation.get()
    if result.is_valid and state is not None and state.path == path:
        state.result = result
    return result


class V64MotorTemplateResource(V6TemplateResource):
    """Versioned shared motor contract; the old assets keep their own validators."""
    def __init__(self, resource_dir=None, *, template_name=V64_TEMPLATE_IDENTITY["filename"]):
        super().__init__(resource_dir, template_name=template_name)

    @property
    def identity(self):
        return dict(V64_TEMPLATE_IDENTITY)

    def validate(self, path=None, *, check_pump_sheet=True):
        from ...domain.devices.motor_hv.input_contract import MOTOR_PRODUCT_INPUT_CONTRACT as contract, COOLING_CODES
        return self._validate_motor(path, check_pump_sheet, V64_TEMPLATE_ENTRY,
                                    MOTOR_V64_SHEET_CONTRACT, contract, COOLING_CODES)

    def _validate_motor(self, path, check_pump_sheet, entry, motor, contract, cooling_codes):
        from dataclasses import replace
        base = V6TemplateResource.validate(self, path, check_pump_sheet=check_pump_sheet)
        if not base.is_valid:
            return base
        version = entry["template_version"]
        if base.identity.get("template_version") != version:
            return _version_mismatch(base, version)
        candidate = Path(path) if path is not None else self.template_path
        issues = list(base.issues)
        transformer = next(s for s in entry["sheets"] if s["sheet_id"] == "transformer")
        issues.extend(_transformer_sheet_issues(candidate, transformer))
        config_contract = entry["configuration_contract"]
        category_names = config_contract["motor_category_enum"]
        cooling_names = config_contract["motor_cooling_enum"]
        category_name = category_names["defined_name"]
        category_ids = category_names["category_ids_defined_name"]
        cooling_name = cooling_names["defined_name"]
        historical_fields = getattr(contract, "historical_workbook_fields", contract.visible_fields)
        try:
            with OOXMLWorkbook(candidate) as workbook:
                grid = workbook.rows("电动机")
                config = workbook.rows("配置")
                root = ElementTree.fromstring(workbook.archive.read(workbook._sheets["电动机"]))
                issues.extend(sheet_data_layout_issues(workbook.merged_ranges("电动机"), motor))
            for field in motor["fields"]:
                index = _column_index(field["column"])
                label, unit, extra = _header_parts(grid[2][index])
                if (label, unit, extra) != (field.get("label", ""), field.get("unit", ""), ()):
                    issues.append(f"{version}电动机{field['column']}列表头与契约不一致")
                field_id = field.get("field_id")
                if field_id:
                    required = [c.category_id for c in contract.categories if any(
                        f.field_id == field.get("category_field_ids", {}).get(c.category_id, field_id)
                        and f.required for f in historical_fields(c.category_id))]
                    if field.get("required_for_categories", []) != required:
                        issues.append(f"{version}字段{field_id}必填条件与Application不一致")
            expected = [(c.category_id, c.label) for c in contract.categories]
            if [(c["category_id"], c["label"]) for c in motor["categories"]] != expected:
                issues.append(f"{version}类别Manifest与Application不一致")
            for n, category in enumerate(contract.categories, 1):
                if (str(config[n][_column_index("EW")]), str(config[n][_column_index("EX")])) != (category.label, category.category_id):
                    issues.append(f"{version}配置类别与Application不一致")
            for n, code in enumerate(cooling_codes, 1):
                if str(config[n][_column_index("FA")]) != code:
                    issues.append(f"{version}配置冷却代码与Application不一致")
            if version == "V6.5":
                issues.extend(_v65_category_config_issues(config, motor, contract))
            names = _workbook_defined_names(candidate)
            last_category, last_cooling = len(contract.categories) + 1, len(cooling_codes) + 1
            for name, address in {category_name: f"$EW$2:$EW${last_category}",
                category_ids: f"$EX$2:$EX${last_category}",
                cooling_name: f"$FA$2:$FA${last_cooling}"}.items():
                if not _matches_config_range(names, name, address):
                    issues.append(f"{version}命名范围{name}不一致")
            ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
            validations = root.findall(f"{ns}dataValidations/{ns}dataValidation")
            by_column = {span[0]: node for node in validations
                         if (span := _validation_span(node.get("sqref", ""))) and span[1] >= 103}
            expected_columns = {"D","F","G","H","I","J","K","L","M"}
            if has_motor_power_column(version, grid[2]):
                expected_columns.add("U")
                rule = by_column.get("U")
                if (rule is None or rule.get("type") != "decimal" or rule.get("operator") != "greaterThan"
                        or rule.findtext(f"{ns}formula1") != "0"
                        or _validation_span(rule.get("sqref", "")) != ("U", 1048576)):
                    issues.append("电动机U列须按kW填正数")
            elif (entry.get("download_layout_revision")
                  and base.identity.get("download_layout_revision") in (
                      entry["download_layout_revision"], *entry.get("previous_download_layout_revisions", ()))):
                issues.append("电动机U列表头与声明的模板布局不一致。")
            if len(by_column) != len(validations) or set(by_column) != expected_columns:
                issues.append(f"{version}输入校验列不一致")
            for column, formula in (("F", category_name), ("I", cooling_name)):
                node = by_column.get(column)
                if node is None or node.get("type") != "list" or node.findtext(f"{ns}formula1") != formula:
                    issues.append(f"{version}{column}列下拉与Application不一致")
            for node in root.findall(f"{ns}sheetData/{ns}row/{ns}c"):
                reference = re.fullmatch(r"([N-QT])([1-9][0-9]*)", node.get("r", ""))
                if reference and int(reference.group(2)) >= 4 and node.find(f"{ns}f") is not None:
                    issues.append(f"{version}电机输出区不得含业务公式")
            for field in motor["fields"]:
                rule = field.get("excel_validation")
                if not rule:
                    continue
                node = by_column.get(field["column"])
                if node is None:
                    continue
                for key, attr in (("type", "type"), ("operator", "operator"), ("prompt", "prompt"),
                                  ("error", "error"), ("prompt_title", "promptTitle"), ("error_title", "errorTitle")):
                    actual = _validation_operator(node) if attr == "operator" else node.get(attr)
                    if key in rule and actual != rule[key]:
                        issues.append(f"{version}{field['column']}列{key}与契约不一致")
                for key in ("formula1", "formula2"):
                    if key in rule and node.findtext(f"{ns}{key}") != rule[key]:
                        issues.append(f"{version}{field['column']}列{key}与契约不一致")
        except (OOXMLReadError, ValueError, KeyError, IndexError, TypeError, ElementTree.ParseError) as error:
            issues.append(f"{version}契约读取失败：{error}")
        return replace(base, is_valid=not issues, issues=tuple(issues),
                       message=f"{version}模板结构检查通过" if not issues else f"{version}模板不兼容：" + "；".join(issues))


def _v65_category_config_issues(config, motor, contract):
    from ...domain.devices.motor_hv.input_contract import HV_CATEGORY_ID
    from ...domain.devices.motor_pmsm.input_contract import BRANCHES
    issues = []
    expected_speed = {}
    for index, category in enumerate(contract.categories, 1):
        category_id = category.category_id
        fields = contract.historical_workbook_fields(category_id)
        branch = BRANCHES.get(category_id)
        speed_field = next((field.field_id for field in fields if field.field_id in
                            {"rated_speed_rpm", "max_nameplate_speed_rpm"}), "")
        if speed_field == "rated_speed_rpm":
            expected_speed[category_id] = speed_field
        expected = (
            "、".join(f"{field.label}（{field.unit}）" if field.unit else field.label for field in fields if field.required),
            speed_field,
            branch.code if branch else "GB30254" if category_id == HV_CATEGORY_ID else
            f"GB18613 表{category.table_no}" if category.table_no is not None else "",
        )
        stored = tuple(str(config[index][_column_index(column)] or "") for column in ("FB", "FC", "FD"))
        if stored != expected:
            issues.append(f"V6.5配置{category.label}的必填字段、转速或标准分支与Application不一致")
    speed = next(field for field in motor["fields"] if field["column"] == "L")
    if speed.get("category_field_ids") != expected_speed:
        issues.append("V6.5类别转速映射与Application不一致")
    return issues


class V65MotorTemplateResource(V64MotorTemplateResource):
    """Same motor sheet with the explicit GB30253 branches in its own contract."""

    def __init__(self, resource_dir=None, *, template_name=DEFAULT_V65_TEMPLATE):
        super().__init__(resource_dir, template_name=template_name)

    @property
    def identity(self):
        return dict(V65_TEMPLATE_IDENTITY)

    def validate(self, path=None, *, check_pump_sheet=True):
        from ...domain.devices.motor.product_input_contract import MOTOR_PRODUCT_INPUT_CONTRACT
        from ...domain.devices.motor_hv.input_contract import COOLING_CODES as hv_codes
        from ...domain.devices.motor_pmsm.input_contract import COOLING_CODES as pmsm_codes
        cooling = tuple(dict.fromkeys((*hv_codes, *pmsm_codes)))
        return self._validate_motor(path, check_pump_sheet, V65_TEMPLATE_ENTRY,
                                    MOTOR_V65_SHEET_CONTRACT, MOTOR_PRODUCT_INPUT_CONTRACT, cooling)


class V66CompressorTemplateResource(V65MotorTemplateResource):
    def __init__(self, resource_dir=None, *, template_name=V66_TEMPLATE_IDENTITY["filename"]):
        super().__init__(resource_dir, template_name=template_name)

    @property
    def identity(self):
        return dict(V66_TEMPLATE_IDENTITY)

    def validate(self, path=None, *, check_pump_sheet=True):
        return self._validate_compressor(path, check_pump_sheet, V66_TEMPLATE_ENTRY)

    def _validate_compressor(self, path, check_pump_sheet, entry):
        from dataclasses import replace
        from ...domain.devices.compressor.input_contract import CONTRACT, REVISION
        from ...domain.devices.motor.product_input_contract import MOTOR_PRODUCT_INPUT_CONTRACT
        from ...domain.devices.motor_hv.input_contract import COOLING_CODES as hv_codes
        from ...domain.devices.motor_pmsm.input_contract import COOLING_CODES as pmsm_codes
        motor = next(s for s in entry["sheets"] if s["sheet_id"] == "motor")
        cooling = tuple(dict.fromkeys((*hv_codes, *pmsm_codes)))
        base = self._validate_motor(path, check_pump_sheet, entry, motor, MOTOR_PRODUCT_INPUT_CONTRACT, cooling)
        if not base.is_valid:
            return base
        candidate = Path(path) if path is not None else self.template_path
        issues = list(base.issues)
        with OOXMLWorkbook(candidate) as book:
            grid = book.rows("空压机")
            config = book.rows("配置")
            root = ElementTree.fromstring(book.archive.read(book._sheets["空压机"]))
        issues.extend(_v65_category_config_issues(config, motor, MOTOR_PRODUCT_INPUT_CONTRACT))
        issues.extend(_compressor_capacity_issues(candidate))
        contract = COMPRESSOR_SHEET_CONTRACT
        if contract["contract_revision"] != REVISION or contract["category_ids"] != [c.category_id for c in CONTRACT.categories]:
            issues.append("空压机Manifest类别或契约与Application不一致")
        for descriptor in contract["fields"]:
            index = _column_index(descriptor["column"])
            actual = _header_parts(grid[2][index] if index < len(grid[2]) else "")
            if actual != (descriptor.get("label", ""), descriptor.get("unit", ""), ()):
                issues.append(f"空压机{descriptor['column']}列表头不一致")
        for n, category in enumerate(CONTRACT.categories, 1):
            expected = (category.label, category.category_id,
                ",".join(f.field_id for f in CONTRACT.visible_fields(category.category_id) if f.required),
                next((f.field_id for f in CONTRACT.visible_fields(category.category_id) if f.unit == "kW"), ""))
            actual = tuple(str(config[n][_column_index(col)]) for col in ("FG", "FH", "FI", "FJ"))
            if actual != expected:
                issues.append("空压机配置类别、必填或功率语义与Application不一致")
            if category.table_no:
                expected_power = "rated_input_power_kw" if category.table_no >= 5 else "rated_motor_output_power_kw"
                power = next(f for f in contract["fields"] if f["column"] == "G")
                if power["category_field_ids"].get(category.category_id) != expected_power:
                    issues.append("空压机功率映射不一致")
        names = _workbook_defined_names(candidate)
        for name, col, count in (("EV_COMPRESSOR_V66_CATEGORY", "FG", len(CONTRACT.categories)),
                                  ("EV_COMPRESSOR_V66_CATEGORY_IDS", "FH", len(CONTRACT.categories)),
                                  ("EV_COMPRESSOR_V66_COOLING", "FK", 2)):
            if not _matches_config_range(names, name, f"${col}$2:${col}${count + 1}"):
                issues.append("空压机命名范围不一致")
        if tuple(str(config[n][_column_index("FK")]) for n in (1, 2)) != ("风冷", "液冷"):
            issues.append("空压机冷却字典不一致")
        ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
        validations = root.findall(f"{ns}dataValidations/{ns}dataValidation")
        # Office clients can emit either one rectangle or a list of columns for
        # adjacent inputs that use the same constant-based validation rule.
        rules = {}
        invalid_coverage = False
        for node in validations:
            areas = node.get("sqref", "").split()
            if not areas:
                invalid_coverage = True
            for area in areas:
                match = re.fullmatch(r"\$?([A-R])\$?4:\$?([A-R])\$?1048576", area)
                if match is None or match[1] > match[2]:
                    invalid_coverage = True
                    continue
                for ordinal in range(ord(match[1]), ord(match[2]) + 1):
                    column = chr(ordinal)
                    if column in rules:
                        invalid_coverage = True
                    rules[column] = node
        expected_rules = {"D": ("whole", "greaterThan", "0"), "F": ("list", "", "EV_COMPRESSOR_V66_CATEGORY"),
            "G": ("decimal", "greaterThan", "0"), "H": ("decimal", "greaterThan", "0"),
            "I": ("decimal", "greaterThan", "0"), "J": ("list", "", "EV_COMPRESSOR_V66_COOLING"), "K": ("decimal", "greaterThan", "0")}
        if invalid_coverage or set(rules) != set(expected_rules):
            issues.append("空压机验证列不一致")
        for col, expected in expected_rules.items():
            node = rules.get(col)
            if node is None or (node.get("type", ""), _validation_operator(node), node.findtext(f"{ns}formula1")) != expected:
                issues.append(f"空压机{col}列验证或容量范围不一致")
        for cell in root.findall(f"{ns}sheetData/{ns}row/{ns}c"):
            match = re.fullmatch(r"([LMNOR])([0-9]+)", cell.get("r", ""))
            if match and int(match.group(2)) >= 4 and cell.find(f"{ns}f") is not None:
                issues.append("空压机结果列含退役业务公式")
        message = "空压机模板不兼容：" + "；".join(issues) if issues else base.message
        return replace(base, is_valid=not issues, issues=tuple(issues), message=message)


def _compressor_capacity_issues(path):
    """验证全列输入保护策略，不把XML可写等同用户可填写。"""
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with OOXMLWorkbook(path) as book:
        root = ElementTree.fromstring(book.archive.read(book._sheets["空压机"]))
        styles = ElementTree.fromstring(book.archive.read("xl/styles.xml"))
    xfs = styles.find(f"{ns}cellXfs")
    columns = {}
    for col in root.findall(f"{ns}cols/{ns}col"):
        for number in range(int(col.get("min")), min(int(col.get("max")), 18) + 1):
            columns[chr(64 + number)] = int(col.get("style", "0"))
    cells = {c.get("r"): c for c in root.findall(f"{ns}sheetData/{ns}row/{ns}c")}
    input_columns = set("BCDEFGHIJKPQ")
    result_columns = set("LMNOR")
    issues = []

    def locked(index):
        if not 0 <= index < len(xfs):
            raise ValueError("空压机保护样式索引无效")
        protection = xfs[index].find(f"{ns}protection")
        return protection is None or protection.get("locked", "1") != "0"

    protection = root.find(f"{ns}sheetProtection")
    if protection is None or protection.get("sheet", "0") != "1":
        issues.append("空压机Sheet保护未启用")
    for col in input_columns | result_columns:
        if locked(columns.get(col, 0)) != (col in result_columns):
            issues.append(f"空压机{col}列默认保护不符合统一容量策略")
        for row in (4, 14, 103, 1003, 10003, 1048576):
            cell = cells.get(f"{col}{row}")
            index = int(cell.get("s", str(columns.get(col, 0)))) if cell is not None else columns.get(col, 0)
            if locked(index) != (col in result_columns):
                issues.append(f"空压机{col}{row}保护不符合统一容量策略")
    for col in "ABCDEFGHIJKLMNOPQR":
        header = cells.get(f"{col}3")
        if header is None or "s" not in header.attrib or not locked(int(header.get("s"))):
            issues.append(f"空压机{col}3表头未显式锁定")
    total = cells.get("Q1")
    if total is None or total.findtext(f"{ns}f") != "SUM(D4:D1048576)":
        issues.append("空压机便利数量合计未覆盖完整输入范围")
    return issues


class V67BoilerTemplateResource(V66CompressorTemplateResource):
    def __init__(self, resource_dir=None, *, template_name=V67_TEMPLATE_IDENTITY["filename"]):
        super().__init__(resource_dir, template_name=template_name)

    @property
    def identity(self):
        return dict(V67_TEMPLATE_IDENTITY)

    def validate(self, path=None, *, check_pump_sheet=True):
        from dataclasses import replace
        from ...domain.devices.boiler.input_contract import CONTRACT, REVISION
        from .boiler_sheet_contract import COLUMNS, column_letter
        base = self._validate_compressor(path, check_pump_sheet, getattr(self, "entry", V67_TEMPLATE_ENTRY))
        if not base.is_valid:
            return base
        candidate = Path(path) if path is not None else self.template_path
        issues = list(base.issues)
        with OOXMLWorkbook(candidate) as book:
            grid = book.rows("工业锅炉")
            config = book.rows("配置")
            root = ElementTree.fromstring(book.archive.read(book._sheets["工业锅炉"]))
            styles = ElementTree.fromstring(book.archive.read("xl/styles.xml"))
        contract = BOILER_SHEET_CONTRACT
        if contract["contract_revision"] != REVISION or contract["category_ids"] != [c.category_id for c in CONTRACT.categories]:
            issues.append("锅炉Manifest与Application契约不一致")
        expected_fields = []
        for col, label, unit, key, role in COLUMNS:
            descriptor = dict(column=col, label=label, unit=unit, role=role)
            if role == "result":
                descriptor["threshold_key" if key.startswith("grade_") else "result_key"] = key
            elif key:
                descriptor["field_id"] = key
            expected_fields.append(descriptor)
        if contract["fields"] != expected_fields:
            issues.append("锅炉字段列义/角色映射与载体契约不一致")
        formal_ids = {f.field_id for c in CONTRACT.categories for f in CONTRACT.visible_fields(c.category_id, {"qnet_kj_kg": "8000"})}
        if {f["field_id"] for f in expected_fields if f.get("field_id")} - formal_ids - {"category_id", "quantity", "photo"}:
            issues.append("锅炉输入字段未在Application声明")
        for descriptor in contract["fields"]:
            actual = _header_parts(grid[2][_column_index(descriptor["column"])])
            if actual != (descriptor.get("label", ""), descriptor.get("unit", ""), ()):
                issues.append("锅炉表头与输入契约不一致：" + descriptor["column"])
        names = _workbook_defined_names(candidate)
        for name, col in (("EV_BOILER_V67_CATEGORY", "FL"), ("EV_BOILER_V67_CATEGORY_IDS", "FM")):
            if not _matches_config_range(names, name, f"${col}$2:${col}${len(CONTRACT.categories) + 1}"):
                issues.append("锅炉类别命名范围不一致")
        for n, c in enumerate(CONTRACT.categories, 1):
            workbook_fields = CONTRACT.visible_fields(c.category_id, historical_workbook=True)
            expected = (c.label, c.category_id, ",".join(f.field_id for f in workbook_fields if f.required),
                        "t/h" if c.form == "steam" else "MW" if c.form == "hot_water" else "")
            if tuple(str(config[n][_column_index(col)] or "") for col in ("FL", "FM", "FN", "FO")) != expected:
                issues.append("锅炉配置类别/字段/容量单位与Application不一致")
            col = column_letter(173 + n)
            fuels = tuple(label for _value, label in CONTRACT.options(c.category_id, "fuel")) or ("",)
            if tuple(str(config[row][_column_index(col)] or "") if _column_index(col) < len(config[row]) else "" for row in range(1,len(fuels)+1)) != fuels:
                issues.append("锅炉燃料选项与Application不一致")
            if not _matches_config_range(names, f"EV_BOILER_V67_FUEL_{n}", f"${col}$2:${col}${len(fuels) + 1}"):
                issues.append("锅炉燃料命名范围不一致")
        ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
        validations = root.findall(f"{ns}dataValidations/{ns}dataValidation")
        rules = {span[0]: node for node in validations
                 if (span := _validation_span(node.get("sqref", ""))) and span[1] == 1048576}
        expected = {"D": ("whole", "greaterThan", "0"), "F": ("list", "", "EV_BOILER_V67_CATEGORY"),
            "G": ("list", "", 'INDIRECT("EV_BOILER_V67_FUEL_"&IFERROR(MATCH(F4,EV_BOILER_V67_CATEGORY,0),23))'),
            "H": ("decimal", "greaterThanOrEqual", "0"), "I": ("decimal", "greaterThanOrEqual", "0"),
            "J": ("decimal", "greaterThan", "0"), "K": ("decimal", "between", "0"),
            "L": ("decimal", "greaterThanOrEqual", "0"), "O": ("decimal", "greaterThan", "0")}
        download_rules = {}
        if getattr(self, "version", None) == "V6.10":
            from .blank_template_filling import boiler_download_rules
            download_rules = boiler_download_rules()
        if len(rules) != len(validations) or set(rules) != set(expected):
            issues.append("锅炉校验列不一致")
        for col, triple in expected.items():
            node = rules.get(col)
            allowed = (triple, ("custom", "", download_rules[col])) if col in download_rules else (triple,)
            if (node is None or (node.get("type", ""), _validation_operator(node), node.findtext(f"{ns}formula1")) not in allowed
                    or node.findtext(f"{ns}formula2") != ("100" if col == "K" else None)):
                issues.append("锅炉校验或容量不一致：" + col)
        xfs = styles.find(f"{ns}cellXfs")
        for col in root.findall(f"{ns}cols/{ns}col"):
            for index in range(int(col.get("min")), min(19, int(col.get("max")))+1):
                letter = chr(64+index)
                protection = xfs[int(col.get("style", "0"))].find(f"{ns}protection")
                locked = protection is None or protection.get("locked", "1") != "0"
                if letter in "BCDEFGHIJKLOQR" and locked or letter in "MNPS" and not locked:
                    issues.append("锅炉全列保护不一致：" + letter)
        for cell in root.findall(f"{ns}sheetData/{ns}row/{ns}c"):
            match = re.fullmatch(r"([A-S])([0-9]+)", cell.get("r", ""))
            if match and int(match[2]) >= 4 and cell.find(f"{ns}f") is not None and match[1] in "MNPS":
                issues.append("锅炉数据区含退役公式")
        return replace(base, is_valid=not issues, issues=tuple(issues), message="V6.7模板结构检查通过" if not issues else "V6.7不兼容："+"；".join(issues))


V68_TEMPLATE_ENTRY = next((e for e in TEMPLATE_MANIFEST["templates"] if e["template_version"] == "V6.8"), {})
V68_TEMPLATE_IDENTITY = {k: V68_TEMPLATE_ENTRY.get(k, "") for k in V67_TEMPLATE_IDENTITY}
DEFAULT_V68_TEMPLATE = V68_TEMPLATE_IDENTITY["filename"]


class V68ExtendedTemplateResource(V67BoilerTemplateResource):
    version = "V6.8"

    def __init__(self, resource_dir=None):
        self.entry = next(e for e in TEMPLATE_MANIFEST["templates"] if e["template_version"] == self.version)
        super().__init__(resource_dir, template_name=self.entry["filename"])

    @property
    def identity(self):
        return {key: self.entry[key] for key in V67_TEMPLATE_IDENTITY}

class V69ExtendedTemplateResource(V68ExtendedTemplateResource):
    version = "V6.9"


V69_TEMPLATE_ENTRY = next((e for e in TEMPLATE_MANIFEST["templates"] if e["template_version"] == "V6.9"), {})
V69_TEMPLATE_IDENTITY = {key: V69_TEMPLATE_ENTRY.get(key, "") for key in V67_TEMPLATE_IDENTITY}
DEFAULT_V69_TEMPLATE = V69_TEMPLATE_IDENTITY["filename"]


class V610ExtendedTemplateResource(V68ExtendedTemplateResource):
    version = "V6.10"

    @property
    def device_sheet_count(self) -> int:
        return sum(sheet.get("sheet_id") not in {"configuration", "instructions", "template_notes"}
                   for sheet in self.entry["sheets"])

    @property
    def identity(self):
        return dict(super().identity, download_layout_revision=self.entry["download_layout_revision"])

    def _write_download(self, source: Path, target: Path) -> None:
        """Build the guided download copy from the packaged V6.10 asset."""
        from .blank_template_filling import filling_replacements

        with OOXMLWorkbook(source) as book, ZipFile(target, "w") as output:
            replacements = filling_replacements(book, self.entry)
            output.comment = book.archive.comment
            for member in book.archive.infolist():
                contents = replacements.get(member.filename)
                output.writestr(member, contents if contents is not None else book.archive.read(member))


V610_TEMPLATE_ENTRY = next((e for e in TEMPLATE_MANIFEST["templates"] if e["template_version"] == "V6.10"), {})
V610_TEMPLATE_IDENTITY = {key: V610_TEMPLATE_ENTRY.get(key, "") for key in V67_TEMPLATE_IDENTITY}
DEFAULT_V610_TEMPLATE = V610_TEMPLATE_IDENTITY["filename"]
