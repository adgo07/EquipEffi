"""Shared OOXML element helpers for workbook maintenance tools."""

from io import BytesIO
from xml.etree import ElementTree as ET


MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
XML_NS = "http://www.w3.org/XML/1998/namespace"


def _tag(local: str) -> str:
    return f"{{{MAIN_NS}}}{local}"


def _read_namespaces(xml: bytes) -> None:
    for _event, pair in ET.iterparse(BytesIO(xml), events=("start-ns",)):
        prefix, uri = pair
        ET.register_namespace(prefix or "", uri)


def _parse_xml(xml: bytes) -> ET.Element:
    _read_namespaces(xml)
    return ET.fromstring(xml)


def _xml_bytes(root: ET.Element) -> bytes:
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _set_inline(cell: ET.Element, value: str) -> None:
    for child in list(cell):
        cell.remove(child)
    cell.attrib["t"] = "inlineStr"
    inline = ET.SubElement(cell, _tag("is"))
    text = ET.SubElement(inline, _tag("t"))
    if value != value.strip():
        text.attrib[f"{{{XML_NS}}}space"] = "preserve"
    text.text = value
