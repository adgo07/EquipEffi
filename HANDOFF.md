# EquipEffi 交接

## 2026-12-19 标准台账收口

[待处理事项](STANDARD_ISSUES_REGISTER.md) · [103 行证据](STANDARD_CLOSEOUT_20261219.md)。15 份映射链接已修复。三个电机包从获批快照重建，判级、资源和支持状态不变。锅炉有机热载体仍待独立验收。

## 2026-12-19 历史代码复查

基于 `beeda6ad`，共用工作簿列下标换算，移除变压器未读取的字段标记、电机说明和目录提取中的重复分支，合并批量测试的初始化逻辑。清理前后对照 6,930 组变压器输入和 18,278 个 Excel 列地址，返回及报错一致。标准解释、计算器版本、Golden 和模板未改。

保留原 1,554 个测试，新增列边界、四批目录字段对应测试。专项 unittest 通过 175，失败、错误、跳过均为 0，未运行 1,381。compileall 和 `--status` 各通过 1 次，无失败、错误、跳过或未运行。离心泵 100、1,000、10,000 行批量测试分别用时 0.907、4.788、45.136 秒，均通过，无失败、错误或跳过。独立性能基线未运行。

## 2026-12-19 历史清理

基于 `8f87114f`，合并重复的测试说明，移除空目录占位和未使用的 Excel、数值输入及工具辅助代码。保留标准原件、模板、Golden、计算规则和兼容入口。

清理前后发现的 1,554 个测试标识完全一致。专项 unittest 通过 103，失败、错误、跳过均为 0，其余 1,451 项本轮未运行。compileall 和 `--status` 各通过 1 次，无失败、错误或跳过。性能基线本轮未运行。

## 2026-12-19 主线复核

见[项目复核及待核对清单](PROJECT_REVIEW_1219.md)。离心泵数量与评价字段拒绝公式缓存和 Excel 错误值。坐标歧义在读取时报告。诊断命令保护已有文件，数据盘不可用时停止向上查找。未重算既有记录。涉及历史公式输入的批次需核对原始台账。标准解释、支持状态与发布状态不变。

## 2026-12-15 单台与批量一致性复核

[复核结果及验证范围](DESKTOP_BATCH_REVIEW.md)。QA-PUMP-BATCH-20261215 修复泵型唯一确定的空字段。新下载副本更新电动机标题和评价说明格式。批次可按编号查找并打开原路径的文件。标准详情可手动选本机 PDF。第二轮补齐 16 标准适用边界、主要引用及判定说明，加入 Excel 分幅打印、项目名称、队列索引、历史备份与表格化 PDF。标准支持范围和发布状态沿用原决定。

## 2026-12-12 参数说明、批量统计和性能复核

见[管理人员使用场景复核](MANAGER_FOLLOWUP.md)。16 项标准均可打开“参数怎么填”。Qt 和 Excel 按已有结论解释补资料、核范围、修输入和重试，锅炉独立列出限定值比较。万行电机结果工作表与原版一致。按 EQP-STD-GB24500-001 更新[锅炉映射及计算](BOILER_ORGANIC.md)。仅换热不判级，余热回收且低热值生物质时取设计值与表列三级值较高者。下载副本使用新选项，保留旧表及历史记录。锅炉仍为测试支持。

## 2026-12-12 管理人员操作复核

基于 `ec0d2d5d`。见 [16 项标准与结果回填](STANDARD_AUDIT_1212.md) 和 [台账核对步骤](README.md)。修正 Qt 拒输提示、泵型切换、锅炉设计限定值提示、Excel 注音读取、标准及历史检索、部分电机加载失败的诊断。计算、标准解释、支持状态、模板、迁移和正式发布均未调整。

未来 Android、iOS 适配可从 `create_standard_runtime(with_persistence=False)` 取得离线服务。用 `capability_snapshot()` 获取可序列化的独立诊断副本，按 `enabled`、`available` 和 `support_status` 区分选择、加载及支持程度。用 `service_for(code)` 调用对应服务和已有请求类型。诊断可能含本地异常信息，不能直接作为面向用户的文案。此处仅验证 Python 边界，未添加移动客户端或公开网络接口。

## 2026-12-06 评价器结构整理

旧通用评价器门面及非泵实现已移除。离心泵仍通过正式 Application 调用原公式及共享逻辑。其他设备继续走已有设备专属计算器。标准清单和旧 JSON 继续服务标准来源审计、人工校对册和历史证据。离心泵 1,000 条合成输入的对照摘要、新旧实现指纹与暖通指纹见 [BASELINE.md](BASELINE.md)。

离心泵模板校验按批量入口实际读取的字段和单台请求单位逐项核对，并检查配置表中的类别与吸入方式选项。旧 V4 字段元数据已退出。

## 2026-12-06 软件内说明与填报版 6

