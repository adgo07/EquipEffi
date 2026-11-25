"""监察台账中五行损耗数据经 V6.8 批量评价，限值取 GB 20052—2024 冻结表。"""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import load_workbook

from equipeffi.composition import create_batch_evaluation_service, create_extended_analysis_service
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths


class InspectionTransformerSamples(unittest.TestCase):
    def test_batch_with_mixed_loss_units_and_quantities(self):
        oil = "35kV油浸式三相双绕组有载调压电力变压器"
        dry = "10kV干式三相双绕组无励磁调压配电变压器"
        f_class = "电工钢，F级（120℃）"
        # 输入列按台账记录的 W；表4限值 6/51.1 kW，表2限值原单位为 W。
        # 一级限值来源依次为 GB20052-R000188、R000154、R000160。
        cases = (
            (2, oil, 12500, None, 5930, 51020, 6000, 51100),
            (2, dry, 1600, f_class, 1364, 10483, 1415, 10555),
            (4, dry, 1600, f_class, 1359, 10479, 1415, 10555),
            (4, dry, 2000, f_class, 1706, 12924, 1760, 13005),
            (2, dry, 1600, f_class, 1361, 10481, 1415, 10555),
        )
        with TemporaryDirectory() as directory:
            paths = AppDataPaths(Path(directory) / "data")
            extended = create_extended_analysis_service(with_persistence=False)
            service = create_batch_evaluation_service(paths=paths, extended=extended)
            source = Path(directory) / "sample.xlsx"
            service.template_resource.download_to(source)
            book = load_workbook(source)
            try:
                sheet = book["变压器"]
                for row, case in enumerate(cases, 4):
                    count, category, kva, condition, p0, pk, _, _ = case
                    for col, value in zip("DFGHJK", (count, category, kva, condition, p0, pk)):
                        sheet[f"{col}{row}"] = value
                book.save(source)
            finally:
                book.close()

            result = service.evaluate_workbook(source)
            self.assertEqual(result.batch_record_error, "")
            self.assertEqual(result.summary.data_row_count, 5)
            self.assertEqual(result.summary.conclusion_quantities, {"1级": 14})
            output = load_workbook(result.result_workbook, read_only=True, data_only=True)
            try:
                rows = output["变压器"].iter_rows(min_row=4, max_row=8, values_only=True)
                for case, values in zip(cases, rows, strict=True):
                    with self.subTest(losses=case[4:6]):
                        self.assertEqual((values[11], values[14]), case[6:])
                        self.assertEqual(values[17], "1级")
            finally:
                output.close()

