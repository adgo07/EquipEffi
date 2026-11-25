# 16项标准测试用例与验收范围

本轮目标是让一个实际填报的指标，从选标准、定类别、选原表、比较等级一直走到 Qt 或 Excel 结果和历史记录。以下 16 项按程序选定版本列出。鼓风机只评价 GB 28381—2026。热处理只评价 GB/T 36561—2018 第七章及其直接引用的内容。

## 人工复验

在仓库根运行 `python tools/build_standard_review_cases.py <新目录>`，可得到统一模板格式的输入工作簿、逐行预期 CSV 和软件实际生成的结果工作簿。CSV 给出标准、工作表、行、结果单元格、用例目的及独立预期。可将输入工作簿再交给 Windows 程序“表格导入”，逐格对照 CSV。脚本在隔离的临时记录库中执行，验证原文件哈希并逐格比较；设备模拟参数与现场脱敏参数在专项测试中分别注明。工作簿适合人工复核，下面的自动化用例另覆盖全表。

自动化复跑使用项目 Python 3.12 与 `PYTHONPATH=src`。全量入口为 `python tools/run_ci_test_suite.py`。按项复跑可用 `--module tests.test_climate_source_workbooks` 等模块名，多项可重复传入 `--module`。表值核对从独立工作簿或原页坐标取得预期，计算器自带的数值只作为受验结果。

## 各设备案例

测试模块均在 [tests](../../tests/) 中；表值、公式、复原边界的原始依据见[标准映射目录](../standards/README.md)。

