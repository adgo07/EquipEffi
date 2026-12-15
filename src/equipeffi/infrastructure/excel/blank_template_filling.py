"""Apply current filling guidance to the trusted V6.10 download copy."""

from copy import deepcopy
import posixpath
import re
from xml.etree import ElementTree as ET

from ...domain.devices.boiler.input_contract import (
    LEGACY_CATEGORIES,
    CONDENSING_EFFICIENCY_WARNING_PCT,
    CONDENSING_HEATS,
    LOW_BIOMASS_QNET_LIMIT,
)
from ...domain.devices.extended.furnace import PRODUCT_ENERGY_KINDS
from .boiler_sheet_contract import (
    DOWNLOAD_CATEGORIES, DOWNLOAD_LABELS, ORGANIC_LAYOUT, ORGANIC_MARKER,
    category_row, column_letter, fuel_column, fuel_options,
)
from .extended_sheets import (
    AXIAL_FLOW_AT_SPECIFIED_HEAD, basic_input_profiles, current_download_contract, download_header, header, is_retained_field,
)
from .worksheet_patch import column_number, split_reference
from .template_resource import MOTOR_POWER_FIELD, MOTOR_POWER_HEADER, TEMPLATE_MANIFEST
from .xml_model import MAIN_NS
from .print_layout import print_names, printable


def _tag(name):
    return f"{{{MAIN_NS}}}{name}"


_LAST_ROW = 1048576
_DOC_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_OPTIONAL = {"device_name", "model", "location", "photo", "fill_note", "user_note"}
_OUTPUT_MESSAGES = {"reason", "messages"}
_COLORS = {
    "必填": "C6E0B4", "按类别填写": "E2F0D9", "选填": "FFF2CC",
    "软件结果": "E7E6E6", "评价结论": "D9EAF7", "评价说明": "F4CCCC",
    "旧表保留": "E7E6E6",
}
_EDITABLE = {"必填", "按类别填写", "选填"}
_EXTENDED_GUIDANCE = {
    "离心通风机": "从风机性能表取同一工况数据。",
    "轴流通风机": "从性能表和选型资料取数。",
    "鼓风机": "从选型资料或检测报告取数。",
    "潜水电泵": "从铭牌、样本或检测报告取数。",
    "热处理设备": "从同批生产统计和检测记录取数。",
    "热泵和冷水机组": "从样本或检测报告取额定工况数据。",
    "热泵热水机": "从铭牌或检测报告取额定工况数据。",
    "风管送风式空调": "从样本或检测报告取额定工况数据。",
    "单元式空调": "从样本或检测报告取额定工况数据。",
    "多联式空调": "从样本或检测报告取同一机组数据。",
}


def boiler_download_rules(*, organic=True):
    """新旧引导版分别校验。旧版完整保留原有的条件输入公式。"""
    categories = DOWNLOAD_CATEGORIES if organic else LEGACY_CATEGORIES
    condensing = ",".join(f'$F4="{c.label}"' for c in categories if c.heat in CONDENSING_HEATS)
    biomass = ",".join(f'$F4="{c.label}"' for c in categories if c.heat == "biomass")
    low = f'OR({biomass}),ISNUMBER($J4),$J4<{LOW_BIOMASS_QNET_LIMIT}'
    if organic:
        only = next(c.label for c in categories if c.category_id == "organic_only")
        low = f'OR($F4="{only}",AND({low}))'
    return {
        "L": f'AND(ISNUMBER(L4),L4>=1,OR(L4<=100,{condensing}))',
        "O": f'AND(ISNUMBER(O4),O4>0,{low})',
    }


def _boiler_dropdowns(config, workbook):
    """只更新锅炉专属 FL:FO 和名称引用，燃料清单仍在原配置区域。"""
    names = workbook.find(_tag("definedNames"))
    existing = {node.get("name"): node for node in names}

    def bind(name, col, count):
        node = existing.get(name)
        if node is None:
            node = ET.SubElement(names, _tag("definedName"), name=name)
        node.text = f"'配置'!${col}$2:${col}${count + 1}"

    marker = ET.SubElement(names, _tag("definedName"), name=ORGANIC_MARKER, hidden="1")
    marker.text = f'"{ORGANIC_LAYOUT}"'
    bind("EV_BOILER_V67_CATEGORY", "FL", len(DOWNLOAD_CATEGORIES))
    bind("EV_BOILER_V67_CATEGORY_IDS", "FM", len(DOWNLOAD_CATEGORIES))
    changes = {"FN1": "锅炉必填字段（条件输入见模板说明）"}
    for i, category in enumerate(DOWNLOAD_CATEGORIES, 1):
        for col, value in zip(("FL", "FM", "FN", "FO"), category_row(category, organic=True)):
            changes[f"{col}{i + 1}"] = value or None
        bind(f"EV_BOILER_V67_FUEL_{i}", fuel_column(category), len(fuel_options(category)))
    _update_text(config, changes)


def _role(sheet, field):
    key = field.get("field_id") or field.get("result_key")
    if is_retained_field(sheet, field):
        return "旧表保留"
    if field["role"] in {"input", "conditional_input"}:
        if key == "quantity" or key in {"category", "category_id"} and len(sheet.get("profiles", ())) != 1:
            return "必填"
        if key in _OPTIONAL or key in {"category_id", MOTOR_POWER_FIELD["field_id"], "fan_peak_input_power_kw"}:
            return "选填"
        return "按类别填写"
    if key == "conclusion" or field["label"] == "能效等级":
        return "评价结论"
    if key in _OUTPUT_MESSAGES or field["label"] == "自动备注":
        return "评价说明"
    return "软件结果"


class _FillingStyles:
    def __init__(self, root):
        self.fills = root.find(_tag("fills"))
        self.formats = root.find(_tag("cellXfs"))
        self.fill_ids = {}
        self.styles = {}
        self.outcome_formats = []
        differentials = ET.Element(_tag("dxfs"))
        successors = {_tag(name) for name in ("tableStyles", "colors", "extLst")}
        position = next((i for i, node in enumerate(root) if node.tag in successors), len(root))
        root.insert(position, differentials)
        for labels, color in (
            (("1级", "一级", "一等"), "C6E0B4"),
            (("2级", "二级", "二等"), "E2F0D9"),
            (("3级", "三级", "三等"), "FFF2CC"),
            (("未达3级", "未达三级", "等外"), "FCE4D6"),
            (("输入错误",), "F4CCCC"),
            (("无法判定", "无法评价", "资料不足", "不适用", "不在范围"), "E7E6E6"),
        ):
            self.outcome_formats.append((labels, str(len(differentials))))
            style = ET.SubElement(differentials, _tag("dxf"))
            fill = ET.SubElement(style, _tag("fill"))
            pattern = ET.SubElement(fill, _tag("patternFill"), patternType="solid")
            ET.SubElement(pattern, _tag("bgColor"), rgb=f"FF{color}")
        differentials.set("count", str(len(differentials)))

    def style(self, base, role=None, *, locked, wrap=False, number_format=None):
        key = (base, role, locked, wrap, number_format)
        if key in self.styles:
            return self.styles[key]
        xf = deepcopy(self.formats[int(base)])
        if role:
            color = _COLORS[role]
            if color not in self.fill_ids:
                self.fill_ids[color] = str(len(self.fills))
                fill = ET.SubElement(self.fills, _tag("fill"))
                pattern = ET.SubElement(fill, _tag("patternFill"), patternType="solid")
                ET.SubElement(pattern, _tag("fgColor"), rgb=f"FF{color}")
                ET.SubElement(pattern, _tag("bgColor"), indexed="64")
                self.fills.set("count", str(len(self.fills)))
            xf.set("fillId", self.fill_ids[color])
            xf.set("applyFill", "1")
        if number_format is not None:
            xf.attrib.update(numFmtId=number_format, applyNumberFormat="1")
        if wrap:
            alignment = xf.find(_tag("alignment"))
            if alignment is None:
                alignment = ET.Element(_tag("alignment"))
                xf.insert(0, alignment)
            alignment.set("wrapText", "1")
            xf.set("applyAlignment", "1")
        protection = xf.find(_tag("protection"))
        if protection is None:
            protection = ET.SubElement(xf, _tag("protection"))
        protection.set("locked", "1" if locked else "0")
        xf.set("applyProtection", "1")
        result = self.styles[key] = str(len(self.formats))
        self.formats.append(xf)
        self.formats.set("count", str(len(self.formats)))
        return result


