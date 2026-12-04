"""从原页转录的独立预期及 Windows Qt / V6.10 回放。"""
from collections import Counter
from contextlib import ExitStack, closing
from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
import json
import logging
import sqlite3
from time import monotonic
from unittest.mock import patch

from openpyxl import load_workbook
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QFileDialog, QMessageBox

from equipeffi.application.services.boiler_analysis_service import BoilerAnalysisRequest
from equipeffi.application.services.compressor_analysis_service import CompressorAnalysisRequest
from equipeffi.composition import create_batch_evaluation_service, create_settings_runtime, create_standard_runtime
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths
from equipeffi.infrastructure.standards.compressor_repository import load_compressor_pack
from equipeffi.presentation.qt.shell import MainWindow


ROOT = Path(__file__).resolve().parents[4]
COMPRESSOR = "GB 19153-2019"
BOILER = "GB 24500-2020"


@dataclass(frozen=True)
class Case:
    source: str
    values: dict
    expected: str
    limits: tuple = ()
    status: str = "SUCCESS"
    minimum_met: bool | None = None
    reason: str | None = None


def boundary_cases(source, facts, limits, *, descending, metric, step, electric=False):
    for limit in limits:
        for delta in (-step, Decimal(0), step):
            value = Decimal(limit) + delta
            if descending:
                grade = next((n for n, limit in enumerate(limits, 1) if value >= Decimal(limit)), None)
            else:
                grade = next((n for n, limit in enumerate(limits, 1) if value <= Decimal(limit)), None)
            expected = f"{grade}级" if grade else "未达3级"
            minimum_met = value >= Decimal(limits[-1]) if descending else None
            if electric:
                expected = "达到限定值" if minimum_met else "未达到限定值"
            yield Case(source, facts | {metric: str(value)}, expected, () if electric else limits,
                       minimum_met=minimum_met)


def compressor_facts(number, power, pressure, cooling=None):
    categories = ("oil_injected_rotary", "variable_speed_oil_injected_rotary", "reciprocating",
                  "oil_free_reciprocating", "portable_lubricated", "portable_oil_free")
    key = "rated_motor_output_power_kw" if number <= 4 else "rated_input_power_kw"
    facts = {"category_id": categories[number - 1], key: power, "rated_discharge_pressure_mpa": pressure}
    if cooling:
        facts["cooling_method"] = cooling
    return facts


