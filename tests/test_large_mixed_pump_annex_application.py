"""Cross-check the JB/T 11916 and JB/T 10608 annex inputs through product entry points."""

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


LARGE = {
    "category_id": "submersible_large", "pump_basis_source": "按附录A计算", "rated_power": "315",
    "specified_head": "10", "head_at_rated_flow": "10", "specified_flow": "8000", "pump_unit_efficiency": "90",
    "pump_annex_efficiency_correction": "0", "pump_large_vfd": "否", "thrust_disc_sliding_bearing": "否",
    "pump_large_cooling_loop": "否",
}
AXIAL = LARGE | {
    "pump_variant": "轴流式", "pump_large_axial_mount": "上泵式", "pump_large_drive": "同轴",
    "pump_large_motor_kind": "高压三相异步", "pump_supply_voltage": "6000", "pump_supply_frequency": "50",
    "pump_motor_synchronous_speed": "750", "pump_large_motor_fill": "干式",
}
MIXED = {
    "category_id": "submersible_mixed", "pump_variant": "蜗壳式", "rated_power": "45", "specified_flow": "751",
    "specified_head": "14", "specified_pump_efficiency": "75", "pump_unit_efficiency": "65",
    "pump_supply_voltage": "380", "pump_supply_frequency": "50", "pump_motor_synchronous_speed": "1500",
}


class ProductPumpAnnexTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = create_extended_analysis_service(with_persistence=False)

    def evaluate(self, values):
        return self.application.evaluate(ExtendedRequest(values, date(2026, 12, 1)))

    def exact_grade1(self, values):
        result = self.evaluate(values)
        return Fraction(result.references["exact_thresholds"][0])

    def test_large_axial_mixed_and_centrifugal_formulas(self):
        # PDF 21 A.2 upper mounting at 8,000 m³/h is 85.4%; PDF 8 table 2 315/750 is 93.4%.
        self.assertEqual(self.exact_grade1(AXIAL), Fraction("79.2636"))
        # PDF 22 A.3 guide vane at 8,000 m³/h is 84.6%; gearbox 0.98, VFD 0.95 and cooling −3 points.
        geared = LARGE | {"pump_variant": "混流式（导叶）", "pump_large_drive": "减速机非同轴",
                          "pump_large_vfd": "是", "pump_large_cooling_loop": "是", "rated_motor_efficiency": "90"}
        self.assertEqual(self.exact_grade1(geared), Fraction("68.38634"))
        # Construct n_s=120 exactly, keeping separately the full-impeller best-efficiency point and prescribed flow.
        centrifugal = LARGE | {"pump_variant": "离心式", "pump_large_construction": "蜗壳式",
                               "pump_annex_efficiency_correction": "", "rated_motor_efficiency": "90",
                               "pump_best_point_impeller_inlet_flow": "900", "pump_best_point_stage_head": "177.48900625",
                               "pump_best_point_shaft_speed": "3197.4"}
        self.assertEqual(self.exact_grade1(centrifugal), Fraction("82.23"))
        conflict = self.evaluate(centrifugal | {"pump_annex_efficiency_correction": "0.1"})
        self.assertEqual(conflict.evaluation_status, "INSUFFICIENT_DATA")
        self.assertIn("修正量", conflict.explanation)

    def test_table4_range_and_table5_printed_error(self):
        # PDF 9–10 table 4 315–1250/900–500: 95.6%, oil correction −4 points.
        permanent = AXIAL | {"rated_power": "500", "pump_large_motor_kind": "变频驱动永磁同步",
                             "pump_supply_voltage": "660", "pump_large_motor_fill": "充油式", "pump_large_vfd": "是"}
        self.assertEqual(self.exact_grade1(permanent), Fraction("73.31508"))
        missing = self.evaluate(permanent | {"rated_power": "1120", "pump_supply_voltage": "3000",
                                             "pump_motor_synchronous_speed": "3000"})
        self.assertEqual(missing.evaluation_status, "INSUFFICIENT_DATA")
        self.assertIn("EQP-STD-GB32030-008", str(missing.references))

    def test_large_source_gaps_and_mixed_nonzero_blade(self):
        disputed = self.evaluate(LARGE | {"pump_variant": "混流式（蜗壳）", "specified_flow": "3000",
                                          "pump_large_drive": "同轴", "rated_motor_efficiency": "90"})
        self.assertEqual(disputed.evaluation_status, "INSUFFICIENT_DATA")
        self.assertIn("EQP-STD-GB32030-005", str(disputed.references))
        # JB/T 10608 table 3 45 kW/1,500 r/min is 89%, giving a 65.25% unadjusted unit basis.
        self.assertEqual(self.exact_grade1(MIXED), Fraction("69.25"))
        self.assertEqual(self.evaluate(MIXED).evaluation_status, "INSUFFICIENT_DATA")
        self.assertEqual(self.evaluate(MIXED | {"hydraulic_acceptance_grade23": "2B"}).grade, "3级")
        guide = self.evaluate(MIXED | {"pump_variant": "导叶式", "mixed_blade_angle": "2.5"})
        self.assertEqual(guide.evaluation_status, "INSUFFICIENT_DATA")
        self.assertIn("0°", guide.explanation)

    def test_annex_figures_preserve_intervals_and_only_grade_their_stable_results(self):
        centrifugal = LARGE | {"pump_variant": "离心式", "pump_large_construction": "蜗壳式",
                               "specified_flow": "850", "rated_motor_efficiency": "90"}
        assured = self.evaluate(centrifugal)
        self.assertEqual(assured.grade, "1级")
        self.assertNotIn("exact_thresholds", assured.references)
        lower, upper = map(Fraction, assured.references["graph_threshold_bounds"][0])
        self.assertEqual((lower, upper), (Fraction("77.568"), Fraction("78.801")))
        edge = self.evaluate(centrifugal | {"pump_unit_efficiency": "78"})
        self.assertEqual(edge.evaluation_status, "INSUFFICIENT_DATA")
        self.assertIn("原图取值区间", edge.explanation)

        axial = self.evaluate(AXIAL | {"specified_flow": "7960", "specified_head": "6.8", "head_at_rated_flow": "",
                                       "flow_at_specified_head": "7323.2", "pump_unit_efficiency": "75"})
        self.assertEqual(axial.grade, "3级")
        self.assertIn("D05", str(axial.references))
        mixed = self.evaluate(LARGE | {"pump_variant": "混流式（导叶）", "pump_large_drive": "同轴",
                                       "specified_flow": "850", "rated_motor_efficiency": "90"})
        self.assertEqual(mixed.grade, "1级")
        self.assertIn("图A.3", str(mixed.references))

    def test_download_batch_matches_application_for_both_annex_paths(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = AppDataPaths(root / "data")
            service = create_extended_analysis_service(paths=paths)
            batch = create_batch_evaluation_service(paths=paths, extended=service, motor_candidate=True)
            base = next(sheet for sheet in batch.template_resource.entry["sheets"] if sheet["sheet_name"] == "潜水电泵")
            contract = current_download_contract(base)
            columns = {(f["field_id"], f["label"], f["unit"]): f["column"] for f in contract["fields"]}
            source = batch.export_blank_template(root / "annex.xlsx")
            with closing(load_workbook(source)) as workbook:
                sheet = workbook["潜水电泵"]
                for row, values in enumerate((AXIAL, MIXED), 4):
                    profile = service.profiles[values["category_id"]]
                    sheet[f"A{row}"], sheet[f"B{row}"], sheet[f"C{row}"] = f"设备{row}", 1, profile["label"]
                    for key, label, unit, _ in profile["fields"]:
                        if key in values:
                            sheet[f"{columns[key, label, unit]}{row}"] = values[key]
                workbook.save(source)
            report = batch.evaluate_workbook(source)
            self.assertEqual(report.batch_record_error, "")
            record = batch.open_batch_record(report.batch_record_id)
            rows = record.summary["extended_row_evidence"]["潜水电泵"]
            self.assertEqual([row["exact_thresholds"] for row in rows],
                             [list(self.evaluate(values).references["exact_thresholds"]) for values in (AXIAL, MIXED)])

    def test_qt_annex_fields_and_single_record(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication, QComboBox
        from equipeffi.presentation.qt.pages.extended_analysis import ExtendedAnalysisPage

        app = QApplication.instance() or QApplication([])
        with TemporaryDirectory() as tmp:
            service = create_extended_analysis_service(paths=AppDataPaths(Path(tmp) / "data"))
            page = ExtendedAnalysisPage(service, SimpleNamespace(open_records=lambda **_: None))
            try:
                page.select_standard("GB 32030-2022")
                page.category.setCurrentIndex(page.category.findData("submersible_large"))
                for key, value in AXIAL.items():
                    if key == "category_id":
                        continue
                    widget = page.widgets[key]
                    if isinstance(widget, QComboBox):
                        widget.setCurrentIndex(widget.findData(value))
                    else:
                        widget.setText(value)
                app.processEvents()
                self.assertTrue(page.form.isRowVisible(page.field_rows["pump_large_axial_mount"]))
                self.assertFalse(page.form.isRowVisible(page.field_rows["pump_large_specific_speed"]))
                page.evaluate()
                self.assertEqual(page.result.text().splitlines()[0], "1级")
                record = service.records.load_record(page.record_id)
                self.assertIn("表2", str(record.reference_snapshot))
                self.assertIn("jbt11916_2025_motor_guarantees.json", str(record.reference_snapshot))
            finally:
                page.close()


if __name__ == "__main__":
    unittest.main()
