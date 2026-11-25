"""从已验证的统一 V6.7 派生全设备模板，保留其他工作表的原始 ZIP 部件。"""
from collections import defaultdict
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import posixpath
import re
import sys
from tempfile import NamedTemporaryFile
from xml.etree import ElementTree as ET
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
from tools.build_v61_transformer_template import _parse_xml, _xml_bytes, _set_inline, _tag, _sheet_target
from equipeffi.infrastructure.excel.template_resource import V67_TEMPLATE_ENTRY, identity_defined_names
from equipeffi.infrastructure.excel.extended_sheets import sheet_fields, profile_sheet, header
from equipeffi.infrastructure.excel.boiler_sheet_contract import column_letter
from equipeffi.composition import create_extended_analysis_service

BOILER_GUIDE = (
    "F列选设备类别，G列选适用燃料，L列填被评价热效率。"
    "低热值生物质锅炉在O列填设计限定值，其余类别的O列由软件回填。"
)
ROUTE_GUIDES = {
    "离心通风机": "表1、2类别填写用途、双吸和进气箱情况及对应机号、压力系数、比转速和通风机效率。外转子类别填写表列尺寸口径和机组效率。",
    "轴流通风机": "按实际用途、进气箱、扩散筒、动叶调节和可逆转情况填写，再录入机号、轮毂比和稳定工作区最高通风机效率。",
    "鼓风机": "透平式填写进口容积流量、排气表压或整机压比及对应效率。罗茨和螺杆填写标准容积流量、升压和容积比能，罗茨另填进口温度。",
    "潜水电泵": "填写结构型式、额定功率和机组效率。井用填电动机额定效率保证值和井用泵规定点效率。其余类别填产品标准的规定机组效率与三级效率扣减值，大中型、污水污物按适用条件填写两项扬程。",
    "热处理设备": "C列先选评价项目。电炉、燃料炉可比单耗填写相应耗能量及折合重量。单位产品能耗填写产品合格重量。温升、升温时间、空炉损耗按各自栏目填报。附录A计算分别选择折合重量或总耗能量。",
    "单元式空调": "填写产品型式。普通风冷单冷填SEER，普通风冷热泵填APF，普通水冷填IPLV，三类均填写名义制冷量。机房和恒温恒湿填AEER，通讯基站填COP。室内机静压按表压力填写。",
    "风管送风式空调": "填写产品型式、室内机静压和名义制冷量。风管机组的风冷单冷、风冷热泵、水冷分别填SEER、APF、IPLV。全新风按大小焓差选型并填EER。",
    "多联式空调": "风冷单冷按名义制冷量填SEER。风冷热泵填APF，至14 000 W还需EERmin。水冷需选择机组功能，水环式填名义制冷量和IPLV(C)，地埋管或地下水式填EER。低温空气源按名义制热量填HSPF及两项COP。小容量风冷单冷和水冷单冷待判级口径确认。",
    "热泵热水机": "填写热源、型式、加热方式、额定制热量和COP。额定制热量达到10 kW且为循环加热时填供泵情况。低温型静态加热不在评价范围。",
    "热泵和冷水机组": "先选实际型式及适用通道。仅分档型式填对应名义制冷量或制热量。水（地）源机组按型式填ACOP或COP，水源高温热泵按已确定的H工况填COPH，直燃和循环供水型填COP，复合式间接蒸发冷却填EER。可判级分支填同口径标称和实测值。蒸汽型和多指标组合暂待口径确认。",
}


def child(parent, tag, **attrs):
    return ET.SubElement(parent, _tag(tag), attrs)


def add_cell(row, col, number, value, style=None):
    cell = child(row, "c", r=f"{col}{number}")
    if style:
        cell.set("s", style)
    _set_inline(cell, value)


def _field_options(field, profiles):
    key = field.get("field_id")
    if key == "category_id":
        return [p["label"] for p in profiles.values()]
    return list(dict.fromkeys(
        option
        for profile in profiles.values()
        for k, label, unit, options in profile["fields"]
        if (k, label, unit) == (key, field["label"], field["unit"])
        for option in options
    ))