def compressor_cases():
    # Read from original PDF physical pages, before reading the application pack.
    points = (
        (5, 1, "1.5", "0.3", "AIR", ("5.8", "6.5", "7.4")),
        (5, 1, "18.5", "0.7", "LIQUID", ("6.2", "6.8", "7.6")),
        (5, 1, "3.5", "0.75", "AIR", ("7.8", "8.5", "9.6")),
        (8, 2, "2.2", "0.3", "AIR", ("6.1", "6.8", "7.8")),
        (8, 2, "18.5", "0.7", "LIQUID", ("6.6", "7.2", "8.1")),
        (10, 3, "2.2", "0.25", "AIR", ("5.9", "6.4", "6.9")),
        (12, 4, "0.55", "0.4", "AIR", ("10.0", "10.7", "11.9")),
        (13, 4, "18.5", "0.7", "LIQUID", ("6.7", "7.1", "7.4")),
        (13, 4, "22", "0.7", "AIR", ("7.3", "7.8", "8.8")),
        (14, 5, "0.25", "0.2", None, ("5.2", "5.5", "6.1")),
        (14, 5, "1.5", "0.4", None, ("7.6", "8.1", "9.0")),
        (14, 5, "1.8", "0.4", None, ("7.6", "8.1", "9.1")),
        (15, 6, "0.25", "0.2", None, ("5.5", "6.1", "6.8")),
        (15, 6, "3", "1", None, ("13.0", "14.4", "16.0")),
    )
    key = "specific_power_kw_per_m3_min"
    for page, number, power, pressure, cooling, limits in points:
        yield from boundary_cases(f"PDF{page} 表{number}", compressor_facts(number, power, pressure, cooling),
                                  limits, descending=False, metric=key, step=Decimal("0.0001"))
    exclusions = (
        (1, "1.5", "0.3", "LIQUID", "SOURCE_DASH", "PDF5 表1"),
        (2, "2.2", "0.3", "LIQUID", "SOURCE_DASH", "PDF8 表2"),
        (3, "3", "0.25", "AIR", "SOURCE_DASH", "PDF10 表3"),
        (3, "2.2", "0.25", "LIQUID", "COOLING_UNRESOLVED", "PDF10 表3"),
        (4, "1.5", "1.25", "AIR", "SOURCE_DASH", "PDF12 表4"),
        (4, "18.5", "0.5", "AIR", "SOURCE_DASH", "PDF13 表4"),
        (4, "2.2", "0.7", "LIQUID", "COOLING_UNRESOLVED", "PDF12 表4"),
        (1, "1.5", "0.25", "AIR", "NO_LOOKUP_BRANCH", "PDF3 §1 / PDF5 表1"),
        (2, "2.2", "1.4", "AIR", "NO_LOOKUP_BRANCH", "PDF3 §1 / PDF10 表2"),
        (1, "1.4999", "0.3", "AIR", "POWER_OUT_OF_SCOPE", "PDF3 §1"),
        (4, "0.55", "0.3999", "AIR", "PRESSURE_OUT_OF_SCOPE", "PDF3 §1"),
        (5, "0.2499", "0.2", None, "POWER_OUT_OF_SCOPE", "PDF14 表5"),
        (6, "3", "1.0001", None, "PRESSURE_OUT_OF_SCOPE", "PDF15 表6"),
    )
    for number, power, pressure, cooling, reason, source in exclusions:
        out = reason.endswith("OUT_OF_SCOPE")
        yield Case(source, compressor_facts(number, power, pressure, cooling) | {key: "6"},
                   "不在范围" if out else "无法判定",
                   status="OUT_OF_STANDARD_SCOPE" if out else "INSUFFICIENT_DATA", reason=reason)
    yield Case("PDF3 §1", {"category_id": "OTHER_CATEGORY"}, "不在范围",
               status="OUT_OF_STANDARD_SCOPE", reason="OTHER_CATEGORY")
    yield Case("Owner D02", {"category_id": "UNCERTAIN_CATEGORY"}, "无法判定",
               status="INSUFFICIENT_DATA", reason="CATEGORY_UNCERTAIN")


