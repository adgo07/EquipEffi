"""用同一工作簿验证16个标准的结果、汇总、回读与历史规则身份。"""
from contextlib import closing
from datetime import date
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from openpyxl import load_workbook

from equipeffi.application.services.extended_analysis import ExtendedRequest
from equipeffi.application.services.batch_summary_formatter import display_explanation
from equipeffi.composition import create_batch_evaluation_service, create_extended_analysis_service
from equipeffi.infrastructure.excel.extended_sheets import current_download_contract, download_header, resolve_extended_contract
from equipeffi.infrastructure.excel.ooxml_reader import OOXMLReadError
from equipeffi.infrastructure.excel.pump_result_writer import _sheet_target
from equipeffi.infrastructure.excel.template_resource import V69ExtendedTemplateResource
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths
from tests.test_extended_product_flow import BASIC_CENTRIFUGAL_FAN, CASES

# GB19762表3；GB20052表4；GB18613表1；GB30254表6；GB30253低压变频；
# GB19153表1；GB24500表3低热值设计限定值。数量逐行累加，检出按行代替按台的汇总。
BASE_ROWS = (
    ("离心泵", 4, "X", "1级", dict(F="单级单吸清水离心泵", G=900, H=25, I=1480, K="单吸", L=1, M=87)),
    ("变压器", 4, "R", "1级", dict(F="35kV油浸式三相双绕组有载调压电力变压器", G=12500, J=5930, K=51020)),
    ("电动机", 4, "Q", "1级", dict(F="three_phase_induction", G=380, H=50, J=11, K=2, M=94)),
    ("电动机", 5, "Q", "2级", dict(F="gb30254_cage_induction", G=10000, H=50, I="IC411", J=500, K=6, M=94.5)),
    ("电动机", 6, "Q", "1级", dict(F="gb30253_lv_vfd", G=380, J=0.65, L=550, M=82.125)),
    ("空压机", 4, "O", "1级", dict(F="一般用喷油回转空气压缩机", G=1.5, I=0.3, J="风冷", K=5.8)),
    ("工业锅炉", 4, "P", "1级", dict(F="固定式水介质蒸汽锅炉／生物质", G="生物质", H=10, I=0.1, J=8000, L=88, O=90)),
)


