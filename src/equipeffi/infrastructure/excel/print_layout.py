"""打印只改变工作表的页面设置及工作簿的局部打印名称。"""
from math import ceil
from xml.etree import ElementTree as ET

from .worksheet_patch import WorksheetPatch, column_number
from .xml_model import EMPTY, MAIN_NS


def print_names(name, last_column, last_row=None, *, summary=False):
    sheet = "'" + name.replace("'", "''") + "'!"
    titles = sheet + ("$1:$1" if summary else "$1:$3," + sheet + "$A:$B")
    yield "_xlnm.Print_Titles", titles
    # 空白模板不设固定行上限，否则新增的行会在打印时消失。
    if last_row:
        yield "_xlnm.Print_Area", f"{sheet}$A$1:${last_column}${last_row}"


def page_edits(patch, last_column, *, summary=False):
    """只替换打印元素，保留工作表的原始数值、样式、前缀和扩展。"""
    root = patch.root
    nodes = {n.local: n for n in root.children if n.is_main_namespace}
    edits = []
    props = nodes.get("sheetPr")
    setup = f'<pageSetUpPr xmlns="{MAIN_NS}" fitToPage="1"/>'
    if props is None:
        edits.append((root.start_content, root.start_content,
                      f'<sheetPr xmlns="{MAIN_NS}">{setup}</sheetPr>'))
    elif props.kind == EMPTY:
        edits.append((props.tag_end - 1, props.end, f">{setup}</{props.qname}>"))
    else:
        old = next((n for n in props.children if n.is_main_namespace and n.local == "pageSetUpPr"), None)
        if old is None:
            pos = patch.xml.rfind("</", props.start, props.end)
            edits.append((pos, pos, setup))
        else:
            fit = old.attribute("fitToPage")
            if fit:
                edits.append((fit.start, fit.end, 'fitToPage="1"'))
            else:
                pos = old.tag_end - int(old.kind == EMPTY)
                edits.append((pos, pos, ' fitToPage="1"'))

    # A3 横排明细按实际列宽分幅，每幅重印身份列，避免 56 列被压成一页。
    width = 0
    if "cols" in nodes:
        for col in nodes["cols"].children:
            if col.is_main_namespace and col.local == "col":
                count = min(int(col.attribute_value("max")), column_number(last_column)) - int(col.attribute_value("min")) + 1
                width += max(0, count) * float(col.attribute_value("width") or 10)
    pages = 1 if summary else max(1, ceil(width / 275))
    options = [
        ("printOptions", dict(horizontalCentered="1", gridLines="0" if summary else "1")),
        ("pageMargins", dict(left="0.32", right="0.32", top="0.55", bottom="0.55", header="0.23", footer="0.23")),
        ("pageSetup", dict(paperSize="9" if summary else "8", orientation="landscape",
                           fitToWidth=str(pages), fitToHeight="0", pageOrder="overThenDown")),
        ("headerFooter", {}),
    ]
    after = {"rowBreaks", "colBreaks", "customProperties", "cellWatches", "ignoredErrors",
             "smartTags", "drawing", "legacyDrawing", "legacyDrawingHF", "drawingHF", "picture",
             "oleObjects", "controls", "webPublishItems", "tableParts", "extLst"}
    pos = next((n.start for n in root.children if n.is_main_namespace and n.local in after),
               patch.xml.rfind("</"))
    for key, attrs in options:
        old = nodes.get(key)
        if old is not None:
            edits.append((old.start, old.end, ""))
        element = ET.Element(key, xmlns=MAIN_NS, **attrs)
        if key == "headerFooter":
            ET.SubElement(element, "oddHeader").text = "&L设备能效分析&C&A"
            ET.SubElement(element, "oddFooter").text = "&L&F&R第 &P 页 / 共 &N 页"
        edits.append((pos, pos, ET.tostring(element, encoding="unicode")))
    return edits


def printable(xml, last_column, *, summary=False):
    patch = WorksheetPatch(xml)
    return patch.apply(page_edits(patch, last_column, summary=summary))
