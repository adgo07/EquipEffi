# 无效代码与功能开关审计

整理至主线时，永磁电机的重复查表已由 PR #63 删除。本轮只迁移变压器离线构建器的一处无效读取。下方行号、计数及运行时间对应原审计提交。

审计基线为 EquipEffi `master` 的 `fbef48ad12aa45ad55378220ab35c580cdec376e`。清点 2,850 个跟踪文件，其中 589 个 Python 文件。删除两处结果无人读取的运算。当前源码可识别一项默认开启、仍可关闭的本地产品开关，以及一个已退出执行路径的历史 Excel 开关名称。Statsig 的门控、动态配置、实验和分层四类均未找到接入点。

## 01　无效代码

| 归属与基线位置 | 行为及处置 | 历史和复核依据 |
|---|---|---|
| 永磁电机兼容评价，`src/equipeffi/domain/evaluation/evaluators/motor.py:1083` | 删除异步起动与电梯用分支中赋给 `matched_row` 的查表。这个局部量没有读点；随后的 `_power_lookup` 在同一张表上调用同一纯谓词，逐等级处理结果、空值、边界与依据。保留评价器、三级查表和所有 trace。 | `a1643ed3` 已包含此行。PR #42 的电机盘点将兼容评价器列为 KEEP，PR #57、#59 也保留兼容路径。基线与修订版对同一案例的完整返回快照相同，行匹配次数从 68 降至 51。[历史盘点](MOTOR_HV_CORE_20261104.md) · [项目复核](PROJECT_AUDIT_20261202.md) |
| 变压器离线构建，`tools/build_transformer_v21_pack.py:388` | 删除 `row_cells = rows_by_number[row_number]`。循环正在遍历同一个内置字典的键，读取值后未使用，接下来调用的 `cell()` 自行按行列索引。 | PR #30 的 `6d23024b` 引入此读取。在冻结的 35 张表上用 Python 行事件计数，基线每次构建执行此行 589 次。冻结映射和工作簿均未修改，重新生成的包通过既有逐项相等检查。[冻结基线](../standards/gb20052_v21/GB20052_V21_FROZEN_BASELINE.md) · [构建复现测试](../../tests/unit/test_transformer_v21_pack.py) |

**保留的易误判项。** `domain/evaluation/device_evaluators.py` 导出兼容名称，`evaluators/motor.py:_legacy_helper` 使用名称字符串和 `getattr` 动态调用。静态检查还标出 `numeric_input.py:selection_changed` 的赋值和 `qt/app.py:show_startup_error` 内的局部对象。前者经 `nonlocal` 向同一输入框的另一个回调传值；后者在错误弹窗执行期间持有 QApplication 引用，涉及对象生命周期。三处均保留。

**本地 CPU 取样。** Windows、仓库 Python 3.12，预装入同一标准包，固定 55 kW、10 极、额定效率 95% 的异步起动永磁电机。用 `cProfile` 对单次调用计数，另用进程 CPU 时间做 7 组、每组 1,000 次评价。中位数由 218.75 降至 171.875 微秒/次；两轮范围分别为 171.875–328.125 和 156.25–218.75 微秒/次，有重叠。可靠的工作量差异为每次少 17 次行匹配。两轮均为 2 级，将完整结果的 `dataclasses.asdict` 用排序键 JSON 序列化后，SHA-256 同为 `aa62b79a28e81eb5c2b9be3504435199ac82445662205f2179c98b79cdf7b8fb`。实际部署的调用频率未知。

## 02　开关、配置、实验与分层

