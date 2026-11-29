# 六标准当前源码复核

固定基线为 `24c91f7216622813a8e524e179d4c9a6470c0e01`。当前运行源码为该基线及 2026-11-29 的工作树增量。验收用同一脚本分别在干净固定 checkout 和当前源码启用相同六个标准执行。两个版本分别通过 337 条源表到 Application 检查及 12 条 V6.10 实际输出。两次均零输入错误、零执行错误，各形成一条批次记录，逐行单台记录为零。当前源码 27 个相关文件的 SHA-256 在执行前后相同。标准原页、中央合同基线及现行解释见[固定基线汇总](README.md)。[固定基线逐例](recheck.json) · [当前逐例与文件哈希](recheck_current_source.json)

## 关键行为

GB 19576—2019 恒温恒湿机组输入静压 50 Pa、AEER 4.00，固定基线的 Application、离屏 Qt、SQLite 历史和 V6.10 结果显示“无法判定”。当前源码四处均显示“资料不足”，并继续说明需按相应产品标准确认适用性。两次都是 `INSUFFICIENT_DATA`，无等级、无阈值。对照行 0 Pa 仍为一级。

GB 29541—2013 普通型空气源静态加热 10 kW 的 COP 82 保留一级，同时提示核对 1.7～8.4 W/W。当前实测覆盖 Application、SQLite 读回及 Excel 结果复开。COP 3.39 低于能效限定值，未触发该核对提醒。

| 标准 | 当前查表与输出验收的范围 | 仍待独立证据的范围 |
| --- | --- | --- |
| GB 30253—2024 | 现有五分支的已确认表值与插值路径。复核 29 表独立 oracle、异常源格、两种四角计算和 V6.10 两种终态。 | 600 r/min 暂行锚点的正式采纳、当前打包 EXE 的各分支实窗。 |
| GB 19153—2019 | 六表资料比功率等级，横杠或缺分支时保守处置。 | 试验比功率的取得、整机附加符合性、暂行无指标处理的进一步来源证据。 |
| GB 24500—2020 | 已确认的固定式水介质蒸汽及热水路径，含设计限定值独立输出和电加热 97%。 | 有机热载体、混烧细分及其完整产品闭环。 |
| GB 19576—2019 | 单元式普通机组和专用机组的明确适用路径，非零静压资料不足提示。 | 专用设备非零静压时的适用性证明、恒温恒湿 AEER 引用试验路径。 |
| GB 37479—2019 | 两表按相应报告指标判级，含临时两位 HALF_UP。 | 暂行舍入的引用试验证据、完整耗电量及其他符合性。 |
| GB 29541—2013 | 按现有解释取得的空气源 COP 表 1 五级资料评价，含正常异常值对照。 | 当前暂行选组和修约的进一步证据、§4.3 实测与标注一致性、引用试验。 |

当前源码默认装配检查显示 16 个标准均启用且可用，暖通原表和已批准决定的专项 unittest 26 项通过，0 失败、0 错误、0 跳过。并行编辑过程中一次默认扩展装配因 D07 指纹尚未重新生成而失败，最终指纹生成后复查通过。当前打包 Windows EXE 和 Excel/WPS 客户端全范围交互仍沿用既有归档证据。

| 当前关键文件 | SHA-256 |
| --- | --- |
| `src/equipeffi/application/services/extended_analysis.py` | `6fc25353bc3ecdff83ee3c01b8d735deefbc6cf49bdce22ed20eb60990aae0eb` |
| `src/equipeffi/domain/devices/extended/climate.py` | `78b556f1a56afea9ee246b9c58f93c579dc14be779f87a0064f53f7a2ee99c7c` |
| `src/equipeffi/presentation/qt/pages/extended_analysis.py` | `ed65c140f6571bdce6e7e38cb4e24ce64a14d7eda93f27072e3033476cd4878c` |
| `src/equipeffi/infrastructure/excel/extended_sheets.py` | `f90fecc27184b4e8144686e56ded1a70f5674f7278497d2bb807763d179ceeca` |
| `src/equipeffi/resources/standards/extended_rule_fingerprints.json` | `187ddd5bf4ea5a787eb6a02641d98a5221c2ccf64f2234507a6ddff7c55128ff` |
