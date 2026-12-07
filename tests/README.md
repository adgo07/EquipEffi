# 运行测试

从仓库根目录使用 Windows CI 的测试入口。该入口发现 tests 下的 unittest 用例，并在结束时检查 Qt 线程和窗口已退出。

```powershell
$env:PYTHONPATH = 'src'
$env:QT_QPA_PLATFORM = 'offscreen'
python tools/run_ci_test_suite.py
```

[独立回归来源](fixtures/source_evidence/README.md)记录校对数据与工具读取的位置。[泵 Golden](../specs/equipment_efficiency/golden/pump_water/README.md)记录样例及其批准依据。