def update_sheet(archive, part, sheet_name, fields, profiles, lists, replacements):
    old = _parse_xml(archive.read(part))
    root = ET.Element(_tag("worksheet"))
    cols = child(root, "cols")
    for i, f in enumerate(fields, 1):
        child(cols, "col", min=str(i), max=str(i), width=str(min(52,max(16, len(header(f))*2+3))), customWidth="1")
    data = child(root, "sheetData")
    add_cell(child(data,"row",r="1"), "A", 1, sheet_name)
    category_guide = "本表类别由工作表确定，C列可留空。" if len(profiles) == 1 else "在C列选择设备类别。"
    add_cell(
        child(data, "row", r="2"), "A", 2,
        f"第4行起填写，数量为正整数。{category_guide}按「模板说明」中的本表填写指引录入。"
    )
    row = child(data,"row",r="3")
    old_header = old.find(f".//{_tag('c')}[@r='B3']")
    style = old_header.get("s") if old_header is not None else None
    for f in fields:
        add_cell(row, f["column"], 3, header(f), style)
    dvs = child(root,"dataValidations")
    for f in fields:
        key, col = f["field_id"], f["column"]
        choices = _field_options(f, profiles)
        if key == "quantity" or choices:
            attrs = dict(sqref=f"{col}4:{col}1048576", allowBlank="1", showErrorMessage="1",
                         errorStyle="stop")
            if choices:
                name = f"EV_EXT_{len(lists)+1}"
                lists[name] = choices
                dv = child(dvs,"dataValidation",type="list",**attrs)
                dv.set("error", "请从本列的下拉选项中选择。")
                child(dv,"formula1").text = name
            else:
                attrs["allowBlank"] = "0"
                dv = child(dvs,"dataValidation",type="whole", operator="greaterThan",**attrs)
                dv.set("error", "数量须为大于0的整数。")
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


def _column_number(column):
    index = 0
    for char in column:
        index = index * 26 + ord(char) - ord("A") + 1
    return index


def _cell_column(cell):
    return re.match(r"[A-Z]+", cell.get("r", ""))[0]


def _put_text(row, column, value, *, style=None):
    reference = f"{column}{row.get('r')}"
    for position, cell in enumerate(row):
        if cell.get("r") == reference:
            _set_inline(cell, value)
            return
        if _column_number(_cell_column(cell)) > _column_number(column):
            target = ET.Element(_tag("c"), r=reference)
            if style:
                target.set("s", style)
            _set_inline(target, value)
            row.insert(position, target)
            return
    add_cell(row, column, int(row.get("r")), value, style)


def _rows(root):
    return {int(row.get("r")): row for row in root.find(_tag("sheetData"))}


