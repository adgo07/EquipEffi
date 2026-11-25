# EquipEffi QA_BACKLOG

### QA-BOILER-001：锅炉已确认分支接入设计（OPEN，2026-11-17）

Owner授权Stage B设计，明确有机热载体未决组合暂缓。四表78值与97%限定值已复用固定源哈希并回读79项一致；设计继承EQP-STD-GB24500-001/002已答部分。旧候选BoilerEvaluator以design_efficiency作比较值且电加热通过时映射三级，与已核验映射不符，分类KEEP/VERIFY，正式接入需独立规范输入与结果，不能沿用为真值；本轮未修改该旧实现。方案见[锅炉设计](docs/standards/gb24500_2020/INTEGRATION_DESIGN.md)，覆盖测试效率/条件设计效率、双结果、精确Profile、25列Excel和历史兼容。输入/模板方案待Owner确认；Stage C、SUPPORTED及发布均未执行。

### QA-COMP-001：空压机Stage B设计及后续接入追踪（OPEN，2026-11-12）

Owner已批准D01正常直接等级、内部保留比功率评价范围，D02=A及统一18列Excel，并授权完成Stage B出口后继续Stage C。QA-COMP-001跟踪六表只读派生、精确查表、Application/Qt/Record/V6.6同核Excel与Windows候选。规则证据为GB19153-001—005、[决定落档](docs/standards/gb19153_2019/OWNER_DECISIONS.md)和[设计](docs/standards/gb19153_2019/INTEGRATION_DESIGN.md)。不覆盖源表/原模板/Golden；不以旧评价器结果作真值；独立验收前保持OPEN。

2026-11-12独立复核发现P1容量缺陷：V6.6初稿仅4—13行输入解锁，列默认样式仍锁定；保护Sheet上第14行及以后不能可靠填写。Q1仍SUM(TblCompressor[数量])只覆盖10行。此前XML容量测试只证明读算写，不证明真实可填写；旧候选包不作为最终交付。修复限定空压机：追加保护样式变体，输入列默认/既有数据格解锁、表头与结果锁定，便利数量合计覆盖D4:D1048576；增加机械保护/远行/输出锁定回归，Excel/WPS实机若未执行明确NOT_RUN。原模板、源表、既有XF和其他Sheet业务不变。

2026-11-13候选构建复核：windowed EXE向系统Temp输出--status时两次45秒超时；四组合定位显示系统Temp在两种cwd均超时，而工作树状态路径两种cwd均<1秒exit0。未据此定位单一外部策略或业务缺陷；构建工具临时状态目录改为本次native输出目录并自动清理，加定向路径回归，保留失败报告及诊断矩阵，重建最终候选。

2026-11-17独立工程复核：2,919源位置、15固定边界、27份证据哈希核对通过；本机两轮27/15项测试通过。补齐分析前自动记录说明及旧模板提示，小修Head987e9562完整Python3.12 Windows CI成功；按Owner授权合并PR46@66df7126。候选工程合并已通过，详情见[复核记录](docs/standards/gb19153_2019/PR46_REVIEW_20261117.md)。本项继续OPEN仅跟踪原生Qt完整业务操作、Excel/WPS编辑保存、干净Windows/125%环境及正式支持验收；不继续把工程合并描述为尚未完成，不提升SUPPORTED。

### QA-PMSM-001：GB 30253候选产品接入（OPEN，2026-11-11）

已按A.2批准资料、EQP-STD-GB30253-001—004及MOTOR-009接通五分支，包含29表只读派生、独立精确Numeric Profile、Qt与历史、V6.5派生及同核批量。重点复验异常0.0排除、临时600锚、精确四角及区间边界、旧输入拒绝、原文件保真和批次不可变证据。003保持 `PROVISIONAL`，候选支持状态 `IMPLEMENTED`。完整回归、独立候选与实机验收证据见[永磁接入实施记录](docs/standards/gb30253_2024/PRODUCT_INTEGRATION_20261111.md)。待Owner人工验收及正式支持决定。

### QA-CAND-001：截图工具三设备样例电压仍沿用kV（CLOSED，2026-11-03）

本轮候选验证发现 `tools/ui_final_capture.py` 已使用V6.3，但电机Excel样例G4仍为0.38（旧kV写法），且只断言批次保存成功，未核验电机行结论。生产输入契约和现有产品回归已使用380 V。本项只修正验证工具样例为380并核验电机行3级，避免把非法样例的批次保存当成正常电机评价证据；不改生产、业务真值或模板。

