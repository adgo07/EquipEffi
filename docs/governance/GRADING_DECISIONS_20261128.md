# 其余 15 项标准：影响判级的待决事项

审查基线为合并后的 master `2a17aaf`。11 月 29 日已确认冷水机组只看额定（标称）值，D03、D09 示例据此更新。以下 19 组只涉及当前产品输入和判级。优先级按影响范围、是否会把范围外或未达标设备判为达标、能否凭已有资料落地排序。P1 先定指标、适用表和三级门槛，P2 处理已知的特定场景，P3 处理表格端点或原文空缺。每个编号的完整输入、两种算法、主线实际处理及原页链接见下文同名条目。表中“资料不足”“不在范围”和“未达三级”各有独立含义。

PR #52 合并后，Owner 已批准 D01～D19 的建议。下文“主线”“现行”“待决定”均指批准前的对照基线。实施与复验见[本轮记录](GRADING_DECISIONS_IMPLEMENTATION_AFTER_52.md)。D05 以最终决定为准，只有资料已给规定扬程下流量时才核对 92% 条件。

|优先级 / 编号|设备与具体分歧|同一输入的结果|建议拍板|
|---|---|---|---|
|P1 D01|通风机通风效率或机组效率|47.0% 通风效率、42.3% 机组效率，表1为三级或未达三级|按具体表的指标，表1～3用通风机效率，表4指定机组用机组效率|
|P1 D02|潜水电泵三级容差正负号|井用实测71%，两种三级线68.4% / 75.6%；混流实测65%，三级线63.175% / 69.825%。两例均为三级或未达三级|扣减正幅值；仅对有适用引用及试验工况证据的分支生效|
|P1 D03|蒸汽吸收式冷水机耗量方向|报告明确0.4 MPa档，额定1.07：按上限二级，机械按下限一级；主线暂无法判定|用报告对应档和耗量上限；压力基准不明时请补档位|
|P1 D04|轴流通风机扩散筒和特例优先级|γ=0.35、No=6、带筒、74%：指定行三级，自身行一级；另两组见明细|带筒取点名行，无筒取自身行再加2个百分点；专用动叶条件优先，不另减可逆转修正|
|P1 D05|大中型轴流潜水泵三级流量、扬程核哪个工况|315 kW、效率74.49%；按规定扬程处7330 m³/h 得三级；按主标准字面缺三级扬程下限，无法判定|按被引用产品标准验证规定扬程处流量，要求报告给出该点；记录与主标准表述的差异|
|P1 D06|水冷单冷多联机选表|水环28 kW、IPLV(C) 6.20：表3二级；按单冷SEER缺水冷阈值，无法判定|用水冷专条及表3，按水源类型选取对应指标|
|P2 D07|离心通风机多项修正|暖通且带进气箱，效率56.5%：减幅叠加一级，取最大单项二级|先限于已核实物理组合，逐等级取最大单项减幅|
|P2 D08|鼓风机横杠与插值缺端点|螺杆机39.2 kPa、70 kJ/m³，流量2或2.25 m³/min：无法判定，借相邻行会给一级|维持缺端点不给等级|
|P2 D09|多联机及冷水机超精度报告值|风冷单冷SEER 5.495：要求报告修约值则资料不足，软件四舍五入则一级；冷水机CSPF 3.845中点可使二级变三级|沿用已按规定精度处理的报告值，欠缺时请补资料|
|P2 D10|热处理7.2适用炉型|30 kW 箱式电炉：表8单耗二等；若再将7.2套到该炉，405>400还会报不符合|按表8识别已有炉型，7.2另用于其余适用设备|
|P2 D11|发生炉煤气5500 kJ/m³的折标系数|325 m³折1 t，α=0.95为57.94 kgce/t、一等；α=1为60.99、二等|该重叠点取两单位一致的首行0.95，保留原印值和疑点|
|P2 D12|正文与资料性附录的折合重量、耗能边界|罩式炉330 kW·h：按附录一等，只凭正文当前缺质量；多用炉500 kW·h：排除气氛发生装置一等，乘1.15则二等|分别批准按适用炉型使用附录折合重量、按正文统计耗电|
|P2 D13|空炉损耗温度修正施加对象|750℃、50 kW、实测损耗10 kW：修正上限二等，修正实测比一等|修正表列限值，保留实测比|
|P3 D14|井式炉退火恰20 h|750 kW·h、1 t：系数1.7为一等，1.3为二等|优先更具体的≥20 h档|
|P3 D15|恰500℃回火|250 kW·h、1 t：归低温档三等，归高温档一等；原表两个严格不等号均未含500|保留缺值、不给分项等级|
|P3 D16|表11容积端点、A.4质量档逆序|0.20 m³、0.75 h：按0.5 h不符合，按1.0 h符合。0.10 kg按中间档K9=1.6为一等，待证则无法判定|共享容积端点取较小档；质量中间档由两侧明确不等式确定|
|P3 D17|光亮淬火无渗层K8|500 kW·h、1 t：补1为一等，缺系数则无折合重量|缺有源K8时接受其他合规报告的折合重量，不默认1|
|P3 D18|表8严格边界和台车炉65 kW|辊底炉恰300 kW·h/t或60 kgce/t：缺档或二等；65 kW台车炉380 kW·h/t：缺档或一等|保留原印不等号，只将受影响分项标为无法判定|
|P3 D19|罩式炉合金钢退火的独立空格|390 kW·h、1 t：资料不足；借邻格1.2则325 kW·h/t、一等|不借邻格，有合规折合重量时走既有报告路径|

