"""Apply current filling guidance to the trusted V6.10 download copy."""

from copy import deepcopy
import posixpath
import re
from xml.etree import ElementTree as ET

from ...domain.devices.boiler.input_contract import (
    CATEGORIES as BOILER_CATEGORIES,
    CONDENSING_EFFICIENCY_WARNING_PCT,
    CONDENSING_HEATS,
    LOW_BIOMASS_QNET_LIMIT,
)
from ...domain.devices.extended.furnace import PRODUCT_ENERGY_KINDS
from .boiler_sheet_contract import column_letter
from .extended_sheets import (
    AXIAL_FLOW_AT_SPECIFIED_HEAD, basic_input_profiles, current_download_contract, download_header, header, is_retained_field,
)
from .worksheet_patch import column_number, split_reference
from .template_resource import MOTOR_POWER_FIELD, MOTOR_POWER_HEADER, TEMPLATE_MANIFEST
from .xml_model import MAIN_NS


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
_PUMP_GUIDE = (
    "先填C类别、D结构型式、E额定功率、F机组效率。G填资料已有的产品标准规定机组效率；"
    "按表查基准时填型号及规定点I/J，按类别补充对应资料。小型泵缺表内点时补型号、规定流量和扬程、电动机查表资料及叶轮吸入型式。"
    "大中型泵可填资料规定效率，或在T选择按附录A计算，按型式补规定流量、电机和水力资料。"
    "独立混流泵表外可用相应附录A图读泵效率和电机保证值计算。"
    "R为资料引用版次，U:AH为其他适用结构与工况。大中型轴流泵一、二级用J规定扬程及S规定流量下扬程；三级用I规定流量及P规定扬程下流量。"
    "按已选类别填写可用资料，无需组织试验或自行确认试验合格。"
)
_CENTRIFUGAL_FAN_GUIDE = (
    "类别选择表1、2或表4，按资料填写结构和稳定工作区最高效率。请从同一最高效率点取风量、风机压力、"
    "进口密度和主轴转速，并填对应叶尖外径。机号和公称叶轮外径可择一填写。"
    "风机压力可直接填写，或填写进、出口在同一基准下的滞止压力。"
    "压缩性修正系数按已有设备资料填写。已有适用的最高效率可直接填；效率留空时，表1～2可填同一峰值点的叶轮输入功率，表4可填该点的电动机输入功率。"
)
_AXIAL_FAN_GUIDE = (
    "按资料填写用途、进气箱、扩散筒、动叶调节、可逆转和稳定工作区最高效率。"
    "一般型可直接填资料轮毂比，也可按对应断面的叶轮和轮毂直径计算；子午加速型取轮毂出口断面。机号和公称叶轮外径择一填写。"
)
_HEAT_GUIDE = (
    "C选第7章评价项目或附录A计算。G/J录入已有可比单耗（电炉kW·h/t，燃料炉kgce/t）；"
    "用统计量时填写H:I、K:M。H排除保护气氛发生装置用电。已有折合重量填I，缺重量时按相应炉型在AA:AP填写工件资料。"
    "7.2单位产品能耗填N:Q，表8炉型按7.1评价。温升填R:S，空炉升温填V并按需补T:U；"
    "空炉损耗填W功率比或X损耗功率。附录A独立计算从Z列起填写。"
    "适用时按同一批次填实际装载量与对应容量，或按同一工件填加热部分重及单件总重。"
    "只填所选项目需要的资料。"
)
_EXTENDED_GUIDANCE = {
    "离心通风机": ("C列选类别，填写稳定工作区最高效率点。", "从风机性能表取同一工况的效率、风量、压力、密度和转速。"),
    "轴流通风机": ("C列可留空，填写用途、结构及最高效率。", "从性能表取最高效率，从选型资料取轮毂比或对应断面直径。"),
    "鼓风机": ("C列选类别，按表头填该类设备的效率或比功率。", "从铭牌、选型资料或检测报告取对应工况的指标及参数。"),
    "潜水电泵": ("C列选类别，填写结构、额定功率及机组效率。", "从铭牌取产品型号，从样本或检测报告取规定点及机组效率。"),
    "热处理设备": ("C列选评价项目，只填该项目所需的指标。", "从生产统计、电表或检测记录取同批资料，详细分支见「模板说明」。"),
    "热泵和冷水机组": ("C列可留空，D列选机组型式，H、J、L列填适用指标。", "从铭牌、样本或检测报告取额定工况资料，按表头核对单位。"),
    "热泵热水机": ("C列可留空，按机组型式填写额定能效指标。", "从铭牌、样本或检测报告取额定工况的制热量与性能系数。"),
    "风管送风式空调": ("C列可留空，按类别填写额定能效指标。", "从铭牌、样本或检测报告取额定制冷量及相应能效指标。"),
    "单元式空调": ("C列可留空，按机组型式填写额定能效指标。", "从铭牌、样本或检测报告取额定制冷量及相应能效指标。"),
    "多联式空调": ("C列可留空，按机组型式填写对应能效指标。", "从铭牌、样本或检测报告取同一机组的容量和适用能效指标。"),
}


