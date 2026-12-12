# Windows V1 产品范围

## 2026-12-04 全设备产品范围

Owner 将已登记的全部 17 个设备 Profile 纳入 Windows 下一版本的产品范围（`scope_status = IN_V1`）。清水与石化离心泵共用一个标准版本，共 16 项，默认可从 Qt 单台分析及 Excel 批量评价使用。当前候选下载 V6.10，仅导入 V6.9 和 V6.10。旧版本迁移见[项目首页](README.md#windows-安装与运行)。

| 产品范围 | 软件支持 | 当前标准与设备 |
|---|---|---|
| IN_V1 | 正式支持（SUPPORTED） | GB 19762—2025 清水及石化离心泵、GB 20052—2024 变压器、GB 18613—2020 电动机、GB 30254—2024 高压电机、GB 19761—2020 通风机、GB 28381—2026 鼓风机、GB 32030—2022 潜水电泵、GB 19577—2024 热泵和冷水机组、GB 21454—2021 多联机、GB/T 36561—2018 热处理第七章、GB 30253—2024 永磁同步电动机、GB 19153—2019 容积式空气压缩机、GB 19576—2019 单元式空调机、GB 37479—2019 风管送风式和全新风机组、GB 29541—2013 热泵热水机 |
| IN_V1 | 测试支持（IMPLEMENTED） | GB 24500—2020 工业锅炉（水介质已核验，有机热载体待独立验收） |

15 项正式支持，1 项测试支持。空压机按有效比功率评价。工业锅炉新增[有机热载体两条路径](BOILER_ORGANIC.md)，原有子类证据和限制见[六项标准独立验收](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/governance/stage_d_remaining_six/README.md)。各标准沿用已确认的资料、分支和限值。鼓风机按新版 GB 28381—2026 评价，2012 版留作历史归档。已发布 v0.2.1 的能力见下方发布记录。

## 2026-11-30 六项标准独立验收

当前未发布 Windows 候选可独立装配 16 项。既有四项正式支持（离心泵、变压器、低压和高压电机），本次通风机、潜水电泵、鼓风机、冷水机组、多联机、热处理第七章的已接入资料评价分支通过独立验收，合计 10 项 `SUPPORTED`。永磁同步电动机、容积式空气压缩机、工业锅炉、单元式空调机、风管送风式和全新风机组、热泵热水机六项保留 `IMPLEMENTED`。子范围和保守边界见[六项 Stage D 总验收](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/governance/stage_d_final_six/README.md)。已发布版本沿用原范围。

## 2026-11-29 高压电机独立验收通过

Windows 候选覆盖 16 项标准版本。离心泵、变压器、GB 18613 电动机和 GB 30254 高压电机共 4 项为 `SUPPORTED`，其余 12 项为 `IMPLEMENTED`。高压按六表在额定资料下给出指标等级，连续工作制以适用范围提示告知用户。已发布版本沿用原范围。[Stage D 独立验收](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/standards/gb30254_2024/stage_d_20261129/README.md)

## 2026-11-28 全设备统一审看候选

Owner 授权完善全软件涉及标准。Windows 候选覆盖 16 个标准版本，均可独立装配。离心泵、变压器和 GB 18613 电动机沿用已批准的 `SUPPORTED` 状态。高压电机、永磁同步电机、空压机、工业锅炉及九项扩展标准的已接通分支为 `IMPLEMENTED`，待正式支持验收。鼓风机仅接通 GB 28381—2026，GB/T 36561—2018 仅接通第七章及其直接相关内容。Qt 与 V6.10 统一模板调用同一套候选计算。逐标准分支和待决事项见[统一审查看板](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/governance/ALL_STANDARDS_REVIEW_20261125.md)。正式发布沿用既有版本。

## 2026-11-17：锅炉Stage C候选实施（19列最终方案）

Owner已批准统一工业锅炉A:S共19列（覆盖PR48旧25列稿）：F显式类别含形态/燃烧方式/冷凝基准，G燃料，H对应额定容量，I额定压力，J低位热值，K挥发分，L唯一被评价热效率；M:O等级限值，P结论，Q照片，R用户备注，S自动备注。低热值生物质O条件作为设计限定值输入，其余分支输出；禁止残留输出充当输入。详见本轮[实施记录](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/standards/gb24500_2020/PRODUCT_INTEGRATION_20261117.md)。

已接入固定式水介质蒸汽/热水已确认分支、共享Application/Qt/Record及V6.7批量；当前为IMPLEMENTED候选，Windows交付与最终验证见实施记录；有机热载体未开放，混烧合法无法判定。001已答口径及002保持，不改主映射/源表/Approved Golden/中央锁/migrations，不提升SUPPORTED、不合并或发布。QA-BOILER-001继续OPEN。


## 锅炉Stage B设计授权（2026-11-17）

前置空压机PR #46已完成本轮工程复核与小修，最终Head987e9562完整Windows CI通过，合并为66df7126。空压机仍为IMPLEMENTED/正式POST_V1；原生环境及正式支持验收继续见QA-COMP-001，本轮未发布。

Owner要求完成空压机PR #46验收后设计锅炉，并明确有机热载体未决组合本轮保留待定，只设计已确认分支。[锅炉接入设计](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/standards/gb24500_2020/INTEGRATION_DESIGN.md)提出水介质蒸汽/热水、表1～4、低热值生物质已批准处理及电加热97%限定值方案。输入及V6.7的25列方案待确认；锅炉正式POST_V1与运行时支持状态不变，未开放产品入口。本授权为设计，未进入Stage C或正式发布。

## 本轮授权候选：空压机Stage C（2026-11-12启动）

Owner已批准空压机D01直接等级、D02=A及18列Excel，并授权Stage B出口后继续Stage C。[设计](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/standards/gb19153_2019/INTEGRATION_DESIGN.md)出口完成，候选核心及Application/Qt/Record/V6.6批量已实现，候选成熟度IMPLEMENTED（容量保护及批量持久化、原生包状态/资源已验证；测试/CI与实际GUI内容交互NOT_RUN边界统一见实施记录）；正式发布scope仍POST_V1，不提升SUPPORTED，不正式发布。

## 本轮授权候选：永磁同步电动机产品接入（2026-11-11）

未发布候选加入GB30253五个显式分支，状态为 `IMPLEMENTED / 已实现，待验收`。延续高压GB30254的候选状态及GB18613既有支持投影。共享电动机页面及同一批量工作表，候选默认V6.5 / `motor-input.v5`；旧V6至V6.4按各自契约，V6.2保留实测/kV语义。正式发布仍为v0.2.1，发布范围按下文记录。原有永磁 `POST_V1` 描述指正式范围，候选本轮开发成熟度为 `IMPLEMENTED`。证据及独立验收限制见[永磁接入实施记录](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/standards/gb30253_2024/PRODUCT_INTEGRATION_20261111.md)。

## 本轮授权候选：高压电机产品接入（2026-11-10）

Owner明确授权在未发布候选中接GB30254产品闭环，高压类别实际可操作且标`IMPLEMENTED / 已实现，待验收`；这不是SUPPORTED决定，不改变正式v0.2.1发布范围。复用已有六表候选内核，新增共享Application、标准库、Qt/Record及V6.4 / motor-input.v4同核批量。新开发候选默认下载V6.4；旧V6/V6.1/V6.2/V6.3保持原契约兼容，V6.2继续实测/kV口径。永磁仍未开放。本轮不发布、不合并、不改锁或数据库，独立验收及已验证范围见[实施方案](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/standards/gb30254_2024/PRODUCT_INTEGRATION_20261110.md)。以下2026-11-03及更早范围为历史事实，不覆盖本节授权。

## 历史主线与候选（2026-11-03）

PR #37—#40已合并，源码基线为 `e596ee33546ce340b01e0bb83a76c5fd6d782c6c`。Owner授权从最新主线构建并验证三设备Windows候选，暂不正式发布。下方2026-10-27/29的未合并、实施目标等文字作为历史证据保留，不覆盖本节。

|能力|最新主线／本轮未发布候选|正式发布v0.2.1|
|---|---|---|
|GB19762清水及石化离心泵|默认开放，SUPPORTED|默认开放，SUPPORTED|
|GB20052变压器|默认开放，沿用已授权SUPPORTED配置|默认开放，IMPLEMENTED|
|GB18613电动机|默认开放，沿用已授权SUPPORTED配置|候选IMPLEMENTED，正式入口关闭|
|默认工作簿|V6.3；电机额定效率、额定电压V|V6.1|
|高压／永磁电机|Stage B设计，未开放|未开放|

V6/V6.1/V6.2继续按其原始契约读取，V6.2保留实测/kV语义；历史Record不重算。本轮不再次提升支持状态，不扩大标准范围。验证结果与包身份见[收口记录](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/governance/THREE_DEVICE_CANDIDATE_20261103.md)。

## 历史授权与执行证据

## 2026-10-29 当前输入修订及设计授权

PR37、PR38已合并；PR39已确认高压GB30254和永磁GB30253映射，其中GB30253-003仍为PROVISIONAL项目解释。Owner本轮授权修复GB18613输入并开展另外两标准Stage B设计：软件按额定效率评价，效率1～100%，电压V。GB18613采用motor-input.v3/V6.3；V6.2等旧模板与历史保持原语义，只读兼容，不追溯变更。高压/永磁本轮仅设计，不开放产品入口或提升SUPPORTED。下方发布与候选记录为对应时间的历史事实，不能覆盖本节。

本文件是 Windows V1 Profile `scope_status`、`support_status` 与标准开发成熟度的唯一权威。三者分别表示产品范围、当前发布能力及标准开发阶段，不得互相推断。扩大范围或将任何 Profile 提升至 `SUPPORTED` 必须遵守 `AGENTS.md` 的 Owner 决策边界。

## 三个已确认标准收口与当前发布状态（2026-10-27）

Owner先要求收口离心泵、变压器、电动机三个已确认标准；在本会话提出“下一版本变压器／电动机正式支持、电机默认开放及V6.2切换”的具体收尾建议后，Owner要求“先统一现有状态说明和收口变压器与电动机这两步应该可以同时做吧，你来安排”。本轮按该后续指令并行推进既有证据同步与上述产品配置收尾；不重新审批已确认映射，不修改冻结资产。

当前正式版本为[v0.2.1](https://github.com/adgo07/EquipEffi/releases/tag/v0.2.1)，源码`e140283b110e77992099836fddcb34f018e01009`。该版本的实际装配与下表一致；后文Windows V1枚举记录早期范围，不覆盖本节的实际发布事实。

|标准|已确认的映射与工程证据|v0.2.1实际能力|收口边界|
|---|---|---|---|
|GB 19762—2025 离心泵|清水、石化两个Profile的既有批准映射及Golden继续有效|默认开放，`SUPPORTED`，统一V6.1|附录A.2.2的2960已由Owner确认误写，项目示例按2950修正并注明；002已RESOLVED，通用公式、实际输入转速及Golden不变|
|GB 20052—2024 变压器|V2.1主映射与35表工作簿冻结；25列V6.1、内核和产品接入已有工程及人工验收证据|默认开放，`IMPLEMENTED`，已随正式软件发布|工程实现与正式支持提升分开；QA-TR-001保留支持决定。自动温度换算暂缓，辅助阻抗补录建议不重开既有冻结确认|
|GB 18613—2020 电动机|A.2映射与A.1六表、1290格核验，PR33—35内核及产品工程验收已有记录|候选`IMPLEMENTED`；正式启动关闭电机，显式候选使用V6.2／`motor-input.v2`|正式开放、默认模板切换和支持提升尚未执行；006供电对象来源待核，但已批准非阻断选路继续有效|

证据沿用[泵Stage D](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/phase5_stage_d_evidence_matrix.md)、[变压器实施记录](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/standards/gb20052_2024/IMPLEMENTATION_REPORT.md)、[变压器复核](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/standards/gb20052_2024/PR31_REVIEW_FIXES.md)、[电动机实施记录](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/standards/gb18613_2020/IMPLEMENTATION_REPORT.md)。发布主分支完整Windows CI [40509874376](https://github.com/adgo07/EquipEffi/actions/runs/40509874376)为1225项通过、exit0；发布附件`release-manifest.json`记录包校验、独立状态检查及业务复核边界，不替代各标准的业务批准。

本轮复核六个既有测试模块，覆盖泵数值契约、变压器35表派生与运行资源、电机全源格边界及变压器／电机产品流：25项通过、20.510秒、exit0。首次运行因临时目录权限失败，保留日志；使用项目独立可写临时目录重跑通过，未修改测试。日志在`outputs/three-standards-closure-20261027/`，不作为新增Golden或全量原文重审。

本轮另实际执行默认和`--motor-candidate`两种状态检查，均ready=true、exit0：默认V6.1且电机关闭，候选V6.2且电机可用；泵与变压器状态如上。源码比转速函数分别输入2950和2960时返回178.918560938…与179.525064534…，与独立算术一致，无转速替换。状态检查不冒充新原生窗口人工验收。

当前实施目标为下一候选0.2.2：变压器、电动机正式支持，电机默认开放，统一模板使用已有V6.2；泵保持不变，V6/V6.1兼容及既有历史快照不变。执行会话负责装配、支持投影、模板选择及验证，本设计会话同步说明并独立复核；尚未将实施目标写成完成事实。完成后交付同一轮PR及新独立候选包，不覆盖v0.2.1、旧候选或用户数据。125%系统缩放和另一台干净Windows尚未验证，保留此限制，不重复要求已经完成的本机人工操作。其余标准不在本次收口范围。

### 0.2.2候选执行及独立复核

执行代码`e0cf17acb3c050e30cb65008d864652cf69b0cf5`已完成默认三设备、变压器／GB18613支持投影、既有V6.2模板选择及用户文案同步。旧`--motor-candidate`保留兼容；环境变量显式`0`仍关闭电机，新候选启动脚本不得沿用旧包的强制`0`。默认三设备正式支持是下一版本代码状态，不追改v0.2.1或旧Record中的IMPLEMENTED快照。

执行者相关回归233项／241子测试通过；本设计会话独立逐项审查改动并复验41项／4074子测试，26.79秒、exit0，日志`outputs/three-standards-closure-20261027/independent-review.log`。独立范围含泵数值、电机全源格边界、变压器派生表、Qt历史、默认三设备混合工作簿及V6/V6.1兼容。生产数值算法、运行表值、模板字节、Golden、schema/migrations及锁相对已发布基线未变。最新PR完整CI、新EXE候选及本机运行验证继续进行，未提前声明最终交付。

## Windows V1原始目标与范围枚举（历史基线）

Windows V1 目标是完整支持 `GB 19762—2025《离心泵能效限定值及能效等级》`，包含 `pump_water` 与 `pump_chemical` 两个 Profile 的适用范围、输入校验、公式/查表、评价结论、标准依据、单台历史记录和批量 Excel 流程。

| Profile | `scope_status` | `support_status` | 标准开发成熟度 | 依据 |
|---|---|---|---|---|
| `pump_water` | `IN_V1` | `SUPPORTED` | `SUPPORTED` | 已批准的 18 条 Golden 与正式产品闭环 |
| `pump_chemical` | `IN_V1` | `SUPPORTED` | `SUPPORTED` | Phase 5 Stage D 独立验收，PR [#13](https://github.com/adgo07/EquipEffi/pull/13)；Stage D 证据见下方 |
| `transformer` | `POST_V1` | `NOT_IN_RELEASE_SCOPE` | Stage A双文件已冻结；25列设计已确认，下一版本实施中 | 当前发布能力不变；Owner已授权下一版本实施，验收前不提升SUPPORTED |

`pump_chemical` Stage D 证据：[`docs/phase5_stage_d_evidence_matrix.md`](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/phase5_stage_d_evidence_matrix.md) 与 [`specs/equipment_efficiency/evidence/phase5_chemical_stage_d_e2e.json`](specs/equipment_efficiency/evidence/phase5_chemical_stage_d_e2e.json)。其 11 条 Golden 已获 Owner 具名批准。该批准只记录既有事实，不替代未来范围或真值变更所需的授权。

## 下一版本已授权范围（2026-10-23）

Owner已明确下一版本加入 `GB 20052—2024 transformer`，现有 `pump_water / pump_chemical` 保持稳定。实施按“接入设计 → 变压器内核 → 产品接通与验收”推进，25列设计已确认并已授权实施；UI美化、多端客户端、自动温度换算不在本轮范围。

- 接入依据为已冻结V2.1主映射与35表工作簿，二者不修改；不重新开启Stage A。
- 所有设备仍共用一个工作簿、各自Sheet；当前正式V6的离心泵Sheet已确定不修改，变压器25列输入方案已获Owner确认，成品待实施验收。
- [接入设计与Excel兼容方案](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/standards/gb20052_2024/INTEGRATION_DESIGN.md)给出已确认字段、25列布局、旧新模板矩阵、数值及测试设计。设计批准不等于软件已实现或支持状态已提升。
- 上表与现有 `scope_status` 枚举继续描述当前Windows V1，不以未来范围改写当前发布能力。变压器正式实现及验收完成后，再按Owner决定更新当前产品状态。

### 电动机第一步设计授权（2026-10-25）

Owner随后确认方案无新增待决项即可开始实施，已授权GB18613作为下一版本第三项设备标准按PR33修订稿推进。当前进入Stage C；保留当前Windows V1发布状态，候选实现不等于正式SUPPORTED或发布授权。效率1～100防呆决定继续有效。

Owner已确认开展GB 18613—2020电动机第一步接入设计，依据PR32已合并的A.2主映射及A.1六表校对工作簿。范围为该标准六类电机，不包括GB 30254高压或GB 30253永磁同步；其它标准存在归档文件不代表已获确认。

[第一步设计稿](https://github.com/adgo07/EquipEffi/blob/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9/docs/standards/gb18613_2020/INTEGRATION_DESIGN.md)提出20列电动机Sheet、统一单位、六表选路、数值规则和模板兼容方案。本轮不改当前`motor_lv`的`POST_V1`状态，不开放产品入口，不提升支持状态；设计评审后再开展实现。后续产品集成仅在明确标记的验收候选构建开放电机，正式发布配置保持关闭，直到取得下一版本范围授权及相应验收/发布决定；候选实现不自动等于SUPPORTED。泵、变压器映射及输入契约保持稳定。

### 其他已登记 Profile（原始范围，历史记录）

- `UNDER_REVIEW`：`fan`、`blower`、`submersible`、`heat_treatment`、`heat_pump_chiller`、`heat_pump_water_heater`、`duct_ac`、`unitary_ac`、`multi_split_ac`。
- `POST_V1`：`motor_lv`、`motor_hv`、`motor_pmsm`、`compressor`、`boiler`、`transformer`。
- 上述 Profile 当前均不因此文件而获得发布支持；`active` pack、存在 evaluator 或历史测试均不等于 `SUPPORTED`。

## 状态定义与边界

- `scope_status`：本仓产品范围决定，取 `IN_V1`、`UNDER_REVIEW`、`POST_V1`。
- `support_status`：当前发布能力。只有正式实现和所需独立验收证据齐备后才能为 `SUPPORTED`；否则不得宣称可用。
- 标准开发成熟度：遵循中央 ACTIVE `STANDARD_DEVELOPMENT_GUIDE_V0.1.md` 的 Stage A–D 状态。它不代替发布支持决定。
- 运行时类别状态、评价状态和等级属于单次业务结果，不用于反推以上三项。

## 受保护事实

- 批准的 pump Golden 是业务真值；不得通过修改 Golden 让实现测试通过。标准映射以标准原文证据为准，区分标准事实、技术判断与软件决定。
- 既有历史 Record 必须按其保存时的快照展示；不得追溯改写、补造 provenance 或重新计算。
- 标准范围变化、`UNDER_REVIEW`/`POST_V1` 移入 V1 或任何新增 `SUPPORTED` 决定均须 Owner 明确授权。Phase 状态只见 [`TASK_STATE.md`](TASK_STATE.md)。
