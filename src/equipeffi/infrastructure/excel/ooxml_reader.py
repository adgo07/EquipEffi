from __future__ import annotations

from decimal import Decimal, InvalidOperation
from dataclasses import dataclass
from pathlib import Path
import posixpath
import re
from typing import Any
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from ...application.ports.batch_workbook import CorruptBatchWorkbookError, UnsupportedBatchWorkbookError


class OOXMLReadError(UnsupportedBatchWorkbookError):
    """Office Open XML工作簿无法读取。"""


class CorruptOOXMLReadError(OOXMLReadError, CorruptBatchWorkbookError):
    """An Excel package or its worksheet data could not be decoded."""


_MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"


def _tag(namespace: str, name: str) -> str:
    return f"{{{namespace}}}{name}"


def worksheet_part_path(target: str) -> str:
    """Resolve a workbook relationship target to its ZIP member name."""
    if target.startswith("/"):
        return posixpath.normpath(target.lstrip("/"))
    if not target.startswith("xl/"):
        target = f"xl/{target}"
    return posixpath.normpath(target)


_CELL_REFERENCE = re.compile(r"([A-Z]{1,3})([1-9][0-9]{0,6})")
_MAX_ROW = 1_048_576
_MAX_COLUMN = 16_384


def column_index(letters: str) -> int:
    """将已解析的 Excel 列名转为行数组下标，A 对应 0。"""
    value = 0
    for char in letters.upper():
        value = value * 26 + ord(char) - ord("A") + 1
    return value - 1


def _checked_column_index(reference: str, row_number: int) -> int:
    match = _CELL_REFERENCE.fullmatch(reference)
    if not match or int(match[2]) != row_number:
        raise CorruptOOXMLReadError(f"第 {row_number} 行单元格地址无效或行号不符：{reference}")
    index = column_index(match[1])
    if index >= _MAX_COLUMN:
        raise CorruptOOXMLReadError(f"单元格地址超过 Excel 列范围：{reference}")
    return index


def _parse_number(value: str) -> Any:
    """解析 OOXML 数值单元格，**保持可证明的十进制语义**。

    Phase 8 / QA-EXCEL-001：本函数曾经把非整数 `Decimal` 转成 `float`，
    再经 `str()` 送进正式评价链，等于把 Numeric Contract 降级成 float。
    实测精度损失（Excel 的十进制文本 → float → str）：

    ```text
    0.12345678901234567890123456789012345  ->  0.12345678901234568   （35 位变 17 位）
    12345678901234567890                   ->  1.2345678901234567e+19（大整数被改写）
    ```

    因此这里直接返回 `int` / `Decimal`：整数值返回 `int`，其余保留 `Decimal`，
    **绝不经过 `float`**。Excel 自己写出的十进制文本本身就是最好的十进制来源。
    """

    text = value.strip()
    if text == "":
        return ""
    try:
        number = Decimal(text)
    except InvalidOperation:
        return text
    if not number.is_finite():
        return text
    if number == number.to_integral_value():
        return int(number)
    return number


def _inline_text(node: ElementTree.Element) -> str:
    # Only plain text and rich-text runs are cell content. A descendant
    # search also appends pronunciation guides (rPh/t) to Chinese labels.
    text_tag = _tag(_MAIN_NS, "t")
    run_tag = _tag(_MAIN_NS, "r")
    return "".join(
        (child.text or "") if child.tag == text_tag else (child.findtext(text_tag) or "")
        for child in node if child.tag in (text_tag, run_tag)
    )


@dataclass(frozen=True)
class OOXMLCellMetadata:
    """Input-cell type details that a cached-value read cannot preserve."""

    cell_type: str
    style_index: int | None
    has_formula: bool
    raw_value: str
    is_date: bool
    is_percentage: bool = False
    formula: str = ""


_BUILTIN_DATE_FORMAT_IDS = frozenset({
    *range(14, 23), 27, 28, 29, 30, 31, 32, 33, 34, 35, 36,
    45, 46, 47, *range(50, 59),
})
_BUILTIN_PERCENTAGE_FORMAT_IDS = frozenset({9, 10})