def boiler_download_rules():
    """Use the same category partition and cutoff as boiler input handling."""
    condensing = ",".join(f'$F4="{c.label}"' for c in BOILER_CATEGORIES if c.heat in CONDENSING_HEATS)
    biomass = ",".join(f'$F4="{c.label}"' for c in BOILER_CATEGORIES if c.heat == "biomass")
    return {
        "L": f'AND(ISNUMBER(L4),L4>=1,OR(L4<=100,{condensing}))',
        "O": (f'AND(ISNUMBER(O4),O4>0,OR({biomass}),'
              f'ISNUMBER($J4),$J4<{LOW_BIOMASS_QNET_LIMIT})'),
    }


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

    def style(self, base, role=None, *, locked, header=False, number_format=None):
        key = (base, role, locked, header, number_format)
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
        if header:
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
        rules["L"].set("error", "请输入大于等于1的百分数点值，非冷凝锅炉不得超过100。")
        rules["O"].set("error", "仅低热值生物质锅炉可填设计热效率，填正数。其余类别由软件回填。")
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
        column_styles[letter] = styles.style(base, role, locked=role not in _EDITABLE, number_format=number_format)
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
                cell.set("s", styles.style(base, role if number == 3 else None, locked=True, header=number == 3))
            elif role:
                cell.set("s", styles.style(base, role, locked=role not in _EDITABLE)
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
            cell.set("s", styles.style(cell.get("s", "0"), locked=True, header=True))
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


def _guidance(notes, notices, config, device_sheets, download_label):
    base = "第4行起填，数量为正整数。填至预设表格尾行后直接在下一行继续，输入列的校验和可编辑性已覆盖整列。"
    boiler_fuel = "G列仅层状燃煤或流化床燃煤需要选择具体煤种，其余类别可留空。"
    boiler = (f"F选类别，{boiler_fuel}L填额定工况热效率。普通锅炉填1～100，冷凝锅炉可超过100，"
              f"超过{CONDENSING_EFFICIENCY_WARNING_PCT}由软件提示核对。低热值生物质锅炉填O设计限定值，其余类别O由软件回填。")
    chiller = notes[45][1].replace("按机组型式填标称与实测指标。", "按机组型式在H、J、L列填对应能效指标。")
    chiller += " 蒸汽双效机按资料明确的蒸汽档位选择型式，H列填单位制冷量加热源耗量（kg/(kW·h)）；只有压力读数时不可推定档位。"
    additions = {s["sheet_name"] for s in device_sheets if any(f.get("new_input") for f in s["fields"])}
    pressure_note = "透平式可填写资料所列压比，也可填写同一工况的进、排气绝对全压力（kPa）。"
    point_note = "有资料指标可直接填；按表头提供同一工况的容量和机组输入功率，也可计算相应单点指标。综合、季节指标照资料填写。"
    if "热泵和冷水机组" in additions:
        chiller += point_note
    climate_notes = {
        row[0]: row[1] + point_note for row in notes[41:45] if row[0] in additions
    }
    device_guides = {
        "离心通风机": _CENTRIFUGAL_FAN_GUIDE, "轴流通风机": _AXIAL_FAN_GUIDE,
        "潜水电泵": _PUMP_GUIDE, "热处理设备": _HEAT_GUIDE, "热泵和冷水机组": "C列可留空。" + chiller,
        "鼓风机": notes[38][1] + pressure_note, **climate_notes,
    }
    config_guides = {f"D{i}": device_guides[row[0]] for i, row in enumerate(config, 1)
                     if i > 395 and len(row) >= 4 and row[1] and row[0] in device_guides}
    quick_guides = {name: {"A1": f"{name}｜{entry}", "A2": source}
                    for name, (entry, source) in _EXTENDED_GUIDANCE.items()}
    return {
        "变压器": {"F2": "按类别从铭牌及随附资料取额定电压、容量、损耗或效率。"},
        "电动机": {"F2": "高压电机适用于连续工作制（S1）。M列填写铭牌额定效率时，软件忽略U列。适用类别缺少效率时，J列填轴输出功率，U列填同点电机端额定有功输入功率的固定数值。"},
        "空压机": {"F2": "H容积流量选填。K从性能表或检测报告取有效机组比功率；变转速机取有效综合比功率。"},
        "离心泵": {"F2": "流量、扬程和泵效率请取选型资料中的同一最高效率点"},
        "工业锅炉": {"F2": "从锅炉铭牌、设计资料或报告取额定工况热效率。" + boiler_fuel},
        **quick_guides,
        "注意事项": {
            "B3": base, "B4": "普通效率填1～100的百分数点值，例如94.5。性能系数、比功率和比能按表头单位填写。",
            "B6": "铭牌照片为选填。可在备注中填写照片文件名，以便追溯。",
            "B5": boiler, "G3": "各设备表颜色图例", "G4": "每个数据行必填", "H4": "绿色", "I4": "数量与需选择的设备类别",
            "G5": "软件结果", "H5": "浅灰色", "I5": "序号、计算和标准限值",
            "G6": "评价结论", "H6": "浅蓝色", "G7": "评价说明", "H7": "浅红色",
            "G8": "按类别／项目填写", "H8": "浅绿色", "I8": "所选类别或项目适用时填写",
            "G9": "选填", "H9": "浅黄色", "I9": "设备标识、照片、人工备注等",
            "H14": _motor_guidance(notices[13][7]), "H15": notices[14][7].replace("连续工作制", "连续工作制（S1）"),
            "H24": "按机组型式、工况及对应能效指标评价。",
        },
        "模板说明": {
            "A1": f"设备能效分析空白模板｜{download_label}",
            "B4": "桌面版 WPS 表格或 Microsoft Excel，文件格式为 .xlsx。",
            "B11": "铭牌照片为选填。填写参数即可评价，可用备注关联照片文件名。",
            "B5": "按适用设备类别从设备资料取值。表头列明指标、单位及必要工况。",
            "B7": base, "B9": "绿色为每行必填，浅绿按类别或项目填写，浅黄为选填（含人工备注等）。",
            "B10": "灰色、浅蓝和浅红分别为软件结果、评价结论与评价说明。工业锅炉O列按类别区分输入与输出。",
            "B12": "保留表头、单位及列顺序。粘贴时仅选择填写列并粘贴值。软件另存结果与批次说明。",
            "B17": "普通效率填写1～100的百分数点值，例如95%填95。性能系数等按原单位填写。锅炉按下方专项说明填写。",
            "B21": _motor_guidance(notes[20][1]), "B22": boiler,
            "B23": "设备表顶部提示取数来源。扩展表右侧的型号与安装位置可留空，潜水电泵沿用产品型号列。软件回填评价结论及说明。",
            "B37": _CENTRIFUGAL_FAN_GUIDE, "B38": _AXIAL_FAN_GUIDE,
            "B39": device_guides["鼓风机"],
            **{f"B{number}": climate_notes[row[0]] for number, row in enumerate(notes[41:45], 42)
               if row[0] in climate_notes},
            "B40": _PUMP_GUIDE, "B41": _HEAT_GUIDE, "B46": chiller,
        },
        "配置": config_guides | {"FN1": "锅炉历史模板必填字段"},
    }


def _motor_guidance(text):
    return text.replace("高压三相笼型异步电动机候选已实现，待验收；",
                        "高压三相笼型异步电动机适用于连续工作制（S1）；").replace(
                            "M额定效率1～100", "M填铭牌额定效率1～100") + " 适用类别的M列可留空，由J列额定轴输出功率与U列同工况额定有功输入功率计算。U列取同一电机边界；空调器风扇用无刷直流电动机仍填铭牌效率。"


def _update_text(root, changes):
    rows = {int(row.get("r")): row for row in root.find(_tag("sheetData"))}
    for reference, value in changes.items():
        column, number = split_reference(reference)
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


def _config_dictionary(root, config, sheets, metadata, profiles):
    rows = {int(row.get("r")): row for row in root.find(_tag("sheetData"))}
    profile_headers = {
        name: {header(f): None if is_retained_field(sheet, f) else download_header(sheet, f)
               for f in sheet["fields"] if download_header(sheet, f) != header(f)}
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
    dimension = root.find(_tag("dimension"))
    if dimension is not None:
        dimension.set("ref", f"A1:KB{max(rows)}")
    _update_text(root, {f"{column}1": value for column, value in zip(columns, headings)})
    # Keep the named enum ranges and the historical cleaning/unit tables in
    # place. Only the field dictionary is rebuilt for the current layout.
    old_fields = {(row[0], row[1], row[2]): row for row in config[1:363] if row[0]}
    for number in range(2, 364):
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
            kind, operator, first, second = ("", "", "", "") if validation is None else (
                validation.get("type", ""), validation.get("operator", ""),
                validation.findtext(_tag("formula1")) or "", validation.findtext(_tag("formula2")) or "",
            )
            values = (name, column, role, label, "可编辑" if role in _EDITABLE else "锁定",
                      kind, operator, first, second)
            key = field.get("field_id") or field.get("result_key") or field.get("threshold_key") or ""
            conditions = {
                "必填": "启用的数据行必填", "按类别填写": "按类别与工况填写", "选填": "可留空",
                "软件结果": "序号自动填充或软件回填", "评价结论": "软件回填", "评价说明": "软件回填",
                "旧表保留": "旧工作簿保留字段",
            }
            condition = conditions[role]
            if field["role"] == "conditional_input":
                condition = "低热值生物质锅炉填写设计限定值，其余类别由软件回填"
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


def _sync_table_header(book, sheet, root, header_row):
    """Keep Table column names in step with the visible worksheet header."""
    name = sheet["sheet_name"]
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
    path = book._sheets[name]
    directory, basename = posixpath.split(path)
    relationships = ET.fromstring(book.archive.read(f"{directory}/_rels/{basename}.rels"))
    table_rel = root.find(f"{_tag('tableParts')}/{_tag('tablePart')}").get(f"{{{_DOC_REL_NS}}}id")
    target = next(rel.get("Target") for rel in relationships if rel.get("Id") == table_rel)
    table_path = target.lstrip("/") if target.startswith("/") else posixpath.normpath(f"{directory}/{target}")
    table = ET.fromstring(book.archive.read(table_path))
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
    guide = _guidance(book.rows("模板说明"), book.rows("注意事项"), config, device_sheets,
                      entry["download_label"])
    for name, changes in guide.items():
        root = parts.get(name)
        if root is None:
            root = parts[name] = read(book._sheets[name])
        _update_text(root, changes)

    workbook_part = "xl/workbook.xml"
    workbook = read(workbook_part)
    last_config_column = _category_dropdowns(parts["配置"], config, workbook, device_sheets, profiles, metadata)
    for sheet in device_sheets:
        name = sheet["sheet_name"]
        title = guide.get(name, {}).get("A1", book.rows(name)[0][0])
        _update_text(parts[name], {"A1": title + "　｜　绿色填报 · 黄色选填 · 蓝色结论"})
    _config_dictionary(parts["配置"], config, device_sheets, metadata, profiles)
    dimension = parts["配置"].find(_tag("dimension"))
    if dimension is not None:
        last = split_reference(dimension.get("ref").split(":")[-1])[1]
        dimension.set("ref", f"A1:{last_config_column}{last}")
    legend = parts["注意事项"]
    for number, role in enumerate(("必填", "软件结果", "评价结论", "评价说明", "按类别填写", "选填"), 4):
        row = legend.find(f"{_tag('sheetData')}/{_tag('row')}[@r='{number}']")
        cell = _cells(row)["H"]
        cell.set("s", style_writer.style(cell.get("s", "0"), role, locked=True))

    parts_by_path = {book._sheets[name]: node for name, node in parts.items()}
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
    return {path: ET.tostring(root, encoding="utf-8", xml_declaration=True)
            for path, root in parts_by_path.items()}
