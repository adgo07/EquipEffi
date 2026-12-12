"""同一批设备的等级、资料问题和执行错误不能混作达标统计。"""
from copy import deepcopy
import unittest

from equipeffi.application.services.batch_summary_formatter import (
    batch_balance_lines, with_conclusion_guidance,
)


class ConclusionGuidanceTests(unittest.TestCase):
    def test_guidance_preserves_reason_and_distinguishes_scope_input_and_missing_limits(self):
        for conclusion in ("无法判定", "资料不足", "无法评价"):
            with self.subTest(label=conclusion):
                text = with_conclusion_guidance("缺少效率。", conclusion, "INSUFFICIENT_DATA")
                self.assertTrue(text.startswith("缺少效率。\n"))
                self.assertIn("补齐缺项", text)
                self.assertIn("没有适用限值", text)
        scope = with_conclusion_guidance("", "不在范围", "OUT_OF_STANDARD_SCOPE")
        self.assertIn("适用标准", scope)
        self.assertNotIn("补齐缺项", scope)
        self.assertIn("修正输入", with_conclusion_guidance("", "无法判定", "INVALID_INPUT"))

    def test_grade_or_independent_limit_or_partial_result_keeps_its_specific_explanation(self):
        for label in ("1级", "未达3级", "达到限定值", "未达到限定值", "炉壳温升：一等；炉门或炉盖温升：资料不足"):
            with self.subTest(label=label):
                self.assertEqual(with_conclusion_guidance("原说明", label, "SUCCESS"), "原说明")
                self.assertEqual(batch_balance_lines({"conclusion_quantities": {label: 1}}), ["设备台数未记录"])

    def test_invalid_quantity_and_execution_failure_have_separate_actions(self):
        summary = {"input_error_rows": 1, "input_error_quantity": 0, "execution_error_rows": 1,
                   "conclusion_quantities": {"不在范围": 3, "无法判定": 0, "未达3级": 2}}
        original = deepcopy(summary)
        text = "\n".join(batch_balance_lines(summary))
        self.assertIn("输入错误：请按问题清单修正原表", text)
        self.assertIn("执行失败：请重试", text)
        self.assertIn("不在范围：共 3 台。请核对设备类别和适用标准", text)
        self.assertNotIn("补齐缺项", text)
        self.assertEqual(summary, original)
