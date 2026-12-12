"""GB 24500 仅换热、余热回收与旧表隔离，验证业务结论与输入来源。"""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import load_workbook

from equipeffi.application.services.boiler_analysis_service import BoilerAnalysisRequest
from equipeffi.composition import create_batch_evaluation_service, create_standard_runtime
from equipeffi.domain.devices.boiler.input_contract import BY_ID
from equipeffi.infrastructure.excel.boiler_workbook_reader import BoilerWorkbookReader
from equipeffi.infrastructure.excel.template_resource import V69ExtendedTemplateResource
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths
from tests.test_boiler_product import save_input


def sample(category, **values):
    return {"D": 1, "F": BY_ID[category].label, "I": "0.1", **values}


class OrganicBoilerFlowTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.paths = AppDataPaths(self.root / "data")
        self.batch = create_batch_evaluation_service(paths=self.paths)

    def test_record_versions_and_exact_design_survive_reopening(self):
        runtime = create_standard_runtime(paths=self.paths, standards="GB24500")
        for key, actual, design, met in (("organic_only", "85", "85", True),
                                         ("organic_recovery_biomass", "80", "80.00000000000001", False)):
            inputs = dict(category_id=key, rated_pressure_mpa="3.8", efficiency_pct=actual, design_limit_pct=design)
            if key.endswith("biomass"):
                inputs.update(qnet_kj_kg="8373.999", rated_capacity="7")
            a = runtime.boiler.analyze_and_record(BoilerAnalysisRequest(inputs))
            self.assertEqual(a.record_status, "SAVED")
            saved = runtime.records.open_record(a.record.record_id)
            self.assertEqual(saved.input_snapshot["input_contract_revision"], "boiler-input.v2")
            self.assertEqual(saved.ruleset_version, "GB24500-2020/boiler-grade-rule.v2")
            self.assertEqual(saved.input_snapshot["raw_input"]["design_limit_pct"], design)
            self.assertEqual(saved.result_snapshot["minimum_limit"]["met"], met)
            self.assertEqual(saved.result_snapshot["minimum_limit"]["value"], design)
            if key == "organic_only":
                self.assertIsNone(saved.grade)
                self.assertIn("达标", saved.result_snapshot["explanation"])
                self.assertFalse(saved.result_snapshot["thresholds"])
        self.assertEqual(runtime.records.search_records().total, 2)

    def test_new_template_batch_threshold_sources_round_trip(self):
        blank = self.batch.export_blank_template(self.root / "blank.xlsx")
        rows = {
            4: sample("organic_only", D=2, L="85", O="85"),
            5: sample("organic_only", L="84.99999999999999", O="85"),
            6: sample("organic_recovery_biomass", H=7, J=8000, L=79, O=75),
            7: sample("organic_recovery_biomass", H=7, J=8000, L=88, O=90),
            8: sample("organic_recovery_biomass", H=7, J=8374, L=80),
            9: sample("steam_biomass", H=10, J=8000, L=79, O=75),
            10: sample("organic_only", L=89),
            11: sample("organic_recovery_electric", L=97),
        }
        source = save_input(self.root / "input.xlsx", rows, blank)
        digest = sha256(source.read_bytes()).digest()
        result = self.batch.evaluate_workbook(source)
        self.assertEqual(digest, sha256(source.read_bytes()).digest())
        self.assertEqual(result.summary.input_error_rows, 1)
        self.assertEqual(result.summary.execution_error_rows, 0)
        self.assertEqual(result.summary.boiler_minimum_limit["quantities"],
                         {"达到限定值": 5, "未达到限定值": 3})
        self.assertFalse(result.batch_record_error)
        saved = self.batch.open_batch_record(result.batch_record_id).summary
        evidence = {r["row"]: r for r in saved["boiler_row_evidence"]}
        self.assertEqual(evidence[6]["minimum_limit"]["value"], "80")
        self.assertEqual(evidence[7]["minimum_limit"]["value"], "90")
        self.assertEqual(evidence[7]["minimum_limit"]["table_value"], "80")
        self.assertEqual(evidence[9]["minimum_limit"]["value"], "75")
        self.assertIsNone(evidence[4]["grade"])
        with closing(load_workbook(result.result_workbook)) as book:
            sheet = book["工业锅炉"]
            self.assertEqual([sheet[f"P{n}"].value for n in rows],
                             ["达到限定值", "未达到限定值", "未达3级", "1级", "3级", "3级", "输入错误", "达到限定值"])
            self.assertIsNone(sheet["M4"].value)
            self.assertIsNone(sheet["N4"].value)
            self.assertIn("未达标", sheet["S5"].value)
            self.assertEqual(sheet["O6"].value, 75)
            self.assertIn("取较高值 80%", sheet["S6"].value)
            self.assertIn("未达到限定值", sheet["S7"].value)
            self.assertIn("设计热效率", sheet["S10"].value)
            sheet["F8"] = BY_ID["organic_only"].label
            sheet["H8"] = sheet["J8"] = None
            changed = self.root / "changed.xlsx"
            book.save(changed)
        reread = BoilerWorkbookReader().read(result.result_workbook)
        for row in reread.rows:
            if row.row_number in (4, 5, 6, 7):
                self.assertEqual(str(row.values["design_limit_pct"]), str(rows[row.row_number]["O"]))
                self.assertFalse(row.input_errors)
        switched = next(row for row in BoilerWorkbookReader().read(changed).rows if row.row_number == 8)
        self.assertIn("来源不明", " ".join(switched.input_errors))
        self.assertFalse(switched.values["design_limit_pct"])
        self.assertEqual(len(self.batch.list_batch_records()), 1)

    def test_invalid_category_suggests_only_the_choices_in_that_template(self):
        for name, template in (("old", V69ExtendedTemplateResource().template_path),
                               ("new", self.batch.export_blank_template(self.root / "blank.xlsx"))):
            source = save_input(self.root / f"{name}.xlsx", {4: dict(D=1, F="类别写错了")}, template)
            issue, = self.batch.evaluate_workbook(source).summary.issues
            self.assertEqual(BY_ID["organic_only"].label in issue.allowed_values, name == "new")
            self.assertEqual(BY_ID["ORGANIC_HEAT_CARRIER"].label in issue.allowed_values, name == "old")

    def test_pasting_new_label_into_historical_layout_cannot_create_a_design_input(self):
        old = V69ExtendedTemplateResource().template_path
        source = save_input(self.root / "old.xlsx", {4: sample("organic_only", L=90, O=85)}, old)
        row, = BoilerWorkbookReader().read(source).rows
        self.assertIn("新版模板", " ".join(row.input_errors))
