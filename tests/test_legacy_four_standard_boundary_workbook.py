"""Mixed V6.8 workbook tests for four standard-selection and evidence boundaries."""

from contextlib import closing
from hashlib import sha256
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from openpyxl import load_workbook

from equipeffi.composition import create_batch_evaluation_service, create_extended_analysis_service
from equipeffi.infrastructure.excel.template_resource import V68ExtendedTemplateResource
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths


class LegacyFourStandardBoundaryWorkbook(unittest.TestCase):
    def test_mixed_workbook_keeps_source_and_standard_local_decisions(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            paths = AppDataPaths(root / "data")
            extended = create_extended_analysis_service(with_persistence=False)
            service = create_batch_evaluation_service(paths=paths, motor_candidate=True, extended=extended)
            source = root / "四项边界.xlsx"
            V68ExtendedTemplateResource().download_to(source)
            cases = self.cases()
            with closing(load_workbook(source)) as workbook:
                for sheet, row, _, _, fields in cases:
                    for column, value in fields.items():
                        workbook[sheet][f"{column}{row}"] = value
                workbook.save(source)

            before = sha256(source.read_bytes()).hexdigest()
            result = service.evaluate_workbook(source)
            self.assertFalse(result.batch_record_error)
            self.assertEqual(sha256(source.read_bytes()).hexdigest(), before)
            self.assertEqual(result.summary.data_row_count, len(cases))
            weighted_conclusions = {}
            with closing(load_workbook(result.result_workbook, read_only=True, data_only=True)) as workbook:
                for sheet, row, conclusion_column, expected, fields in cases:
                    with self.subTest(sheet=sheet, row=row):
                        self.assertEqual(workbook[sheet][f"{conclusion_column}{row}"].value, expected)
                    weighted_conclusions[expected] = weighted_conclusions.get(expected, 0) + fields["D"]
                self.assertEqual(workbook["变压器"]["L4"].value, 722.5)
                self.assertEqual(workbook["变压器"]["L5"].value, 722.5)
                self.assertEqual(workbook["工业锅炉"]["O4"].value, 90)
                self.assertEqual(workbook["工业锅炉"]["O5"].value, 80)
            self.assertEqual(result.summary.conclusion_quantities, weighted_conclusions)

            record = service.open_batch_record(result.batch_record_id)
            self.assertEqual((record.template_version, record.standard_code), ("V6.8", "MULTI"))
            self.assertEqual(record.source_workbook_sha256.lower(), before)
            compressor_rows = record.summary["compressor_row_evidence"]
            lookup = compressor_rows[0]["lookup"]
            self.assertEqual((lookup["selected_power_kw"], lookup["selected_pressure_mpa"]), ("4", "0.7"))
            self.assertEqual(record.summary["boiler_row_evidence"][0]["minimum_limit"]["source_kind"], "OWNER_DESIGN_LIMIT")
            with closing(sqlite3.connect(paths.records_db)) as connection:
                self.assertEqual(connection.execute("select count(*) from record").fetchone()[0], 0)
                self.assertEqual(connection.execute("select count(*) from batch_record").fetchone()[0], 1)

    @staticmethod
    def cases():
        # GB 19762 §3.1 and Table 2. Anonymized field sample, with the reported point
        # used conditionally as the specified point. Omitting it must prevent a grade.
        # Q 233.6 m³/h, H 18.4 m and 1475 min⁻¹ give n_s ≈154.37. At 79.78%,
        # Table 2 second-grade limit 78.184039% is met; first limit 80.184039% is not.
        pump = dict(D=2, F="单级石油化工离心泵", G="233.6", H="18.4", I=1475, K="单吸", L=1, M="79.78")
        unknown_pump_point = dict(D=3, F=pump["F"], I=1475, K="单吸", L=1, M="79.78")

        # GB 20052 Table 2, B-group 4% branch and Owner D-01. 565 kVA is the
        # midpoint of 500 and 630, with first-grade P0 limits 670 and 775 W.
        # An input of 4.2% must not move interpolation across the 630 kVA split.
        transformer = dict(D=5, F="10kV干式三相双绕组无励磁调压配电变压器",
                           G=565, H="电工钢，B级（100℃）", I="4.2", J="722.5", K=1000)

        # GB 19153 §1 and Table 1 / Owner D02. At 3.5 kW and 0.75 MPa,
        # look up 4 kW and 0.7 MPa, with a first-grade limit of 7.8 at G118.
        # 0.25 MPa is in scope but below the first
        # listed Table 1 pressure, so no source limit exists at that point.
        compressor = dict(D=7, F="一般用喷油回转空气压缩机", G="3.5", I="0.75", J="风冷", K="7.8")

        # GB 24500 §1 and Table 3 notes. Exact 8374 kJ/kg uses the source table;
        # just below that point, the approved design limit can conflict with grade.
        boiler = dict(D=13, F="固定式水介质蒸汽锅炉／生物质", G="生物质", H=10, I="0.1", J="8373.99", L=88, O=90)
        return (
            ("离心泵", 4, "X", "2级", pump),
            ("离心泵", 5, "X", "无法判定", unknown_pump_point),
            ("变压器", 4, "R", "1级", transformer),
            ("变压器", 5, "R", "2级", transformer | {"D": 6, "J": "722.50001"}),
            ("空压机", 4, "O", "1级", compressor),
            ("空压机", 5, "O", "无法判定", compressor | {"D": 8, "I": "0.25"}),
            ("空压机", 6, "O", "2级", compressor | {"D": 9, "G": "4", "I": "0.7", "K": "7.800001"}),
            ("工业锅炉", 4, "P", "1级", boiler),
            ("工业锅炉", 5, "P", "1级", {k: v for k, v in (boiler | {"D": 17, "J": "8374"}).items() if k != "O"}),
            ("工业锅炉", 6, "P", "不在范围", {k: v for k, v in (boiler | {"D": 19, "I": "3.8"}).items()
                                        if k not in {"J", "L", "O"}}),
        )
