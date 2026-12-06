"""三项电机标准的应用层回归，直接使用已核对工作簿的表头与表值。"""

from contextlib import closing
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import load_workbook

from equipeffi.application.services.motor_analysis_service import MotorAnalysisRequest
from equipeffi.composition import create_motor_analysis_service
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths


STANDARDS = Path(__file__).resolve().parents[1] / "specs/equipment_efficiency/source_standards"
LV = "GB 18613-2020"
HV = "GB 30254-2024"
PM = "GB 30253-2024"
WORKBOOKS = {
    LV: "gb18613_2020/data/GB18613_2020_表1-6校对数据_A1.xlsx",
    HV: "gb30254_2024/data/GB30254_2024_标准表值.xlsx",
    PM: "gb30253_2024/data/GB30253_2024_TABLE_VALUES.xlsx",
}
LV_CATEGORIES = (
    "three_phase_induction", "capacitor_start", "capacitor_run",
    "two_value_capacitor", "ac_fan_capacitor_run", "ac_fan_brushless_dc",
)
HV_ROUTES = (
    ("3300", "IC81W"), ("10000", "IC01"),
    ("6000", "IC611"), ("10000", "IC516"),
    ("3300", "IC411"), ("10000", "IC411"),
)
PM_LV = dict(category_id="gb30253_lv_async_start", rated_voltage_v="380", rated_frequency_hz="50")
PM_LV_VFD = dict(category_id="gb30253_lv_vfd", rated_voltage_v="380")
PM_ELEVATOR = dict(category_id="gb30253_elevator", rated_voltage_v="380")


def workbook(standard):
    return closing(load_workbook(STANDARDS / WORKBOOKS[standard], data_only=True, read_only=True))


def upper_sample(text):
    if text.startswith(">") and "～" not in text:
        return str(int(text[1:]) + 1)
    return text.split("～")[-1].lstrip("≤≥")


def numeric(value):
    return Decimal(str(value)) if value not in (None, "—", "－", "-") else None


def fixture(values, field, axis, power):
    return values | {field: upper_sample(axis), "rated_output_power_kw": str(power)}


def headings(row, layout):
    for col, value in enumerate(row[1:], 1):
        if not value or "级" not in value:
            continue
        if layout == "hv":
            axis, grade, _ = value.split()
        else:
            grade, axis = value.split("\n")
            if layout == "lv_speed":
                grade, axis = axis, grade
        field = "poles" if axis.endswith("极") else "rated_speed_rpm"
        if layout == "lv_speed":
            field = "max_nameplate_speed_rpm"
        yield (field, axis.removesuffix("极").removesuffix(" r/min")), int(grade.removesuffix("级")), col


def pm_routes():
    yield (1,), PM_LV
    for group, voltage in enumerate(("3300", "10000")):
        for offset, cooling in enumerate(("IC81W", "IC411", "IC666")):
            yield (2 + 3 * group + offset,), dict(
                category_id="gb30253_hv_async_start", rated_voltage_v=voltage,
                rated_frequency_hz="50", cooling_method=cooling,
            )
    yield (8, 9, 10), PM_LV_VFD
    for group, voltage in enumerate(("6000", "10000")):
        for offset, cooling in enumerate(("IC71W(IC3W7)", "IC416", "IC616")):
            first = 11 + 9 * group + 3 * offset
            yield tuple(range(first, first + 3)), dict(
                category_id="gb30253_hv_vfd", rated_voltage_v=voltage, cooling_method=cooling,
            )
    yield (29,), PM_ELEVATOR


