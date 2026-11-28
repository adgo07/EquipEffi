"""Reproduce the independent approval checks with PYTHONPATH=src."""

from fractions import Fraction
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from openpyxl import load_workbook
from PySide6.QtWidgets import QApplication, QComboBox, QLabel

from equipeffi.application.services.motor_analysis_service import MotorAnalysisRequest
from equipeffi.composition import (
    create_batch_evaluation_service,
    create_motor_analysis_service,
    create_pump_analysis_service,
    create_records_runtime,
)
from equipeffi.domain.devices.motor_hv.input_contract import HV_CATEGORY
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths
from equipeffi.presentation.qt.pages.motor_analysis import MotorAnalysisPage
from equipeffi.presentation.qt.pages.records import RecordsPage


STANDARD = "GB 30254-2024"
BASE = {
    "category_id": HV_CATEGORY.category_id,
    "rated_voltage_v": "10000",
    "rated_frequency_hz": "50",
    "cooling_method": "IC411",
    "rated_output_power_kw": "500",
    "poles": "6",
    "rated_efficiency_pct": "94.5",
}
CASES = (
    ("continuous", "连续工作制 S1", "94.5", "50", "SUCCESS", "2", "2级"),
    ("non_continuous_note", "非连续工作制 S2，短时 30 min", "94.5", "50", "SUCCESS", "2", "2级"),
    ("unknown_duty_note", "工作制未知", "94.5", "50", "SUCCESS", "2", "2级"),
    ("blank_note", "", "94.5", "50", "SUCCESS", "2", "2级"),
    ("missing_efficiency", "非连续工作制 S2，短时 30 min", "", "50", "INSUFFICIENT_DATA", None, "无法判定"),
    ("not_50_hz", "连续工作制 S1", "94.5", "60", "OUT_OF_STANDARD_SCOPE", None, "不在范围"),
)
INPUTS = set(BASE) - {"category_id"} | {"user_note"}
HERE = Path(__file__).resolve().parent
BASELINE = "2a17aaf38bde2fe499cc76487edeadb0571b1d63"
COMPARISON_FILES = (
    "src/equipeffi/domain/devices/motor_hv/calculator.py",
    "src/equipeffi/infrastructure/standards/motor_hv_repository.py",
    "src/equipeffi/resources/standards/gb30254_2024_candidate.json",
    "specs/equipment_efficiency/standards/gb30254_2024_candidate.json",
    "specs/equipment_efficiency/numeric/equipeffi_motor_hv_numeric_profile_v1.json",
    "specs/equipment_efficiency/numeric/equipeffi_motor_hv_conformance_v1.json",
    "docs/standards/gb30254_2024/STANDARD_MAPPING.md",
    "docs/standards/gb30254_2024/data/GB30254_2024_标准表值.xlsx",
)


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def evaluate_goldens(service):
    evidence = json.loads((HERE.parent / "stage_d_20261128" / "golden.json").read_text(encoding="utf-8"))
    results = []
    for case in evidence["cases"]:
        if case["case_id"] == "C22-S2":
            continue
        result = service.evaluate(MotorAnalysisRequest(case["input"], standard_code=STANDARD))
        observed = {
            "table": result.references.get("table_number"),
            "status": result.evaluation_status,
            "grade": result.grade,
            "thresholds": [
                str(Fraction(int(threshold["exact"]["numerator"]), int(threshold["exact"]["denominator"])))
                for threshold in result.thresholds.values()
            ],
        }
        assert observed == case["expected"], (case["case_id"], observed, case["expected"])
        results.append({"case_id": case["case_id"], "source": case["source"], "observed": observed})
    return results


def compare_core_and_previous_scope_case(service):
    hashes = {}
    for path in COMPARISON_FILES:
        former = subprocess.check_output(["git", "show", f"{BASELINE}:{path}"])
        current = Path(path).read_bytes()
        assert current == former or (
            not path.endswith(".xlsx")
            and current.replace(b"\r\n", b"\n") == former.replace(b"\r\n", b"\n")
        ), path
        hashes[path] = sha256(former).hexdigest()

    old_evidence = json.loads((HERE.parent / "stage_d_20261128" / "golden.json").read_text(encoding="utf-8"))
    former = next(case for case in old_evidence["cases"] if case["case_id"] == "C22-S2")
    result = service.evaluate(MotorAnalysisRequest(former["input"], standard_code=STANDARD))
    assert (result.references["table_number"], result.evaluation_status, result.grade) == (1, "SUCCESS", "1")
    assert result.raw_values["user_note"] == former["input"]["user_note"]
    return {"baseline": BASELINE, "unchanged_git_blob_sha256": hashes, "C22_S2": {
        "standard_scope": "非连续工作制设备不在第1章适用范围",
        "old_check": former["expected"], "current_software_check": (1, "SUCCESS", "1"),
        "input": former["input"],
    }}


