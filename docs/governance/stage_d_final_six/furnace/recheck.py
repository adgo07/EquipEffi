"""Run from the repo root with PYTHONPATH=src. Writes the independent audit to stdout."""

from collections import Counter
from contextlib import closing
from datetime import date
from decimal import localcontext
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from openpyxl import load_workbook

from equipeffi.application.services.extended_analysis import ExtendedRequest
from equipeffi.composition import (
    create_batch_evaluation_service,
    create_records_runtime,
    create_settings_runtime,
    create_standard_runtime,
)
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths
from equipeffi.infrastructure.runtime_logging import close_logging


STANDARD = "GB/T 36561-2018"
DAY = date(2026, 11, 30)
PROFILE = "EQUIPEFFI_FURNACE_EXACT_RATIONAL_V1"
SHEET = "热处理设备"
SOURCE = Path("docs/governance/standard_archive_20261024/gbt36561_2018/work_records")
GRADE = {"一等": "GRADED", "二等": "GRADED", "三等": "GRADED"}
SUCCESS = "SUCCESS"
MISSING = ("INSUFFICIENT_DATA", "资料不足", "INSUFFICIENT_DATA")
UNDETERMINED = ("INSUFFICIENT_DATA", "无法判定", "UNDETERMINED")
NOT_APPLICABLE = ("OUT_OF_STANDARD_SCOPE", "不适用", "NOT_APPLICABLE")
OUT_OF_SCOPE = ("OUT_OF_STANDARD_SCOPE", "不在范围", "NOT_APPLICABLE")
BASELINE_IDLE = dict(furnace="箱式炉", rated_power="50", special_furnace="否")
HEATUP = dict(furnace="箱式炉", rated_temperature="950", large_volume="否", heatup_time="0.75")
ANNEAL = dict(qualified_mass="1", loading_volume="50", loading_weight="50", electricity="750",
              furnace="井式中温炉", rated_power="75", process="退火")
WORKSHOP = "工具、模具专业生产厂或热处理专业厂"
HOOD = dict(furnace="罩式炉", qualified_mass="1", piece_size="300", loading_volume="50",
            loading_weight="50", workshop=WORKSHOP)
MULTI = dict(furnace="箱式多用炉", rated_power="45", electricity="2000", qualified_mass="1",
             process="渗碳", case_depth="0.60")
STEEL = HOOD | dict(electricity="390", process="等温退火、球化退火")
BRIGHT = MULTI | dict(process="光亮淬火", piece_weight="0.30", electricity="500", case_depth="")
BOX = dict(furnace="箱式炉", rated_power="30", process="回火", qualified_mass="1", electricity="250",
           loading_volume="50", loading_weight="50", workshop=WORKSHOP)


def case(name, indicator, values, conclusion, *, ids=(), limits=None, detail=None, text=None):
    if isinstance(conclusion, str):
        conclusion = (SUCCESS, conclusion, GRADE[conclusion])
    return {"case": name, "facts": {"category_id": "furnace_" + indicator, **values},
            "expected": conclusion, "decision_ids": ids, "limits": limits or {},
            "details": detail or {}, "explanation_contains": text}


