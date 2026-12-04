"""Recheck GB 30253 source-table selections through the Windows Qt and Excel entry points."""
from argparse import ArgumentParser
from contextlib import closing
from csv import DictReader
from decimal import Decimal, ROUND_HALF_UP
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from time import monotonic
from unittest.mock import patch

from openpyxl import load_workbook
from openpyxl.utils.cell import coordinate_to_tuple
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QFileDialog, QLineEdit

from equipeffi.composition import (
    create_batch_evaluation_service,
    create_settings_runtime,
    create_standard_runtime,
)
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths
from equipeffi.presentation.qt.shell import MainWindow

STANDARD = "GB 30253-2024"
ROOT = Path(__file__).resolve().parents[4]
INDEPENDENT_CELLS = (
    ROOT / "docs/governance/device_full_acceptance_20261013/motors/independent_cell_comparison.csv"
)
SOURCE_BOOK = ROOT / "docs/standards/gb30253_2024/data/GB30253_2024_TABLE_VALUES.xlsx"
COLS = dict(category_id="F", rated_voltage_v="G", rated_frequency_hz="H", cooling_method="I",
            rated_output_power_kw="J", poles="K", rated_speed_rpm="L", rated_efficiency_pct="M")
ISSUE_003 = "EQP-STD-GB30253-003"
ISSUE_004 = "EQP-STD-GB30253-004"


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def assert_eq(actual, expected, label):
    assert actual == expected, (label, actual, expected)


def source_cells():
    with INDEPENDENT_CELLS.open(encoding="utf-8-sig", newline="") as stream:
        records = {
            (int(row["table"]), row["cell"]): row
            for row in DictReader(stream) if row["standard"] == "30253"
        }
    assert_eq(len(records), 11510, "number of historic independent PDF cells")
    sheets = {}
    with closing(load_workbook(SOURCE_BOOK, read_only=True, data_only=True)) as book:
        for table in range(1, 30):
            sheets[table] = list(book[f"表{table:02}"].values)
        for (table, address), row in records.items():
            r, c = coordinate_to_tuple(address)
            source = row["source"]
            value = sheets[table][r - 1][c - 1]
            try:
                equal = Decimal(source) == Decimal(str(value))
            except ArithmeticError:
                equal = (
                    len(source) == 1 and value == "—"
                    or source.replace("~", "～") == value
                )
            assert equal, (table, address, source, value)
    return records


def inputs(branch, voltage, power, *, poles=None, rpm=None, cooling=None, frequency="50"):
    fields = {
        "category_id": f"gb30253_{branch}", "rated_voltage_v": voltage, "rated_output_power_kw": power,
        "poles": poles, "rated_speed_rpm": rpm, "cooling_method": cooling,
        "rated_frequency_hz": frequency if poles else None,
    }
    return {key: value for key, value in fields.items() if value is not None}


