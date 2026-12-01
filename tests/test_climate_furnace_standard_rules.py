"""Clause and source-row expectations at the extended Application boundary."""

from contextlib import closing
from datetime import date
from fractions import Fraction
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from openpyxl import load_workbook

from equipeffi.application.services.extended_analysis import ExtendedRequest
from equipeffi.composition import create_batch_evaluation_service, create_extended_analysis_service
from equipeffi.infrastructure.excel.extended_sheets import current_download_contract
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths


DUAL_INPUT_CASES = (
    ("GB 19576-2019", "unitary_ac", {"category": "通讯基站"},
     "cop", "3.20", {"cooling_capacity_w": "3200", "cooling_input_w": "1000"}, "COP", "1级"),
    ("GB 37479-2019", "duct_ac", {"category": "全新风机组 / 风冷式 / 小焓差",
                                 "static_pressure_pa": "25", "cooling_capacity_w": "4500"},
     "eer", "3.00", {"eer_cooling_input_w": "1500"}, "EER", "3级"),
    ("GB 21454-2021", "multi_split_ac", {"category": "水冷 / 地下水式", "water_cooling_mode": "单冷型"},
     "eer", "5.00", {"cooling_capacity_w": "5000", "cooling_input_w": "1000"}, "EER", "1级"),
    ("GB 29541-2013", "heat_pump_water_heater", {"heat_source": "空气源", "unit_type": "普通型",
                                             "heating_method": "静态加热", "heating_capacity_kw": "10"},
     "cop", "4.00", {"heating_input_kw": "2.5"}, "COP", "2级"),
    ("GB 19577-2024", "heat_pump_chiller", {"category": "舒适型/水冷式", "cooling_capacity_kw": "265",
                                         "labelled_metric": "6.00"},
     "labelled_secondary_metric", "5.30", {"cooling_input_kw": "50"}, "COPc", "1级"),
    ("GB/T 36561-2018", "furnace_idle_loss", {"furnace": "箱式炉", "special_furnace": "否",
                                          "rated_power": "50", "rated_temperature": "950"},
     "idle_loss_ratio_percent", "20", {"idle_power": "10"}, None, "一等"),
    ("GB/T 36561-2018", "furnace_comparable_electric", {"furnace": "传送式连续炉"},
     "reported_consumption", "330", {"electricity": "660", "equivalent_mass": "2"}, None, "一等"),
    ("GB/T 36561-2018", "furnace_comparable_fuel", {"furnace": "辊底炉"},
     "reported_consumption", "30", {"fuel": "天然气", "fuel_heat": "36000", "fuel_volume": "1465.4",
                                    "equivalent_mass": "66"}, None, "一等"),
)