def _put_text(cell, value):
    for child in list(cell):
        cell.remove(child)
    cell.set("t", "inlineStr")
    inline = ET.SubElement(cell, _tag("is"))
    ET.SubElement(inline, _tag("t")).text = value


def _cells(row):
    return {split_reference(cell.get("r"))[0]: cell for cell in row.findall(_tag("c"))}


def _cell(row, cells, column):
    if column not in cells:
        cells[column] = ET.SubElement(row, _tag("c"), r=f"{column}{row.get('r')}")
    return cells[column]


def _sort_cells(row):
    row[:] = sorted(row, key=lambda cell: column_number(split_reference(cell.get("r"))[0]))


def _sheet_validations(root, sheet, roles):
    container = root.find(_tag("dataValidations"))
    rules = {}
    replaced_columns = {field["column"] for field in sheet["fields"]
                        if field.get("field_id") == AXIAL_FLOW_AT_SPECIFIED_HEAD[0] or field.get("replace_validation")}
    for rule in list(container):
        start = rule.get("sqref").split(":", 1)[0]
        column, _ = split_reference(start)
        if roles.get(column) == "旧表保留" or column in rules or column in replaced_columns:
            container.remove(rule)
            continue
        rule.set("sqref", f"{column}4:{column}{_LAST_ROW}")
        rule.set("showErrorMessage", "1")
        rule.set("errorStyle", "stop")
        rules[column] = rule
    for field in sheet["fields"]:
        if field.get("field_id") == "quantity":
            rules[field["column"]].attrib.update(
                showInputMessage="1", promptTitle="设备数量", prompt="填实际台数，例如 3。",
                errorTitle="请核对数量", error="设备数量必须是大于零的整数，例如 3。",
            )
    if sheet["sheet_id"] == "industrial_boiler":
        formulas = boiler_download_rules()
        for column, formula in formulas.items():
            rule = rules[column]
            rule.set("type", "custom")
            rule.attrib.pop("operator", None)
            rule.find(_tag("formula1")).text = formula
        rules["F"].set("prompt", "有机热载体锅炉须区分仅换热和余热回收。余热回收还需按热源选类别。")
        rules["G"].set("prompt", "层状燃煤和流化床燃煤须选煤种。其他类别可留空。")
        rules["G"].find(_tag("formula1")).text = (
            f'INDIRECT("EV_BOILER_V67_FUEL_"&IFERROR(MATCH(F4,EV_BOILER_V67_CATEGORY,0),{len(DOWNLOAD_CATEGORIES)}))')
        rules["H"].set("prompt", "蒸汽填蒸发量（t/h），热水填热功率（MW）。有机热载体仅余热回收的层状燃煤、生物质填热功率（MW）。")
        rules["I"].set("prompt", "填额定压力（MPa）。蒸汽取蒸汽压力，热水取出水压力，有机热载体取介质出口压力。")
        rules["L"].attrib.update(prompt="填同一工况和热值口径的热效率，例如94.5%填94.5。冷凝锅炉可超过100。",
                                 error="请输入大于等于1的百分数点值，非冷凝锅炉不得超过100。")
        rules["O"].attrib.update(promptTitle="何时填设计热效率",
            prompt=f"有机热载体仅换热，或生物质J列小于{LOW_BIOMASS_QNET_LIMIT}时填正设计值。其他情况留空。变更类别或热值后请重新核对，不沿用旧输出。",
            error="仅换热或低热值生物质锅炉可填正的设计热效率。其余类别由软件回填。")
    if "profiles" in sheet or sheet["sheet_id"] == "motor":
        for field in sheet["fields"]:
            column = field["column"]
            if column in rules or roles[column] not in _EDITABLE or (sheet["sheet_id"] == "motor" and not field.get("new_input")):
                continue
            validation = _extended_validation(field)
            if validation is None:
                continue
            kind, operator, first, second, error = validation
            node = ET.SubElement(container, _tag("dataValidation"), {
                "type": kind, "sqref": f"{column}4:{column}{_LAST_ROW}",
                "allowBlank": "1", "showErrorMessage": "1", "errorStyle": "stop",
                "errorTitle": "核对填报值", "error": error,
            })
            if operator:
                node.set("operator", operator)
            ET.SubElement(node, _tag("formula1")).text = first
            if second is not None:
                ET.SubElement(node, _tag("formula2")).text = second
            rules[column] = node
    container.set("count", str(len(container)))
    return rules


def _extended_validation(field):
    key, unit, column = field["field_id"], field["unit"], field["column"]
    if choices := field.get("choices"):
        if any("," in choice or '"' in choice for choice in choices) or len(",".join(choices)) > 253:
            raise ValueError(f"字段「{field['label']}」的选项需要使用单元格区域。")
        return "list", None, '"' + ",".join(choices) + '"', None, "请从下拉列表选择。"
    if key in _OPTIONAL | {"pump_model", "well_motor_model", "basis_standard_version"}:
        return None
    if key in {"discharge_pressure", "inlet_temperature", "mixed_blade_angle", "pump_sewage_blade_angle",
               "fan_inlet_stagnation_pressure_pa", "fan_outlet_stagnation_pressure_pa"}:
        return "custom", None, f"ISNUMBER({column}4)", None, "请按表头单位填数值。"
    if key == "hub_ratio":
        return "custom", None, f"AND(ISNUMBER({column}4),{column}4>0,{column}4<1)", None, "请输入大于0且小于1的轮毂比。"
    if key == "pump_sewage_stages":
        return "whole", "greaterThan", "0", None, "请填写正整数。"
    if key == "pump_annex_efficiency_correction":
        return "custom", None, f"AND(ISNUMBER({column}4),{column}4>=0,{column}4<100)", None, "请填写0至小于100的百分点。"
    if unit == "%":
        if key == "idle_loss_ratio_percent":
            return "decimal", "greaterThanOrEqual", "0", None, "请填写非负百分数点值，例如25。"
        lower = "0" if key in {"loading_volume", "loading_weight"} else "1"
        if key == "heated_fraction":
            return "custom", None, f"AND(ISNUMBER({column}4),{column}4>0,{column}4<=100)", None, "请输入大于0且不超过100的百分数点值。"
        return "decimal", "between", lower, "100", f"请输入{lower}至100的百分数点值，例如94.5。"
    nonnegative = (key in {"static_pressure_pa", "shell_rise", "door_rise", "idle_power",
                           "loaded_volume_m3", "load_mass_kg"}
                   or key == "electricity" and field["label"] == "统计期实测耗电量")
    if nonnegative:
        return "decimal", "greaterThanOrEqual", "0", None, "请按表头单位填非负数值。"
    return "decimal", "greaterThan", "0", None, "请按表头单位填正数。"