def make_cases(cells):
    cases = []

    def expect(name, values, address, limits, measurements, issue=None):
        for efficiency in measurements:
            grade = next((f"{i}级" for i, limit in enumerate(limits, 1) if Fraction(efficiency) >= limit),
                         "未达3级")
            cases.append({
                "id": f"{name}-{efficiency}", "facts": values | {"rated_efficiency_pct": efficiency},
                "status": "SUCCESS", "label": grade, "limits": [str(Fraction(n)) for n in limits],
                "cells": address, "issue": issue,
            })

    def direct(name, values, addresses):
        limits = tuple(Decimal(cells[(table, address)]["source"]) for table, address in addresses)
        precisions = (value + shift for value in limits for shift in
                      (Decimal("0.000001"), Decimal(0), Decimal("-0.000001")))
        expect(name, values, addresses, limits, map(str, dict.fromkeys(precisions)))

    def rejected(name, values, status="OUT_OF_STANDARD_SCOPE", reason=None):
        cases.append({
            "id": name, "facts": values | {"rated_efficiency_pct": "100"},
            "status": status, "label": {
                "OUT_OF_STANDARD_SCOPE": "不在范围", "INSUFFICIENT_DATA": "无法判定",
            }[status], "reason": reason,
        })

    a = inputs("lv_async_start", "1140", "0.55", poles="2")
    c = inputs("lv_vfd", "1140", "0.55", rpm="900")
    e = inputs("elevator", "1140", "0.55", rpm="100")
    direct("A", a, [(1, key) for key in ("B7", "I7", "P7")])
    direct("C", c, [(table, "E7") for table in (8, 9, 10)])
    direct("E", e, [(29, key) for key in ("H7", "O7", "V7")])
    direct("E-just-above-100", e | {"rated_speed_rpm": "100.000001"},
           [(29, key) for key in ("G7", "N7", "U7")])
    direct("C-just-above-900", c | {"rated_speed_rpm": "900.000001"},
           [(table, "D7") for table in (8, 9, 10)])

    for offset, (voltage, cooling_codes) in enumerate((
        ("3000", ("IC86W", "IC411", "IC511")),
        ("10000", ("IC71W(IC3W7)", "IC416", "IC666")),
    )):
        for group, cooling in enumerate(cooling_codes):
            number = 2 + 3 * offset + group
            branch_b = inputs("hv_async_start", voltage, "200", poles="4", cooling=cooling)
            direct(f"B-table-{number}", branch_b, [(number, key) for key in ("B7", "G7", "L7")])
            first = 11 + 9 * offset + 3 * group
            branch_d = inputs("hv_vfd", "6000" if offset == 0 else voltage, "200", rpm="3000", cooling=cooling)
            direct(f"D-tables-{first}-{first+2}", branch_d, [(table, "B7") for table in range(first, first + 3)])
    b = inputs("hv_async_start", "3300", "200", poles="4", cooling="IC81W")
    direct("B-3300-V", b, [(2, key) for key in ("B7", "G7", "L7")])
    d = inputs("hv_vfd", "3300", "200", rpm="3000", cooling="IC81W")
    direct("D-4000-kW", d | {"rated_output_power_kw": "4000"}, [(table, "B31") for table in (11, 12, 13)])

    for tables, columns, u, v, facts, issue, samples in (
        ((8, 9, 10), ("F", "E"), Fraction(1, 2), Fraction(1, 2),
         c | {"rated_output_power_kw": "0.65", "rated_speed_rpm": "550"}, ISSUE_003,
         ("82.124999", "82.125", "82.125001", "78.599999", "78.6", "74.599999", "74.6")),
        ((11, 12, 13), ("C", "B"), Fraction(7, 20), Fraction(1, 3),
         d | {"rated_output_power_kw": "207", "rated_speed_rpm": "2000"}, ISSUE_004,
         ("93.703333333333", "93.703333333334")),
    ):
        weights = ((1-u)*(1-v), (1-u)*v, u*(1-v), u*v)
        coordinates = [f"{col}{row}" for row in (7, 8) for col in columns]
        limits = [
            sum(weight * Fraction(cells[(table, cell)]["source"])
                for weight, cell in zip(weights, coordinates, strict=True))
            for table in tables
        ]
        expect(f"{tables[0]}-bilinear", facts, [(t, p) for t in tables for p in coordinates],
               limits, samples, issue)

    for name, base, field, value, reason in (
        ("A-1140-V-exceeded", a, "rated_voltage_v", "1140.01", "VOLTAGE_OUT_OF_SCOPE"),
        ("A-60-Hz", a, "rated_frequency_hz", "60", "FREQUENCY_OUT_OF_SCOPE"),
        ("A-power-too-low", a, "rated_output_power_kw", "0.549999", "POWER_OUT_OF_SCOPE"),
        ("A-poles-too-many", a, "poles", "18", "POLES_OUT_OF_SCOPE"),
        ("B-unsupported-voltage", b, "rated_voltage_v", "6900", "VOLTAGE_OUT_OF_SCOPE"),
        ("B-over-2000-kW", b, "rated_output_power_kw", "2000.01", "POWER_OUT_OF_SCOPE"),
        ("C-just-over-6000-rpm", c, "rated_speed_rpm", "6000.001", "SPEED_OUT_OF_SCOPE"),
        ("C-just-over-1250-kW", c, "rated_output_power_kw", "1250.001", "POWER_OUT_OF_SCOPE"),
        ("D-just-over-3000-rpm", d, "rated_speed_rpm", "3000.001", "SPEED_OUT_OF_SCOPE"),
        ("D-below-200-kW", d, "rated_output_power_kw", "199.999", "POWER_OUT_OF_SCOPE"),
        ("E-just-over-110-kW", e, "rated_output_power_kw", "110.001", "POWER_OUT_OF_SCOPE"),
    ):
        rejected(name, base | {field: value}, reason=reason)
    rejected("001-55-kW-12-poles", a | {"rated_output_power_kw": "55", "poles": "12"},
             "INSUFFICIENT_DATA", "NO_THRESHOLD")
    rejected("001-46-kW-12-poles", a | {"rated_output_power_kw": "46", "poles": "12"},
             "INSUFFICIENT_DATA", "NO_THRESHOLD")
    rejected("A-unlisted-14-poles", a | {"poles": "14"}, "INSUFFICIENT_DATA", "NO_POLE_COLUMN")
    return cases