修正后完整Qt自动操作复验通过、exit0：电机行3级，三设备3行/9台，仅追加一条batch_record，单台记录不增加，输入哈希不变且输出另存。证据见[候选收口记录](docs/governance/THREE_DEVICE_CANDIDATE_20261103.md)。

### QA-MOTOR-004：额定效率与V单位输入（CLOSED，2026-11-03）

Owner明确软件不负责实测，电机新评价采用额定效率，Qt删除实测口径组，效率并入额定参数，额定电压用V。影响Qt、新派生V6.3和同核输入；旧V6.2继续按kV及原实测口径解析，历史只读不重算。先登记EQP-STD-MOTOR-009软件决定，再实现新旧字段显式区分、精确V/kV换算及边界回归；不改批准映射/阈值/Golden/数据库/锁。高压和永磁只开展Stage B设计。

PR40已合并e596ee33，固定主线Windows Core 40886169616成功。本轮额定输入、V/kV边界、旧口径兼容及历史回归通过；Windows Qt自动流程核验380 V/71.43%单台与V6.3批量均为3级；解压EXE状态为三设备SUPPORTED/V6.3。按输入修复工程范围关闭；候选未正式发布，干净Windows、实际EXE交互截图及系统125%缩放限制仍见[收口记录](docs/governance/THREE_DEVICE_CANDIDATE_20261103.md)，不以本项关闭替代这些验证或Phase验收。

### QA-HV-001：GB 30254 候选产品接入（OPEN，2026-11-10）

2026-11-10 Owner授权同核Application→Qt/Record→Excel完整接入；高压`IMPLEMENTED`候选可实际操作，永磁后续，不提升SUPPORTED、不发布、不合并。已新增固定资源身份校验、明确标准/类别路由、IC冷却契约、精确输入快照与高压不可变Record、标准库及历史、V6.4/motor-input.v4派生模板与同核批次适配。V6.2/V6.3拒绝粘贴新增高压类别；失败行不伪装为低压批次。内核、批准Mapping/源表/Golden、旧模板字节与migrations不变。

定向测试及1/100/1000/10000行新模板容量已取得工程证据，完整回归及独立Windows候选验收按[实施方案](docs/standards/gb30254_2024/PRODUCT_INTEGRATION_20261110.md)记录。本项保持OPEN；未经独立验收及Owner支持状态决定不转SUPPORTED。以下为第一段历史证据。

#### 2026-11-04 内核阶段

当时Owner要求暂跳过PR #41验收、继续后续；PR #41随后于2026-11-04由Owner确认验收并合并（f93525d），本分支已rebase到该基线。本轮依据既有接入设计推进高压电机Stage C第一段：从A.3批准映射及六表只读生成候选包，独立精确数值Profile、计算内核与回归。依据EQP-STD-GB30254-001/002及EQP-STD-MOTOR-009，不改变既有解释。此前无本轮六表候选内核；本轮新增独立调用路径，不接入产品装配、不改变三设备结果、范围或支持状态。验收与Qt/Excel接入另行留痕；不扩大PR #41已记录的验证覆盖。

初轮内核及既有电机定向回归41项通过；审查补强后45项通过，详见[实施记录](docs/governance/MOTOR_HV_CORE_20261104.md)及其JSON证据。本项保持OPEN，后续接Application/Qt/Record/Excel并提供完整产品验收证据。

本页仅登记当前仍需跟踪的工程风险与已登记偏差；详细历史处置不在这里重复归档。

**当前状态：** Phase 1–7 保持已记录的独立验收状态；Phase 8 为 `EXECUTION_COMPLETE / READY_FOR_INDEPENDENT_ACCEPTANCE`，不得自行标为 PASS。Phase 0B = `NOT_EXECUTED`；当前无获准的 Phase 1 Hotfix。

**本轮退役说明：** 旧 API / JSON / JSONL / Web / Android / V4 执行链已退出。仅依赖这些执行表面的缺陷条目从当前台账移除，因为该路径不再属于当前产品；这不代表旧业务算法已修复、复核或获得正确性认证。非泵 Calculator 候选与数值断言、完整设备元数据、`domain/devices` 候选目录、`config/settings.py`、历史记录及标准证据继续保留。