def _device_sheet(root, sheet, styles):
    name = sheet["sheet_name"]
    views = root.find(_tag("sheetViews"))
    if views is None:
        views = ET.Element(_tag("sheetViews"))
        before_views = {_tag("sheetPr"), _tag("dimension")}
        root.insert(next(i for i, node in enumerate(root) if node.tag not in before_views), views)
    view = views.find(_tag("sheetView"))
    if view is None:
        view = ET.SubElement(views, _tag("sheetView"), workbookViewId="0")
    pane = view.find(_tag("pane"))
    if pane is None:
        pane = ET.Element(_tag("pane"))
        view.insert(0, pane)
    frozen_columns = max(1, int(pane.get("xSplit", "0")))
    first_visible = f"{column_letter(frozen_columns + 1)}4"
    pane.attrib.update(xSplit=str(frozen_columns), ySplit="3", topLeftCell=first_visible,
                       activePane="bottomRight", state="frozen")
    for selection in view.findall(_tag("selection")):
        view.remove(selection)
    for area, cell in (("topRight", first_visible[:-1] + "1"), ("bottomLeft", "A4"), ("bottomRight", first_visible)):
        ET.SubElement(view, _tag("selection"), pane=area, activeCell=cell, sqref=cell)
    fields = sheet["fields"]
    roles = {field["column"]: _role(sheet, field) for field in fields}
    cols = root.find(_tag("cols"))
    rows = root.find(_tag("sheetData"))
    if rows.find(f"{_tag('row')}[@r='4']") is None:
        ET.SubElement(rows, _tag("row"), r="4")
    first_data = _cells(rows.find(f"{_tag('row')}[@r='4']"))
    wrap_columns = {f["column"] for f in fields if f["label"] == "评价说明"}
    column_styles = {}
    source_columns = {index: col for col in cols
                      for index in range(int(col.get("min")), int(col.get("max")) + 1)}
    cols[:] = []
    previous_grouped = False
    for field in fields:
        letter = field["column"]
        index = column_number(letter)
        source_column = source_columns.get(index)
        attrs = dict(source_column.attrib) if source_column is not None else {}
        attrs.update(min=str(index), max=str(index))
        col = ET.SubElement(cols, _tag("col"), attrs)
        role = roles[letter]
        first_cell = first_data.get(letter)
        base = first_cell.get("s", "0") if first_cell is not None else col.get("style", "0")
        number_format = "49" if field.get("identity_metadata") else None
        column_styles[letter] = styles.style(base, role, locked=role not in _EDITABLE, wrap=letter in wrap_columns, number_format=number_format)
        if letter in wrap_columns:
            col.attrib.update(width="64", customWidth="1")
        col.set("style", column_styles[letter])
        if role == "旧表保留":
            col.set("hidden", "1")
        elif "profiles" in sheet:
            col.attrib.pop("hidden", None)
        grouped = role == "软件结果" and field["label"] != "序号"
        if grouped:
            col.attrib.update(hidden="1", outlineLevel="1")
        elif previous_grouped:
            col.set("collapsed", "1")
        previous_grouped = grouped
        if field.get("field_id") == AXIAL_FLOW_AT_SPECIFIED_HEAD[0]:
            col.attrib.update(width="18", customWidth="1")
        elif field.get("new_input") or field.get("identity_metadata"):
            col.attrib.update(width="20" if field.get("identity_metadata") else "28", customWidth="1")
        if name == "工业锅炉" and letter in {"F", "H", "O"}:
            col.attrib.update(width="64" if letter == "F" else "33", customWidth="1")
        if "profiles" in sheet and field.get("field_id") == "category_id":
            col.set("width", "30")

    for row in rows:
        number = int(row.get("r"))
        cells = _cells(row)
        if number <= 4:
            for letter in roles:
                _cell(row, cells, letter)
            _sort_cells(row)
        if number == 3:
            row.set("ht", "42")
            row.set("customHeight", "1")
        header_style = cells["C"].get("s", "0") if number == 3 else "0"
        for letter, cell in cells.items():
            role = roles.get(letter)
            base = cell.get("s", header_style)
            if number <= 3:
                cell.set("s", styles.style(base, role if number == 3 else None, locked=True, wrap=number == 3))
            elif role:
                cell.set("s", styles.style(base, role, locked=role not in _EDITABLE, wrap=letter in wrap_columns)
                         if "s" in cell.attrib else column_styles[letter])
                if name == "电动机" and letter in {"N", "O", "P"}:
                    styles.style(base, role, locked=True, number_format="2")

    first_row = rows.find(f"{_tag('row')}[@r='1']")
    for formula in first_row.iter(_tag("f")):
        if formula.text and formula.text.startswith("SUM(Tbl") and formula.text.endswith("[数量])"):
            formula.text = f"SUM(D4:D{_LAST_ROW})"

    protection = root.find(_tag("sheetProtection"))
    if protection is None:
        protection = ET.Element(_tag("sheetProtection"), sheet="1", objects="1", scenarios="1")
        successors = {"autoFilter", "mergeCells", "conditionalFormatting", "dataValidations", "tableParts"}
        position = next(i for i, element in enumerate(root) if element.tag in {_tag(k) for k in successors})
        root.insert(position, protection)
    protection.set("selectUnlockedCells", "0")
    protection.set("selectLockedCells", "0")
    protection.set("autoFilter", "0")
    if name in _EXTENDED_GUIDANCE:
        merges = ET.Element(_tag("mergeCells"), count="2")
        successors = {_tag(key) for key in ("conditionalFormatting", "dataValidations", "tableParts")}
        root.insert(next(i for i, node in enumerate(root) if node.tag in successors), merges)
        for number in (1, 2):
            ET.SubElement(merges, _tag("mergeCell"), ref=f"A{number}:F{number}")
            row = rows.find(f"{_tag('row')}[@r='{number}']")
            row.attrib.update(ht="30", customHeight="1")
            cell = _cells(row)["A"]
            cell.set("s", styles.style(cell.get("s", "0"), locked=True, wrap=True))
    for column, role in roles.items():
        if role != "评价结论":
            continue
        rule_set = ET.Element(_tag("conditionalFormatting"), sqref=f"{column}4:{column}{_LAST_ROW}")
        root.insert(list(root).index(root.find(_tag("dataValidations"))), rule_set)
        for priority, (labels, format_id) in enumerate(styles.outcome_formats, 1):
            rule = ET.SubElement(rule_set, _tag("cfRule"), type="expression", dxfId=format_id,
                                 priority=str(priority))
            matches = ",".join(f'{column}4="{label}"' for label in labels)
            ET.SubElement(rule, _tag("formula")).text = f"OR({matches})"
    return _sheet_validations(root, sheet, roles), roles


