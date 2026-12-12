# 16 项标准复核与结果表回填检查

基线为 EquipEffi `ec0d2d5d22230caac13d5cce8101298b9e932b3d`。依据 [V1_SCOPE.md](V1_SCOPE.md) 的 2026-12-04 范围，清水泵与石化泵共用一项标准。除工业锅炉为测试支持外，其他 15 项为正式支持，均限已接入分支。没有调整支持状态或发布版本。

## 企业修订资料后再次评价

[回归测试](tests/test_missing_indicator_reimport.py) 用 V6.10 生成一份混合工作簿，先核对每行原等级，再清空下表所列指标，保留原计算输出并重新评价。每项选一个分支，均不提供可替代该指标的其他输入。变压器仍有空载损耗，多联机仍有另一项性能指标。这类不完整资料尤其容易被误认为证据齐全。

下列测试模块均位于 `tests/`，省略 `test_` 和 `.py`。表中最后一列列出既有算法复核依据。样例等级只用作软件回归，不能替代标准原文、已核验表格和 Approved Golden。

| 标准 | 回填时清空 | 另查的算法分支和测试模块 |
|---|---|---|
| GB 19762—2025 | 清水泵效率 | 清水、石化泵的边界与批准案例，`unit/test_phase3_golden_and_boundaries.py`、`inspection_pump_fan_samples` |
| GB 20052—2024 | 负载损耗 | 冻结表逐行路由，`legacy_standards_application_sources` |
| GB 18613—2020 | 额定效率 | 各功率、极数及转速组，`motor_standard_oracles` |
| GB 30254—2024 | 额定效率 | 高压六表各功率、极数，`motor_standard_oracles` |
| GB 30253—2024 | 额定效率 | 永磁电机 29 表与争议边界的既有决定，`motor_standard_oracles` |
| GB 19153—2019 | 比功率 | 源表限值、空档及表格坐标，`legacy_standards_application_sources` |
| GB 24500—2020 | 热效率 | 水介质低热值生物质设计限定值和回读来源，`boiler_product`。QA-BOILER-001 和 EQP-STD-GB24500-001 涉及的有机热载体未开放 |
| GB 19761—2020 | 风机效率 | 压力系数边界、轴流轮毂比，`fan_blower_standard_oracles` |
| GB 28381—2026 | 多变效率 | 源表端点、无表值点及压力换算，`fan_blower_standard_oracles` |
| GB 32030—2022 | 电泵机组效率 | 源表逐行、逐单元核对，`gb32030_source_workbook_application` |
| GB/T 36561—2018 | 用电量 | 仅第七章，表 8～12 及修正，`climate_furnace_standard_rules` |
| GB 19576—2019 | SEER | 普通型静压、水冷容量边界，`climate_furnace_standard_rules` |
| GB 37479—2019 | EER | 表 1、2 边界及修约，`climate_furnace_standard_rules` |
| GB 21454—2021 | APF | 表 1～4，`climate_furnace_standard_rules` |
| GB 29541—2013 | COP | 低温型分支，`climate_furnace_standard_rules` |
| GB 19577—2024 | 标示指标 | 表 1～8 及表 6 排除工况，`climate_furnace_standard_rules` |

## 如何解读本次结果

修订后的 16 行没有一行沿用旧等级，执行失败 0 行。空压机和工业锅炉共 2 行报“输入错误”，须补齐必填指标后再导入。其余 14 行中，12 行为“无法判定”，离心通风机为“资料不足”，热泵热水机为“无法评价”。三类提示的分项合计与结果表一致。这些设备均缺少可比依据，统计时不能把它们列入未达标设备，也不能按旧等级继续计入达标台数。

另一个容易误读的情况是本次低热值生物质样例。按 EQP-STD-GB24500-001 已确认的水介质处理口径，热效率 88% 达到表列 1 级门槛，却低于 90% 的设计限定值。管理人员应同时核对设计值及自动备注。属于测试支持的工业锅炉仍需单独复核。

## 平台预检查与限制

中央锁定 SHA 为 `ee5feb0cc34dbd99790500fadd0c4c932e202a20`，Architecture V2.1 和 Numeric Contract v1 均为 FROZEN。有效数值配置必须保持稳定，展示修约不得回流为业务比较值。仅通过 Application 运行已有计算并检查输出，未见需要变更中央契约的冲突。沿用 [标准问题台账](STANDARD_ISSUES_REGISTER.md) 及 QA-BASIC-INPUT-001 已登记口径，没有新增标准解释或修订业务真值。

## 验证记录

Windows、Python 3.12.14、Qt offscreen。新增回填场景 1 项通过，失败、错误、跳过均为 0。表内既有 8 个测试模块首次执行 69 项，67 通过、0 失败、2 错误、0 跳过。运行期间标准搜索函数及调用页发生修改，锅炉和暖通两项 Qt 测试在旧进程中导入 `standard_search_key` 时报错。以新进程单独复跑这两项，2 通过、0 失败、0 错误、0 跳过。上述 70 个独立测试均已执行。未逐页复校标准原件，未在 Excel 客户端进行人工操作，未单独测试性能或安装包。