def qt_and_history(root):
    paths = AppDataPaths(root / "single")
    service = create_motor_analysis_service(paths=paths)
    page = MotorAnalysisPage(service)
    page.select_standard(STANDARD)
    page.resize(1100, 900)
    page.show()
    QApplication.processEvents()
    hint = page.scope_hint.text()
    assert page.scope_hint.isVisible() and "连续工作制" in hint, hint
    assert "非连续工作制" in hint or "仅适用于" in hint, hint
    assert set(page.field_inputs) == INPUTS, page.field_inputs
    assert any("额定效率" in label.text() for label in page.findChildren(QLabel))
    assert not any("实测效率" in label.text() for label in page.findChildren(QLabel))
    assert "待验收" not in page.standard_title.text(), page.standard_title.text()
    _, records = create_records_runtime(paths=paths)
    rows = []
    for name, note, efficiency, frequency, status, grade, conclusion in CASES:
        values = BASE | {"user_note": note, "rated_efficiency_pct": efficiency, "rated_frequency_hz": frequency}
        direct = service.evaluate(MotorAnalysisRequest(values, standard_code=STANDARD))
        assert (direct.evaluation_status, direct.grade, direct.ui_conclusion) == (status, grade, conclusion), direct
        for field, widget in page.field_inputs.items():
            value = values[field]
            if isinstance(widget, QComboBox):
                widget.setCurrentIndex(widget.findData(value))
            else:
                widget.setText(value)
        page.evaluate_button.click()
        result = page._last_result
        assert result is not None, page.conclusion.text()
        assert (result.evaluation_status, result.grade, page.conclusion.text()) == (status, grade, conclusion)
        assert result.thresholds == direct.thresholds
        assert page.last_record_status == "SAVED", page.last_record_status
        stored = records.load_record(page.last_saved_record_id)
        assert (stored.standard_code, stored.result_snapshot["grade"]) == (STANDARD, grade)
        assert stored.input_snapshot.get("user_note", "") == note
        assert not ({"duty_cycle", "work_duty", "measured_efficiency_pct"} & stored.input_snapshot.keys())
        if grade:
            references = stored.reference_snapshot
            assert references["table_number"] == 6
            assert tuple(result.thresholds_display.values()) == ("95.2", "94.5", "93.8")
            assert references["source_cells"] and references["source_identity"]
            for source in references["source_identity"].values():
                assert digest(Path(source["path"])) == source["sha256"]
        elif name == "missing_efficiency":
            assert result.missing_fields == ("rated_efficiency_pct",) and "额定效率" in page.explanation.text()
        rows.append({
            "case": name, "status": status, "grade": grade, "conclusion": conclusion,
            "note": stored.input_snapshot.get("user_note", ""), "record_id": stored.record_id,
            "reference": {
                key: stored.reference_snapshot.get(key)
                for key in ("table_number", "source_cells", "source_identity", "canonical_package_hash")
            },
        })
    assert len(records.list_records()) == len(CASES)
    records_page = RecordsPage(create_pump_analysis_service(paths=paths))
    history_text = records_page.show_record(rows[0]["record_id"])
    assert STANDARD in history_text and "94.5" in history_text and "IC411" in history_text
    assert records.load_record(rows[0]["record_id"]).result_snapshot["grade"] == "2"
    records_page.close()
    page.close()
    return {
        "hint": hint, "fields": sorted(INPUTS), "standard_title": page.standard_title.text(),
        "cases": rows, "first_history_contains_standard_cooling_and_efficiency": True,
    }


