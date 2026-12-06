# EquipEffi 代码结构清理执行记录

## 基线与预检查

- EquipEffi 基线为 `adgo07/EquipEffi` 的 `master`，提交 `22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9`。执行分支为 `refactor/compat-archive`。
- 中央仓为 `adgo07/Qingzhou-contracts`。已核对 origin、`docs/GUIDE_INDEX.md` 和本仓锁定提交 `ee5feb0cc34dbd99790500fadd0c4c932e202a20`。本任务不涉及中央公共 Contract 的语义变更。既有 Architecture V2.1 依赖方向以及 Numeric v1 的原精度比较继续适用，未发现需调整中央 Contract 的冲突。
- 标准台账中现有的 D01～D19 软件决定继续适用。此次测试迁移沿用各正式产品入口的判级、输入校验与来源追溯，没有新增标准问题编号或改变既有解释。

## 评价引擎与回归

生产装配中旧工厂仅供 GB 19762 的清水和石油化工离心泵使用。退役其余 14 个工厂及八个旧评价模块。两个离心泵计算器继续使用同一正式计算链，直接导入共用函数，退出反向聚合门面。用当前公开 Application 入口验证生产仍承诺的行为。旧套件可按基线 SHA 从 Git 恢复，例如 `git show 22d902e:tests/unit/test_device_evaluator_matrix.py`。

在基线按 Python 导入、补丁和版本指纹路径筛得 14 个测试文件、9,307 行。去掉仅在版本清单里引用一个聚合路径的整个服务完整性文件后为 8,616 行，接近审查估算的 8,700 行。此数字是文件范围，还包含 Golden、泵计算和历史验证，并非可删代码行数。最大的矩阵由 5,294 行、245 个测试方法改为 847 行、38 个泵测试方法，其中 36 个方法沿用旧矩阵的泵断言，2 个合并原跨设备的示例、来源和空输入检查。其余跨设备矩阵方法依下表处理。

| 业务边界 | 保留或迁移的证据 | 随旧实现退役的断言 |
| --- | --- | --- |
| GB 19762 清水与化工离心泵 | `test_centrifugal_pump_lookups` 保留对流量、比转速、级数、单双吸、计算量和标准表追溯的验证。保留 Approved Golden、Numeric Profile、Phase 3/5/7 和批量一致性验证。 | 跨设备烟测里已退役的非泵分支。 |
| GB 19761 风机与 GB 28381 鼓风机 | `test_fan_blower_standard_oracles` 保留正式表行、公式与适用边界，迁入离心风机 ψ=0.25/0.95 和轴流轮毂比 0.30 的表格坐标与精确阈值。`test_air_water_version_isolation` 验证 2012 几何字段不能代替 2026 流量资料。 | 2012 旧评价器、旧行 ID／私有条件谓词、旧评价器伪造版次探测。 |
| GB 32030 潜水电泵 | `test_submersible_standard_application` 保留正式表档闭开区间、破折号与限值。`test_small_pump_annex_a`、`test_well_pump_product_points` 等保留附录、供证和缺项路径。 | 旧小泵附录读取器的 2010 查表和旧潜水泵评价器的中间结构；产品仍检查引用版次。 |
| GB 18613、GB 30254、GB 30253 电动机 | `test_motor_standard_oracles`、`test_motor_pmsm_core` 保留正式全表、区间、无指标与缺失角的验证。`test_device_type_routing` 和 `test_domain_evaluation_candidates` 迁移 GB 18613 全精度 0.14 kW 插值、表号及无效旧字段场景。 | 已移除适配器与旧电机的结果形状、旧 PMSM 手改包内的存疑标记和旧表号推断；正式包的签名、固定来源和拒绝篡改验证仍保留。 |
| GB 24500 锅炉与 GB 19153 压缩机 | `test_boiler_core` 保留 79 个标准值及相邻点，`test_compressor_core` 保留正式源表分支、缺项与数值边界。迁移锅炉限定值和来源检查到 `test_boiler_product`。 | 旧压缩机和锅炉评价器的候选行内部结构，以及从旧包改值后比较两套结果的检查。 |
| 暖通与热处理炉 | `test_climate_furnace_standard_rules`、`test_chiller_automatic_channels` 与 `test_furnace_chapter7` 保留现行分支和来源。迁入 GB 19577 水冷 300/300.01 kW 的跨档证据，GB 21454 双指标、位数门槛、来源和提前退出的验证走正式服务。 | 旧的合成表/通道和依赖旧结构的 `lookups`、比较器、候选列表断言。 |
| 通用数据与读写 | 保留标准包随包分发、淘汰匹配条件、范围与 Decimal 防外推；保留新版结果证据与工作簿回读覆盖。 | 仅面向已删除工厂的注册表形状、工厂的伪造包接口与跨设备旧结果格式。 |

测试减量依据是设备公开入口是否还承诺该行为，以及独立标准证据是否已有等价或更强覆盖。行数只用于核对变更范围。设备之间的输入、来源和判级有实质差异，保留各设备自己的正式构造与断言。全量测试目录调整会同时改变 CI 发现、夹具相对路径和源码证据路径，与本轮 evaluator 退役的验证目标无关。

## 批量编排与工作簿

