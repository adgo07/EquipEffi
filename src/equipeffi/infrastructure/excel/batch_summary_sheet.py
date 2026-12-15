"""在结果包首位加入带内部定位链接的 Application 批次快照。"""
from __future__ import annotations

import posixpath
import re
from xml.dom import minidom
from xml.etree import ElementTree as ET

from ...application.lifecycle.display_time import format_saved_time
from ...application.services.batch_summary_formatter import (
    batch_balance_lines,
    batch_issue_label,
    batch_issue_reason,
    combine_standard_summaries,
)
from .boiler_sheet_contract import column_letter
from .print_layout import printable, print_names

SUMMARY_TITLE = "评价汇总"
SUMMARY_MARKER = "_EQUIPEFFI_BATCH_SUMMARY_V1"
MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
WORKBOOK = "xl/workbook.xml"
RELS = "xl/_rels/workbook.xml.rels"
TYPES = "[Content_Types].xml"


def _sheet_xml(summary, notes_xml):
    styles = {c.get("r"): c.get("s", "0")
              for c in ET.fromstring(notes_xml).iter(f"{{{MAIN}}}c")}
    sheet = ET.Element("worksheet", xmlns=MAIN)
    views = ET.SubElement(sheet, "sheetViews")
    ET.SubElement(views, "sheetView", workbookViewId="0", showGridLines="0")
    cols = ET.SubElement(sheet, "cols")
    for low, high, width in ((1, 1, 30), (2, 2, 18), (3, 7, 16), (8, 24, 12)):
        ET.SubElement(cols, "col", min=str(low), max=str(high), width=str(width), customWidth="1")
    data = ET.SubElement(sheet, "sheetData")
    merges, links = [], []

    def row(values, style=None, span=0, height=18):
        index = len(data) + 1
        node = ET.SubElement(data, "row", r=str(index), ht=str(height), customHeight="1")
        for col, value in enumerate(values, 1):
            if value is None:
                continue
            addr = f"{column_letter(col)}{index}"
            attrs = {"r": addr}
            if style and style in styles:
                attrs["s"] = styles[style]
            cell = ET.SubElement(node, "c", attrs)
            if isinstance(value, int):
                ET.SubElement(cell, "v").text = str(value)
            else:
                cell.set("t", "inlineStr")
                ET.SubElement(ET.SubElement(cell, "is"), "t").text = str(value)
        if span:
            merges.append(f"A{index}:{column_letter(span)}{index}")
        return index

    def title(label, height=26):
        row([label], "A14", span=7, height=height)

    def link(ref, name, address):
        links.append((ref, "'" + name.replace("'", "''") + "'!" + address))

    sheets = [item for item in summary.get("sheets", ()) if item.get("data_row_count")]
    row(["设备能效评价汇总"], "A1", span=7, height=36)
    for line in batch_balance_lines({**summary, "sheets": ()}):
        row([line], "B16", span=7, height=28)
    zero = [s for s in sheets if s.get("concluded_rows", s.get("evaluated_quantity")) == 0]
    for item in zero:
        size = f"{item['data_row_count']} 行"
        if "total_quantity" in item:
            size += f" / {item['total_quantity']} 台"
        idx = row([f"未产出结论 · {item['sheet_name']}（{size}）"], span=7)
        link(f"A{idx}", item["sheet_name"], "A1")
    if summary.get("project_name"):
        idx = row(["企业/项目名称", summary["project_name"]], height=32)
        merges.append(f"B{idx}:G{idx}")
    for label, key in (("输入文件", "source_file_name"), ("批次号", "batch_record_id"),
                       ("处理时间", "processed_at"), ("评价日期", "evaluation_date"),
                       ("软件版本", "app_version")):
        value = summary.get(key, "")
        idx = row([label, format_saved_time(value) if key == "processed_at" else value], height=20)
        merges.append(f"B{idx}:G{idx}")
    for warning in summary.get("lifecycle_warnings", ()):
        row([str(warning)], span=7, height=20)
    title("逐表完成情况")
    row(["设备表 · 点击查看", "数据（行）", "总数（台）", "形成正式结论（台）", "输入错误（台）",
         "未形成正式结论（台）", "执行失败（台）"], "A15", height=32)
    for s in sheets:
        idx = row([s["sheet_name"], *(s.get(key, "未记录") for key in ("data_row_count", "total_quantity",
                   "evaluated_quantity", "input_error_quantity", "unevaluated_quantity", "execution_error_quantity"))], height=19)
        link(f"A{idx}", s["sheet_name"], "A1")
    title("各标准结论分布（台）", height=40)
    standards = combine_standard_summaries(sheets)
    grades = list(dict.fromkeys(label for stats in standards.values()
                                for label in stats.get("conclusion_quantities", {})))
    row(["标准", "总数", "形成结论", *grades], "A15", height=32)
    for code, stats in standards.items():
        dist = stats["conclusion_quantities"]
        row([code or "标准未确定", stats["total_quantity"], stats["evaluated_quantity"],
             *(dist.get(label) for label in grades)])
    if summary.get("issues"):
        title("问题清单 · 点击位置查看原始填写值")
        idx = row(["位置", "字段", "当前值", "允许值或填写要求"], "A15")
        merges.append(f"D{idx}:G{idx}")
    for issue in summary.get("issues", ()):
        name = str(issue.get("sheet_name") or "")
        number = issue.get("row")
        addresses = [cell for cell in issue.get("cells", ()) if re.fullmatch(r"[A-Z]{1,3}[1-9][0-9]*", cell)]
        current_values = issue.get("current_values", ())
        allowed = "、".join(map(str, issue.get("allowed_values", ())))
        for pos, address in enumerate(addresses or [None]):
            value = current_values[pos] if pos < len(current_values) else ""
            label = f"{name}!{address}" if address else f"{name} 第{number}行"
            idx = row([label, issue.get("field_label"), value, allowed], "B16", height=34)
            merges.append(f"D{idx}:G{idx}")
            if name and number:
                link(f"A{idx}", name, address or f"A{number}")
        label = batch_issue_label(issue["kind"]) if issue.get("kind") else "修改提示"
        idx = row([label, batch_issue_reason(issue)], "B16", height=36)
        merges.append(f"B{idx}:G{idx}")
    if summary.get("decision_ranges"):
        title("判定依据 · 软件解释编号（供追溯，非标准条款号）")
        for name, first, last, identifiers in summary["decision_ranges"]:
            span = str(first) if first == last else f"{first}～{last}"
            idx = row([name, f"第{span}行", "、".join(identifiers)])
            merges.append(f"C{idx}:G{idx}")
            link(f"A{idx}", name, f"A{first}")
    if merges:
        group = ET.SubElement(sheet, "mergeCells", count=str(len(merges)))
        for ref in merges:
            ET.SubElement(group, "mergeCell", ref=ref)
    if links:
        group = ET.SubElement(sheet, "hyperlinks")
        for ref, location in links:
            ET.SubElement(group, "hyperlink", ref=ref, location=location)
    return ET.tostring(sheet, encoding="utf-8", xml_declaration=True)


