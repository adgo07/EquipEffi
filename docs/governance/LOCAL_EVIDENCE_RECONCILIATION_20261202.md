# EquipEffi 本地历史遗留物盘点

2026-12-02。清点 11 月 30 日前形成的本地分支、两条 stash、根工作区的标准整理与打包遗留物，以及两个旧变压器工作树。12 月 2 日的现场试用、CI 跨午夜回归和维护分支由本轮各自的合入工作处理。

## 核对基线

- 仓库 `adgo07/EquipEffi`，根工作区与盘点工作树的 origin 均为 `https://github.com/adgo07/EquipEffi.git`。根工作区在 `codex/six-standard-mappings`，HEAD 为 `d9f711068bde583138a7f3dded6f64dcaa339761`。本轮成功 fetch 后确认 `origin/master` 为 `d167f7f0806a2a78111b8791a20940644c608754`（PR #63），也是盘点分支 `codex/reconcile-local-evidence` 的起点。本地 `master` 为 `fbef48ad12aa45ad55378220ab35c580cdec376e`，落后这个基线 9 个提交。默认分支由 `refs/remotes/origin/HEAD` 确认为 `master`。
- 本任务不涉及中央公共 Contract。锁定的中央提交为 `ee5feb0cc34dbd99790500fadd0c4c932e202a20`。按已核对 origin 的中央仓 `origin/main` 快照 `829853a943c421e0b9864d84f3d94970d2ddf688` 读取 `docs/GUIDE_INDEX.md` 和适用交付规则。盘点遵循本仓资产边界，标准事实、映射、Owner 解释与软件实现分别追溯，已冻结资产按原路径和证据使用。未发现中央契约冲突。
- 先用 Git 祖先关系筛查，再按补丁、主线提交和明确路径复查。补丁 hash 因台账上下文或整合方式变化时，以具体文件差异和现行实现为据。路径、Git blob 核对及既有验收记录用于判断是否已有归档。本轮未重新核验标准表值或运行应用测试。

## 历史本地分支

| 对象 | 分类与证据 | 处置 |
|---|---|---|
| `chore/qingzhou-contracts-adoption-v2` `91f15b5d` | **已吸收**。虽非主线祖先，`git cherry -v origin/master` 判为等价补丁。当前基线由 `platform-lock.json` 和 `PLATFORM_BASELINE.md` 维护。 | 保留旧分支作追溯。 |
| `codex/simplification-c-core` `2ad4647a`、`codex/simp-c-acceptance-fixes` `63110dce` | **已吸收**。稳定结果指标、标准身份保护、输入与执行错误分离及测试，分别见主线 `06102462`、`55e7c946`、`4c6d7075`、`265a808d`。验收补丁 `4db09fbb`、`63110dce` 有主线等价补丁。 | 沿用主线的 Application 与后续 Qt、指纹回归。 |
| `codex/simplification-batch-2-20261021` `a8994152`、`codex/simplification-xline` `8774daa7`、`codex/x-result-layout-validation` `4e75fb0c`、`codex/x-template-identity-provenance` `c4bdb656` | **已吸收**。标准仓库装配、模板身份、稳定指标、批次来源及合并单元格校验，`git cherry` 均显示等价补丁。 | 沿用已合并实现。 |
| `codex/simplification-p-packaging` `dcb67e2c`、`codex/simplification-p-pdf-audit` `2250224d` | **已吸收**。PDF 拒绝策略、V6 资产清单及关闭记录存在等价补丁。早期 `57fd0017` 对比主线 `a8258355`，打包实现、资源审计和声明文件无差异，差异来自 QA 台账上下文。后续标准接入继续更新资源清单。 | 以现行 `tools/check_distribution_assets.py` 和各构建器为准。 |
| `codex/six-standard-mappings` `d9f71106` | **已吸收**。该协调记录的本地工作区版本与主线 Git blob 一致，归档见 `f9ab7b6e` 和 PR #32（`2adcef7e`）。 | 保留旧分支、根工作区及历史证据。 |
| `codex/boiler-contract-design-20261117` `463a78f8` | **历史设计**。独有文档 `CONTRACT_DETAIL_DESIGN.md` 提议 F/G/L 调整及追加 T:Y，当前产品以 Owner 确认的 A:S 19 列、L 单一被评价效率、低热值生物质 O 条件输入和逐行来源为准。主线实施自 `cbcc79fd`，见[锅炉实施报告](../standards/gb24500_2020/PRODUCT_INTEGRATION_20261117.md)。 | 需要追溯旧提案时按 SHA 查阅。 |

## Stash 与旧变压器工作树

| 对象 | 分类与证据 | 处置 |
|---|---|---|
| `stash@{0}` `afa4d59892f4326a17884c7569cd83312ec0edd2`，2026-10-01 | **空快照**。相对父提交 `9e413051`，工作树与暂存区均无文件差异，第三父提交无文件。 | 原位保留。 |
| `stash@{1}` `038760a63c6e66d5f8c1f548a26777f32e4473c1`，2026-09-20 | **历史快照**。相对父提交 `e143c3bb` 涉及 181 个文件，第三父提交无文件。包括移除旧 `core/`、`devices/`、`gui/`，初建 `src/equipeffi`，三来源校对和第四来源 Excel。旧架构清理见该快照的 `docs/06_旧实现清理记录.md`。主线从 `a1643ed3` 向今已形成各标准批准映射、独立运行资源和 Qt/Excel 接入。 | 保留 SHA 和 stash。历史校对数据只能作为来源追溯材料。 |
| `_transformer_design` `dd27baba` | **已吸收的设计起点＋本地早期草稿**。HEAD 是主线祖先。三个未提交的治理文件记录 Stage B 启动；未跟踪草稿提议在 21 个可见列基础上新增 7 列。主线 `20517fe5`、`50b7e3ec`、`2722595e` 已形成并收口 25 列方案，`7bb97217` 接通正式入口。 | 原位保留；现行接入见[变压器入口](../standards/gb20052_2024/README.md)。 |
| `_transformer_impl` `91409141` 和 `codex/transformer-implementation-20261023` `a44e34a0` | **已吸收**。两个提交均由主线包含。现场核对时该工作树状态干净，实施、PR #31 复核及交付证据已在变压器档案。 | 保留现行证据链。 |
| 根 `docs/GB20052_变压器V21专项交付包/` | **KEEP（历史候选证据）**。有 6 份修正方案、重构方案、案例说明及同一案例库的 CSV、JSONL、XLSX。旧协调记录已将其列为保留资料。 | 原位保留。以[冻结清单](../standards/gb20052_v21/GB20052_V21_FROZEN_BASELINE.md)所列主映射和 35 表工作簿作为批准依据。 |