以下材料列出原文条款、原页、演算和替代方案。热处理“一等、二等、三等”仅指第7章对应分项。潜水电泵 GB32030-005 图表差异另附在机械明细中，仅在拟自动派生该争议点时需要决定。

## GB 19761—2020 通风机

<a id="D07"></a>

### D07 · 离心通风机同时满足两项修正｜EQP-STD-GB19761-001

第4章 a)3)、a)4) 分别对双吸入、暖通用途规定一级和二级减1个百分点、三级减3个百分点，a)5) 对进口有进气箱规定各级减4个百分点。§5.3 a)3)～5)重复三级规定，原页未规定同时满足时如何合并。

**输入与结果**　暖通空调离心通风机，非双吸入，进口有进气箱，ψ=1.35、nₛ=50、机号2.5，稳定工作区最高通风机效率56.5%。表1首行首机号段为（61、58、43）%。主线返回**无法判定**。A 两项百分点相加，阈值为（56、53、36）%，结果**1级**。B 逐等级采用减幅最大的单项，阈值为（57、54、39）%，结果**2级**。只采用暖通单项则为（60、57、40）%，结果**3级**。

**建议决定**　先确认哪些设备结构组合可以叠加。在没有相互独立的减幅依据时，采用 B，避免同一阈值重复放宽。若批准 A，明确暖通和双吸入各自是否计一次，并将许可组合写入项目规则。 [第4章及表1原页 PDF 4](<../../docs/governance/device_full_acceptance_20261013/fans_submersible/gb19761_2020/page_04.png>) · [§5.3 后段原页 PDF 8](<../../docs/governance/device_full_acceptance_20261013/fans_submersible/gb19761_2020/page_08.png>) · [台账 001](<../../STANDARD_ISSUES_REGISTER.md>)

<a id="D04"></a>

### D04 · 轴流通风机的扩散筒基准与特例优先级｜EQP-STD-GB19761-001、002

第4章 b)1)给普通表3路径，b)4)对出口带扩散筒点名 `0.55≤γ<0.75、No≥10` 的表3行，对出口无扩散筒要求比表3提高2个百分点。b)3)进气箱减3个百分点，b)6)可逆转减8个百分点。b)5)仅在运行中动叶可同步调节且没有进气箱、扩散筒时规定（89.5、87、82）%。主线对普通轴流自身行与指定行不一致、以及下列组合均返回**无法判定**。

|同一组输入|A|B|
|---|---|---|
|普通轴流，γ=0.35、No=6，无进气箱、动叶不可调、不可逆转，有扩散筒，最高通风机效率74%。|用 b)4)点名行（83、79、69）%，**3级**。|用设备自身表3行（74、71、61）%，**1级**。|
|仍用 γ=0.35、No=6，改为无扩散筒，最高通风机效率76%，其余相同。|自身表3行各加2个百分点，得（76、73、63）%，**1级**。|沿用指定行后各加2个百分点，得（85、81、71）%，**3级**。|
|γ=0.35、No=6，无进气箱和扩散筒，动叶在运行中可同步调节且可逆转，最高通风机效率83%。|采用 b)5) 专用阈值（89.5、87、82）%，**3级**。|以 b)5) 专用阈值再减8个百分点，得（81.5、79、74）%，**1级**。这需要另行批准，因为 b)6) 的减幅字面基准为表3。|

**建议决定**　普通轴流采用前两行 A。带筒时使用原文点名行，无筒时按设备实际轮毂比和机号选表3后加2个百分点。对第三行建议专用阈值优先，继续单列其他尚无依据的组合。 [第4章原页 PDF 4](<../../docs/governance/device_full_acceptance_20261013/fans_submersible/gb19761_2020/page_04.png>) · [表3原页 PDF 5](<../../docs/governance/device_full_acceptance_20261013/fans_submersible/gb19761_2020/page_05.png>) · [§5.3 后段原页 PDF 8](<../../docs/governance/device_full_acceptance_20261013/fans_submersible/gb19761_2020/page_08.png>) · [台账 002](<../../STANDARD_ISSUES_REGISTER.md>)

<a id="D01"></a>

### D01 · 能效判级采用通风机效率还是机组效率｜EQP-STD-GB19761-003

§5.3 总句写最高机组效率，第4章 a)1)、a)2)、b)1)、b)2)、表1～3及§5.3分项采用通风机效率。表4及 a)6)明确使用机组效率，适用于所列外转子电动机直联前向多翼分支。

