"""JB/T 10608—2017 Annex A.1 and A.2 through the normal application paths."""

from contextlib import closing
from datetime import date
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import load_workbook

from equipeffi.application.services.extended_analysis import ExtendedRequest
from equipeffi.composition import create_batch_evaluation_service, create_extended_analysis_service
from equipeffi.infrastructure.excel.extended_sheets import current_download_contract
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths


AS_OF = date(2026, 12, 1)
CURVE_PACK = "jbt10608_2017_annex_curves.json"
MIXED = {
    "category_id": "submersible_mixed", "pump_variant": "蜗壳式", "rated_power": "4",
    "specified_flow": "100", "specified_head": "5", "pump_unit_efficiency": "60",
    "pump_supply_voltage": "380", "pump_supply_frequency": "50", "pump_motor_synchronous_speed": "3000",
}


class MixedPumpAnnexCurvesTests(unittest.TestCase):
    def setUp(self):
        self.application = create_extended_analysis_service(with_persistence=False)

    def evaluate(self, **updates):
        return self.application.evaluate(ExtendedRequest(MIXED | updates, AS_OF))

    def test_volute_curve_and_d02_crossing(self):
        reports = {"hydraulic_acceptance_grade1": "1B", "hydraulic_acceptance_grade23": "2B"}
        result = self.evaluate(**reports)
        self.assertEqual("1级", result.grade, result.explanation)
        self.assertNotIn("exact_thresholds", result.references)
        references = str(result.references)
        self.assertIn("图A.1 PDF 16", references)
        self.assertIn("电机同步转速3000 r/min", references)
        self.assertIn("未扣容差电机保证效率81%", references)
        self.assertIn(CURVE_PACK, result.references["source_sha256"])
        bounds = [tuple(map(Fraction, pair)) for pair in result.references["graph_threshold_bounds"]]
        # PDF16 QHW at 100 m³/h is about 65%. PDF9 table 3 supplies 81%.
        independent_limit = 65 * Fraction(".81") - Fraction("1.5") + Fraction("3.5")
        self.assertLess(bounds[0][0], independent_limit)
        self.assertGreater(bounds[0][1], independent_limit)
        self.assertEqual(bounds[2], tuple((bound - Fraction("3.5")) * Fraction(".95") for bound in bounds[0]))
        crossed = self.evaluate(**reports, pump_unit_efficiency="55")
        self.assertEqual("INSUFFICIENT_DATA", crossed.evaluation_status)
        self.assertIn("可确认达到2级效率限值", crossed.explanation)
        rejected = self.evaluate(**reports, pump_unit_efficiency="46")
        self.assertEqual("未达3级", rejected.ui_conclusion)
        report_pump = self.evaluate(**reports, specified_pump_efficiency="65")
        self.assertEqual(independent_limit, Fraction(report_pump.references["exact_thresholds"][0]))

    def test_guide_vane_curve_requires_zero_angle_and_a_valid_motor_source(self):
        case = {"pump_variant": "导叶式", "specified_flow": "400", "pump_unit_efficiency": "70",
                "hydraulic_acceptance_grade1": "1B"}
        for angle in ("", "0.01"):
            with self.subTest(angle=angle):
                result = self.evaluate(**case, mixed_blade_angle=angle)
                self.assertEqual("INSUFFICIENT_DATA", result.evaluation_status)
                self.assertIn("0°", result.explanation)
        zero = self.evaluate(**case, mixed_blade_angle="0")
        self.assertEqual("1级", zero.grade)
        self.assertIn("图A.2 PDF 16", str(zero.references["sources"]))
        low, high = map(Fraction, zero.references["graph_threshold_bounds"][0])
        guide_limit = 67 * Fraction(".81") - Fraction("1.5") + 3
        self.assertLess(low, guide_limit)
        self.assertGreater(high, guide_limit)
        for electrical in ({"pump_motor_synchronous_speed": "2999"}, {"pump_supply_frequency": "60"}):
            with self.subTest(electrical=electrical):
                rejected = self.evaluate(**case, mixed_blade_angle="0", **electrical)
                self.assertEqual("INSUFFICIENT_DATA", rejected.evaluation_status)
                self.assertIn("表3适用", rejected.explanation)
        report = self.evaluate(**case, mixed_blade_angle="0.01", specified_unit_efficiency="60")
        self.assertEqual(Fraction(63), Fraction(report.references["exact_thresholds"][0]))
        self.assertIn("用户资料的规定机组效率", str(report.references["sources"]))
        outside = self.evaluate(**(case | {"specified_flow": "39000.01"}), mixed_blade_angle="0")
        self.assertEqual("INSUFFICIENT_DATA", outside.evaluation_status)
        self.assertIn("超出附录A曲线范围", outside.explanation)

    def test_single_and_downloaded_batch_preserve_curve_bounds(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            paths = AppDataPaths(root / "data")
            service = create_extended_analysis_service(paths=paths)
            request = ExtendedRequest(MIXED | {"hydraulic_acceptance_grade1": "1B"}, AS_OF)
            result, record_id = service.analyze_and_record(request)
            self.assertEqual("1级", result.grade)
            bounds = [list(pair) for pair in result.references["graph_threshold_bounds"]]
            single = service.records.load_record(record_id)
            self.assertEqual(bounds, single.reference_snapshot["graph_threshold_bounds"])
            self.assertNotIn("exact_thresholds", single.reference_snapshot)

            batch = create_batch_evaluation_service(paths=paths, extended=service)
            entry = next(sheet for sheet in batch.template_resource.entry["sheets"]
                         if sheet["sheet_name"] == "潜水电泵")
            columns = {field["field_id"]: field["column"] for field in current_download_contract(entry)["fields"]}
            source = batch.export_blank_template(root / "annex.xlsx")
            with closing(load_workbook(source)) as workbook:
                sheet = workbook["潜水电泵"]
                values = MIXED | {"quantity": 1, "device_name": "混流图值算例", "category_id": "混流潜水电泵"}
                for key, value in values.items():
                    sheet[f"{columns[key]}4"] = value
                workbook.save(source)
            original = source.read_bytes()
            report = batch.evaluate_workbook(source, as_of=AS_OF)
            self.assertEqual("", report.batch_record_error)
            self.assertEqual(original, source.read_bytes())
            batch_record = batch.open_batch_record(report.batch_record_id)
            row, = batch_record.summary["extended_row_evidence"]["潜水电泵"]
            self.assertNotIn("exact_thresholds", row)
            self.assertEqual(bounds, row["graph_threshold_bounds"])
            self.assertIn("图A.1 PDF 16", str(row["sources"]))
