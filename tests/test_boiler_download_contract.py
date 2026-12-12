"""有机热载体下载副本与历史锅炉工作簿的契约隔离。"""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import load_workbook

from equipeffi.domain.devices.boiler.input_contract import (
    BY_ID, COALS, CONDENSING_HEATS, CONTRACT, LEGACY_CATEGORIES, ORGANIC_CATEGORIES,
)
from equipeffi.infrastructure.excel.boiler_sheet_contract import ORGANIC_MARKER, has_organic_layout
from equipeffi.infrastructure.excel.template_resource import (
    V69ExtendedTemplateResource, V610ExtendedTemplateResource, validate_v6_template,
)


def validation(sheet, column):
    rule, = [v for v in sheet.data_validations.dataValidation if f"{column}10003" in v]
    return rule


class BoilerDownloadContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.folder = Path(temp.name)
        cls.resource = V610ExtendedTemplateResource()
        cls.blank = cls.resource.download_to(cls.folder / "download.xlsx")

    def test_dropdowns_follow_the_form_and_fuel_contract_without_overwriting_adjacent_config(self):
        with closing(load_workbook(self.blank)) as book, closing(load_workbook(self.resource.template_path)) as original:
            sheet = book["工业锅炉"]
            self.assertEqual(sheet.max_column, 19)
            header = [c.value for c in sheet[3]]
            self.assertTrue(has_organic_layout(header))
            self.assertEqual(header, [c.name for c in next(iter(sheet.tables.values())).tableColumns])
            self.assertIn("热功率 MW", sheet["H3"].value)
            self.assertIn("介质出口压力", validation(sheet, "I").prompt)
            self.assertIn("仅换热", sheet["O3"].value)
            self.assertIn("余热回收", book["模板说明"]["B22"].value)
            self.assertFalse(sheet["O4"].protection.locked)
            self.assertTrue(sheet["S4"].protection.locked)
            config = book["配置"]
            self.assertEqual(book.defined_names[ORGANIC_MARKER].attr_text, '"organic.v1"')
            name = validation(sheet, "F").formula1
            self.assertEqual(list(book.defined_names[name].destinations), [("配置", "$FL$2:$FL$34")])
            self.assertIn("MATCH(F4,EV_BOILER_V67_CATEGORY,0)", validation(sheet, "G").formula1)
            ids = [config[f"FM{i}"].value for i in range(2, 35)]
            self.assertCountEqual(ids, [c.category_id for c in CONTRACT.categories
                                        if c.category_id != "ORGANIC_HEAT_CARRIER"])
            for n, key in enumerate(ids, 1):
                with self.subTest(category=key):
                    self.assertEqual(config[f"FL{n + 1}"].value, BY_ID[key].label)
                    fuels = book.defined_names[f"EV_BOILER_V67_FUEL_{n}"]
                    (target, address), = fuels.destinations
                    self.assertEqual(target, "配置")
                    values = tuple(c.value for row in config[address] for c in row if c.value)
                    self.assertEqual(values, tuple(label for _, label in CONTRACT.options(key, "fuel")))
                    if key in {"organic_recovery_layer_coal", "organic_recovery_fluid_coal"}:
                        self.assertEqual(values, COALS)
                    if key in {"organic_recovery_layer_coal", "organic_recovery_biomass"}:
                        self.assertEqual(config[f"FO{n + 1}"].value, "MW")
                    if key == "organic_only":
                        self.assertIn("design_limit_pct", config[f"FN{n + 1}"].value)
                        self.assertIsNone(config[f"FO{n + 1}"].value)
            for row in original["配置"]["FP1:GY34"]:
                for c in row:
                    self.assertEqual(c.value, config[c.coordinate].value, c.coordinate)
            for col in ("L", "O"):
                rule = validation(sheet, col)
                self.assertEqual(rule.type, "custom")
                self.assertLessEqual(len(rule.formula1), 255)
                for category in ORGANIC_CATEGORIES:
                    expected = (category.heat in CONDENSING_HEATS if col == "L"
                                else category.category_id in {"organic_only", "organic_recovery_biomass"})
                    self.assertEqual(f'"{category.label}"' in rule.formula1, expected)
            self.assertIn("$J4<8374", validation(sheet, "O").formula1)

    def test_tampered_organic_copy_is_rejected(self):
        for target in ("layout", "FO", "G", "L", "O", "H3"):
            with self.subTest(target=target), closing(load_workbook(self.blank)) as book:
                sheet = book["工业锅炉"]
                if target == "layout":
                    del book.defined_names[ORGANIC_MARKER]
                elif target == "FO":
                    book["配置"]["FO23"] = "t/h"
                elif target == "H3":
                    sheet["H3"] = "额定容量（蒸汽t/h；热水MW）"
                else:
                    validation(sheet, target).formula1 = "1"
                path = self.folder / f"tampered-{target}.xlsx"
                book.save(path)
                status = validate_v6_template(path)
                self.assertFalse(status.is_valid)
                self.assertIn("锅炉", status.message)

    def test_original_and_legacy_guided_rules_remain_readable(self):
        for resource in (V69ExtendedTemplateResource(), self.resource):
            self.assertTrue(validate_v6_template(resource.template_path).is_valid)
        with closing(load_workbook(self.resource.template_path)) as book:
            sheet = book["工业锅炉"]
            self.assertFalse(has_organic_layout([c.value for c in sheet[3]]))
            condensing = ",".join(f'$F4="{c.label}"' for c in LEGACY_CATEGORIES if c.heat in CONDENSING_HEATS)
            biomass = ",".join(f'$F4="{c.label}"' for c in LEGACY_CATEGORIES if c.heat == "biomass")
            for col, formula in (
                ("L", f"AND(ISNUMBER(L4),L4>=1,OR(L4<=100,{condensing}))"),
                ("O", f"AND(ISNUMBER(O4),O4>0,OR({biomass}),ISNUMBER($J4),$J4<8374)"),
            ):
                rule = validation(sheet, col)
                rule.type, rule.operator, rule.formula1 = "custom", None, formula
            before = self.folder / "before.xlsx"
            book.save(before)
        status = validate_v6_template(before)
        self.assertTrue(status.is_valid, status.message)