**输入与结果**　一般用途离心式、普通电机A式直联，单吸入且无进气箱，ψ=1.35、nₛ=50、机号2.5，同工作点稳定区最高通风机效率47.0%，电机效率90.0%，机组效率42.3%。按§5.2.3式(4)，`42.3% ÷ 0.90 = 47.0%`。表1首行阈值（61、58、43）%。A 按具体表的通风机效率，**3级**，与主线一致。B 以总句统一套用机组效率，42.3%低于43%，**未达3级**。

**建议决定**　采用 A。表1～3用稳定工作区最高通风机效率，符合表4适用条件的设备用最高机组效率。 [第4章与表1原页 PDF 4](<../../docs/governance/device_full_acceptance_20261013/fans_submersible/gb19761_2020/page_04.png>) · [式(4)和§5.3 总句原页 PDF 7](<../../docs/governance/device_full_acceptance_20261013/fans_submersible/gb19761_2020/page_07.png>) · [台账 003](<../../STANDARD_ISSUES_REGISTER.md>) · [标准发布登记](https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=E5046802371AE72DD293FF49D92B4913)

## GB 28381—2026 鼓风机

<a id="D08"></a>

### D08 · 工作点命中横杠或插值端点缺值｜EQP-STD-GB28381-005

第5章要求对规定范围内的未列工作点插值，附录 A.2 使用完整的升压及流量端点。表6在升压39.2 kPa时，流量2 m³/min三档均为横杠，2.5 m³/min同列为（71.8、75.4、79.0）kJ/m³。

**输入与结果**　空气、螺杆鼓风机，升压39.2 kPa，容积比能70 kJ/m³。测试流量分别为2和2.25 m³/min。A 精确命中横杠时无阈值，2.25虽在2和2.5间中点，`T(2.25)=(T(2)+T(2.5))/2` 缺左端，两项均**无法判定**，与主线一致。B 借用2.5 m³/min最近有效行，两项都因 `70≤71.8` 得**1级**，该借档规则没有原页支持。

**建议决定**　采用 A，保留所缺端点的位置。要开放这些点，需先取得发布机构的缺格说明或补值。 [表6原页 PDF 17](<../../docs/governance/device_full_acceptance_20261013/fans_submersible/gb28381_2026/page_17.png>) · [附录 A.2 原页 PDF 22](<../../docs/governance/device_full_acceptance_20261013/fans_submersible/gb28381_2026/page_22.png>) · [台账 005](<../../STANDARD_ISSUES_REGISTER.md>)

