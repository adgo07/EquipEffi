"""Exercise rejected numeric data and correction through each selected standard's Excel path."""
from collections import Counter
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import load_workbook

from equipeffi.composition import create_batch_evaluation_service, create_extended_analysis_service
from equipeffi.infrastructure.excel.extended_sheets import current_download_contract
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths
from tests.test_all_standard_batch_matrix import BASE_ROWS
from tests.test_extended_product_flow import BASIC_CENTRIFUGAL_FAN, CASES


# These are columns of the verified V6.10 contract. The same numerical edit can
# mean different things: pump flow, transformer capacity, motor power or a COP.
BASE_ERROR_COLUMNS = ("G", "G", "J", "J", "J", "G", "J")
PROFILE_FIELD = {
    "centrifugal_fan": "fan_tip_diameter_mm", "blower_mechanical": "inlet_flow",
    "submersible_large": "rated_power", "furnace_comparable_electric": "equivalent_mass",
    "unitary_ac": "cooling_capacity_w", "duct_ac": "cooling_capacity_w",
    "multi_split_ac": "cooling_capacity_w", "heat_pump_water_heater": "heating_capacity_kw",
    "heat_pump_chiller": "labelled_metric",
}


def correction_examples(template, extended):
    for row, column in zip(BASE_ROWS, BASE_ERROR_COLUMNS, strict=True):
        sheet, _, result_column, expected, good = row
        yield sheet, column, result_column, expected, good | {"D": 1}
    for standard, profile, inputs, expected in CASES:
        if profile == "submersible_small":
            profile = "submersible_large"
            inputs = dict(pump_variant="离心式", rated_power=50, specified_unit_efficiency=60,
                          specified_head=10, head_at_rated_flow=10, pump_unit_efficiency=63)
        if profile == "centrifugal_fan":
            inputs = BASIC_CENTRIFUGAL_FAN
        contract = next(s for s in template.entry["sheets"] if profile in s.get("profiles", []))
        contract = current_download_contract(contract)
        fields = {(k, label, unit) for k, label, unit, _ in extended.profiles[profile]["fields"]}
        good = {}
        for field in contract["fields"]:
            key, col = field["field_id"], field["column"]
            if key == "conclusion":
                result_column = col
            elif key == "quantity":
                good[col] = 1
            elif key == "category_id":
                good[col] = extended.profiles[profile]["label"]
            elif (key, field["label"], field["unit"]) in fields and key in inputs:
                good[col] = inputs[key]
                if key == PROFILE_FIELD[profile]:
                    invalid_column = col
        yield contract["sheet_name"], invalid_column, result_column, expected, good


def write_casebook(source, template, extended):
    template.download_to(source)
    examples = list(correction_examples(template, extended))
    assert len(examples) == 16
    expected = []
    increments = Counter()
    with closing(load_workbook(source)) as book:
        for sheet, column, result_col, grade, good in examples:
            for bad in (None, "待核对", -1):
                increments[sheet] += 1
                row = increments[sheet] + 3
                for letter, value in good.items():
                    book[sheet][f"{letter}{row}"] = value
                cell = f"{column}{row}"
                if bad is not None:
                    book[sheet][cell] = bad
                expected.append((sheet, cell, f"{result_col}{row}", good[column], grade, bad))
        book.save(source)
    return expected


class InputCorrectionMatrix(unittest.TestCase):
    def test_bad_rows_are_isolated_and_repairable_in_all_sixteen_standards(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            paths = AppDataPaths(root / "data")
            extended = create_extended_analysis_service(paths=paths)
            batch = create_batch_evaluation_service(paths=paths, extended=extended)
            source = root / "有误输入.xlsx"
            repaired = root / "修正输入.xlsx"
            expected = write_casebook(source, batch.template_resource, extended)
            original_hash = sha256(source.read_bytes()).digest()
            run = batch.evaluate_workbook(source)
            self.assertEqual((run.summary.data_row_count, run.summary.execution_error_rows), (48, 0))
            issues = {(issue.sheet_name, cell): issue for issue in run.summary.issues
                      if issue.kind == "INPUT_ERROR" for cell in issue.cells}
            with closing(load_workbook(run.result_workbook, data_only=True)) as result:
                for sheet, cell, out, original, grade, bad in expected:
                    with self.subTest(sheet=sheet, cell=cell):
                        self.assertEqual(result[sheet][cell].value, original if bad is None else bad)
                        if bad is None:
                            self.assertEqual(result[sheet][out].value, grade)
                            continue
                        self.assertEqual("输入错误", result[sheet][out].value)
                        issue = issues[sheet, cell]
                        self.assertEqual((cell,), issue.cells)
                        self.assertEqual((str(bad),), issue.current_values)
                        self.assertTrue(issue.field_label)
                        if sheet in ("变压器", "电动机"):
                            note_column = "U" if sheet == "变压器" else "T"
                            note = result[sheet][f"{note_column}{result[sheet][out].row}"].value
                            self.assertIn(cell, note or "")
            self.assertEqual(run.summary.input_error_rows, 32)
            self.assertEqual(sha256(source.read_bytes()).digest(), original_hash)
            with closing(load_workbook(source)) as book:
                for sheet, cell, _, original, _, _ in expected:
                    book[sheet][cell] = original
                book.save(repaired)
            corrected = batch.evaluate_workbook(repaired)
            self.assertEqual((corrected.summary.input_error_rows, corrected.summary.execution_error_rows), (0, 0))
            self.assertNotEqual(corrected.batch_record_id, run.batch_record_id)
            with closing(load_workbook(corrected.result_workbook, data_only=True)) as result:
                for sheet, _, out, _, grade, _ in expected:
                    self.assertEqual(result[sheet][out].value, grade, (sheet, out))
