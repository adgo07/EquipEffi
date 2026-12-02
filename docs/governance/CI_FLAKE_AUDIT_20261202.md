# 偶发测试核查与跨日回归

核查快照为 `fbef48ad`。近 14 天的 37 次 GitHub Actions 运行中，21 次成功、4 次失败、12 次取消。四次失败中有两条测试在 Windows 长短路径拼写不同时会误报，主线已有修复。另在当前快照复现并修正了 8 条 Qt 与锅炉记录测试的午夜误报。

## CI 运行与重试

统计窗口为北京时间 2026-11-18 16:00 至 2026-12-02 16:00，左闭右开，包含全部 workflow、分支和触发来源。为查找同一版本重跑改判的记录，另从 2026-10-02 00:00 UTC 起翻页核对 477 次运行，覆盖 5 个 workflow，成功 309 次、失败 75 次、取消 93 次。按 workflow ID 和 HEAD SHA 分组，未发现同组既成功又失败的运行。取消单独计数。

读取 75 次失败运行的各次 attempt 日志，并检查有重复 attempt 的取消运行，共读取 79 份日志。两次显式重跑分别是[同一运行两次失败](https://github.com/adgo07/EquipEffi/actions/runs/37643198266)和[同一运行三次取消](https://github.com/adgo07/EquipEffi/actions/runs/37349014306)。同一 SHA 上不同 workflow 各自的红绿不能证明同一测试间歇失败。

| 近 14 天全部失败运行 | 从失败日志得到的原因 | 已核实的处理 |
| --- | --- | --- |
| [46099931238](https://github.com/adgo07/EquipEffi/actions/runs/46099931238) | 发布审计和已评审泵计算器源码指纹与当次实现不匹配 | 后续提交 `4eeaa53c` 更新指纹及默认诊断；属版本差异。 |
| [46550960474](https://github.com/adgo07/EquipEffi/actions/runs/46550960474) | Qt 下载路径断言和原生入口 mock 受 Windows 临时目录的长短拼写影响。同次运行还含旧测试对象缺少 `standard_code` 及依赖方向错误 | `3bb3b981` 已将路径断言改为文件身份比较、将构建夹具根目录规范化，并单独修复测试对象与依赖。 |
| [46821408891](https://github.com/adgo07/EquipEffi/actions/runs/46821408891) | 桌面和工作簿测试夹具未跟随新版测试支持状态和标准代码 | `1dd048b8` 已修正夹具。 |
| [46826333800](https://github.com/adgo07/EquipEffi/actions/runs/46826333800) | 安装脚本重装后仍读到旧内容，断言收到 `old`，期望 `new` | `6ab8cf8b` 修复相对路径复制并增加原生包重装检查。 |

## 当前快照的可复现问题

`test_phase3_qt_unified.py` 和 `test_phase7_analysis_history.py` 的 5 条泵用例，以及锅炉默认请求、扩展设备逐标准 Qt 单台分析、变压器切换窗口后读取历史的 3 条用例，都先构造请求或写历史记录，然后再次读取 `date.today()` 作为期望值。请求生成后如果本地刚好跨日，产品正确保留了前一日，测试却期望后一日。此项来源于本地对照实验；上述四次 CI 日志均未报告这个签名。

在相同的 Python 3.12、Qt offscreen 和仓库快照下，将页面与测试所读日期替换为同一个可控日期。对照组日期不变；泵的跨日组在第一次有效 `AnalysisPage._collect_request()` 返回后从 2026-11-30 推进至 2026-12-01。其余 3 条在第一次有效 `analyze_and_record()` 返回后切换到次日；锅炉请求保留其原生默认日期工厂。测试仍执行原来的 Qt、Application 与 SQLite 流程，未修改系统时钟。

| 对照 | 修复前 | 修复后 |
| --- | ---: | ---: |
| 日期不变 | 8/8 通过 | 8/8 通过 |
| 请求生成或记录写入后跨日 | 0/8 通过，每条用例各出现日期断言失败 | 8/8 通过 |
| 五个测试模块完整回归 | 未运行 | 103/103 通过，0 失败、0 错误、0 跳过 |

Qt 用例在生成请求时固定页面读取的本地日期，断言比较该次操作的日期。锅炉请求的 `default_factory` 在类定义时绑定真实 `date.today`；测试核对默认日期属于构造请求前后读取的本地日期，并断言持久化值精确等于该请求。新增的跨日检查在同一已打开的页面连续评价两天，再打开两条历史记录，逐条核对各自的日期和独立 ID。复验命令为 `python -m unittest tests.unit.test_phase3_qt_unified tests.unit.test_phase7_analysis_history tests.test_boiler_product tests.test_extended_product_flow tests.unit.test_qt_standard_selection -q`。本轮仅修改测试和该记录。