def _is_date_format_code(format_code: str) -> bool:
    """Recognize Excel date/time format tokens without interpreting cell values."""

    text = re.sub(r'"(?:[^"]|"")*"', "", format_code.lower())
    text = re.sub(r"\\.", "", text)
    bracket_tokens = re.findall(r"\[([^\]]*)\]", text)
    if any(re.fullmatch(r"\s*[hms]+\s*", token) for token in bracket_tokens):
        return True
    text = re.sub(r"\[[^\]]*\]", "", text)
    return bool(re.search(r"[ydhs]", text) or re.search(r"(?<![a-z])m{1,4}(?![a-z])", text))


def _is_percentage_format_code(format_code: str) -> bool:
    """Recognize Excel's percent scaling operator, not a literal percent glyph."""

    index = 0
    in_quotes = False
    while index < len(format_code):
        char = format_code[index]
        if in_quotes:
            if char == '"' and index + 1 < len(format_code) and format_code[index + 1] == '"':
                index += 2
                continue
            if char == '"':
                in_quotes = False
            index += 1
            continue
        if char == '"':
            in_quotes = True
            index += 1
            continue
        if char in "\\_*":
            # Backslash escapes a literal; underscore and asterisk consume
            # their following alignment/fill character in Excel format codes.
            index += 2
            continue
        if char == "[":
            closing = format_code.find("]", index + 1)
            if closing >= 0:
                index = closing + 1
                continue
        if char == "%":
            return True
        index += 1
    return False