def _guidance(download_label):
    boiler = (
        "F选类别。层状燃煤和流化床燃煤在G选煤种。L填额定工况热效率。普通锅炉填1～100，"
        f"冷凝锅炉可超过100，超过{CONDENSING_EFFICIENCY_WARNING_PCT}时核对资料。"
        "有机热载体填额定介质出口压力（I，MPa）。仅换热只核对限定值，余热回收按热源选类别，层状燃煤和生物质还要填额定热功率（H，MW）。"
        f"仅换热或生物质低位发热量低于{LOW_BIOMASS_QNET_LIMIT} kJ/kg时，O填设计热效率。其余情况O留空。有效限定值见S列。"
    )
    return {
        "变压器": {"F2": "从铭牌及随附资料取额定参数。"},
        "电动机": {"F2": "从铭牌或检测报告取额定工况数据。"},
        "空压机": {"F2": "H容积流量选填。K取有效机组比功率。变转速机取有效综合比功率。"},
        "离心泵": {"F2": "按「注意事项」离心泵行，从同一规定点取数。"},
        "工业锅炉": {"F2": "从锅炉铭牌、设计资料或报告取额定工况热效率。"},
        **{name: {"A2": source} for name, source in _EXTENDED_GUIDANCE.items()},
        "注意事项": {
            "B3": "第4行开始填写，数量填正整数。同类别、同参数设备可合填一行，设备台数按各行数量合计。表格填满后在下一行继续。",
            "B4": "普通效率填1～100的数值，例如94.5%填94.5。其他指标按表头单位填写。锅炉见「模板说明」。",
            "B5": "工业锅炉填写见「模板说明」工业锅炉行。",
            "A6": "铭牌照片", "B6": "变压器、电动机、空压机、离心泵和工业锅炉有照片列，可留空。",
            "A7": None, "B7": None,
            "A8": "填写与粘贴", "B8": "保留工作表名称、列标题、单位和下拉选项。只在可填写的列粘贴数值，不适用的输入留空。",
            "A9": "评价范围", "B9": "15张设备表均可提交评价。适用范围见标准库，具体结果见评价说明。",
            "B10": "在全直径或最大直径叶轮、设计基型转速下的最高效率点取流量、扬程、转速和泵效率。\n双吸泵的比转数自动取一半流量，多级泵按单级扬程计算。",
            "A11": "标准目录（实施日期与适用范围见软件标准库）",
            "G3": "各设备表颜色图例", "G4": "每个数据行必填", "H4": "绿色", "I4": "数量与需选择的设备类别",
            "G5": "软件结果", "H5": "浅灰色", "I5": "序号、计算值和限值。旧表兼容列留空。",
            "G6": "评价结论", "H6": "浅蓝色", "G7": "评价说明", "H7": "浅红色",
            "G8": "按类别／项目填写", "H8": "浅绿色", "I8": "所选类别或项目适用时填写",
            "G9": "选填", "H9": "浅黄色", "I9": "设备标识、照片、填表备注等",
        },
        "模板说明": {
            "A1": f"设备能效分析空白模板｜{download_label}",
            "A3": "企业/项目名称（选填）", "B3": None,
            "B4": "建议用 Microsoft Excel（.xlsx，无宏）。WPS 重存后请核对下拉选项和校验。",
            "B5": "先按设备选工作表，再按类别和表头所列工况从设备资料取值。",
            "A6": None, "B6": None,
            "B7": "见「注意事项」填写方法。",
            "B8": "通风机、潜水电泵等表的填法见下方「按设备类别填写指引」。C列只有一个下拉选项时，可留空。",
            "A9": "填写颜色", "B9": "见「注意事项」颜色图例。",
            "A10": None, "B10": None,
            "A11": None, "B11": None,
            "B12": "填写后保存工作簿，在软件「批量评价」中选取文件并核对预检结果。软件自动另存结果工作簿。",
            "B13": "按设备类型选择类别，按标准条件选铁心、热等级、联结组及新能源用途。\n"
                   "10 kV干式配电变压器在630 kVA时填I列阻抗。500 kV油浸式单相三绕组自耦变压器填I、X、Y三项阻抗。损耗以W填写。\n"
                   "非50 Hz或其他不适用型式选「其他类别」。型式不明确选「不确定类别」。",
            "A14": "填写规则", "A15": "项目", "B15": "填写方法",
            "B16": "变压器、电动机、空压机、离心泵和工业锅炉在B列填设备名称，其余表在A列填写。",
            "A17": None, "B17": None,
            "B18": "从本行下拉列表选取资料对应的值。离心泵其他型式可选「其他类别」。",
            "A19": None, "B19": None,
            "B20": "单级单吸／双吸清水泵自动确定吸入方式和级数。管道清水泵和单级石油化工泵级数为1。多级泵须选择吸入方式，级数至少为2。",
            "B21": "GB 18613-2020低压六类包括一般用途或防爆三相异步（单速、封闭自扇冷、N设计、连续工作制S1），电容起动、电容运转、双值电容，以及空调器风扇用电容运转和无刷直流。按适用分支填电压、50 Hz和极数。无刷直流在L列填铭牌最高转速。\n"
                   "GB 30254-2024高压三相笼型适用连续工作制（S1）。F选高压类别，G填3000/3300/6000/10000 V，H填50 Hz，I填冷却IC代码，J填轴输出功率（kW），K填极数，L留空。\n"
                   "GB 30253-2024适用一般用途或防爆、连续工作制的永磁同步电机。异步起动填H列50 Hz和K列极数。变频调速或电梯用填L列额定转速。I列只用于高压类别。\n"
                   "M列填铭牌额定效率。适用类别也可填同一电机、同工况的J轴输出功率和U有功输入功率，由软件计算效率。空调器风扇用无刷直流仍填铭牌效率。不适用字段留空。",
            "B22": boiler,
            "A23": "设备标识", "B23": "扩展表右侧的型号与安装位置可留空。潜水电泵用H列产品型号。",
            "A24": "查看结果", "B24": "各行能效结论及评价说明见结果工作簿的设备表。发现输入错误时，按问题清单定位修改。",
            "A36": "按设备类别填写指引",
            "B37": "C选表1、2或表4。P说明是否单级。G机号与O公称外径选填其一。Q～W取同一效率最高点的外径、转速、风量、压力和密度。T风机压力可用U、V同基准滞止压力替代。已有适用效率填J或L。Y用于补算适用效率，详见下方新增列索引。",
            "B38": "填用途、进气箱、扩散筒、动叶调节、可逆转及最高效率。I机号、N公称外径择一。O选叶轮结构。J填资料轮毂比，或填P、Q同断面直径。子午加速型用轮毂出口断面。",
            "B39": "透平式填进口容积流量、排气表压或整机压比及对应效率。压比可用P、Q同点进排气绝对全压力补算。罗茨和螺杆填标准容积流量、升压及容积比能，罗茨另填进口温度。缺效率或比能时，按设备类别使用下方保证点资料。",
            "B40": "先填C类别、D结构、E额定功率和F机组效率。G填资料已有的规定机组效率。查表补H型号、I规定流量、J规定扬程。\n"
                   "小型泵表内无对应点时补电动机查表资料及叶轮吸入型式。井用泵按资料填写水泵规定点效率与配套电机。\n"
                   "大中型泵可在T选按附录A计算。混流泵表外可用附录A图读泵效率和电机保证值。\n"
                   "大中型轴流泵一、二级用J规定扬程及S规定流量下扬程，三级用I规定流量及P规定扬程下流量。",
            "B41": "C选评价项目。可比单耗填G（电炉，kW·h/t）或J（燃料炉，kgce/t）。按统计量求单耗时，电炉填H、I，燃料炉填I、K～M。H填扣除保护气氛发生装置用电后的总量。缺折合重量时补工件和炉型资料。\n"
                   "单位产品能耗填N～Q（表8炉型按7.1评价）。温升填R、S。空炉升温填V，按需补T、U。空炉损耗填W或X。附录A独立计算见下方索引。",
            "B42": "普通型填室内静压、容量及对应指标。机房及恒温恒湿型填AEER，通讯基站型填COP。可用F制冷量与N总输入功率补算基站COP。",
            "B43": "填型式、室内静压和名义制冷量。风冷单冷填SEER、风冷热泵填APF、水冷填IPLV。全新风按焓差选型并填EER，或用F制冷量与M修正后的输入功率补算。",
            "B44": "风冷单冷名义制冷量≤14 000 W填SEER和EERmin，软件取较低等级。超过时只填SEER。水冷单点指标可用F制冷量与R修正后的输入功率补算。",
            "B45": "填热源、型式、加热方式、额定制热量和COP。可用G制热量与L制热输入功率补算COP。制热量≥10 kW的循环机填供泵情况。低温静态加热不在范围。",
            "B46": "D选型式，H、J、L依次填主指标和适用的两个附加指标。舒适型水冷及蒸发冷却填IPLV，舒适型风冷填CSPF，数据中心专用填ACCOP，以上J均填COPc。\n"
                   "表3地板采暖及散热器填HSPF，风机盘管填APF，J、L填COPdh和COPh。表7标准及大温差型填AEER、EER，复合式填EER。表8填IPLVI、COPI。表6按资料确认名义工况。",
        },
        "配置": {f"D{row}": None for row in range(397, 424)},
    }


