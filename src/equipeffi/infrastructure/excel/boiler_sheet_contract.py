"""锅炉19列载体投影；构建、读取、结构校验共用，不含业务算法。"""
from ...domain.devices.boiler.input_contract import CONTRACT, LEGACY_CATEGORIES


COLUMNS = (
    ("A", "序号", "", None, "convenience"), ("B", "设备名称", "", "device_name", "input"),
    ("C", "型号", "", "model", "input"), ("D", "数量", "台", "quantity", "input"),
    ("E", "安装位置", "", "location", "input"), ("F", "锅炉类别", "", "category_id", "input"),
    ("G", "能源/燃料品种", "", "fuel", "input"), ("H", "额定容量（蒸汽t/h；热水MW）", "", "rated_capacity", "input"),
    ("I", "额定压力", "MPa", "rated_pressure_mpa", "input"),
    ("J", "收到基低位发热量", "kJ/kg", "qnet_kj_kg", "input"), ("K", "干燥无灰基挥发分", "%", "vdaf_pct", "input"),
    ("L", "热效率", "%", "efficiency_pct", "input"),
    ("M", "一级热效率限值", "%", "grade_1", "result"), ("N", "二级热效率限值", "%", "grade_2", "result"),
    ("O", "三级热效率限值（低热值生物质填设计值）", "%", "design_limit_pct", "conditional_input"),
    ("P", "评价结论", "", "conclusion", "result"), ("Q", "铭牌照片", "", "photo", "input"),
    ("R", "填表备注", "", "user_note", "input"), ("S", "自动备注", "", "messages", "result"))
INPUT_COLUMNS = frozenset("BCDEFGHIJKLOQR")
RESULT_COLUMNS = frozenset("MNPS")


def column_letter(number):
    """一基列号→OOXML列名，运行时不依赖openpyxl。"""
    result = ""
    while number:
        number, remainder = divmod(number - 1, 26)
        result = chr(65 + remainder) + result
    return result

# 只调整下载副本。原始 19 列、历史命名区域与已保存结果仍按旧版读取。
ORGANIC_MARKER = "EQUIPEFFI_BOILER_LAYOUT"
ORGANIC_LAYOUT = "organic.v1"
DOWNLOAD_LABELS = {
    "H": "额定容量（蒸汽 t/h，热水和有机热载体热功率 MW）",
    "O": "三级限值（仅换热或低热值生物质填设计热效率）",
}
DOWNLOAD_CATEGORIES = CONTRACT.selectable_categories


def has_organic_layout(header):
    """Reader 在模板身份、表头与配置全部通过校验后识别该下载布局。"""
    return all(len(header) > ord(col) - 65 and str(header[ord(col) - 65]).split("\n")[0].strip() == label
               for col, label in DOWNLOAD_LABELS.items())


def category_row(category, *, organic):
    fields = CONTRACT.visible_fields(category.category_id, historical_workbook=not organic)
    required = ",".join(field.field_id for field in fields if field.required)
    unit = next((field.unit for field in fields if field.field_id == "rated_capacity"), "")
    return category.label, category.category_id, required, unit


def fuel_options(category):
    return tuple(label for _, label in CONTRACT.options(category.category_id, "fuel")) or ("",)


def fuel_column(category):
    """复用原有燃料区域。不得向相邻配置或批次来源列追加燃料数据。"""
    if category in LEGACY_CATEGORIES:
        source = category
    else:
        source = next(c for c in LEGACY_CATEGORIES if fuel_options(c) == fuel_options(category))
    return column_letter(174 + LEGACY_CATEGORIES.index(source))