def exact_limits(thresholds):
    return [
        str(Fraction(int(result["exact"]["numerator"]), int(result["exact"]["denominator"])))
        for result in thresholds.values() if "exact" in result
    ]


def check_result(case, status, label, thresholds, lookups, issues, reasons):
    assert_eq((status, label), (case["status"], case["label"]), case["id"])
    assert_eq(exact_limits(thresholds), case.get("limits", []), f"{case['id']} limits")
    if "cells" in case:
        actual_cells = {
            (lookup["table_number"], cell["source_cell"])
            for lookup in lookups.values() for cell in lookup["source_cells"]
        }
        assert_eq(actual_cells, set(case["cells"]), f"{case['id']} source locations")
    if case.get("issue"):
        assert_eq(issues.get(case["issue"]), "PROVISIONAL" if case["issue"] == ISSUE_003 else "RESOLVED", case["id"])
    if case.get("reason"):
        assert case["reason"] in reasons, (case["id"], reasons)


def snapshots(path, table):
    with closing(sqlite3.connect(path)) as connection:
        return connection.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()


def screenshot(window, target):
    window.repaint()
    QTest.qWait(120)
    assert window.grab().save(str(target)), target


def wait_for(predicate, message):
    deadline = monotonic() + 60
    while not predicate() and monotonic() < deadline:
        QTest.qWait(25)
    assert predicate(), message