| 归属与候选 | 定义和调用位置（基线） | 已核实的值、成本与处理 |
|---|---|---|
| 产品装配，`EQUIPEFFI_ENABLE_MOTOR_CANDIDATE` | `composition.py:134` 读取环境。`create_standard_runtime` 在 265 行合并显式布尔入参，按 `_MOTOR_STANDARDS` 选择三项标准。CLI 的 `--motor-candidate` 可显式写 1，`--standard` 可按标准及别名选择；`tools/launch_ui_review.py` 也能打开它。[装配](../../src/equipeffi/composition.py) · [CLI](../../src/equipeffi/entrypoint.py) | 本机装配实测见下表。PR #37 将默认值改为 1，#50 维护按标准隔离，#58 确认默认全设备候选。显式 0 仍有不同输出。未设置环境变量时，用进程 CPU 时间测 7 组、每组 1,000,000 次独立读取，两次实验的中位数分别为 1.609 和 1.141 微秒/次。保留。 |
| Application / Qt / Excel，`reject_disabled_motor`、`capability.enabled`、`available` | `composition.py:263–318,378–414` 将装配结果传给 `StandardRuntime` 和批量服务；`workbook_evaluation_service.py:128,155` 保护禁用电机的工作簿；`presentation/qt/shell.py:114–138` 依据可用服务路由。 | 这些值随显式标准选择、服务可用性和本地开关变化。环境读取发生在构建运行时时；批量保护使用保存的布尔值。在生产端每次工作簿的独立 CPU 开销未知。保留。[批量隔离回归](../../tests/test_batch_workbook_isolation.py) · [开关兼容回归](../../tests/test_motor_product_flow.py) |
| 历史 Excel 试验旁路，`EQUIPEFFI_ENABLE_EXCEL_ADAPTER` | 历史实施记录第 41、320 行。当前 `src`、`tools`、`scripts`、`tests` 中均无读取或写入。 | 已退出执行路径，当前源码对此变量的读取次数为零。保留历史记录。正式 Excel 能力有独立装配与输入契约。[历史处置](../08_实施完成度与下一步计划_以V4为基准.md) |
| 业务域与工作簿中的相似命名 | `domain/devices/extended/air_water.py:_flag` 读取吸入方式、扩散筒等设备资料；`domain/evaluation/elimination.py` 的 `matching_status` 决定目录记录是否参与匹配；`EQUIPEFFI_SHEET_CONTRACT_*`、`EQUIPEFFI_TEMPLATE_*` 为按标准/版本选择的工作簿契约标识。 | 归属设备数据、匹配策略或文件兼容。其变化影响判级输入或工作簿识别，保留。 |
| 诊断与开发工具配置 | `entrypoint.py:107,120` 的 `EQUIPEFFI_STATUS_DATA_DIR`、外部证据与模板定位变量、构建输出位置及平台路径环境变量。 | 按运行环境选择路径，保留。 |

| `create_standard_runtime(with_persistence=False)` 装配情景 | 可用且启用的标准数 | `reject_disabled_motor` | 环境读取函数调用次数 |
|---|---:|---|---:|
| 环境变量未设置 | 16 | False | 1 |
| 显式 0 | 13 | True | 1 |
| 显式 1 | 16 | False | 1 |
| 环境为 0，显式选 GB 18613 | 1 | False | 0 |

**数据来源。** 在固定提交上通过 `git grep` 检查 SDK 名、服务域名、门控、配置、实验、分层的常见读接口与配置项前缀，检查 `pyproject.toml`、工作流、打包入口和 Git 历史；再从环境读取、CLI 覆盖、标准枚举/别名、工作簿与 Qt 消费端双向追踪。源码的核心依赖列表为空，桌面和工具依赖中也没有 Statsig。三个已验证 origin 的本地仓库快照中均未检出上述两个环境键的字面引用：ECQuota-Insight `6d5617ae`、GHGTOOL `2e525fa3`、Qingzhou-contracts `829853a9`。补查 GitHub 默认分支代码索引也均返回零条，其中两个业务仓的 API 标记为不完整。未接入本次审计的部署脚本仍可能从仓库外设置环境。

本次可调用数据源没有 Slack 会话、Statsig 控制台、生产暴露事件或生产 CPU 剖析。生产取值、用户覆盖率及 CPU/日均记为**未知**。现有 QA-AUD-042 记录的是工作簿整批耗时与内存，不能分摊到这项开关。未据此删除仍支持显式关闭的判断，也未把工作站微基准外推为生产节省。[历史性能记录](../../QA_BACKLOG.md)

**验证。** 从干净基线比较两处数据流，运行 `tests.unit.test_device_evaluator_matrix`、`tests.unit.test_transformer_v21_pack`、`tests.unit.test_entrypoint`、`tests.test_batch_workbook_isolation`、`tests.test_motor_product_flow` 共 286 项，全部通过，失败、错误、跳过均为 0。涵盖三档依据、缺失/空白、表界、构建复现、开关关闭及显式标准选择。相关 GB 30253、GB 20052 的标准解释沿用既有台账；本任务不涉及中央公共 Contract。中央锁为 `ee5feb0cc34dbd99790500fadd0c4c932e202a20`。