单台字段说明、批次台数和工作簿说明的实测结果见[软件内说明复核](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/trials/batch_delivery_review_20261206/in-product-guidance.md)。

离心泵新评价记录采用本轮复核的源码指纹，历史记录继续读取保存时的快照与指纹。新旧指纹见 [BASELINE.md](BASELINE.md)。

## 2026-12-06 批量评价交付复核

15 张设备表、169 台脱敏台账的统计、错误定位、结果首表及模板改动见[批次复核记录](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/trials/batch_delivery_review_20261206/README.md)。批量页、历史及工作簿均可按台对账。九项扩展标准的新评价记录采用本轮字段校验服务的源码指纹，历史记录保留评价当时的指纹。

## 2026-12-04 六项标准独立验收

永磁电机、容积式空压机和三项暖通资料评价已获独立复核。工业锅炉继续测试支持，待有机热载体限定值及等级组合取得依据。当前范围及逐子类 Qt、Excel、历史回读记录见[验收汇总](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/governance/stage_d_remaining_six/README.md)。

风管机组、全新风机组及热泵热水机的单台和批量记录保存直填指标的实际比较值，历史详情读取保存时的快照。依据、例值和复现步骤见[三项暖通独立验收](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/governance/stage_d_remaining_six/hvac/README.md)。

历史分支、旧工作树和 stash 的处置见[本地历史遗留物盘点](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/governance/LOCAL_EVIDENCE_RECONCILIATION_20261202.md)。[工厂试用记录](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/trials/factory_trial_20261202/README.md)收录可重放的合成样本，逐项对应 33 条观察。跨午夜测试的原始对照见[跨日回归](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/governance/CI_FLAKE_AUDIT_20261202.md)。

## 2026-12-04 设备评价入口、批量性能和记录回读

锅炉兼容输入和多联机兼容输入转换为当前标准字段。历史版本按请求版本判定，旧记录按冻结快照展示。锅炉、空压机的记录摘要显示已保存的项目、编号与位置，离心泵详情复用同一次快照格式化。设备支持范围见 [V1_SCOPE](V1_SCOPE.md)，故障复现见 [QA 台账](QA_BACKLOG.md)。

统一工作簿在同一次批量操作中复用私有输入副本的结构验证。V6.10 工厂试用 152 行、152 台，三次实测中位耗时由 10.733 秒降至 7.890 秒，逐类结论台数相同。独立读取与结果写出仍检查工作簿。

单元式空调专用机的静压条件、风管全新风机组 EER 2.995 与 2.9949、10 kW 热泵热水机的 COP 两侧结果，共六例，逐项核对了 Qt、SQLite、统一工作簿与 WPS 12.1 保存后回读。用例与表行依据见[暖通原表及双入口回归](tests/test_climate_source_workbooks.py)。该组现场验证覆盖 WPS；Microsoft Excel 16 实例停在启动对话框，未取得本轮实测结果。通风机、鼓风机以及五类潜水电泵的来源和边界见[风机原表回归](tests/test_fan_blower_standard_oracles.py)与[潜水电泵产品回归](tests/test_submersible_standard_application.py)。

## 2026-12-02 工厂试用修复

