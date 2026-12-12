"""锅炉显式分类及19列共享输入契约；不从名称猜分类。"""
from dataclasses import dataclass

REVISION = "boiler-input.v1"
ORGANIC_REVISION = "boiler-input.v2"
STANDARD_CODE = "GB 24500-2020"


@dataclass(frozen=True)
class Category:
    category_id: str
    label: str
    form: str | None
    heat: str | None
    basis: str = "LOWER"


LOW_BIOMASS_QNET_LIMIT = 8374
CONDENSING_HEATS = frozenset({"gas_condensing_lower", "gas_condensing_higher"})
CONDENSING_EFFICIENCY_WARNING_PCT = 120


HEATS = (("layer_coal", "层状燃煤"), ("fluid_coal", "流化床燃煤"),
         ("biomass", "生物质"), ("gas", "室燃天然气非冷凝"),
         ("gas_condensing_lower", "室燃天然气冷凝（低位效率）"),
         ("gas_condensing_higher", "室燃天然气冷凝（高位效率）"),
         ("oil", "室燃油"), ("chamber_coal", "室燃煤"), ("electric", "电加热"),
         ("mixed", "混烧／燃料不能唯一归类"))


def _basis(heat):
    return "NOT_APPLICABLE" if heat == "electric" else "HIGHER" if heat == "gas_condensing_higher" else "LOWER"


LEGACY_CATEGORIES = tuple(
    Category(f"{form}_{heat}", f"固定式水介质{label}／{title}", form, heat, _basis(heat))
    for form, label in (("steam", "蒸汽锅炉"), ("hot_water", "热水锅炉"))
    for heat, title in HEATS
) + (
    Category("ORGANIC_HEAT_CARRIER", "有机热载体锅炉（未开放）", None, None),
    Category("OTHER_CATEGORY", "其他类别", None, None),
    Category("UNCERTAIN_CATEGORY", "不确定类别", None, None))
ORGANIC_CATEGORIES = (
    Category("organic_only", "固定式有机热载体锅炉／仅换热", "organic", "design_only", "NOT_APPLICABLE"),
) + tuple(Category(f"organic_recovery_{heat}", f"固定式有机热载体锅炉／余热回收／{title}",
                   "organic", heat, _basis(heat)) for heat, title in HEATS)
CATEGORIES = LEGACY_CATEGORIES + ORGANIC_CATEGORIES
SELECTABLE_CATEGORIES = (
    tuple(c for c in LEGACY_CATEGORIES if c.form is not None) + ORGANIC_CATEGORIES
    + tuple(c for c in LEGACY_CATEGORIES if c.form is None and c.category_id != "ORGANIC_HEAT_CARRIER")
)
BY_ID = {c.category_id: c for c in CATEGORIES}
COALS = ("烟煤Ⅰ类", "烟煤Ⅱ类", "烟煤Ⅲ类", "贫煤", "无烟煤Ⅱ类", "无烟煤Ⅲ类", "褐煤")
COAL_QUALITY_HEATS = frozenset({"layer_coal", "fluid_coal"})
FUEL_LABELS = {"biomass": "生物质", "gas": "天然气", "gas_condensing_lower": "天然气",
               "gas_condensing_higher": "天然气", "oil": "燃油", "chamber_coal": "煤", "electric": "电"}


@dataclass(frozen=True)
class Field:
    field_id: str
    label: str
    unit: str | None = None
    required: bool = False


class BoilerInputContract:
    categories = CATEGORIES
    selectable_categories = SELECTABLE_CATEGORIES

    @staticmethod
    def workbook_categories(revision):
        return SELECTABLE_CATEGORIES if revision == ORGANIC_REVISION else LEGACY_CATEGORIES

    contract_revision = REVISION

    @staticmethod
    def revision_for(category_id):
        category = BY_ID.get(category_id)
        return ORGANIC_REVISION if category and category.form == "organic" else REVISION

    def visible_fields(self, category, values=None, *, historical_workbook=False, include_conditional=False):
        basic = tuple(Field(k, label) for k, label in (("device_name", "设备名称"),
                      ("model", "型号"), ("location", "安装位置"), ("user_note", "备注")))
        c = BY_ID.get(category)
        if c is None or c.form is None:
            return basic
        result = basic
        capacity_required = c.heat != "mixed" and (c.form == "hot_water" or c.heat in {"layer_coal", "biomass"})
        if c.form != "organic" or capacity_required:
            result += (Field("rated_capacity", "额定蒸发量" if c.form == "steam" else "额定热功率",
                             "t/h" if c.form == "steam" else "MW", capacity_required),)
        pressure = {"steam": "额定蒸汽压力", "hot_water": "额定出水压力", "organic": "额定介质出口压力"}
        result += (Field("rated_pressure_mpa", pressure[c.form], "MPa", c.heat != "mixed"),)
        if c.heat == "mixed":
            return result
        if c.heat in COAL_QUALITY_HEATS or historical_workbook and c.heat in FUEL_LABELS:
            result += (Field("fuel", "能源／燃料品种", required=True),)
        if c.heat in COAL_QUALITY_HEATS or c.heat == "biomass":
            result += (Field("qnet_kj_kg", "收到基低位发热量", "kJ/kg", True),)
        if c.heat in COAL_QUALITY_HEATS:
            result += (Field("vdaf_pct", "干燥无灰基挥发分", "%", True),)
        result += (Field("efficiency_pct", "热效率", "%", True),)
        if (include_conditional and c.heat == "biomass") or requires_design_limit(category, (values or {}).get("qnet_kj_kg")):
            label = "设计热效率" if c.form == "organic" else "设计热效率（三级下限）"
            result += (Field("design_limit_pct", label, "%", True),)
        return result

    def options(self, category, field_id):
        c = BY_ID.get(category)
        if field_id != "fuel" or c is None:
            return ()
        labels = COALS if c.heat in COAL_QUALITY_HEATS else (FUEL_LABELS[c.heat],) if c.heat in FUEL_LABELS else ()
        return tuple((s, s) for s in labels)


def is_low_biomass(category, qnet):
    c = BY_ID.get(category)
    if c is None or c.heat != "biomass" or qnet in (None, ""):
        return False
    from .calculator import exact_decimal, PROFILE_ID
    try:
        return exact_decimal(qnet, numeric_profile_id=PROFILE_ID) < LOW_BIOMASS_QNET_LIMIT
    except ValueError:
        return False


def requires_design_limit(category, qnet):
    return category == "organic_only" or is_low_biomass(category, qnet)


CONTRACT = BoilerInputContract()