def run(out, pdf):
    out.mkdir(parents=True, exist_ok=True)
    assert_eq(digest(pdf), "6e6878b22b125c86efb31e6e198b941b15bb25ae8e79a63993a9361c914f3053", "source PDF")
    assert_eq(digest(SOURCE_BOOK), "34cafd69c14bc5b15d4e674ab7a18b49ec8cc55fe34175a698b827074d2004a1", "mapped source XLSX")
    cells = source_cells()
    cases = make_cases(cells)
    app = QApplication([])
    assert_eq(app.platformName(), "windows", "native Qt backend")
    paths = AppDataPaths(out / "data")
    runtime = create_standard_runtime(paths=paths, standards=(STANDARD,))
    batch = create_batch_evaluation_service(paths=paths, runtime=runtime)
    settings, _ = create_settings_runtime(paths=paths)
    window = MainWindow(settings, runtime=runtime, batch=batch)
    window.resize(1200, 900)
    window.show()
    QTest.qWaitForWindowExposed(window)
    window.open_analysis(standard_code=STANDARD)
    page = window.motor_analysis_page
    QTest.qWait(50)
    assert page.isVisible()

    for case in cases:
        facts = case["facts"]
        page.category.setCurrentIndex(page.category.findData(facts["category_id"]))
        for field, value in facts.items():
            if field == "category_id":
                continue
            widget = page.field_inputs[field]
            if isinstance(widget, QComboBox):
                widget.setCurrentIndex(widget.findData(value))
                assert_eq(widget.currentData(), value, field)
            else:
                assert isinstance(widget, QLineEdit), field
                widget.setFocus()
                widget.selectAll()
                QTest.keyClicks(widget, value)
                assert_eq(widget.text(), value, field)
        QTest.mouseClick(page.evaluate_button, Qt.MouseButton.LeftButton)
        app.processEvents()
        result = page._last_result
        check_result(case, result.evaluation_status, result.ui_conclusion, result.thresholds,
                     result.references.get("grade_lookups", {}), result.references.get("standard_issues", {}),
                     result.reason_codes)
        assert case["label"] in page.conclusion.text()
        assert_eq(page.last_record_status, "SAVED", case["id"])
        case["single_record_id"] = page.last_saved_record_id
        if case["id"] == "8-bilinear-82.125":
            page.scroll.ensureWidgetVisible(page.conclusion)
            screenshot(window, out / "qt-single.png")
            QTest.mouseClick(page.view_record_button, Qt.MouseButton.LeftButton)
            app.processEvents()
            screenshot(window, out / "qt-single-history.png")
            window.open_analysis(standard_code=STANDARD)

    single_before = snapshots(paths.records_db, "record")
    assert_eq(len(single_before), len(cases), "one record per terminal analysis")
    input_path, output_path = out / "V6.10-input.xlsx", out / "V6.10-result.xlsx"
    batch.template_resource.download_to(input_path)
    template_version = batch.template_resource.identity["template_version"]
    assert_eq(template_version, "V6.10", "download template")
    with closing(load_workbook(input_path)) as workbook:
        sheet = workbook["电动机"]
        for row, case in enumerate(cases, 4):
            sheet[f"D{row}"] = 1
            for field, value in case["facts"].items():
                sheet[f"{COLS[field]}{row}"] = value
        workbook.save(input_path)
    input_hash = digest(input_path)
    window.open_batch()
    batch_page = window.batch_page
    with patch.object(QFileDialog, "getOpenFileName", return_value=(str(input_path), "")):
        QTest.mouseClick(batch_page.source_button, Qt.MouseButton.LeftButton)
    wait_for(lambda: batch_page.run_button.isEnabled() and not batch_page.busy, "preflight did not finish")
    batch_page.target_edit.setText(str(output_path))
    QTest.mouseClick(batch_page.run_button, Qt.MouseButton.LeftButton)
    wait_for(lambda: batch_page.last_result and not batch_page.busy, "batch did not finish")
    batch_result = batch_page.last_result
    assert_eq(batch_result.batch_record_error, "", "batch save")
    assert_eq(digest(input_path), input_hash, "batch input bytes")
    assert_eq(Path(batch_result.result_workbook), output_path, "batch output path")
    QTest.mouseClick(batch_page.open_record_button, Qt.MouseButton.LeftButton)
    app.processEvents()
    screenshot(window, out / "qt-batch-history.png")
    assert_eq(len(snapshots(paths.records_db, "batch_record")), 1, "one batch record")
    assert_eq(snapshots(paths.records_db, "record"), single_before, "single SQLite snapshots unchanged")
    window.close()