- 正式批量入口统一为 `WorkbookEvaluationService`。删除只由测试和工具实例化的 `PumpBatchEvaluationService`、`BatchWorkbookService` 外壳及独立的 `PumpResultWorkbookWriter`。正式入口仍使用离心泵逐行评价与共享 OOXML 辅助函数。离心泵 Golden 批量验证迁到正式装配，继续覆盖输入保护、精度、结果写回和身份识别。
- V6.10 作为当前空白模板下载版，V6.9 继续接受导入。九个旧模板（V6-20261005 至 V6.8）及其历史构建脚本可从 `22d902e` 恢复。Owner 源模板保存在 `specs/`。受保护的既有历史记录仍按历史快照只读展示。
- 实测九个旧模板的预检和评价均拒绝。V6.9、V6.10 各输入两台 1 级设备，成功导入、另存并回读，输入文件 SHA 保持一致。以六个历史源码提交生成真实的 V6.10 填报版 v1–v6，每版填入两台泵；当前服务均成功评价、写出，并回读 V6.10 批次。各填报版的生成提交依次为 `ad56d0f`、`049af90`、`74b8090`、`1e4c9b7`、`7fde00d`、`cbc57be`。

## 服务共用逻辑（C3）

| 方法 | 比较结果与处理 |
| --- | --- |
| `snapshot_value` | 电机、变压器、锅炉和压缩机的递归转换顺序及返回一致，PMSM 复用电机函数。将四份实现收敛到 `application.lifecycle.snapshot_value`。Decimal 保留字符串精度，dataclass、Mapping、tuple/list 的转换规则保持一致。批量服务直接取用该函数，解除对变压器模块的转换依赖。 |
| `as_snapshot` | 变压器会从结果快照移除 `invalid_fields`，其他三个显式保留；日期格式和可固化标记同构。维持各设备快照构造，避免更改历史详情读取的键。 |
| `finalizable` | 四个设备目前都允许 `SUCCESS`、`OUT_OF_STANDARD_SCOPE`、`INSUFFICIENT_DATA`。这是各设备结果契约的业务状态判断，继续由相应契约声明。 |
| `analyze_and_record` | 相似的三段状态处理后，各设备写入不同记录标识、规则版本、引用字段和来源；变压器的部分值固定于 GB 20052 V2.1，电机按 LV/HV/PMSM 选择规则源。设备服务继续负责构造各自快照和返回具体 Outcome。 |

批量壳层的合并解决了实际重复入口。泵服务内部和常规装配目前仍具有各自稳定入口；拆文件会影响直接引用、版本指纹和测试路径。本次围绕依赖消除收敛，保持正式设备服务的边界。

## 防御分支与 Qt 页面（C6、C7）

- 批次后台线程的完成信号先释放页面对 worker/thread 的引用，再发 `background_idle`。窗口收到后经 `QTimer.singleShot(0, self.close)` 退出，避开信号处理过程中的对象销毁重入。`test_main_window_close_is_deferred_until_worker_thread_finishes` 专门验证用户提前关闭窗口的行为，保留两端各自承担的职责。
- 历史记录可能缺少新版基准、位置、设备编号或模板版次。记录展示继续从不可变快照读取，空字段保留明确提示，回读无需重新评价。保护见 `test_legacy_record_without_basis_fields_degrades_gracefully` 与 `test_reopen_never_calls_the_evaluator`。Workbook 服务的可选 reader 能力也有注入适配器调用；此次保留这些接口边界，未批量移除 `getattr`。
- 单台分析页的同名方法对应不同输入契约、动态字段和结果渲染。例如泵类别决定级数与单双吸锁定，变压器控制电压与阻抗，电机根据标准和类别调度。此次保留页面职责。批量页的后台生命周期与记录页的历史快照展示各有回归，单文件长度不构成移动实现的条件。`ReadableDetail` 仍供记录页展示可复制的详情。

## 文档、标准资料与开发工具

- 完整历史资料以 `22d902e` 的 `docs/` 树归档到 Git 之外，覆盖 2,292 个历史文件、232,002,569 字节，逐个核对原件。固定提交仍可恢复历史材料。
- 活跃标准映射和数据入口为 [标准档案](specs/equipment_efficiency/source_standards/README.md)。独立回归样本入口为 [独立回归输入与对照](tests/fixtures/source_evidence/README.md)。迁移的 56 份标准或测试源资产共 2,644,497 字节，与历史 Git blob 逐个比对一致。变压器冻结映射和工作簿同时保留，内容逐字节一致。六个标准包构建器与两个衍生脚本在没有旧 `docs/` 的副本中重新运行，输出值与基线一致。
- 归档 17 个历史取证、一次性补录和校对工具，共 2,417 行。移除六个仅验证一次性页码补录的旧测试文件，共 229 行。另归档 V6～V6.10 的 11 个模板构建脚本和旧工作表对照工具，保留当前模板校验器。正式装配的 Qt 截图入口、保留人工校对意见、发布检查、可重现的数据重建和容量检查继续在 [开发与复核工具](tools/README.md) 提供。

## 验证记录

- evaluator、公开 Application 和受保护泵回归合计 211 项通过。两组各 29 条泵样例的 Golden 或单台／批量一致性通过。
- V6.10 泵模板字典及业务契约 36 项通过。正式 Qt 工具生命周期 6 项通过。新旧四份快照转换在同一嵌套数值与映射样本上逐实现比对一致。工作簿版本实测见上文。