OPEN / VERIFY / REGISTERED_DEVIATION 都按原状态保留，不自动授权代码修改。标准解释、Canonical、Approved Golden、Frozen Contract、历史 Record 与数据库语义不在本轮退役中变更。

## 当前风险与偏差

### QA-TR-004：公共页面仍只呈现离心泵信息（CLOSED，2026-10-23）

Owner在普通目录验收成功后指出首页仅展示泵标准和“开始新的离心泵分析”。核实HomePage只接收泵服务，未接通变压器概览；新建分析页已按设备分别装配服务。修复限首页入口、标准概览和确定设备的导航，复用现有共享历史记录，不重构业务壳、不改变标准解释、支持状态或数据库。补主页到泵/变压器实际表单的切换回归及双标准显示核验。

已从两个真实服务显示标准概览，增加变压器入口；两个按钮显式携带自己的标准号，避免沿用上次选择的设备。真实MainWindow的泵→变压器→泵回归及双标准显示通过，Qt/产品壳相关73项通过。1000×720、640×480离屏检查无文字或按钮截断；离屏检查不冒充原生包人工操作。随后公共页面检查发现设置/关于同类遗漏，已按真实服务补充双标准和变压器状态，去除运行信息中的“草稿”残留；不改变共享历史存储。双标准信息增多后发现640×480裁切，已补纵向滚动、长路径换行及刷新高度；设置页7项、产品壳与变压器Qt共75项通过，小窗及正常窗口图像已复核。

### QA-TR-003：合法命名空间前缀工作簿的结果 Sheet 定位（CLOSED，2026-10-23）

PR31 最终验收发现，artifact-tool 导出的合法 XLSX 可被 `UnifiedWorkbookReader` 读取，但 `UnifiedResultWorkbookWriter` 写回时报告找不到目标 Sheet。根因为 `xl/workbook.xml` 使用带 `x:` 前缀的 SpreadsheetML 元素（如 `<x:sheet>`），公共 `_sheet_target` 原正则仅识别无前缀标签。现改为按标准 QName 解析 SpreadsheetML `sheet`、Office Document Relationships `r:id` 与 Package Relationships `Relationship`，同名扩展标签不会抢先命中。`test_pr31_output_integrity.py` 定向回归 8/8 通过，覆盖前缀 XML、同名扩展、泵与变压器同次写回及非目标 ZIP 部件逐字节保持；真实 artifact-tool 验收工作簿通过 Reader 和 Writer，59 个非目标 ZIP 部件保持字节一致；完整批量服务复验为2行、5台（1级3台、不在范围2台），历史错误为空。范围仅为 OOXML 目标部件定位，不改变标准业务、模板、数据库或输入内容。

### QA-TR-002：PR31 独立审查修复（CLOSED，2026-10-23）

以58ba70e4为复现基线：核实明确范围排除被缺项遮蔽、逐行查表依据投影缺失、模板阻抗说明及损耗小数格式、清空输入残留旧结果、50Hz适用提示、变压器合并单元格检查。修复限既有冻结规则与25列契约，不修改冻结件/Golden/数据库；先确认足够排除的证据再调整判断顺序，表15等仍按真实分支约束。共同清空行缺陷同时覆盖泵输出，不改泵业务算法/正式模板。旧历史不追溯改写。六项修复及预置第14行样式补齐已完成；固定c303060e的Windows CI 1130项全通过，原生包独立目录启动自检与资源审计通过。证据与四项处理决定见[PR31修复记录](docs/standards/gb20052_2024/PR31_REVIEW_FIXES.md)。本条按工程缺陷修复关闭，不代替QA-TR-001正式支持与真实窗口验收。

### QA-TR-001：GB20052 V2.1 接入（OPEN，Owner已授权实施）

依据为冻结主映射与35表校对册、EQP-STD-GB20052-001～008既有决定及Owner确认的25列输入方案。当前候选transformer实现不等同于冻结V2.1；本次从冻结数据单向派生新运行数据，完善选表/分组/插值/双损耗判级及Qt/Excel同核接入。Owner于2026-10-23明确T02非630kVA额定阻抗仅留存、不影响判级；该决定已记入EQP-STD-GB20052-002及集成设计，并由500/565/715/800kVA输入不变性测试验证。影响范围限下一版本变压器及必要多Sheet编排；泵算法、Golden、Sheet与共享配置依赖不变。具体案例/前后差异、验证计数和兼容结果在实施报告记录。不得以待测代码生成权威预期；不修改冻结源、已批准Golden、数据库迁移或中央锁。仅本条登记不代表验收通过或SUPPORTED。