## 根工作区的 11 个修改文件

| 文件 | 分类与处置 |
|---|---|
| `.gitignore` | **可略过**。相对旧 HEAD 仅追加空行。 |
| `BASELINE.md` | **已归档**。本地增量为 2026-10-24 的 8 份 Owner 答复修订、15 项资料归档、GB 18613 A.2 及台账哈希。按[归档清单](standard_archive_20261024/FILE_MANIFEST.json)、[Owner 答复](owner_response_20261023/REPORT.md)和[电机文档收口](gb18613_revision_20261024/REPORT.md)追溯历史字节，沿用现行基线。 |
| `HANDOFF.md`、`TASK_STATE.md` | **历史状态**。本地增加续批 9 个标准、位置审查和早期文档交接。主线协调档、归档和现行状态已覆盖结果。 |
| `STANDARD_ISSUES_REGISTER.md` | **已吸收并继续演进**。本地变更为早期登记及 A.2 修订，`f9ab7b6e` 收口十月归档，后续主线持续更新 GB 18613、GB 32030 及各设备解释。后续按主线根台账的编号和状态处理。 |
| `docs/governance/SIX_STANDARD_MAPPING_COORDINATION_20261013.md` | **同一 Git blob**。首批六项及续批九项的协调历史已归档。 |
| `docs/standards/README.md` | **已吸收并继续演进**。当前总入口在归档规则上新增 Owner 结果用语、主映射入口和后续设备接入说明。 |
| `docs/standards/_STANDARD_INTERPRETATIONS_TEMPLATE.md`、`docs/standards/_STANDARD_MAPPING_TEMPLATE.md` | **同一 Git blob／已有后续版本**。解释模板与主线相同，主映射模板以 `d61f9917` 后版本为准。 |
| `README.md`、`tools/build_native.py` | **同一需求已有通用途径**。本地增量配合未跟踪的 `tools/build_windows.ps1`，由根目录的 `.venv` 跨工作树执行。主线 `tools/setup_dev.ps1` 和 `build_native.py --python` 可显式给定可用解释器；`4ebe154b` 记录工具版本与启动诊断，`6ab8cf8b` 覆盖原生安装更新。保留本地脚本作为历史便捷入口。固定根目录 `.venv` 会让采用其他解释器的工作树在原有默认调用下失败，无须把这个默认行为迁入主线。 |

## 标准资料及构建遗留物

| 对象 | 分类与处置 |
|---|---|
| 首批 GB 18613、GB 30254、GB 30253、GB 19153、GB 24500、GB 29541 与续批九个版本 | **已归档**。旧树核对到 15 个新增版本的主映射路径均在主线；泵映射路径也在。标准有效入口见[总索引](../standards/README.md)。[最终映射复验](device_full_acceptance_20261013/reverification/FINAL_REVIEW_STATUS.md)记录 15 项、128 表的历史结论，范围独立于后续软件支持。GB 32030 引用证据以当前对应目录为准，初版核验清单只作追溯。 |
| `device_full_acceptance_20261013/`、`device_round3_review_20261013/`、`standard_mapping_acceptance_20261013/`、`owner_response_20261023/`、`standard_archive_20261024/`、`gb18613_revision_20261024/` | **已归档**。PR #32 包含相关目录与清单，`457a0532` 补了归档发布核对。旧树的渲染图、原文临时副本、抽取文件和中间脚本保留原位，不补入当前主线。 |
| `motor_efficiency_tolerance_owner_20261024.md` | **同一 Git blob**。该知识条目已在主线原路径，继续按其条目标注使用。 |
| 两份旧泵优先路线、2026-10-07 单人治理诊断和 2026-10-19 实施草稿 | **历史参考**。主线以当前 `ROADMAP.md`、生效治理规则及[已归档简化计划](SIMPLIFICATION_NEXT_STEPS_20261021.md)为入口；旧说明、指标快照保留原位。 |
| `标准原文/`、`artifacts/`、旧验收构建及锁文件、临时目录 | **保留现场**。已有证据链按明确路径、SHA 或历史提交引用。整目录中的本地日志、原样资料及产物按其历史用途留存。 |

## 处置结论

12 月 1 日配套取得的 GB/T 2818—2014 原件，其本地 SHA-256 与[井用电机原件核查记录](../standards/gb32030_2022/REFERENCE_COVERAGE_20261201.md)一致。主线已有版次、条款、软件取值和算例，原件继续在资料目录保管。

11 月 30 日前所核对的历史分支、stash、变压器草稿和标准资料中，未发现当前主线须迁回的业务实现。核心历史证据以主线归档为入口，独有脚本与草稿留在原位。涉及的历史 Standard Issue 仍由根台账维护，盘点不改变任何既有解释、状态或标准支持范围。正式 unittest、compileall、smoke 和性能基线均为 `NOT_RUN`。