def boiler_cases():
    # PDF4 表1 two capacity columns; PDF5 表2 and 表3; PDF6 表4 and §5.2.
    coals = (
        ("烟煤Ⅰ类", "14400", "20.0001", None, None, (89, 85, 82)),
        ("烟煤Ⅱ类", "21000", "20.0001", (85, 82, 80), (86, 83, 81), (90, 89, 86)),
        ("烟煤Ⅲ类", "21000.0001", "20.0001", (87, 84, 82), (89, 86, 84), (91, 90, 88)),
        ("贫煤", "17700", "20", (85, 82, 80), (86, 83, 81), (90, 88, 86)),
        ("无烟煤Ⅱ类", "21000", "6.4999", (85, 82, 80), (86, 83, 81), (89, 88, 86)),
        ("无烟煤Ⅲ类", "21000", "6.5", (85, 82, 80), (86, 83, 81), (90, 88, 86)),
        ("褐煤", "11500", "37.0001", (85, 82, 80), (87, 84, 82), (91, 89, 86)),
    )
    chamber = (("gas", (96, 94, 92)), ("gas_condensing_lower", (103, 101, 98)),
               ("gas_condensing_higher", (93, 91, 88)), ("oil", (95, 93, 90)),
               ("chamber_coal", (92, 90, 88)))
    for form, baseline, cut in (("steam", "0.1", "20"), ("hot_water", "4", "14")):
        base = {"rated_pressure_mpa": baseline}
        if form == "hot_water":
            base["rated_capacity"] = "0.1"
        for fuel, qnet, vdaf, small, large, fluid in coals:
            facts = base | dict(fuel=fuel, qnet_kj_kg=qnet, vdaf_pct=vdaf)
            for limits, capacity in ((small, cut), (large, str(Decimal(cut) + Decimal("0.0001")))):
                if limits:
                    yield from boiler_boundaries("PDF4 表1", facts | dict(category_id=f"{form}_layer_coal",
                                                 rated_capacity=capacity), limits)
            yield from boiler_boundaries("PDF5 表2", facts | dict(category_id=f"{form}_fluid_coal"), fluid)
        cut = "10" if form == "steam" else "7"
        biomass = base | dict(category_id=f"{form}_biomass", qnet_kj_kg="8374")
        for limit, capacity in (((88, 84, 80), cut), ((91, 88, 86), str(Decimal(cut) + Decimal("0.0001")))):
            yield from boiler_boundaries("PDF5 表3", biomass | dict(rated_capacity=capacity), limit)
        design = biomass | dict(rated_capacity=cut, qnet_kj_kg="8373.9999")
        yield from boiler_boundaries("PDF6 表3后段 / Owner 001", design | dict(design_limit_pct="75"), (88, 84, 75))
        yield Case("PDF6 表3后段 / Owner 001", design | dict(design_limit_pct="90", efficiency_pct="88"),
                   "1级", (88, 84, 90), minimum_met=False)
        for heat, limits in chamber:
            yield from boiler_boundaries("PDF6 表4", base | dict(category_id=f"{form}_{heat}"), limits)
        yield from boiler_boundaries("PDF6 §5.2", base | dict(category_id=f"{form}_electric"), (97,), electric=True)
        yield Case("混烧既有软件口径", base | dict(category_id=f"{form}_mixed"), "无法判定",
                   status="INSUFFICIENT_DATA", reason="MIXED_FUEL")
    layer = dict(category_id="steam_layer_coal", rated_capacity="20", rated_pressure_mpa="0.1",
                 efficiency_pct="88", fuel="烟煤Ⅱ类", qnet_kj_kg="21000.0001", vdaf_pct="25")
    yield Case("PDF4 表1 煤种标签与煤质冲突", layer, "无法判定",
               status="INSUFFICIENT_DATA", reason="COAL_MISMATCH")
    yield Case("PDF4 表1 缺烟煤Ⅰ档", layer | dict(fuel="烟煤Ⅰ类", qnet_kj_kg="14400"), "无法判定",
               status="INSUFFICIENT_DATA", reason="COAL_MISMATCH")
    for facts in (
        dict(category_id="steam_gas", rated_pressure_mpa="0.0999", efficiency_pct="96"),
        dict(category_id="steam_gas", rated_pressure_mpa="3.8", efficiency_pct="96"),
        dict(category_id="hot_water_gas", rated_pressure_mpa="0.1", rated_capacity="0.0999", efficiency_pct="96"),
        dict(category_id="hot_water_gas", rated_pressure_mpa="0.0999", rated_capacity="0.1", efficiency_pct="96"),
    ):
        yield Case("PDF3 §1", facts, "不在范围", status="OUT_OF_STANDARD_SCOPE", reason="RANGE_EXCLUDED")
    yield Case("PDF3 §1", {"category_id": "OTHER_CATEGORY"}, "不在范围",
               status="OUT_OF_STANDARD_SCOPE", reason="OTHER_CATEGORY")
    yield Case("类别未知", {"category_id": "UNCERTAIN_CATEGORY"}, "无法判定",
               status="INSUFFICIENT_DATA", reason="CATEGORY_UNCERTAIN")


def boiler_boundaries(source, facts, limits, *, electric=False):
    return boundary_cases(source, facts, limits, descending=True, step=Decimal("0.0001"),
                          metric="efficiency_pct", electric=electric)


def assert_values(case, result):
    actual = result.evaluation_status, result.ui_conclusion
    assert actual == (case.status, case.expected), (case, actual)
    if case.reason:
        assert tuple(result.reason_codes) == (case.reason,), (case, result.reason_codes)
    if case.limits:
        limits = tuple(Decimal(item["value"]) for item in result.thresholds.values())
        assert limits == tuple(map(Decimal, case.limits)), (case, limits)
    if case.minimum_met is not None:
        assert result.minimum_limit["met"] is case.minimum_met, (case, result.minimum_limit)
        if not case.limits:
            assert result.minimum_limit["value"] == "97" and not result.thresholds, result


