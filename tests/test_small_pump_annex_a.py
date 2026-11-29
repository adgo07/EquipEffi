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
        return self.service.evaluate(ExtendedRequest(ANNEX_EXAMPLE | updates, date(2026, 11, 25)))

    def test_original_example_remains_exact_through_grade_comparison(self):
        # A.2.2, A.1 row Q25 multistage, A.3 zero band, table 5 water/2-pole.
        # 67.7 × 70.9 / 100 − 1.5 = 46.4993; 46.5 is the example's display.
        for metric, grade in (("48.499299", "2级"), ("48.4993", "1级")):
            with self.subTest(metric=metric):
                result = self.evaluate(pump_unit_efficiency=metric)
                self.assertEqual(grade, result.grade)
                self.assertEqual(("48.50", "47.50"), result.thresholds[:2])
                self.assertEqual(Fraction("48.4993"), Fraction(result.references["exact_thresholds"][0]))
                references = result.references
                for label in ("表A.1", "表A.3", "表5", "式(A.2)"):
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
        self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
        self.assertIn("比转", result.explanation)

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
                      small_pump_motor_basis="三相异步／干式／4极", pump_large_specific_speed="431",
                      pump_unit_efficiency="72")
        for bearing, half_open, expected in (
            ("否", "是", "70.8322"), ("否", "否", "72.8322"), ("是", "是", "68.8322"),
        ):
            with self.subTest(bearing=bearing, half_open=half_open):
                result = self.evaluate(**inputs, thrust_disc_sliding_bearing=bearing,
                                       small_pump_semi_open_impeller=half_open)
                self.assertEqual(Fraction(expected), Fraction(result.references["exact_thresholds"][0]))
        result = self.evaluate(**inputs)
        self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
        self.assertIn("半开式", result.explanation)

    def test_axial_upper_dry_correction_and_graph_only_gap(self):
        inputs = dict(pump_variant="QX和Q", rated_power="5.5", pump_model="Q250-5.5-5.5Z",
                      small_pump_motor_basis="三相异步／干式／2极", pump_unit_efficiency="70")
        result = self.evaluate(**inputs, pump_large_specific_speed="800")
        # 76.6 × 87/100 − 2 − 3 + 3.5 = 65.142.
        self.assertEqual(Fraction("65.142"), Fraction(result.references["exact_thresholds"][0]))
        result = self.evaluate(**inputs, pump_large_specific_speed="834")
        self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
        self.assertIn("比转", result.explanation)

    def test_report_basis_remains_available_for_graph_only_models(self):
        result = self.evaluate(pump_large_specific_speed="210.00001", specified_unit_efficiency="46.5")
        self.assertEqual(Fraction("48.5"), Fraction(result.references["exact_thresholds"][0]))
        self.assertIn("用户资料的规定机组效率", str(result.references["sources"]))

    def test_annex_flow_gaps_and_no_inference_from_other_cells(self):
        for model, expected_label in (
            ("QS25.001-24/2-3", "没有附录A精确表点"),
            ("QS400-5/2-3", "横杠"),
        ):
            with self.subTest(model=model):
                result = self.evaluate(pump_model=model)
                self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
                self.assertIn(expected_label, result.explanation)
        incomplete = self.evaluate(pump_model="", specified_flow="25", specified_head="24")
        self.assertEqual("INSUFFICIENT_DATA", incomplete.evaluation_status)
        self.assertNotIn("gbt25409_2025_small_pump_annex_a.json", incomplete.references["source_sha256"])

    def test_qt_annex_fields_and_history_for_original_example(self):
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
            page.select_standard("GB 32030-2022")
            page.category.setCurrentIndex(page.category.findData(ANNEX_EXAMPLE["category_id"]))
            ns = page.widgets["pump_large_specific_speed"]
            half_open = page.widgets["small_pump_semi_open_impeller"]
            self.assertFalse(page.form.isRowVisible(ns))
            for key, value in ANNEX_EXAMPLE.items():
                if key == "category_id":
                    continue
                widget = page.widgets[key]
                if key in ("hydraulic_acceptance_grade1", "hydraulic_acceptance_grade23"):
                    self.assertFalse(widget.isVisibleTo(page))
                    continue
                self.assertTrue(widget.isVisibleTo(page), key)
                if isinstance(widget, QComboBox):
                    widget.setCurrentIndex(widget.findData(value))
                else:
                    widget.setText(value)
            self.assertFalse(page.form.isRowVisible(half_open))
            page.button.click()
            self.assertEqual("无法判定", page.result.text().splitlines()[0])
            self.assertIn("达到1级效率限值", page.result.text())
            record = service.records.load_record(page.record_id)
            self.assertIsNone(record.grade)
            self.assertEqual("136.8", record.input_snapshot["pump_large_specific_speed"])
            self.assertEqual(Fraction("48.4993"), Fraction(record.reference_snapshot["exact_thresholds"][0]))
            page.widgets["pump_variant"].setCurrentIndex(page.widgets["pump_variant"].findData("其他"))
            page.widgets["rated_power"].setText("15")
            page.widgets["pump_model"].setText("QXN500-7.6-15H")
            self.assertTrue(page.form.isRowVisible(half_open))
            page.widgets["pump_model"].setText("QXN500-7.5-15H")
            self.assertFalse(page.form.isRowVisible(ns))
            self.assertFalse(page.form.isRowVisible(half_open))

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
                for number, quantity, values in rows:
                    row = values | {"device_name": f"验证样例{number}", "quantity": quantity,
                                    "category_id": service.profiles["submersible_small"]["label"]}
                    for key, value in row.items():
                        sheet[f"{columns[key]}{number}"] = value
                workbook.save(source)
            run = batch.evaluate_workbook(source, destination=output, as_of=date(2026, 11, 25))
            self.assertEqual("", run.batch_record_error)
            self.assertEqual({"1级": 5}, run.summary.conclusion_quantities)
            stored = batch.open_batch_record(run.batch_record_id)
            annex, direct = stored.summary["extended_row_evidence"]["潜水电泵"]
            self.assertEqual((2, 3), (annex["quantity"], direct["quantity"]))
            self.assertEqual(Fraction("48.4993"), Fraction(annex["exact_thresholds"][0]))
            self.assertEqual(Fraction("70.8"), Fraction(direct["exact_thresholds"][0]))
            self.assertIn("表A.1", str(annex["sources"]))
            self.assertIn("表2 序18", str(direct["sources"]))
            sheet_record = next(item for item in stored.summary["sheets"] if item["sheet_name"] == "潜水电泵")
            pack_name = "gbt25409_2025_small_pump_annex_a.json"
            packs = sheet_record["evaluation_provenance"]
            self.assertIn(pack_name, packs[annex["provenance_index"]]["source_sha256"])
            self.assertNotIn(pack_name, packs[direct["provenance_index"]]["source_sha256"])
            with closing(load_workbook(output, read_only=True)) as workbook:
                sheet = workbook["潜水电泵"]
                self.assertEqual(("1级", "1级"), tuple(sheet[f"{columns['conclusion']}{n}"].value for n in (4, 5)))
