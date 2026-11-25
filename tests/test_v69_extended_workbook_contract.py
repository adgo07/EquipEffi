"""Verify the V6.10 extended-sheet contract in the generated Excel asset."""

from collections import defaultdict
from contextlib import closing
from decimal import Decimal
import unittest

from openpyxl import load_workbook
from openpyxl.utils.cell import get_column_letter, range_boundaries

from equipeffi.composition import create_extended_analysis_service
from equipeffi.infrastructure.excel.extended_sheets import profile_sheet
from equipeffi.infrastructure.excel.template_resource import V610ExtendedTemplateResource


LAST_EXCEL_ROW = 1_048_576
EXPECTED_SHEETS = {
    "离心通风机": "GB 19761-2020",
    "轴流通风机": "GB 19761-2020",
    "鼓风机": "GB 28381-2026",
    "潜水电泵": "GB 32030-2022",
    "热处理设备": "GB/T 36561-2018",
    "单元式空调": "GB 19576-2019",
    "风管送风式空调": "GB 37479-2019",
    "多联式空调": "GB 21454-2021",
    "热泵热水机": "GB 29541-2013",
    "热泵和冷水机组": "GB 19577-2024",
}


def application_fields(profiles):
    columns = {
        ("device_name", "设备名称", ""): [],
        ("quantity", "数量", "台"): [],
        ("category_id", "类别", ""): [profile["label"] for profile in profiles],
    }
    for profile in profiles:
        for key, label, unit, choices in profile["fields"]:
            options = columns.setdefault((key, label, unit), [])
            options.extend(choice for choice in choices if choice not in options)
    columns.update({("conclusion", "评价结论", ""): [], ("reason", "评价说明", ""): []})
    return columns


def choices_from_workbook(check, workbook, sheet, formula):
    name = formula.removeprefix("=")
    target = sheet.defined_names.get(name)
    if target is None:
        target = workbook.defined_names.get(name)
    check.assertIsNotNone(target, f"{sheet.title}: 缺少下拉名称 {name}")
    locations = tuple(target.destinations)
    check.assertEqual(len(locations), 1, (sheet.title, name))
    config_sheet, cells = locations[0]
    check.assertEqual(config_sheet, "配置", name)
    min_col, min_row, max_col, max_row = range_boundaries(cells)
    check.assertEqual(min_col, max_col, (sheet.title, name))
    return [workbook[config_sheet].cell(row, min_col).value for row in range(min_row, max_row + 1)]


def assert_extended_validation_contract(check, workbook, profiles):
    grouped = defaultdict(list)
    for key, profile in profiles.items():
        grouped[profile_sheet(key, profile)].append(profile)
    check.assertEqual({name: {p["standard"] for p in items} for name, items in grouped.items()},
                      {name: {standard} for name, standard in EXPECTED_SHEETS.items()})
    for name, items in grouped.items():
        with check.subTest(sheet=name):
            columns = application_fields(items)
            expected_headers = [f"{label}（{unit}）" if unit else label for _, label, unit in columns]
            sheet = workbook[name]
            check.assertEqual([sheet.cell(3, index).value for index in range(1, sheet.max_column + 1)],
                              expected_headers)
            coverage = defaultdict(list)
            field_options = dict(enumerate(columns.items(), 1))
            for rule in sheet.data_validations.dataValidation:
                check.assertTrue(rule.showErrorMessage, rule.sqref)
                check.assertIn(rule.errorStyle, (None, "stop"), rule.sqref)
                for area in rule.sqref.ranges:
                    for col in range(area.min_col, area.max_col + 1):
                        address = f"{name}!{get_column_letter(col)}"
                        key, options = field_options[col]
                        if key[0] == "quantity":
                            check.assertEqual(rule.type, "whole", address)
                            check.assertFalse(rule.allowBlank, address)
                            numeric_rule = (rule.operator, Decimal(rule.formula1.removeprefix("=")))
                            check.assertIn(numeric_rule, (("greaterThan", Decimal(0)),
                                                          ("greaterThanOrEqual", Decimal(1))), address)
                        else:
                            check.assertTrue(options, address)
                            check.assertEqual(rule.type, "list", address)
                            check.assertTrue(rule.allowBlank, address)
                            check.assertEqual(choices_from_workbook(check, workbook, sheet, rule.formula1),
                                              options, address)
                        coverage[col].append((area.min_row, area.max_row))
            for col, (key, options) in field_options.items():
                expected = 4 if key[0] == "quantity" or options else LAST_EXCEL_ROW + 1
                for first, last in sorted(coverage[col]):
                    check.assertEqual(first, expected, (name, key, first, last))
                    expected = last + 1
                check.assertEqual(expected, LAST_EXCEL_ROW + 1, (name, key))


class ExtendedV610WorkbookContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.resource = V610ExtendedTemplateResource()
        cls.profiles = create_extended_analysis_service(with_persistence=False).profiles

    def test_generated_book_agrees_with_every_application_field_and_choice(self):
        with closing(load_workbook(self.resource.template_path)) as workbook:
            assert_extended_validation_contract(self, workbook, self.profiles)

    def test_semantically_equivalent_workbook_validation_serializations(self):
        with closing(load_workbook(self.resource.template_path)) as workbook:
            # Software can write a name with or without a leading formula marker,
            # and WPS-style XML may store several areas on one validation entry.
            for list_names in (workbook.defined_names, *(s.defined_names for s in workbook.worksheets)):
                for name, value in list_names.items():
                    if name.startswith("EV_EXT_"):
                        value.attr_text = value.attr_text.replace("'配置'!", "配置!")
            for sheet in (workbook[name] for name in EXPECTED_SHEETS):
                for rule in sheet.data_validations.dataValidation:
                    rule.formula1 = "=" + rule.formula1.removeprefix("=")
                    rule.errorStyle = None
                    if rule.type == "whole":
                        rule.operator = "greaterThanOrEqual"
                        rule.formula1 = "=1"
                        rule.sqref = f"B4:B{LAST_EXCEL_ROW-1} B{LAST_EXCEL_ROW}"
            assert_extended_validation_contract(self, workbook, self.profiles)
