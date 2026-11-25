"""从已验证的统一 V6.7 派生全设备模板，保留其他工作表的原始 ZIP 部件。"""
from collections import defaultdict
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import posixpath
import sys
from xml.etree import ElementTree as ET
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
from tools.build_v61_transformer_template import _parse_xml, _xml_bytes, _set_inline, _tag, _sheet_target
from equipeffi.infrastructure.excel.template_resource import V67_TEMPLATE_ENTRY, identity_defined_names
from equipeffi.infrastructure.excel.extended_sheets import sheet_fields, profile_sheet, header
from equipeffi.infrastructure.excel.boiler_sheet_contract import column_letter
from equipeffi.composition import create_extended_analysis_service


def child(parent, tag, **attrs):
    return ET.SubElement(parent, _tag(tag), attrs)


def add_cell(row, col, number, value, style=None):
    cell = child(row, "c", r=f"{col}{number}")
    if style:
        cell.set("s", style)
    _set_inline(cell, value)


def update_sheet(archive, part, sheet_name, fields, profiles, lists, replacements):
    old = _parse_xml(archive.read(part))
    root = ET.Element(_tag("worksheet"))
    cols = child(root, "cols")
    for i, f in enumerate(fields, 1):
        child(cols, "col", min=str(i), max=str(i), width=str(min(52,max(16, len(header(f))*2+3))), customWidth="1")
    data = child(root, "sheetData")
    add_cell(child(data,"row",r="1"), "A", 1, sheet_name)
    add_cell(child(data,"row",r="2"), "A", 2, "每行一种设备。先选类别，按该类别填写相应参数。数量为正整数。")
    row = child(data,"row",r="3")
    old_header = old.find(f".//{_tag('c')}[@r='B3']")
    style = old_header.get("s") if old_header is not None else None
    for f in fields:
        add_cell(row, f["column"], 3, header(f), style)
    dvs = child(root,"dataValidations")
    for f in fields:
        key, col = f["field_id"], f["column"]
        choices = []
        if key == "category_id":
            choices = [p["label"] for p in profiles.values()]
        else:
            for profile in profiles.values():
                for k,l,u,opts in profile["fields"]:
                    if (key,f["label"],f["unit"]) == (k,l,u):
                        choices.extend(opts)
        choices = list(dict.fromkeys(choices))
        if key == "quantity" or choices:
            attrs = dict(sqref=f"{col}4:{col}1048576", allowBlank="1", showErrorMessage="1")
            if choices:
                name = f"EV_EXT_{len(lists)+1}"
                lists[name] = choices
                dv = child(dvs,"dataValidation",type="list",**attrs)
                child(dv,"formula1").text = name
            else:
                dv = child(dvs,"dataValidation",type="whole", operator="greaterThan",**attrs)
                child(dv,"formula1").text = "0"
    dvs.set("count",str(len(dvs)))
    tables = old.find(_tag("tableParts"))
    if tables is not None:
        root.append(tables)
        rel = posixpath.join(posixpath.dirname(part), "_rels",posixpath.basename(part)+".rels")
        for item in _parse_xml(archive.read(rel)):
            if not item.get("Type","").endswith("/table"):
                continue
            target = item.get("Target")
            path = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join(posixpath.dirname(part),target))
            table = _parse_xml(archive.read(path))
            span = "A3:"+fields[-1]["column"]+"4"
            table.set("ref",span)
            auto = table.find(_tag("autoFilter"))
            if auto is not None:
                auto.set("ref",span)
            columns = table.find(_tag("tableColumns"))
            columns.clear()
            columns.set("count",str(len(fields)))
            for i,f in enumerate(fields,1):
                child(columns,"tableColumn",id=str(i),name=header(f))
            replacements[path] = _xml_bytes(table)
    replacements[part] = _xml_bytes(root)


def build():
    resources = ROOT / "src/equipeffi/resources"
    source = resources / "templates" / V67_TEMPLATE_ENTRY["filename"]
    assert sha256(source.read_bytes()).hexdigest().upper() == V67_TEMPLATE_ENTRY["asset_sha256"].upper()
    dest = source.with_name(source.name.replace("6_7","6_8"))
    groups = defaultdict(dict)
    for key,p in create_extended_analysis_service(with_persistence=False).profiles.items():
        groups[profile_sheet(key,p)][key] = p
    entry = deepcopy(V67_TEMPLATE_ENTRY)
    entry.update(template_id="equipeffi.device-efficiency.V6.8", template_version="V6.8",
                 template_contract_revision="unified-v6.v8", filename=dest.name,
                 generated_by="tools/build_v68_extended_template.py", source_filename=source.name,
                 source_sha256=sha256(source.read_bytes()).hexdigest().upper(), source_size_bytes=source.stat().st_size,
                 authorized_modification=list(groups), untouched_sheets=[s["sheet_name"] for s in entry["sheets"]
                 if s["sheet_name"] not in groups and s["sheet_name"] != "配置"])
    replacements, lists = {}, {}
    with ZipFile(source) as archive:
        for sheet in entry["sheets"]:
            name = sheet["sheet_name"]
            if name not in groups:
                continue
            profiles = groups[name]
            fields = sheet_fields(profiles)
            if len(set(header(f) for f in fields)) != len(fields):
                raise ValueError(f"{name}存在重名列")
            sheet.update(status="CONNECTED", standard=next(iter(profiles.values()))["standard"], header_row=3,
                         contract_revision="extended-input.v1", fields=fields, profiles=list(profiles))
            update_sheet(archive, _sheet_target(archive,name), name, fields, profiles, lists, replacements)
        config_part = _sheet_target(archive,"配置")
        config = _parse_xml(archive.read(config_part))
        data = config.find(_tag("sheetData"))
        rows = {int(r.get("r")):r for r in data}
        workbook = _parse_xml(archive.read("xl/workbook.xml"))
        names = workbook.find(_tag("definedNames"))
        for n in list(names):
            if n.get("name") in identity_defined_names(V67_TEMPLATE_ENTRY):
                names.remove(n)
        for name,val in identity_defined_names(entry).items():
            child(names,"definedName",name=name).text = f'"{val}"'
        for i,(name, choices) in enumerate(lists.items(),220):
            col = column_letter(i)
            for j,val in enumerate(choices,2):
                if j not in rows:
                    rows[j] = child(data,"row",r=str(j))
                add_cell(rows[j],col,j,val)
            child(names,"definedName",name=name).text = f"'配置'!${col}$2:${col}${len(choices)+1}"
        replacements[config_part] = _xml_bytes(config)
        replacements["xl/workbook.xml"] = _xml_bytes(workbook)
        with ZipFile(dest,"w") as output:
            for item in archive.infolist():
                output.writestr(item,replacements.get(item.filename,archive.read(item)))
    entry.update(asset_sha256=sha256(dest.read_bytes()).hexdigest().upper(),asset_size_bytes=dest.stat().st_size)
    manifest = resources / "TEMPLATE_MANIFEST.json"
    content = json.loads(manifest.read_text(encoding="utf-8"))
    content["templates"] = [e for e in content["templates"] if e["template_version"] != "V6.8"]+[entry]
    manifest.write_text(json.dumps(content,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")


if __name__ == "__main__":
    build()

