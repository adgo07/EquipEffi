# 桌面与批量评价复核 · 2026-12-15

基线为 EquipEffi `14cae581b78f05c3038364fcbf3a708550c8919c`。中央锁 `ee5feb0cc34dbd99790500fadd0c4c932e202a20`。本任务不涉及中央公共 Contract。遵循中央当前 UI 指南，Excel 和 Qt 共用 Application 规则，保留历史快照，无需修改中央契约。未发现需改变标准解释的 Issue。锅炉沿用 EQP-STD-GB24500-001，仍为测试支持。

## 首轮核查结论

| 事项 | 证据与处理 |
|---|---|
| 离心泵 | QA-PUMP-BATCH-20261215。GB 19762—2025 表3既有矩阵样例，单级单吸清水泵，流量 900 m³/h、扬程 25 m、转速 1480 r/min、效率 87%。修改前留空 K、L 得到无法判定，手填单吸、1 得到 1级。现在两行均为 1级。显式双吸、级数 0 或 2 仍报输入错误，多级泵仍须提供级数。所有补值取自既有类别约束。没有改计算器或回写原表。 |
| 标准库 | 旧版第三区只为六项标准内置摘要。旧版单元式空调已有多联式、屋顶式和风管式排除说明，批量页已有测试支持提示，设置页已有支持数量。现补通风机和锅炉边界、查表或试验依据，其余扩展标准复用取数说明。参考[通风机映射](specs/equipment_efficiency/source_standards/gb19761_2020/STANDARD_MAPPING.md)及[锅炉映射](specs/equipment_efficiency/source_standards/gb24500_2020/STANDARD_MAPPING.md)。用户手选 PDF 时自行核对版本，软件不导入、不绑定、不随包分发。 |
| 设备入口 | 三项电机标准共用类别路由。保留单一类别选择，防止出现手选标准和类别互相矛盾。修正下载副本 A1，页内列出可用标准。设备选择原本已有搜索，现扩大可用宽度。锅炉已有搜索及随类别变化的取数说明，保留现有选项。 |
| 输入保留 | 锅炉、空压机原先保留身份信息但重建参数控件，扩展设备切换主类别也重建控件。现在按页面内类别恢复，拒绝的数值不恢复，字段含义改变仍清空。其他类别及不确定泵型去掉泵性能参数必填标记。 |
| 批次历史 | 仅有批次时自动进入批次列表。保留完整数量汇总，再显示批次号和明细去向。按批次号、源文件名和结果文件名搜索。打开按钮按历史路径定位，不验证后来是否修改，文件移动后不会猜测替代文件。继续按页加载，避免把首批 50 条误标为全部。 |
| 办公交付 | 新下载表扩大评价说明列并换行。普通评价说明与 Qt 共用展示文本，内部决定编号保留在追溯证据。历史 PDF 分页展示结果与依据，用快照字段命名，尚未实现完整表格化报告。WPS 既有验收与问题针对不同版本，当前未复验，提示优先使用 Excel。 |
| 发布 | 本地标签 v0.2.2-beta.1 对应 08570f46，距复核基线 33 个提交。README 区分预览包和后续源码。未核实在线发布附件，未改历史发布说明，未构建或发布。 |

## 第二轮交付