def _patch_notes(archive, replacements, version, route_guides):
    part = _sheet_target(archive, "注意事项")
    notes = _parse_xml(archive.read(part))
    rows = _rows(notes)
    edits = {
        "A1": f"设备能效分析空白模板 {version} 填写说明",
        "B3": "第4行起填写，每行一种同参数设备。数量填大于0的整数。各工作表按「模板说明」所列指引录入。",
        "B4": "效率栏标有%时，填写百分数点值，例如98%填98。W/W等性能系数按资料中的原值填写。",
        "A5": "工业锅炉",
        "B5": BOILER_GUIDE,
        "B6": "模板有铭牌照片列时，使用桌面版 Excel 的「置于单元格」功能。",
        "B7": "软件按各标准评价，并将结论及说明写入新结果工作簿。",
        "B8": "保留列标题、下拉和单位。不适用的输入栏留空。评价结论与说明由软件回填。",
        "I6": "软件回填",
        "I7": "软件回填",
        "A9": "评价范围",
        "B9": "十五张设备表可提交软件评价。部分型式或指标组合仍待标准口径确认，具体原因随结果回填。",
        "H22": "当前接通固定式水介质蒸汽和热水锅炉的已确认分支。有机热载体锅炉暂待评价。",
        "I22": "按F列类别和G列燃料填写。",
        "H24": "适用标准所列七类机组，候选按型式、工况及已有指标评价。",
        "F26": "2020-11-01",
        "F27": "2020-11-01",
    }
    # Move the 2026 source metadata into the only blower catalog entry.
    for column in "BCDEFGH":
        current = rows[20].find(f"{_tag('c')}[@r='{column}20']")
        correct = deepcopy(rows[29].find(f"{_tag('c')}[@r='{column}29']"))
        correct.set("r", f"{column}20")
        rows[20].insert(list(rows[20]).index(current), correct)
        rows[20].remove(current)
    edits["I20"] = "本模板使用GB 28381-2026。软件提示实施状态，按所选版本正常评价。"
    notes.find(_tag("sheetData")).remove(rows[29])
    for reference, text in edits.items():
        column, number = re.fullmatch(r"([A-Z]+)(\d+)", reference).groups()
        _put_text(rows[int(number)], column, text)
    replacements[part] = _xml_bytes(notes)

    part = _sheet_target(archive, "模板说明")
    notes = _parse_xml(archive.read(part))
    rows = _rows(notes)
    edits = {
        3: ("模板版本", version),
        5: ("数据口径", "按设备出厂资料填写各表所需参数。离心泵的流量、扬程、转速和效率按规定点填写。"),
        7: ("添加设备", "从第4行开始。可在表格末行继续新增记录。"),
        8: ("按类别填写", "新增设备表的填写指引见本页批量处理说明之后。仅有一个设备类别的表，C列可留空。"),
        12: ("使用原表结构", "保持表头、字段单位及顺序，保留原工作簿。软件另存结果与批次说明。"),
        16: ("设备名称", "新增设备表A列可填写设备名称。同类别且同参数的设备可合并为一行。"),
        18: ("枚举", "从所在行适用的下拉列表选值。离心泵的其他类型可选「其他类别」。"),
        19: ("数值", "数量为大于0的整数。其他数值按表头单位与适用类别填写。"),
        22: ("工业锅炉", BOILER_GUIDE),
        23: ("评价结果", "各工作表调用软件按相应标准评价。外部试验结果填写在相应指标列，软件回填评价结论及说明。"),
        24: ("未能评价", "缺资料、标准不适用或口径待确认时，按评价结果中的说明处理。"),
    }
    for number, (label, text) in edits.items():
        _put_text(rows[number], "A", label)
        _put_text(rows[number], "B", text)
    _put_text(rows[1], "A", f"设备能效分析空白模板 {version} 详细说明")
    data = notes.find(_tag("sheetData"))
    merges = notes.find(_tag("mergeCells"))
    title_style = rows[14].find(f"{_tag('c')}[@r='A14']").get("s")
    label_style = rows[22].find(f"{_tag('c')}[@r='A22']").get("s")
    body_style = rows[22].find(f"{_tag('c')}[@r='B22']").get("s")
    title_row = child(data, "row", r="36", ht="24", customHeight="1")
    add_cell(title_row, "A", 36, f"{version} 按设备类别填写指引", title_style)
    child(merges, "mergeCell", ref="A36:H36")
    for number, (name, text) in enumerate(route_guides.items(), 37):
        row = child(data, "row", r=str(number), ht=str(21 * (1 + len(text) // 48)), customHeight="1")
        add_cell(row, "A", number, name, label_style)
        add_cell(row, "B", number, text, body_style)
        child(merges, "mergeCell", ref=f"B{number}:H{number}")
    merges.set("count", str(len(merges)))
    notes.find(_tag("dimension")).set("ref", f"A1:H{36 + len(route_guides)}")
    replacements[part] = _xml_bytes(notes)


def _config_field_rows(sheet, profiles):
    name, standard = sheet["sheet_name"], sheet.get("standard", "GB 24500-2020")
    for field in sheet["fields"]:
        key, label, unit = field.get("field_id", ""), field["label"], field.get("unit", "")
        role = field["role"]
        result = role in {"result", "convenience"}
        choices = _field_options(field, profiles)
        if name == "工业锅炉" and key == "category_id":
            choices = [category["label"] for category in sheet["categories"]]
        if role == "conditional_input":
            requirement = "低热值生物质填写设计限定值，其余由软件回填"
        elif role == "convenience":
            requirement = "模板自动编号"
        elif result:
            requirement = "软件回填"
        elif key == "quantity":
            requirement = "启用的数据行必填"
        elif key == "category_id" and len(profiles) == 1:
            requirement = "可留空，由所在工作表确定类别"
        elif key == "category_id":
            requirement = "启用的数据行必填"
        elif key in {"device_name", "model", "location", "photo", "user_note"}:
            requirement = "选填"
        elif key == "fuel":
            requirement = "按锅炉类别选择适用燃料"
        else:
            requirement = "按类别与工况填写"
        yield (
            name, key, label, "评价结果" if result else "输入及条件字段",
            "整数" if key == "quantity" else "枚举" if choices or key == "fuel" else "按表头", unit,
            "否" if result else "是", requirement,
            "大于0的整数" if key == "quantity" else "列表选值" if choices or key == "fuel" else "",
            "", "", "、".join(choices), "", "", standard,
        )


def _patch_config_fields(config, sheets, groups, route_guides):
    data = config.find(_tag("sheetData"))
    rows = _rows(config)
    # Only the descriptive A:P matrix is replaced. The right side contains
    # named ranges and other worksheets' fixed validation dependencies.
    for number in range(89, 366):
        row = rows[number]
        for cell in list(row):
            if _column_number(_cell_column(cell)) <= 16:
                row.remove(cell)
    current_fields = (
        spec
        for sheet in sheets
        if (name := sheet["sheet_name"]) in groups or name == "工业锅炉"
        for spec in _config_field_rows(sheet, groups.get(name, {}))
    )
    for number, values in enumerate(current_fields, 89):
        if number >= 366:
            raise ValueError("设备字段说明超出配置表预留区域")
        for i, value in enumerate(values, 1):
            if value:
                _put_text(rows[number], column_letter(i), value)

    # Retire only the superseded blower and boiler lists. V6.7 boiler
    # dropdowns use EV_BOILER_V67_* names to the right of these columns.
    retired = {"EV_BLOWER_CATEGORY": "AK", "EV_BOILER_CATEGORY": "AS", "EV_FUEL": "AT"}
    for row in rows.values():
        for cell in list(row):
            if _cell_column(cell) in retired.values():
                row.remove(cell)
    guide_row = max(rows) + 2
    heading = child(data, "row", r=str(guide_row))
    for column, label in zip("ABCD", ("设备表", "设备类别", "对应字段", "按类别填写指引")):
        add_cell(heading, column, guide_row, label)
    for name, profiles in groups.items():
        for profile in profiles.values():
            guide_row += 1
            row = child(data, "row", r=str(guide_row))
            fields = "、".join(label + (f"（{unit}）" if unit else "") for _, label, unit, _ in profile["fields"])
            fixed = "C列可留空。" if len(profiles) == 1 else ""
            for column, value in zip("ABCD", (name, profile["label"], fields, fixed + route_guides[name])):
                add_cell(row, column, guide_row, value)
    return retired


def _check_retired_names(archive, replacements, retired):
    # A dependency in an unmodified sheet or elsewhere blocks retirement.
    pattern = rb"(?<![A-Za-z0-9_])(?:" + b"|".join(s.encode("ascii") for s in retired) + rb")(?![A-Za-z0-9_])"
    for path in archive.namelist():
        if not path.endswith(".xml"):
            continue
        payload = replacements[path] if path in replacements else archive.read(path)
        if re.search(pattern, payload):
            raise ValueError(f"工作簿仍有旧定义名称依赖：{path}")


def _write_complete(path, data):
    # Readers of the current resource must never see a truncated ZIP or JSON.
    with NamedTemporaryFile(dir=path.parent, delete=False) as output:
        candidate = Path(output.name)
    try:
        candidate.write_bytes(data)
        candidate.replace(path)
    finally:
        candidate.unlink(missing_ok=True)


def build(version="V6.8", *, route_guides=None):
    if version not in {"V6.8", "V6.9", "V6.10"}:
        raise ValueError("未知的全设备模板版本")
    resources = ROOT / "src/equipeffi/resources"
    source = resources / "templates" / V67_TEMPLATE_ENTRY["filename"]
    dest = source.with_name(source.name.replace("6_7", version[1:].replace(".", "_")))
    manifest = resources / "TEMPLATE_MANIFEST.json"
    content = json.loads(manifest.read_text(encoding="utf-8"))
    data = BytesIO()
    with ZipFile(source) as archive:
        entry, replacements = _render_parts(archive, source, dest.name, version, route_guides or ROUTE_GUIDES)
        with ZipFile(data, "w") as output:
            for item in archive.infolist():
                output.writestr(item, replacements.get(item.filename, archive.read(item)))
    binary = data.getvalue()
    digest = sha256(binary).hexdigest().upper()
    if version in {"V6.8", "V6.9"}:
        frozen = next(e for e in content["templates"] if e["template_version"] == version)
        if frozen["asset_sha256"] != digest:
            raise ValueError("已冻结模板的字段发生变化，请生成新版本。")
    entry.update(asset_sha256=digest, asset_size_bytes=len(binary))
    content["templates"] = [e for e in content["templates"] if e["template_version"] != version] + [entry]
    _write_complete(dest, binary)
    _write_complete(manifest, (json.dumps(content, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def _render_parts(archive, source, filename, version, route_guides):
    source_hash = sha256(source.read_bytes()).hexdigest().upper()
    if source_hash != V67_TEMPLATE_ENTRY["asset_sha256"].upper():
        raise ValueError("V6.7模板与清单的基线哈希不符")
    groups = defaultdict(dict)
    for key,p in create_extended_analysis_service(with_persistence=False).profiles.items():
        groups[profile_sheet(key,p)][key] = p
    entry = deepcopy(V67_TEMPLATE_ENTRY)
    modified_sheets = [*groups, "注意事项", "模板说明", "配置"]
    entry.update(template_id=f"equipeffi.device-efficiency.{version}", template_version=version,
                 template_contract_revision=f"unified-v6.v{version.split('.')[1]}", filename=filename,
                 generated_by=f"tools/build_v{version[1:].replace('.', '')}_extended_template.py", source_filename=source.name,
                 source_sha256=source_hash, source_size_bytes=source.stat().st_size,
                 authorized_modification=modified_sheets, untouched_sheets=[s["sheet_name"] for s in entry["sheets"]
                 if s["sheet_name"] not in modified_sheets])
    replacements, lists = {}, {}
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
        update_sheet(archive, _sheet_target(archive, name), name, fields, profiles, lists, replacements)

    _patch_notes(archive, replacements, version, route_guides)
    config_part = _sheet_target(archive, "配置")
    config = _parse_xml(archive.read(config_part))
    retired = _patch_config_fields(config, entry["sheets"], groups, route_guides)
    rows = _rows(config)
    workbook = _parse_xml(archive.read("xl/workbook.xml"))
    names = workbook.find(_tag("definedNames"))
    replaced_names = identity_defined_names(V67_TEMPLATE_ENTRY).keys() | retired.keys()
    for node in list(names):
        if node.get("name") in replaced_names:
            names.remove(node)
    for name, value in identity_defined_names(entry).items():
        child(names, "definedName", name=name).text = f'"{value}"'
    for i, (name, choices) in enumerate(lists.items(), 220):
        col = column_letter(i)
        _put_text(rows[1], col, name)
        for j, value in enumerate(choices, 2):
            _put_text(rows[j], col, value)
        child(names, "definedName", name=name).text = f"'配置'!${col}$2:${col}${len(choices)+1}"
    # V6.7 has inherited config cells out of column order. Keep their values
    # and coordinates, but serialize them in numeric order for native editors.
    for row in rows.values():
        row[:] = sorted(row, key=lambda node: (
            _column_number(_cell_column(node)) if node.tag == _tag("c") else 16385
        ))
    config.find(_tag("dimension")).set("ref", f"A1:{column_letter(219 + len(lists))}{max(rows)}")
    replacements[config_part] = _xml_bytes(config)
    replacements["xl/workbook.xml"] = _xml_bytes(workbook)
    _check_retired_names(archive, replacements, retired)
    return entry, replacements


if __name__ == "__main__":
    build()

