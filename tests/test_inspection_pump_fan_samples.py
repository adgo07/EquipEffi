"""现场监察台账脱敏回归，使用设备参数和实际缺项。

GB 19762—2025 的等级期望来自原文公式和表值独立复算。台账缺少
BEP 证据时，显式把同一设备的参数组提交为测试规定点。测试结论仅
适用于该请求。现场设备是否符合标准仍需核对性能曲线和规定点。
"""

from datetime import date
from decimal import Decimal
import unittest

from equipeffi.application.services.centrifugal_pump_analysis_service import PumpAnalysisRequest
from equipeffi.application.services.extended_analysis import ExtendedRequest
from equipeffi.composition import create_extended_analysis_service, create_pump_analysis_service


AS_OF = date(2026, 11, 25)


class InspectionPumpFanSampleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pumps = create_pump_analysis_service(with_persistence=False)
        cls.fans = create_extended_analysis_service(with_persistence=False)

    def assert_thresholds(self, result, expected):
        actual = tuple(
            Decimal(result.thresholds[f"{grade}级能效效率限值（%）"])
            for grade in (1, 2, 3)
        )
        self.assertEqual(tuple(map(Decimal, expected)), actual)

    def test_water_pump_single_and_double_suction_thresholds(self):
        # 表3规定查表用总流量。式(1)计算双吸比转速时使用一半流量。
        cases = (
            (
                PumpAnalysisRequest("单级单吸清水离心泵", AS_OF, QBEP="900", HBEP="25",
                                    speed="1480", efficiency="87", suction="单吸", stages="1"),
                "1", "GB19762-T3-02", ("86.897423", "85.897423", "80.897423"),
            ),
            (
                PumpAnalysisRequest("单级双吸清水离心泵", AS_OF, QBEP="11000", HBEP="40",
                                    speed="590", efficiency="89", suction="双吸", stages="1"),
                "3", "GB19762-T3-04", ("91.546381", "90.546381", "85.546381"),
            ),
        )
        for request, grade, rule, limits in cases:
            with self.subTest(category=request.product_category):
                result = self.pumps.evaluate(request)
                self.assertEqual("GB 19762-2025", result.standard_code)
                self.assertEqual(("pump_water", "SUCCESS", grade, rule), (
                    result.rule_profile, result.evaluation_status, result.grade, result.matched_rule_id,
                ))
                self.assertEqual(f"{grade}级", result.ui_conclusion)
                self.assert_thresholds(result, limits)

    def test_water_pump_below_minimum_flow_in_table_3(self):
        request = PumpAnalysisRequest("单级单吸清水离心泵", AS_OF, QBEP="2", HBEP="45",
                                      speed="2900", efficiency="47.5", suction="单吸", stages="1")
        result = self.pumps.evaluate(request)
        self.assertEqual("OUT_OF_STANDARD_SCOPE", result.evaluation_status)
        self.assertIsNone(result.grade)
        self.assertIsNone(result.matched_rule_id)
        self.assertEqual({}, result.thresholds)

    def test_water_pump_without_confirmed_specified_point_has_no_grade(self):
        # 该行只列通用流量、扬程和效率，无最大叶轮最高效率点说明。
        # 根据第3.1条，台账的三项通用数据不能填充本请求的规定点字段。
        request = PumpAnalysisRequest("单级单吸清水离心泵", AS_OF, speed="2900",
                                      suction="单吸", stages="1")
        result = self.pumps.evaluate(request)
        self.assertEqual(("INSUFFICIENT_DATA", "无法判定"), (
            result.evaluation_status, result.ui_conclusion,
        ))
        self.assertEqual({"流量", "扬程", "泵效率"}, set(result.missing_fields))
        self.assertIsNone(result.grade)
        self.assertIsNone(result.matched_rule_id)
        self.assertFalse(result.thresholds)

    def test_chemical_pump_grade_with_density_absent_from_archive(self):
        # Q=233.6，式(1)给出 ns≈154.37。表2该段直接取式(4)基准值，
        # 按 +3、+1、−6 个百分点给限值。第6章计算所给效率的等级无需密度。
        request = PumpAnalysisRequest("单级石油化工离心泵", AS_OF, QBEP="233.6", HBEP="18.4",
                                      speed="1475", efficiency="79.78", suction="单吸", stages="1")
        result = self.pumps.evaluate(request)
        self.assertEqual(("pump_chemical", "SUCCESS", "2", "GB19762-R000013"), (
            result.rule_profile, result.evaluation_status, result.grade, result.matched_rule_id,
        ))
        self.assertEqual("2级", result.ui_conclusion)
        self.assert_thresholds(result, ("80.184039", "78.184039", "71.184039"))

    def test_chemical_pump_with_missing_efficiency_has_no_grade(self):
        # 表2的 20≤ns<60 行，使用式(4)基准值减式(6)修正值。
        # 台账效率留空，该行可提供限值供查阅，等级比较仍需要效率。
        request = PumpAnalysisRequest("单级石油化工离心泵", AS_OF, QBEP="20.4", HBEP="39",
                                      speed="1450", suction="单吸", stages="1")
        result = self.pumps.evaluate(request)
        self.assertEqual(("pump_chemical", "INSUFFICIENT_DATA", "GB19762-R000011"), (
            result.rule_profile, result.evaluation_status, result.matched_rule_id,
        ))
        self.assertEqual(("泵效率",), result.missing_fields)
        self.assertIsNone(result.grade)
        self.assertEqual("无法判定", result.ui_conclusion)
        self.assert_thresholds(result, ("47.234417", "42.234417", "33.234417"))

    def test_fan_type_does_not_supply_standard_use_or_structure(self):
        # 台账有离心/轴流类别及部分几何参数。GB 19761—2020 第1章的用途、
        # 结构归属需补证，同时保留原表缺少可信选表参数及效率的事实。
        samples = (
            ("centrifugal_fan", {"size_number": "7"}, "请选择通风机用途或结构。"),
            ("axial_fan", {"size_number": "4.5", "hub_ratio": "0.32"}, "请选择通风机用途。"),
        )
        for category, values, reason in samples:
            with self.subTest(category=category):
                request = ExtendedRequest({"category_id": category, **values}, AS_OF)
                result = self.fans.evaluate(request)
                self.assertEqual(("GB 19761-2020", "INSUFFICIENT_DATA", "无法判定"), (
                    result.standard_code, result.evaluation_status, result.ui_conclusion,
                ))
                self.assertEqual(reason, result.explanation)
                self.assertIsNone(result.grade)
                self.assertFalse(result.thresholds)


if __name__ == "__main__":
    unittest.main()