def workbook_and_history(root):
    paths = AppDataPaths(root / "batch")
    batch = create_batch_evaluation_service(paths=paths)
    template = batch.template_resource.template_path
    input_path = root / "scope-input.xlsx"
    batch.template_resource.download_to(input_path)
    book = load_workbook(input_path)
    sheet = book["电动机"]
    downloaded = digest(input_path)
    headers = [cell.value for cell in sheet[3]]
    assert sheet.max_column == 20 and sheet.tables["TblMotor"].ref == "A3:T103"
    assert "额定效率" in headers[12] and headers[18] == "备注"
    assert not any("工作制" in header or "实测效率" in header for header in headers)

    workbook_hints = []
    for name in ("电动机", "注意事项", "模板说明"):
        for row in book[name].iter_rows():
            for cell in row:
                if isinstance(cell.value, str):
                    lines = cell.value.splitlines()
                    for line in lines:
                        hv_prompt = "30254" in line or (name == "电动机" and "高压电机" in line)
                        if hv_prompt and "连续工作制" in line and "额定效率" in line:
                            workbook_hints.append({"sheet": name, "cell": cell.coordinate, "text": line})
                        if "30254" in line:
                            assert "待验收" not in line, (name, cell.coordinate, line)
    for rule in sheet.data_validations.dataValidation:
        if rule.prompt and "连续工作制" in rule.prompt:
            workbook_hints.append({"range": str(rule.sqref), "text": rule.prompt})
    assert any(hint.get("sheet") == "电动机" for hint in workbook_hints), "高压电机表缺少就近提示"
    assert not any("待验收" in hint["text"] for hint in workbook_hints), workbook_hints

    for row, (_, note, efficiency, frequency, *_rest) in enumerate(CASES, 4):
        values = dict(D=1, F=HV_CATEGORY.label, G=10000, H=int(frequency), I="IC411",
                      J=500, K=6, M=efficiency or None, S=note or None)
        for col, value in values.items():
            sheet[f"{col}{row}"] = value
    book.save(input_path)
    book.close()
    original = digest(input_path)
    outcome = batch.evaluate_workbook(input_path)
    assert input_path.resolve() != Path(outcome.result_workbook).resolve() and digest(input_path) == original
    stored = batch.batch_repository.load_batch_record(outcome.batch_record_id)
    assert (stored.standard_code, stored.device_type) == (STANDARD, "motor_hv")
    assert len(batch.batch_repository.list_batch_records()) == 1
    assert create_records_runtime(paths=paths)[1].list_records() == []
    refs = next(item for item in stored.summary["sheets"] if item["sheet_name"] == "电动机")["evaluation_provenance"]
    assert any(ref["numeric_profile_id"] == "EQUIPEFFI_MOTOR_HV_EXACT_LINEAR_V1" for ref in refs)
    with input_path.open("rb") as input_stream:
        reloaded_input = load_workbook(input_stream)
        output = load_workbook(outcome.result_workbook)
        assert reloaded_input.sheetnames == output.sheetnames
        assert reloaded_input["离心泵"]["F4"].value == output["离心泵"]["F4"].value
        rows = []
        for row, (name, note, efficiency, _, status, grade, conclusion) in enumerate(CASES, 4):
            result_sheet = output["电动机"]
            values = {col: result_sheet[f"{col}{row}"].value for col in "MNOPQST"}
            assert values["Q"] == conclusion, (name, values)
            assert values["S"] == (note or None) and values["M"] == (efficiency or None), (name, values)
            assert tuple(values[col] for col in "NOP") == ((95.2, 94.5, 93.8) if grade else (None,) * 3), (name, values)
            rows.append({"case": name, "row": row, "status": status, "cells": values})
        reloaded_input.close()
        output.close()
    return {
        "template_file": template.name, "template_sha256": digest(template),
        "download_sha256": downloaded,
        "headers": headers, "hints": workbook_hints, "input_sha256": original,
        "output_sha256": digest(outcome.result_workbook), "batch_record_id": stored.batch_record_id,
        "batch_records": 1, "single_records": 0, "cases": rows, "provenance": refs,
    }


def main():
    qt_app = QApplication([])
    with TemporaryDirectory() as directory:
        root = Path(directory)
        service = create_motor_analysis_service(with_persistence=False)
        evidence = {
            "checkout_head": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
            "application_and_adapter_sha256": {
                path: digest(path) for path in (
                    "src/equipeffi/application/services/motor_product_service.py",
                    "src/equipeffi/domain/devices/motor_hv/input_contract.py",
                    "src/equipeffi/infrastructure/excel/template_resource.py",
                    "src/equipeffi/presentation/qt/pages/motor_analysis.py",
                )
            },
            "ui_runtime": qt_app.platformName(),
            "comparison": compare_core_and_previous_scope_case(service),
            "goldens": evaluate_goldens(service),
            "qt": qt_and_history(root),
            "excel": workbook_and_history(root),
        }
    print(json.dumps(evidence, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