|标准与设备|独立依据、关键输入与预期|主要测试模块|
|---|---|---|
|GB 19762—2025 离心泵|清水与石化泵批准案例；比转速、双吸与总流量、级数、插值端点、等号、规定点资料缺失；台账额定点暂作规定点的案例单独标明条件。|unit.test_phase2_approved_golden、unit.test_phase3_golden_and_boundaries、test_inspection_pump_fan_samples、test_legacy_four_standard_boundary_workbook|
|GB 20052—2024 变压器|冻结35表589行；通过Application逐一核对3534个空载、负载损耗限值和来源坐标；容量、绕组和额定阻抗选组，同时比较空载和负载损耗；565 kVA 相邻容量插值后从722.5至722.50001 W跨级。核对资料和温度基准约束。|test_legacy_standards_application_sources、test_inspection_transformer_samples、test_legacy_four_standard_boundary_workbook|
|GB 18613—2020 低压电机|6表；按额定功率、电机型式、极数、表内无指标，比较低于/等于/高于限值，验证空格及历史模板的单位。|test_motor_standard_oracles、unit.test_motor_all_source_boundaries、test_inspection_motor_samples|
|GB 30254—2024 高压笼型三相异步电机|6表1126个功率/极数组合；电压、冷却、极数、功率及效率指标的组合；检查选表、缺值和过界，不从相邻冷却分支移用。|test_motor_standard_oracles、test_motor_hv_application、test_motor_hv_excel|
|GB 30253—2024 永磁同步电机|29表3601个独立功率/转速或极数点，逐点核对三档值或横杠；低压/高压、起动和供电、额定转速与功率、精确比较、源表无指标。|test_motor_standard_oracles、test_motor_pmsm_product、test_motor_pmsm_excel|
|GB 19153—2019 容积式空气压缩机|六表2919个源格（2502个数值、417个横杠），另核225个未列液冷分支。不同机型、冷却方式、功率向上取档与压力向下取档；4 kW、0.7 MPa、比功率7.8与7.800001跨一级/二级，0.25 MPa不借相邻压力。250 kW液冷现场样例比功率6.9正好二级。|test_legacy_standards_application_sources、test_compressor_product、test_inspection_thermal_compressor_samples|
|GB 24500—2020 工业锅炉|79条运行数据、燃料/介质/容量/压力边界，低热值输入8373.99与8374 kJ/kg，O列设计限值正值与等级独立，S列逐行来源及结果重读。|unit.test_boiler_core、test_boiler_product、test_legacy_four_standard_boundary_workbook|
|GB 19761—2020 通风机|表1～4逐源行、402个数值与3个横杠；电机型式、外转子6极边界、两类效率口径、修正和增压结构、源表位置；单台与两个工作表的批次。|test_fan_blower_standard_oracles、test_extended_batch_provenance、test_inspection_pump_fan_samples|
|GB 28381—2026 鼓风机|六表全部2847个数值及123个横杠；流量/压力端点、插值、两例附录、容积比能越低越优、效率越高越优；核实横杠与整行无可用阈值。|test_fan_blower_standard_oracles、test_extended_product_flow|
|GB 32030—2022 潜水电泵|六表75行、279逻辑格；小型、大中型、污水污物、井用、混流五族。测试规定点、机组与泵效率差别、等级偏移、表5的100 kW、缺失报告及旧V6.8其他工况。五族引用标准详见下表。|test_gb32030_source_workbook_application、test_submersible_standard_application、test_inspection_submersible_climate_furnace|
|GB 19576—2019 单元式空调|表1共13源行39等级值；普通/专用型静压、7和14 kW边界、AEER/COP/SEER的区别。2.4 kW普通风冷单冷已知越界；现场台账只列性能系数时保留SEER缺项。|test_climate_source_workbooks、test_climate_furnace_standard_rules、test_inspection_submersible_climate_furnace|
|GB 37479—2019 风管送风式空调|两表10+12个源行；静压、冷却、冷热型、大小焓差、容量分档与临界修约；不同量纲不混用。|test_climate_source_workbooks、test_climate_furnace_standard_rules|
|GB 21454—2021 多联式空调|四表5+5+4+2个源行；小容量双指标、大容量免填项、水环与地下水、低温两项COP底线。已登记解释冲突的组合亦执行断言。|test_climate_source_workbooks、test_climate_furnace_standard_rules|
|GB 29541—2013 热泵热水机|表1九个源行各五个等级；热源、加热方式、供泵与否，9.99及10 kW分档；COP=3.80的低温一次加热分别一级、二级。|test_climate_source_workbooks、test_climate_furnace_standard_rules|
|GB 19577—2024 热泵和冷水机组|表1～8的69个源行；区分名义制冷/制热量与kW，双通道、表6工况、标称及实测双值、表外范围、已确认的自动择优和附加三级底线，以及仍待核的蒸汽单位。|test_climate_source_workbooks、test_climate_furnace_standard_rules|
|GB/T 36561—2018 清洁节能热处理装备|第七章表8的26个工况，报告可比单耗和统计量两路；表9燃料、表10炉壳/炉门分项、表11的16个时限、表12的30个等级阈值；附录A直接相关折算和空格。电炉用kW·h/t，燃料炉用kgce/t。|test_furnace_source_workbook、test_furnace_chapter7、test_climate_furnace_standard_rules|

## 潜水电泵引用标准用例

|产品族|自动取得和已检验的输入|资料边界|
|---|---|---|
|小型，GB/T 25409—2025|表1～4共263个机组点行，含表4在PDF第18页续表的序127～130；表5/6电机保证值26个功率行。完整型号、规定点、级数、极数、适用结构及轴承修正分别核验。用49.2%和75.5%独立计算三级限约45.78244%。附录A原例QS25-24/2-3在明确表点上得规定值46.4993%，用精确值判级，保留原报告可填写。|单相电容运转与其他单相电机有区别。缺适用的表内电机、表外点或结构时可用有依据的规定效率。见 [小型泵用例与表源](../standards/gb32030_2022/GBT25409_2025_TABLE_POINTS.md)。|
|大中型，JB/T 11916—2025|380/660 V三相异步离心型精确表点，核对电机、泵与修正条件；采用规定流量下扬程和本产品三级扣减。|未接曲线插读、高压/永磁与表图冲突的混流点，按核实的规定机组效率走资料路径。|
|污水污物，GB/T 24674—2021|表1/2共138+103行；区分单相/三相和叶轮，核实原表空转速及51.3%的可读原格。|不从产品型号或台账电机能效等级推机组效率。非零叶片角、多级、表外等需相应产品资料。[大中型和污水泵源页](../standards/gb32030_2022/LARGE_SEWAGE_PRODUCT_POINTS.md)|
|井用，GB/T 2816—2014|表1在PDF5～31共1130行；9个重复型号。140 kW的400QJ400-80在2900和1450 r/min分别取75%和76%的泵效率。与GB/T 2818电机保证效率分开。|附录A图A.1～A.11为图像曲线。第6页三个型号与独立流量列矛盾，阻止自动取其值。三级容差符号待定。|
|混流，JB/T 10608—2017|两表49+57行；105个一致点分别走型号、规定Q/H/P两种路径。导叶式核零度叶片。|表2序36型号和流量列不一致，使用独立核实资料。三级容差符号暂保留。[五族引用与原页差异](../standards/gb32030_2022/REFERENCE_INPUT_AUDIT_20261125.md)|

