"""Verify the V6.10 extended-sheet contract in the generated Excel asset."""

from collections import defaultdict
from contextlib import closing
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
import re
from shutil import copyfile
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree
from zipfile import ZipFile

from openpyxl import load_workbook
from openpyxl.utils.cell import get_column_letter, range_boundaries

from equipeffi.composition import create_batch_evaluation_service, create_extended_analysis_service
from equipeffi.domain.devices.extended.furnace import LEGACY_PRODUCT_ENERGY_KINDS, PRODUCT_ENERGY_KINDS
from equipeffi.infrastructure.excel.extended_sheets import (
    _previous_download_contract, current_download_contract, download_header, is_retained_field,
    profile_sheet, read_extended,
)
from equipeffi.infrastructure.excel.ooxml_reader import OOXMLReadError, OOXMLWorkbook
from equipeffi.infrastructure.excel.template_resource import V610ExtendedTemplateResource
from equipeffi.infrastructure.excel.worksheet_patch import WorksheetPatch
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths


LAST_EXCEL_ROW = 1_048_576
CHILLER = "热泵和冷水机组"
CHILLER_RETAINED_COLUMNS = {
    9: ("measured_metric", "所属型式的实测能效指标", ""),
    11: ("measured_secondary_metric", "实测附加指标1", ""),
    13: ("measured_tertiary_metric", "实测附加指标2", ""),
}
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
            if key in (*profile.get("workbook_shared_fields", ()), *profile.get("new_workbook_fields", ()),
                       "flow_at_specified_head"):
                continue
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
            if name == "热处理设备":
                columns[("furnace", "设备类别", "")] = list(LEGACY_PRODUCT_ENERGY_KINDS)
            if name == "潜水电泵":
                # The packaged, unmarked V6.10 workbook retains its original lists.
                columns[("small_pump_motor_basis", "电动机效率保证值查表依据", "")] = [
                    "三相异步（按型号和表点）", "单相电容运转异步（按型号和表点）",
                    "三相异步／充油式／2极", "三相异步／充水式／2极",
                    "三相异步／干式／2极", "三相异步／干式／4极",
                    "单相电容运转异步／干式／2极", "单相电容运转异步／干式／4极",
                ]
                columns[("pump_basis_source", "规定机组效率取得方式", "")] = ["按资料填写", "按产品标准表计算"]
                columns[("pump_large_motor_kind", "配套电动机种类", "")] = ["低压三相异步", "其他"]
            if name == CHILLER:
                physical_columns = [(field, options) for field, options in columns.items()
                                    if field not in CHILLER_RETAINED_COLUMNS.values()]
                for column, field in CHILLER_RETAINED_COLUMNS.items():
                    physical_columns.insert(column - 1, (field, []))
                columns = dict(physical_columns)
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

    def test_native_validation_segments_preserve_complete_column_coverage(self):
        from equipeffi.infrastructure.excel.template_resource import _validation_span

        self.assertEqual(("F", 1048576), _validation_span("F104 F4:F103 F105:F1048576"))
        self.assertEqual(("I", 103), _validation_span("I4:I103"))
        for ref in ("F4:F103 F105:F1048576", "F4:F103 I104:I1048576", "F3:F1048576",
                    "F4:G1048576", "F4:F1048577", ""):
            with self.subTest(ref=ref):
                self.assertIsNone(_validation_span(ref))

    def test_native_implicit_between_and_merged_compressor_range_import(self):
        with TemporaryDirectory() as directory:
            path = self.resource.download_to(Path(directory) / "blank.xlsx")
            with closing(load_workbook(path)) as workbook:
                motor = next(r for r in workbook["电动机"].data_validations.dataValidation if "M4" in r)
                boiler = next(r for r in workbook["工业锅炉"].data_validations.dataValidation if "K4" in r)
                motor.operator = boiler.operator = None
                rules = workbook["空压机"].data_validations.dataValidation
                horizontal = next(r for r in rules if "H4" in r)
                rules.remove(next(r for r in rules if "I4" in r))
                horizontal.sqref = "H4:I1048576"
                workbook.save(path)
                accepted = self.resource.validate(path)
                self.assertTrue(accepted.is_valid, accepted.message)

                motor.operator = "greaterThan"
                boiler.formula2 = "101"
                horizontal.sqref = "H4:I1048575"
                workbook.save(path)
                result = self.resource.validate(path)
                self.assertFalse(result.is_valid)
                self.assertIn("V6.10M列operator与契约不一致", result.issues)

                motor.operator = None
                workbook.save(path)
                self.assertIn("空压机验证列不一致", self.resource.validate(path).issues)

                horizontal.sqref = "H4:I1048576"
                workbook.save(path)
                self.assertIn("锅炉校验或容量不一致：K", self.resource.validate(path).issues)

    def test_generated_book_agrees_with_every_application_field_and_choice(self):
        with closing(load_workbook(self.resource.template_path)) as workbook:
            assert_extended_validation_contract(self, workbook, self.profiles)

    def test_offline_export_labels_retained_columns_and_keeps_the_packaged_asset(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            batch = create_batch_evaluation_service(paths=AppDataPaths(root / "data"))
            packaged_hash = self.resource.fingerprint()
            path = batch.export_blank_template(root / "blank.xlsx")
            self.assertEqual(self.resource.fingerprint(), packaged_hash)
            validation = self.resource.validate(path)
            self.assertTrue(validation.is_valid, validation.message)
            layout = self.resource.identity["download_layout_revision"]
            self.assertEqual(validation.identity["download_layout_revision"], layout)
            packaged = self.resource.validate().identity
            self.assertEqual(packaged["download_layout_revision"], "unmarked")
            self.assertEqual(validation.identity, dict(packaged, download_layout_revision=layout))
            with ZipFile(self.resource.template_path) as original, ZipFile(path) as exported:
                self.assertEqual(original.namelist(), exported.namelist())
                frozen = ElementTree.fromstring(original.read("xl/workbook.xml"))
                current = ElementTree.fromstring(exported.read("xl/workbook.xml"))
                name = "{*}definedNames/{*}definedName[@name='EV_EXT_31']"
                self.assertNotEqual(frozen.find(name).text, current.find(name).text)
                current.find(name).text = frozen.find(name).text
                names = current.find("{*}definedNames")
                layout_name = names.find("{*}definedName[@name='EQUIPEFFI_DOWNLOAD_LAYOUT_REVISION']")
                self.assertEqual(layout_name.text, f'"{layout}"')
                names.remove(layout_name)
                for derived in [node for node in names if node.get("name", "").startswith("EV_BY_")]:
                    names.remove(derived)
                titles = [node for node in names if node.get("name") == "_xlnm.Print_Titles"]
                sheet_names = [node.get("name") for node in current.find("{*}sheets")]
                expected_sheets = {s["sheet_name"] for s in self.resource.entry["sheets"] if "header_row" in s}
                self.assertEqual(len(titles), len(expected_sheets))
                for title in titles:
                    sheet = sheet_names[int(title.get("localSheetId"))]
                    expected_sheets.remove(sheet)
                    self.assertEqual(title.text, f"'{sheet}'!$1:$3,'{sheet}'!$A:$B")
                    names.remove(title)
                # 扣除已核验的打印标题后，仅允许锅炉相关的这些名称变化。
                prior_names = {node.get("name"): node.text for node in frozen.find("{*}definedNames")}
                changed = {node.get("name") for node in names if prior_names.get(node.get("name")) != node.text}
                self.assertEqual(changed, {"EQUIPEFFI_BOILER_LAYOUT", "EV_BOILER_V67_CATEGORY",
                                           "EV_BOILER_V67_CATEGORY_IDS",
                                           *(f"EV_BOILER_V67_FUEL_{n}" for n in range(21, 34))})
                for node in list(names):
                    key = node.get("name")
                    if key not in changed:
                        continue
                    if key in prior_names:
                        node.text = prior_names[key]
                    else:
                        names.remove(node)
                self.assertEqual(ElementTree.tostring(frozen), ElementTree.tostring(current))
            with closing(load_workbook(path)) as workbook:
                notes, notices = workbook["模板说明"], workbook["注意事项"]
                self.assertIn("铭牌", workbook["电动机"]["F2"].value)
                self.assertIn("连续工作制（S1）", notes["B21"].value)
                self.assertIn("J轴输出功率和U有功输入功率", notes["B21"].value)
                self.assertIn("「模板说明」", notices["H14"].value)
                self.assertLessEqual(len(notices["H14"].value), 40)
                self.assertIn("B10:E10", notices.merged_cells)
                self.assertTrue(notices["B10"].alignment.wrap_text)
                self.assertEqual(notices.tables["StandardsCatalog"].ref, "A12:C28")
                self.assertTrue(all(notices.cell(row, 9).value is None for row in range(12, 29)))
                self.assertTrue(all(workbook["配置"].cell(row, 4).value is None for row in range(397, 424)))
                self.assertTrue(all(notes.row_dimensions[row].hidden for row in range(27, 35)))
                self.assertIn("GB 19577-2024", workbook[CHILLER]["A1"].value)
                self.assertIn("额定工况", workbook[CHILLER]["A2"].value)
                self.assertIn(self.resource.entry["download_label"], notes["A1"].value)
                self.assertIn("H、J、L", notes["B46"].value)
                self.assertIn("缺单点指标时", notes["B36"].value)
                self.assertLessEqual(sum(
                    len(cell.value) for sheet in (notes, notices) for row in sheet for cell in row
                    if isinstance(cell.value, str) and not sheet.row_dimensions[cell.row].hidden
                ), 4400)
                self.assertEqual([workbook[CHILLER][col + "3"].value for col in "HJL"],
                                 ["能效指标", "附加指标1", "附加指标2"])
                for column, (_, title, _) in CHILLER_RETAINED_COLUMNS.items():
                    self.assertEqual(workbook[CHILLER].cell(3, column).value, title)
                    self.assertTrue(workbook[CHILLER].column_dimensions[get_column_letter(column)].hidden)
                furnace = workbook["热处理设备"]
                route = next(rule for rule in furnace.data_validations.dataValidation if "N4" in rule)
                self.assertEqual(choices_from_workbook(self, workbook, furnace, route.formula1), list(PRODUCT_ENERGY_KINDS))
                for spec in self.resource.entry["sheets"]:
                    if not spec.get("profiles"):
                        continue
                    contract = current_download_contract(spec, self.profiles)
                    sheet = workbook[spec["sheet_name"]]
                    by_field = {(f["field_id"], f["label"], f["unit"]): f for f in contract["fields"]
                                if not is_retained_field(contract, f)}
                    rules = {str(rule.sqref).split("4:")[0]: rule for rule in sheet.data_validations.dataValidation}
                    for key in spec["profiles"]:
                        profile = self.profiles[key]
                        for field_id, label, unit, options in profile["fields"]:
                            field = by_field.get((field_id, label, unit))
                            if not options or field is None:
                                continue
                            rule = rules[field["column"]]
                            formula = rule.formula1
                            with self.subTest(sheet=sheet.title, category=profile["label"], field=field_id):
                                self.assertEqual(rule.type, "list")
                                if formula.startswith("INDIRECT"):
                                    match = re.fullmatch(r'INDIRECT\("([^"]+)"&IFERROR\(MATCH\(\$C4,(\w+),0\),0\)\)', formula)
                                    self.assertIsNotNone(match)
                                    prefix, categories = match.groups()
                                    ordered = choices_from_workbook(self, workbook, sheet, categories)
                                    formula = prefix + str(ordered.index(profile["label"]) + 1)
                                offered = (formula.strip('"').split(",") if formula.startswith('"')
                                           else choices_from_workbook(self, workbook, sheet, formula))
                                self.assertEqual(list(options), offered)

    def test_downloaded_furnace_profile_reuses_appendix_columns(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            batch = create_batch_evaluation_service(paths=AppDataPaths(root / "data"))
            path = batch.export_blank_template(root / "source.xlsx")
            contract = next(s for s in self.resource.entry["sheets"] if s["sheet_name"] == "热处理设备")
            fields = {f["field_id"]: f["column"] for f in current_download_contract(contract)["fields"]}
            with closing(load_workbook(path)) as workbook:
                furnace = workbook["热处理设备"]
                cases = (
                    dict(B=1, C="电加热炉可比单耗", D="罩式炉", H=330, AA=1, AB="正火、退火、中温淬火",
                         AL="工具、模具专业生产厂或热处理专业厂", AN=300)
                    | {fields["loaded_volume_m3"]: 1, fields["work_zone_volume_m3"]: 2,
                       fields["load_mass_kg"]: 500, fields["rated_load_mass_kg"]: 1000},
                    dict(B=1, C="单位产品能耗", N="箱式炉", O="电加热", P=405, Q=400),
                    dict(B=1, C="电加热炉可比单耗", D="箱式多用炉", E=45, H=500, AA=1, AB="光亮淬火"),
                )
                for row, values in enumerate(cases, 4):
                    for col, value in values.items():
                        furnace[f"{col}{row}"] = value
                for key, value in {
                    "quantity": 1, "category_id": "电加热炉可比单耗", "rated_power": 75,
                    "qualified_mass": 1, "process": "退火", "hold_time": 20,
                    "loaded_volume_m3": 3, "work_zone_volume_m3": 4,
                    "load_mass_kg": 300, "rated_load_mass_kg": 1000, "loading_weight": 1,
                }.items():
                    furnace[f"{fields[key]}7"] = value
                furnace["D7"] = "井式中温炉"
                furnace["H7"] = 750
                self.assertTrue(furnace.column_dimensions[fields["loading_weight"]].hidden)
                self.assertFalse(furnace.column_dimensions[fields["load_mass_kg"]].hidden)
                workbook.save(path)
            result = batch.evaluate_workbook(path)
            self.assertEqual(result.summary.input_error_rows, 0)
            self.assertEqual(result.summary.execution_error_rows, 0)
            with closing(load_workbook(result.result_workbook, data_only=True)) as workbook:
                furnace = workbook["热处理设备"]
                self.assertEqual([furnace[f"AV{row}"].value for row in (4, 5, 6, 7)], ["一等", "不适用", "资料不足", "一等"])
                notes = furnace[f"{fields['reason']}7"].value
                self.assertIn("额定装载重量占比", notes)
                self.assertIn("30%", notes)

    def test_all_downloaded_sheets_protect_and_validate_beyond_the_initial_table(self):
        colors = {"必填": "FFC6E0B4", "按类别填写": "FFE2F0D9", "选填": "FFFFF2CC",
                  "软件结果": "FFE7E6E6", "评价结论": "FFD9EAF7", "评价说明": "FFF4CCCC",
                  "旧表保留": "FFE7E6E6"}
        with TemporaryDirectory() as directory:
            path = self.resource.download_to(Path(directory) / "blank.xlsx")
            with closing(load_workbook(path)) as workbook:
                config = workbook["配置"]
                columns = tuple(config.cell(1, column).value for column in range(280, 289))
                self.assertEqual(columns[:4], ("设备表", "列", "字段角色", "显示名称"))
                num_fields = sum(len(current_download_contract(s).get("fields", ()))
                                 for s in self.resource.entry["sheets"] if "header_row" in s)
                seen = set()
                for number in range(2, num_fields + 2):
                    name, col, role, _label, editable, kind, operator, formula1, formula2 = (
                        config.cell(number, column).value for column in range(280, 289))
                    with self.subTest(sheet=name, column=col):
                        sheet = workbook[name]
                        seen.add(name)
                        self.assertTrue(sheet.protection.sheet)
                        column_style = sheet.column_dimensions[col]
                        self.assertEqual(column_style.protection.locked, editable == "锁定")
                        self.assertEqual(sheet[f"{col}4"].protection.locked, editable == "锁定")
                        self.assertTrue(sheet[f"{col}3"].protection.locked)
                        self.assertEqual(column_style.fill.fgColor.rgb, colors[role])
                        validations = [rule for rule in sheet.data_validations.dataValidation
                                       if f"{col}10003" in rule]
                        if kind:
                            self.assertEqual(len(validations), 1)
                            rule = validations[0]
                            self.assertEqual(str(rule.sqref), f"{col}4:{col}{LAST_EXCEL_ROW}")
                            self.assertEqual((rule.type, rule.operator, rule.formula1, rule.formula2),
                                             (kind, operator or None, formula1 or None, formula2 or None))
                        else:
                            self.assertFalse(validations)
                self.assertEqual(len(seen), 15)
                for spec in self.resource.entry["sheets"]:
                    if spec["sheet_name"] not in seen:
                        continue
                    sheet = workbook[spec["sheet_name"]]
                    self.assertIn(sheet.freeze_panes, ("B4", "D4"))
                    table = next(iter(sheet.tables.values()))
                    self.assertGreaterEqual(range_boundaries(table.ref)[3], 103)
                    self.assertEqual(table.ref, table.autoFilter.ref)
                    self.assertNotIn("黄色选填", sheet["A1"].value)
                    quantity, = [f["column"] for f in spec["fields"] if f.get("field_id") == "quantity"]
                    rule, = [v for v in sheet.data_validations.dataValidation
                             if quantity + "10003" in v]
                    self.assertEqual((rule.type, rule.operator, rule.formula1), ("whole", "greaterThan", "0"))
                    self.assertTrue(rule.showErrorMessage and rule.showInputMessage)
                    self.assertIn("整数", rule.error)
                self.assertIn("有效综合比功率", workbook["空压机"]["F2"].value)
                fan_rule, = [r for r in workbook["鼓风机"].data_validations.dataValidation if "E10003" in r]
                self.assertIn("轴流鼓风机", fan_rule.prompt)
                self.assertNotIn("罗茨", fan_rule.prompt)
                for name in (CHILLER, "潜水电泵", "离心通风机", "轴流通风机", "热处理设备"):
                    sheet = workbook[name]
                    table = next(iter(sheet.tables.values()))
                    self.assertEqual([f.name for f in table.tableColumns], [cell.value for cell in sheet[3]])
                for original in self.resource.entry["sheets"]:
                    sheet = workbook[original["sheet_name"]]
                    if original.get("profiles"):
                        self.assertIn("A1:F1", sheet.merged_cells)
                        self.assertIn("A2:F2", sheet.merged_cells)
                        self.assertIn("从", sheet["A2"].value)
                    for field in current_download_contract(original).get("fields", ()):
                        column = field["column"]
                        if is_retained_field(original, field):
                            self.assertTrue(sheet.column_dimensions[column].hidden)
                            self.assertTrue(sheet[column + "10003"].protection.locked)
                            self.assertFalse(any(column + "10003" in rule for rule in sheet.data_validations.dataValidation))
                            continue
                        if original.get("profiles"):
                            self.assertFalse(sheet.column_dimensions[column].hidden)
                        if field.get("identity_metadata"):
                            self.assertEqual(sheet.column_dimensions[column].number_format, "@")
                            self.assertFalse(sheet.column_dimensions[column].protection.locked)
                            self.assertEqual(sheet[column + "3"].value, field["label"])
                        elif field.get("new_input"):
                            self.assertFalse(sheet.column_dimensions[column].hidden)
                            self.assertFalse(sheet.column_dimensions[column].protection.locked)
                            rules = [rule for rule in sheet.data_validations.dataValidation if column + "10003" in rule]
                            if field["field_id"] == "well_motor_model":
                                self.assertFalse(rules)  # Nameplate model is free text.
                                continue
                            validation, = rules
                            if field["choices"]:
                                self.assertEqual(validation.type, "list")
                                self.assertEqual(validation.formula1, '"' + ",".join(field["choices"]) + '"')

    def test_guided_revision_matches_original_pump_column_layout(self):
        from equipeffi.infrastructure.excel.extended_sheets import resolve_extended_contract
        from equipeffi.infrastructure.excel.ooxml_reader import OOXMLReadError
        contract = next(s for s in self.resource.entry["sheets"] if s["sheet_name"] == "潜水电泵")
        current = current_download_contract(contract)
        headers = [download_header(current, f, legacy=True) for f in current["fields"]]
        old = dict(template_version="V6.10", download_layout_revision="v6.10-guided.v1")
        # Master v1 has 37 columns, with the impeller suction type in AK.
        legacy = headers[:37]
        with self.assertRaises(OOXMLReadError):
            resolve_extended_contract([[], [], headers], contract, old)
        with self.assertRaises(OOXMLReadError):
            resolve_extended_contract([[], [], legacy], contract, dict(old, download_layout_revision="v6.10-guided.v2"))

    def test_current_and_previous_guidance_use_same_columns_with_their_own_headers(self):
        from equipeffi.infrastructure.excel.extended_sheets import resolve_extended_contract

        for spec in self.resource.entry["sheets"]:
            if not spec.get("profiles"):
                continue
            with self.subTest(sheet=spec["sheet_name"]):
                contract = current_download_contract(spec, self.profiles)
                current = [download_header(contract, field) for field in contract["fields"]]
                previous = [download_header(contract, field, legacy=True) for field in contract["fields"]]
                self.assertTrue(all("（保留）" not in title for title in current))
                old_identity = dict(self.resource.identity, download_layout_revision="v6.10-guided.v5")
                old_layout = resolve_extended_contract([[], [], previous], spec, old_identity, self.profiles)
                new_layout = resolve_extended_contract([[], [], current], spec, self.resource.identity, self.profiles)
                self.assertEqual(old_layout, new_layout)
                if previous != current:
                    with self.assertRaises(OOXMLReadError):
                        resolve_extended_contract([[], [], current], spec, old_identity, self.profiles)
                    with self.assertRaises(OOXMLReadError):
                        resolve_extended_contract([[], [], previous], spec, self.resource.identity, self.profiles)

    def test_exported_dictionary_covers_all_columns_and_preserves_lookup_tables(self):
        with TemporaryDirectory() as directory:
            path = self.resource.download_to(Path(directory) / "blank.xlsx")
            with closing(load_workbook(path)) as workbook, closing(load_workbook(self.resource.template_path)) as frozen:
                config = workbook["配置"]
                source = frozen["配置"]
                tables = config.tables
                dictionary = config[tables["FieldDictionary"].ref]
                self.assertEqual(tables["FieldDictionary"].tableColumns[3].name, "填写属性")
                self.assertEqual(config["D1"].value, "填写属性")
                expected = [(spec["sheet_name"], get_column_letter(column))
                            for spec in self.resource.entry["sheets"] if "header_row" in spec
                            for column in range(1, len(workbook[spec["sheet_name"]][3]) + 1)]
                column_guide = [(config[f"JT{row}"].value, config[f"JU{row}"].value)
                                for row in range(2, len(dictionary) + 1)]
                self.assertEqual(column_guide, expected)
                self.assertEqual(sum(row[0].value == "离心泵" for row in dictionary), 27)
                for row in dictionary[1:]:
                    if row[2].value in ("评价说明", "评价结论"):
                        self.assertIsNone(row[5].value)
                for name in ("CleaningMappings", "UnitMappings"):
                    self.assertGreater(range_boundaries(tables[name].ref)[1], len(dictionary))
                    original_values = [[cell.value for cell in row] for row in source[source.tables[name].ref]]
                    copied_values = [[cell.value for cell in row] for row in config[tables[name].ref]]
                    self.assertEqual(copied_values, original_values)

    def test_submersible_legacy_evidence_routes_only_from_old_layout(self):
        name = "潜水电泵"
        contract = next(sheet for sheet in self.resource.entry["sheets"] if sheet["sheet_name"] == name)
        with TemporaryDirectory() as directory:
            for layout in ("original", "first_download", "axial_point_download", "current_download"):
                with self.subTest(layout=layout):
                    path = Path(directory) / f"{layout}.xlsx"
                    if layout == "current_download":
                        self.resource.download_to(path)
                    else:
                        copyfile(self.resource.template_path, path)
                    with closing(load_workbook(path)) as workbook:
                        sheet = workbook[name]
                        if layout in {"first_download", "axial_point_download"}:
                            historical = _previous_download_contract(contract) if layout == "axial_point_download" else contract
                            for field in historical["fields"]:
                                sheet[f"{field['column']}3"] = download_header(historical, field, legacy=True)
                        for column, value in dict(B=1, C="小型潜水电泵", D="QDX和QD", E=2, F=60, G=50, P="1B").items():
                            sheet[f"{column}10003"] = value
                        workbook.save(path)
                    with OOXMLWorkbook(path) as workbook:
                        identity = self.resource.validate(path).identity
                        source = read_extended(workbook, name, contract, self.profiles, identity)
                    (row,) = source.rows
                    self.assertEqual(row.row_number, 10003)
                    self.assertEqual(row.values["pump_unit_efficiency"], "60")
                    self.assertEqual(row.input_errors, ())
                    if layout != "original":
                        self.assertNotIn("hydraulic_acceptance_grade1", row.values)
                        if layout == "first_download":
                            evidence = row.source_values["legacy_input_cells"]
                            self.assertEqual([(cell["cell"], cell["value"]) for cell in evidence], [("P10003", "1B")])
                        else:
                            self.assertNotIn("flow_at_specified_head", row.values)
                    else:
                        self.assertEqual(row.values["hydraulic_acceptance_grade1"], "1B")

    def test_basic_fan_inputs_and_legacy_ratios_are_distinguished_by_the_full_header(self):
        name = "轴流通风机"
        contract = next(s for s in self.resource.entry["sheets"] if s["sheet_name"] == name)
        original = {f["field_id"]: f["column"] for f in contract["fields"]}
        current = {f["field_id"]: f["column"] for f in current_download_contract(contract)["fields"]}
        with TemporaryDirectory() as directory:
            batch = create_batch_evaluation_service(paths=AppDataPaths(Path(directory) / "data"))
            for layout in ("original", "basic_locked_ratio", "current"):
                has_dimensions = layout != "original"
                path = Path(directory) / f"axial-{layout}.xlsx"
                if has_dimensions:
                    self.resource.download_to(path)
                else:
                    copyfile(self.resource.template_path, path)
                with closing(load_workbook(path)) as workbook:
                    sheet = workbook[name]
                    for key, value in {
                        "quantity": 1, "hub_ratio": "0.35", "size_number": 6, "fan_efficiency": 76,
                        "fan_use": "一般用途", "inlet_box": "否", "diffuser": "否",
                        "variable_pitch": "否", "reversible": "否",
                    }.items():
                        sheet[f"{original[key]}500"] = value
                    if has_dimensions:
                        for key, value in {
                            "fan_hub_section": "普通型", "fan_hub_diameter_mm": 210,
                            "fan_axial_impeller_diameter_mm": 600,
                        }.items():
                            sheet[f"{current[key]}500"] = value
                        if layout == "basic_locked_ratio":
                            del workbook.defined_names["EQUIPEFFI_DOWNLOAD_LAYOUT_REVISION"]
                            sheet.delete_cols(sheet[f"{current['model']}3"].column, 2)
                            sheet["J3"] = "轮毂比（保留）"
                            sheet["J500"] = "0.99"
                        else:
                            self.assertFalse(sheet.column_dimensions["J"].hidden)
                            self.assertFalse(sheet["J4"].protection.locked)
                    workbook.save(path)
                with OOXMLWorkbook(path) as book:
                    identity = self.resource.validate(path).identity
                    row, = read_extended(book, name, contract, self.profiles, identity).rows
                self.assertEqual(row.input_errors, ())
                if has_dimensions:
                    self.assertEqual(row.values["fan_hub_diameter_mm"], "210")
                    self.assertEqual(row.values["fan_axial_impeller_diameter_mm"], "600")
                    self.assertNotIn("_legacy_fan_input", row.values)
                    if layout == "basic_locked_ratio":
                        self.assertNotIn("hub_ratio", row.values)
                        self.assertEqual(row.source_values["legacy_input_cells"][0]["value"], "0.99")
                    else:
                        self.assertEqual(row.values["hub_ratio"], "0.35")
                else:
                    self.assertEqual(row.values["hub_ratio"], "0.35")
                    self.assertEqual(row.values["_legacy_fan_input"], "yes")
                    self.assertNotIn("fan_hub_diameter_mm", row.values)
                result = batch.evaluate_workbook(path)
                self.assertEqual(result.summary.conclusion_rows, {"1级": 1})
                with closing(load_workbook(result.result_workbook, data_only=True)) as workbook:
                    sheet = workbook[name]
                    self.assertEqual(sheet[f"{original['conclusion']}500"].value, "1级")
                    self.assertEqual(sheet[f"{original['hub_ratio']}500"].value, "0.99" if layout == "basic_locked_ratio" else "0.35")
                    if has_dimensions:
                        self.assertEqual(sheet[f"{current['fan_hub_diameter_mm']}500"].value, 210)

    def test_downloaded_identity_is_optional_and_preserved_in_result(self):
        name = "轴流通风机"
        contract = next(s for s in self.resource.entry["sheets"] if s["sheet_name"] == name)
        columns = {f["field_id"]: f["column"] for f in current_download_contract(contract)["fields"]}
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            batch = create_batch_evaluation_service(paths=AppDataPaths(folder / "data"))
            path = batch.export_blank_template(folder / "input.xlsx")
            values = dict(quantity=1, hub_ratio="0.35", size_number=6, fan_efficiency=76, fan_use="一般用途",
                          inlet_box="否", diffuser="否", variable_pitch="否", reversible="否")
            with closing(load_workbook(path)) as workbook:
                for number, metadata in ((4, {}), (10003, {"model": "00123", "location": "总装车间"})):
                    for key, value in (values | metadata).items():
                        workbook[name][f"{columns[key]}{number}"] = value
                workbook.save(path)
            rows = batch.reader.read_selected(path, frozenset({name})).sheets[name].rows
            self.assertNotIn("model", rows[0].values)
            self.assertEqual(rows[1].values["model"], "00123")
            self.assertEqual(rows[1].source_values["location"], "总装车间")
            result = batch.evaluate_workbook(path)
            self.assertEqual(result.summary.conclusion_rows, {"1级": 2})
            with closing(load_workbook(result.result_workbook, data_only=True)) as workbook:
                self.assertEqual(workbook[name][f"{columns['model']}10003"].value, "00123")
                self.assertEqual(workbook[name][f"{columns['location']}10003"].value, "总装车间")
            old_path = folder / "prior-guided.xlsx"
            with closing(load_workbook(path)) as workbook:
                workbook.defined_names["EQUIPEFFI_DOWNLOAD_LAYOUT_REVISION"].attr_text = '"v6.10-guided.v3"'
                workbook.save(old_path)
                with self.assertRaisesRegex(OOXMLReadError, "设备身份列"):
                    batch.reader.read_selected(old_path, frozenset({name}))
                for spec in self.resource.entry["sheets"]:
                    if not spec.get("profiles"):
                        continue
                    sheet = workbook[spec["sheet_name"]]
                    legacy = current_download_contract(spec, include_identity=False)
                    for field in legacy["fields"]:
                        sheet[f"{field['column']}3"] = download_header(legacy, field, legacy=True)
                    previous_count = len(legacy["fields"])
                    sheet.delete_cols(previous_count + 1, sheet.max_column - previous_count)
                workbook.save(old_path)
            previous = batch.reader.read(old_path)
            self.assertEqual(previous.template_identity["download_layout_revision"], "v6.10-guided.v3")
            self.assertNotIn("model", previous.sheets[name].rows[1].values)
            self.assertEqual(batch.evaluate_workbook(old_path).summary.conclusion_rows, {"1级": 2})

    def test_current_download_accepts_d05_distinct_flow_point(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            batch = create_batch_evaluation_service(paths=AppDataPaths(root / "data"))
            filled = batch.export_blank_template(root / "filled.xlsx")
            with closing(load_workbook(filled)) as workbook:
                sheet = workbook["潜水电泵"]
                self.assertFalse(sheet.column_dimensions["P"].hidden)
                self.assertEqual("规定扬程下流量（m³/h）", sheet["P3"].value)
                rule, = [rule for rule in sheet.data_validations.dataValidation if "P4" in rule]
                self.assertEqual(("decimal", "greaterThan", "0"), (rule.type, rule.operator, rule.formula1))
                for row, efficiency, measured in (
                    (4, 74.49, "7323.2"), (5, "74.49", "7323.1999999"), (6, "74.49", ""),
                    (7, "74.49", "不是流量"), (8, "74.489999999999995", "7323.2"),
                    (9, 74.4899999999999, "7323.2"),
                ):
                    fields = dict(B=1, C="大中型潜水电泵", D="轴流式", E=315,
                                  F=efficiency, G=78, I=7960, J="6.8", P=measured, S="6.4")
                    for column, value in fields.items():
                        sheet[f"{column}{row}"] = value
                workbook.save(filled)
            # Reproduce the lexical binary64 tail in the workbook actually saved by Excel.
            with OOXMLWorkbook(filled) as workbook:
                part = workbook._sheets["潜水电泵"]
            path = root / "source.xlsx"
            with ZipFile(filled) as original, ZipFile(path, "w") as source:
                xml = original.read(part).decode("utf-8")
                patch = WorksheetPatch(xml)
                f4, = [cell for cell in patch.rows[4].cells if cell.reference == "F4"]
                value, = [node for node in f4.element.children if node.local == "v"]
                xml = patch.apply([(value.tag_end + 1, value.end - len("</v>"), "74.489999999999995")])
                for item in original.infolist():
                    source.writestr(item, xml.encode("utf-8") if item.filename == part else original.read(item))
            report = batch.evaluate_workbook(path)
            self.assertEqual(1, report.summary.input_error_rows)
            history = batch.open_batch_record(report.batch_record_id)
            evidence = history.summary["extended_row_evidence"]["潜水电泵"]
            self.assertEqual(evidence[0]["excel_numeric_ingress"], [
                dict(cell="F4", raw="74.489999999999995", value="74.49")])
            self.assertNotIn("excel_numeric_ingress", evidence[4])
            with closing(load_workbook(report.result_workbook, data_only=True)) as workbook:
                sheet = workbook["潜水电泵"]
                self.assertEqual([sheet[f"AI{row}"].value for row in range(4, 10)],
                                 ["3级", "未达3级", "资料不足", "输入错误", "未达3级", "未达3级"])
                self.assertIn("P7（规定扬程下流量（m³/h））", sheet["AJ7"].value)

    def test_downloaded_small_submersible_uses_suction_and_base_parameters(self):
        name = "潜水电泵"
        original = next(s for s in self.resource.entry["sheets"] if s["sheet_name"] == name)
        fields = {f["field_id"]: f["column"] for f in current_download_contract(original)["fields"]}
        with TemporaryDirectory() as directory:
            root = Path(directory)
            batch = create_batch_evaluation_service(paths=AppDataPaths(root / "data"))
            source = batch.export_blank_template(root / "source.xlsx")
            with closing(load_workbook(source)) as workbook:
                sheet = workbook[name]
                for row in (4, 5):
                    for key, value in {
                        "quantity": 1, "category_id": "小型潜水电泵", "rated_power": 3,
                        "pump_variant": "QS", "pump_model": "QS25-24/2-3", "pump_unit_efficiency": "48.4993",
                        "small_pump_motor_basis": "三相异步／充水式／2极", "thrust_disc_sliding_bearing": "否",
                        "pump_large_specific_speed": 90,
                    }.items():
                        sheet[f"{fields[key]}{row}"] = value
                sheet[f"{fields['small_pump_impeller_suction']}4"] = "单吸"
                workbook.save(source)
            result = batch.evaluate_workbook(source)
            self.assertEqual(result.summary.input_error_rows, 0)
            history = batch.open_batch_record(result.batch_record_id)
            supported, missing = history.summary["extended_row_evidence"][name]
            self.assertEqual(Fraction("48.4993"), Fraction(supported["exact_thresholds"][0]))
            self.assertEqual(supported["legacy_input_cells"][0]["cell"], f"{fields['pump_large_specific_speed']}4")
            self.assertNotIn("exact_thresholds", missing)
            with closing(load_workbook(result.result_workbook, data_only=True)) as workbook:
                sheet = workbook[name]
                self.assertIn("达到1级效率限值", sheet[f"{fields['reason']}4"].value)
                self.assertIn("叶轮为单吸或双吸", sheet[f"{fields['reason']}5"].value)
                notes = workbook["模板说明"]
                self.assertTrue(all(not notes.row_dimensions[row].hidden for row in range(27, 35)))
                self.assertEqual(notes["A30"].value, "已读取工作表")

    def test_chiller_uses_rated_values_in_original_and_current_v610_downloads(self):
        for exported in (False, True):
            with self.subTest(exported=exported), TemporaryDirectory() as directory:
                root = Path(directory)
                batch = create_batch_evaluation_service(paths=AppDataPaths(root / "data"))
                path = root / "source.xlsx"
                if exported:
                    batch.export_blank_template(path)
                else:
                    copyfile(self.resource.template_path, path)
                with closing(load_workbook(path)) as workbook:
                    sheet = workbook[CHILLER]
                    for row in range(4, 7):
                        for column, value in {"B": 1, "D": "舒适型/水冷式", "E": 300,
                                              "H": "6.00", "J": "5.30"}.items():
                            sheet[f"{column}{row}"] = value
                    sheet["I4"], sheet["K4"] = "5.19", "5.30"
                    sheet["I6"], sheet["K6"], sheet["M6"] = "=1/0", "#DIV/0!", 0.05
                    sheet["M6"].number_format = "0%"
                    sheet["I7"], sheet["N7"] = "5.19", "2级"
                    workbook.save(path)
                source = path.read_bytes()
                result = batch.evaluate_workbook(path)
                self.assertEqual(path.read_bytes(), source)
                self.assertEqual(result.summary.input_error_rows, 0)
                self.assertEqual(result.summary.conclusion_rows, {"1级": 3})
                self.assertEqual(result.summary.data_row_count, 3)
                with closing(load_workbook(result.result_workbook)) as workbook:
                    sheet = workbook[CHILLER]
                    self.assertEqual([sheet[f"N{row}"].value for row in range(4, 8)],
                                     ["1级", "1级", "1级", None])
                    self.assertEqual((sheet["I4"].value, sheet["I6"].value, sheet["K6"].value),
                                     ("5.19", "=1/0", "#DIV/0!"))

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
