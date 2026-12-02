# EquipEffi 交接

## 仓库精简

已确认退役的早期变压器占位、旧注册表和指标引擎、仅测试使用的配置占位及旧校对工具已移除。当前 Qt、历史模板、标准包和 Golden 继续使用既有入口。配置版本核对转至桌面实际使用的构建信息接口。当前正式版本和候选功能见 [README](README.md)，各标准验收范围见 [V1_SCOPE](V1_SCOPE.md)。

## 风机基础参数判级

GB 19761 离心通风机可由同点资料推导压缩性修正系数、进口滞止密度；GB 28381—2026 六类鼓风机可由同点能量头、质量流量或功率与实际流量计算适用指标。新版下载布局为 v6.10-guided.v3，沿用各历史版本的指标直填和批量读取。详见[取数清单和算例](docs/governance/basic_parameter_review/fan_blower_field_evidence.md)。

## GB 32030 五族案例与供电、轴承校验

`gb32030-2022.v10` 校验小型泵表内资料基值及独立混流泵表列供电条件，修正资料电机保证值路径的表资源追溯。案例输入、预期等级、限值、所需证据及复现命令见[五族案例目录](docs/standards/gb32030_2022/TEST_CASES_20261201.md)。QY 算例区分型号标记的规定参数、表外选型及保证点符合性。问题记录为 `QA-EXT-SMALL-PUMP-005`、`QA-EXT-MIXED-PUMP-002`。

## GB 32030 表内点及型号一致性

`gb32030-2022.v9` 修正污水污物泵两种附录 A 入口的原表适用性校验。独立混流泵使用资料基值时也会核对可解析型号所指的结构、功率及规定工况。复现和回归见 [QA_BACKLOG.md](QA_BACKLOG.md) 中的 `QA-EXT-SEWAGE-PUMP-001`、`QA-EXT-MIXED-PUMP-001`。

## GB 32030 五族引用链接入

`gb32030-2022.v8` 以 master `51772948` 为源基线。五个产品族可分别查产品原表并按适用公式和容差判级。井用可独立输入电机铭牌型号，读取表1与表4～7。新导出 V6.10 布局 v2 复用已有的电机、流量、扬程等列并识别 v1 历史输入。[各族原表、适用条件和算例](docs/standards/gb32030_2022/REFERENCE_COVERAGE_20261201.md)

## GB 32030 小型潜水电泵半内装修正

QA-EXT-SMALL-PUMP-004 增补三相干式 QXB／QB 通过附录 A 精确点求规定机组效率，半内装修正按 GB/T 25409—2025 §4.3.3 b) 扣减5个百分点。与表内基本参数同坐标的 B 型号或“其他”无型号行可以使用已有资料的规定机组效率。规则版本 `gb32030-2022.v7`。原页、计算边界及复算见[附录 A 取值范围](docs/standards/gb32030_2022/GBT25409_2025_ANNEX_A_POINTS.md)。

## 2026-12-01 候选版兼容与交付

本轮从 `508905c` 修复 QA-CANDIDATE-20261201。候选的 EXE、ZIP 和实窗结果用同一构建号与 SHA-256 核对；对应文件摘要和实际 CI 结果在本次 PR 验收记录中。正式发行版本仍为 v0.2.1。历史 `V6.10` 工作簿可按原布局读取，新下载布局版本随输入写入批次。标准范围仍见 [V1_SCOPE](V1_SCOPE.md)。

## 全部16项的铭牌与可选计算入口

在 `93d5c65` 上复核全部标准，恢复轴流轮毂比直填，补充离心风机和三类电机的同点效率换算，并修正暖通、热处理表单切换时的资料保留。Excel 通过表头识别新增可选输入。逐项依据与例外见[16项填报矩阵](docs/governance/basic_parameter_review/README.md)。

## 其余12项标准的基础参数复核

