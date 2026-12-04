# 三项暖通标准 Stage D 业务与产品复验

|标准|结论|原表范围|Application、Windows Qt 单台、V6.10 各自逐案通过|
|---|---|---|---:|
|GB 19576—2019 单元式空气调节机|PASS|表1的13源行、10种产品型式。普通风冷单冷、风冷热泵、水冷分别覆盖7000 W及14000 W两侧。专用类别覆盖机房五种、基站及恒温恒湿。|227|
|GB 37479—2019 风管送风式空调机组与直接蒸发式全新风机组|PASS|表1的10源行、表2的12源行，含风冷单冷、风冷热泵、水冷及全新风风冷/水冷的大小焓差。逐类覆盖适用容量档的闭上界与开下界。|367|
|GB 29541—2013 空气源热泵热水机（器）|PASS|表1的9源行。一次加热、循环加热、静态加热，分别检查普通/低温、10 kW前后及适用的供泵分支。|390|

PASS 对应已接入的设备资料判级、同工况辅助计算、结果和追溯。适用标准试验流程、辅助电加热控制、标注或实测一致性、批抽检与全项产品符合性由相应资料另行核查。Windows 可执行文件整包交付证据由总验收记录汇总。本次实际启动 Windows 平台插件下的 Qt 表单和历史窗口，并通过软件读写 xlsx；Microsoft Excel 和 WPS 原生打开或保存未在此组复测。

## 原文和批准口径

- **GB 19576**。原件 SHA-256 `1c5c97fd39351ed9708fd69f45c9b37dfba8fccea3cc4f810b32de3522876026`。对照 PDF 第3、4页的表1、静压范围和3级限定值，共39个限值。核对每级阈值本身和 ±0.0001 的反例。普通机组需要室内静压为0 Pa，实际非零时超范围。专用机组缺静压可评价，已知非零时提示补充适用依据。7000 W是普通机组表1的最低起点。基站可用同工况制冷量和总输入功率计算 COP。涉及 EQP-STD-GB19576-001、002，沿用已登记的实施日期、设备资料与静压处理。[主映射](../../../standards/gb19576_2019/STANDARD_MAPPING.md) · [原页1](../../standard_archive_20261024/gb19576_2019/work_records/page-3.png) · [原页2](../../standard_archive_20261024/gb19576_2019/work_records/page-4.png) · [官方题录](https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=D34F8444D10AA7DDEED93C9A2C275D61)
- **GB 37479**。原件 SHA-256 `cf4bef6fca2b88c5ed1a78006c0a6c411fa74330241e9b373c76d8684a338fde`。复核 PDF 第3、4页适用范围及两张原表，共66个限值。每个等级阈值检查 T、T+0.005、T−0.005、T−0.0051。室内静压应大于0 Pa，缺静压、容量、产品型式或适用指标给出资料提示。全新风风冷小焓差4500 W、EER 2.995 修约后达到3级，2.9949 未达3级。同工况功率路径另外核验商值在2.995两侧的结果。涉及 EQP-STD-GB37479-001～003，表2三级限定值和两位四舍五入沿用 Owner 已确认及临时使用口径。[主映射](../../../standards/gb37479_2019/STANDARD_MAPPING.md) · [范围原页](../../standard_archive_20261024/gb37479_2019/work_records/page-3.png) · [表1及表2原页](../../standard_archive_20261024/gb37479_2019/work_records/page-4.png) · [官方题录](https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=40B53B45E279F71D82D19417CAF123EE)
- **GB 29541**。原件 SHA-256 `94d5f6cc5502e76da01fc030a00d2acd54f40dd83cb967886149fb6b158e15df`。复核 PDF 第3、4页的范围、第4～7章和表1，共45个限值。每个等级阈值检查 T、T+0.005、T−0.005、T−0.0051。按额定制热量选组；普通静态型在9.9999、10、10.0001 kW均取第2源行；低温静态型各点均超范围。水源或其他热源不给等级，10 kW及以上循环加热未说明供泵时提示补录。涉及 EQP-STD-GB29541-001～005，源表与 Owner 已批准、允许临时使用的资料口径均沿用。[主映射](../../../standards/gb29541_2013/STANDARD_MAPPING.md) · [范围原页](../../standard_archive_20261024/gb29541_2013/work_records/page-3.png) · [表1原页](../../standard_archive_20261024/gb29541_2013/work_records/page-4.png) · [官方题录](https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=7126B1BAD015F37BAFBFE1EC5242B55C)