- 16 项标准的阅读说明在 [standard_guides.py](src/equipeffi/presentation/qt/pages/standard_guides.py)，按完整标准编号和年份匹配。每项单列范围、边界、判定口径及主要引用。证据为[标准档案](specs/equipment_efficiency/source_standards/README.md)下同号同年 STANDARD_MAPPING.md 的范围、表号和规范性引用部分。变压器沿用冻结 V2.1，泵另见 [清水泵](specs/equipment_efficiency/source_standards/gb19762_2025/profiles/pump_water.md)、[石化泵](specs/equipment_efficiency/source_standards/gb19762_2025/profiles/pump_chemical.md)及[试验依据复核](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/governance/basic_parameter_review/air_water.md)。这些是查阅指引，不宣称已核验全部被引文件，也不作为计算数据源。
- 新下载副本在模板说明 B3 接收企业/项目名称，按整本工作簿记录，不向各表重复增加项目字段。旧表无该标签则保持空白。批次号、源文件、日期、项目、数量和判定依据在评价汇总和相应历史快照中追溯。Excel 的软件解释编号移到判定依据，已有单台快照保留原文。
- 明细使用 A3 横排，按列宽分幅，重复第 1～3 行和 A、B 列。空白模板不锁定行数，结果按有数据的工作表设打印区域。汇总使用 A4 横排，一页宽，纵向自动续页。历史 PDF 分页展示表格及追溯资料。实际页数由客户端和打印驱动决定。
- 多文件按选择顺序处理，独立生成结果、批次及一份 CSV 索引。取消在本份结束后生效。备份使用在线数据库快照和完整性检查，恢复目标必须是空目录，单独保管逐行结果文件。无数据迁移。
- 本轮 Microsoft Excel 16 与 WPS 12.1.0.29670 分别打开 16 标准混合样本并另存，两个副本回导均为 16 行、136 台，输入及执行错误各 0。调整普通行高后，该样本的 A4 汇总由 Excel 初版 3 页缩至两款软件均 2 页，保留问题说明行高。实际分页受数据与打印驱动影响。导出 PDF 的电动机、潜水电泵、热处理设备分别为 2、5、6 幅。发现 Excel 无问题时仍单独打印空表头，已改为仅有问题时输出问题区。未验证实体打印机、所有 WPS 版本或发布安装包。
- 定向回归发现原测试要求普通说明内显示软件解释编号，改为同时校验汇总追溯区和批次快照。第二轮全量结果以 PR 最终提交的 Windows Core 和独立验收记录为准。

- 首轮全量回归暴露了展示文本与判定编号的断言冲突、计算指纹漂移和模板打印名称变更。已分别核对汇总与历史证据、将展示处理移出计算指纹文件、逐表检查打印标题后比较其余模板结构。相关 29 项回归通过。离心泵 K 列显式零值修复与复验见 QA_BACKLOG.md 和 PR #74。最终提交全量结果以 PR 检查为准。

## 第一轮验证（下列记录仅对应第一轮）

- 最终定向 unittest 93 通过，失败、错误、跳过、组内未运行均为 0，耗时 184.532 秒。包括 16 标准混合表、批次历史、Qt 类别切换、错误注入和界面回归。未运行仓库全量测试。
- compileall（src、tests）和 git diff --check 均通过。Windows Qt 批次 PDF 导出及回读通过，样例 2 页，首屏含批次号。首次 offscreen 渲染缺少字形且临时文件占用，改用 Windows Qt 验证。特殊泵型必填提示与热处理设备选择框另做 Qt 冒烟检查通过。
- 离心泵容量测试 100、1,000、10,000 行分别耗时 0.983、4.470、42.538 秒，3 项通过，失败、错误、跳过均为 0。未测试 Excel/WPS 实机操作、实体打印、安装包或正式发布。
- 复现时使用 Python 3.13，PYTHONPATH 设为 src，QT_QPA_PLATFORM 设为 offscreen。测试命令如下。

```text
python -m unittest tests.unit.test_qt_standard_selection tests.test_batch_delivery_acceptance tests.test_qt_parameter_guidance tests.unit.test_batch_records_history tests.test_qt_input_correction tests.test_organic_boiler_qt tests.test_compressor_product.CompressorProductTests.test_qt_fields_record_history_and_no_motor_routing tests.test_all_standard_batch_matrix tests.unit.test_phase8b_batch_consistency tests.test_extended_product_flow tests.unit.test_phase6_product_shell.StandardsPageTests tests.unit.test_ui_family_stage1 tests.unit.test_ui_local_polish
```