def cases():
    yield case("D10-table8", "product_energy",
               dict(furnace="箱式炉", heating="电加热", actual="405", benchmark="400"), NOT_APPLICABLE,
               ids=("D10",), text="7.1")
    yield case("D10-companion", "comparable_electric",
               dict(furnace="箱式炉", rated_power="30", reported_consumption="420"), "二等",
               limits={"一等": "≤400 kW·h/t", "二等": "≤540 kW·h/t"})
    yield case("D10-unknown", "product_energy", dict(furnace="炉型或7.2适用路径未核实"), MISSING, ids=("D10",))
    yield case("D10-legacy", "product_energy", dict(furnace="表8所列或路由未核实的炉型"), MISSING, ids=("D10",))
    yield case("D10-vacuum", "product_energy",
               dict(furnace="真空热处理炉", heating="电加热", actual="400", benchmark="400"),
               (SUCCESS, "符合", "COMPLIANT"), text="GB/T 17358")
    yield case("D10-induction", "product_energy",
               dict(furnace="感应加热设备", heating="电加热", actual="400.0001", benchmark="400"),
               (SUCCESS, "不符合", "NONCOMPLIANT"))
    yield case("D10-fuel-benchmark", "product_energy",
               dict(furnace="其他已核实采用7.2的加热设备", heating="燃料加热", actual="100", benchmark="100"),
               (SUCCESS, "符合", "COMPLIANT"), text="GB/T 19944")

    for heat, grade, fragment in (("5234", "一等", "55.138443"), ("5500", "一等", "57.940664"),
                                  ("5652", "一等", "59.541933"), ("5652.001", MISSING, "002"),
                                  ("5861", MISSING, "002")):
        yield case("D11-" + heat, "comparable_fuel",
                   dict(furnace="辊底炉", fuel="发生炉煤气", fuel_heat=heat, fuel_volume="325", equivalent_mass="1"),
                   grade, ids=("D11",), text=fragment)

    hood = HOOD | dict(process="正火、退火、中温淬火", electricity="330")
    yield case("D12-A9-K4-zero", "comparable_electric", hood, "一等",
               ids=("D12",), detail={"equivalent_mass": "1"}, text="330 kW·h/t")
    yield case("D12-reported-mass", "comparable_electric", hood | {"equivalent_mass": "0.8"},
               "三等", ids=("D12",), text="412.5 kW·h/t")
    yield case("D12-reported-consumption", "comparable_electric", hood | {"reported_consumption": "370"},
               "二等", text="按报告")
    yield case("D12-conflicting-complete-inputs", "comparable_electric",
               hood | {"reported_consumption": "370", "equivalent_mass": "1"},
               ("INVALID_INPUT", "输入错误", "INVALID_INPUT"), ids=("D12",), text="不一致")
    yield case("D12-atmosphere-main", "comparable_electric",
               dict(furnace="箱式多用炉", rated_power="45", electricity="500", equivalent_mass="1"),
               "一等", ids=("D12",), text="排除保护气氛发生装置")
    yield case("D12-atmosphere-appendix", "appendix_energy",
               dict(electricity="500", unmetered_atmosphere="是", fuel_mode="无燃料"),
               (SUCCESS, "已计算附录总耗能量", "CALCULATED"), ids=("D12",), detail={"energy": "575"})

    for temp, ratio, grade, ids, limits in (
        ("799.9999", "18", "一等", ("D13",), {"一等": "≤18 %"}),
        ("750", None, "二等", ("D13",), {"一等": "≤18 %", "二等": "≤20.7 %", "三等": "≤23.4 %"}),
        ("750", "20.7001", "三等", ("D13",), {"二等": "≤20.7 %"}),
        ("800", "20", OUT_OF_SCOPE, (), {}), ("950", "20", "一等", (), {"一等": "≤20 %"}),
        ("1050", "20", OUT_OF_SCOPE, (), {}),
        ("1050.0001", "23", "一等", ("D13",), {"一等": "≤23 %", "二等": "≤26.45 %", "三等": "≤29.9 %"}),
        ("1100", "23.0001", "二等", ("D13",), {"一等": "≤23 %"}),
    ):
        measured = {"idle_power": "10"} if ratio is None else {"idle_loss_ratio_percent": ratio}
        yield case(f"D13-{temp}-{ratio}", "idle_loss", BASELINE_IDLE | {"rated_temperature": temp} | measured,
                   grade, ids=ids, limits=limits)

    for hours, mass, conclusion, ids in (
        ("9.9999", "1", (SUCCESS, "等外", "NONCOMPLIANT"), ("D12",)),
        ("10", "1.3", "二等", ("D12",)), ("19.9999", "1.3", "二等", ("D12",)),
        ("20", "1.7", "一等", ("D12", "D14")), ("20.0001", "1.7", "一等", ("D12", "D14")),
    ):
        yield case("D14-" + hours, "comparable_electric", ANNEAL | {"hold_time": hours}, conclusion,
                   ids=ids, detail={"equivalent_mass": mass})
    yield case("D14-missing", "comparable_electric", ANNEAL, MISSING, ids=("D12",), text="保温")

    for temp, mass, grade, ids in (("499.9999", "0.4", "三等", ("D12",)),
                                   ("500", None, MISSING, ("D12", "D15")),
                                   ("500.0001", "0.7", "一等", ("D12",))):
        yield case("D15-box-" + temp, "comparable_electric", BOX | {"process_temperature": temp}, grade,
                   ids=ids, detail={"equivalent_mass": mass} if mass else None)
    for process in ("回火", "时效", "去应力退火"):
        yield case("D15-hood-" + process, "comparable_electric",
                   HOOD | dict(process=process, process_temperature="500", electricity="250"), MISSING,
                   ids=("D12", "D15"))
    yield case("D15-elsewhere-A10", "comparable_electric",
               dict(furnace="辊底炉", process="淬火+回火", process_temperature="500", auxiliary="否",
                    qualified_mass="1", loading_volume="0", loading_weight="50", electricity="500"),
               "一等", ids=("D12",), detail={"equivalent_mass": "1.7"})

    for volume, limit, complies, ids in (
        ("0.1999", "0.5", False, ()), ("0.2", "0.5", False, ("D16",)), ("0.2001", "1", True, ()),
        ("1", "1", True, ("D16",)), ("1.0001", "1.5", True, ()),
    ):
        yield case("D16-volume-" + volume, "heatup_time", HEATUP | {"heated_volume": volume},
                   (SUCCESS, "符合" if complies else "不符合", "COMPLIANT" if complies else "NONCOMPLIANT"),
                   ids=ids, limits={"升温时间": f"≤{limit} h"})
    for weight, mass, grade, ids in (
        ("0.0699", "5.5", "一等", ("D12",)), ("0.07", "4", "一等", ("D12", "D16")),
        ("0.1", "4", "一等", ("D12", "D16")), ("0.2", "4", "一等", ("D12", "D16")),
        ("0.2001", "2.5", "三等", ("D12",)),
    ):
        yield case("D16-mass-" + weight, "comparable_electric", MULTI | {"piece_weight": weight},
                   grade, ids=ids, detail={"equivalent_mass": mass})

    yield case("D17-no-K8", "comparable_electric", BRIGHT, MISSING, ids=("D12", "D17"), text="010")
    yield case("D17-with-report-mass", "comparable_electric", BRIGHT | {"equivalent_mass": "1"},
               "一等", ids=("D12",))
    yield case("D17-with-report-consumption", "comparable_electric", BRIGHT | {"reported_consumption": "500"}, "一等")

    for kind, points in (("electric", ("299.9999", "300", "300.0001", "520", "520.0001")),
                         ("fuel", ("59.9999", "60", "60.0001", "170", "170.0001"))):
        for point, grade in zip(points, ("一等", UNDETERMINED, "二等", "三等", (SUCCESS, "等外", "NONCOMPLIANT"))):
            ids = ("D18",) if grade == UNDETERMINED else ()
            yield case("D18-" + kind + "-" + point, "comparable_" + kind,
                       dict(furnace="辊底炉", reported_consumption=point), grade, ids=ids)
    for power, grade, ids in (("64.9999", OUT_OF_SCOPE, ()), ("65", UNDETERMINED, ("D18",)),
                              ("65.0001", "一等", ())):
        yield case("D18-trolley-" + power, "comparable_electric",
                   dict(furnace="台车炉", rated_power=power, reported_consumption="380"), grade, ids=ids)
    yield case("D18-trolley-table12", "idle_loss",
               BASELINE_IDLE | dict(furnace="台车炉", rated_power="65", rated_temperature="950", idle_power="13"),
               "一等", limits={"一等": "≤20 %"})
    yield case("QA-heat-raw-electric", "comparable_electric",
               dict(furnace="辊底炉", electricity="520.0001", equivalent_mass="1"),
               (SUCCESS, "等外", "NONCOMPLIANT"), ids=("D12",))
    for temp, ratio, ids in (("950", "26.0001", ()), ("750", "23.4001", ("D13",))):
        yield case("QA-heat-idle-limit-" + temp, "idle_loss",
                   BASELINE_IDLE | dict(rated_temperature=temp, idle_loss_ratio_percent=ratio),
                   (SUCCESS, "超出三等限值", "NONCOMPLIANT"), ids=ids)

    yield case("D19-blank-alloy", "comparable_electric", STEEL | {"material": "合金钢"},
               MISSING, ids=("D12", "D19"), text="013")
    yield case("D19-adjacent-high-carbon", "comparable_electric", STEEL | {"material": "高碳钢"},
               "一等", ids=("D12",), detail={"equivalent_mass": "1.2"})
    yield case("D19-box-A8", "comparable_electric",
               STEEL | dict(furnace="箱式炉", rated_power="30", material="合金钢"), "一等",
               ids=("D12",), detail={"equivalent_mass": "1.2"})
    yield case("D19-alloy-report", "comparable_electric", STEEL | dict(material="合金钢", equivalent_mass="1"),
               "三等", ids=("D12",), text="390 kW·h/t")


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def runtime(paths):
    assembled = create_standard_runtime(paths=paths, standards=STANDARD)
    assert [(cap.display_code, cap.available) for cap in assembled.capabilities if cap.enabled] == [(STANDARD, True)]
    return assembled


