# 同一 Windows 候选包的六项实窗验收

在 Windows 桌面分别以单一标准启动同一个 PySide6 EXE，填写资料、点击分析、打开本次历史，再导入同一份包含六项输入的 V6.10 工作簿并查看批次。各实例使用独立的数据目录。六项单台与各自的输出行一致，历史中保留当次输入、结论、依据与支持状态。潜水泵验证 D05 的92%等号，热处理验证超过表8三等上限的等外快照。[输入工作簿](final-input.xlsx) · [各行预期](final-cases.json)

|仅启用标准|单台、历史及批量|结果位置|实窗及可复核原件|
|---|---|---|---|
|GB 28381-2026|1级|鼓风机 N4|[分析](blower_mechanical/single-result.png) · [单台历史](blower_mechanical/single-history.png) · [批次历史](blower_mechanical/batch-history.png) · [输出](blower_mechanical/result.xlsx) · [逐项快照](blower_mechanical/verified.json)|
|GB 19761-2020|1级|离心通风机 M4|[分析](centrifugal_fan/single-result.png) · [单台历史](centrifugal_fan/single-history.png) · [批次历史](centrifugal_fan/batch-history.png) · [输出](centrifugal_fan/result.xlsx) · [逐项快照](centrifugal_fan/verified.json)|
|GB/T 36561-2018|等外|热处理设备 AV4|[分析](furnace_comparable_electric/single-result.png) · [单台历史](furnace_comparable_electric/single-history.png) · [批次历史](furnace_comparable_electric/batch-history.png) · [输出](furnace_comparable_electric/result.xlsx) · [逐项快照](furnace_comparable_electric/verified.json)|
|GB 19577-2024|1级|热泵和冷水机组 N4|[分析](heat_pump_chiller/single-result.png) · [单台历史](heat_pump_chiller/single-history.png) · [批次历史](heat_pump_chiller/batch-history.png) · [输出](heat_pump_chiller/result.xlsx) · [逐项快照](heat_pump_chiller/verified.json)|
|GB 21454-2021|1级|多联式空调 P4|[分析](multi_split_ac/single-result.png) · [单台历史](multi_split_ac/single-history.png) · [批次历史](multi_split_ac/batch-history.png) · [输出](multi_split_ac/result.xlsx) · [逐项快照](multi_split_ac/verified.json)|
|GB 32030-2022|3级|潜水电泵 AI4|[分析](submersible_large/single-result.png) · [单台历史](submersible_large/single-history.png) · [批次历史](submersible_large/batch-history.png) · [输出](submersible_large/result.xlsx) · [逐项快照](submersible_large/verified.json)|

交付代码为 `ceecb49eeea64110b0c9e84af40f73cb4d405380`。候选 ZIP 的 SHA-256 为 `d1d3ac600306f501c4bdfc5bba4bd757f260235af71d8231c560252643ae9828`，EXE 为 `7efba887639eadb7cf6debb23d5265d6d2225ea81275c33f66eb5a6a9a881bb5`。核对了安装目录的221个文件，以及打入包中的219项源码或资源。完整包仅供本地验收。[候选摘要](candidate.json) · [文件清单](bundle-files.json) · [打包内容与 Git 对照](git-embedded-source.json)