## 桌面、工作簿与记录

- 在 Windows 下通过实际 PySide6 控件设置输入，点击“分析”。984 条各自生成独立 Record，逐案从 SQLite 读回标准、输入日期、来源、限值及结论。为每个标准打开一条真实历史详情，复核显示保存日期、状态、指标原值、限值和来源。既有正式历史与晋级前快照对照见总记录。
- V6.10 新下载工作簿以十进制文本填写全部984条，用原始文本验证临界值，绕开 Excel 的数值单元格有效位数上限；数量用数值1。逐行核对应用结论、结果工作簿可见文字、阈值和出处。输入哈希前后一致，仅产生一条批次记录；旧 V6.8 另回读72条，包含每个表行和需要区分的容量与加热入口。
- QA-EXT-GB29541-COMPARISON-001 记录了直填 COP 结果未保存实际比较值的问题。10 kW普通静态机样例输入 3.395 得5级，3.3949 低于限定值。修复后新单台和批量快照补存 3.40、3.39，判级一致；历史沿用原快照。[QA 台账](../../../../QA_BACKLOG.md)
- 独立复审发现 GB 37479 直填指标存在同一追溯缺口，登记为 QA-EXT-GB37479-COMPARISON-001。风管机组和全新风机组的单台和批量快照保存 SEER、APF、IPLV、EER 的实际比较值。表2第1源行的 EER 2.995、2.9949 分别保存 3.00、2.99，仍为3级、未达3级。历史按原快照回读。[QA 台账](../../../../QA_BACKLOG.md)
- 用 `b022d361` 源码和独立数据库实际保存上述两条旧记录，再用本次代码打开同一数据库。Qt 历史仍显示保存时为测试支持，新增记录前后两条旧快照完整一致。新记录与旧记录的结论及限值一致，新结果另外保留两处比较值。

## 复现及平台预检查

在仓库根目录配置 `PYTHONPATH=src;.` 和 `QT_QPA_PLATFORM=windows`，使用带 openpyxl 和 PySide6 的 Python 3.12 执行 `python docs/governance/stage_d_remaining_six/hvac/recheck.py`。标准源值读取已独立核验工作簿，[执行脚本](recheck.py)生成全部输入、边界、期望和来源，逐案失败即退出；[运行摘要](summary.json)记录已运行的用例数和工作簿哈希。用于复现的临时工作簿、数据库由程序创建。定向运行四个 unittest 模块共34项通过、失败/错误/跳过均0。定向 compileall 和算法指纹核对通过。全仓回归与候选交付由总验收汇总，暖通分组未另测性能基线。

开工 SHA `b022d3611234bdcfa9c17e69455891cbdbb42e4e`，官方仓库默认分支 `master`；只读远端核查 HEAD 与该 SHA 一致。平台锁 `ee5feb0cc34dbd99790500fadd0c4c932e202a20`。Architecture V2.1 要求领域计算独立于 Qt、Excel、存储，两个入口复用同一 Application。Numeric Contract v1 要求精确比较值可追踪，显示位数不改变判级。现行暖通比较策略属于 ALLOWED PROJECT DIFFERENCE，比较值缺失属于 LOCAL DEFECT。中央公共 Contract、标准解释和已核验限值沿用。验收按中央 `829853a943c421e0b9864d84f3d94970d2ddf688` 的 Stage D 指南执行。[中央标准开发指南](https://github.com/adgo07/Qingzhou-contracts/blob/829853a943c421e0b9864d84f3d94970d2ddf688/docs/governance/STANDARD_DEVELOPMENT_GUIDE_V0.1.md)
