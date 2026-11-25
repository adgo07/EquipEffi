"""设备监察台账与铭牌的脱敏用例，限值取自标准校对表。"""

from contextlib import closing
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import load_workbook

from equipeffi.application.services.motor_analysis_service import MotorAnalysisRequest
from equipeffi.composition import (
    create_batch_evaluation_service,
    create_extended_analysis_service,
    create_motor_analysis_service,
)
from equipeffi.domain.devices.motor_hv.input_contract import HV_CATEGORY
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths


@dataclass(frozen=True)
class MotorSample:
    label: str
    category: str
    standard: str
    voltage_v: str
    power_kw: str
    poles: str
    efficiency_pct: str
    cooling: str
    thresholds: tuple[str, str, str]
    grade: str
    standard_cells: str

    def values(self):
        return {
            "category_id": self.category,
            "rated_voltage_v": self.voltage_v,
            "rated_frequency_hz": "50",
            "cooling_method": self.cooling,
            "rated_output_power_kw": self.power_kw,
            "poles": self.poles,
            "rated_efficiency_pct": self.efficiency_pct,
        }


LV = "three_phase_induction"
HV = "gb30254_cage_induction"
GB18613 = "GB 18613-2020"
GB30254 = "GB 30254-2024"
SAMPLES = (
    MotorSample("LV-01", LV, GB18613, "380", "11", "2", "94", "",
                ("94.0", "92.6", "91.2"), "1", "表1!B21/F21/J21"),
    MotorSample("LV-02", LV, GB18613, "380", "37", "2", "95.8", "",
                ("95.8", "94.8", "93.7"), "1", "表1!B26/F26/J26"),
    MotorSample("LV-03", LV, GB18613, "380", "90", "2", "96.6", "",
                ("96.6", "95.8", "95.0"), "1", "表1!B30/F30/J30"),
    MotorSample("HV-01", HV, GB30254, "10000", "500", "6", "94.5", "IC411",
                ("95.2", "94.5", "93.8"), "2", "表6!H16:J16"),
    MotorSample("HV-02", HV, GB30254, "10000", "560", "2", "95.0", "IC411",
                ("95.6", "95.0", "94.3"), "2", "表6!B17:D17"),
)


class InspectionMotorSamples(unittest.TestCase):
    def test_nameplate_samples_use_the_exact_standard_grade_thresholds(self):
        service = create_motor_analysis_service(with_persistence=False)
        for sample in SAMPLES:
            with self.subTest(sample=sample.label, source=sample.standard_cells):
                result = service.evaluate(MotorAnalysisRequest(sample.values(), standard_code=sample.standard))
                self.assertEqual(result.standard_code, sample.standard)
                self.assertEqual((result.evaluation_status, result.grade), ("SUCCESS", sample.grade))
                exact = (
                    result.thresholds[f"grade_{grade}"]["exact"] for grade in (1, 2, 3)
                )
                self.assertEqual(
                    tuple(Fraction(int(value["numerator"]), int(value["denominator"])) for value in exact),
                    tuple(Fraction(value) for value in sample.thresholds),
                )

    def test_same_samples_in_the_current_workbook_form_one_batch_record(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            paths = AppDataPaths(root / "data")
            extended = create_extended_analysis_service(paths=paths)
            batch = create_batch_evaluation_service(paths=paths, motor_candidate=True, extended=extended)
            source = root / "motor-inspection-samples.xlsx"
            batch.template_resource.download_to(source)
            labels = {
                LV: "三相异步电动机（一般用途或一般用途防爆）",
                HV: HV_CATEGORY.label,
            }
            with closing(load_workbook(source)) as workbook:
                sheet = workbook["电动机"]
                for row, sample in enumerate(SAMPLES, 4):
                    for column, value in (
                        ("B", sample.label), ("D", 1), ("F", labels[sample.category]),
                        ("G", sample.voltage_v), ("H", "50"), ("I", sample.cooling),
                        ("J", sample.power_kw), ("K", sample.poles), ("M", sample.efficiency_pct),
                    ):
                        sheet[f"{column}{row}"] = value
                workbook.save(source)

            source_bytes = source.read_bytes()
            run = batch.evaluate_workbook(source, destination=root / "motor-results.xlsx")
            self.assertEqual(run.batch_record_error, "")
            self.assertEqual(run.summary.input_error_rows, 0, run.summary.issues)
            self.assertEqual(run.summary.execution_error_rows, 0, run.summary.issues)
            self.assertEqual(run.summary.conclusion_quantities, {"1级": 3, "2级": 2})
            self.assertEqual(source.read_bytes(), source_bytes)
            records = batch.list_batch_records()
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0].standard_code, "MULTI")
            self.assertEqual(records[0].total_quantity, len(SAMPLES))
            self.assertEqual(extended.records.list_records(), [])
            with closing(load_workbook(run.result_workbook, read_only=True, data_only=True)) as workbook:
                sheet = workbook["电动机"]
                for row, sample in enumerate(SAMPLES, 4):
                    with self.subTest(sample=sample.label):
                        self.assertEqual(sheet[f"Q{row}"].value, f"{sample.grade}级")
                        self.assertEqual(
                            tuple(Decimal(str(sheet[f"{column}{row}"].value)) for column in "NOP"),
                            tuple(map(Decimal, sample.thresholds)),
                        )


if __name__ == "__main__":
    unittest.main()
