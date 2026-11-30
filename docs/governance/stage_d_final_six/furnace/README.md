# GB/T 36561—2018 第7章独立验收

2026-11-30。D10～D19 的既定软件判据全部通过源树复验。Application 73/73，V6.10 批量 73/73，批次完整性 6/6，源树 Windows Qt 单台和历史 10/10，专项 unittest 36/36。Windows Qt 使用 `windows` 平台插件，脚本显示主窗口、填写各分项、点击分析并打开保存的历史，覆盖每个 D 编号至少一次。最终 Windows EXE 的运行证据见本轮总验收记录。复验树装配的支持状态为 `SUPPORTED`。

## 平台预检查

- 初始树 `c7dfe3aef45981778fa72f4c2ab219f7a2d1e8ab`。工作树 origin 为 `adgo07/EquipEffi`。同步时分支比 `origin/master` 超前一个提交。复验运行代码对应提交 `ceecb49`。
- 中央 Frozen SHA `ee5feb0cc34dbd99790500fadd0c4c932e202a20`。按中央当前合并 SHA `829853a943c421e0b9864d84f3d94970d2ddf688` 中的 GUIDE_INDEX、Stage D 指南与 Product Delivery Policy 路由。Architecture V2.1 的交付链要求 Excel 与 Qt 共享 Application。Numeric v1 要求确定性输入、在声明的 Numeric Profile 中比较完整值、禁止显示精度和未声明容差回流。热处理采用 `EQUIPEFFI_FURNACE_EXACT_RATIONAL_V1`。Application 复核同时将 Python ambient decimal precision 设为 3。
- 可比值由原页十进制数和有理数独立核算，Windows V6.10 用数值单元格填报，工艺温度案例用文本输入验证十进制语义。QA 修复分类为本地结果标识缺陷，沿用现有结果 Contract，无需变更中央 Contract。涉及 `EQP-STD-GBT36561-001/002/004/005/006/008/009/010/012/013`，既有 Owner 解释沿用。数值快照、规则和源页 SHA 见[执行证据](recheck.json)。

## 原页、计算与机械核对

页码为 PDF 物理页。先看原页图像，逐项写入独立预期，再用程序读取报告和历史。原 PDF 的已归档 SHA-256 为 `f1a6b29aa25d13b69f16006dd822e4ad2641830468bd6c395056e6751095ba37`。配套工作簿用于核对旧转录和定位差异。[原件身份记录](../../standard_archive_20261024/gbt36561_2018/SOURCE_AND_CHECKS.md) · [主映射](../../../standards/gbt36561_2018/STANDARD_MAPPING.md) · [Owner 判据](../../GRADING_DECISIONS_20261128.md)