def _extend_notes(root):
    rows = root.find(_tag("sheetData"))
    by_number = {int(row.get("r")): row for row in rows}
    for number in (3, 6, 10, 11, 17, 19, *range(27, 35)):
        by_number[number].set("hidden", "1")
    for number, height in {13: 62, 21: 120, 22: 84, 37: 54, 39: 50, 40: 79, 41: 74, 46: 62}.items():
        by_number[number].attrib.update(ht=str(height), customHeight="1")
    root.find(f"{_tag('cols')}/{_tag('col')}[@min='1']").set("width", "21")

    guides = (
        ("蒸汽双效机", "按资料明确的蒸汽档位选型，H填单位制冷量加热源耗量（kg/(kW·h)）。有蒸汽压力时仍需核对档位。"),
        ("新增列索引", None),
        ("离心通风机", "缺效率时，Y填同点叶轮输入功率（表1、2）或电动机输入功率（表4）。缺W密度时，用Z进口绝对滞止压力、AA绝对温度和AB比气体常数补算。缺X修正系数时，用Z、AC等熵指数和叶轮功率补算，表4的叶轮功率另填AD。"),
        ("鼓风机", "缺多变效率填R、S两个能量头。缺整机效率填R多变能量头、T出口质量流量和U机组输入功率。缺T时可用V出口实际流量（m³/s）与W出口密度补算。缺罗茨或螺杆容积比能时，填U机组输入功率及X实际容积流量（m³/min）。"),
        ("潜水电泵", "AK叶轮吸入型式、AL轴流泵安装型式、AM传动形式用于选择适用分支。按附录A补算时，AN～AP取同一最佳效率点的单叶轮流量、单级扬程及泵轴转速。AQ填资料的比转数效率修正量，AR可填附录A图读泵效率。AS用于井用配套电动机型号。"),
        ("热处理设备", "装载资料取同一批次。AX实际装载容积配AY工作空间容积。AZ实际装载重量配BA额定装载重量。只加热工件一部分时，BB单件加热重量与AI单件总重取同一件。"),
        ("附录A耗能", "选「箱式多用炉统计期总耗能量（附录A）」时填写AQ实测耗电量及AR气氛站供气情况。有燃料时填AS计量方式、AT低位发热值、AU统计期燃料耗量。"),
        ("热泵和冷水机组", "P用于名义制冷整机输入功率，配E制冷量。Q用于名义制热整机输入功率，配F制热量。R与S分别填COPdh工况的低温制热量与输入功率，S不含辅助电加热。"),
    )
    merges = root.find(_tag("mergeCells"))
    merges.find(f"{_tag('mergeCell')}[@ref='A36:H36']").set("ref", "B36:H36")
    heading = by_number[36]
    heading.attrib.update(ht="35", customHeight="1")
    _cell(heading, _cells(heading), "B").set("s", _cells(by_number[37])["B"].get("s", "0"))
    _update_text(root, {
        "B36": "空调与热泵可直接填写资料所列能效指标。缺单点指标时，按表头填写同一工况的容量和机组输入功率，由软件计算。综合及季节指标照资料填写。",
    })
    for number, (label, guide) in enumerate(guides, 47):
        exemplar = by_number[36 if guide is None else 37]
        row = deepcopy(exemplar)
        row.set("r", str(number))
        if guide is not None:
            row.set("ht", "44" if len(guide) > 92 else "33")
        for cell in row.findall(_tag("c")):
            column, _ = split_reference(cell.get("r"))
            cell.set("r", f"{column}{number}")
        rows.append(row)
        changes = {f"A{number}": label}
        if guide is not None:
            changes[f"B{number}"] = guide
        _update_text(root, changes)
        ET.SubElement(merges, _tag("mergeCell"), ref=f"A{number}:H{number}" if guide is None else f"B{number}:H{number}")
    merges.set("count", str(len(merges)))
    root.find(_tag("dimension")).set("ref", f"A1:H{number}")


