# EquipEffi 设备能效分析工具

EquipEffi 当前正式桌面产品使用 PySide6 Qt。标准映射、配套表值与专业解释见[标准档案总入口](specs/equipment_efficiency/source_standards/README.md)。历史报告、验收记录和原页证据见[固定历史树](specs/equipment_efficiency/source_standards/README.md#历史证据)。当前产品范围见 [V1_SCOPE.md](V1_SCOPE.md)。

## 当前整合候选（0.2.2，未发布）

- 按 **GB 19762—2025《离心泵能效限定值及能效等级》**评价清水离心泵和石油化工离心泵。
- 按 **GB 20052—2024**评价电力变压器，按 **GB 18613—2020**评价该标准覆盖的电动机。默认启用的完整范围见下方候选清单。
- 单台分析在形成合法业务结论后自动保存为独立历史记录；历史记录保存当时的输入、结果和标准依据。
- Excel 批量分析使用内置的 **V6.10 全设备统一模板**，覆盖全部 16 个候选标准版本。每行调用与单台相同的业务内核，另存新的结果工作簿，每个工作簿评价保存一条批次记录。选择部分标准时，工作簿保留其他设备输入并提示跳过项。
- 电动机填报额定效率（1%～100%）和额定电压（V）。
- 新分析日期自动取本机当天日期。界面显示供普通用户阅读的评价结论；系统异常会作为执行失败处理，不伪装成业务结论。

当前候选默认开放全部 17 个设备 Profile（16 项标准）。15 项已在各自资料评价范围获正式支持。工业锅炉保留测试支持：水介质蒸汽及热水锅炉已核验，有机热载体的限定值与等级组合仍待确定。[逐标准范围和验收记录](V1_SCOPE.md)

当前正式发布为 v0.2.1 Windows 免安装版，泵为 `SUPPORTED`，变压器为 `IMPLEMENTED` 且默认开放，电机入口默认关闭，模板为 V6.1。[发布页面](https://github.com/adgo07/EquipEffi/releases/tag/v0.2.1)

### 如何核对使用的版本

“设置 → 应用信息”显示软件版本，原生候选包同时显示构建标识。下载的 Excel 仍称 V6.10，软件另行识别填报布局修订；旧版客户程序收到较新的工作簿时，宜先升级软件再打开。分析记录按生成时的规则和数据保留。扩展设备的判级规则版本独立于共用源码指纹，维护时可据此区分判级规则调整和重新构建。

## Windows 安装与运行

使用 Python **3.12**。在 PowerShell 中从源码安装桌面依赖并启动：

    git clone https://github.com/adgo07/EquipEffi.git
    cd EquipEffi
    py -3.12 -m venv .venv
    .\.venv\Scripts\python.exe -m pip install --upgrade pip
    .\.venv\Scripts\python.exe -m pip install ".[desktop]"
    .\.venv\Scripts\python.exe -m equipeffi

最后一条命令会启动正式 Qt 桌面窗口。也可以使用虚拟环境中的 equipeffi.exe 启动；无参数启动就是 Qt 产品入口。

需要仅装配一项标准时，可运行 `python -m equipeffi --qt --standard GB20052-2024`；重复提供 `--standard` 可组合多项。仅验证离线计算核心可运行 `python -m equipeffi --status --core-only --standard GB18613-2020`。独立配置仍可查看本机原有历史记录。

在应用「Excel导入」页面输出空白模板，填写设备对应工作表，再选择已填写的文件进行批量评价。软件检查已启用标准的输入并标出需修正的位置，结果保存在新的工作簿。模板按统一容量使用，无需逐工作表设置行数。

当前候选可导入 **V6.9、V6.10**，并下载 V6.10。V4 和 V6～V6.8 停止导入。旧表可保留原件，使用其原配软件查看，再将有效输入按新模板的列名、单位及填报口径迁入。V6.2 的实测效率与额定效率含义不同，须从铭牌或有效资料另取额定值，额定电压按 V 填报。已有分析记录继续显示保存时的快照。

## 当前限制与旧入口状态

产品面向 Windows Qt 桌面使用。已有免安装ZIP发布；尚无安装器、数字签名或自动更新器。另一台干净Windows及真实125%系统缩放验证仍待补齐，本机或应用级缩放验证不替代它们。

旧 Tk、Web、ApplicationApi、JSON/JSONL 客户端、Android 桥接和 V4 工作簿处理链已退出维护并删除。无界面集成可通过 `create_standard_runtime(standards=[...], with_persistence=False)` 装配所需标准，使用 `service_for(标准号)` 取得对应版本的应用服务。桌面与无界面调用共用标准包、计算器和数值规则。其他桌面、移动和小程序平台属于后续适配范围。
