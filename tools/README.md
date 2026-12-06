# 开发与复核工具

| 工作 | 当前入口 |
|---|---|
| Windows 构建、发布审计及测试 | `build_native.py`、`audit_release.py`、`run_ci_test_suite.py`。安装及打包见 [scripts/README.md](../scripts/README.md)。 |
| 当前统一工作簿 | 桌面批量页导出 V6.10。模板资产和生成溯源见 [统一模板说明](../src/equipeffi/resources/templates/README.md)。 |
| Qt 截图与运行日志 | `ui_r4_capture.py`，使用独立的数据和截图目录，生成 PNG 和 `operations.json`。 |
| Qt 跨进程配置恢复 | `python -m unittest tests.unit.test_phase2_qt`，通过 `qt_offscreen_smoke.py` 核对写入、恢复和启动清理。 |
| 离心泵容量与性能 | `measure_v6_capacity.py`，从当前正式服务导出统一模板，记录原始读取和正式批量评价耗时、行数及结果。 |
| 空压机和锅炉容量 | `verify_compressor_capacity.py`、`verify_boiler_capacity.py`，验证当前统一模板、结果保真及批次记录。 |
| 标准数据重建与证据审计 | `build_gb*_pack.py`、`build_transformer_v21_pack.py`、`build_extended_rule_fingerprints.py`、`audit_standard_provenance.py` 及各来源校验器。 |
| 人工校对册 | `build_human_review_book.py`、`validate_human_review_book.py`、`refresh_review_book_preserving_edits.py`。刷新按数据 ID 合并已有校对意见。 |

```powershell
python tools/ui_r4_capture.py --data-root outputs/qt-review/data --output outputs/qt-review/images
python tools/measure_v6_capacity.py --rows 3 100 1000 10000 --json outputs/pump-capacity.json
python tools/measure_v6_capacity.py --rows 3 100 --trace-batch-memory --json outputs/pump-batch-memory.json
```

容量工具默认采样 OOXML 读取的 Python 分配峰值，批量耗时按常规运行测量。`--trace-batch-memory` 额外采样正式批量评价与结果写回，记录为 `batch_peak_memory_bytes`，并增加该轮批量耗时。

## 历史工具

基线提交 [22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9](https://github.com/adgo07/EquipEffi/tree/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/tools) 保留归档脚本及对应测试。使用独立 Git 工作树读取同版源代码、模板和历史记录。需要生成证据时，选择独立输出目录。

```powershell
git worktree add --detach ../EquipEffi-historical-tools 22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9
```

| 历史用途 | 基线文件（`tools/` 下） |
|---|---|
| Phase 3 和 Phase 5 离心泵验收材料、Phase 4 指纹证据 | `build_phase3_chemical_golden.py`、`build_phase5_chemical_e2e_evidence.py`、`verify_phase4_fingerprint_compat.py` |
| M3 批量性能及 V6.0 容量测量 | `measure_m3_batch_performance.py`、基线版 `measure_v6_capacity.py` |
| 统一工作簿的历史生成链 | `build_v6_pump_template.py`、`build_v61_transformer_template.py` 至 `build_v610_extended_template.py` |
| 旧界面截图 | `ui_stage1_capture.py`、`ui_final_capture.py`、`ui_records_layout_capture.py` |
| PMSM 校对的一次性补丁、确认和登记 | `patch_pmsm_review_book_no_data.py`、`apply_pmsm_review_confirmation.py`、`promote_pmsm_manifest.py` |
| 已提交的 PDF 来源页码补录 | `enrich_*_source_pages.py` |