设备编号与位置进入单台记录和检索，填报版 4 追加扩展设备型号与位置。批量结果按实际标准统计，分别展示工作表、位置和逐行问题；空白误点在单台入口提示补录。已保存记录继续使用原快照。修复分支已合入 master 的桌面更新 `422ce8ad`，保留新版视觉层级及窄窗行为。试用 33 项的处置和复核见 [QA-FACTORY-20261202](QA_BACKLOG.md#qa-factory-20261202-设备管理员试用)。

## 全设备候选项目审查

Excel 类型、工作簿写回、数值、历史记录、安装更新与便携包校验均有可复现样例。改动及待处理项见[全项目审查](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/governance/PROJECT_AUDIT_20261202.md)。

## 全设备候选与桌面界面

17 个设备类型按 16 个当前标准进入下一版 Windows 候选。标准库和单台分析显示正式支持或测试支持，批量评价保留所用测试标准。设备与版本见 [V1_SCOPE](V1_SCOPE.md)。首页突出新建分析，输入页面保留单位、错误和自动生成记录的后果，批量预览按实际填写的工作表汇总。

## 仓库精简

PR #63 合并了重复的查表追溯逻辑，清理了 Qt 隐藏控件、Excel 写回和维护工具中的冗余代码。新离心泵记录使用此次复核的计算器源码指纹，历史记录继续读取保存时的快照与指纹。新旧指纹见 [BASELINE.md](BASELINE.md)。

已确认退役的早期变压器占位、旧注册表和指标引擎、仅测试使用的配置占位及旧校对工具已移除。当前 Qt、历史模板、标准包和 Golden 继续使用既有入口。配置版本核对转至桌面实际使用的构建信息接口。当前正式版本和候选功能见 [README](README.md)，各标准验收范围见 [V1_SCOPE](V1_SCOPE.md)。

## 风机基础参数判级

GB 19761 离心通风机可由同点资料推导压缩性修正系数、进口滞止密度；GB 28381—2026 六类鼓风机可由同点能量头、质量流量或功率与实际流量计算适用指标。新版下载布局为 v6.10-guided.v3，沿用各历史版本的指标直填和批量读取。详见[取数清单和算例](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/governance/basic_parameter_review/fan_blower_field_evidence.md)。

## GB 32030 五族案例与供电、轴承校验

`gb32030-2022.v10` 校验小型泵表内资料基值及独立混流泵表列供电条件，修正资料电机保证值路径的表资源追溯。案例输入、预期等级、限值、所需证据及复现命令见[五族案例目录](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/standards/gb32030_2022/TEST_CASES_20261201.md)。QY 算例区分型号标记的规定参数、表外选型及保证点符合性。问题记录为 `QA-EXT-SMALL-PUMP-005`、`QA-EXT-MIXED-PUMP-002`。

## GB 32030 表内点及型号一致性

`gb32030-2022.v9` 修正污水污物泵两种附录 A 入口的原表适用性校验。独立混流泵使用资料基值时也会核对可解析型号所指的结构、功率及规定工况。复现和回归见 [QA_BACKLOG.md](QA_BACKLOG.md) 中的 `QA-EXT-SEWAGE-PUMP-001`、`QA-EXT-MIXED-PUMP-001`。

## GB 32030 五族引用链接入

`gb32030-2022.v8` 以 master `51772948` 为源基线。五个产品族可分别查产品原表并按适用公式和容差判级。井用可独立输入电机铭牌型号，读取表1与表4～7。新导出 V6.10 布局 v2 复用已有的电机、流量、扬程等列并识别 v1 历史输入。[各族原表、适用条件和算例](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/standards/gb32030_2022/REFERENCE_COVERAGE_20261201.md)

## GB 32030 小型潜水电泵半内装修正

QA-EXT-SMALL-PUMP-004 增补三相干式 QXB／QB 通过附录 A 精确点求规定机组效率，半内装修正按 GB/T 25409—2025 §4.3.3 b) 扣减5个百分点。与表内基本参数同坐标的 B 型号或“其他”无型号行可以使用已有资料的规定机组效率。规则版本 `gb32030-2022.v7`。原页、计算边界及复算见[附录 A 取值范围](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/standards/gb32030_2022/GBT25409_2025_ANNEX_A_POINTS.md)。

## 2026-12-01 候选版兼容与交付

本轮从 `508905c` 修复 QA-CANDIDATE-20261201。候选的 EXE、ZIP 和实窗结果用同一构建号与 SHA-256 核对；对应文件摘要和实际 CI 结果在本次 PR 验收记录中。正式发行版本仍为 v0.2.1。历史 `V6.10` 工作簿可按原布局读取，新下载布局版本随输入写入批次。标准范围仍见 [V1_SCOPE](V1_SCOPE.md)。

## 全部16项的铭牌与可选计算入口

在 `93d5c65` 上复核全部标准，恢复轴流轮毂比直填，补充离心风机和三类电机的同点效率换算，并修正暖通、热处理表单切换时的资料保留。Excel 通过表头识别新增可选输入。逐项依据与例外见[16项填报矩阵](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/governance/basic_parameter_review/README.md)。

## 其余12项标准的基础参数复核