class ClimateAndFurnaceStandardRules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = create_extended_analysis_service(with_persistence=False)

    def evaluate(self, profile, **values):
        return self.application.evaluate(
            ExtendedRequest(dict(category_id=profile, **values), date(2026, 11, 25))
        )

    def test_qt_keeps_entered_same_point_values_visible_and_checks_conflicts(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication, QComboBox
        from equipeffi.presentation.qt.pages.extended_analysis import ExtendedAnalysisPage

        app = QApplication.instance() or QApplication([])
        with TemporaryDirectory() as directory:
            service = create_extended_analysis_service(paths=AppDataPaths(Path(directory) / "data"))
            page = ExtendedAnalysisPage(service, SimpleNamespace(open_records=lambda **_: None))
            self.addCleanup(page.close)
            page.show()
            app.processEvents()
            for standard, profile, common, field, reported, calculated, metric, grade in DUAL_INPUT_CASES:
                with self.subTest(profile=profile):
                    page.select_standard(standard)
                    page.category.setCurrentIndex(page.category.findData(profile))
                    for key, value in common.items():
                        widget = page.widgets[key]
                        if isinstance(widget, QComboBox):
                            widget.setCurrentIndex(widget.findData(value))
                        else:
                            widget.setText(value)
                    direct = page.widgets[field]
                    direct.setText(reported)
                    self.assertFalse(any(page.form.isRowVisible(page.field_rows[key]) for key in calculated))
                    page.button.click()
                    self.assertEqual(grade, page.result.text().splitlines()[0], page.result.text())
                    direct_record = service.records.load_record(page.record_id)
                    self.assertEqual(reported, direct_record.input_snapshot[field])
                    self.assertFalse(set(calculated) & direct_record.input_snapshot.keys())

                    direct.clear()
                    for key, value in calculated.items():
                        self.assertTrue(page.form.isRowVisible(page.field_rows[key]), key)
                        widget = page.widgets[key]
                        if isinstance(widget, QComboBox):
                            widget.setCurrentIndex(widget.findData(value))
                        else:
                            widget.setText(value)
                    page.button.click()
                    self.assertEqual(grade, page.result.text().splitlines()[0], page.result.text())
                    calculated_record = service.records.load_record(page.record_id)
                    if metric:
                        self.assertEqual("calculated", calculated_record.result_snapshot["details"][
                            "parameter_derivation"][metric]["comparison_source"])

                    direct.setText(reported)
                    self.assertTrue(all(page.form.isRowVisible(page.field_rows[key]) for key in calculated))
                    page.button.click()
                    self.assertEqual(grade, page.result.text().splitlines()[0], page.result.text())
                    checked_record = service.records.load_record(page.record_id)
                    self.assertEqual(calculated, {key: checked_record.input_snapshot[key] for key in calculated})
                    if metric:
                        evidence = checked_record.result_snapshot["details"]["parameter_derivation"][metric]
                        self.assertEqual(("reported", reported), (evidence["comparison_source"], evidence["reported_value"]))
                    direct.setText("1")
                    page.button.click()
                    self.assertIn("不一致", page.result.text())
                    self.assertIsNone(page.record_id)
                    self.assertEqual(direct_record, service.records.load_record(direct_record.record_id))
                    self.assertEqual(calculated_record, service.records.load_record(calculated_record.record_id))

    def test_downloaded_workbook_agrees_with_direct_computed_and_conflicting_inputs(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            paths = AppDataPaths(root / "data")
            extended = create_extended_analysis_service(paths=paths)
            batch = create_batch_evaluation_service(paths=paths, extended=extended)
            template = batch.template_resource
            path = template.download_to(root / "thermal.xlsx")
            checks = []
            with closing(load_workbook(path)) as book:
                for _, profile, common, field, reported, calculated, _, grade in DUAL_INPUT_CASES:
                    entry = next(sheet for sheet in template.entry["sheets"] if profile in sheet.get("profiles", ()))
                    fields = {(key, label, unit) for key, label, unit, _ in extended.profiles[profile]["fields"]}
                    columns = {f["field_id"]: f["column"] for f in current_download_contract(entry)["fields"]
                               if (f["field_id"], f["label"], f["unit"]) in fields
                               or f["field_id"] in {"category_id", "quantity", "conclusion", "reason"}}
                    sheet = book[entry["sheet_name"]]
                    for number, (extras, expected) in enumerate((
                        ({field: reported}, grade),
                        (calculated, grade),
                        (calculated | {field: reported}, grade),
                        (calculated | {field: "1"}, "输入错误"),
                    ), start={"furnace_comparable_electric": 8, "furnace_comparable_fuel": 12}.get(profile, 4)):
                        values = dict(category_id=extended.profiles[profile]["label"], quantity=1) | common | extras
                        for key, value in values.items():
                            sheet[columns[key] + str(number)] = value
                        checks.append((sheet.title, columns, number, expected))
                chiller = book["热泵和冷水机组"]
                chiller["B8"], chiller["D8"], chiller["E8"], chiller["J8"] = 1, "舒适型/水冷式", 265, 5.30
                book.save(path)

            report = batch.evaluate_workbook(path)
            with closing(load_workbook(report.result_workbook, read_only=True)) as book:
                for name, columns, row, expected in checks:
                    with self.subTest(sheet=name, row=row):
                        self.assertEqual(expected, book[name][columns["conclusion"] + str(row)].value)
                        if expected == "输入错误":
                            self.assertIn("不一致", book[name][columns["reason"] + str(row)].value)
                self.assertIn("额定IPLV", book["热泵和冷水机组"]["O8"].value)
            self.assertEqual((33, 8, 0), (report.summary.data_row_count, report.summary.input_error_rows,
                                          report.summary.execution_error_rows))

    def test_same_rating_point_derives_single_ratio(self):
        cases = (
            ("unitary_ac", dict(category="通讯基站", cooling_capacity_w="3200", cooling_input_w="1000"),
             "COP", "cop", "3.20", "1级"),
            ("duct_ac", dict(category="全新风机组 / 风冷式 / 小焓差", static_pressure_pa="25",
                             cooling_capacity_w="2995", eer_cooling_input_w="1000"),
             "EER", "eer", "3.00", "3级"),
            ("multi_split_ac", dict(category="水冷 / 地下水式", water_cooling_mode="单冷型",
                                    cooling_capacity_w="5000", cooling_input_w="1000"),
             "EER", "eer", "5.00", "1级"),
            ("heat_pump_water_heater", dict(heat_source="空气源", unit_type="普通型", heating_method="静态加热",
                                            heating_capacity_kw="10", heating_input_kw="2.5"),
             "COP", "cop", "4.00", "2级"),
            ("heat_pump_chiller", dict(category="舒适型/水冷式", cooling_capacity_kw="265", cooling_input_kw="50",
                                      labelled_metric="6.00"),
             "COPc", "labelled_secondary_metric", "5.30", "1级"),
        )
        for profile, data, metric, field, reported, grade in cases:
            with self.subTest(profile=profile):
                result = self.evaluate(profile, **data)
                self.assertEqual(grade, result.ui_conclusion, result.explanation)
                evidence = result.details["parameter_derivation"][metric]
                self.assertEqual(Fraction(reported), Fraction(evidence["comparison_value"]))
                self.assertIn(evidence["source"], result.references["sources"])
                self.assertEqual(grade, self.evaluate(profile, **data, **{field: reported}).ui_conclusion)
                self.assertEqual("INVALID_INPUT", self.evaluate(profile, **data, **{field: "1.00"}).evaluation_status)

    def test_rating_pair_does_not_replace_seasonal_or_test_specific_indicators(self):
        result = self.evaluate("multi_split_ac", category="风冷单冷", cooling_capacity_w="12000",
                               cooling_input_w="3000", seer="5.50")
        self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
        self.assertIn("EERmin", result.explanation)
        result = self.evaluate("heat_pump_chiller", category="舒适型/水冷式", cooling_capacity_kw="265",
                               cooling_input_kw="50")
        self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
        self.assertIn("IPLV", result.explanation)
        reported = self.evaluate("heat_pump_chiller", category="舒适型/水冷式", cooling_capacity_kw="265",
                                 labelled_secondary_metric="5.30")
        self.assertEqual("INSUFFICIENT_DATA", reported.evaluation_status)
        self.assertIn("额定IPLV", reported.explanation)
        result = self.evaluate("heat_pump_chiller", category="直燃型机组", cooling_capacity_kw="265",
                               cooling_input_kw="50")
        self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
        self.assertNotIn("parameter_derivation", result.details)

    def test_unrounded_quotient_cannot_bypass_report_precision(self):
        base = dict(category="水冷 / 地下水式", water_cooling_mode="单冷型", cooling_capacity_w="5000")
        result = self.evaluate("multi_split_ac", **base, cooling_input_w="999")
        self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
        self.assertIn("D09", result.details["decision_ids"])
        self.assertEqual("1级", self.evaluate("multi_split_ac", **base, cooling_input_w="999", eer="5.00").ui_conclusion)
        self.assertEqual("INVALID_INPUT", self.evaluate("multi_split_ac", **base, cooling_input_w="0").evaluation_status)

    def test_reported_ratios_omit_capacity_when_it_is_only_for_the_calculation(self):
        for profile, values in (
            ("multi_split_ac", dict(category="水冷 / 地下水式", water_cooling_mode="单冷型",
                                    eer="5.00", cooling_input_w="0")),
            ("heat_pump_chiller", dict(category="水源高温热泵 / H1a", labelled_metric="4.00", heating_input_kw="0")),
        ):
            with self.subTest(profile=profile):
                # An incomplete alternate route must not block the rated report.
                result = self.evaluate(profile, **values)
                self.assertEqual("1级", result.ui_conclusion, result.explanation)
                self.assertNotIn("parameter_derivation", result.details)

    def test_unrounded_quotient_and_reported_grade_are_both_traceable(self):
        values = dict(category_id="multi_split_ac", category="水冷 / 地下水式", water_cooling_mode="单冷型",
                      cooling_capacity_w="5000", cooling_input_w="999", eer="1.00")
        with TemporaryDirectory() as directory:
            service = create_extended_analysis_service(paths=AppDataPaths(Path(directory) / "data"))
            request = ExtendedRequest(values, date(2026, 11, 25))
            result, record_id = service.analyze_and_record(request)
            record = service.records.load_record(record_id)

        self.assertEqual(("SUCCESS", "未达3级"), (result.evaluation_status, result.ui_conclusion))
        self.assertEqual(result.ui_conclusion, record.ui_conclusion)
        calculation = result.details["parameter_derivation"]["EER"]
        self.assertEqual("5000/999", calculation["exact_ratio"])
        self.assertEqual("1.00", calculation["comparison_value"])
        self.assertEqual("reported", calculation["comparison_source"])
        self.assertIn(calculation["source"], record.reference_snapshot["sources"])
        self.assertEqual(calculation, record.result_snapshot["details"]["parameter_derivation"]["EER"])
        warning = "EER的计算商 5000/999 W/W 超出规定精度（2 位小数），采用资料值 1.00 W/W。请核对容量、功率和资料指标。"
        self.assertIn(warning, result.input_warnings)
        self.assertIn(warning, record.result_snapshot["explanation"])

    def test_chiller_heating_ratios_use_separate_ratings(self):
        base = dict(category="低环境温度空气源 / 地板采暖型", labelled_metric="4.00",
                    heating_capacity_kw="30", heating_input_kw="10", low_temperature_capacity_kw="20")
        result = self.evaluate("heat_pump_chiller", **base, low_temperature_input_kw="8")
        values = result.details["parameter_derivation"]
        self.assertEqual(("5/2", "3"), (values["COPdh"]["comparison_value"], values["COPh"]["comparison_value"]))
        self.assertEqual("SUCCESS", result.evaluation_status, result.explanation)
        self.assertEqual("INSUFFICIENT_DATA", self.evaluate("heat_pump_chiller", **base).evaluation_status)

    def test_chiller_standalone_heating_and_integrated_cooling_points(self):
        for category, facts, metric, comparison, report_field in (
            ("冷热水型/单热型/地埋管式", dict(heating_capacity_kw="235", heating_input_kw="50"), "COP", "4.70", "labelled_metric"),
            ("水源高温热泵 / H1a", dict(heating_capacity_kw="20", heating_input_kw="5"), "COPH", "4.00", "labelled_metric"),
            ("循环供水式热泵高温热水机组", dict(design_condition="在规定名义工况范围内", heating_capacity_kw="41",
                                           heating_input_kw="10"), "COP", "4.10", "labelled_metric"),
            ("一体式冷水（热泵）机组 / 风冷式", dict(cooling_capacity_kw="27", cooling_input_kw="10",
                                              labelled_metric="4.40"), "COPI", "2.70", "labelled_secondary_metric"),
        ):
            with self.subTest(category=category):
                result = self.evaluate("heat_pump_chiller", category=category, **facts)
                self.assertEqual("1级", result.ui_conclusion, result.explanation)
                self.assertEqual(Fraction(comparison), Fraction(result.details["parameter_derivation"][metric]["comparison_value"]))
                self.assertEqual("1级", self.evaluate("heat_pump_chiller", category=category,
                                                     **(facts | {report_field: comparison})).ui_conclusion)

    def test_unitary_special_scope_and_table_one(self):
        # §1 and Table 1 continuation, printed p. 2, source rows 7–13.
        cases = (
            ("机房风冷", "aeer", "4.00"),
            ("机房水冷", "aeer", "4.20"),
            ("机房乙二醇经济冷却", "aeer", "3.90"),
            ("机房风冷双冷源", "aeer", "3.60"),
            ("机房水冷双冷源", "aeer", "4.10"),
            ("通讯基站", "cop", "3.20"),
            ("恒温恒湿", "aeer", "4.00"),
        )
        for index, (category, metric, value) in enumerate(cases, 7):
            with self.subTest(category=category):
                result = self.evaluate("unitary_ac", category=category, **{metric: value})
                self.assertEqual(result.ui_conclusion, "1级")
                self.assertIn(f"GB 19576-2019 表1 第{index}源行", result.references["sources"])

    def test_unitary_ordinary_pressure_and_water_cooled_capacity(self):
        # Printed pp. 1–2. Source rows 5 and 6 are printed in upper/lower order.
        for capacity, pressure, expected in (
            ("14000", "0", "1级"), ("14000.001", "0", "3级"),
            ("6999.99", "0", "不在范围"), ("14000", "0.01", "不在范围"),
            ("14000", "", "无法判定"),
        ):
            with self.subTest(capacity=capacity, pressure=pressure):
                result = self.evaluate(
                    "unitary_ac", category="普通水冷", cooling_capacity_w=capacity,
                    static_pressure_pa=pressure, iplv="4.00",
                )
                self.assertEqual(result.ui_conclusion, expected)
        result = self.evaluate("unitary_ac", category="通讯基站", static_pressure_pa="1", cop="3.20")
        self.assertEqual(result.evaluation_status, "INSUFFICIENT_DATA")

    def test_duct_tables_one_and_two_boundaries_and_rounding(self):
        # §1, Tables 1–2 and the approved §5.1 / measured rounding interpretations.
        cases = (
            ("风管送风机组 / 水冷式", "14000", "iplv", "3.40", "3级", "表1 第9源行"),
            ("风管送风机组 / 水冷式", "14000.01", "iplv", "3.30", "3级", "表1 第10源行"),
            ("全新风机组 / 风冷式 / 小焓差", "4500", "eer", "2.995", "3级", "表2 第1源行"),
            ("全新风机组 / 风冷式 / 大焓差", "7100", "eer", "3.00", "1级", "表2 第6源行"),
            ("全新风机组 / 风冷式 / 大焓差", "7100.01", "eer", "2.80", "1级", "表2 第7源行"),
            ("全新风机组 / 水冷式（水环式） / 小焓差", "14000", "eer", "4.70", "1级", "表2 第9源行"),
            ("全新风机组 / 水冷式（水环式） / 大焓差", "14000", "eer", "4.40", "1级", "表2 第11源行"),
        )
        for category, capacity, metric, value, expected, source in cases:
            with self.subTest(category=category, capacity=capacity):
                result = self.evaluate(
                    "duct_ac", category=category, cooling_capacity_w=capacity,
                    static_pressure_pa="25", **{metric: value},
                )
                self.assertEqual(result.ui_conclusion, expected)
                self.assertIn(f"GB 37479-2019 {source}", result.references["sources"])

    def test_multi_split_tables_one_to_four(self):
        # §§4.2–4.5. A dash for EERmin over 14 kW is an exemption.
        for data, expected in (
            (dict(category="风冷单冷", cooling_capacity_w="14000", seer="5.50", eer_min="3.60"), "1级"),
            (dict(category="风冷单冷", cooling_capacity_w="14001", seer="5.10"), "1级"),
            (dict(category="风冷热泵", cooling_capacity_w="14000", apf="5.20", eer_min="2.79"), "3级"),
            (dict(category="风冷热泵", cooling_capacity_w="14000", apf="5.20", eer_min="2.795"), "资料不足"),
            (dict(category="水冷 / 地下水式", water_cooling_mode="单冷型", eer="5.00"), "1级"),
            (dict(category="水冷 / 地下水式", water_cooling_mode="热泵型", eer="5.00"), "1级"),
            (dict(category="低环境温度空气源", heating_capacity_w="18000", hspf="3.4",
                  cop_minus12="2.20", cop_minus20="1.79"), "未达3级"),
            (dict(category="低环境温度空气源", heating_capacity_w="18001", hspf="3.4",
                  cop_minus12="2.20", cop_minus20="1.79"), "1级"),
        ):
            with self.subTest(data=data):
                self.assertEqual(self.evaluate("multi_split_ac", **data).ui_conclusion, expected)

    def test_water_heater_low_temperature_table_one_routes(self):
        # §§4.1–4.2, Table 1 rows 3, 7–9. At exactly 10 kW use the upper group.
        for capacity, method, pump, cop, expected, row in (
            ("9.99", "一次加热", "", "3.80", "1级", 3),
            ("10", "一次加热", "", "3.80", "2级", 7),
            ("10", "循环加热", "不提供水泵", "3.60", "3级", 8),
            ("10", "循环加热", "提供水泵", "3.595", "2级", 9),
        ):
            with self.subTest(row=row):
                result = self.evaluate(
                    "heat_pump_water_heater", heat_source="空气源", unit_type="低温型",
                    heating_capacity_kw=capacity, heating_method=method, with_pump=pump, cop=cop,
                )
                self.assertEqual(result.ui_conclusion, expected)
                self.assertIn(f"GB 29541-2013 表1 第{row}源行", result.references["sources"])
        result = self.evaluate(
            "heat_pump_water_heater", heat_source="空气源", unit_type="低温型",
            heating_capacity_kw="10", heating_method="循环加热", cop="4",
        )
        self.assertEqual(result.evaluation_status, "INSUFFICIENT_DATA")

    def test_chiller_tables_one_to_eight(self):
        # §§4.2, 5.3 and Tables 1–8. Keep multi-metric cases pending issue 002.
        for table, category, data, expected in (
            (1, "舒适型/水冷式（表1季节或部分负荷通道）", dict(cooling_capacity_kw="300"), "无法判定"),
            (2, "舒适型/水冷式（表2满负荷通道）", dict(cooling_capacity_kw="300"), "无法判定"),
            (3, "低环境温度空气源 / 地板采暖型", dict(heating_capacity_kw="35"), "无法判定"),
            (4, "冷热水型/单热型/地埋管式",
             dict(heating_capacity_kw="260", labelled_metric="4.70", measured_metric="4.70"), "1级"),
            (5, "饱和蒸汽压力0.4 MPa", {}, "资料不足"),
            (6, "水源高温热泵 / H1b", dict(labelled_metric="4.50", measured_metric="4.19"), "1级"),
            (7, "间接蒸发冷却复合式 / 外冷式",
             dict(cooling_capacity_kw="100", labelled_metric="16.0", measured_metric="15.99"), "1级"),
            (8, "一体式冷水（热泵）机组 / 冷却塔式", dict(cooling_capacity_kw="100"), "无法判定"),
        ):
            with self.subTest(table=table):
                result = self.evaluate("heat_pump_chiller", category=category, **data)
                self.assertEqual(result.ui_conclusion, expected)
                self.assertTrue(any(f"表{table} " in reference for reference in result.references["sources"]))

    def test_chiller_table_six_design_condition_exclusion(self):
        # Printed p. 5, Table 6 footnote. Design condition can exclude a classified unit.
        for category, labelled in (("水源高温热泵 / H1a", "4.00"), ("循环供水式热泵高温热水机组", "4.10")):
            for condition, expected in (
                ("在规定名义工况范围内", "SUCCESS"),
                ("超出规定名义工况范围", "OUT_OF_STANDARD_SCOPE"),
                ("不确定", "INSUFFICIENT_DATA"),
            ):
                with self.subTest(category=category, condition=condition):
                    result = self.evaluate(
                        "heat_pump_chiller", category=category, design_condition=condition,
                        labelled_metric=labelled, measured_metric=labelled,
                    )
                    self.assertEqual(result.evaluation_status, expected)
                    self.assertIn("GB 19577-2024 表6注", result.references["sources"])

        no_h_code = self.evaluate(
            "heat_pump_chiller", category="循环供水式热泵高温热水机组",
            labelled_metric="4.10", measured_metric="4.10",
        )
        self.assertEqual(no_h_code.evaluation_status, "INSUFFICIENT_DATA")

    def test_furnace_tables_eight_to_eleven_distinct_outcomes(self):
        # Chapter 7.1.2–7.4, printed pp. 8–11. These are separate equipment indicators.
        electric = self.evaluate(
            "furnace_comparable_electric", furnace="传送式连续炉", equivalent_mass="1", electricity="330",
        )
        self.assertEqual(electric.ui_conclusion, "一等")
        fuel = self.evaluate(
            "furnace_comparable_fuel", furnace="罩式炉", equivalent_mass="10",
            fuel="发生炉煤气", fuel_volume="100", fuel_heat="5500",
        )
        self.assertEqual(fuel.evaluation_status, "SUCCESS")
        self.assertEqual(fuel.ui_conclusion, "一等")
        surface = self.evaluate(
            "furnace_surface_rise", furnace="间歇式电阻炉", rated_temperature="950",
            shell_rise="40", door_rise="65",
        )
        self.assertEqual(surface.ui_conclusion, "炉壳温升：一等；炉门或炉盖温升：三等")
        for time, expected in (("2", "符合"), ("2.000001", "不符合")):
            heatup = self.evaluate(
                "furnace_heatup_time", furnace="底装料立式多用炉", large_volume="否", heatup_time=time,
            )
            self.assertEqual(heatup.ui_conclusion, expected)

    def test_furnace_table_twelve_accepts_reported_percent(self):
        # §7.5, Table 12, printed p. 11. Reported percentage R is the compared indicator.
        base = dict(furnace="箱式炉", rated_power="60", rated_temperature="950", special_furnace="否")
        for reported, expected in (("20", "一等"), ("20.000001", "二等"), ("26", "三等"), ("26.01", "超出三等限值")):
            with self.subTest(reported=reported):
                result = self.evaluate("furnace_idle_loss", **base, idle_loss_ratio_percent=reported)
                self.assertEqual(result.ui_conclusion, expected)
        self.assertEqual(self.evaluate("furnace_idle_loss", **base, idle_power="12").ui_conclusion, "一等")
        self.assertEqual(
            self.evaluate("furnace_idle_loss", **base, idle_loss_ratio_percent="20", idle_power="12").ui_conclusion, "一等",
        )
        invalid_unit = self.evaluate("furnace_idle_loss", **base, idle_loss_ratio_percent="20%")
        self.assertEqual(invalid_unit.evaluation_status, "INVALID_INPUT")
        mismatch = self.evaluate("furnace_idle_loss", **base, idle_loss_ratio_percent="20", idle_power="13")
        self.assertEqual(mismatch.evaluation_status, "INVALID_INPUT")
        self.assertEqual(self.evaluate("furnace_idle_loss", **base).evaluation_status, "INSUFFICIENT_DATA")

    def test_furnace_table_twelve_continued_power_and_temperature_adjustment(self):
        # Printed p. 12. The vacuum furnace row includes exactly 40 kW.
        base = dict(furnace="真空电阻炉", special_furnace="否", idle_power="9.2")
        for power, temperature, expected in (
            ("39.999", "950", "OUT_OF_STANDARD_SCOPE"),
            ("40", "950", "SUCCESS"),
            ("40", "799.9", "SUCCESS"),
            ("40", "1050.1", "SUCCESS"),
        ):
            with self.subTest(power=power, temperature=temperature):
                result = self.evaluate("furnace_idle_loss", **base, rated_power=power, rated_temperature=temperature)
                self.assertEqual(result.evaluation_status, expected)
        self.assertEqual(self.evaluate("furnace_idle_loss", **base, rated_power="40", rated_temperature="950").grade, "一等")