class OOXMLWorkbook:
    """只读、无外部依赖的xlsx基础读取器。

    它只读取单元格值、工作表名称和合并范围，不保存或改写压缩包，因此不会破坏图片、保护和公式。
    """

    def __init__(self, path: Path):
        self.path = Path(path)
        try:
            self.archive = ZipFile(self.path)
        except BadZipFile as exc:
            raise CorruptOOXMLReadError(f"无法打开xlsx文件: {exc}") from exc
        except OSError as exc:
            raise OOXMLReadError(f"无法打开xlsx文件: {exc}") from exc
        try:
            self._shared_strings = self._read_shared_strings()
            self._sheets = self._read_sheet_targets()
        except Exception:
            self.archive.close()
            raise
        self._merged_ranges: dict[str, tuple[str, ...]] = {}

    def __enter__(self) -> "OOXMLWorkbook":
        return self

    def __exit__(self, _type, _value, _trace) -> None:
        self.archive.close()

    def _read_shared_strings(self) -> tuple[str, ...]:
        try:
            xml = self.archive.read("xl/sharedStrings.xml")
            root = ElementTree.fromstring(xml)
        except KeyError:
            return ()
        except (BadZipFile, ElementTree.ParseError) as exc:
            raise CorruptOOXMLReadError(f"工作簿共享字符串无效: {exc}") from exc
        return tuple(_inline_text(node) for node in root.findall(_tag(_MAIN_NS, "si")))

    def _read_sheet_targets(self) -> dict[str, str]:
        try:
            workbook_root = ElementTree.fromstring(self.archive.read("xl/workbook.xml"))
            rel_root = ElementTree.fromstring(self.archive.read("xl/_rels/workbook.xml.rels"))
        except (BadZipFile, KeyError, ElementTree.ParseError) as exc:
            raise CorruptOOXMLReadError(f"工作簿关系结构无效: {exc}") from exc
        relationships = {
            node.attrib.get("Id", ""): node.attrib.get("Target", "")
            for node in rel_root.findall(_tag(_PKG_REL_NS, "Relationship"))
        }
        sheets: dict[str, str] = {}
        for node in workbook_root.findall(f"{{{_MAIN_NS}}}sheets/{{{_MAIN_NS}}}sheet"):
            name = node.attrib.get("name", "")
            rel_id = node.attrib.get(_tag(_REL_NS, "id"), "")
            target = relationships.get(rel_id, "")
            if not name or not target:
                continue
            sheets[name] = worksheet_part_path(target)
        return sheets

    @property
    def sheet_names(self) -> tuple[str, ...]:
        return tuple(self._sheets)

    def merged_ranges(self, sheet_name: str) -> tuple[str, ...]:
        """Return merge references captured while parsing this sheet with rows()."""

        if sheet_name not in self._sheets:
            raise OOXMLReadError(f"工作簿中不存在sheet: {sheet_name}")
        return self._merged_ranges.get(sheet_name, ())

    def _date_and_percentage_style_indexes(
            self) -> tuple[frozenset[int], frozenset[int]]:
        try:
            root = ElementTree.fromstring(self.archive.read("xl/styles.xml"))
        except KeyError:
            return frozenset(), frozenset()
        except (BadZipFile, ElementTree.ParseError) as exc:
            raise CorruptOOXMLReadError(f"工作簿样式结构无效: {exc}") from exc

        formats = {
            int(node.attrib["numFmtId"]): node.attrib.get("formatCode", "")
            for node in root.findall(f"{_tag(_MAIN_NS, 'numFmts')}/{_tag(_MAIN_NS, 'numFmt')}")
            if node.attrib.get("numFmtId", "").isdigit()
        }
        cell_formats = root.find(_tag(_MAIN_NS, "cellXfs"))
        if cell_formats is None:
            return frozenset(), frozenset()
        date_indexes: set[int] = set()
        percentage_indexes: set[int] = set()
        for index, cell_format in enumerate(cell_formats.findall(_tag(_MAIN_NS, "xf"))):
            raw_id = cell_format.attrib.get("numFmtId", "0")
            if not raw_id.isdigit():
                continue
            format_id = int(raw_id)
            if (format_id in _BUILTIN_DATE_FORMAT_IDS
                    or _is_date_format_code(formats.get(format_id, ""))):
                date_indexes.add(index)
            if (format_id in _BUILTIN_PERCENTAGE_FORMAT_IDS
                    or _is_percentage_format_code(formats.get(format_id, ""))):
                percentage_indexes.add(index)
        return frozenset(date_indexes), frozenset(percentage_indexes)

    def _sheet_root(self, sheet_name: str) -> ElementTree.Element:
        target = self._sheets.get(sheet_name)
        if not target:
            raise OOXMLReadError(f"工作簿中不存在sheet: {sheet_name}")
        try:
            return ElementTree.fromstring(self.archive.read(target))
        except (BadZipFile, KeyError, ElementTree.ParseError) as exc:
            raise CorruptOOXMLReadError(f"sheet结构无效({sheet_name}): {exc}") from exc

    def rows_with_metadata(self, sheet_name: str, *, columns: set[str]
                           ) -> tuple[list[list[Any]], dict[str, OOXMLCellMetadata]]:
        """Read values and input types from one worksheet parse, scoped to this call."""
        root = self._sheet_root(sheet_name)
        return self._rows(sheet_name, root), self._metadata(root, columns)

    def rows_with_formula_or_error_cells(self, sheet_name: str) -> tuple[list[list[Any]], set[str]]:
        """Collect only suspect addresses when a reader does not need style metadata."""
        flagged: set[str] = set()
        grid = self._rows(sheet_name, self._sheet_root(sheet_name), flagged)
        return grid, flagged

    def cell_metadata(self, sheet_name: str, *, columns: set[str] | None = None
                      ) -> dict[str, OOXMLCellMetadata]:
        """Expose formula, error, date, and percentage markers beside parsed values.

        `rows()` intentionally returns formula cached values for compatibility with
        its established callers. Adapters that cannot accept cached calculations
        can use this parallel metadata view to reject formula inputs explicitly.
        """

        return self._metadata(self._sheet_root(sheet_name), columns)

    def _metadata(self, root: ElementTree.Element, columns: set[str] | None
                  ) -> dict[str, OOXMLCellMetadata]:
        date_styles, percentage_styles = self._date_and_percentage_style_indexes()
        result: dict[str, OOXMLCellMetadata] = {}
        for cell in root.findall(f"{{{_MAIN_NS}}}sheetData/{{{_MAIN_NS}}}row/{{{_MAIN_NS}}}c"):
            reference = cell.attrib.get("r", "")
            match = re.fullmatch(r"([A-Z]+)[1-9][0-9]*", reference)
            if not match:
                continue
            if columns is not None and match.group(1) not in columns:
                continue
            raw_style = cell.attrib.get("s", "")
            style_index = int(raw_style) if raw_style.isdigit() else None
            raw_value = cell.find(_tag(_MAIN_NS, "v"))
            cell_type = cell.attrib.get("t", "")
            formula = cell.find(_tag(_MAIN_NS, "f"))
            if reference in result:
                raise CorruptOOXMLReadError(f"重复坐标 {reference}，拒绝读取")
            result[reference] = OOXMLCellMetadata(
                cell_type=cell_type,
                style_index=style_index,
                has_formula=formula is not None,
                formula=(formula.text or "") if formula is not None else "",
                raw_value=(raw_value.text or "") if raw_value is not None else "",
                is_date=(cell_type == "d" or
                         (style_index is not None and style_index in date_styles)),
                is_percentage=(style_index is not None
                               and style_index in percentage_styles),
            )
        return result

    def _cell_value(self, cell: ElementTree.Element) -> Any:
        cell_type = cell.attrib.get("t", "")
        value_node = cell.find(_tag(_MAIN_NS, "v"))
        raw = value_node.text or "" if value_node is not None else ""
        if cell_type == "inlineStr":
            inline = cell.find(_tag(_MAIN_NS, "is"))
            return _inline_text(inline) if inline is not None else ""
        if cell_type == "b":
            # Preserve Excel's boolean literals as displayed, including in text
            # fields. Numeric validators must never receive the encoded 1 or 0.
            if raw in {"1", "true"}:
                return "TRUE"
            if raw in {"0", "false"}:
                return "FALSE"
            raise OOXMLReadError(f"单元格{cell.get('r', '')}的布尔值无效：{raw}")
        if cell_type == "s":
            try:
                if not re.fullmatch(r"\+?[0-9]+", raw.strip()):
                    raise ValueError
                return self._shared_strings[int(raw)]
            except (ValueError, IndexError) as exc:
                raise OOXMLReadError(f"单元格{cell.get('r', '')}的共享字符串索引无效：{raw}") from exc
        if cell_type in {"str", "e"}:
            return raw
        return _parse_number(raw)

    def column_values(self, sheet_name: str, column: str) -> dict[int, Any]:
        """Read a fixed column without allocating the rest of the worksheet grid."""
        root = self._sheet_root(sheet_name)
        pattern = re.compile(re.escape(column) + r"([1-9][0-9]*)\Z")
        result = {}
        for cell in root.findall(f"{{{_MAIN_NS}}}sheetData/{{{_MAIN_NS}}}row/{{{_MAIN_NS}}}c"):
            match = pattern.fullmatch(cell.attrib.get("r", ""))
            if match:
                number = int(match.group(1))
                if number in result:
                    raise OOXMLReadError(f"工作表{sheet_name}存在重复坐标{column}{number}")
                result[number] = self._cell_value(cell)
        return result

    def rows(self, sheet_name: str) -> list[list[Any]]:
        return self._rows(sheet_name, self._sheet_root(sheet_name))

    def _rows(self, sheet_name: str, root: ElementTree.Element,
              flagged: set[str] | None = None) -> list[list[Any]]:
        merge_cells = root.find(_tag(_MAIN_NS, "mergeCells"))
        self._merged_ranges[sheet_name] = (
            tuple(node.attrib.get("ref", "")
                  for node in merge_cells.findall(_tag(_MAIN_NS, "mergeCell")))
            if merge_cells is not None else ()
        )
        rows: dict[int, dict[int, Any]] = {}
        max_row = 0
        max_col = 0
        formula_tag = _tag(_MAIN_NS, "f")
        for row_node in root.findall(f"{{{_MAIN_NS}}}sheetData/{{{_MAIN_NS}}}row"):
            raw_row = row_node.get("r", "")
            if not re.fullmatch(r"[1-9][0-9]{0,6}", raw_row) or int(raw_row) > _MAX_ROW:
                raise CorruptOOXMLReadError(f"工作表「{sheet_name}」行号无效：{raw_row}")
            row_number = int(raw_row)
            if row_number - 1 in rows:
                raise CorruptOOXMLReadError(f"工作表「{sheet_name}」重复行号 {row_number}，拒绝读取")
            row_values: dict[int, Any] = {}
            for cell in row_node.findall(_tag(_MAIN_NS, "c")):
                reference = cell.attrib.get("r", "")
                col_index = _checked_column_index(reference, row_number)
                if col_index in row_values:
                    raise CorruptOOXMLReadError(f"工作表「{sheet_name}」重复坐标 {reference}，拒绝读取")
                if flagged is not None and (cell.get("t") == "e" or cell.find(formula_tag) is not None):
                    flagged.add(reference)
                row_values[col_index] = self._cell_value(cell)
                max_col = max(max_col, col_index)
            rows[row_number - 1] = row_values
            max_row = max(max_row, row_number - 1)
        output: list[list[Any]] = []
        for row_index in range(max_row + 1):
            row = rows.get(row_index, {})
            output.append([row.get(col_index, "") for col_index in range(max_col + 1)])
        return output