接续 `de9461c`。五项暖通、透平鼓风机和工业锅炉调整了填报方式；三类电机、变压器及空压机保留有依据的资料字段。Excel 新字段追加在原列之后。历史模板依其表头读取，记录保留生成时的算法版本。[各标准处理与依据](docs/governance/basic_parameter_review/README.md#其余12项标准的处理结果)

## 基础参数推导

在16项标准审查提交 `b91a439` 上接入风机、潜水电泵与热处理基础参数，并补充离心泵同点取值提示。单台与批量采用同一计算器，新下载模板和历史版 V6.10 按实际列头识别。[实施范围与逐项依据](docs/governance/basic_parameter_review/README.md#本轮已接入的基础输入)

## 2026-11-30 六项标准独立验收

本轮从 c7dfe3a 核查 D01～D19。六项独立验收通过，交付代码 ceecb49 已核同一 Windows 候选包。唯一业务修复是热处理等外结果结构化标识；历史记录沿用保存的快照。[六项 Stage D 总验收](docs/governance/stage_d_final_six/README.md)。

## PR #52 后判级规则与六项独立验收

D01～D19 已按三个优先级冻结。当前 4 项正式支持，12 项已实现。六项标准本轮完成已列范围的独立复核，详见[D01～D19 实施与验收](docs/governance/GRADING_DECISIONS_IMPLEMENTATION_AFTER_52.md)及[逐标准记录](docs/governance/stage_d_after_pr52/CURRENT_SOURCE.md)。

## 2026-11-29 额定值评价与高压工作制提示

高压电机按额定效率给出等级；连续工作制适用范围在 Qt 和 V6.10 下载副本中提示。冷水机组的每个适用指标均取额定值，以前的两值数据可继续导入。适用性和取值分别记录在[高压电机口径](docs/standards/gb30254_2024/OWNER_INTERPRETATION_20261129.md)和[冷水机组口径](docs/standards/gb19577_2024/OWNER_INTERPRETATION_20261129.md)。[独立复验](docs/standards/gb30254_2024/stage_d_20261129/README.md)及[关键资源哈希](BASELINE.md)可用于交接。

## 2026-11-28 全设备候选整合

全设备分支 `88ba26d` 与主线 PR #50（`f872ee1`）的独立运行时、Qt 路由及批量一致性修复已整合。V6.10 模板为候选默认入口。暖通、风机、鼓风机和潜水泵沿用共享只读资源，按所选标准分别校验。当前状态见 [TASK_STATE.md](TASK_STATE.md)，最终 EXE、模板哈希、单台及批次结果见[最终 Windows 包的逐项验收记录](docs/governance/ALL_STANDARDS_INTEGRATION_ACCEPTANCE_20261128.md)。

本轮隔离clone、分支codex/boiler-product-20261117，基于master ff071674；根checkout及设计worktree未修改。

Owner批准19列V6.7、统一被评价热效率、低热值生物质O设计输入；补充决定设计限定值>0、S可追加逐行来源标记。实现、测试、候选和限制见[锅炉实施记录](docs/standards/gb24500_2020/PRODUCT_INTEGRATION_20261117.md)，资源哈希见[BASELINE](BASELINE.md)。QA-BOILER-001继续OPEN。

本轮只交付待独立验收候选；不自行合并、不提升SUPPORTED、不发布；有机热载体仍未开放，001未答边界不关闭。Phase8状态不变，不进入Phase9。

## 2026-11-25 通风机、鼓风机和潜水电泵候选核

交付三个标准、14个分类及原表派生资源，交集成使用共用评价入口。已确认业务与待决口径见[候选说明](docs/standards/AIR_WATER_CANDIDATE_20261125.md)。QA-AIR-WATER-001 保持 OPEN，独立验收待执行。

## 2026-11-25 全设备候选

[统一审查看板](docs/governance/ALL_STANDARDS_REVIEW_20261125.md) 汇总16个候选版本和未决分支；[交付记录](docs/governance/ALL_STANDARDS_DELIVERY_20261125.md)列出统一模板、Windows包与实际验证范围。

## V6.9 至 V6.10 全设备复验

16个标准版本，统一候选含15张设备表。51行人工复验覆盖五族潜水泵、三台现场多联机铭牌及老设备边界。V6.8旧资料按原输入语义回读。[测试矩阵](docs/governance/ALL_STANDARDS_TEST_MATRIX_20261125.md) · [工程验收和待决项](docs/governance/ALL_STANDARDS_V69_VALIDATION_20261125.md)

Owner 后续确认 GB 19577 各通道先核全部三级底线再自动择优，GB 21454 表1小容量单冷采用双指标较低等级。最新统一模板为 V6.10，人工复验共70行。见[固定版本验证与包身份](docs/governance/ALL_STANDARDS_V69_VALIDATION_20261125.md)。

## 2026-11-25 单台与批量输入纠错

16 项标准的混合输入工作簿中，32 个错误行可定位，另外 16 行正常判级。修正再导入，48 行均取得预期等级。界面逐键误输、错误焦点、单台及批次记录见[输入纠错复验](docs/governance/INPUT_CORRECTION_20261125.md)。

## 2026-11-29 填报体验与异常值复核

下载副本按 15 张设备表统一样式、校验与保护，暖通性能系数、锅炉、电机、空压机和变压器增加按指标的核对提示。适用区间、设备分支和 Excel 实机证据见[验收记录](docs/governance/INPUT_TEMPLATE_ACCEPTANCE_20261129.md)。

## 工厂现场试用

现场抽查时，设备长列表支持关键词，短选项可直接点选和清空。空压机比功率按性能表或检测报告取值，相关解释见 GB19153-005。批量下载模板在 15 张设备表冻结表头，数量单元格提示实际台数，部分按类别填写的列直接提示适用设备。Windows Excel 实测第 10004 行，15 张表的数量校验均拒绝 1.5、0、−1 并接受 3。原始模板、列地址、标准解释及等级比较沿用既有版本。

16 项标准的混合台账实测 10,000 条有效行（20,000 台）及 14 条错行，耗时 93.4 秒。Excel 原生保存后再导入，空压机和化工泵有效行分别得到 1 级、2 级。