def _element(parent, local):
    tag = (parent.prefix + ":" if parent.prefix else "") + local
    return parent.ownerDocument.createElementNS(parent.namespaceURI, tag)


def summary_parts(parts, summary, notes_xml, print_ranges=None):
    """更新清单和视图；设备表 XML 和原样保留的附件不经 XML 重存。"""
    book = minidom.parseString(parts[WORKBOOK])
    root = book.documentElement
    sheets = root.getElementsByTagNameNS(MAIN, "sheets")[0]
    nodes = sheets.getElementsByTagNameNS(MAIN, "sheet")
    rels = minidom.parseString(parts[RELS])
    targets = {r.getAttribute("Id"): r.getAttribute("Target")
               for r in rels.documentElement.childNodes if r.nodeType == r.ELEMENT_NODE}
    updates = {}
    if nodes[0].getAttribute("name") == SUMMARY_TITLE:
        target = targets[nodes[0].getAttributeNS(REL, "id")]
        part = posixpath.normpath(posixpath.join("xl", target)).lstrip("/")
    else:
        number = 1
        while f"xl/worksheets/sheet{number}.xml" in parts:
            number += 1
        part = f"xl/worksheets/sheet{number}.xml"
        rid = 1
        while f"rId{rid}" in targets:
            rid += 1
        rel_id = f"rId{rid}"
        node = _element(sheets, "sheet")
        node.setAttribute("name", SUMMARY_TITLE)
        node.setAttribute("sheetId", str(max(int(n.getAttribute("sheetId")) for n in nodes) + 1))
        node.setAttribute("xmlns:r", REL)
        node.setAttributeNS(REL, "r:id", rel_id)
        sheets.insertBefore(node, nodes[0])
        names = root.getElementsByTagNameNS(MAIN, "definedNames")[0]
        for n in names.getElementsByTagNameNS(MAIN, "definedName"):
            if n.hasAttribute("localSheetId"):
                n.setAttribute("localSheetId", str(int(n.getAttribute("localSheetId")) + 1))
            if n.getAttribute("name").casefold() == SUMMARY_MARKER.casefold():
                raise ValueError("工作簿已有同名汇总标记，拒绝覆盖")
        marker = _element(names, "definedName")
        marker.setAttribute("name", SUMMARY_MARKER)
        marker.setAttribute("hidden", "1")
        marker.appendChild(book.createTextNode(f"'{SUMMARY_TITLE}'!$A$1"))
        names.appendChild(marker)
        rel_node = _element(rels.documentElement, "Relationship")
        for key, val in (("Id", rel_id), ("Type", REL + "/worksheet"), ("Target", part.removeprefix("xl/"))):
            rel_node.setAttribute(key, val)
        rels.documentElement.appendChild(rel_node)
        updates[RELS] = rels.toxml(encoding="UTF-8")
        types = minidom.parseString(parts[TYPES])
        override = _element(types.documentElement, "Override")
        override.setAttribute("PartName", "/" + part)
        override.setAttribute("ContentType", "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml")
        types.documentElement.appendChild(override)
        updates[TYPES] = types.toxml(encoding="UTF-8")
    for view in root.getElementsByTagNameNS(MAIN, "workbookView"):
        view.setAttribute("activeTab", "0")
        view.setAttribute("firstSheet", "0")
    raw = _sheet_xml(summary, notes_xml)
    data = ET.fromstring(raw).find(f"{{{MAIN}}}sheetData")
    last = column_letter(max(7, max(len(row) for row in data)))
    updates[part] = printable(raw.decode(), last, summary=True).encode()
    ranges = {**(print_ranges or {}), SUMMARY_TITLE: (last, len(data))}
    names = root.getElementsByTagNameNS(MAIN, "definedNames")[0]
    for i, node in enumerate(sheets.getElementsByTagNameNS(MAIN, "sheet")):
        name = node.getAttribute("name")
        if name not in ranges:
            continue
        for key, formula in print_names(name, *ranges[name], summary=name == SUMMARY_TITLE):
            for old in list(names.getElementsByTagNameNS(MAIN, "definedName")):
                if old.getAttribute("name") == key and old.getAttribute("localSheetId") == str(i):
                    names.removeChild(old)
            entry = _element(names, "definedName")
            entry.setAttribute("name", key)
            entry.setAttribute("localSheetId", str(i))
            entry.appendChild(book.createTextNode(formula))
            names.appendChild(entry)
    updates[WORKBOOK] = book.toxml(encoding="UTF-8")
    return updates