def compressor_workbook_source():
    pack, digest = load_compressor_pack()
    source = ROOT / "docs/standards/gb19153_2019/data/GB19153_2019_标准表值.xlsx"
    names = {"风冷": "AIR", "液冷": "LIQUID", "表内非括号值": "AIR", "表内未分冷却": "NOT_APPLICABLE"}
    counts = []
    with closing(load_workbook(source, read_only=True, data_only=True)) as book:
        for table in pack["tables"]:
            name = f"表{table['table_number']}"
            data = [row for row in book[name].iter_rows(min_row=6, values_only=True) if row[0] is not None]
            assert len(data) == len(table["rows"])
            count = Counter()
            for i, (source_row, result) in enumerate(zip(data, table["rows"]), 6):
                power, _, grade, pressure, cooling, _, value, _, page, printed, origin_row, origin_col, _, _ = source_row
                assert result["source_cell"] == f"{name}!G{i}"
                assert (Decimal(result["power_kw"]), result["grade"], Decimal(result["pressure_mpa"]), result["cooling"]) == (
                    Decimal(str(power)), grade, Decimal(str(pressure)), names[cooling]), (name, i)
                assert (result["source_pdf_page"], result["source_printed_page"],
                        result["source_table_row"], result["source_table_column"]) == (page, printed, origin_row, origin_col)
                if value == "—":
                    assert result["value"] is None
                    count["dash"] += 1
                else:
                    assert Decimal(result["value"]) == Decimal(str(value))
                    count["value"] += 1
            counts.append({"table": name, **count})
    return {"source_hash": sha256(source.read_bytes()).hexdigest(), "pack_hash": digest, "tables": counts}


def fill(widget, value):
    if isinstance(widget, QComboBox):
        choice = widget.findData(value)
        assert choice >= 0, (widget.objectName(), value)
        widget.setCurrentIndex(choice)
    else:
        widget.setText(value)


def wait_for(app, condition, label, timeout=90):
    limit = monotonic() + timeout
    while not condition() and monotonic() < limit:
        QTest.qWait(25)
    assert condition(), label
    app.processEvents()


def db_counts(paths):
    with closing(sqlite3.connect(paths.records_db)) as database:
        return [database.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
                for name in ("record", "batch_record")]


