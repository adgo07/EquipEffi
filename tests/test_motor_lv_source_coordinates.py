"""GB 18613—2020 运行包、冻结校对册和归档 PDF 逐格证据的交叉核验。"""

from collections import Counter
from contextlib import closing
import csv
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import unittest

from openpyxl import load_workbook
from openpyxl.utils.cell import coordinate_to_tuple


ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = Path(__file__).resolve().parent / "fixtures/source_evidence"
STAGE_A = EVIDENCE / "standard_archive_20261024/gb18613_2020"
ACCEPTANCE = EVIDENCE / "gb18613_acceptance_20261024"
PACK = ROOT / "src/equipeffi/resources/standards/gb18613_2020.json"
ACCEPTANCE_CSV = "evidence/cell_compare.csv"
LOCATION_CSV = "evidence/source_cell_audit.csv"
SPEED_BANDS = ("≤500", "500~700", "700~1000", "1000~1300", ">1300")
PDF_STATES = {"NUMBER": "NUMERIC", "DASH_SOURCE": "HORIZONTAL_DASH", "EMPTY_SOURCE": "SOURCE_BLANK"}


def read_json(path):
    return json.loads(path.read_bytes())


def file_hash(path):
    return sha256(path.read_bytes()).hexdigest()


def read_pdf_evidence(path):
    with path.open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def normalized(value, source_kind):
    if source_kind == "NUMBER":
        return Decimal(str(value))
    return "" if value is None else str(value)


def runtime_cells(pack):
    for table in pack["tables"]:
        for row in table["rows"]:
            yield table["table_no"], row["power"], "额定功率", row["source_row_id"]
            for branch, grades in row["branches"].items():
                for grade, cell in grades.items():
                    label = f"{grade.removeprefix('grade_')}级"
                    if table["table_no"] == 6:
                        band = SPEED_BANDS[int(branch.removeprefix("rpm_band_")) - 1]
                        label = f"{band}/{label}"
                    else:
                        label = f"{label}/{branch.removeprefix('poles_')}极"
                    yield table["table_no"], cell, label, row["source_row_id"]


class LowVoltageMotorSourceCoordinatesTests(unittest.TestCase):
    def test_all_runtime_cells_join_the_frozen_workbook_to_independent_pdf_evidence(self):
        pack = read_json(PACK)
        source_files = read_json(ACCEPTANCE / "source_manifest.json")["files"]
        workbook_source = pack["source_files"]["source_workbook"]
        workbook_path = (ROOT / "specs/equipment_efficiency/source_standards"
                         / Path(workbook_source["path"]).relative_to("docs/standards"))
        self.assertEqual(workbook_source["sha256"], source_files["workbook"]["sha256"])
        self.assertEqual(workbook_source["sha256"], file_hash(workbook_path))

        locators = STAGE_A / LOCATION_CSV
        comparison = ACCEPTANCE / ACCEPTANCE_CSV
        stage_a_manifest = read_json(STAGE_A / "evidence/delivery_manifest.json")["files"]
        acceptance_manifest = read_json(ACCEPTANCE / "ARCHIVE_MANIFEST.json")["files"]
        expected_locations_hash, = (row["sha256"] for row in stage_a_manifest if row["path"] == LOCATION_CSV)
        expected_comparison_hash, = (
            row["sha256"] for row in acceptance_manifest if row["archived_path"] == ACCEPTANCE_CSV
        )
        self.assertEqual(expected_locations_hash, file_hash(locators))
        self.assertEqual(expected_comparison_hash, file_hash(comparison))
        by_sheet_cell = {(row["sheet"], row["cell"]): row for row in read_pdf_evidence(locators)}
        verified = {
            (row["workbook_sheet"], int(row["workbook_row"]), row["column"]): row
            for row in read_pdf_evidence(comparison)
        }
        self.assertEqual((1290, 1290), (len(by_sheet_cell), len(verified)))
        with closing(load_workbook(workbook_path, read_only=True, data_only=True)) as workbook:
            workbook_rows = {
                f"表{number}": dict(enumerate(workbook[f"表{number}"].values, 1)) for number in range(1, 7)
            }
        seen_kinds, seen_pages = Counter(), Counter()
        for table, item, label, row_id in runtime_cells(pack):
            sheet, address = item["source_sheet"], item["source_cell"]
            with self.subTest(sheet=sheet, address=address):
                self.assertEqual(f"表{table}", sheet)
                location = by_sheet_cell.pop((sheet, address))
                workbook_row, column = coordinate_to_tuple(address)
                self.assertEqual(column, int(location["source_column"]))
                self.assertEqual(label, location["branch"].replace("～", "~"))
                self.assertEqual(f"GB18613-T{table:02d}-R{workbook_row:03d}", row_id)
                table_row = workbook_rows[sheet][workbook_row]
                page, segment_row = table_row[-2:]
                self.assertEqual((page, segment_row), (int(location["pdf_page"]), int(location["source_body_row"])))
                self.assertEqual(page - 2, int(location["printed_page"]))
                self.assertEqual(source_files["pdf"]["sha256"], location["source_sha256"])
                x0, y0, x1, y1 = map(Decimal, location["source_bbox_pt"].split(","))
                self.assertTrue(0 < x0 < x1 and 0 < y0 < y1)

                pdf_column = label if table == 6 else label.replace("/", "")
                evidence = verified.pop((sheet, workbook_row, pdf_column))
                self.assertEqual("PASS", evidence["result"])
                self.assertEqual((page, segment_row), (int(evidence["pdf_page"]), int(evidence["segment_row"])))
                kind = location["source_kind"]
                value = normalized(location["source_lexeme"], kind)
                for observed in (table_row[column - 1], item["source_text"],
                                 evidence["pdf_value"], evidence["workbook_value"]):
                    self.assertEqual(value, normalized(observed, kind))
                if column > 1:
                    self.assertEqual(row_id, item["source_row_id"])
                    self.assertEqual(PDF_STATES[kind], item["source_state"])
                    if kind == "NUMBER":
                        self.assertEqual(value, Decimal(item["value"]))
                    else:
                        self.assertIsNone(item["value"])
                seen_kinds[kind] += 1
                seen_pages[page] += 1

        self.assertEqual(0, len(by_sheet_cell))
        self.assertEqual(0, len(verified))
        self.assertEqual({"NUMBER": 1256, "DASH_SOURCE": 32, "POWER_RANGE": 1, "EMPTY_SOURCE": 1}, seen_kinds)
        self.assertEqual({4: 403, 5: 200, 6: 233, 7: 358, 8: 96}, seen_pages)
