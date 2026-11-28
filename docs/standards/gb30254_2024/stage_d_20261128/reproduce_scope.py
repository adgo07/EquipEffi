from pathlib import Path
from tempfile import TemporaryDirectory
import json
from openpyxl import load_workbook
from equipeffi.application.services.motor_analysis_service import MotorAnalysisRequest
from equipeffi.composition import create_batch_evaluation_service, create_motor_analysis_service, create_records_runtime
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths

with TemporaryDirectory() as folder:
    paths = AppDataPaths(Path(folder))
    app = create_motor_analysis_service(paths=paths)
    batch = create_batch_evaluation_service(paths=paths)
    workbook_path = Path(folder) / "input.xlsx"
    batch.template_resource.download_to(workbook_path)
    workbook = load_workbook(workbook_path)
    sheet = workbook["电动机"]
    results = []
    for row, duty in enumerate(("连续工作制 S1", "短时工作制 S2，30 min"), 4):
        values = dict(category_id="gb30254_cage_induction", rated_voltage_v="10000",
                      rated_frequency_hz="50", cooling_method="IC411", rated_output_power_kw="500",
                      poles="6", rated_efficiency_pct="94.5", user_note=duty)
        result = app.analyze_and_record(MotorAnalysisRequest(values, standard_code="GB 30254-2024"))
        _, records = create_records_runtime(paths=paths)
        stored = records.load_record(result.record.record_id)
        results.append([duty, result.result.ui_conclusion, stored.result_snapshot["grade"], stored.record_id])
        for col, value in {"D":1,"F":"GB 30254—2024 高压三相笼型异步电动机","G":10000,
                           "H":50,"I":"IC411","J":500,"K":6,"M":94.5,"S":duty}.items():
            sheet[f"{col}{row}"] = value
    workbook.save(workbook_path)
    workbook.close()
    outcome = batch.evaluate_workbook(workbook_path)
    result_book = load_workbook(outcome.result_workbook, data_only=True)
    for row, entry in enumerate(results, 4):
        entry.extend([result_book["电动机"][f"Q{row}"].value, result_book["电动机"][f"S{row}"].value])
    result_book.close()
    print(json.dumps(results, ensure_ascii=False))