def _compact_standard_catalog(book, root, notices):
    records = [row for row in notices[12:] if len(row) > 6 and isinstance(row[1], str) and row[1].startswith("GB")]
    headings = ("标准编号", "标准名称", "实施状态")
    last = 12 + len(records)
    changes = {f"{column}{number}": None for number in range(12, last + 1) for column in "DEFGHI"}
    changes.update({f"{column}12": title for column, title in zip("ABC", headings)})
    for number, record in enumerate(records, 13):
        changes.update({f"{column}{number}": str(value) for column, value in zip("ABC", (record[1], record[2], record[6]))})
    changes["H14"] = "电动机填写见「模板说明」电动机行。"
    _update_text(root, changes)
    for item in root.find(_tag("cols")):
        if item.get("min") == "2":
            item.set("width", "39")
        elif item.get("min") == "3":
            item.set("width", "17")
    for row in root.find(_tag("sheetData")):
        if 13 <= int(row.get("r")) <= last:
            row.set("ht", "32")

    (table_path, table), = _sheet_tables(book, "注意事项", root)
    table.set("ref", f"A12:C{last}")
    columns = table.find(_tag("tableColumns"))
    columns[:] = list(columns)[:len(headings)]
    columns.set("count", str(len(headings)))
    for item, title in zip(columns, headings):
        item.set("name", title)
    return table_path, table, {
        name: (str(record[1]), str(record[2]))
        for record in records for name in str(record[0]).split("；")
    }


def _update_text(root, changes):
    rows = {int(row.get("r")): row for row in root.find(_tag("sheetData"))}
    for reference, value in changes.items():
        column, number = split_reference(reference)
        if value is None:
            if number in rows and (cell := _cells(rows[number]).get(column)) is not None:
                for child in list(cell):
                    cell.remove(child)
                cell.attrib.pop("t", None)
            continue
        row = rows[number]
        _put_text(_cell(row, _cells(row), column), value)
        _sort_cells(row)


def _profile_prompts(sheet, profiles, validations):
    """Show which device categories use each branch-specific input at the point of entry."""
    if any(key not in profiles for key in sheet["profiles"]):
        return
    categories = [profiles[key] for key in sheet["profiles"]]
    for field in sheet["fields"]:
        rule = validations.get(field["column"])
        if field["role"] != "input" or rule is None or is_retained_field(sheet, field):
            continue
        identity = (field["field_id"], field["label"], field["unit"])
        labels = [category["label"] for category in categories
                  if any(spec[:3] == identity for spec in category["fields"])]
        if labels and len(labels) < len(categories):
            prompt = "适用于" + "、".join(labels) + "。其他类别可跳过此列。"
            if len(prompt) <= 255:
                rule.attrib.update(showInputMessage="1", promptTitle="按类别填报", prompt=prompt)


def _config_dictionary(book, root, config, sheets, metadata, profiles):
    sheet_data = root.find(_tag("sheetData"))
    rows = {int(row.get("r")): row for row in sheet_data}
    tables = {table.get("name"): (path, table) for path, table in _sheet_tables(book, "配置", root)}
    dictionary_path, dictionary_table = tables["FieldDictionary"]
    old_dictionary_end = split_reference(dictionary_table.get("ref").split(":")[1])[1]
    dictionary_end = 1 + sum(len(sheet["fields"]) for sheet in sheets)
    dictionary_table.set("ref", f"A1:P{dictionary_end}")
    profile_headers = {
        name: {header(f): None if is_retained_field(sheet, f) else download_header(sheet, f)
               for f in sheet["fields"] if is_retained_field(sheet, f) or download_header(sheet, f) != header(f)}
        for sheet in sheets if "profiles" in sheet for name in (sheet["sheet_name"],)
    }
    profile_layouts = {
        (sheet["sheet_name"], profiles[key]["label"]): (sheet, profiles[key])
        for sheet in sheets for key in sheet.get("profiles", ()) if key in profiles
    }
    additions_by_sheet = {
        sheet["sheet_name"]: [download_header(sheet, f) for f in sheet["fields"] if f.get("new_input")]
        for sheet in sheets
    }
    changes = {}
    for row in (27, 28, 30, 31):
        column = "CW"
        text = config[row - 1][column_number(column) - 1]
        changes[f"{column}{row}"] = text.replace("，本阶段损耗限值不变。", "，不改变损耗限值。")
    for number, row in enumerate(config, 1):
        if number <= 395 or not row[0] or not isinstance(row[2], str):
            continue
        layout = profile_layouts.get((row[0], row[1]))
        if layout:
            sheet, profile = layout
            headers = {(f["field_id"], f["label"], f["unit"]): download_header(sheet, f)
                       for f in sheet["fields"] if f["role"] == "input" and not is_retained_field(sheet, f)}
            retired = profile.get("legacy_workbook_fields", ())
            displayed = [headers[key, label, unit] for key, label, unit, _ in profile["fields"]
                         if key not in retired and (key, label, unit) in headers]
            changes[f"C{number}"] = "、".join(displayed)
            continue
        displayed = [label for field in row[2].split("、")
                     if (label := profile_headers.get(row[0], {}).get(field, field))]
        displayed.extend(additions_by_sheet.get(row[0], ()))
        changes[f"C{number}"] = "、".join(displayed)
    _update_text(root, changes)
    headings = ("设备表", "列", "字段角色", "显示名称", "编辑权限", "验证类型", "验证条件", "验证参数1", "验证参数2")
    columns = ("JT", "JU", "JV", "JW", "JX", "JY", "JZ", "KA", "KB")
    _update_text(root, {f"{column}1": value for column, value in zip(columns, headings)})
    _update_text(root, {"B1": "字段ID（如有）", "D1": "填写属性"})
    table_columns = dictionary_table.find(_tag("tableColumns"))
    table_columns[1].set("name", "字段ID（如有）")
    table_columns[3].set("name", "填写属性")

    # Export-generated dictionary rows can overrun the first reference table.
    # Move an affected table's original cells before rebuilding the dictionary.
    replacements = {dictionary_path: dictionary_table}
    for table_name in ("CleaningMappings", "UnitMappings"):
        path, table = tables[table_name]
        start, stop = table.get("ref").split(":")
        first_column, first_row = split_reference(start)
        last_column, last_row = split_reference(stop)
        if dictionary_end < first_row:
            continue
        new_start = max(max(rows), dictionary_end) + 3
        for old_number in range(first_row, last_row + 1):
            new_number = new_start + old_number - first_row
            new_row = ET.SubElement(sheet_data, _tag("row"), r=str(new_number))
            rows[new_number] = new_row
            for column, cell in _cells(rows[old_number]).items():
                if column_number(first_column) <= column_number(column) <= column_number(last_column):
                    rows[old_number].remove(cell)
                    cell.set("r", f"{column}{new_number}")
                    new_row.append(cell)
        table.set("ref", f"{first_column}{new_start}:{last_column}{new_start + last_row - first_row}")
        replacements[path] = table

    old_fields = {(row[0], row[1], row[2]): row for row in config[1:old_dictionary_end] if row[0]}
    for number in range(2, max(old_dictionary_end, dictionary_end) + 1):
        for col, cell in _cells(rows[number]).items():
            if column_number(col) <= 16:
                rows[number].remove(cell)

    number = 1
    for sheet in sheets:
        name = sheet["sheet_name"]
        rules, roles = metadata[name]
        for field in sheet["fields"]:
            column = field["column"]
            role = roles[column]
            validation = rules.get(column)
            label = download_header(sheet, field) if "profiles" in sheet else field["label"]
            if name == "工业锅炉":
                label = DOWNLOAD_LABELS.get(column, label)
            kind, operator, first, second = ("", "", "", "") if validation is None else (
                validation.get("type", ""), validation.get("operator", ""),
                validation.findtext(_tag("formula1")) or "", validation.findtext(_tag("formula2")) or "",
            )
            values = (name, column, role, label, "可编辑" if role in _EDITABLE else "锁定",
                      kind, operator, first, second)
            key = field.get("field_id") or field.get("result_key") or field.get("threshold_key") or ""
            conditions = {
                "必填": "启用的数据行必填", "按类别填写": "按类别与工况填写", "选填": "可留空",
                "软件结果": "软件回填", "评价结论": "软件回填", "评价说明": "软件回填",
                "旧表保留": "旧工作簿保留字段",
            }
            condition = conditions[role]
            if field["role"] == "index":
                condition = "序号自动填充"
            if field["role"] == "conditional_input":
                condition = "有机热载体仅换热或低热值生物质锅炉填写设计热效率，其余类别由软件回填"
            if name == "工业锅炉" and key == "fuel":
                condition = "层状燃煤或流化床燃煤须填写具体煤种，其余类别可留空"
            old = old_fields.get((name, key, field["label"]))
            source = tuple(str(value or "") for value in old[14:16]) if old else ("", "")
            data_type = {"whole": "整数", "decimal": "数值", "list": "枚举"}.get(kind, "按表头")
            dictionary = (
                name, key, label, role, data_type, field.get("unit") or "", "是" if role in _EDITABLE else "否",
                condition, f"{kind} {operator}".strip(), first if kind in {"whole", "decimal"} else "", second,
                first if kind == "list" else "", "", "", *source,
            )
            number += 1
            cells = _cells(rows[number])
            for col, value in (*zip("ABCDEFGHIJKLMNOP", dictionary), *zip(columns, values)):
                if value:
                    _put_text(_cell(rows[number], cells, col), value)
            _sort_cells(rows[number])
    dimension = root.find(_tag("dimension"))
    if dimension is not None:
        dimension.set("ref", f"A1:KB{max(rows)}")
    return replacements