附录精确表点和数据缺口另由 `test_small_pump_annex_a` 核查。五族专项模块分别为 `test_small_pump_product_points`、`test_large_sewage_pump_product_points`、`test_well_pump_product_points`、`test_mixed_submersible_guarantee_points`。组合用例另检查资料中的规定点和程序查到的规定点相冲突时，不能直接形成等级。

## 现场资料、模板与历史

本次在“设备监察”项目中按目录筛查153个 XLSX。关键词命中包括模板标题和其他设备型号，仅用实际数据行建立预期。新增脱敏回归核对三个来源的工程事实：污水提升泵电机台账有1.1 kW、380 V、50 Hz和2009版产品标准，机组效率为空；普通单元机有2.4 kW与12 kW两行，原表“性能系数 W/W”未指明SEER；箱式电阻炉系统登记了型号而额定功率、温度和损耗指标为空。同一设备复印或复制到多个工作表只计一次。另从原始工作簿内嵌的铭牌照片核对三台多联机：90 kW的APF为4.45，28 kW、56 kW的APF均为4.75。按GB 21454—2021表2分别为一级、二级、一级。90 kW设备另标有IPLV(C) 8.30，现场Excel手填“未达3级”；软件使用与所选分支匹配的APF。单元机照片表明2.85是全年性能系数，制冷量12010 W，照片没有确认静压。既有四组现场测试保留，照片和设备台账未纳入仓库或安装包。

统一V6.9有15张设备表、3张说明/配置表。分别用V6.8与V6.9测试16项标准混合、16行136台、逐行结果、加权汇总、源文件哈希及批次记录。另有同批跨标准、同标准跨工作表和旧模板资料降级测试。V6.8输入标为“额定流量下扬程”，新模板填“规定流量下扬程”；只有确需后者的结论受影响。空白模板的数量约束、选项来源和第4～1048576行的覆盖由 `test_v69_extended_workbook_contract` 检查。锅炉仍为19列。自动查表所需的额外资料按设备分支显示，Excel集中在同一设备表。

本轮工程验收记录、软件与测试环境版本、打包哈希见[本次交付记录](ALL_STANDARDS_V69_VALIDATION_20261125.md)。现存标准解释状态以[标准问题台账](../../STANDARD_ISSUES_REGISTER.md)为准。

## 统一模板 V6.10 与本轮新增决定

70行人工复验覆盖16个标准。GB 21454 表1用14 kW时的SEER 5.50分别配EERmin 2.90和2.09，预期二级和未达三级。GB 19577舒适型水冷300 kW分别用IPLV／COPc为6.00／5.10、5.20／5.30、5.19／5.30，预期为表1一级、表2一级、两个通道均未达三级。另含数据中心COPc底线和低温地板采暖的两项附加指标。每个冷水机案例均填对应的标称与实测值。旧模板仍可导入；新模板仅为冷水机增加两对可复用的附加指标，单台界面按机组显示指标名。专项回归为 `tests.test_multi_split_air_cooled_cooling_only` 和 `tests.test_chiller_automatic_channels`。每一版实际回归的范围见工程验收记录。

生成工具逐一检查当前注册的设备细类是否有样例，并用应用实际读取的各设备表行数核对预期。遗漏任一细类、少填一张设备表、出现输入错误或执行失败时，工具会列出问题。用例 `tests.test_review_case_coverage` 将唯一的轴流通风机样例移除以复现漏测。