def qt_acceptance(app, code, cases, output, fresh_root):
    is_boiler = code == BOILER
    name = "boiler" if is_boiler else "compressor"
    sheet = "工业锅炉" if is_boiler else "空压机"
    source = output / f"{name}-input.xlsx"
    result = output / f"{name}-result.xlsx"
    paths = AppDataPaths(fresh_root / name)
    runtime = create_standard_runtime(paths=paths, standards=(code,))
    settings, _ = create_settings_runtime(paths=paths)
    batch = create_batch_evaluation_service(paths=paths, runtime=runtime)
    window = MainWindow(settings, batch=batch, runtime=runtime)
    service = runtime.boiler if is_boiler else runtime.compressor
    request = BoilerAnalysisRequest if is_boiler else CompressorAnalysisRequest
    page = window.boiler_analysis_page if is_boiler else window.compressor_analysis_page
    category_labels = {c.category_id: c.label for c in service.input_contract.categories}
    saved = []
    source_rows = []

    for case in cases:
        assert_values(case, service.evaluate(request(case.values)))

    # Select one Qt representative per group, keeping equalities, exclusions, and both low biomass results.
    picked = {}
    metric = "efficiency_pct" if is_boiler else "specific_power_kw_per_m3_min"
    for case in cases:
        equal = case.values.get(metric)
        if case.limits and not any(Decimal(equal) == Decimal(value) for value in case.limits):
            continue
        key = (case.values["category_id"], case.expected, case.status, case.reason, case.minimum_met)
        picked.setdefault(key, case)

    try:
        window.show()
        app.processEvents()
        window.open_analysis(standard_code=code)
        app.processEvents()
        for i, case in enumerate(picked.values(), 1):
            page.category.setCurrentIndex(0)
            fill(page.category, case.values["category_id"])
            for key, value in case.values.items():
                if key != "category_id":
                    fill(page.field_inputs[key], value)
            page.field_inputs["device_name"].setText(f"{sheet}独立验收{i:03}")
            page.field_inputs["location"].setText("验收试验区")
            QTest.mouseClick(page.evaluate_button, Qt.MouseButton.LeftButton)
            app.processEvents()
            assert page.conclusion.text() == case.expected, (case, page.conclusion.text())
            assert page.last_saved_record_id, case
            record = runtime.records.open_record(page.last_saved_record_id)
            assert (record.standard_code, record.evaluation_status, record.ui_conclusion) == (code, case.status, case.expected)
            assert record.input_snapshot["location"] == "验收试验区"
            assert record.reference_snapshot["numeric_profile_id"], record
            assert record.reference_snapshot["canonical_package_hash"], record
            saved.append({"source": case.source, "values": case.values, "conclusion": record.ui_conclusion,
                          "status": record.evaluation_status, "thresholds": record.result_snapshot["thresholds"],
                          "minimum_limit": record.result_snapshot.get("minimum_limit"),
                          "standard_sources": record.reference_snapshot.get("source_cells", []),
                          "record_id": record.record_id})
            if i == 1:
                assert window.grab().save(str(output / f"{name}-single.png"))
                QTest.mouseClick(page.view_record_button, Qt.MouseButton.LeftButton)
                app.processEvents()
                assert window.pages.currentWidget() is window.records_page
                assert case.expected in window.records_page.show_record(record.record_id)
                assert window.grab().save(str(output / f"{name}-history.png"))
                window.open_analysis(standard_code=code)

        if is_boiler:
            fill(page.category, "ORGANIC_HEAT_CARRIER")
            assert not page.evaluate_button.isEnabled()
            assert "尚未开放" in page.record_notice.text()
        assert db_counts(paths) == [len(picked), 0]

        window.open_batch()
        app.processEvents()
        batch_page = window.batch_page
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(source), "Excel")):
            QTest.mouseClick(batch_page.template_button, Qt.MouseButton.LeftButton)
        assert source.exists(), batch_page.template_status.text()
        layout = batch.template_identity["download_layout_revision"]
        with closing(load_workbook(source)) as workbook:
            names = workbook.sheetnames
            for index, case in enumerate(cases, 4):
                sheet_values, result_cells = workbook_values(is_boiler, case, category_labels)
                for column, value in sheet_values.items():
                    workbook[sheet][f"{column}{index}"] = value
                source_rows.append((index, case, result_cells))
            workbook.save(source)
        input_hash = sha256(source.read_bytes()).hexdigest()
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(source), "Excel")):
            QTest.mouseClick(batch_page.source_button, Qt.MouseButton.LeftButton)
        wait_for(app, lambda: batch_page._thread is None, "workbook preview")
        assert batch_page.last_check is not None, batch_page.check_label.text()
        assert f"{len(cases)} 行" in batch_page.check_label.text(), batch_page.check_label.text()
        batch_page.target_edit.setText(str(result))
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            QTest.mouseClick(batch_page.run_button, Qt.MouseButton.LeftButton)
            wait_for(app, lambda: batch_page._thread is None, "batch run")
        outcome = batch_page.last_result
        assert outcome is not None, (batch_page.summary_label.text(), batch_page.check_label.text())
        assert outcome.batch_record_saved
        assert db_counts(paths) == [len(picked), 1]
        assert sha256(source.read_bytes()).hexdigest() == input_hash
        assert (outcome.summary.input_error_rows, outcome.summary.execution_error_rows) == (0, 0)
        assert len(cases) == len(outcome.outcomes), (len(cases), len(outcome.outcomes))
        batch_history = runtime.batch_records.open_batch_record(outcome.batch_record_id)
        assert batch_history.standard_code == code, batch_history
        QTest.mouseClick(batch_page.open_record_button, Qt.MouseButton.LeftButton)
        app.processEvents()
        assert window.pages.currentWidget() is window.records_page
        assert window.grab().save(str(output / f"{name}-batch-history.png"))
        rows = check_written_workbook(result, names, sheet, source_rows, outcome)
        rerun = batch.evaluate_workbook(result, destination=fresh_root / f"{name}-reimport.xlsx", persist=False)
        reread = check_written_workbook(Path(rerun.result_workbook), names, sheet, source_rows, rerun)
        assert rows == reread
        assert db_counts(paths) == [len(picked), 1]
        return {"platform": app.platformName(), "layout": layout, "input_hash": input_hash,
                "output_hash": sha256(result.read_bytes()).hexdigest(), "batch_record_id": batch_history.batch_record_id,
                "qt_record_count": len(saved), "qt_records": saved, "workbook_rows": rows,
                "conclusion_quantities": outcome.summary.conclusion_quantities,
                "boiler_minimum_limit": getattr(outcome.summary, "boiler_minimum_limit", None),
                "batch_records": 1, "reimport_identical": True}
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