def _update_furnace_product_energy_options(config, workbook, validation):
    """Refresh the existing dedicated §7.2 dropdown in the generated copy."""
    name = validation.findtext(_tag("formula1"))
    named_range = next(node for node in workbook.find(_tag("definedNames")) if node.get("name") == name)
    span = re.fullmatch(r"('配置'!|配置!)\$([A-Z]+)\$(\d+):\$\2\$\d+", named_range.text)
    if span is None:
        raise ValueError("热处理单位产品能耗设备类别下拉范围无效。")
    prefix, column, first = span.groups()
    start = int(first)
    stop = start + len(PRODUCT_ENERGY_KINDS) - 1
    _update_text(config, {f"{column}{number}": label
                          for number, label in enumerate(PRODUCT_ENERGY_KINDS, start)})
    named_range.text = f"{prefix}${column}${start}:${column}${stop}"


def _category_dropdowns(config, config_values, workbook, sheets, profiles, metadata):
    """Bind shared columns with differing choices to the category on the same data row."""
    names = workbook.find(_tag("definedNames"))
    next_column = column_number("KC")
    for sheet in sheets:
        if len(sheet.get("profiles", ())) < 2 or any(key not in profiles for key in sheet["profiles"]):
            continue
        rules, _roles = metadata[sheet["sheet_name"]]
        category_field = next(field for field in sheet["fields"] if field.get("field_id") == "category_id")
        category_column = category_field["column"]
        category_name = rules[category_column].findtext(_tag("formula1"))
        category_range = names.find(f"{_tag('definedName')}[@name='{category_name}']").text
        first, last = category_range.split("!")[-1].replace("$", "").split(":")
        letter, start = split_reference(first)
        labels = [config_values[row - 1][column_number(letter) - 1]
                  for row in range(start, split_reference(last)[1] + 1)]
        by_label = {profiles[key]["label"]: profiles[key] for key in sheet["profiles"]}
        for field in sheet["fields"]:
            rule = rules.get(field["column"])
            if rule is None or rule.get("type") != "list" or field is category_field:
                continue
            identity = (field["field_id"], field["label"], field["unit"])
            choices = [next((opts for *spec, opts in by_label[label]["fields"]
                             if tuple(spec) == identity), ()) for label in labels]
            if len({tuple(opts) for opts in choices if opts}) < 2:
                continue
            prefix = f"EV_BY_{sheet['sheet_id'].upper()}_{field['column']}_"
            # MATCH uses the category dropdown's actual order, including in a pasted row.
            for index, options in enumerate([(), *choices]):
                col = column_letter(next_column)
                next_column += 1
                _update_text(config, {f"{col}1": f"{sheet['sheet_name']} · {field['label']}",
                                      **{f"{col}{row}": value for row, value in enumerate(options, 2)}})
                defined = ET.SubElement(names, _tag("definedName"), name=f"{prefix}{index}")
                defined.text = f"'配置'!${col}$2:${col}${max(2, len(options) + 1)}"
            rule.find(_tag("formula1")).text = (
                f'INDIRECT("{prefix}"&IFERROR(MATCH(${category_column}4,{category_name},0),0))')
            rule.attrib.update(showInputMessage="1", promptTitle="按类别选择",
                               prompt="先选本行类别，再从下拉列表选择该类别适用的值。")
    return column_letter(next_column - 1)


def _sheet_tables(book, name, root):
    directory, basename = posixpath.split(book._sheets[name])
    relationships = ET.fromstring(book.archive.read(f"{directory}/_rels/{basename}.rels"))
    targets = {rel.get("Id"): rel.get("Target") for rel in relationships}
    for table_ref in root.findall(f"{_tag('tableParts')}/{_tag('tablePart')}"):
        target = targets[table_ref.get(f"{{{_DOC_REL_NS}}}id")]
        path = target.lstrip("/") if target.startswith("/") else posixpath.normpath(f"{directory}/{target}")
        yield path, ET.fromstring(book.archive.read(path))


