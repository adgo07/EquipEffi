# 内置 Excel 模板

软件从登记的 V6.10 工作簿导出最新填报版。填报版 6 的布局标记为 `v6.10-guided.v6`，可在「模板说明」查看。导入支持 V6.9、原始 V6.10 和 V6.10 填报版 1～6，并按各版表头和字段契约读取。早于 V6.9 的工作簿可将填报数据复制到新模板后再导入。

两个随包工作簿的文件哈希与工作表契约见 [模板清单](../TEMPLATE_MANIFEST.json)。原始 V6、V6.1～V6.8 资源和历史派生脚本可在固定提交 [`22d902e7`](https://github.com/adgo07/EquipEffi/tree/22d902e76f5491697bc4d8a4f191f4eb8c7eb3d9) 查阅。项目负责人提供的模板原件保存在 [模板源件目录](../../../../specs/equipment_efficiency/templates)。

填写时以当前工作簿的表头、每张设备表的填写提示和「模板说明」为准。离心泵两类设备共用同一张「离心泵」表，结果由软件计算后写入新工作簿。

`python tools/check_v6_pump_template.py` 核对离心泵工作表与正式评价字段、单位和下拉选项。`python -m unittest tests.test_v69_extended_workbook_contract` 检查内置和导出的模板结构及兼容布局。
