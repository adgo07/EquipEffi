# 测试结构

- 本目录下的 `test_*.py` 覆盖各类设备、单台分析、工作簿、历史记录及跨模块流程。例如[多标准批量矩阵](test_all_standard_batch_matrix.py)。
- `unit/` 包含计算规则、服务、Qt 页面、Excel 读写和构建工具测试。部分测试会启动离屏 Qt 或读写临时工作簿。
- [架构契约](contract/test_architecture_boundaries.py)检查模块依赖和程序入口。
- `fixtures/` 保存测试数据、数值契约及[独立验证材料](fixtures/source_evidence/README.md)。离心泵 Golden 及批准记录见[标准用例目录](../specs/equipment_efficiency/golden)。

使用 Python 3.12，在已激活的虚拟环境中从仓库根目录执行以下 PowerShell 命令。

```powershell
python -m pip install -e ".[tools,desktop,test]"
$env:QT_QPA_PLATFORM = "offscreen"
python tools/run_ci_test_suite.py
```

仅检查一个模块时可使用 `python tools/run_ci_test_suite.py --module tests.test_all_standard_batch_matrix`。运行器通过 unittest 发现用例，并在结束时检查 Qt 工作线程和窗口是否正常退出。
