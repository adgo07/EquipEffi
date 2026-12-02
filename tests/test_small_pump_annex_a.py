"""GB/T 25409—2025 §4.3.3 and Annex A through the single-device service."""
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


ANNEX_EXAMPLE = {
    "category_id": "submersible_small",
    "pump_variant": "QS",
    "pump_model": "QS25-24/2-3",
    "rated_power": "3",
    "pump_unit_efficiency": "48.4993",
    "small_pump_motor_basis": "三相异步／充水式／2极",
    "pump_large_specific_speed": "136.8",
    "thrust_disc_sliding_bearing": "否",
    "hydraulic_acceptance_grade1": "1B",
    "hydraulic_acceptance_grade23": "2B",
}


class SmallPumpAnnexAApplicationTests(unittest.TestCase):
    def setUp(self):
        self.service = create_extended_analysis_service(with_persistence=False)

    def evaluate(self, **updates):
        values = ANNEX_EXAMPLE | {"small_pump_impeller_suction": "单吸"} | updates
        return self.service.evaluate(ExtendedRequest(values, date(2026, 11, 25)))

    def test_original_example_remains_exact_through_grade_comparison(self):
        # A.2.2, A.1 row Q25 multistage, A.3 zero band, table 5 water/2-pole.
        # 67.7 × 70.9 / 100 − 1.5 = 46.4993; 46.5 is the example's display.
        for metric, grade in (("48.499299", "2级"), ("48.4993", "1级")):
            with self.subTest(metric=metric):
                result = self.evaluate(pump_unit_efficiency=metric, pump_large_specific_speed="")
                self.assertEqual(grade, result.grade)
                self.assertEqual(("48.50", "47.50"), result.thresholds[:2])
                self.assertEqual(Fraction("48.4993"), Fraction(result.references["exact_thresholds"][0]))
                references = result.references
                for label in ("表A.1", "表A.3", "表5", "式(A.2)", "GB/T 7021-2019",
                              "2级，以 2900 r/min", "比转数约 136.811839", "比转数四次方"):
                    self.assertIn(label, str(references["sources"]))
                self.assertIn("gbt25409_2025_small_pump_annex_a.json", references["source_sha256"])
                self.assertIn("gbt25409_2025_small_pump_points.json", references["source_sha256"])

    def test_zero_band_boundary_and_discrete_point(self):
        for ns in ("120", "210", "220"):
            with self.subTest(ns=ns):
                result = self.evaluate(pump_large_specific_speed=ns)
                expected = "48.2866" if ns == "220" else "48.4993"
                self.assertEqual(Fraction(expected), Fraction(result.references["exact_thresholds"][0]))
        result = self.evaluate(pump_large_specific_speed="210.00001")
        self.assertEqual("1级", result.grade)
        self.assertIn("图A.4 PDF32", str(result.references["sources"]))
        self.assertNotIn("exact_thresholds", result.references)

    def test_confirmed_bearing_correction_is_applied_after_equation(self):
        result = self.evaluate(thrust_disc_sliding_bearing="是")
        self.assertEqual(Fraction("46.4993"), Fraction(result.references["exact_thresholds"][0]))
        self.assertIn("4.3.4", str(result.references["sources"]))
        for updates in ({"thrust_disc_sliding_bearing": ""}, {"small_pump_motor_basis": "三相异步（按型号和表点）"}):
            with self.subTest(updates=updates):
                result = self.evaluate(**updates)
                self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
        result = self.evaluate(small_pump_motor_basis="三相异步／干式／2极")
        self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
        self.assertIn("不一致", result.explanation)

    def test_explicit_point_wins_and_basic_table_dash_is_preserved(self):
        table_point = self.evaluate(
            pump_variant="其他", rated_power="15", pump_model="QXN500-7.5-15H",
            small_pump_motor_basis="三相异步／干式／4极", pump_large_specific_speed="435.2",
            pump_unit_efficiency="69", small_pump_semi_open_impeller="是",
        )
        self.assertIn("表2 序18", str(table_point.references["sources"]))
        self.assertNotIn("gbt25409_2025_small_pump_annex_a.json", table_point.references["source_sha256"])
        table_dash = self.evaluate(
            pump_variant="QX和Q", rated_power="0.25", pump_model="QX1.5-12-0.25",
            small_pump_motor_basis="三相异步／干式／2极", pump_large_specific_speed="40",
        )
        self.assertEqual("INSUFFICIENT_DATA", table_dash.evaluation_status)
        self.assertNotIn("gbt25409_2025_small_pump_annex_a.json", table_dash.references["source_sha256"])

    def test_mixed_impeller_and_internal_mount_corrections(self):
        # Off-table head, with the same exact A.1 flow, zero band and motor row as A.2.3.
        inputs = dict(pump_variant="其他", rated_power="15", pump_model="QXN500-7.6-15H",
                      small_pump_motor_basis="三相异步／干式／4极", pump_large_specific_speed="",
                      pump_unit_efficiency="72")
        for bearing, half_open, expected in (
            ("否", "是", "70.8322"), ("否", "否", "72.8322"), ("是", "是", "68.8322"),
        ):
            with self.subTest(bearing=bearing, half_open=half_open):
                result = self.evaluate(**inputs, thrust_disc_sliding_bearing=bearing,
                                       small_pump_semi_open_impeller=half_open)
                self.assertEqual(Fraction(expected), Fraction(result.references["exact_thresholds"][0]))
                self.assertIn("1级，以 1450 r/min", str(result.references["sources"]))
        result = self.evaluate(**inputs)
        self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
        self.assertIn("半开式", result.explanation)

    def test_semi_internal_mount_at_an_exact_annex_point(self):
        # PDF8 §4.1.2 b), PDF9 §4.3.3 a), b), §4.3.4.
        # Q500 uses 83.7% (lower) or 80.7% (upper); table 5 dry 4-pole gives 90.6%.
        inputs = dict(pump_variant="其他", rated_power="15",
                      small_pump_motor_basis="三相异步／干式／4极", pump_large_specific_speed="",
                      pump_unit_efficiency="72", small_pump_semi_open_impeller="是")
        for model, bearing, limit in (
            ("QXB500-7.6-15H", "否", "70.8322"),
            ("QXB500-7.6-15H", "是", "68.8322"),
            ("QB500-7.6-15H", "否", "68.1142"),
        ):
            with self.subTest(model=model, bearing=bearing):
                result = self.evaluate(**inputs, pump_model=model, thrust_disc_sliding_bearing=bearing)
                self.assertEqual("1级", result.grade, result.explanation)
                self.assertEqual(Fraction(limit), Fraction(result.references["exact_thresholds"][0]))
                sources = str(result.references["sources"])
                self.assertEqual(1, sources.count("半内装式减5个百分点"))
                self.assertIn("半开式叶轮减2个百分点", sources)

        mismatched = self.evaluate(**(inputs | {"pump_variant": "QX和Q"}), pump_model="QXB500-7.6-15H")
        self.assertEqual("INSUFFICIENT_DATA", mismatched.evaluation_status)
        self.assertIn("与所选型式不一致", mismatched.explanation)

    def test_semi_internal_mount_is_distinct_from_the_basic_table_column(self):
        # PDF12 table 2 has a QXN column and no QXB column at Q500/H7.5/15 kW.
        inputs = dict(pump_variant="其他", rated_power="15", specified_flow="500", specified_head="7.5",
                      small_pump_motor_basis="三相异步／干式／4极", pump_large_specific_speed="",
                      pump_unit_efficiency="75", small_pump_semi_open_impeller="是")
        for model in ("QXB500-7.5-15H", ""):
            with self.subTest(model=model):
                result = self.evaluate(**inputs, pump_model=model)
                self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
                self.assertIn("规定机组效率", result.explanation)
                report = self.evaluate(**inputs, pump_model=model, specified_unit_efficiency="67")
                self.assertEqual(Fraction("70.5"), Fraction(report.references["exact_thresholds"][0]))
                self.assertIn("用户资料的规定机组效率", str(report.references["sources"]))

        exact = self.evaluate(**inputs, pump_model="QXN500-7.5-15H", thrust_disc_sliding_bearing="是")
        self.assertEqual(Fraction("68.8"), Fraction(exact.references["exact_thresholds"][0]))
        self.assertIn("表2 序18", str(exact.references["sources"]))
        self.assertNotIn("内装式减5个百分点", str(exact.references["sources"]))

    def test_semi_internal_axial_upper_mount_keeps_its_own_correction(self):
        inputs = dict(pump_variant="其他", rated_power="5.5", small_pump_motor_basis="三相异步／干式／2极",
                      pump_large_specific_speed="", pump_unit_efficiency="70")
        # 76.6 × 87/100 − 2 − 5 + 3.5, with the additional 3-point drop for upper mount only.
        for model, expected in (("QB250-5.5-5.5Z", "60.142"), ("QXB250-5.5-5.5Z", "63.142")):
            with self.subTest(model=model):
                result = self.evaluate(**inputs, pump_model=model)
                self.assertEqual(Fraction(expected), Fraction(result.references["exact_thresholds"][0]))

    def test_axial_upper_dry_correction_from_table_and_figure(self):
        inputs = dict(pump_variant="QX和Q", rated_power="5.5", pump_model="Q250-5.5-5.5Z",
                      small_pump_motor_basis="三相异步／干式／2极", pump_unit_efficiency="70")
        result = self.evaluate(**inputs, pump_large_specific_speed="800")
        # 76.6 × 87/100 − 2 − 3 + 3.5 = 65.142.
        self.assertEqual(Fraction("65.142"), Fraction(result.references["exact_thresholds"][0]))
        result = self.evaluate(**inputs, pump_large_specific_speed="834")
        self.assertEqual("1级", result.grade)
        self.assertIn("图A.6 PDF32", str(result.references["sources"]))
        lower, upper = map(Fraction, result.references["graph_threshold_bounds"][0])
        # PDF30 §A.2.4 explicitly reads the Fig. A.6 allowance as 0.03 percentage points.
        self.assertLess(lower, Fraction("65.1159"))
        self.assertGreater(upper, Fraction("65.1159"))
        self.assertNotIn("exact_thresholds", result.references)
        missing = self.evaluate(**inputs, pump_large_specific_speed="1601")
        self.assertEqual("INSUFFICIENT_DATA", missing.evaluation_status)
        self.assertIn("原图没有可核对的比转数", missing.explanation)

    def test_no_synchronous_speed_or_measured_head_substitution(self):
        result = self.evaluate(pump_large_specific_speed="", pump_motor_synchronous_speed="1500",
                               head_at_rated_flow="1")
        self.assertEqual("1级", result.grade)
        self.assertIn("规定总扬程 24 m，2级，以 2900 r/min", str(result.references["sources"]))
        conflict = self.evaluate(pump_large_specific_speed="", specified_head="12")
        self.assertEqual("INSUFFICIENT_DATA", conflict.evaluation_status)
        self.assertIn("已填规定扬程不一致", conflict.explanation)

    def test_report_basis_remains_available_for_graph_only_models(self):
        result = self.evaluate(pump_large_specific_speed="210.00001", specified_unit_efficiency="46.5")
        self.assertEqual(Fraction("48.5"), Fraction(result.references["exact_thresholds"][0]))
        self.assertIn("用户资料的规定机组效率", str(result.references["sources"]))

    def test_annex_needs_documented_suction_type_and_halves_double_suction_flow(self):
        unknown = self.evaluate(pump_large_specific_speed="", small_pump_impeller_suction="")
        self.assertEqual("INSUFFICIENT_DATA", unknown.evaluation_status)
        self.assertIn("单吸或双吸", unknown.explanation)
        report = self.evaluate(pump_large_specific_speed="", small_pump_impeller_suction="",
                               specified_unit_efficiency="46.4993")
        self.assertEqual("1级", report.grade)
        double = self.evaluate(pump_large_specific_speed="", small_pump_impeller_suction="双吸")
        self.assertEqual("1级", double.grade)
        sources = str(double.references["sources"])
        self.assertIn("双吸叶轮入口流量 1/288 m³/s", sources)
        self.assertIn("比转数约 96.740579", sources)

    def test_curve_reads_only_within_source_and_preserves_table_dash(self):
        for model, expected_label in (
            ("QS25.001-24/2-3", "原图取值区间可能影响"),
            ("QS400-5/2-3", "横杠"),
        ):
            with self.subTest(model=model):
                result = self.evaluate(pump_model=model)
                self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
                self.assertIn(expected_label, result.explanation)
        incomplete = self.evaluate(pump_model="", specified_flow="25", specified_head="24")
        self.assertEqual("INSUFFICIENT_DATA", incomplete.evaluation_status)
        self.assertNotIn("gbt25409_2025_small_pump_annex_a.json", incomplete.references["source_sha256"])

    def test_multistage_flow_figure_requires_both_bounds_to_support_grade(self):
        inputs = dict(pump_model="QS26-24/2-3", pump_large_specific_speed="")
        clear = self.evaluate(**inputs, pump_unit_efficiency="50")
        self.assertEqual("1级", clear.grade)
        self.assertIn("图A.2 PDF31", str(clear.references["sources"]))
        self.assertNotIn("exact_thresholds", clear.references)
        # The raw curve at 26 m³/h is about 68% (between the horizontal 67.5 and 70 grids).
        low, high = map(Fraction, clear.references["graph_threshold_bounds"][0])
        reference = Fraction("68") * Fraction(".709") - Fraction("1.5") + 2
        self.assertLess(low, reference)
        self.assertGreater(high, reference)
        ambiguous = self.evaluate(**inputs, pump_unit_efficiency="48.6")
        self.assertEqual("INSUFFICIENT_DATA", ambiguous.evaluation_status)
        self.assertIn("可确认达到2级效率限值", ambiguous.explanation)
        resolved = self.evaluate(**inputs, pump_unit_efficiency="48.6", specified_unit_efficiency="46.5")
        self.assertEqual("1级", resolved.grade)
        self.assertEqual(Fraction("48.5"), Fraction(resolved.references["exact_thresholds"][0]))

    def test_multistage_mixed_flow_uses_a2_and_mixed_specific_speed(self):
        result = self.evaluate(
            pump_variant="其他", pump_model="QYXB25-6/2-3H", rated_power="3",
            small_pump_motor_basis="三相异步／充油式／2极", pump_large_specific_speed="",
            small_pump_semi_open_impeller="是", pump_unit_efficiency="48",
        )
        # PDF29 §A.1.2 explicitly includes Fig. A.2; Q25 multistage gives 67.7%.
        self.assertEqual("1级", result.grade, result.explanation)
        self.assertEqual(Fraction("45.8843"), Fraction(result.references["exact_thresholds"][0]))
        sources = str(result.references["sources"])
        self.assertIn("表A.4 PDF34 比转数 325～475 修正为零", sources)
        self.assertIn("半内装式减5个百分点", sources)

    def test_unlisted_motor_guarantee_can_come_from_the_report(self):
        inputs = dict(pump_variant="QDX和QD", pump_model="QDX1.5-33-0.75", rated_power="0.75",
                      small_pump_motor_basis="单相电容起动异步／干式／2极（按资料）",
                      pump_large_specific_speed="16", pump_unit_efficiency="12")
        no_report = self.evaluate(**inputs)
        self.assertEqual("INSUFFICIENT_DATA", no_report.evaluation_status)
        result = self.evaluate(**inputs, rated_motor_efficiency="78")
        self.assertEqual("1级", result.grade, result.explanation)
        sources = str(result.references["sources"])
        self.assertIn("用户资料的电动机额定效率保证值", sources)
        self.assertIn("图A.4 PDF32", sources)
        low, high = map(Fraction, result.references["graph_threshold_bounds"][0])
        # §A.1.5 independently reads the Fig. A.4 correction at n_s=16 as 29 points.
        oracle = (42 - 29) * Fraction(".78") - Fraction("1.5") + 2
        self.assertLess(low, oracle)
        self.assertGreater(high, oracle)

    def test_qt_annex_fields_and_history_for_original_example(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication, QComboBox, QPushButton
        from equipeffi.presentation.qt.pages.extended_analysis import ExtendedAnalysisPage

        app = QApplication.instance() or QApplication([])
        with TemporaryDirectory() as directory:
            service = create_extended_analysis_service(paths=AppDataPaths(Path(directory) / "data"))
            page = ExtendedAnalysisPage(service, SimpleNamespace(open_records=lambda **_: None))
            self.addCleanup(page.close)
            page.show()
            app.processEvents()
            page.select_standard("GB 32030-2022")
            page.category.setCurrentIndex(page.category.findData(ANNEX_EXAMPLE["category_id"]))
            ns = page.field_rows["pump_large_specific_speed"]
            half_open = page.field_rows["small_pump_semi_open_impeller"]
            suction = page.field_rows["small_pump_impeller_suction"]
            self.assertFalse(page.form.isRowVisible(ns))
            self.assertFalse(page.form.isRowVisible(suction))
            for key, value in ANNEX_EXAMPLE.items():
                if key == "category_id":
                    continue
                widget = page.widgets[key]
                if key in ("hydraulic_acceptance_grade1", "hydraulic_acceptance_grade23",
                           "pump_large_specific_speed"):
                    self.assertFalse(page.field_rows[key].isVisibleTo(page))
                    continue
                self.assertTrue(page.field_rows[key].isVisibleTo(page), key)
                if isinstance(widget, QComboBox):
                    widget.setCurrentIndex(widget.findData(value))
                else:
                    widget.setText(value)
            self.assertFalse(page.form.isRowVisible(half_open))
            self.assertTrue(page.form.isRowVisible(suction))
            single, = [b for b in suction.findChildren(QPushButton) if b.text() == "单吸"]
            single.click()
            self.assertEqual(page.widgets["small_pump_impeller_suction"].currentData(), "单吸")
            page.button.click()
            self.assertEqual("无法判定", page.result.text().splitlines()[0])
            self.assertIn("达到1级效率限值", page.result.text())
            record = service.records.load_record(page.record_id)
            self.assertIsNone(record.grade)
            self.assertFalse(record.input_snapshot.get("pump_large_specific_speed"))
            self.assertEqual(Fraction("48.4993"), Fraction(record.reference_snapshot["exact_thresholds"][0]))
            page.widgets["pump_variant"].setCurrentIndex(page.widgets["pump_variant"].findData("其他"))
            page.widgets["rated_power"].setText("15")
            page.widgets["pump_model"].setText("QXN500-7.6-15H")
            self.assertTrue(page.form.isRowVisible(half_open))
            page.widgets["pump_model"].setText("QXN500-7.5-15H")
            self.assertFalse(page.form.isRowVisible(ns))
            self.assertFalse(page.form.isRowVisible(half_open))
            self.assertFalse(page.form.isRowVisible(suction))

    def test_v69_excel_and_batch_evidence_distinguish_annex_and_direct_point(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            paths = AppDataPaths(root / "data")
            service = create_extended_analysis_service(paths=paths)
            batch = create_batch_evaluation_service(paths=paths, extended=service)
            entry = next(item for item in batch.template_resource.entry["sheets"]
                         if item["sheet_name"] == "潜水电泵")
            columns = {item["field_id"]: item["column"] for item in entry["fields"]}
            source, output = root / "annex-source.xlsx", root / "annex-result.xlsx"
            with closing(load_workbook(batch.template_resource.template_path)) as workbook:
                sheet = workbook["潜水电泵"]
                rows = (
                    (4, 2, ANNEX_EXAMPLE),
                    (5, 3, ANNEX_EXAMPLE | {
                        "pump_variant": "其他", "pump_model": "QXN500-7.5-15H", "rated_power": "15",
                        "pump_unit_efficiency": "75", "small_pump_motor_basis": "三相异步／干式／4极",
                        "pump_large_specific_speed": "435.2", "small_pump_semi_open_impeller": "是",
                    }),
                )
                legacy_report = rows[1][2] | {
                    "pump_model": "", "specified_flow": "500", "specified_head": "7.5",
                    "specified_unit_efficiency": "67",
                }
                rows += ((6, 1, legacy_report),
                         (7, 1, legacy_report | {"specified_unit_efficiency": "=66+1"}))
                for number, quantity, values in rows:
                    row = values | {"device_name": f"验证样例{number}", "quantity": quantity,
                                    "category_id": service.profiles["submersible_small"]["label"]}
                    for key, value in row.items():
                        sheet[f"{columns[key]}{number}"] = value
                sheet[f"{columns['conclusion']}6"] = '="旧结论"'
                workbook.save(source)
            source_bytes = source.read_bytes()
            run = batch.evaluate_workbook(source, destination=output, as_of=date(2026, 11, 25))
            self.assertEqual("", run.batch_record_error)
            self.assertEqual({"1级": 6}, run.summary.conclusion_quantities)
            self.assertEqual(source_bytes, source.read_bytes())
            self.assertEqual(1, run.summary.input_error_rows)
            issue = next(issue for issue in run.summary.issues if issue.row_number == 7)
            self.assertIn("请填写固定值", issue.reason)
            stored = batch.open_batch_record(run.batch_record_id)
            annex, direct, report, formula_input = stored.summary["extended_row_evidence"]["潜水电泵"]
            self.assertEqual((2, 3), (annex["quantity"], direct["quantity"]))
            self.assertEqual(Fraction("48.4993"), Fraction(annex["exact_thresholds"][0]))
            self.assertEqual(Fraction("70.8"), Fraction(direct["exact_thresholds"][0]))
            self.assertIn("表A.1", str(annex["sources"]))
            self.assertIn("表2 序18", str(direct["sources"]))
            self.assertEqual(Fraction("70.5"), Fraction(report["exact_thresholds"][0]))
            self.assertIn("用户资料的规定机组效率", str(report["sources"]))
            self.assertEqual("INVALID_INPUT", formula_input["evaluation_status"])
            sheet_record = next(item for item in stored.summary["sheets"] if item["sheet_name"] == "潜水电泵")
            pack_name = "gbt25409_2025_small_pump_annex_a.json"
            packs = sheet_record["evaluation_provenance"]
            self.assertIn(pack_name, packs[annex["provenance_index"]]["source_sha256"])
            self.assertNotIn(pack_name, packs[direct["provenance_index"]]["source_sha256"])
            with closing(load_workbook(output, read_only=True)) as workbook:
                sheet = workbook["潜水电泵"]
                self.assertEqual(("1级", "1级", "1级", "输入错误"),
                                 tuple(sheet[f"{columns['conclusion']}{n}"].value for n in range(4, 8)))

    def test_current_download_uses_annex_inputs_from_the_same_contract_as_application(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            paths = AppDataPaths(root / "data")
            service = create_extended_analysis_service(paths=paths)
            batch = create_batch_evaluation_service(paths=paths, extended=service)
            entry = next(item for item in batch.template_resource.entry["sheets"]
                         if item["sheet_name"] == "潜水电泵")
            fields = {item["field_id"]: item for item in current_download_contract(entry)["fields"]}
            source = batch.export_blank_template(root / "new-pump.xlsx")
            values = {key: value for key, value in ANNEX_EXAMPLE.items()
                      if key not in {"pump_large_specific_speed", "hydraulic_acceptance_grade1",
                                     "hydraulic_acceptance_grade23"}}
            values["small_pump_impeller_suction"] = "单吸"
            semi_internal = values | {
                "pump_variant": "其他", "pump_model": "QXB500-7.6-15H", "rated_power": "15",
                "pump_unit_efficiency": "72", "small_pump_motor_basis": "三相异步／干式／4极",
                "small_pump_semi_open_impeller": "是",
            }
            graph = values | {"pump_model": "QS26-24/2-3", "pump_unit_efficiency": "50"}
            scenarios = (values, semi_internal, graph)
            expected = [service.evaluate(ExtendedRequest(inputs, date(2026, 11, 25)))
                        for inputs in scenarios]
            self.assertEqual(Fraction("70.8322"), Fraction(expected[1].references["exact_thresholds"][0]))
            with closing(load_workbook(source)) as workbook:
                sheet = workbook["潜水电泵"]
                for row, inputs in enumerate(scenarios, start=4):
                    record_values = inputs | {"device_name": f"附录算例{row}", "quantity": 1,
                                               "category_id": service.profiles["submersible_small"]["label"]}
                    for key, value in record_values.items():
                        sheet[f"{fields[key]['column']}{row}"] = value
                retired = fields["pump_large_specific_speed"]["column"]
                self.assertTrue(sheet[f"{retired}3"].value.endswith("（保留）"))
                sheet[f"{retired}4"] = "220"
                workbook.save(source)
            run = batch.evaluate_workbook(source, destination=root / "result.xlsx", as_of=date(2026, 11, 25))
            self.assertEqual("", run.batch_record_error)
            self.assertEqual({"无法判定": 3}, run.summary.conclusion_quantities)
            record = batch.open_batch_record(run.batch_record_id)
            annex, semi_internal_row, graph_row = record.summary["extended_row_evidence"]["潜水电泵"]
            for direct, batch_row in zip(expected[:2], (annex, semi_internal_row), strict=True):
                self.assertEqual(direct.references["exact_thresholds"], tuple(batch_row["exact_thresholds"]))
            self.assertIn("GB/T 7021-2019", str(annex["sources"]))
            self.assertIn("半内装式减5个百分点", str(semi_internal_row["sources"]))
            self.assertNotIn("exact_thresholds", graph_row)
            self.assertEqual([list(pair) if pair else None for pair in expected[2].references["graph_threshold_bounds"]],
                             graph_row["graph_threshold_bounds"])
            self.assertEqual(expected[2].thresholds, tuple(graph_row["thresholds"]))
            self.assertIn("图A.2 PDF31", str(graph_row["sources"]))
