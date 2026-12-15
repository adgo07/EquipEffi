"""Approved climate disagreements, identity, and immutable single/batch evidence."""
from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from openpyxl import load_workbook

from equipeffi.application.services.extended_analysis import ExtendedRequest
from equipeffi.composition import create_batch_evaluation_service, create_extended_analysis_service
from equipeffi.domain.devices.extended.grading_decisions import decision, ordered_limits
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths


class ApprovedDecisionsTests(TestCase):
    def test_all_decisions_have_sources_and_no_caller_can_edit_the_rule(self):
        for number in range(1, 20):
            key = f"D{number:02d}"
            with self.subTest(key=key):
                rule = decision(key)
                self.assertEqual(rule["id"], key)
                self.assertTrue(rule["source_url"].endswith("#" + key))
                self.assertEqual(rule["support_status"], "SUPPORTED")
                self.assertEqual(len(rule["sha256"]), 64)
        decision("D06")["metrics_by_category"].clear()
        self.assertEqual(decision("D06")["metrics_by_category"]["水冷 / 水环式"], "IPLV(C)")
        for increasing, values in ((True, ["1.05","1.00","1.19"]), (False, ["78","75","77"])):
            with self.assertRaisesRegex(ValueError, "倒挂"):
                ordered_limits(values, increasing=increasing)

    def test_reported_steam_band_and_water_cooled_single_in_workbook_and_history(self):
        rows = [
            ("heat_pump_chiller", {"category":"饱和蒸汽压力0.4 MPa","labelled_metric":"1.07"}, "2级", ["D03","D09"]),
            ("multi_split_ac", {"category":"水冷 / 水环式","water_cooling_mode":"单冷型","cooling_capacity_w":"28000","iplv_c":"6.20"}, "2级", ["D06","D09"]),
            ("multi_split_ac", {"category":"风冷单冷","cooling_capacity_w":"14000","seer":"5.495","eer_min":"3.60"}, "资料不足", ["D09"]),
        ]
        with TemporaryDirectory() as tmp:
            paths = AppDataPaths(Path(tmp)/"data")
            service = create_extended_analysis_service(paths=paths)
            batch = create_batch_evaluation_service(paths=paths)
            source = Path(tmp)/"设备资料.xlsx"
            batch.template_resource.download_to(source)
            notes = []
            with closing(load_workbook(source)) as book:
                for n,(profile, fields, conclusion, rules) in enumerate(rows,4):
                    request = ExtendedRequest(dict(category_id=profile, **fields), date(2026,11,29))
                    result, record_id = service.analyze_and_record(request)
                    record = service.records.load_record(record_id)
                    self.assertEqual(conclusion, record.ui_conclusion)
                    self.assertEqual(rules, [r["id"] for r in record.reference_snapshot["decisions"]])
                    self.assertIn("依据 "+"、".join(rules), result.explanation)
                    spec = next(s for s in batch.template_resource.entry["sheets"] if profile in s.get("profiles", ()))
                    sheet = book[spec["sheet_name"]]
                    data = dict(quantity=1, category_id=service.profiles[profile]["label"], **fields)
                    for field in spec["fields"]:
                        if field["field_id"] in data:
                            sheet[f"{field['column']}{n}"] = data[field["field_id"]]
                    columns = {field["field_id"]:field["column"] for field in spec["fields"]}
                    notes.append((sheet.title,n,columns,conclusion,rules))
                book.save(source)
            run = batch.evaluate_workbook(source)
            with closing(load_workbook(run.result_workbook,data_only=True)) as book:
                for title,n,cols,conclusion,rules in notes:
                    self.assertEqual(conclusion,book[title][f"{cols['conclusion']}{n}"].value)
                    self.assertNotIn("依据 D", book[title][f"{cols['reason']}{n}"].value)
                    self.assertIn((title, f"第{n}行", "、".join(rules)),
                                  [row[:3] for row in book["评价汇总"].values])
                    evidence = batch.open_batch_record(run.batch_record_id).summary["extended_row_evidence"]
                    saved = next(r for r in evidence[title] if r["row"] == n)
                    self.assertEqual(saved["decision_ids"], rules)
            # An isolated pressure reading cannot select a steam table band.
            result = service.evaluate(ExtendedRequest({"category_id":"heat_pump_chiller",
                "category":"0.4 MPa","labelled_metric":"1.07"}, date(2026,11,29)))
            self.assertIsNone(result.grade)
            result = service.evaluate(ExtendedRequest({"category_id":"unitary_ac", "category":"恒温恒湿",
                "static_pressure_pa":"50", "aeer":"4.00"}, date(2026,11,29)))
            self.assertEqual("资料不足", result.ui_conclusion)
            self.assertIsNone(result.grade)