**006 的现行比较口径**　机械支撑离心鼓风机，空气，排气表压30 kPa，进口流量750 m³/h，报告多变效率82.528%。附录 A.1 一级精确阈值 `82.35+(82.60−82.35)×(750−630)/(800−630)=28059/340≈82.526470588`，全值比较为**1级**，与主线一致。仅把阈值先舍为82.53%、实测仍取82.528%，会变为**2级**。原页示例使用约等号，现有锁定 Numeric Contract 已规定全值比较，只有取得适用的规则依据后才需决定采用业务修约。001～004涉及原始试验指标推导，当前产品接收已出具报告的同口径指标。2012版按既有决定归档，2026版官方实施日期为2027-04-01。 [附录 A.1 原页 PDF 22](<../../docs/governance/device_full_acceptance_20261013/fans_submersible/gb28381_2026/page_22.png>) · [锁定 Numeric Contract §7–8](https://github.com/adgo07/Qingzhou-contracts/blob/ee5feb0cc34dbd99790500fadd0c4c932e202a20/contracts/numeric/NUMERIC_CONTRACT_V1_FROZEN.md) · [国家标准全文公开通知](https://openstd.samr.gov.cn/bzgk/std/nd?no=2702)

## GB 32030—2022 潜水电泵

<a id="D02"></a>

### D02 · 井用和混流潜水电泵三级效率容差的符号｜EQP-STD-GB32030-001

主标准表4和表6的三级均为规定效率减容差。井用 §5.4.4 式(2)指向 GB/T 12785—2014 表7二级效率系数，原页写有符号下偏差 −5%。混流 §5.5.3 通过 JB/T 10608—2017 §4.2.2 指向同一试验方法二级。主标准明确采用的流量和扬程验收条件仍需报告证明。

|设备与同组输入|A 以 5% 幅值作扣减量|B 以 −5% 作减项|
|---|---|---|
|井用充水式，15 kW。报告电动机保证效率90%、泵规定点效率80%、实测机组效率71%、流量与扬程2B通过。式(1)基值72%，表4一级74.5%、二级73.3%。|三级 `72%−72%×5%=68.4%`，**3级**。|三级 `72%−72%×(−5%)=75.6%`，71% **未达3级**，且三级门槛高于一级。|
|混流蜗壳式，型号250QHW750-14-45，45 kW、750 m³/h、14 m。JB/T 10608 表1序18印66.5%，实测机组效率65%、2B通过。主标准表6一级70.5%、二级68.8%。|三级 `66.5%−66.5%×5%=63.175%`，**3级**。|三级 `66.5%−66.5%×(−5%)=69.825%`，65% **未达3级**，且三级门槛高于二级。|

两例主线均因三级扣减待确认返回**无法判定**，旧模板手填扣减不会生成阈值。**建议决定**　项目采用 A，即先把下偏差换成正的扣减量，或等价地把有符号下偏差加到基值上。将判断适用到已确认受表7二级效率系数约束的支路，保留引用链和流量/扬程验收要求。 [主标准 §§5.4～5.5 PDF 6–8](<../../../标准原文/10. GB 32030-2022_潜水电泵能效限定值及能效等级.pdf>) · [GB/T 12785 表7原页 PDF 15](<../../docs/governance/standard_archive_20261024/gb32030_2022/work_records/S01_key_p15.png>) · [JB/T 10608 表1序18 PDF 6、§4.2.2 PDF 9](<../../../标准原文/10.潜水电泵相关/JB10608-2017 混流潜水电泵.pdf>) · [引用审查](<../../docs/standards/gb32030_2022/REFERENCE_INPUT_AUDIT_20261125.md>)

<a id="D05"></a>

### D05 · 大中型轴流三级采用哪一个工况｜EQP-STD-GB32030-002

GB 32030—2022 §5.2.4 要求三级在规定流量下的扬程符合 JB/T 11916。现行 JB/T 11916—2025 §5.2.2 对轴流的明确下限是规定扬程下流量至少为规定流量的92%。主标准表2的轴流一、二级扬程下限为规定流量下达到96%规定扬程；三级效率由 §5.2.3 及产品标准 §5.2.3 确定。

**输入与结果**　采用产品标准型号示例 QZ7960-6.8-315，315 kW、规定流量7960 m³/h、规定扬程6.8 m。构造一份边界报告：规定机组效率78%，实测74.49%，规定流量下扬程6.4 m，规定扬程下实测流量7330 m³/h。表2一、二级效率为79.5%、78.8%，三级 `78%×0.955=74.49%`。A 以产品标准的轴流条件核对，`7330≥7960×0.92=7323.2`，**3级**。B 要求主标准字面工况并等待该工况有明确的三级扬程下限，**无法判定**，与主线一致。擅自把一、二级的96%移到三级会因 `6.4<6.8×0.96=6.528` 得出未经授权的失败结论。

**建议决定**　批准 A 时，项目专门接收额定资料的规定流量及规定扬程处实测流量（或明确写明 §5.2.2 的合格证据）。如果需严格等待发布机构解释，选择 B。 [主标准表2及§5.2 原页 PDF 4–5](https://snamr.shaanxi.gov.cn/sy/ztzl/sbgxhxfpyjhx/bzcx/gjbz/202410/P020250320614810812301.pdf) · [JB/T 11916—2025 示例及§5.2.2–5.2.3 PDF 6–7](<../../../标准原文/10.潜水电泵相关/JB∕T 11916-2025 大中型潜水电泵.pdf>) · [现行版登记](https://std.samr.gov.cn/hb/search/stdHBDetailed?id=4F67245D1BBEB8C2E06397BE0A0A909B) · [台账 002](<../../STANDARD_ISSUES_REGISTER.md>)

### 大中型混流蜗壳争议点｜EQP-STD-GB32030-005

此项只在拟启用该点自动派生或要求为该争议点作统一项目口径时需要决定。当前产品已有同口径报告基值入口。JB/T 11916—2025 PDF 22 表 A.3 的3000 m³/h蜗壳 A 值原印85%，同页图 A.3 的 A 曲线约88%。A.1.3 并列提到图和表，A.3.3 式(A.5)具体指向表 A.3。独立复算用200 kW、规定流量3000 m³/h、扬程6 m、同工况试验扬程5.8 m、机组实测效率81%，电机保证效率94%、比转速350修正0、同轴且无变频。表值法的基值 `0.94×85−1.5=78.40%`，表2一级80.40%，且扬程达 `6×0.96=5.76 m`，得**1级**。图估值法的基值约 `0.94×88−1.5=81.22%`，一、二级阈值约83.22%、82.22%，三级约77.5651%，扬程亦达 `6×0.9=5.4 m`，得**3级**。将两种基值分别作为报告值输入主线，复现上述两结果。

建议保留当前报告基值路径。若明确授权该点自动取值，并同意按公式指向的原表行处理，采用表值法且保留图表差异。 [JB/T 11916—2025 A.1.3、A.3.3、表/图 A.3、表 A.4 PDF 20、22–23](<../../../标准原文/10.潜水电泵相关/JB∕T 11916-2025 大中型潜水电泵.pdf>) · [台账 005](<../../STANDARD_ISSUES_REGISTER.md>)

## 既有决定与已处理事实

- **潜水电泵**　大中型离心/混流和污水污物的4.5%相对扣减已经实现，三级分别核对适用的规定流量处扬程。小型已按 GB/T 25409—2025 §5.2.2 由电机保证效率推导三级容差。混流表2序36的6100/6200 m³/h、井用表1首三条的3.2/3.5 m³/h 已保留两个原值并拦住自动取值，可用独立确认的对应报告值。污水污物表1序78按原页51.3%执行，小型 Q250-5-5.5Z 按表3序11 的61.6%取值。这四个疑点需要正式勘误或具体报告证据。 [引用审查](<../../docs/standards/gb32030_2022/REFERENCE_INPUT_AUDIT_20261125.md>) · [台账 003～007](<../../STANDARD_ISSUES_REGISTER.md>)
- **GB 19762—2025 离心泵**　002 已由 Owner 确认附录 A.2 示例使用2950 r/min。软件继续用实际输入转速计算，用户输入2960 r/min时按2960处理。001评价日期生命周期是非阻断提示。 [台账 002](<../../STANDARD_ISSUES_REGISTER.md>)
- **GB 18613—2020 低压电机、GB 30253—2024 永磁电机**　低压电机表5/6供电对象的非阻断解释和永磁表8～10临时600 r/min锚均已获准。低压电机表6的75 W、1300 r/min三级为72.8%，略高于1300取72.0%。永磁550 r/min可在合法两端之间计算，台账的临时状态继续保留。 [Owner 决定](<../../docs/governance/owner_response_20261029/OWNER_DECISIONS_20261029.md>) · [台账永磁 003](<../../STANDARD_ISSUES_REGISTER.md>)
- **GB 19153—2019 空压机**　D01 仅评价比功率，D02 规定范围内无适用表值为无法判定。表内未列功率向上取档、压力向下取档已获准，0.75 MPa取0.7 MPa，7.5 MPa属范围外。§4.3 整机附加条件及第6章试验重算已经明确排除在当前比功率评价边界外。 [Owner 决定](<../../docs/standards/gb19153_2019/OWNER_DECISIONS.md>)
- **GB 20052—2024 变压器**　D-06 已准延期的是自动温度换算。当前软件把输入损耗直接比较，温度只作阈值出处，主线测试明确没有温度或试验证据门禁。旧审查看板提到的“未知温度即条件未证实”是历史文字。009 的辅助阻抗补录不参与现有判级，另需针对冻结二件套的具体改动批准。物理第9页已查清6300 kVA表3无励磁调压为8%、表4有载调压为7.5%，旧草稿把表3写成7%。 [接入设计](<../../docs/standards/gb20052_2024/INTEGRATION_DESIGN.md>) · [主线温度测试](<../../tests/unit/test_transformer_calculator.py>) · [原页 PDF 9](<../../docs/governance/device_full_acceptance_20261013/transformer/page_09.png>) · [台账 009](<../../STANDARD_ISSUES_REGISTER.md>)

平台依据为锁定中央 `ee5feb0cc34dbd99790500fadd0c4c932e202a20` 的 Numeric v1 与 Architecture V2.1，以及中央已合并 `829853a943c421e0b9864d84f3d94970d2ddf688` 的标准开发指南。核对分支解释、确定性数值及显示与业务比较的边界，未发现公共 Contract 冲突。

复验覆盖 17 项通风机、鼓风机、潜水泵计算器测试，以及 6 项通风机和鼓风机表格与 Application 测试，共 23 项通过，失败、错误和跳过均为 0。另以文中十一组边界输入直接调用现行内核并复核争议点两种报告基值的结果。

## 暖通

<a id="D09"></a>

### D09 · 高精度资料的修约时点和中点

合并 EQP-STD-GB21454-002 和 EQP-STD-GB19577-004。GB 21454 5.6b 和 6.1.2～6.1.3 规定相关指标精度为0.01，GB 19577 5.3注通常要求0.01，间接蒸发冷却0.1。主标准未给出可统一采用的中点规则。候选对这两项接收已按规定精度处理的数据。[GB 21454 5.6/6.1](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/device_full_acceptance_20261013/hvac/21454/p06.png) · [GB 19577 5.3](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/device_full_acceptance_20261013/hvac/19577/p13.png) · [候选代码](https://github.com/adgo07/EquipEffi/blob/2a17aaf/src/equipeffi/domain/devices/extended/climate.py)

| 同一高精度输入 | A · 补交合规报告值 | B · 软件按十进制 HALF_UP 修约至各标准要求精度后比较 |
|---|---|---|
| GB 21454，风冷单冷多联机14000 W，SEER 5.495、EERmin 3.60，表1第1行 SEER 一级5.50、EERmin 一级3.60 | 资料不足 | SEER 5.495→5.50，两指标均达一级 |
| GB 19577，舒适型风冷51 kW，额定 CSPF 3.845、额定 COPc 3.00；表1 CSPF 4.30/3.85/3.30，表2 COPc 3.40/3.20/2.80 | 资料不足 | CSPF 3.845→3.85，表1二级、表2三级，择二级。若用半偶修约，3.845→3.84，最终三级。 |

**建议 A（现行）**。若选 B，明确 HALF_UP 为软件口径，只处理上游静压等修正已完成的最终指标，保留原始值与比较值。[GB 21454 表1](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/device_full_acceptance_20261013/hvac/21454/p04.png) · [GB 19577 表1/2](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/device_full_acceptance_20261013/hvac/19577/p09.png)

<a id="D06"></a>

### D06 · 水冷单冷多联机的指标

EQP-STD-GB21454-001 剩余水冷单冷部分。3.1末句称单冷式只考核 SEER，4.4/表3专列水冷机，水环用 IPLV(C)，地埋管和地下水用 EER，表3没有 SEER 等级列。例为水冷水环单冷、名义制冷量28000 W，报告 IPLV(C) 6.20，表3首行 7.00/5.90/5.20。**A（建议）** 用水冷专条与表3，5.90≤6.20<7.00，二级。**B（现行）** 在发布机构明确前保留资料不足，即使有该 IPLV(C) 也没有可用的水冷 SEER 阈值。表1小容量风冷双指标已有决定。[3.1](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/device_full_acceptance_20261013/hvac/21454/p03.png) · [4.4](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/device_full_acceptance_20261013/hvac/21454/p04.png) · [表3](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/device_full_acceptance_20261013/hvac/21454/p05.png)

<a id="D03"></a>

### D03 · 蒸汽吸收式冷水机耗量方向与档位证据

EQP-STD-GB19577-001，联动005压力口径。3.4定义最大耗量，4.2总述使用“不应小于”，表5从一级到三级耗量递增。国家发改委原始文件 CEL 033—2025 §2.2(4) 明确耗量单位 kg/(kW·h)，附件2报告列出可勾选的0.4/0.6/0.8 MPa，未写绝压/表压。例为执行 GB/T 18431 的蒸汽双效机，检验报告已勾选对应0.4 MPa，额定1.07 kg/(kW·h)，表5该行1.05/1.10/1.19。**A（建议）** 接受报告已明确对应档位的机器，以额定耗量 1.07 比三档上限，1.05<1.07≤1.10 得二级。**B（现行）** 在方向和压力基准获确认前继续资料不足。若机械按总述作≥比较，1.07≥1.05 会给一级，增大耗量也能取得一级。采用 A 时，只有压力裸读数或档位不清仍需补资料。[3.4](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/device_full_acceptance_20261013/hvac/19577/p08.png) · [4.2](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/device_full_acceptance_20261013/hvac/19577/p09.png) · [表5](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/device_full_acceptance_20261013/hvac/19577/p11.png) · [发改委 CEL 033—2025 第2.2条及附件2](https://www.ndrc.gov.cn/xxgk/zcfb/ghxwj/202501/P020250123335750401178.pdf)

## GB/T 36561—2018 热处理第7章

<a id="D10"></a>

### D10 · 7.2 的适用路径（001）

7.2写“除表9所列炉型外”。表9实际列燃料，表8列可比单耗炉型。例为30 kW电箱式炉，报告可比单耗420 kW·h/t，另有同批产品实际单位产品能耗405 kW·h/t、按GB/T 17358核定的同单位演示基准400。**A（建议）** 用表8界定炉型，按400<420≤540得二等，7.2对此炉型不适用。**B（现行）** 表8二等仍可独立出具，但用户单独发起7.2评价时返回路径未确定。若从“表9未列炉型”字面套用7.2，将追加405>400的“不符合”。真空炉、感应设备是7.2明列示例。[表8 PDF11](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/standard_archive_20261024/gbt36561_2018/work_records/page-11.png) · [表9 PDF12](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/standard_archive_20261024/gbt36561_2018/work_records/page-12.png) · [7.2 PDF13](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/standard_archive_20261024/gbt36561_2018/work_records/page-13.png)

<a id="D11"></a>

### D11 · 发生炉煤气重叠热值（002）

式(2)/表9给出5234～5652 kJ/m³、1250～1350 kcal/m³ 时 α=0.95，第二行印586～9211 kJ/m³、1400～2200 kcal/m³，α=1.00。两个单位表达在第二行低限不相容。例为燃料加热辊底炉，热值5500 kJ/m³，统计期325 m³，折合工件1 t。α=0.95 时，5500×325×0.95/(29308×1)≈57.94 kgce/t，一等（<60）。α=1.00 时约60.99，二等（>60～100）。**A（建议）** 第一行两套计量表达一致且该点低于第二行的 kcal 下限，优先其 α=0.95，例得一等。第二行的下限仍待补证。**B（现行）** 重叠点继续无法判定。燃料油原表与正文均采用体积和体积热值，质量数据需同基准换算依据。[式(2)/表9 PDF12](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/standard_archive_20261024/gbt36561_2018/work_records/page-12.png) · [表8 PDF11](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/standard_archive_20261024/gbt36561_2018/work_records/page-11.png)

<a id="D14"></a>

### D14 · 中温井式炉保温 20 h（004）

A.5退火按<10、≥10、≥20 h分别为1.0、1.3、1.7。例为75 kW井式中温电炉，退火20 h，合格工件1 t，装载容积和重量占比各50%（K5=1），耗电750 kW·h。**A（建议）** ≥20 h行优先，式(A.4) Gz=1×1.7×1=1.7 t，750/1.7≈441.18，一等（≤460）。**B** 取≥10 h行，750/1.3≈576.92，二等（>460～590）。现行拒绝在两档间自动择一。[式(A.4) PDF22](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/standard_archive_20261024/gbt36561_2018/work_records/page-22.png) · [表 A.5 PDF23](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/standard_archive_20261024/gbt36561_2018/work_records/page-23.png) · [表8 PDF11](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/standard_archive_20261024/gbt36561_2018/work_records/page-11.png)

<a id="D15"></a>

### D15 · 500℃ 工艺温度缺口（005）

A.8/A.11列中低温回火、时效<500℃为0.4，高温回火、去应力退火>500℃为0.7。例为30 kW箱式电炉，回火500℃，合格工件1 t，装载容积与重量占比各50%，无同炉辅助工序，电量250 kW·h。**A（建议，现行）** K1 缺值，资料不足。**B** 对明确回火用低温组闭合500℃，Gz=1×0.4=0.4 t，250/0.4=625 为三等（>540～660）。若把等号给高温组，250/0.7≈357.14 则是一等。时效和去应力退火各自只有一侧工艺行，B 不顺带推导这两个工艺的缺口。[A.8 PDF24](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/standard_archive_20261024/gbt36561_2018/work_records/page-24.png) · [A.11 PDF26](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/standard_archive_20261024/gbt36561_2018/work_records/page-26.png) · [表8 PDF11](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/standard_archive_20261024/gbt36561_2018/work_records/page-11.png)

<a id="D12"></a>

### D12 · 附录计算值能否作为正文评价输入（006，两项独立决定）

- **折合重量。** 7.1.4式(3)把K1～K12连乘，罩式炉资料性式(A.9)为 Σ[Gi×(K1+K4)]×K5×K10，A.12的≤300 mm取K4=0。例为罩式电炉常规退火合格件1 t，尺寸300 mm，两项装载占比各50%，专业厂，耗电330 kW·h。**A（建议）** 承认 A.9 是该炉型可提供的折算，1×(1+0)×1×1=1 t，330/1=330为一等。**B** 正文分等只接收按式(3)有独立依据的报告折合重量，本例仅有附录数据，资料不足。A.12的0直接填入式(3)会得到零质量，330/0无定义。现行附录/通式与评价输入各自提供。[式(3) PDF12](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/standard_archive_20261024/gbt36561_2018/work_records/page-12.png) · [式(A.9) PDF25](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/standard_archive_20261024/gbt36561_2018/work_records/page-25.png) · [A.12 PDF26](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/standard_archive_20261024/gbt36561_2018/work_records/page-26.png) · [表8 PDF11](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/standard_archive_20261024/gbt36561_2018/work_records/page-11.png)
- **耗能边界。** 7.1.2注3排除保护气氛发生装置耗电，资料性A.3计入，气氛站无法单独计量时用1.15。例为45 kW箱式多用电炉，气氛站供气且不可单计，本炉用电500 kW·h、已确认折合重量1 t、无另计燃料。**A（建议）** 正文用注3，500/1=500，一等（≤540），附录值单独显示。**B** 以A.3作为该炉正文分等输入，500×1.15/1=575，二等（>540～680）。[注3 PDF12](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/standard_archive_20261024/gbt36561_2018/work_records/page-12.png) · [A.3 PDF22](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/standard_archive_20261024/gbt36561_2018/work_records/page-22.png) · [表8 PDF11](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/standard_archive_20261024/gbt36561_2018/work_records/page-11.png)

<a id="D16"></a>

### D16 · 表11共享端点与 A.4 逆序区间（008，两项独立决定）

- **共享端点。** 表11箱式炉950℃相邻≤0.2、0.2～1.0、1.0～2.5 m³对应0.5、1.0、1.5 h。例取0.20 m³、实测0.75 h、无须供需商定。**A（建议）** 公共端点进较小容积档，尊重首行明确写出的≤，本例0.75>0.50为不符合，同一规则下1.00 m³按1.00 h。**B（现行）** 共享端点而阈值有差异时无法判定。井式950℃、0.2 m³等双限值相同的点仍直接比较。[表11 PDF14](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/standard_archive_20261024/gbt36561_2018/work_records/page-14.png)
- **逆序区间。** 表A.4单件重>0.2、≤0.2～0.07、<0.07 kg，各K9=1、1.6、2.2。例为45 kW箱式多用电炉渗碳，单件0.10 kg、渗层0.60 mm、合格件1 t，K1=2.5、K8=1.0，耗电2000 kW·h。**A（建议）** 用两侧明确不等式确定中间档0.07≤m≤0.20，Gz=1×2.5×1×1.6=4 t，2000/4=500，一等。**B（现行）** K9未确定，中间档和端点无法判定。[式(A.2) PDF21](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/standard_archive_20261024/gbt36561_2018/work_records/page-21.png) · [A.2～A.4 PDF22](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/standard_archive_20261024/gbt36561_2018/work_records/page-22.png) · [表8 PDF11](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/standard_archive_20261024/gbt36561_2018/work_records/page-11.png)

<a id="D13"></a>

### D13 · 空炉损耗比的温度修正对象（009）

表12箱式≤75 kW、950℃基准为20/23/26%，续表注1说明额定<800℃乘0.9、>1050℃乘1.15。例为50 kW、750℃普通箱式炉，实测损耗10 kW，R=10/50×100=20%。**A（建议）** 修正表列上限得18/20.7/23.4%，18<20≤20.7，二等。**B** 修正实测比，20×0.9=18%≤20%，一等。当前触发修正时无法判定。该决定仅包含严格触发的两端，其他非950℃温度仍需适用阈值依据。[7.5/表12 PDF14](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/standard_archive_20261024/gbt36561_2018/work_records/page-14.png) · [续表注1 PDF15](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/standard_archive_20261024/gbt36561_2018/work_records/page-15.png)

<a id="D17"></a>

### D17 · 光亮淬火没有渗层的 K8（010）

式(A.2)要求K8，A.2给光亮淬火K1=1.0，A.3只给渗碳和碳氮共渗。例为45 kW箱式多用电炉，无渗层的光亮淬火，单件0.30 kg对应K9=1，合格量1 t，耗电500 kW·h。**A** 对确认无渗层时项目取K8=1，Gz=1×1×1×1=1 t，500 kW·h/t一等。**B（建议，现行）** 缺有源K8，附录无法给出折合重量，允许已有其他合规折合重量的报告参与评价。[式(A.2) PDF21](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/standard_archive_20261024/gbt36561_2018/work_records/page-21.png) · [A.2～A.4 PDF22](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/standard_archive_20261024/gbt36561_2018/work_records/page-22.png) · [表8 PDF11](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/standard_archive_20261024/gbt36561_2018/work_records/page-11.png)

<a id="D18"></a>

### D18 · 表8严格边界（012，两项独立决定）

- **辊底炉恰300/60。** 电加热一等<300 kW·h/t、二等>300～400，燃料一等<60 kgce/t、二等>60～100。两个设备的报告分别恰填300、60。**A（建议，现行）** 无适用等级，无法判定。**B** 把边界补给二等，300≤300≤400及60≤60≤100均二等。
- **台车电炉恰65 kW。** 表8写>65 kW，独立的表12损耗比规格写≥65 kW。例为65 kW台车电炉，报告可比单耗380 kW·h/t。**A（建议，现行）** 表8无规格行，单耗无法定等。**B** 软件将表8规格补至65 kW，380≤390，一等。[表8 PDF11](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/standard_archive_20261024/gbt36561_2018/work_records/page-11.png) · [表12 PDF14](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/standard_archive_20261024/gbt36561_2018/work_records/page-14.png)

<a id="D19"></a>

### D19 · 罩式炉合金钢独立空格（013）

A.11等温退火/球化退火高碳钢K1=1.2，合金钢格独立且空白。A.8的1.2属于箱式/台车炉路径。例为罩式电炉，1 t合金钢等温退火，工件300 mm对应K4=0，两项装载占比各50%，专业厂，耗电390 kW·h。**A（建议，现行）** K1缺值，资料不足。**B** 若批准项目补值1.2，则1×(1.2+0)×1×1=1.2 t，390/1.2=325，为一等（≤330）。B还依赖“热处理5”承认附录的折合重量口径。[A.11/A.12 PDF26](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/standard_archive_20261024/gbt36561_2018/work_records/page-26.png) · [A.8 PDF24](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/standard_archive_20261024/gbt36561_2018/work_records/page-24.png) · [表8 PDF11](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/governance/standard_archive_20261024/gbt36561_2018/work_records/page-11.png)

## GB 24500—2020 工业锅炉

固定式水介质蒸汽/热水已确认的低热值生物质采用设计下限与表列高等级分别记录，排放输入已确认不作判级门禁，混烧已明确“无法判定”。有机热载体处于已明确的暂缓范围。[现行范围与决定](https://github.com/adgo07/EquipEffi/blob/2a17aaf/docs/standards/gb24500_2020/PRODUCT_INTEGRATION_20261117.md)

## 证据缺口

- 蒸汽独立压力读数的表压/绝压转换缺 GB/T 18431 的直接依据。CEL 033—2025已支持耗量单位与报告档位。
- GB 19576-002的AEER取得、GB 29541-004和GB 37479-003的引用试验、GB 21454-003/004的附录HSPF与静压、GB 19577-003/005的B点/43℃/工况是上游试验问题。已有合规报告值时可以评价。
- 热处理原页本身不提供500℃补档值、光亮淬火K8、罩式炉合金钢空格值和表8缺失等号。GB/T 36561-003、007、011属于第9章综合评分。


GB 29541-003/005 以及 GB 37479-003 已有 Owner c 级口径。前两者分别执行 COP 正值 HALF_UP 两位和按额定制热量选组，后者执行规定指标正值 HALF_UP 两位。[标准问题台账](https://github.com/adgo07/EquipEffi/blob/2a17aaf/STANDARD_ISSUES_REGISTER.md)

专用型单元机静压另需报告证据。GB 19576—2019 第1章并列专用型机组和普通零静压机组。以恒温恒湿型、非零静压 50 Pa、合规报告 AEER 4.00 为例，若专用分支适用则表1可达一级；现行遇已知非零静压提示补适用性资料。建议保留该处理，取得对应机型的产品标准、送风条件和报告后再扩展。已有按报告指标直评的决定继续执行。[该标准主映射](../standards/gb19576_2019/STANDARD_MAPPING.md)