接续 `de9461c`。五项暖通、透平鼓风机和工业锅炉调整了填报方式；三类电机、变压器及空压机保留有依据的资料字段。Excel 新字段追加在原列之后。历史模板依其表头读取，记录保留生成时的算法版本。[各标准处理与依据](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/governance/basic_parameter_review/README.md#其余12项标准的处理结果)

## 基础参数推导

在16项标准审查提交 `b91a439` 上接入风机、潜水电泵与热处理基础参数，并补充离心泵同点取值提示。单台与批量采用同一计算器，新下载模板和历史版 V6.10 按实际列头识别。[实施范围与逐项依据](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/governance/basic_parameter_review/README.md#本轮已接入的基础输入)

## 2026-11-30 六项标准独立验收

本轮从 c7dfe3a 核查 D01～D19。六项独立验收通过，交付代码 ceecb49 已核同一 Windows 候选包。唯一业务修复是热处理等外结果结构化标识；历史记录沿用保存的快照。[六项 Stage D 总验收](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/governance/stage_d_final_six/README.md)。

## PR #52 后判级规则与六项独立验收

D01～D19 已按三个优先级冻结。当前 4 项正式支持，12 项已实现。六项标准本轮完成已列范围的独立复核，详见[D01～D19 实施与验收](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/governance/GRADING_DECISIONS_IMPLEMENTATION_AFTER_52.md)及[逐标准记录](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/governance/stage_d_after_pr52/CURRENT_SOURCE.md)。

## 2026-11-29 额定值评价与高压工作制提示

高压电机按额定效率给出等级；连续工作制适用范围在 Qt 和 V6.10 下载副本中提示。冷水机组的每个适用指标均取额定值，以前的两值数据可继续导入。适用性和取值分别记录在[高压电机口径](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/standards/gb30254_2024/OWNER_INTERPRETATION_20261129.md)和[冷水机组口径](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/standards/gb19577_2024/OWNER_INTERPRETATION_20261129.md)。[独立复验](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/standards/gb30254_2024/stage_d_20261129/README.md)及[关键资源哈希](BASELINE.md)可用于交接。

## 2026-11-28 全设备候选整合

全设备分支 `88ba26d` 与主线 PR #50（`f872ee1`）的独立运行时、Qt 路由及批量一致性修复已整合。V6.10 模板为候选默认入口。暖通、风机、鼓风机和潜水泵沿用共享只读资源，按所选标准分别校验。当前状态见 [TASK_STATE.md](TASK_STATE.md)，最终 EXE、模板哈希、单台及批次结果见[最终 Windows 包的逐项验收记录](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/governance/ALL_STANDARDS_INTEGRATION_ACCEPTANCE_20261128.md)。

本轮隔离clone、分支codex/boiler-product-20261117，基于master ff071674；根checkout及设计worktree未修改。

Owner批准19列V6.7、统一被评价热效率、低热值生物质O设计输入；补充决定设计限定值>0、S可追加逐行来源标记。实现、测试、候选和限制见[锅炉实施记录](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/standards/gb24500_2020/PRODUCT_INTEGRATION_20261117.md)，资源哈希见[BASELINE](BASELINE.md)。QA-BOILER-001继续OPEN。

本轮只交付待独立验收候选；不自行合并、不提升SUPPORTED、不发布；有机热载体仍未开放，001未答边界不关闭。Phase8状态不变，不进入Phase9。

## 2026-11-25 通风机、鼓风机和潜水电泵候选核

交付三个标准、14个分类及原表派生资源，交集成使用共用评价入口。已确认业务与待决口径见[候选说明](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/standards/AIR_WATER_CANDIDATE_20261125.md)。QA-AIR-WATER-001 保持 OPEN，独立验收待执行。

## 2026-11-25 全设备候选

[统一审查看板](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/governance/ALL_STANDARDS_REVIEW_20261125.md) 汇总16个候选版本和未决分支；[交付记录](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/governance/ALL_STANDARDS_DELIVERY_20261125.md)列出统一模板、Windows包与实际验证范围。

## V6.9 至 V6.10 全设备复验

16个标准版本，统一候选含15张设备表。51行人工复验覆盖五族潜水泵、三台现场多联机铭牌及老设备边界。V6.8旧资料按原输入语义回读。[测试矩阵](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/governance/ALL_STANDARDS_TEST_MATRIX_20261125.md) · [工程验收和待决项](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/governance/ALL_STANDARDS_V69_VALIDATION_20261125.md)

Owner 后续确认 GB 19577 各通道先核全部三级底线再自动择优，GB 21454 表1小容量单冷采用双指标较低等级。最新统一模板为 V6.10，人工复验共70行。见[固定版本验证与包身份](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/governance/ALL_STANDARDS_V69_VALIDATION_20261125.md)。

## 2026-11-25 单台与批量输入纠错

16 项标准的混合输入工作簿中，32 个错误行可定位，另外 16 行正常判级。修正再导入，48 行均取得预期等级。界面逐键误输、错误焦点、单台及批次记录见[输入纠错复验](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/governance/INPUT_CORRECTION_20261125.md)。

## 2026-11-29 填报体验与异常值复核

下载副本按 15 张设备表统一样式、校验与保护，暖通性能系数、锅炉、电机、空压机和变压器增加按指标的核对提示。适用区间、设备分支和 Excel 实机证据见[验收记录](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/governance/INPUT_TEMPLATE_ACCEPTANCE_20261129.md)。

## 工厂现场试用

现场抽查时，设备长列表支持关键词，短选项可直接点选和清空。空压机比功率按性能表或检测报告取值，相关解释见 GB19153-005。批量下载模板在 15 张设备表冻结表头，数量单元格提示实际台数，部分按类别填写的列直接提示适用设备。Windows Excel 实测第 10004 行，15 张表的数量校验均拒绝 1.5、0、−1 并接受 3。原始模板、列地址、标准解释及等级比较沿用既有版本。

16 项标准的混合台账实测 10,000 条有效行（20,000 台）及 14 条错行，耗时 93.4 秒。Excel 原生保存后再导入，空压机和化工泵有效行分别得到 1 级、2 级。