def readback(out, pdf, support_status):
    assert_eq(digest(pdf), "6e6878b22b125c86efb31e6e198b941b15bb25ae8e79a63993a9361c914f3053", "source PDF")
    cells = source_cells()
    cases = make_cases(cells)
    paths = AppDataPaths(out / "data")
    runtime = create_standard_runtime(paths=paths, standards=(STANDARD,))
    stored = snapshots(paths.records_db, "batch_record")
    assert_eq(len(stored), 1, "one batch record")
    batch_history = runtime.batch_records.open_batch_record(stored[0][0])
    assert_eq(batch_history.standard_code, STANDARD, "batch standard")
    assert_eq(batch_history.template_version, "V6.10", "saved batch template version")
    testing_standards = batch_history.summary.get("testing_standards", [])
    assert_eq(testing_standards, [STANDARD] if support_status == "IMPLEMENTED" else [],
              "saved testing standards")
    assert_eq(batch_history.summary["input_error_rows"], 0, "batch input errors")
    assert_eq(batch_history.summary["execution_error_rows"], 0, "batch execution errors")
    evidence = {item["row"]: item for item in batch_history.summary["motor_pmsm_row_evidence"]}
    assert_eq(len(evidence), len(cases), "batch row evidence")
    single_records = snapshots(paths.records_db, "record")
    assert_eq(len(single_records), len(cases), "one existing single record per case and no batch-generated single records")
    input_path, output_path = out / "V6.10-input.xlsx", out / "V6.10-result.xlsx"
    assert_eq(digest(input_path), stored[0][4].lower(), "saved batch input SHA-256")
    assert_eq(digest(output_path), stored[0][6].lower(), "saved batch output SHA-256")
    with closing(load_workbook(output_path, data_only=True, read_only=True)) as workbook:
        sheet = workbook["电动机"]
        for row, output in enumerate(sheet.iter_rows(min_row=4, max_row=3 + len(cases), values_only=True), 4):
            case = cases[row - 4]
            saved = evidence[row]
            label = output[16]
            check_result(case, saved["evaluation_status"], label, saved.get("thresholds", {}),
                         saved.get("grade_lookups", {}), saved.get("standard_issues", {}),
                         saved["reason_codes"])
            assert_eq(saved["grade"], case["label"][0] if case["label"] in {"1级", "2级", "3级"} else None, row)
            assert_eq(output[12], case["facts"]["rated_efficiency_pct"], f"M{row}")
            record = runtime.records.open_record(single_records[row - 4][0])
            assert_eq(record.result_snapshot["support_status"], support_status, f"{row} saved support status")
            check_result(case, record.evaluation_status, record.ui_conclusion,
                         record.result_snapshot.get("thresholds", {}),
                         record.reference_snapshot.get("grade_lookups", {}),
                         record.reference_snapshot.get("standard_issues", {}),
                         record.result_snapshot.get("reason_codes", []))
            for field, value in case["facts"].items():
                assert_eq(record.input_snapshot["raw_input"][field], value, f"{row} record {field}")
                assert_eq(saved["raw_input"][field], value, f"{row} batch {field}")
            if case.get("limits"):
                expected_display = []
                for value in case["limits"]:
                    limit = Fraction(value)
                    rounded = (Decimal(limit.numerator) / Decimal(limit.denominator)).quantize(
                        Decimal("0.01"), rounding=ROUND_HALF_UP)
                    expected_display.append(rounded)
                assert_eq([Decimal(str(value)) for value in output[13:16]], expected_display,
                          f"Excel displayed limits, row {row}")
            if case.get("issue") == ISSUE_003:
                assert "临时解释" in output[19], row
            case.update(row=row, single_record_id=record.record_id, batch_conclusion=label, batch_thresholds=output[13:16],
                        batch_note=output[19], pack_sha256=saved["pack_sha256"])
    assert_eq(len({case["pack_sha256"] for case in cases}), 1, "same runtime rule asset")
    result = {
        "qt_platform": "windows", "source_pdf_sha256": digest(pdf),
        "source_workbook_sha256": digest(SOURCE_BOOK), "historical_pdf_cells_rechecked": len(cells),
        "source_tables": sorted({table for case in cases for table, _ in case.get("cells", ())}),
        "input_sha256": digest(input_path), "output_sha256": digest(output_path),
        "template_version": batch_history.template_version,
        "support_status": support_status, "testing_standards": testing_standards,
        "batch_record_id": batch_history.batch_record_id, "conclusions": batch_history.summary["conclusion_rows"],
        "cases": cases,
    }
    (out / "results.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--pdf", type=Path, required=True)
    parser.add_argument("--readback", action="store_true", help="Recheck previously captured workbook and SQLite artifacts")
    parser.add_argument("--support-status", choices=("IMPLEMENTED", "SUPPORTED"), default="SUPPORTED")
    arguments = parser.parse_args()
    output = arguments.out.resolve()
    source_pdf = arguments.pdf.resolve()
    if not arguments.readback:
        run(output, source_pdf)
    readback(output, source_pdf, arguments.support_status)