class AllStandardBatchMatrix(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        paths = AppDataPaths(self.root / "history")
        self.extended = create_extended_analysis_service(paths=paths)
        self.batch = create_batch_evaluation_service(paths=paths, motor_candidate=True, extended=self.extended)

    def test_pump_formula_caches_cannot_supply_grades_or_quantities(self):
        path = self.batch.template_resource.download_to(self.root / "source.xlsx")
        source = self.root / "cached.xlsx"
        with closing(load_workbook(path)) as book:
            sheet = book["离心泵"]
            for n, change in enumerate(({}, {"M": "=60+1"}, {"D": "=1+1"},
                                        {"K": "=A1"}, {"M": "#VALUE!"}), 4):
                for key, value in (BASE_ROWS[0][-1] | {"D": 2} | change).items():
                    sheet[f"{key}{n}"] = value
            sheet["L9"] = "=1"
            book.save(path)
        with ZipFile(path) as original, ZipFile(source, "w") as changed:
            target = _sheet_target(original, "离心泵")
            for part in original.infolist():
                data = original.read(part)
                if part.filename == target:
                    for formula, cached in ((b"60+1", b"87"), (b"1+1", b"99")):
                        marker = b"<f>" + formula + b"</f><v>"
                        self.assertIn(marker + b"</v>", data)
                        data = data.replace(marker + b"</v>", marker + cached + b"</v>")
                changed.writestr(part, data)
        before = sha256(source.read_bytes()).digest()
        preflight = self.batch.preflight_workbook(source)
        counts = self.batch.preflight_counts(preflight)["离心泵"]
        self.assertEqual(counts.known_quantity, 8)
        report = self.batch.evaluate_workbook(source)
        self.assertEqual(before, sha256(source.read_bytes()).digest())
        self.assertEqual((8, 2, 6, 5), (report.summary.total_quantity, report.summary.evaluated_quantity,
                                      report.summary.input_error_quantity, report.summary.input_error_rows))
        self.assertEqual([issue.cells for issue in report.summary.issues],
                         [("M5",), ("D6",), ("K7",), ("M8",), ("L9",)])
        with closing(load_workbook(report.result_workbook, read_only=True)) as result:
            self.assertEqual([result["离心泵"][f"X{n}"].value for n in range(4, 10)],
                             ["1级"] + ["输入错误"] * 5)

    def test_pump_fixed_fields_apply_only_to_blanks(self):
        path = self.batch.template_resource.download_to(self.root / "fixed.xlsx")
        with closing(load_workbook(path)) as book:
            for code in ("18613", "30254", "30253"):
                self.assertIn(code, book["电动机"]["A1"].value)
            for row, extra in enumerate(({}, {"K": "单吸", "L": 1}, {"K": "双吸"}, {"L": 0},
                                         {"L": 2}, {"K": 0}, {"K": "0"}, {"K": False},
                                         {"F": "多级清水离心泵"}), 4):
                values = dict(D=1, F="单级单吸清水离心泵", G=900, H=25, I=1480, M=87)
                for key, value in (values | extra).items():
                    book["离心泵"][f"{key}{row}"] = value
            book.save(path)
        report = self.batch.evaluate_workbook(path)
        with closing(load_workbook(report.result_workbook, read_only=True)) as book:
            self.assertEqual([book["离心泵"][f"X{row}"].value for row in range(4, 13)],
                             ["1级", "1级"] + ["输入错误"] * 6 + ["无法判定"])

    def test_historical_snapshot_keeps_known_counts_without_inventing_missing_quantities(self):
        from equipeffi.application.services.batch_summary_formatter import batch_balance_lines
        snapshot = {"data_row_count": 3, "total_quantity": 9, "evaluated_quantity": 5,
                    "input_error_quantity": 3, "conclusion_quantities": {"1级": 5, "无法判定": 1},
                    "sheets": [{"sheet_name": "工业锅炉", "data_row_count": 1, "concluded_rows": 0}]}
        lines = batch_balance_lines(snapshot)
        self.assertNotIn("=", lines[0])
        self.assertTrue(any("历史批次" in line for line in lines))
        self.assertTrue(any("工业锅炉（1 行）" in line for line in lines))

    def test_point_data_matches_single_history_and_the_exported_workbook(self):
        cases = (
            ("centrifugal_fan", "2级", BASIC_CENTRIFUGAL_FAN | {"fan_efficiency": "", "fan_peak_input_power_kw": "2.97"}),
            ("blower_mechanical", "1级", dict(medium_use="一般用途空气", inlet_flow="500", polytropic_efficiency="84",
                                          blower_inlet_absolute_pressure="100", blower_discharge_absolute_pressure="130", pressure_ratio="1.2")),
            ("unitary_ac", "1级", dict(category="通讯基站", cooling_capacity_w="3200", cooling_input_w="1000")),
            ("duct_ac", "3级", dict(category="全新风机组 / 风冷式 / 小焓差", static_pressure_pa="25",
                                 cooling_capacity_w="4500", eer_cooling_input_w="1500")),
            ("multi_split_ac", "1级", dict(category="水冷 / 地下水式", water_cooling_mode="单冷型",
                                       cooling_capacity_w="5000", cooling_input_w="1000")),
            ("heat_pump_water_heater", "2级", dict(heat_source="空气源", unit_type="普通型", heating_method="静态加热",
                                               heating_capacity_kw="10", heating_input_kw="2.5")),
            ("heat_pump_chiller", "1级", dict(category="舒适型/水冷式", cooling_capacity_kw="265",
                                          cooling_input_kw="50", labelled_metric="6.00")),
        )
        template = self.batch.template_resource
        path = template.download_to(self.root / "point-values.xlsx")
        checks = []
        with closing(load_workbook(path)) as book:
            for key, grade, values in cases:
                with self.subTest(key=key):
                    request = ExtendedRequest(dict(values, category_id=key), date(2026, 11, 30))
                    single, rid = self.extended.analyze_and_record(request)
                    self.assertEqual(grade, single.ui_conclusion)
                    history = self.extended.records.load_record(rid)
                    self.assertEqual(single.explanation, history.result_snapshot["explanation"])
                    entry = next(s for s in template.entry["sheets"] if key in s.get("profiles", ()))
                    columns = {f["field_id"]: f["column"] for f in current_download_contract(entry)["fields"]}
                    sheet = book[entry["sheet_name"]]
                    for field, value in dict(values, category_id=self.extended.profiles[key]["label"], quantity=1).items():
                        sheet[columns[field] + "4"] = value
                    checks.append((sheet.title, columns, single))
            book.save(path)
        digest = sha256(path.read_bytes()).digest()
        report = self.batch.evaluate_workbook(path)
        self.assertEqual(digest, sha256(path.read_bytes()).digest())
        self.assertEqual((len(cases), 0, 0), (report.summary.data_row_count, report.summary.input_error_rows, report.summary.execution_error_rows))
        with closing(load_workbook(report.result_workbook, read_only=True)) as book:
            for name, columns, single in checks:
                sheet = book[name]
                self.assertEqual(single.ui_conclusion, sheet[columns["conclusion"] + "4"].value, name)
                reason = sheet[columns["reason"] + "4"]
                self.assertIn(display_explanation(single.explanation), reason.value, name)
                self.assertNotIn("依据 D", reason.value)
                self.assertTrue(reason.alignment.wrap_text)

    def test_partially_renamed_new_pressure_columns_do_not_fall_back_to_old_layout(self):
        template = self.batch.template_resource
        entry = next(s for s in template.entry["sheets"] if s["sheet_name"] == "鼓风机")
        current = current_download_contract(entry)
        labels = [download_header(current, f) for f in current["fields"]]
        labels[-1] = "错误压力单位"
        with self.assertRaises(OOXMLReadError):
            resolve_extended_contract([[], [], labels], entry, template.identity)

    def test_motor_nameplate_or_power_in_new_and_historical_downloads(self):
        template = self.batch.template_resource
        samples = (
            ({"F": "three_phase_induction", "G": 380, "H": 50, "J": 0.14, "K": 4}, .196, "3级"),
            ({"F": "gb30254_cage_induction", "G": 3000, "H": 50, "I": "IC01", "J": 200, "K": 2}, 212.77, "2级"),
            ({"F": "gb30253_lv_vfd", "G": 380, "J": .65, "L": 550}, .79, "1级"),
        )
        source = template.download_to(self.root / "dual-motor.xlsx")
        with closing(load_workbook(source)) as book:
            sheet = book["电动机"]
            self.assertFalse(sheet["U4"].protection.locked)
            self.assertTrue(any("U10000" in rule for rule in sheet.data_validations.dataValidation))
            for n, (inputs, power, _) in enumerate(samples, 4):
                for column, value in dict(inputs, D=1, U=power).items():
                    sheet[f"{column}{n}"] = value
            for column, value in dict(samples[1][0], D=1, M=94, U=212.77).items():
                sheet[f"{column}7"] = value
            sheet["U8"] = "=2+2"
            for n, values in (
                (9, dict(M=94, U="=2+2")), (10, dict(M=94, U=-15)),
                (11, dict(U=0)), (12, dict(U=199)),
            ):
                for column, value in dict(samples[1][0], D=1, **values).items():
                    sheet[f"{column}{n}"] = value
            book.save(source)
        report = self.batch.evaluate_workbook(source)
        self.assertEqual((9, 3, 0), (report.summary.data_row_count, report.summary.input_error_rows,
                                     report.summary.execution_error_rows))
        self.assertEqual([7, 9, 10], [issue.row_number for issue in report.summary.issues
                                     if issue.kind == "INPUT_WARNING"])
        with closing(load_workbook(report.result_workbook, read_only=True)) as book:
            sheet = book["电动机"]
            for n, (_, power, expected) in enumerate(samples, 4):
                self.assertEqual(expected, sheet[f"Q{n}"].value)
                self.assertEqual(power, sheet[f"U{n}"].value)
                self.assertIsNone(sheet[f"M{n}"].value)
                self.assertIn("功率", sheet[f"T{n}"].value)
            self.assertEqual("1级", sheet["Q7"].value)
            self.assertIn("U8", sheet["T8"].value or "")
            for row in (7, 9, 10):
                self.assertEqual("1级", sheet[f"Q{row}"].value)
                self.assertIn(f"忽略U{row}", sheet[f"T{row}"].value)
            self.assertEqual("=2+2", sheet["U9"].value)

        old_source = self.root / "old-motor.xlsx"
        with closing(load_workbook(template.template_path)) as old:
            sheet = old["电动机"]
            for column, value in dict(samples[1][0], D=1, U=212.77).items():
                sheet[f"{column}4"] = value
            old.save(old_source)
        old_report = self.batch.evaluate_workbook(old_source)
        with closing(load_workbook(old_report.result_workbook, read_only=True)) as old:
            self.assertNotEqual("2级", old["电动机"]["Q4"].value)

    def test_corrected_pump_record_distinguishes_old_code_even_with_same_lookup_table(self):
        values = dict(category_id="submersible_large", pump_variant="离心式", rated_power=50,
                      specified_unit_efficiency=60, pump_unit_efficiency="57.5",
                      specified_head=10, head_at_rated_flow=10, grade3_efficiency_allowance=2)
        result, record_id = self.extended.analyze_and_record(ExtendedRequest(values, date(2026, 11, 25)))
        self.assertEqual(result.ui_conclusion, "3级")
        record = self.extended.records.load_record(record_id)
        self.assertNotEqual(record.calculator_version, "air-water-candidate.v1")
        self.assertNotEqual(record.ruleset_version, "air-water-candidate.v1")
        self.assertEqual(result.references["calculator_version"], record.calculator_version)
        self.assertEqual(result.references["rule_version"], record.ruleset_version)

    def test_legacy_and_current_workbooks_remain_independently_readable(self):
        for version, template in (("V6.9", V69ExtendedTemplateResource()), ("V6.10", self.batch.template_resource)):
            with self.subTest(version=version):
                self.assertEqual(version, template.identity["template_version"])
                self.check_workbook(template, version)

    def test_location_comparison_keeps_standards_and_errors_separate(self):
        path = self.batch.template_resource.download_to(self.root / "two-workshops.xlsx")
        pump = BASE_ROWS[0][4]
        with closing(load_workbook(path)) as book:
            for row, overrides in (
                (4, dict(D=5, E="一号车间")),
                (5, dict(D=7, E="二号车间")),
                (6, dict(D="错误数量", E="一号车间")),
                (7, dict(D=3, E="  ")),
                (8, dict(D=4, E="一号车间", G=-1)),
                (9, dict(D=6, E="二号车间", C="SIMULATE-ERROR")),
            ):
                for column, value in (pump | overrides).items():
                    book["离心泵"][f"{column}{row}"] = value
            for row, fixture, quantity in ((4, BASE_ROWS[2][4], 2), (5, BASE_ROWS[3][4], 11),
                                           (6, {"F": "类别未知"}, 13)):
                for column, value in (fixture | {"D": quantity, "E": "一号车间"}).items():
                    book["电动机"][f"{column}{row}"] = value
            book.save(path)

        evaluate = self.batch.analysis.evaluate

        def evaluate_or_fail(request):
            if request.equipment_no == "SIMULATE-ERROR":
                raise RuntimeError("test execution failure")
            return evaluate(request)

        with patch.object(self.batch.analysis, "evaluate", side_effect=evaluate_or_fail):
            result = self.batch.evaluate_workbook(path)
        saved = self.batch.open_batch_record(result.batch_record_id).summary
        for entry in [saved, *saved["sheets"], *(counts for sheet in saved["sheets"]
                      for counts in sheet["standard_summaries"].values())]:
            self.assertEqual(entry["evaluated_quantity"], sum(entry["conclusion_quantities"].values()))
            self.assertEqual(entry["total_quantity"], sum(entry[k] for k in (
                "evaluated_quantity", "input_error_quantity", "unevaluated_quantity", "execution_error_quantity")))
        self.assertEqual(saved["execution_error_quantity"], 6)
        self.assertEqual(saved["batch_record_id"], result.batch_record_id)
        self.assertEqual(saved["source_file_name"], path.name)
        groups = saved["location_standard_summaries"]
        self.assertEqual(saved["location_quantities"], {"一号车间": 35, "二号车间": 13})
        self.assertEqual(saved["location_unspecified_quantity"], 3)
        self.assertEqual(groups["一号车间"]["GB 19762-2025"], {
            "total_quantity": 9, "input_error_quantity": 4, "execution_error_quantity": 0,
            "unevaluated_quantity": 0, "conclusion_quantities": {"1级": 5},
        })
        self.assertEqual(groups["二号车间"]["GB 19762-2025"]["execution_error_quantity"], 6)
        self.assertEqual(groups["二号车间"]["GB 19762-2025"]["conclusion_quantities"], {"1级": 7})
        self.assertEqual(groups["一号车间"]["GB 18613-2020"]["conclusion_quantities"], {"1级": 2})
        self.assertEqual(groups["一号车间"]["GB 30254-2024"]["conclusion_quantities"], {"2级": 11})
        self.assertEqual(groups["一号车间"][""]["conclusion_quantities"], {})
        motor = next(sheet for sheet in saved["sheets"] if sheet["sheet_name"] == "电动机")
        self.assertEqual(motor["requested_standard_codes"], ["GB 18613-2020", "GB 30254-2024"])
        self.assertEqual(motor["unidentified_category_rows"], 1)
        self.assertEqual(groups[""]["GB 19762-2025"]["conclusion_quantities"], {"1级": 3})
        pump_sheet = next(sheet for sheet in saved["sheets"] if sheet["sheet_name"] == "离心泵")
        self.assertEqual(pump_sheet["location_standard_summaries"]["一号车间"],
                         {"GB 19762-2025": groups["一号车间"]["GB 19762-2025"]})

    def check_workbook(self, template, version):
        path = self.root / f"matrix-{version}.xlsx"
        template.download_to(path)
        expected = []
        with closing(load_workbook(path)) as workbook:
            for quantity, (sheet, row, column, grade, fields) in enumerate(BASE_ROWS, 1):
                for letter, value in (fields | {"D": quantity, "E": "一号工厂"}).items():
                    workbook[sheet][f"{letter}{row}"] = value
                expected.append((sheet, f"{column}{row}", grade, quantity))
            for index, (_, key, inputs, grade) in enumerate(CASES, 8):
                # 这个大中型样例来自表2，可同时写入旧版和新版模板。
                if key == "submersible_small":
                    key = "submersible_large"
                    inputs = dict(pump_variant="离心式", rated_power=50, specified_unit_efficiency=60,
                                  specified_head=10, head_at_rated_flow=10, pump_unit_efficiency=63)
                    # V6.8 labelled the measurement at rated flow, with no
                    # evidence that it was taken at the prescribed flow.
                    grade = "1级"
                profile = self.extended.profiles[key]
                entry = next(s for s in template.entry["sheets"] if key in s.get("profiles", ()))
                if version == "V6.10":
                    entry = current_download_contract(entry)
                    if key == "centrifugal_fan":
                        inputs = BASIC_CENTRIFUGAL_FAN
                name = entry["sheet_name"]
                applicable = {(k, label, unit) for k, label, unit, _ in profile["fields"]}
                for field in entry["fields"]:
                    fid = field["field_id"]
                    if fid == "conclusion":
                        expected.append((name, field["column"] + "4", grade, index))
                    value = {"quantity": index, "category_id": profile["label"]}.get(fid)
                    if (fid, field["label"], field["unit"]) in applicable:
                        value = inputs.get(fid)
                    if value is not None:
                        workbook[name][field["column"] + "4"] = value
                # The old document retains its own label and original value.
                if key == "submersible_large":
                    for f in entry["fields"]:
                        if f["field_id"] == "head_at_rated_flow":
                            workbook[name][f["column"] + "4"] = 10
            workbook.save(path)

        digest = sha256(path.read_bytes()).digest()
        run = self.batch.evaluate_workbook(path)
        self.assertFalse(run.batch_record_error)
        self.assertEqual(sha256(path.read_bytes()).digest(), digest)
        self.assertEqual((run.summary.data_row_count, run.summary.total_quantity), (16, 136))
        self.assertEqual((run.summary.input_error_rows, run.summary.execution_error_rows), (0, 0))
        totals = {}
        with closing(load_workbook(run.result_workbook, read_only=True, data_only=True)) as result:
            for name, cell, grade, quantity in expected:
                self.assertEqual(result[name][cell].value, grade, (name, cell))
                totals[grade] = totals.get(grade, 0) + quantity
            self.assertNotIn("1级", result["模板说明"]["B32"].value)
        self.assertEqual(run.summary.conclusion_quantities, totals)
        record = self.batch.open_batch_record(run.batch_record_id)
        self.assertEqual((record.template_version, record.standard_code), (version, "MULTI"))
        self.assertEqual(record.source_workbook_sha256.lower(), digest.hex())
        motor = next(sheet for sheet in record.summary["sheets"] if sheet["sheet_name"] == "电动机")
        self.assertEqual(
            {code: stats["conclusion_quantities"] for code, stats in motor["standard_summaries"].items()},
            {"GB 18613-2020": {"1级": 3}, "GB 30254-2024": {"2级": 4}, "GB 30253-2024": {"1级": 5}})
        self.assertEqual(motor["location_quantities"], {"一号工厂": 12})
        self.assertEqual(record.summary["location_quantities"], {"一号工厂": 28})
        self.assertEqual(record.summary["location_unspecified_quantity"], 108)