2026-10-27状态收口：PR29—31既有实现、独立复核和Owner人工证据继续有效；v0.2.1正式默认装配变压器并保持IMPLEMENTED，不能继续把它描述为尚未实现。当前本项保留OPEN仅用于正式支持提升及既有未验证环境的收尾，不重新打开已关闭工程缺陷，不重做冻结映射审批。具体发布状态与本轮25项定向复核见V1_SCOPE；125%系统缩放和干净Windows限制仍保留。

2026-11-03更新：主线PR37已完成既有授权的SUPPORTED配置，本轮解压候选EXE状态检查与资源审计通过。QA-TR-001保留OPEN仅跟踪干净Windows/真实125%系统缩放等剩余环境验证，不再把支持配置提升描述为尚未实现；v0.2.1历史发布状态保持不变。

| issue_id | 原状态 | 当前表面 / 目标 | 当前风险与证据边界 |
|---|---|---|---|
| QA-RET-001 | CLOSED | Qt 批量评价验收 | Owner 实测结果 Workbook 正常但完成文案残留、批次历史不可见、打开 WPS 崩溃及文件夹 ShellExecute error 5。已修复完成/失败状态与可复制的打开失败提示；接通既有 batch_record 只读历史、加载更多；真实旧批次 2 行/4台/1级可见且原库哈希不变。补充 frozen Windows 外部启动的 DLL/PATH/Qt 插件路径清理并恢复（PyInstaller 官方说明），69 项集成定向检查通过。Owner 在普通用户目录正常解压 ZIP 后反馈功能正常，完成本机交互复验；不能将之前受限构建目录的失败归为 DLL 污染已证实。无标准解释、算法、Golden 或数据库 schema 变更。 |
| QA-RET-002 | CLOSED | 原生包启动 | Owner 反馈双击仅出现黑框；33e7be11 包在诊断进程默认数据目录复现日志文件 PermissionError，进入 Qt 前退出，同包在隔离数据目录可创建主窗口。修复日志目录/文件不可写时仅降级控制台日志，数据库异常仍原样处理，不改 ACL 或历史数据。日志与装配定向测试 8/8 通过；94bb8330 原生包在相同默认目录保留 PermissionError 警告后持续运行，Computer Use 读到首页、六个导航项及既有历史记录；Owner 双击和外部打开仍待复验。Owner 交互诊断确认父进程为正常用户 Medium；只读进程令牌检查确认其启动的 EXE 进程为 Low，文件 icacls 同时显示继承的 Low Mandatory Level。Windows 按用户与可执行文件完整性级别的较低值创建进程；此证据解释普通用户目录的写入被拒。直接运行受限构建目录 EXE 不构成正常安装验收。下一步由 Owner 在普通用户目录从 ZIP 正常解压后复验，不改 ACL、不提升管理员权限；Owner 按普通目录解压 ZIP 后反馈正常，本机交互复验通过。 |
| QA-RET-003 | CLOSED | Windows 桌面打包 | Owner 确认正常解压后功能正常，但运行时出现控制台黑框；改为 Windows windowed 打包，并将构建资源诊断写入显式状态文件以兼容无 stdout 的环境。ee64e131 新包 PE Subsystem=2（Windows GUI），实际启动并由窗口工具读取首页；19/19 定向测试及无 stdout/stderr 的 Qt 启停检查通过，原生 status/资源审计通过。主会话以 GUI 子系统和实际启动证据完成此项验收；Owner 授权最终核查后合并。无业务规则或数据库变更。 |
| QA-RET-004 | CLOSED | Qt 批量线程收尾 | 最终复核复现既有时序缺陷（332d79c 已存在）：结果回调恢复按钮后、旧线程退出前重跑，旧收尾回调会清掉新线程引用。修复限定为旧线程引用存在时拒绝重入，结果提示立即更新，线程退出清理后才恢复按钮；真实 HeldThread 回归及主会话批量后台/反馈/历史/外部打开/入口/打包共37项检查通过；不改变评价、结果文件或数据库语义。 |
| QA-P1-006 | OPEN | V1_RUNTIME / Future | 资源包标为 `active` 只代表可加载，不等于其来源、范围、Golden 和支持状态均已验收；具体支持范围仍以 `V1_SCOPE.md` 为准。 |
| QA-AUD-001 | OPEN | NOT_SHIPPED / Future | `domain/devices/` 中的候选壳与 `domain/evaluation` 并存；保留供后续边界/调用证据判断，本轮不据此删除专业候选。 |
| QA-AUD-002 | OPEN | V1_RUNTIME / Future | `device_evaluators.py` 兼容门面与延迟反向导入仍增加维护和调用理解成本；保留其现有运行依赖。 |
| QA-AUD-003 | OPEN | V1_RUNTIME / Future | 电机 evaluator 使用字符串 `getattr` 调用 helper；重命名可能静默失效，需静态契约前继续保留回归。 |
| QA-AUD-005 | OPEN | V1_RUNTIME / Future | 公共设备类型、内部 Profile 与旧风机入口的路由可读性仍有结构债务；当前无错误结论证据，不合并映射。 |
| QA-AUD-006 | OPEN | V1_RUNTIME / Future | `EvaluationResult` 仍混合结果、轨迹、淘汰与质量信息；职责收敛属于独立重构，不在本轮改变契约。 |
| QA-AUD-007 | OPEN | V1_RUNTIME / Future | `metadata.py` 体量较大且混合枚举、字段映射、展示元数据与 Profile 构建；保留非泵专业字段和既有外部映射值。 |
| QA-AUD-008 | OPEN | V1_RUNTIME / Future | `device_specs.py` 导入时会就地修改 `DEVICE_SPECS`；目前作为结构风险跟踪，不扩大为规则或算法重写。 |
| QA-AUD-009 | OPEN | V1_RUNTIME / Future | 标准、字段与示例仍有多处 Python 表达，存在数据漂移风险；Canonical 仍是标准数据权威，不因台账而静默删除或改写业务数据。 |
| QA-AUD-010 | VERIFY | V1_RUNTIME / VERIFY_BEFORE_PHASE9 | **P0：** `evaluators/shared.py:_interval_hit` 的边界判定仍需标准原文与跨案例覆盖。既有 12 个开闭端点 probe 未发现错误，但不足以证明所有标准 / Golden 场景安全；无 Hotfix 授权。 |
| QA-AUD-024 | OPEN | V1_RUNTIME / Future | Application ports 的 Protocol、实现接线和导出约定尚未全部统一；保留正式批量链使用的现有端口。 |
| QA-AUD-025 | OPEN | DEV_ONLY / Future | `config/settings.py` 仍保留，但目前仅有架构边界测试读取、无运行时调用；继续跟踪该配置入口的实际用途，不把它与已退役的 V4 模板审计混为一项。 |
| QA-AUD-032 | OPEN | DEV_ONLY / Future | `src/equipeffi/__init__.py`、`pyproject.toml` 与构建入口仍有版本声明分散，可能造成追溯漂移。 |
| QA-AUD-038 | OPEN | V1_RUNTIME / Future | Writer / JSON repository 的异常路径可能丢失底层根因；诊断质量风险，不把执行错误转成业务不可判定。 |
| QA-AUD-041 | OPEN | V1_RUNTIME / VERIFY_BEFORE_PHASE9 | `json_repository.py` 缺键可能抛裸 `KeyError`，缺文件语义与线性查找仍需发布前给出结论；现有发布审计检查只构成部分缓解。 |
| QA-AUD-042 | OPEN | V1_RUNTIME / VERIFY_BEFORE_PHASE9 | V6 批量 Workbook 的高峰内存历史测量需要在最终发布候选复测。基线记录的 10,000 行结果曾达 952.0 MB、266.357 / 287.861 s；固定参考为 [332d79c](https://github.com/adgo07/EquipEffi/commit/332d79c7d999feb4047c920ecb4359655bf9440e)。旧测量不代替当前候选测量。2026-11-03源码候选复测10000行275.609秒、tracemalloc峰值1000.7 MB且无丢行/输入错误/执行错误；不等同打包EXE整机峰值，条目保持OPEN，详见本轮候选收口记录。 |
| QA-AUD-047 | OPEN | DEV_ONLY / Future | 仓库发布文档仍缺正式 LICENSE / CHANGELOG 或存在交接式说明，作为发布与维护资料风险跟踪。 |
| QA-AUD-049 | OPEN | DEV_ONLY / Future | `tools/extract_*.py` 中仍有本机 G 盘路径，换环境可能误读本地资料；通用人工校对工具未因 V4 退役而自动删除。 |
| QA-AUD-053 | OPEN | DEV_ONLY / Future | `application/ports/__init__.py` 的导出策略与子端口模块不完全一致；保留具体差异待统一。 |
| QA-P3-002 | OPEN | V1_RUNTIME / 标准映射 | Canonical pack 目前提供 `effective_date`，未提供 `superseded_by` / 废止日期等生命周期字段；软件不应私造标准生命周期规则。补齐须走标准映射流程。 |
| QA-P5-005 | OPEN | Phase 9 | v0.2.1免安装ZIP已发布；安装器、签名及新版正式发布仍未完成。本轮仅构建未发布候选，不推进Phase 9。 |
| QA-P7-001 | REGISTERED_DEVIATION | RECORD_VERSION_FIELDS | 存量历史记录中的版本字段不一定能追溯到真实源指纹；当前泵版本指纹由 pump_calculator_version.py 提供。不得为历史记录编造或回填版本，沿用既有降级展示。 |
| QA-P7-002 | REGISTERED_DEVIATION | LEGACY_RECORD_BASIS | 较早历史记录缺少完整标准依据字段。不得回填当前版本、重算或追溯改写；按既有降级文案展示。 |
| QA-P1-008 | OPEN | V1_RUNTIME / Owner 决定是否进入 M4 | `get_pack` 每次仍对整包 dict 执行 `deepcopy`；10,000 行实测约 5.759 s、约占端到端 13.6%。在审计调用方不修改返回值之前不得移除复制；固定性能参考同 [332d79c](https://github.com/adgo07/EquipEffi/commit/332d79c7d999feb4047c920ecb4359655bf9440e)。 |

## 电动机接入实施（2026-10-25）

| 编号 | 状态 | 范围 | 依据与验收 |
|---|---|---|---|
| QA-MOTOR-001 | CLOSED | GB18613六表计算内核 | Owner已确认设计/内核验收，PR33@a3e90d92、PR34@32f7da5f已合并；A.2映射/A.1源表不改，旧链实际替换已由产品PR完成；BC-01—26、数值Conformance及源格核验。效率1～100是Owner防呆决定，不是标准解释变化。 |
| QA-MOTOR-002 | CLOSED | Qt/Excel/历史闭环 | 本轮PR35真实文件复核：已复现并修复M百分比格式冲突、无预建结果格的扩展行、全合法终态批次来源缺失、查表说明受Decimal上下文影响；本轮独立21项复验通过；55d66f6d的完整Windows CI run40183041126共1191项通过、exit0，Owner已确认代码/工程验收可合并；不改冻结映射、模板列或数据库。 V6.2保留20列，保护泵/变压器；旧模板说明固定区及再导入、混合批次、状态投影、候选入口及原生验收。实现前后证据随实施报告记录，不提前宣布SUPPORTED。 |
| QA-MOTOR-003 | CLOSED | 人工验收反馈 | 2026-10-25 Owner确认d03fe1cf候选的分设备统计和批次历史均正确；WPS频率文本、K正偶数无下拉、第104行追加、保存重开均正常。对应EQP-STD-GB18613-009；固定版本及证据见实施报告。此项关闭不代表完整CI或正式支持验收通过。 |
| QA-MOTOR-004 | CLOSED | 完整测试进程退出 | 00e27733 的 Windows CI run40180005924：1178项OK，Qt工作线程静止、窗口与QApplication显式清理完成，真实进程退出码0，完整workflow成功。保留失败/异常与活动线程失败门禁；未删测试或吞退出码。原生人工操作证据独立记录，本轮后续提交仍须各自CI。 |

| QA-MOTOR-005 | CLOSED | PR34独立审查修复 | 先复现空category_id误报包故障、生成器单位转换受外部Decimal上下文影响；核对pytest收集、Conformance语义/schema、直查显示精度与口径不符时追溯。修复限电机内核/生成器/验证材料，不改冻结源表、泵/变压器、历史或支持状态；不借此提前接通产品；已修复并通过motor unittest 26项、核心pytest 24项及45个subtest，11条向量自动schema校验。证据见docs/standards/gb18613_2020/PR33_PR34_REVIEW_FIXES.md。 |

## P0 / Hotfix 状态

当前仍列为 P0 的活动项只有 `QA-AUD-010`，状态 `VERIFY`。未登记获准 Hotfix；该项需补足标准原文与 Golden 证据后再判断是否需要最小修复。

## 退役与历史记录边界

本轮从当前台账移除仅对应已删除旧入口、V4 读写/校验链、Web/Android 上传与旧 JSON/JSONL 服务的问题，以及重复的 Phase 处置、旧 blocker 和已结束复验流水。退役表示不再维护该表面，不表示历史候选算法、非泵计算器、标准数据或旧记录已被重新计算或认证。Approved Golden、Canonical、冻结标准资产及历史记录保持原样。

## PR38 UI审查（2026-10-29）

QA-UI-038：修复及本地复验完成，最终Head CI待确认。标准库首显列宽延后适配、QSS最大高度警告、记录时间本地化，以及截图测试失败后的二次TypeError。仅修Presentation与测试，保持历史UTC快照、业务结果和支持状态；验证与合并记录沿用docs/ui/UI_FAMILY_EXECUTION_20261028.md。

## 三标准默认发布配置收口（2026-10-27）

| 编号 | 状态 | 范围与验收边界 |
|---|---|---|
| QA-MOTOR-006 | OPEN | Owner在具体收尾建议后要求状态说明与变压器／电机收口同时推进。下一候选0.2.2默认开放已验收GB18613六表、提供既有V6.2，变压器及该电机支持投影为SUPPORTED；不扩大到高压／永磁等设备。核验默认装配、CLI／环境兼容、三设备混合批次、旧V6/V6.1输入、历史快照及发布资源一致性。代码、独立复核、CI与候选包证据齐备后据实收口；不得以既有映射确认代替本次配置验证。 |

QA-TR-001的正式支持收尾与本项共用同一PR及验证，不再创建第二套实现任务。原问题006供电对象、变压器自动温度换算和辅助参数补录的既有边界保持不变。泵示例002已获Owner明确确认2960为误写，本项目按2950修正并注明；不改通用算法。

QA-MOTOR-006进展：e0cf17a实现默认三设备及支持投影；执行者233项／241子测试通过，主会话独立41项／4074子测试通过（exit0）。旧快照与数据库哈希保持；算法、资源、模板、Golden及锁无diff。保持OPEN等待本轮完整CI、新候选包及交付核验，不重复打开既有工程验收。

QA-MOTOR-006审查补记（2026-10-28）：PR37@212d2a82的状态文档混用已发布与候选事实，入口及批次测试未隔离外部电机开关，旧V6.1审计异常未结构化处理。登记后最小修正文档、测试环境与关闭路径回归、审计异常、MSI版本来源及过时测试名；不改变业务规则或兼容开关语义。验证结果追加到既有电机实施记录。

本轮定向结果：开关0联合35项/14子测试通过，未设置及1各17项/12子测试通过，真实exit0；未变更产品src/模板/标准资产。QA-MOTOR-006整体保持OPEN，由PR37后续新Head CI与候选交付验收收口。

### QA-BOILER-001 2026-11-17实施续记

## 2026-11-17：锅炉Stage C实施授权（19列最终方案）

Owner已批准统一工业锅炉A:S共19列（覆盖PR48旧25列稿）：F显式类别含形态/燃烧方式/冷凝基准，G燃料，H对应额定容量，I额定压力，J低位热值，K挥发分，L唯一被评价热效率；M:O等级限值，P结论，Q照片，R用户备注，S自动备注。低热值生物质O条件作为设计限定值输入，其余分支输出；禁止残留输出充当输入。详见本轮[实施记录](docs/standards/gb24500_2020/PRODUCT_INTEGRATION_20261117.md)。

授权范围为固定式水介质蒸汽/热水已确认分支、共享Application/Qt/Record及V6.7批量和Windows未发布候选；有机热载体未开放，混烧合法无法判定。001已答口径及002保持，不改主映射/源表/Approved Golden/中央锁/migrations，不提升SUPPORTED、不合并或发布。QA-BOILER-001继续OPEN。

QA-BOILER-001兼容差异：`REGISTERED_DEVIATION`，legacy generic EvaluationService/JSON锅炉资产KEEP/VERIFY，仍保留旧设计效率/电加热等级语义；本轮正式候选Qt与V6.7通过新BoilerAnalysisService同核接入。disposition：保留兼容资产、不得作为新产品正确性来源，迁移另行专属任务；不扩大重构。证据与当前测试见锅炉实施记录。

QA-BOILER-001摘要读取复核：本机全量诊断实测V6.7的永磁1/100/1000/10000行批次完成后，既有列表读取未移除大明细，既有不可变摘要断言失败；大批次列表另出现SQLite临时读取错误。定位到既有`_LIST_COLUMNS`仅枚举V6.5/V6.6，V6.7漏接。最小修复只给原摘要投影增加V6.7与boiler_row_evidence，load_batch_record仍读完整原快照；不改schema、缓存或记录内容。以同设备回归及锅炉10000行列表/详情复验验证。

### QA-AIR-WATER-001 通风机、鼓风机和潜水电泵评价候选

状态 `OPEN`。按 GB 19761—2020 表1～4、GB 28381—2026 表1～6、GB 32030—2022 表1～6增加候选评价核。业务影响限新候选入口，既有评价核保持兼容。验证覆盖源行及区间、同口径指标、端点和待决路径。标准解释边界沿用 EQP-STD-GB19761-001～003、EQP-STD-GB28381-001～006、EQP-STD-GB32030-001。

### QA-V68-001 V6.8 经 WPS 重存后无法导入

状态 OPEN。Windows WPS 表格 12.1.0.29670 实测打开、填写、保存、重开 V6.8 时，工作簿级配置命名范围去掉了工作表名「配置」外的可选单引号，空压机 H/I 列相同的验证规则合并为一个包含两个完整区域的 sqref。两者均保留原地址与适用范围。现有模板结构校验拒绝该工作簿。限定修复为接受这两种等价序列化，继续检查区域、唯一性、类型、运算符及公式。原模板与计算规则保留。证据目录为 outputs/all-standards/native-review。

进一步核对两版原 XML，配置第3至8行在 FR/FS 后回退到 FL，WPS 原生重存会删掉这六行的 FL:FO 共24格。V6.8 派生时仅按列号整理单元格顺序，保留原坐标和值，历史 V6.7 字节不动。WPS 对修复模板重开后逐格核实24格及三个合成样例；回归覆盖缺列、重复范围、公式及地址变化。当前等待最终原生候选复核。
2026-11-25补核 GB 32030—2022 §§5.2.2～5.2.4、5.3.2～5.3.4 与产品标准关键原页。既有候选大中型及污水污物泵要求手工提供三级效率扣减，且三级路径不检查产品标准工况，可能把效率达标但扬程不足判为三级。依 JB/T 11916—2025 §5.2.3、GB/T 24674—2021 §5.2.6 的下偏差原文，拟由未扣容差基值精确推导4.5%幅值，并按主标准分级条件核对已明确的三级扬程；大中型轴流三级衔接见 EQP-STD-GB32030-002。验证原页、同效率不同扬程、缺扬程、临界等号、型号及现有 Excel 字段兼容。范围限本轮候选的两族，标准源表与原PDF只读。

### QA-EXT-REAUDIT-001 多标准候选的业务适用性与追溯复核

状态 OPEN。受验代码 `16701fec21c1`。需分别复验以下四项，保留各自关闭证据。

- GB 32030 小型与混流三级扣减允许无依据输入。QX 0.55 kW、49.2%、被评44%、填6个百分点即返回三级；混流保证效率51%、被评40%、填12个百分点也返回三级。关联 QA-AIR-WATER-001 与 GB32030-001/002；另查三族第5章引用的验收条件、井用表5，以及额定/规定流量的字段文案。
- 已确认的潜水电泵三级规则调整前后，相同输入可以得到不同等级，却写入完全相同的计算器版本、规则版本及资源哈希。须保留旧记录并区分计算规则身份。
- GB 19577 表6注限定名义工况，当前表单无法表达已知越界；GB 19576 专用机组缺静压时被统一阻断，需核对专用型条件，避免要求无依据补零。
- GB/T 36561 第7.5条表12，候选只收空炉损耗功率，主映射已允许直接报告的合规功率比。按同一箱式炉60 kW/950℃验证20%与12 kW两条资料路径。

[源页、复现实例与验收边界](docs/governance/ALL_STANDARDS_COVERAGE_REAUDIT_20261125.md)。本条登记工程发现，既有标准解释及冻结资产状态仍以其权威台账为准。