class MotorStandardOracles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.service = create_motor_analysis_service(with_persistence=False)

    def evaluate(self, standard, values, efficiency):
        return self.service.evaluate(MotorAnalysisRequest(
            values | {"rated_efficiency_pct": str(efficiency)}, standard_code=standard,
        ))

    def assert_exact(self, result, expected):
        for grade, limit in enumerate(expected, 1):
            entry = result.thresholds.get(f"grade_{grade}", {})
            exact = entry.get("exact")
            if limit is None:
                self.assertIsNone(exact, entry)
            else:
                self.assertIsNotNone(exact, entry)
                self.assertEqual(Fraction(int(exact["numerator"]), int(exact["denominator"])), Fraction(limit))

    def assert_boundary(self, standard, values, limits, *, every_grade=False):
        # Equal thresholds, if present, must choose the highest attainable grade.
        for threshold in limits if every_grade else limits[:1]:
            for sample in (threshold, threshold - Decimal("0.000001")):
                result = self.evaluate(standard, values, sample)
                grade = next((str(index) for index, value in enumerate(limits, 1) if sample >= value), None)
                self.assertEqual((result.evaluation_status, result.grade), ("SUCCESS", grade))
                self.assert_exact(result, limits)

    def test_gb18613_all_checked_rows_and_pole_or_speed_groups(self):
        count = tested_dashes = 0
        with workbook(LV) as source:
            for table, category in enumerate(LV_CATEGORIES, 1):
                route = {"category_id": category}
                if table <= 4:
                    route.update(rated_voltage_v="380" if table == 1 else "220", rated_frequency_hz="50")
                rows = source[f"表{table}"].iter_rows(min_row=5, values_only=True)
                columns = {}
                for axis, grade, col in headings(next(rows), "lv_speed" if table == 6 else "lv"):
                    columns.setdefault(axis, {})[grade] = col
                for row_number, row in enumerate(rows, 6):
                    if not row[0]:
                        continue
                    raw_power = str(row[0])
                    if table == 1:
                        powers = raw_power.replace("~", "～").split("～")
                    else:
                        powers = (Decimal(raw_power) / 1000,)
                    for (field, axis), grades in columns.items():
                        limits = tuple(numeric(row[grades[n]]) for n in (1, 2, 3))
                        for power in powers:
                            values = fixture(route, field, axis, power)
                            with self.subTest(table=table, row=row_number, axis=axis, power=power):
                                if None in limits:
                                    result = self.evaluate(LV, values, "100")
                                    self.assertEqual((result.evaluation_status, result.reason_codes),
                                                     ("INSUFFICIENT_DATA", ("NO_INDICATOR",)))
                                    self.assert_exact(result, limits)
                                    tested_dashes += 1
                                else:
                                    self.assert_boundary(LV, values, limits, every_grade=row_number == 6)
                                count += 1
        self.assertGreater(count, 150)
        self.assertGreater(tested_dashes, 0)

    def test_gb30254_all_six_tables_at_every_power_and_pole_group(self):
        with workbook(HV) as source:
            for table, (voltage, cooling) in enumerate(HV_ROUTES, 1):
                route = dict(category_id="gb30254_cage_induction", rated_voltage_v=voltage,
                             rated_frequency_hz="50", cooling_method=cooling)
                rows = source[f"表{table}"].iter_rows(min_row=7, values_only=True)
                columns = {}
                for axis, grade, col in headings(next(rows), "hv"):
                    columns.setdefault(axis, {})[grade] = col
                data = [(index, row) for index, row in enumerate(rows, 8) if row[0]]
                for axis, grades in columns.items():
                    field, label = axis
                    for row_number, row in data:
                        limits = tuple(numeric(row[grades[n]]) for n in (1, 2, 3))
                        values = fixture(route, field, label, row[0])
                        with self.subTest(table=table, row=row_number, axis=label):
                            result = self.evaluate(HV, values, "100")
                            self.assertEqual(result.references["table_number"], table)
                            if None in limits:
                                self.assertEqual((result.evaluation_status, result.reason_codes),
                                                 ("OUT_OF_STANDARD_SCOPE", ("NO_THRESHOLD",)))
                                self.assertFalse(result.thresholds)
                            else:
                                self.assert_boundary(HV, values, limits, every_grade=True)

    def test_gb30253_all_29_tables_from_workbook_headers_and_first_rows(self):
        reached = set()
        with workbook(PM) as source:
            for tables, route in pm_routes():
                axes = {}
                for table in tables:
                    header, first = source[f"表{table:02}"].iter_rows(min_row=6, max_row=7, values_only=True)
                    for axis, grade, col in headings(header, "pm"):
                        axes.setdefault(axis, {})[grade] = (table, first[0], numeric(first[col]))
                for (field, axis), grades in axes.items():
                    columns = tuple(grades[n] for n in (1, 2, 3))
                    limits = tuple(col[2] for col in columns)
                    values = fixture(route, field, axis, columns[0][1])
                    with self.subTest(tables=tables, axis=axis):
                        self.assertEqual({col[1] for col in columns}, {columns[0][1]})
                        result = self.evaluate(PM, values, "100")
                        self.assertEqual(tuple(result.references["table_numbers"]), tables)
                        for grade, col in enumerate(columns, 1):
                            lookup = result.references["grade_lookups"][f"grade_{grade}"]
                            self.assertEqual(lookup["table_number"], col[0])
                            self.assertEqual(lookup["source_cells"][0]["source_sheet"], f"表{col[0]:02}")
                            reached.add(col[0])
                        self.assert_exact(result, limits)
                        if None in limits:
                            self.assertEqual((result.evaluation_status, result.reason_codes),
                                             ("INSUFFICIENT_DATA", ("NO_THRESHOLD",)))
                        else:
                            self.assert_boundary(PM, values, limits, every_grade=True)
        self.assertEqual(reached, set(range(1, 30)))

    def test_gb30253_every_power_and_speed_or_pole_group_against_source_cells(self):
        checked = 0
        with workbook(PM) as source:
            for tables, route in pm_routes():
                grades_by_point = {}
                for table in tables:
                    rows = source[f"表{table:02}"].iter_rows(min_row=6, values_only=True)
                    columns = list(headings(next(rows), "pm"))
                    for row_number, row in enumerate(rows, 7):
                        for axis, grade, col in columns:
                            key = (upper_sample(str(row[0])), *axis)
                            raw = numeric(row[col])
                            # Only the explicitly excluded source cell in 001 is masked.
                            if (table, row_number, col) == (1, 23, 13):
                                self.assertEqual(raw, 0)
                                raw = None
                            grades_by_point.setdefault(key, {})[grade] = raw
                for (power, field, axis), grades in grades_by_point.items():
                    limits = tuple(grades[n] for n in (1, 2, 3))
                    with self.subTest(tables=tables, power=power, axis=axis):
                        result = self.evaluate(PM, fixture(route, field, axis, power), "100")
                        if None in limits:
                            self.assertEqual((result.evaluation_status, result.reason_codes),
                                             ("INSUFFICIENT_DATA", ("NO_THRESHOLD",)))
                        else:
                            self.assertEqual(result.grade, "1")
                            self.assert_exact(result, limits)
                    checked += 1
        self.assertGreater(checked, 2000)

    def test_gb30253_known_ambiguous_boundaries_hold_the_adopted_decisions(self):
        # 表01!N23 的可疑 0.0 按 EQP-STD-GB30253-001 排除，不生成限值。
        with workbook(PM) as source:
            self.assertEqual(source["表01"]["N23"].value, 0)
        excluded = self.evaluate(PM, PM_LV | {"rated_output_power_kw": "55", "poles": "12"}, "100")
        self.assertEqual((excluded.evaluation_status, excluded.reason_codes), ("INSUFFICIENT_DATA", ("NO_THRESHOLD",)))
        self.assertFalse(excluded.thresholds)
        source = excluded.references["grade_lookups"]["grade_2"]["source_cells"][0]
        self.assertEqual((source["source_cell"], source["excluded_by_issue"]), ("N23", "EQP-STD-GB30253-001"))

        # 表8–10在550 r/min、0.65 kW处的暂行插值按既有Owner决定保留。
        result = self.evaluate(PM, PM_LV_VFD | {"rated_output_power_kw": "0.65", "rated_speed_rpm": "550"}, "82.125")
        self.assertEqual((result.evaluation_status, result.grade), ("SUCCESS", "1"))
        self.assert_exact(result, tuple(map(Decimal, ("82.125", "78.60", "74.60"))))
        self.assertIn("EQP-STD-GB30253-003", result.references["standard_issues"])

    def test_motor_missing_scope_and_invalid_status_in_record_workflow(self):
        cases = (
            (LV, {"category_id": "capacitor_start", "rated_voltage_v": "220", "rated_frequency_hz": "50",
                  "rated_output_power_kw": "0.12", "poles": "2", "rated_efficiency_pct": "70"},
             "INSUFFICIENT_DATA", "SAVED"),
            (HV, {"category_id": "gb30254_cage_induction", "rated_voltage_v": "10000", "rated_frequency_hz": "50",
                  "rated_output_power_kw": "500", "cooling_method": "IC411", "poles": "10", "rated_efficiency_pct": "95"},
             "OUT_OF_STANDARD_SCOPE", "SAVED"),
            (PM, PM_LV | {"rated_output_power_kw": "55", "poles": "12", "rated_efficiency_pct": "95"},
             "INSUFFICIENT_DATA", "SAVED"),
            (PM, PM_LV | {"rated_output_power_kw": "0.55", "poles": "2", "rated_efficiency_pct": "101"},
             "INVALID_INPUT", "NOT_ELIGIBLE"),
        )
        with TemporaryDirectory() as directory:
            service = create_motor_analysis_service(paths=AppDataPaths(Path(directory)))
            for code, values, status, record_status in cases:
                with self.subTest(code=code, status=status):
                    outcome = service.analyze_and_record(MotorAnalysisRequest(values, standard_code=code))
                    self.assertEqual((outcome.result.evaluation_status, outcome.record_status), (status, record_status))
                    if record_status == "SAVED":
                        self.assertEqual((outcome.record.standard_code, outcome.record.evaluation_status), (code, status))
                    else:
                        self.assertIsNone(outcome.record)


if __name__ == "__main__":
    unittest.main()