def _sync_table_header(book, sheet, root, header_row):
    """Keep Table column names in step with the visible worksheet header."""
    if sheet["sheet_id"] == "industrial_boiler":
        header_row = list(header_row)
        for col, label in DOWNLOAD_LABELS.items():
            index = column_number(col) - 1
            header_row[index] = header_row[index].replace(sheet["fields"][index]["label"], label, 1)
            _update_text(root, {f"{col}3": header_row[index]})
    if sheet["sheet_id"] == "motor":
        header_row = [*header_row, MOTOR_POWER_HEADER]
        _update_text(root, {"U3": MOTOR_POWER_HEADER})
    if "profiles" in sheet:
        target_headers = [download_header(sheet, field) for field in sheet["fields"]]
        changes = {field["column"]: value for field, value in zip(sheet["fields"], target_headers)
                   if column_number(field["column"]) > len(header_row)
                   or value != header_row[column_number(field["column"]) - 1]}
        if changes:
            _update_text(root, {f"{col}3": text for col, text in changes.items()})
        header_row = target_headers
    (table_path, table), = _sheet_tables(book, sheet["sheet_name"], root)
    columns = table.find(_tag("tableColumns"))
    for column, label in zip(columns, header_row):
        column.set("name", label)
    if len(header_row) > len(columns):
        for index, label in enumerate(header_row[len(columns):], len(columns) + 1):
            ET.SubElement(columns, _tag("tableColumn"), id=str(index), name=label)
        columns.set("count", str(len(columns)))
    first, last = table.get("ref").split(":")
    last_row = max(103, split_reference(last)[1])
    bounds = f"{first}:{sheet['fields'][-1]['column']}{last_row}"
    table.set("ref", bounds)
    table.find(_tag("autoFilter")).set("ref", bounds)
    return {table_path: table}


def filling_replacements(book, entry):
    """Build the marked download layout from the frozen source copy."""
    def read(part):
        return ET.fromstring(book.archive.read(part))

    style_part = "xl/styles.xml"
    style_root = read(style_part)
    # Normalize the four font properties in the frozen source to the order
    # emitted by Excel. Keep the font indices and values used by every style.
    font_order = {_tag(tag): index for index, tag in enumerate(("b", "sz", "color", "name"))}
    for font in style_root.find(_tag("fonts")):
        font[:] = sorted(font, key=lambda property: font_order.get(property.tag, len(font_order)))
    style_writer = _FillingStyles(style_root)
    profiles = basic_input_profiles()
    device_sheets = [current_download_contract(sheet, profiles) for sheet in entry["sheets"] if "header_row" in sheet]
    device_sheets = [dict(s, fields=[*s["fields"], MOTOR_POWER_FIELD]) if s["sheet_id"] == "motor" else s
                     for s in device_sheets]
    parts = {sheet["sheet_name"]: read(book._sheets[sheet["sheet_name"]]) for sheet in device_sheets}
    metadata = {sheet["sheet_name"]: _device_sheet(parts[sheet["sheet_name"]], sheet, style_writer)
                for sheet in device_sheets}
    for sheet in device_sheets:
        if sheet.get("profiles"):
            _profile_prompts(sheet, profiles, metadata[sheet["sheet_name"]][0])
    config = book.rows("配置")
    guide = _guidance(entry["download_label"])
    for name, changes in guide.items():
        root = parts.get(name)
        if root is None:
            root = parts[name] = read(book._sheets[name])
        _update_text(root, changes)
    notes = parts["模板说明"]
    project_row = notes.find(f"{_tag('sheetData')}/{_tag('row')}[@r='3']")
    project_row.attrib.update(ht="32", customHeight="1")
    project_row.attrib.pop("hidden", None)
    for letter, cell in _cells(project_row).items():
        if letter != "A":
            cell.set("s", style_writer.style(cell.get("s", "0"), "选填", locked=False, number_format="49"))
    protection = notes.find(_tag("sheetProtection"))
    if protection is not None:
        protection.set("selectUnlockedCells", "0")
    _extend_notes(notes)
    catalog_path, catalog, standards_by_sheet = _compact_standard_catalog(
        book, parts["注意事项"], book.rows("注意事项")
    )

    workbook_part = "xl/workbook.xml"
    workbook = read(workbook_part)
    _boiler_dropdowns(parts["配置"], workbook)
    last_config_column = _category_dropdowns(parts["配置"], config, workbook, device_sheets, profiles, metadata)
    for sheet in device_sheets:
        name = sheet["sheet_name"]
        title = book.rows(name)[0][0]
        if name == "电动机":
            title = "电动机 · GB 18613-2020 / GB 30254-2024 / GB 30253-2024"
        elif name in _EXTENDED_GUIDANCE:
            standard, standard_name = standards_by_sheet[name]
            title = f"{name} - 《{standard_name}》（{standard}）"
        title = re.sub(r"(GB(?:/T)?\s*\d+)—(\d{4})", r"\1-\2", title)
        _update_text(parts[name], {"A1": title})
    config_tables = _config_dictionary(book, parts["配置"], config, device_sheets, metadata, profiles)
    dimension = parts["配置"].find(_tag("dimension"))
    if dimension is not None:
        last = split_reference(dimension.get("ref").split(":")[-1])[1]
        dimension.set("ref", f"A1:{last_config_column}{last}")
    legend = parts["注意事项"]
    notice_rows = legend.find(_tag("sheetData"))
    filling_method = notice_rows.find(f"{_tag('row')}[@r='3']")
    pump_note = notice_rows.find(f"{_tag('row')}[@r='10']")
    pump_note.attrib.update(ht="47", customHeight="1")
    for column in "AB":
        _cells(pump_note)[column].set("s", _cells(filling_method)[column].get("s", "0"))
    merges = legend.find(_tag("mergeCells"))
    ET.SubElement(merges, _tag("mergeCell"), ref="B10:E10")
    merges.set("count", str(len(merges)))
    for number, role in enumerate(("必填", "软件结果", "评价结论", "评价说明", "按类别填写", "选填"), 4):
        row = notice_rows.find(f"{_tag('row')}[@r='{number}']")
        cell = _cells(row)["H"]
        cell.set("s", style_writer.style(cell.get("s", "0"), role, locked=True))

    parts_by_path = {book._sheets[name]: node for name, node in parts.items()}
    parts_by_path[catalog_path] = catalog
    parts_by_path.update(config_tables)
    parts_by_path[style_part] = style_root
    _update_furnace_product_energy_options(parts["配置"], workbook, metadata["热处理设备"][0]["N"])
    marker = TEMPLATE_MANIFEST["identity_markers"]["download_layout_revision"]
    names = workbook.find(_tag("definedNames"))
    layout_name = ET.SubElement(names, _tag("definedName"), name=marker, hidden="1")
    layout_name.text = f'"{entry["download_layout_revision"]}"'
    parts_by_path[workbook_part] = workbook
    for sheet in device_sheets:
        name = sheet["sheet_name"]
        parts_by_path.update(_sync_table_header(book, sheet, parts[name], book.rows(name)[2]))
    ET.register_namespace("", MAIN_NS)
    ET.register_namespace("r", _DOC_REL_NS)
    sheet_ids = {n.get("name"): str(i) for i, n in enumerate(workbook.find(_tag("sheets")))}
    widths = {}
    for sheet in device_sheets:
        name = sheet["sheet_name"]
        last = max((f["column"] for f in sheet["fields"]), key=column_number)
        widths[book._sheets[name]] = last
        for key, formula in print_names(name, last):
            ET.SubElement(names, _tag("definedName"), name=key, localSheetId=sheet_ids[name]).text = formula
    output = {}
    for path, root in parts_by_path.items():
        raw = ET.tostring(root, encoding="utf-8", xml_declaration=True)
        output[path] = printable(raw.decode(), widths[path]).encode() if path in widths else raw
    return output