def evaluate(app, scenarios):
    results = []
    for item in scenarios:
        with localcontext() as ambient:
            ambient.prec = 3
            result = app.evaluate(ExtendedRequest(item["facts"], DAY))
        observed = (result.evaluation_status, result.ui_conclusion, result.details["decision_outcome"])
        ids = tuple(decision["id"] for decision in result.references.get("decisions", ()))
        checks = {
            "status_conclusion_outcome": observed == item["expected"],
            "decision_ids": ids == item["decision_ids"],
            "limits": item["limits"].items() <= result.thresholds.items(),
            "details": item["details"].items() <= result.details.items(),
            "explanation": not item["explanation_contains"] or item["explanation_contains"] in result.explanation,
            "standard_and_numeric_profile": result.standard_code == STANDARD and result.references["numeric_profile_id"] == PROFILE,
            "grade": result.grade == (observed[1] if observed[2] == "GRADED" else None),
        }
        results.append(item | {"observed": observed, "observed_ids": ids, "observed_limits": result.thresholds,
                               "explanation": result.explanation, "checks": checks})
    return results


def batch_workbook(root, scenarios):
    paths = AppDataPaths(root / "batch-app")
    assembled = runtime(paths)
    app = assembled.extended
    batch = create_batch_evaluation_service(paths=paths, runtime=assembled)
    contract = next(item for item in batch.template_resource.entry["sheets"] if item["sheet_name"] == SHEET)
    columns = {(f["field_id"], f["label"], f["unit"]): f["column"] for f in contract["fields"]}
    targets = {f["field_id"]: f["column"] for f in contract["fields"] if f["role"] == "result"}
    incoming = root / "input.xlsx"
    batch.template_resource.download_to(incoming)
    template_digest = digest(incoming)
    with closing(load_workbook(incoming)) as workbook:
        sheet = workbook[SHEET]
        for row, item in enumerate(scenarios, 4):
            facts = item["facts"]
            profile = app.profiles[facts["category_id"]]
            sheet[f"A{row}"], sheet[f"B{row}"], sheet[f"C{row}"] = item["case"], 2, profile["label"]
            for key, label, unit, choices in profile["fields"]:
                value = facts.get(key)
                if value not in (None, ""):
                    if not choices and key != "process_temperature":
                        value = float(value)
                    sheet[f"{columns[key, label, unit]}{row}"] = value
        workbook.save(incoming)

    input_digest = digest(incoming)
    run = batch.evaluate_workbook(incoming)
    output = Path(run.result_workbook)
    record = batch.open_batch_record(run.batch_record_id)
    audits = {row["row"]: row for row in record.summary["extended_row_evidence"][SHEET]}
    results = []
    with closing(load_workbook(output, data_only=True)) as workbook:
        sheet = workbook[SHEET]
        for row, item in enumerate(scenarios, 4):
            displayed = sheet[f"{targets['conclusion']}{row}"].value
            why = sheet[f"{targets['reason']}{row}"].value
            audit = audits[row]
            invalid = item["expected"][0] == "INVALID_INPUT"
            expected = (*item["expected"][:2], None) if invalid else item["expected"]
            expected_ids = () if invalid else item["decision_ids"]
            actual = (audit["evaluation_status"], displayed, audit.get("decision_outcome"))
            ids = tuple(audit.get("decision_ids", ()))
            results.append({"case": item["case"], "row": row, "expected": expected, "actual": actual, "ids": ids,
                            "note": why, "passed": actual == expected and ids == expected_ids
                            and all(i in why for i in item["decision_ids"])})
    ordinary_count = len(create_records_runtime(paths=paths)[1].list_records())
    checks = {
        "all_rows": run.summary.data_row_count == len(scenarios),
        "no_execution_errors": run.summary.execution_error_rows == 0,
        "only_known_input_conflict": run.summary.input_error_rows == 1,
        "single_batch_record": len(batch.batch_repository.list_batch_records()) == 1,
        "no_single_records": ordinary_count == 0,
        "input_preserved": digest(incoming) == input_digest and incoming.resolve() != output.resolve(),
    }
    return {"record_id": record.batch_record_id, "template_version": record.template_version,
            "download_sha256": template_digest, "input_sha256": input_digest,
            "output_sha256": digest(output), "checks": checks, "results": results}


