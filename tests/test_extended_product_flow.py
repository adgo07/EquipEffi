"""端到端检查九项扩展标准的单台、Qt 与 V6.8 Excel 流程。"""
from contextlib import closing
from copy import deepcopy
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import os
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

from openpyxl import load_workbook

from equipeffi.application.services.extended_analysis import ExtendedRequest
from equipeffi.composition import create_batch_evaluation_service, create_extended_analysis_service
from equipeffi.infrastructure.excel.ooxml_reader import OOXMLReadError, OOXMLWorkbook
from equipeffi.infrastructure.excel.template_resource import V67BoilerTemplateResource, V68ExtendedTemplateResource, V69ExtendedTemplateResource, V610ExtendedTemplateResource
from equipeffi.infrastructure.excel.unified_workbook_reader import UnifiedWorkbookReader
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths


EVALUATION_DATE = date(2026, 11, 25)
BASIC_CENTRIFUGAL_FAN = dict(
    fan_use="一般用途", double_suction="否", inlet_box="否", fan_single_stage="是",
    fan_nominal_impeller_diameter_mm="600", fan_tip_diameter_mm="600", fan_shaft_speed_rpm="1450",
    fan_inlet_flow_m3h="7200", fan_total_pressure_pa="1200", fan_inlet_density_kg_m3="1.2",
    fan_compressibility_factor="0.99", fan_efficiency="85",
)
CASES = (
    ("GB 19761-2020", "centrifugal_fan", dict(
        fan_use="一般用途", double_suction="否", inlet_box="否", size_number="2.5",
        pressure_coefficient="1.35", specific_speed="50", fan_efficiency="61",
    ), "1级"),
    ("GB 28381-2026", "blower_mechanical", dict(
        medium_use="一般用途空气", inlet_flow="500", discharge_pressure="30", polytropic_efficiency="82.10",
    ), "1级"),
    ("GB 32030-2022", "submersible_small", dict(
        pump_variant="QXR", rated_power="3", specified_unit_efficiency="60",
        hydraulic_acceptance_grade1="1B", pump_unit_efficiency="61.5",
    ), "1级"),
    ("GB/T 36561-2018", "furnace_comparable_electric", dict(
        furnace="传送式连续炉", electricity="660", equivalent_mass="2",
    ), "一等"),
    ("GB 19576-2019", "unitary_ac", dict(
        category="普通风冷单冷", static_pressure_pa="0", cooling_capacity_w="7000", seer="4.50",
    ), "1级"),
    ("GB 37479-2019", "duct_ac", dict(
        category="全新风机组 / 风冷式 / 小焓差", static_pressure_pa="1",
        cooling_capacity_w="4500", eer="3.40",
    ), "1级"),
    ("GB 21454-2021", "multi_split_ac", dict(
        category="风冷热泵", cooling_capacity_w="14000", apf="5.20", eer_min="3.50",
    ), "1级"),
    ("GB 29541-2013", "heat_pump_water_heater", dict(
        heat_source="空气源", unit_type="普通型", heating_method="静态加热",
        heating_capacity_kw="10", cop="4.20",
    ), "1级"),
    ("GB 19577-2024", "heat_pump_chiller", dict(
        category="水源高温热泵 / H1a", labelled_metric="4.00",
    ), "1级"),
)
DUCT = next(values for _, key, values, _ in CASES if key == "duct_ac")


class ExtendedProductFlowTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.paths = AppDataPaths(self.root / "数据")
        self.service = create_extended_analysis_service(paths=self.paths)

    def record_counts(self):
        with closing(sqlite3.connect(self.paths.records_db)) as connection:
            return tuple(connection.execute(f"select count(*) from {table}").fetchone()[0]
                         for table in ("record", "batch_record"))

    def test_single_analysis_and_persisted_record_for_each_standard(self):
        for standard, key, values, grade in CASES:
            with self.subTest(standard=standard):
                request = ExtendedRequest({"category_id": key, **values}, EVALUATION_DATE)
                result, record_id = self.service.analyze_and_record(request)
                self.assertEqual(("SUCCESS", standard, grade, grade), (
                    result.evaluation_status, result.standard_code, result.grade, result.ui_conclusion,
                ), result.explanation)
                self.assertTrue(record_id)
                record = self.service.records.load_record(record_id)
                self.assertEqual(standard, record.standard_code)
                self.assertEqual(grade, record.ui_conclusion)
                self.assertEqual(EVALUATION_DATE.isoformat(), record.as_of)
                self.assertEqual(request.values, record.input_snapshot)
                self.assertEqual(key, record.reference_snapshot["profile"])
                self.assertEqual(json.loads(json.dumps(result.thresholds)), record.result_snapshot["thresholds"])
        self.assertEqual((len(CASES), 0), self.record_counts())

    def test_three_grade_climate_product_language_uses_the_owner_terms(self):
        metrics = {
            "unitary_ac": ("seer",),
            "duct_ac": ("eer",),
            "multi_split_ac": ("apf",),
            "heat_pump_chiller": ("labelled_metric",),
        }
        for standard, category, values, _ in CASES:
            if category not in metrics:
                continue
            for value, status, expected, source_term in (
                ("", "INSUFFICIENT_DATA", "无法判定", "无法评价"),
                ("0.50", "SUCCESS", "未达3级", "低于能效限定值"),
            ):
                with self.subTest(standard=standard, status=status):
                    facts = values | dict.fromkeys(metrics[category], value)
                    source = self.service.profiles[category]["evaluate"](facts)
                    self.assertEqual(source["conclusion"], source_term)
                    request = ExtendedRequest({"category_id": category, **facts}, EVALUATION_DATE)
                    result, record_id = self.service.analyze_and_record(request)
                    self.assertEqual((result.evaluation_status, result.grade, result.ui_conclusion),
                                     (status, None, expected))
                    self.assertIn(source["reason"], result.explanation)
                    self.assertEqual(result.thresholds, source.get("thresholds", {}))
                    self.assertEqual(self.service.records.load_record(record_id).ui_conclusion, expected)
        values = next(facts for _, category, facts, _ in CASES if category == "heat_pump_water_heater")
        result = self.service.evaluate(ExtendedRequest(
            {"category_id": "heat_pump_water_heater", **values, "cop": "0.50"}, EVALUATION_DATE,
        ))
        self.assertEqual((result.evaluation_status, result.grade, result.ui_conclusion),
                         ("SUCCESS", None, "低于能效限定值"))

    def test_qt_analysis_and_record_action_for_each_standard(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtTest import QTest
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication, QComboBox, QPushButton
        from equipeffi.presentation.qt.pages.extended_analysis import ExtendedAnalysisPage

        app = QApplication.instance() or QApplication([])
        opened = []
        page = ExtendedAnalysisPage(self.service, SimpleNamespace(open_records=lambda **kw: opened.append(kw)))
        self.addCleanup(page.close)
        page.show()
        app.processEvents()
        for standard, key, values, grade in CASES:
            with self.subTest(standard=standard):
                page.select_standard(standard)
                category_index = page.category.findData(key)
                self.assertGreaterEqual(category_index, 0)
                page.category.setCurrentIndex(category_index)
                app.processEvents()
                if key == "centrifugal_fan":
                    self.assertFalse(page.widgets["pressure_coefficient"].isVisibleTo(page))
                    self.assertFalse(page.widgets["specific_speed"].isVisibleTo(page))
                    values = BASIC_CENTRIFUGAL_FAN
                if key == "submersible_small":
                    values = {field: value for field, value in values.items() if field != "hydraulic_acceptance_grade1"}
                    grade = "无法判定"
                if key == "heat_pump_water_heater":
                    values = values | {"cop": "82"}
                for field, value in values.items():
                    widget = page.widgets[field]
                    control = page.field_rows[field]
                    self.assertTrue(control.isVisibleTo(page), field)
                    if isinstance(widget, QComboBox) and widget.isHidden():
                        button, = [b for b in control.findChildren(QPushButton) if b.text() == value]
                        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
                        self.assertEqual(widget.currentData(), value)
                    elif isinstance(widget, QComboBox):
                        option_index = widget.findData(value)
                        self.assertGreaterEqual(option_index, 0, (field, value))
                        widget.setCurrentIndex(option_index)
                    else:
                        widget.setText(value)
                with patch("equipeffi.presentation.qt.pages.extended_analysis.date", wraps=date) as clock:
                    clock.today.return_value = EVALUATION_DATE
                    QTest.mouseClick(page.button, Qt.MouseButton.LeftButton)
                self.assertEqual(grade, page.result.text().splitlines()[0], page.result.text())
                self.assertFalse(page.record.isHidden())
                QTest.mouseClick(page.record, Qt.MouseButton.LeftButton)
                record = self.service.records.load_record(opened[-1]["record_id"])
                self.assertEqual((standard, grade, EVALUATION_DATE.isoformat()), (
                    record.standard_code, record.ui_conclusion, record.as_of,
                ))
                if key == "centrifugal_fan":
                    self.assertIn("比转速约 56.141038", page.result.text())
                    self.assertIn("依据 D", record.result_snapshot["explanation"])
                    self.assertNotIn("依据 D", page.result.text())
                    derivation = record.result_snapshot["details"]["parameter_derivation"]
                    self.assertEqual("7200", derivation["input_values"]["fan_inlet_flow_m3h"])
                if key == "submersible_small":
                    self.assertEqual("INSUFFICIENT_DATA", record.evaluation_status)
                    self.assertIn("达到1级效率限值", page.result.text())
                if key == "heat_pump_water_heater":
                    self.assertIn("COP超出本工况录入核对区间", page.result.text())
                    self.assertIn(record.result_snapshot["details"]["warnings"][0], page.result.text())
                    self.assertTrue(page.result.text().endswith("已自动保存为历史记录。"))
        self.assertEqual((len(CASES), 0), self.record_counts())

    def test_qt_climate_form_displays_only_applicable_indicators_and_alternatives(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from equipeffi.presentation.qt.pages.extended_analysis import ExtendedAnalysisPage

        app = QApplication.instance() or QApplication([])
        page = ExtendedAnalysisPage(self.service, SimpleNamespace(open_records=lambda **kw: None))
        self.addCleanup(page.close)
        page.show()

        def caption(key):
            return page.field_forms[key].labelForField(page.field_rows[key]).text()

        page.select_standard("GB 19577-2024")
        self.assertTrue(page.form.isRowVisible(page.field_rows["category"]))
        self.assertFalse(page.form.isRowVisible(page.field_rows["labelled_metric"]))
        category = page.widgets["category"]
        category.setCurrentIndex(category.findData("水源高温热泵 / H1a"))
        self.assertIn("COPH", caption("labelled_metric"))
        self.assertIn("W/W", caption("labelled_metric"))
        self.assertNotIn("必填", caption("design_condition"))

        page.select_standard("GB 37479-2019")
        category = page.widgets["category"]
        category.setCurrentIndex(category.findData(DUCT["category"]))
        page.widgets["static_pressure_pa"].setText("1")
        page.widgets["cooling_capacity_w"].setText("4500")
        self.assertIn("制冷能效比 EER", caption("eer"))
        self.assertIn("也可由同点容量和输入功率计算", caption("eer"))
        self.assertIn("未填对应能效指标时必填", caption("eer_cooling_input_w"))
        page.widgets["eer_cooling_input_w"].setText("1250")
        app.processEvents()
        page.evaluate()
        self.assertEqual("1级", page.result.text().splitlines()[0])
        self.assertIsNotNone(page.record_id)

    def test_qt_axial_ratios_and_centrifugal_peak_efficiency(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication, QComboBox
        from equipeffi.presentation.qt.pages.extended_analysis import ExtendedAnalysisPage

        app = QApplication.instance() or QApplication([])
        page = ExtendedAnalysisPage(self.service, SimpleNamespace(open_records=lambda **kw: None))
        self.addCleanup(page.close)
        page.show()
        page.select_standard("GB 19761-2020")

        def fill(category, values):
            page.category.setCurrentIndex(page.category.findData(category))
            app.processEvents()
            for key, value in values.items():
                widget = page.widgets[key]
                if isinstance(widget, QComboBox):
                    widget.setCurrentIndex(widget.findData(value))
                else:
                    widget.setText(value)

        fill("axial_fan", dict(fan_use="一般用途", inlet_box="否", diffuser="否", variable_pitch="否",
                               reversible="否", size_number="6", hub_ratio="0.4", fan_efficiency="76"))
        self.assertTrue(page.form.isRowVisible(page.field_rows["hub_ratio"]))
        self.assertFalse(page.form.isRowVisible(page.field_rows["fan_hub_diameter_mm"]))
        page.evaluate()
        record = self.service.records.load_record(page.record_id)
        self.assertEqual("2级", record.ui_conclusion)
        self.assertEqual("设备技术资料", record.result_snapshot["details"]["parameter_derivation"]["hub_ratio"]["source"])

        fill("centrifugal_fan", BASIC_CENTRIFUGAL_FAN | {"fan_efficiency": "", "fan_peak_input_power_kw": "2.97"})
        power_row = page.field_rows["fan_peak_input_power_kw"]
        self.assertEqual("最高效率点叶轮输入功率（kW，按辅助计算需要填写）", page.form.labelForField(power_row).text())
        page.evaluate()
        record = self.service.records.load_record(page.record_id)
        self.assertEqual("2级", record.ui_conclusion)
        self.assertEqual("80", record.result_snapshot["details"]["parameter_derivation"]["efficiency"]["value"])
        page.category.setCurrentIndex(page.category.findData("centrifugal_fan_external_rotor"))
        power_row = page.field_rows["fan_peak_input_power_kw"]
        self.assertEqual("最高效率点电动机输入功率（kW，按辅助计算需要填写）", page.form.labelForField(power_row).text())

        page.select_standard("GB 28381-2026")
        fill("blower_screw", dict(medium_use="一般用途空气", standard_flow="9.5", pressure_rise="124.11",
                                  blower_input_kw="32.5", blower_actual_flow="10"))
        page.evaluate()
        record = self.service.records.load_record(page.record_id)
        self.assertEqual("2级", record.ui_conclusion)
        self.assertEqual("195", record.result_snapshot["details"]["parameter_derivation"]["value"])

    def test_qt_identity_and_folded_fan_inputs_are_saved_after_blank_guard(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication, QComboBox
        from equipeffi.presentation.qt.pages.extended_analysis import ExtendedAnalysisPage

        app = QApplication.instance() or QApplication([])
        page = ExtendedAnalysisPage(self.service, SimpleNamespace(open_records=lambda **kw: None))
        self.addCleanup(page.close)
        page.show()
        page.select_standard("GB 19761-2020")
        app.processEvents()
        page.evaluate()
        self.assertIn("请先选择设备类别", page.result.text())
        self.assertEqual(self.record_counts(), (0, 0))
        self.assertIsNone(page.category.currentData())

        page.category.setCurrentIndex(page.category.findData("centrifugal_fan"))
        page.evaluate()
        self.assertIn("请先填写设备资料", page.result.text())
        self.assertEqual(self.record_counts(), (0, 0))
        page.fan_report.set_expanded(True)
        inputs = BASIC_CENTRIFUGAL_FAN | {"fan_total_pressure_pa": "",
                          "fan_inlet_stagnation_pressure_pa": "100000",
                          "fan_outlet_stagnation_pressure_pa": "101200"}
        for key, value in inputs.items():
            widget = page.widgets[key]
            if isinstance(widget, QComboBox):
                widget.setCurrentIndex(widget.findData(value))
            else:
                widget.setText(value)
        identity = dict(project_name="工厂抽查", equipment_no="F-03", location="动力车间")
        for key, value in identity.items():
            page.identity_inputs[key].setText(f"  {value}  ")
        page.fan_report.set_expanded(False)
        page.evaluate()
        record = self.service.records.load_record(page.record_id)
        self.assertEqual(record.ui_conclusion, "1级", page.result.text())
        self.assertEqual({key: record.input_snapshot[key] for key in identity}, identity)
        self.assertEqual(record.input_snapshot["fan_inlet_stagnation_pressure_pa"], "100000")

        page.select_standard("GB 19577-2024")
        family = page.findChild(QComboBox, "chillerTypeFilter")
        family.setCurrentIndex(family.findData("水源高温热泵"))
        self.assertEqual(page.widgets["category"].count(), 11)
        self.assertGreaterEqual(page.widgets["category"].findData("水源高温热泵 / H1a"), 0)
        page.select_standard("GB/T 36561-2018")
        self.assertEqual(page.category_label.text(), "评价项目")

    def test_v610_performance_warning_does_not_prevent_grading_or_batch_record(self):
        template = V610ExtendedTemplateResource()
        batch = create_batch_evaluation_service(paths=self.paths, extended=self.service)
        path = self.root / "核对提示.xlsx"
        _, key, values, grade = next(case for case in CASES if case[1] == "heat_pump_water_heater")
        entry = next(sheet for sheet in template.entry["sheets"] if key in sheet.get("profiles", ()))
        columns = {field["field_id"]: field["column"] for field in entry["fields"]}
        with closing(load_workbook(template.template_path)) as workbook:
            sheet = workbook[entry["sheet_name"]]
            sheet["B4"] = 1
            for field, value in (values | {"cop": 82}).items():
                sheet[f"{columns[field]}4"] = value
            workbook.save(path)

        run = batch.evaluate_workbook(path, as_of=EVALUATION_DATE)
        self.assertEqual({grade: 1}, run.summary.conclusion_rows)
        self.assertEqual(0, run.summary.input_error_rows)
        self.assertEqual((0, 1), self.record_counts())
        stored = batch.open_batch_record(run.batch_record_id)
        warning, = stored.summary["issues"]
        self.assertEqual(("INPUT_WARNING", entry["sheet_name"], 4),
                         (warning["kind"], warning["sheet_name"], warning["row"]))
        self.assertIn("COP超出本工况录入核对区间", warning["reason"])
        with closing(load_workbook(run.result_workbook, read_only=True)) as workbook:
            sheet = workbook[entry["sheet_name"]]
            self.assertEqual(grade, sheet[f"{columns['conclusion']}4"].value)
            self.assertIn("COP超出本工况录入核对区间", sheet[f"{columns['reason']}4"].value)

    def test_v69_real_xlsx_round_trip_and_batch_record(self):
        template = V69ExtendedTemplateResource()
        entry_by_key = {
            key: entry for entry in template.entry["sheets"]
            if entry["contract_revision"] == "extended-input.v1"
            for key in entry["profiles"]
        }
        batch = create_batch_evaluation_service(paths=self.paths, motor_candidate=True, extended=self.service)
        source = self.root / "扩展设备输入.xlsx"
        output = self.root / "扩展设备输出.xlsx"

        with closing(load_workbook(template.template_path)) as workbook:
            def fill_row(key, number, quantity, values):
                entry = entry_by_key[key]
                profile = self.service.profiles[key]
                sheet = workbook[entry["sheet_name"]]
                columns = {(f["field_id"], f["label"], f["unit"]): f["column"] for f in entry["fields"]}
                sheet[f"A{number}"] = f"设备{number}"
                sheet[f"B{number}"] = quantity
                sheet[f"C{number}"] = profile["label"]
                for field, label, unit, _ in profile["fields"]:
                    if field in values:
                        self.assertIn((field, label, unit), columns)
                        sheet[f"{columns[(field, label, unit)]}{number}"] = values[field]

            for _, key, values, _ in CASES:
                fill_row(key, 4, 2, values)
            fill_row("duct_ac", 5, 3, DUCT | {"eer": 2.995})
            fill_row("duct_ac", 6, 1, DUCT | {"eer": 2.9949})
            for number, invalid_quantity in enumerate((None, 0, -1, 1.5), 7):
                fill_row("duct_ac", number, invalid_quantity, DUCT)
            fill_row("heat_pump_chiller", 5, 4, dict(category="饱和蒸汽压力0.4 MPa"))

            duct_entry = entry_by_key["duct_ac"]
            duct_sheet = duct_entry["sheet_name"]
            duct_output = [field["column"] for field in duct_entry["fields"] if field["role"] == "result"]
            for column in duct_output:
                workbook[duct_sheet][f"{column}12"] = "旧表输出"
            workbook.save(source)

        original_bytes = source.read_bytes()
        run = batch.evaluate_workbook(source, destination=output, as_of=EVALUATION_DATE)
        self.assertEqual("", run.batch_record_error)
        self.assertEqual(original_bytes, source.read_bytes())
        self.assertNotEqual(original_bytes, output.read_bytes())
        expected_quantities = {"1级": 16, "一等": 2, "3级": 3, "未达3级": 1, "资料不足": 4}
        self.assertEqual(expected_quantities, run.summary.conclusion_quantities)
        self.assertEqual((16, 26, 26, 4, 0), (
            run.summary.data_row_count, run.summary.total_quantity, run.summary.evaluated_quantity,
            run.summary.input_error_rows, run.summary.execution_error_rows,
        ))
        self.assertEqual((0, 1), self.record_counts())
        stored = batch.open_batch_record(run.batch_record_id)
        self.assertEqual("MULTI", stored.standard_code)
        self.assertEqual("V6.9", stored.template_version)
        self.assertEqual(26, stored.total_quantity)
        self.assertEqual(expected_quantities, stored.summary["conclusion_quantities"])
        self.assertEqual(sha256(original_bytes).hexdigest(), stored.source_workbook_sha256.lower())
        self.assertEqual(sha256(output.read_bytes()).hexdigest(), stored.result_workbook_sha256.lower())
        self.assertEqual({code for code, *_ in CASES}, {
            sheet["standard_code"] for sheet in stored.summary["sheets"] if sheet["data_row_count"]
        })

        with closing(load_workbook(output, read_only=True)) as workbook:
            for _, key, _, grade in CASES:
                entry = entry_by_key[key]
                sheet = workbook[entry["sheet_name"]]
                columns = {f["field_id"]: f["column"] for f in entry["fields"]}
                self.assertEqual(grade, sheet[f"{columns['conclusion']}4"].value)
                self.assertTrue(sheet[f"{columns['reason']}4"].value)
            self.assertEqual(
                ["3级", "未达3级", *(["输入错误"] * 4)],
                [workbook[duct_sheet][f"{duct_output[0]}{n}"].value for n in range(5, 11)],
            )
            self.assertEqual(
                [None, None], [workbook[duct_sheet][f"{column}12"].value for column in duct_output],
            )

        # Reimport actual result bytes, keeping old outcomes outside the input contract.
        previous_bytes = output.read_bytes()
        repeated = batch.evaluate_workbook(
            output, destination=self.root / "重读结果.xlsx", as_of=EVALUATION_DATE, persist=False,
        )
        self.assertEqual(previous_bytes, output.read_bytes())
        self.assertEqual(expected_quantities, repeated.summary.conclusion_quantities)
        self.assertEqual(16, repeated.summary.data_row_count)
        self.assertEqual(4, repeated.summary.input_error_rows)
        self.assertEqual((0, 1), self.record_counts())

    def test_v68_serializes_inherited_boiler_config_cells_in_column_order(self):
        previous = V67BoilerTemplateResource()
        current = V68ExtendedTemplateResource()
        with OOXMLWorkbook(previous.template_path) as old, OOXMLWorkbook(current.template_path) as new:
            old_grid = old.rows("配置")
            new_grid = new.rows("配置")
            config = ElementTree.fromstring(new.archive.read(new._sheets["配置"]))
            for number in range(3, 9):
                row = config.find(f"{{*}}sheetData/{{*}}row[@r='{number}']")
                cell_refs = [cell.attrib["r"] for cell in row.findall("{*}c")]
                inherited = [f"{col}{number}" for col in ("FL", "FM", "FN", "FO", "FP", "FQ", "FR", "FS")]
                listed = [ref for ref in cell_refs if ref in inherited]
                self.assertEqual(listed, [ref for ref in inherited if ref in cell_refs])
                # FL:FO are zero-based indexes 167 through 170.
                self.assertEqual(new_grid[number - 1][167:171], old_grid[number - 1][167:171])
                self.assertTrue(all(new_grid[number - 1][167:171]))

    def test_wps_resaved_configuration_names_and_grouped_compressor_validations(self):
        resource = V68ExtendedTemplateResource()
        source = resource.template_path
        with OOXMLWorkbook(source) as workbook:
            compressor_part = workbook._sheets["空压机"]

        def make_copy(target, defect):
            with ZipFile(source) as workbook, ZipFile(target, "w") as copy:
                config = ElementTree.fromstring(workbook.read("xl/workbook.xml"))
                names = config.find("{*}definedNames")
                for item in names:
                    if (item.text or "").startswith("'配置'!"):
                        item.text = "配置!" + item.text[len("'配置'!"):]
                motor = next(item for item in names if item.get("name") == "EV_MOTOR_V65_CATEGORY")
                if defect == "changed_named_range":
                    motor.text = motor.text.replace("$EW$15", "$EW$14")
                elif defect == "duplicate_name":
                    names.append(deepcopy(motor))

                sheet = ElementTree.fromstring(workbook.read(compressor_part))
                validations = sheet.find("{*}dataValidations")
                h = next(node for node in validations if node.get("sqref") == "H4:H1048576")
                i = next(node for node in validations if node.get("sqref") == "I4:I1048576")
                areas = {"shortened_area": "I4:I1048575",
                         "duplicate_area": "I4:I1048576 H4:H1048576"}
                h.set("sqref", "H4:H1048576 " + areas.get(defect, i.get("sqref")))
                if defect == "changed_formula":
                    h.find("{*}formula1").text = "1"
                validations.remove(i)
                validations.set("count", str(len(validations)))
                replacements = {"xl/workbook.xml": ElementTree.tostring(config),
                                compressor_part: ElementTree.tostring(sheet)}
                for item in workbook.infolist():
                    copy.writestr(item, replacements.get(item.filename) or workbook.read(item))

        readable = self.root / "wps-equivalent.xlsx"
        make_copy(readable, None)
        reader = UnifiedWorkbookReader(extended_profiles=self.service.profiles)
        self.assertEqual(len(reader.read(readable).sheets), 15)
        for defect, message in (
            ("changed_named_range", "命名范围EV_MOTOR_V65_CATEGORY不一致"),
            ("duplicate_name", "命名范围EV_MOTOR_V65_CATEGORY不一致"),
            ("shortened_area", "空压机I列验证或容量范围不一致"),
            ("duplicate_area", "空压机验证列不一致"),
            ("changed_formula", "空压机H列验证或容量范围不一致"),
        ):
            with self.subTest(defect=defect):
                broken = self.root / f"{defect}.xlsx"
                make_copy(broken, defect)
                with self.assertRaisesRegex(OOXMLReadError, message):
                    reader.read(broken)


if __name__ == "__main__":
    unittest.main()