def workbook_values(is_boiler, case, category_labels):
    values = dict(case.values)
    category = values.pop("category_id")
    columns = (dict(fuel="G", rated_capacity="H", rated_pressure_mpa="I", qnet_kj_kg="J", vdaf_pct="K",
                    efficiency_pct="L", design_limit_pct="O")
               if is_boiler else dict(rated_motor_output_power_kw="G", rated_input_power_kw="G",
                    rated_discharge_pressure_mpa="I", cooling_method="J", specific_power_kw_per_m3_min="K"))
    if "cooling_method" in values:
        values["cooling_method"] = {"AIR": "风冷", "LIQUID": "液冷"}[values["cooling_method"]]
    cells = {"B": "判级验收", "D": 1, "E": "验收试验区", "F": category_labels[category]}
    cells.update({columns[key]: value for key, value in values.items()})
    return cells, "MNOP" if is_boiler else "LMNO"


def check_written_workbook(result, names, sheet, source_rows, outcome):
    rows = []
    by_number = {item["outcome"].row_number: item["outcome"] for item in outcome.outcomes}
    with closing(load_workbook(result, read_only=True, data_only=True)) as workbook:
        assert workbook.sheetnames == names
        all_rows = list(workbook[sheet].iter_rows(min_row=4, max_row=3 + len(source_rows), values_only=True))
        for (index, case, columns), data in zip(source_rows, all_rows):
            threshold_1, threshold_2, threshold_3, conclusion = (data[ord(c) - ord("A")] for c in columns)
            assert conclusion == case.expected, (index, case, conclusion)
            result = by_number[index]
            assert result.evaluation_status == case.status, (index, case, result)
            if case.limits:
                actual = tuple(Decimal(str(v)) for v in (threshold_1, threshold_2, threshold_3))
                assert actual == tuple(map(Decimal, case.limits)), (index, case, actual)
            rows.append({"row": index, "source": case.source, "values": case.values, "conclusion": conclusion,
                         "status": result.evaluation_status, "minimum_met": case.minimum_met,
                         "limits": [threshold_1, threshold_2, threshold_3]})
    assert len(rows) == len(source_rows), (len(rows), len(source_rows))
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--only", choices=("boiler", "compressor"))
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    app = QApplication([])
    checks = (("compressor", COMPRESSOR, compressor_cases), ("boiler", BOILER, boiler_cases))
    with ExitStack() as stack:
        temporary = stack.enter_context(TemporaryDirectory())
        stack.callback(logging.shutdown)
        for name, code, cases in checks:
            if args.only and args.only != name:
                continue
            outcome = qt_acceptance(app, code, list(cases()), output, Path(temporary))
            if name == "compressor":
                outcome["all_source_cells"] = compressor_workbook_source()
            (output / f"{name}-verified.json").write_text(json.dumps(outcome, indent=2, ensure_ascii=False) + "\n",
                                                        encoding="utf-8")
            print(name, "PASS", outcome["platform"], outcome["qt_record_count"], len(outcome["workbook_rows"]), flush=True)


if __name__ == "__main__":
    main()