|判据|独立预期和实测结果|原页|
|---|---|---|
|D10|7.2 引文写“表9所列炉型”，表9实际列燃料。按 Owner 决定，箱式炉表8规格 30 kW、420 kW·h/t 为二等。即使同时有 405 对 400，两指标也不并判，7.2 显示“不适用”。真空炉在基准值相等时符合，感应设备超过基准时不符合，未核实炉型及旧版选择值均为资料不足。|[11](../../standard_archive_20261024/gbt36561_2018/work_records/page-11.png) · [12](../../standard_archive_20261024/gbt36561_2018/work_records/page-12.png) · [13](../../standard_archive_20261024/gbt36561_2018/work_records/page-13.png)|
|D11|原表发生炉煤气首行 5234～5652、α=0.95。第二行印 586～9211 kJ/m³，对照括号内 1400～2200 kcal/m³，保留争议。5500×325×0.95÷29308≈57.94066466 kgce/t，一等。错用 1 得约 60.99、二等。首行两端均适用，5652.001 和 5861 仅命中争议行，资料不足。|[11](../../standard_archive_20261024/gbt36561_2018/work_records/page-11.png) · [12](../../standard_archive_20261024/gbt36561_2018/work_records/page-12.png)|
|D12|罩式炉 300 mm 对应 K4=0。A.9 用 1×(1+0)×1×1=1 t，330÷1=330，一等。已有报告折合重量 0.8 t 时按 412.5 三等。已有报告单耗 370 时二等。报告与完整统计量冲突时报输入错误。箱式多用炉正文按注3取 500，一等。A.3 另计 500×1.15=575，仅出具计算值。|[11](../../standard_archive_20261024/gbt36561_2018/work_records/page-11.png) · [12](../../standard_archive_20261024/gbt36561_2018/work_records/page-12.png) · [22](../../standard_archive_20261024/gbt36561_2018/work_records/page-22.png) · [25](../../standard_archive_20261024/gbt36561_2018/work_records/page-25.png) · [26](../../standard_archive_20261024/gbt36561_2018/work_records/page-26.png)|
|D13|50 kW 箱式炉 950℃ 的限值为 20/23/26%。750℃将限值乘 0.9 得 18/20.7/23.4%，实测 10÷50×100=20%，二等。20.7001%三等。高于1050℃乘 1.15 得 23/26.45/29.9%，23%一等，23.0001%二等。恰800℃及1050℃的严格触发条件均不成立，表12无这两个额定温度的分项限值，应用显示“不在范围”。|[14](../../standard_archive_20261024/gbt36561_2018/work_records/page-14.png) · [15](../../standard_archive_20261024/gbt36561_2018/work_records/page-15.png)|
|D14|中温井式炉在装载占比各50%时 K5=1。9.9999、10、19.9999、20、20.0001 h 分别折合 1、1.3、1.3、1.7、1.7 t。恰20 h 取 750÷1.7≈441.18，一等，紧邻下侧约576.92、二等。缺时长为资料不足。|[11](../../standard_archive_20261024/gbt36561_2018/work_records/page-11.png) · [22](../../standard_archive_20261024/gbt36561_2018/work_records/page-22.png) · [23](../../standard_archive_20261024/gbt36561_2018/work_records/page-23.png)|
|D15|箱式回火恰500℃时 A.8 的 <500 与 >500 都不含等号，K1缺失。两侧按0.4与0.7分别使250 kW·h单耗为625（三等）和357.14…（一等）。罩式 A.11 的回火、时效和去应力退火恰500℃均缺值。独立核查 A.10 辊底淬火加回火 500℃有明确 ≥500 行，取1.7。|[11](../../standard_archive_20261024/gbt36561_2018/work_records/page-11.png) · [24](../../standard_archive_20261024/gbt36561_2018/work_records/page-24.png) · [25](../../standard_archive_20261024/gbt36561_2018/work_records/page-25.png) · [26](../../standard_archive_20261024/gbt36561_2018/work_records/page-26.png)|
|D16|箱式950℃、实测0.75 h，0.20 m³取0.5 h上限不符合，刚超过0.20取1 h上限符合，恰1.00取1 h，刚超过取1.5 h。A.4 原印逆序，中间档0.07～0.20 kg含两端。渗碳0.60 mm、合格1 t 时用 1×2.5×1×1.6=4 t，2000÷4=500，一等。0.0699、0.2001 kg 折合分别5.5、2.5 t，前者一等、后者三等。|[14](../../standard_archive_20261024/gbt36561_2018/work_records/page-14.png) · [21](../../standard_archive_20261024/gbt36561_2018/work_records/page-21.png) · [22](../../standard_archive_20261024/gbt36561_2018/work_records/page-22.png)|
|D17|A.2 有光亮淬火 K1=1，A.3 的渗层系数只有渗碳及碳氮共渗，故缺 K8。该附录计算资料不足。有效折合重量1 t或报告单耗500 kW·h/t均可按表8为一等。|[11](../../standard_archive_20261024/gbt36561_2018/work_records/page-11.png) · [21](../../standard_archive_20261024/gbt36561_2018/work_records/page-21.png) · [22](../../standard_archive_20261024/gbt36561_2018/work_records/page-22.png)|
|D18|辊底炉精确等于300 kW·h/t 或60 kgce/t 无等级。两侧各偏0.0001依次为一等、二等。三等上限520/170可等于，高0.0001均为等外。台车炉恰65 kW表8无档，超过0.0001而报告为380可得一等。表12按自身≥65条件，65 kW、13 kW损耗为20%、一等。旧工作簿 `正文表值!H169:H171` 写 ≥65、`E184/E187` 写 ≤，与原页严格不等号差异维持在012。|[11](../../standard_archive_20261024/gbt36561_2018/work_records/page-11.png) · [14](../../standard_archive_20261024/gbt36561_2018/work_records/page-14.png)|
|D19|A.11 的合金钢行有独立边线，K1为空。旧工作簿 `附录系数!F80` 写1.2，差异维持在013。高碳钢的 A.11 及箱式炉合金钢的 A.8 独立有1.2，390÷1.2=325，一等。罩式炉合金钢需要报告折合重量，填1 t时390 kW·h/t落入三等。|[11](../../standard_archive_20261024/gbt36561_2018/work_records/page-11.png) · [24](../../standard_archive_20261024/gbt36561_2018/work_records/page-24.png) · [26](../../standard_archive_20261024/gbt36561_2018/work_records/page-26.png)|

## QA-EXT-HEAT-OUTCOME-001

初始树的表8报告路线可见「等外」，结构化结论为 `CALCULATED`。按式(1)得到同值而附带 D12 时为 `NONCOMPLIANT`。表12的950℃基准路线和按D13温度修正路线存在同类差异。修复后，只要超过原页或据 D13 计算的三等上限，各路径均给 `NONCOMPLIANT`。复验包括表8 520.0001 统计量与报告两条路线、燃料 170.0001 报告、表12 26.0001% 基准与23.4001%修正路线及其等限邻例。标准限值、输入口径、界面文案和既有标准解释沿用。历史继续回显当次持久化快照。

## 重跑

在仓库根运行下列命令。每行输入、期望、实际、阈值、来源、批次输出与 Qt 历史内容收录于 [recheck.json](recheck.json)。批量读取新导出的 V6.10，生成新结果文件，源文件 SHA 保持，批次一条、普通单台记录为零。范围限于第7章及直接引用的附录计算。本轮对应 7.3 的覆盖来自既有表10专项。原始标准中的引用歧义、需供需另定及未列参数沿用各自已登记状态。

```powershell
$env:PYTHONPATH='src'
$env:PYTHONIOENCODING='utf-8'
$env:QT_QPA_PLATFORM='windows'
python docs/governance/stage_d_final_six/furnace/recheck.py
python -m unittest tests.test_furnace_chapter7 tests.test_furnace_source_workbook tests.test_approved_grading_decisions tests.test_extended_rule_assets tests.unit.test_qt_standard_selection
python tools/build_extended_rule_fingerprints.py --check
```