def qt_history(root, scenarios):
    os.environ.setdefault("QT_QPA_PLATFORM", "windows")
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QComboBox
    from equipeffi.presentation.qt.shell import MainWindow

    application = QApplication.instance() or QApplication([])
    paths = AppDataPaths(root / "desktop-app")
    settings, logger = create_settings_runtime(paths=paths)
    desktop = MainWindow(settings, runtime=runtime(paths), data_location=paths.root)
    desktop.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    rows = []
    try:
        desktop.show()
        desktop.open_analysis(standard_code=STANDARD)
        application.processEvents()
        page = desktop.extended_page
        storage = create_records_runtime(paths=paths)[1]
        for item in scenarios:
            facts = item["facts"]
            page.category.setCurrentIndex(-1)
            page.category.setCurrentIndex(page.category.findData(facts["category_id"]))
            for key, value in facts.items():
                if key == "category_id":
                    continue
                widget = page.widgets[key]
                if isinstance(widget, QComboBox):
                    option = widget.findData(value)
                    assert option != -1, (item["case"], key, value)
                    widget.setCurrentIndex(option)
                else:
                    widget.setText(value)
            visible_facts = {key: value for key, value in facts.items()
                             if key == "category_id" or page.form.isRowVisible(page.field_rows[key])}
            page.button.click()
            application.processEvents()
            stored = storage.load_record(page.record_id)
            display = page.result.text()
            desktop.open_records(record_id=stored.record_id)
            historic = desktop.records_page.detail.text()
            actual = (stored.evaluation_status, stored.ui_conclusion, stored.result_snapshot["details"]["decision_outcome"])
            rows.append({"case": item["case"], "record": stored.record_id, "visible": desktop.isVisible(),
                         "display": display, "historic": historic, "observed": actual,
                         "passed": actual == item["expected"] and desktop.isVisible() and display.startswith(actual[1])
                         and actual[1] in historic and STANDARD in historic
                         and all(stored.input_snapshot.get(key) == val for key, val in visible_facts.items())
                         and tuple(d["id"] for d in stored.reference_snapshot.get("decisions", ())) == item["decision_ids"]})
            desktop.open_analysis(standard_code=STANDARD)
    finally:
        desktop.close()
        close_logging(logger)
    return {"platform": application.platformName(), "records": rows}


