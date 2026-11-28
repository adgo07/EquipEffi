"""Check all six GB 32030 source tables through the production Application."""

from contextlib import closing
from datetime import date
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
import unittest

from openpyxl import load_workbook

from equipeffi.application.services.extended_analysis import ExtendedRequest
from equipeffi.composition import create_extended_analysis_service


SOURCE = Path(__file__).resolve().parents[1] / "docs/standards/gb32030_2022/data/GB32030_2022_表值映射.xlsx"
VOLUMETRIC_ACCEPTANCE = {"hydraulic_acceptance_grade1": "1B", "hydraulic_acceptance_grade23": "2B"}
PRODUCTS = {
    1: ("small", {"basis_standard_version": "GB/T 25409-2025", "rated_motor_efficiency": "82"} | VOLUMETRIC_ACCEPTANCE),
    2: ("large", {"basis_standard_version": "JB/T 11916-2025", "specified_head": "10", "head_at_rated_flow": "10"}),
    3: ("sewage", {"basis_standard_version": "GB/T 24674-2021", "specified_head": "10", "head_at_rated_flow": "10"}),
    4: ("well", {"basis_standard_version": "GB/T 2816-2014、GB/T 2818-2014",
                 "rated_motor_efficiency": "90", "specified_pump_efficiency": "80"}),
    6: ("mixed", {"basis_standard_version": "JB/T 10608-2017"} | VOLUMETRIC_ACCEPTANCE),
}
AS_OF = date(2026, 11, 25)


def evaluate_point(lower, upper):
    return Fraction(upper) if upper is not None else Fraction(lower) + 1


def lexical(value):
    return str(Decimal(value.numerator) / Decimal(value.denominator))


def measured_limit(number, cell):
    base = Fraction(72 if number == 4 else 60)
    if cell == "—":
        return None
    if cell == "-Δηgr":
        # The signed efficiency tolerance is still unresolved for these two families.
        return None
    if cell == "-Δη":
        if number == 1:
            # GB/T 25409–2025 §5.2.2, with report-guaranteed motor efficiency 82%.
            drop = Fraction("0.1003") / Fraction("0.80") - Fraction("0.067")
        else:
            # JB/T 11916–2025 §5.2.3 and GB/T 24674–2021 §5.2.6.
            drop = Fraction("0.045")
        return base * (1 - drop)
    return base + Fraction(str(cell))


class GB32030SourceWorkbookApplication(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = create_extended_analysis_service(with_persistence=False)

    def evaluate(self, number, power, variant, efficiency, acceptance):
        profile, report = PRODUCTS[number]
        values = {
            "category_id": f"submersible_{profile}", "specified_unit_efficiency": "60",
            "pump_variant": variant, "rated_power": lexical(power),
            "pump_unit_efficiency": lexical(efficiency),
        } | report | acceptance
        return self.application.evaluate(ExtendedRequest(values, AS_OF))

    def test_all_source_rows_and_cells(self):
        observed_counts = [0, 0]
        with closing(load_workbook(SOURCE, read_only=True, data_only=True)) as workbook:
            for number in PRODUCTS:
                worksheet = workbook[f"表{number}"]
                header, *data = worksheet.iter_rows(min_row=5, values_only=True)
                rows = [row for row in data if isinstance(row[0], int)]
                variants = header[5:]
                observed_counts[0] += len(rows)
                observed_counts[1] += len(rows) * len(variants)
                for grade, lower, lower_symbol, upper, upper_symbol, *cells in rows:
                    self.assertEqual(lower_symbol, None if lower is None else ">")
                    self.assertEqual(upper_symbol, None if upper is None else "≤")
                    power = evaluate_point(lower, upper)
                    acceptance = {
                        "hydraulic_acceptance_grade1": "1B" if power <= 100 else "1U",
                        "hydraulic_acceptance_grade23": "2B" if power <= 100 else "2U",
                    } if number == 4 else {}
                    for variant, cell in zip(variants, cells, strict=True):
                        expected = measured_limit(number, cell)
                        # For cells where a threshold is unavailable, a positive test
                        # reading still permits traceability without manufacturing a limit.
                        with self.subTest(table=number, grade=grade, power=power, variant=variant):
                            result = self.evaluate(number, power, variant, expected or Fraction(1), acceptance)
                            self.assertEqual(result.standard_code, "GB 32030-2022")
                            self.assertEqual(
                                result.references["exact_thresholds"][grade - 1],
                                str(expected) if expected is not None else None,
                            )
                            if expected is not None:
                                if (number, grade, variant) == (2, 3, "轴流式"):
                                    self.assertEqual(result.evaluation_status, "INSUFFICIENT_DATA")
                                else:
                                    self.assertEqual(result.grade, f"{grade}级")
                            elif cell == "—":
                                self.assertIsNone(result.grade)
                            elif cell == "-Δηgr":
                                self.assertEqual(result.evaluation_status, "INSUFFICIENT_DATA")
            worksheet = workbook["表5"]
            _, *data = worksheet.iter_rows(min_row=5, values_only=True)
            for grade, lower, _, upper, _, code in (row for row in data if isinstance(row[0], int)):
                power = evaluate_point(lower, upper)
                observed_counts[0] += 1
                observed_counts[1] += 1
                with self.subTest(table=5, grade=grade, power=power, code=code):
                    key = "hydraulic_acceptance_grade1" if grade == 1 else "hydraulic_acceptance_grade23"
                    other_branch = {"1U": "1B", "1B": "1U", "2U": "2B", "2B": "2U"}[code]
                    # At 100 kW and just above it, class 1 uses 75/74.5%; class 2
                    # remains below those limits. Class 3 has no authorized limit.
                    efficiency = Fraction("75") if grade == 1 else Fraction("74") if grade == 2 else Fraction("71")
                    correct = self.evaluate(4, power, "充水式", efficiency, {key: code})
                    wrong = self.evaluate(4, power, "充水式", efficiency, {key: other_branch})
                    self.assertIn(f"适用报告验收等级 {'1B、2B' if power <= 100 else '1U、2U'}",
                                  " ".join(correct.references["sources"]))
                    self.assertEqual(wrong.evaluation_status, "INSUFFICIENT_DATA")
                    if grade == 3:
                        self.assertEqual(correct.evaluation_status, "INSUFFICIENT_DATA")
                    else:
                        self.assertEqual(correct.grade, f"{grade}级")
        self.assertEqual(observed_counts, [75, 279])