def main():
    scenarios = list(cases())
    picked = {"D10-table8", "D11-5500", "D12-A9-K4-zero", "D13-750-None", "D14-20",
              "D15-box-500", "D16-volume-0.2", "D17-no-K8", "D18-electric-300", "D19-blank-alloy"}
    by_name = {item["case"]: item for item in scenarios}
    ordered_qt = (
        "D10-table8", "D11-5500", "D12-A9-K4-zero", "D13-750-None", "D14-20",
        "D15-box-500", "D16-volume-0.2", "D17-no-K8", "D18-electric-300", "D19-blank-alloy",
    )
    standard_root = Path("docs/standards/gbt36561_2018")
    with TemporaryDirectory(prefix="EquipEffi-Stage-D-Furnace-") as temp:
        root = Path(temp)
        assembled = runtime(AppDataPaths(root / "direct"))
        application = evaluate(assembled.extended, scenarios)
        support_status = assembled.extended.standard_overview()["support_status"]
        assert support_status == "SUPPORTED", support_status
        batch = batch_workbook(root, scenarios)
        qt = qt_history(root, [by_name[name] for name in ordered_qt])
        sources = {str(path): digest(path) for path in [
            standard_root / "STANDARD_MAPPING.md",
            standard_root / "data/GBT36561_2018_TABLE_VALUES.xlsx",
            *(SOURCE / f"page-{page}.png" for page in (11, 12, 13, 14, 15, 21, 22, 23, 24, 25, 26)),
            Path("src/equipeffi/domain/devices/extended/furnace.py"),
            Path("src/equipeffi/resources/standards/gbt36561_2018_chapter7.json"),
            Path("src/equipeffi/resources/standards/grading_decisions_furnace.json"),
            Path("src/equipeffi/resources/standards/extended_rule_fingerprints.json"),
        ]}
        summary = Counter()
        for name, results in (("application", [all(item["checks"].values()) for item in application]),
                              ("batch", [item["passed"] for item in batch["results"]]),
                              ("batch_integrity", batch["checks"].values()),
                              ("qt_history", [item["passed"] for item in qt["records"]])):
            results = list(results)
            summary[name + "_pass"] = sum(results)
            summary[name + "_fail"] = len(results) - sum(results)
        print(json.dumps({"standard": STANDARD, "support_status": support_status, "source_sha256": sources, "summary": dict(summary),
                          "application": application, "batch": batch, "qt_history": qt},
                         ensure_ascii=False, indent=2))
    return int(any(count for key, count in summary.items() if key.endswith("_fail")))


if __name__ == "__main__":
    raise SystemExit(main())
