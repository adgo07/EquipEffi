"""GB 19762 泵计算器的边界、早退和原始查表证据。"""

from decimal import Decimal
from pathlib import Path
import unittest
from unittest.mock import patch

from equipeffi.domain.common.enums import Conclusion
from equipeffi.domain.evaluation.evaluator_registry import EVALUATOR_FACTORIES
from equipeffi.infrastructure.standards.json_repository import JsonStandardRepository


ROOT = Path(__file__).resolve().parents[2]
PUMP_EXAMPLE = {
    "suction": "单吸", "flow_m3h": "100", "head_m": "50",
    "rated_speed_rpm": "2900", "stages": "1", "pump_efficiency": "80",
}
PUMP_EXAMPLES = {
    "pump_water": dict(PUMP_EXAMPLE, category="单级单吸"),
    "pump_chemical": dict(PUMP_EXAMPLE, category="单级石油化工离心泵"),
}


class CentrifugalPumpLookupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.standards = JsonStandardRepository(ROOT)

    def evaluate(self, profile: str, values: dict):
        inputs = {"record_id": f"TEST-{profile}", **values}
        return EVALUATOR_FACTORIES[profile]().evaluate(inputs, self.standards.get_pack(profile))

    def test_pump_examples_return_grade_and_source_evidence(self):
        all_ids = []
        for profile in ("pump_water", "pump_chemical"):
            with self.subTest(profile=profile):
                result = self.evaluate(profile, PUMP_EXAMPLES[profile])
                self.assertEqual(result.conclusion, Conclusion.LEVEL_1)
                self.assertTrue(result.standard_reference.get("standard_code"))
                standard_step = next(item for item in result.trace if item.get("step_type") == "标准查询结果")
                self.assertTrue(standard_step.get("data_ids"))
                all_ids.extend(standard_step["data_ids"])
        self.assertEqual(len(all_ids), len(set(all_ids)))

    def test_empty_pump_inputs_return_structured_result(self):
        for profile in ("pump_water", "pump_chemical"):
            with self.subTest(profile=profile):
                self.assertEqual(self.evaluate(profile, {}).conclusion, Conclusion.UNABLE_TO_JUDGE)

    def test_chemical_pump_lookup_preserves_standard_pack_data_id(self):
        """石油化工离心泵表2规则行优先返回标准包记录ID。"""
        result = self.evaluate("pump_chemical", dict(PUMP_EXAMPLES["pump_chemical"]))
        self.assertEqual(result.lookups[0]["data_id"], "GB19762-R000012")
        standard_step = next(item for item in result.trace if item.get("step_type") == "标准查询结果")
        self.assertEqual(standard_step["data_ids"], ["GB19762-R000012"])

    def test_chemical_pump_normal_lookup_preserves_standard_source_pages(self):
        """石化泵正常公式查表应保留GB 19762表2的PDF来源页。"""
        result = self.evaluate("pump_chemical", dict(PUMP_EXAMPLES["pump_chemical"]))
        self.assertEqual(result.lookups[0]["source_pages"], "8-9")

    def test_chemical_pump_normal_lookup_preserves_table_and_clause(self):
        """石化泵正常公式查表应保留表2和公式条款上下文。"""
        result = self.evaluate("pump_chemical", dict(PUMP_EXAMPLES["pump_chemical"]))
        lookup = result.lookups[0]
        self.assertEqual(lookup["table"], "表2")
        self.assertEqual(lookup["source_clause"], "表2/公式(4)~(7)")

    def test_chemical_pump_normal_lookup_preserves_query_context_and_match_status(self):
        """石化泵正常公式查表应保留泵型、流量、比转速和命中状态。"""
        result = self.evaluate("pump_chemical", dict(PUMP_EXAMPLES["pump_chemical"]))
        lookup = result.lookups[0]
        self.assertEqual(lookup["matching"], "泵级数类型+流量+比转速")
        conditions = lookup["query_conditions"]
        self.assertEqual(conditions["category"], "单级石油化工离心泵")
        self.assertEqual(conditions["pump_kind"], "单级")
        self.assertEqual(conditions["flow_m3h"], "100")
        self.assertEqual(conditions["head_m"], "50")
        self.assertEqual(conditions["rated_speed_rpm"], "2900")
        self.assertEqual(conditions["stages"], "1")
        self.assertEqual(conditions["suction"], "单吸")
        self.assertEqual(conditions["pump_efficiency"], "80")
        self.assertEqual(conditions["specific_speed"], str(result.calculated_metrics["比转速"]))
        self.assertEqual(lookup["match_status"], "命中")
        self.assertEqual(lookup["source_clause"], "表2/公式(4)~(7)")

    def test_chemical_pump_missing_efficiency_retains_calculation_and_lookup(self):
        """石化泵缺少泵效率时仍保留公式计算、三级阈值和查表来源。"""
        values = dict(PUMP_EXAMPLES["pump_chemical"])
        values.pop("pump_efficiency")
        result = self.evaluate("pump_chemical", values)
        self.assertEqual(result.conclusion, Conclusion.UNABLE_TO_JUDGE)
        self.assertEqual(result.missing_fields, ["泵效率"])
        self.assertEqual(result.actual_metrics, {})
        self.assertEqual(result.comparisons, [])
        self.assertEqual(result.calculated_metrics["计算流量_m3/h"], Decimal("100"))
        self.assertEqual(result.calculated_metrics["单级扬程_m"], Decimal("50"))
        self.assertEqual(result.calculated_metrics["输出功率_kW"], Decimal("13.6250"))
        self.assertEqual(
            result.calculated_metrics["基准效率_%"],
            Decimal("72.994964439329567466446659598229238364944975446517"),
        )
        self.assertEqual(
            result.calculated_metrics["效率修正值_%"],
            Decimal("1.60640509593763907460258422095108102009021526342"),
        )
        self.assertEqual(
            result.calculated_metrics["规定点效率_%"],
            Decimal("71.388559343391928391844075377278157344854760183097"),
        )
        self.assertEqual(result.limits, {
            "1级效率_%": Decimal("75.388559"),
            "2级效率_%": Decimal("72.388559"),
            "3级效率_%": Decimal("65.388559"),
        })
        self.assertEqual(len(result.lookups), 1)
        lookup = result.lookups[0]
        self.assertEqual(lookup["table"], "表2")
        self.assertEqual(lookup["data_id"], "GB19762-R000012")
        self.assertEqual(lookup["match_status"], "命中")
        self.assertEqual(lookup["query_conditions"]["pump_efficiency"], "")
        self.assertEqual(lookup["eta0_formula"], "η0=ηb-Δη")
        standard_step = next(item for item in result.trace if item.get("step_type") == "标准查询结果")
        self.assertEqual(standard_step["data_ids"], ["GB19762-R000012"])

    def test_chemical_multistage_missing_stage_retains_flow_candidates_and_context(self):
        """多级石化泵缺级数时保留已确定流量对应的表2比转速候选。"""
        result = self.evaluate("pump_chemical", {
            "category": "多级石油化工离心泵",
            "suction": "单吸",
            "flow_m3h": 100,
            "head_m": 100,
            "rated_speed_rpm": 2900,
            "pump_efficiency": 80,
        })
        self.assertEqual(result.conclusion, Conclusion.UNABLE_TO_JUDGE)
        self.assertEqual(result.missing_fields, ["级数"])
        self.assertEqual(result.actual_metrics, {"泵效率_%": Decimal("80")})
        self.assertEqual(result.calculated_metrics, {"输出功率_kW": Decimal("27.2500")})
        self.assertEqual(result.comparisons, [])
        self.assertEqual(len(result.lookups), 1)
        lookup = result.lookups[0]
        self.assertEqual(lookup["table"], "表2")
        self.assertEqual(lookup["matching"], "泵级数类型+流量+比转速（级数缺失）")
        self.assertEqual(lookup["match_status"], "级数未提供")
        self.assertEqual(lookup["category"], "多级")
        self.assertEqual(lookup["candidate_count"], 4)
        self.assertEqual(lookup["data_ids"], [
            "GB19762-R000019", "GB19762-R000020",
            "GB19762-R000021", "GB19762-R000022",
        ])
        self.assertEqual(lookup["query_conditions"], {
            "category": "多级石油化工离心泵",
            "pump_kind": "多级",
            "flow_m3h": "100",
            "head_m": "100",
            "rated_speed_rpm": "2900",
            "stages": "",
            "suction": "单吸",
            "pump_efficiency": "80",
            "specific_speed": "",
        })
        self.assertEqual(
            [(row["data_id"], row["ns_min"], row["ns_max"]) for row in lookup["candidate_rows"]],
            [
                ("GB19762-R000019", "20", "60"),
                ("GB19762-R000020", "60", "120"),
                ("GB19762-R000021", "120", "210"),
                ("GB19762-R000022", "210", "300"),
            ],
        )
        self.assertTrue(lookup["no_interpolation"])
        standard_step = next(item for item in result.trace if item.get("step_type") == "标准查询结果")
        self.assertEqual(standard_step["data_ids"], lookup["data_ids"])

    def test_chemical_multistage_missing_stage_q300_retains_closed_flow_boundary(self):
        """多级石化泵缺级数时Q=300仍保留5<Q≤300的开闭边界。"""
        result = self.evaluate("pump_chemical", {
            "category": "多级石油化工离心泵",
            "flow_m3h": 300,
            "head_m": 100,
            "rated_speed_rpm": 2900,
            "pump_efficiency": 80,
        })
        self.assertEqual(result.conclusion, Conclusion.UNABLE_TO_JUDGE)
        self.assertEqual(result.missing_fields, ["级数"])
        lookup = result.lookups[0]
        self.assertEqual(lookup["match_status"], "级数未提供")
        self.assertEqual(lookup["candidate_count"], 4)
        self.assertEqual(lookup["query_conditions"]["flow_m3h"], "300")
        self.assertTrue(all(
            row["flow_boundary"] == {
                "min": 5,
                "max": 300,
                "min_inclusive": False,
                "max_inclusive": True,
            }
            for row in lookup["candidate_rows"]
        ))
        self.assertEqual(lookup["data_ids"], [
            "GB19762-R000019", "GB19762-R000020",
            "GB19762-R000021", "GB19762-R000022",
        ])

    def test_water_multistage_missing_stage_retains_flow_candidate_and_context(self):
        """多级清水泵缺级数时保留表3流量候选和已填参数。"""
        result = self.evaluate("pump_water", {
            "category": "多级",
            "suction": "单吸",
            "flow_m3h": 100,
            "head_m": 100,
            "rated_speed_rpm": 2900,
            "pump_efficiency": 80,
        })
        self.assertEqual(result.conclusion, Conclusion.UNABLE_TO_JUDGE)
        self.assertEqual(result.missing_fields, ["级数"])
        self.assertEqual(result.actual_metrics, {"泵效率_%": Decimal("80")})
        self.assertEqual(result.calculated_metrics, {"输出功率_kW": Decimal("27.2500")})
        self.assertEqual(result.limits, {})
        self.assertEqual(result.comparisons, [])
        self.assertEqual(len(result.lookups), 1)
        lookup = result.lookups[0]
        self.assertEqual(lookup["table"], "表3")
        self.assertEqual(lookup["matching"], "泵型+流量+级数（级数缺失）")
        self.assertEqual(lookup["match_status"], "级数未提供")
        self.assertEqual(lookup["category"], "多级")
        self.assertEqual(lookup["candidate_count"], 1)
        self.assertEqual(lookup["data_ids"], ["GB19762-T3-07"])
        self.assertEqual(lookup["query_conditions"], {
            "category": "多级",
            "flow_m3h": "100",
            "head_m": "100",
            "rated_speed_rpm": "2900",
            "stages": "",
            "suction": "单吸",
            "pump_efficiency": "80",
            "specific_speed": "",
        })
        self.assertEqual(lookup["candidate_rows"], [{
            "data_id": "GB19762-T3-07",
            "type": "多级",
            "q_min": "5",
            "q_max": "100",
            "flow_boundary": {
                "min": 5,
                "max": 100,
                "min_inclusive": True,
                "max_inclusive": True,
            },
            "ci": ["139.33", "142.33", "150.33"],
        }])
        standard_step = next(item for item in result.trace if item.get("step_type") == "标准查询结果")
        self.assertEqual(standard_step["data_ids"], lookup["data_ids"])

    def test_invalid_numeric_text_is_reported_as_unable(self):
        values = dict(PUMP_EXAMPLES["pump_water"], flow_m3h="不是数字")
        result = self.evaluate("pump_water", values)
        self.assertEqual(result.conclusion, Conclusion.UNABLE_TO_JUDGE)
        self.assertIn("有效数值", result.explanation)

    def test_water_pump_normal_lookup_preserves_standard_source_pages(self):
        """清水泵正常公式查表应保留GB 19762表3的PDF页码范围。"""
        result = self.evaluate("pump_water", dict(PUMP_EXAMPLES["pump_water"]))
        self.assertEqual(result.lookups[0]["source_pages"], "9-10")

    def test_water_pump_normal_lookup_preserves_query_context_and_match_status(self):
        """清水泵正常公式查表应保留输入条件和命中状态。"""
        result = self.evaluate("pump_water", dict(PUMP_EXAMPLES["pump_water"]))
        lookup = result.lookups[0]
        self.assertEqual(lookup["matching"], "泵型+流量")
        self.assertEqual(lookup["query_conditions"], {
            "category": "单级单吸",
            "flow_m3h": "100",
            "head_m": "50",
            "rated_speed_rpm": "2900",
            "stages": "1",
            "suction": "单吸",
            "pump_efficiency": "80",
        })
        self.assertEqual(lookup["match_status"], "命中")
        self.assertEqual(lookup["source_clause"], "6.1、6.2、表3")

    def test_water_pump_missing_efficiency_retains_calculation_and_lookup(self):
        """清水泵缺少泵效率时仍保留公式计算、三级阈值和查表来源。"""
        values = dict(PUMP_EXAMPLES["pump_water"])
        values.pop("pump_efficiency")
        result = self.evaluate("pump_water", values)
        self.assertEqual(result.conclusion, Conclusion.UNABLE_TO_JUDGE)
        self.assertEqual(result.missing_fields, ["泵效率"])
        self.assertEqual(result.actual_metrics, {})
        self.assertEqual(result.comparisons, [])
        self.assertEqual(result.calculated_metrics["计算流量_m3/h"], Decimal("100"))
        self.assertEqual(result.calculated_metrics["单级扬程_m"], Decimal("50"))
        self.assertEqual(result.calculated_metrics["输出功率_kW"], Decimal("13.6250"))
        self.assertIn("比转速", result.calculated_metrics)
        self.assertEqual(Decimal(str(result.calculated_metrics["C1"])), Decimal("161.33"))
        self.assertEqual(Decimal(str(result.calculated_metrics["C2"])), Decimal("163.33"))
        self.assertEqual(Decimal(str(result.calculated_metrics["C3"])), Decimal("168.33"))
        self.assertEqual(result.limits, {
            "1级效率_%": Decimal("79.786165"),
            "2级效率_%": Decimal("77.786165"),
            "3级效率_%": Decimal("72.786165"),
        })
        self.assertEqual(len(result.lookups), 1)
        lookup = result.lookups[0]
        self.assertEqual(lookup["table"], "表3")
        self.assertEqual(lookup["data_id"], "GB19762-T3-01")
        self.assertEqual(lookup["match_status"], "命中")
        self.assertEqual(lookup["query_conditions"]["pump_efficiency"], "")
        standard_step = next(item for item in result.trace if item.get("step_type") == "标准查询结果")
        self.assertEqual(standard_step["data_ids"], ["GB19762-T3-01"])

    def test_water_pump_keeps_calculated_and_lookup_outputs(self):
        water = self.evaluate("pump_water", PUMP_EXAMPLES["pump_water"])
        self.assertIn("输出功率_kW", water.calculated_metrics)
        self.assertIn("比转速", water.calculated_metrics)
        self.assertTrue(water.lookups)

    def test_multistage_pumps_require_stage_count_for_single_stage_head(self):
        for device_type, category in (("pump_water", "多级"), ("pump_chemical", "多级石油化工离心泵")):
            values = dict(PUMP_EXAMPLES[device_type])
            values.update({"category": category})
            values.pop("stages", None)
            result = self.evaluate(device_type, values)
            with self.subTest(device_type=device_type):
                self.assertEqual(result.conclusion, Conclusion.UNABLE_TO_JUDGE)
                self.assertIn("级数", result.missing_fields)

    def test_multistage_pumps_reject_non_integer_stage_count(self):
        for device_type, category in (("pump_water", "多级"), ("pump_chemical", "多级石油化工离心泵")):
            values = dict(PUMP_EXAMPLES[device_type])
            values.update({"category": category, "stages": "1.5"})
            result = self.evaluate(device_type, values)
            with self.subTest(device_type=device_type):
                self.assertEqual(result.conclusion, Conclusion.UNABLE_TO_JUDGE)
                self.assertNotIn("级数", result.missing_fields)
                self.assertEqual(result.evaluation_status, "INVALID_INPUT")
                self.assertIn("STAGES_INVALID", result.issue_codes)
                self.assertIn("正整数", result.explanation)

    def test_pump_range_miss_retains_actual_and_calculated_metrics(self):
        cases = (
            ("pump_water", {"category": "单级单吸", "suction": "单吸", "stages": "1", "flow_m3h": "0.1", "head_m": 50, "rated_speed_rpm": 2900, "pump_efficiency": 80}),
            ("pump_chemical", {"category": "单级石油化工离心泵", "suction": "单吸", "stages": "1", "flow_m3h": "0.1", "head_m": 50, "rated_speed_rpm": 2900, "pump_efficiency": 80}),
        )
        for device_type, values in cases:
            result = self.evaluate(device_type, values)
            with self.subTest(device_type=device_type):
                self.assertEqual(result.conclusion, Conclusion.NOT_APPLICABLE)
                self.assertEqual(result.actual_metrics["泵效率_%"], 80)
                self.assertIn("比转速", result.calculated_metrics)
                self.assertIn("输出功率_kW", result.calculated_metrics)
                self.assertTrue(result.lookups)
                self.assertIn("未命中", result.lookups[0]["match_status"])
                self.assertTrue(result.lookups[0]["data_ids"])
                self.assertTrue(result.standard_reference["clause"])

    def test_water_pump_flow_range_miss_preserves_standard_source_pages(self):
        """清水泵流量未命中早退仍应保留表3的PDF来源页。"""
        result = self.evaluate("pump_water", {
            "category": "单级单吸",
            "suction": "单吸",
            "stages": "1",
            "flow_m3h": "0.1",
            "head_m": 50,
            "rated_speed_rpm": 2900,
            "pump_efficiency": 80,
        })
        self.assertEqual(result.conclusion, Conclusion.NOT_APPLICABLE)
        self.assertEqual(result.lookups[0]["source_pages"], "9-10")

    def test_chemical_pump_range_miss_preserves_standard_source_pages(self):
        """石化泵流量/比转速未命中早退应保留表2的PDF来源页。"""
        result = self.evaluate("pump_chemical", {
            "category": "单级石油化工离心泵",
            "suction": "单吸",
            "stages": "1",
            "flow_m3h": "0.1",
            "head_m": 50,
            "rated_speed_rpm": 2900,
            "pump_efficiency": 80,
        })
        self.assertEqual(result.conclusion, Conclusion.NOT_APPLICABLE)
        self.assertEqual(result.lookups[0]["source_pages"], "8-9")

    def test_water_pump_category_and_suction_conflict_does_not_silently_recalculate(self):
        """类别已说明单吸时，冲突的单双吸字段不能静默折半流量。"""
        result = self.evaluate("pump_water", {
            "category": "单级单吸清水离心泵",
            "suction": "双吸",
            "stages": "1",
            "flow_m3h": 100,
            "head_m": 50,
            "rated_speed_rpm": 2900,
            "pump_efficiency": 80,
        })
        self.assertEqual(result.conclusion, Conclusion.UNABLE_TO_JUDGE)
        self.assertIn("单双吸", result.explanation)
        self.assertEqual(result.actual_metrics["泵效率_%"], Decimal("80"))
        self.assertEqual(result.calculated_metrics["输出功率_kW"], Decimal("13.6250"))
        lookup = result.lookups[0]
        self.assertEqual(lookup["match_status"], "设备类别与单双吸冲突")
        self.assertEqual(lookup["category"], "单级单吸")
        self.assertEqual(lookup["suction"], "双吸")
        self.assertEqual(lookup["candidate_types"], ["单级单吸", "单级双吸"])
        self.assertEqual(lookup["source_pages"], "9-10")
        self.assertEqual(
            lookup["data_ids"],
            ["GB19762-T3-01", "GB19762-T3-02", "GB19762-T3-03", "GB19762-T3-04"],
        )
        standard_step = next(item for item in result.trace if item.get("step_type") == "标准查询结果")
        self.assertEqual(standard_step["data_ids"], lookup["data_ids"])

    def test_water_pump_unknown_category_does_not_default_to_single_stage(self):
        """未知清水泵型不得用默认单级/单吸计算比转速。"""
        result = self.evaluate("pump_water", {
            "category": "未知清水泵",
            "flow_m3h": 100,
            "head_m": 50,
            "rated_speed_rpm": 2900,
            "pump_efficiency": 80,
        })
        self.assertEqual(result.conclusion, Conclusion.UNABLE_TO_JUDGE)
        self.assertEqual(result.category_status, "UNRESOLVED")
        self.assertEqual(result.evaluation_status, "INVALID_INPUT")
        self.assertIn("CATEGORY_UNRESOLVED", result.issue_codes)
        self.assertFalse(result.calculated_metrics)
        self.assertFalse(result.lookups)

    def test_water_pump_uses_pdf_open_upper_boundary_for_flow_bins(self):
        values = {
            "category": "单级单吸", "suction": "单吸", "stages": "1", "head_m": 50,
            "rated_speed_rpm": 2900, "pump_efficiency": 80,
        }
        lower = self.evaluate("pump_water", {**values, "flow_m3h": 300})
        upper = self.evaluate("pump_water", {**values, "flow_m3h": Decimal("300.0001")})
        self.assertEqual(str(lower.calculated_metrics["C1"]), "161.33")
        self.assertEqual(str(upper.calculated_metrics["C1"]), "162.33")
        lookup = next(item for item in upper.trace if item.get("step_type") == "公式计算")
        self.assertEqual(lookup["data_id"], "GB19762-T3-02")
        self.assertFalse(lookup["flow_boundary"]["min_inclusive"])
        self.assertTrue(lookup["flow_boundary"]["max_inclusive"])

    def test_water_pump_double_suction_closed_upper_flow_uses_half_flow_formula(self):
        """GB 19762-2025表3双吸600 m³/h仍属闭上限档并按半流量计算。"""
        result = self.evaluate("pump_water", {
            "category": "单级双吸",
            "suction": "双吸",
            "stages": "1",
            "flow_m3h": 600,
            "head_m": 50,
            "rated_speed_rpm": 2900,
            "pump_efficiency": 90,
        })
        self.assertEqual(result.conclusion, Conclusion.LEVEL_1)
        self.assertEqual(result.calculated_metrics["计算流量_m3/h"], Decimal("300"))
        self.assertEqual(result.calculated_metrics["C1"], Decimal("161.33"))
        self.assertEqual(result.calculated_metrics["C2"], Decimal("163.33"))
        self.assertEqual(result.calculated_metrics["C3"], Decimal("168.33"))
        lookup = result.lookups[0]
        self.assertEqual(lookup["data_id"], "GB19762-T3-03")
        self.assertEqual(lookup["source_pages"], "9-10")
        self.assertEqual(lookup["flow_boundary"], {
            "min": "50", "max": "600",
            "min_inclusive": True, "max_inclusive": True,
        })
        self.assertEqual(result.limits["1级效率_%"], Decimal("88.434211"))

    def test_water_pump_double_suction_flow_600_switches_to_open_upper_band(self):
        """双吸泵Q=600闭合于表3-03，超过600后进入表3-04且仍按半流量计算。"""
        common = {
            "category": "单级双吸",
            "suction": "双吸",
            "stages": "1",
            "head_m": 50,
            "rated_speed_rpm": 2900,
            "pump_efficiency": 90,
        }
        lower = self.evaluate("pump_water", {**common, "flow_m3h": Decimal("600")})
        upper = self.evaluate("pump_water", {**common, "flow_m3h": Decimal("600.0001")})
        self.assertEqual(lower.conclusion, Conclusion.LEVEL_1)
        self.assertEqual(upper.conclusion, Conclusion.LEVEL_1)
        self.assertEqual(lower.lookups[0]["data_id"], "GB19762-T3-03")
        self.assertEqual(upper.lookups[0]["data_id"], "GB19762-T3-04")
        self.assertEqual(upper.calculated_metrics["计算流量_m3/h"], Decimal("300.00005"))
        self.assertEqual(upper.lookups[0]["flow_boundary"], {
            "min": "600", "max": "20000",
            "min_inclusive": False, "max_inclusive": True,
        })
        self.assertEqual(
            tuple(upper.calculated_metrics[f"C{i}"] for i in range(1, 4)),
            (Decimal("162.33"), Decimal("163.33"), Decimal("168.33")),
        )
        self.assertEqual(upper.limits["1级效率_%"], Decimal("87.434212"))

    def test_water_pump_multistage_q100_closed_upper_uses_single_stage_head(self):
        """GB 19762-2025表3多级Q=100闭上限应除级数计算单级扬程。"""
        result = self.evaluate("pump_water", {
            "category": "多级",
            "suction": "单吸",
            "flow_m3h": 100,
            "head_m": 100,
            "rated_speed_rpm": 2900,
            "stages": 2,
            "pump_efficiency": 90,
        })
        self.assertEqual(result.conclusion, Conclusion.LEVEL_1)
        self.assertEqual(result.calculated_metrics["计算流量_m3/h"], Decimal("100"))
        self.assertEqual(result.calculated_metrics["单级扬程_m"], Decimal("50"))
        self.assertEqual(
            result.calculated_metrics["比转速"],
            Decimal("93.823603448604507505014701083136622423532335781578"),
        )
        self.assertEqual(result.calculated_metrics["输出功率_kW"], Decimal("27.2500"))
        self.assertEqual(
            {result.calculated_metrics[f"C{i}"] for i in range(1, 4)},
            {Decimal("139.33"), Decimal("142.33"), Decimal("150.33")},
        )
        lookup = result.lookups[0]
        self.assertEqual(lookup["data_id"], "GB19762-T3-07")
        self.assertEqual(lookup["flow_boundary"], {
            "min": "5", "max": "100",
            "min_inclusive": True, "max_inclusive": True,
        })
        self.assertEqual(result.limits["1级效率_%"], Decimal("75.575297"))

    def test_water_pump_light_multistage_vertical_and_horizontal_keep_distinct_rows(self):
        """轻型多级立式/卧式泵应分别命中表3-09/表3-10，且Q=300闭上限仍折算单级扬程。"""
        common = {
            "flow_m3h": 300,
            "head_m": 100,
            "rated_speed_rpm": 2900,
            "suction": "单吸",
            "stages": 2,
            "pump_efficiency": 90,
        }
        expected = {
            "轻型多级立式": ("GB19762-T3-09", (Decimal("137.33"), Decimal("139.33"), Decimal("144.33")), Decimal("85.016873")),
            "轻型多级卧式": ("GB19762-T3-10", (Decimal("140.33"), Decimal("142.33"), Decimal("147.33")), Decimal("82.016873")),
        }
        for category, (data_id, coefficients, level_one) in expected.items():
            with self.subTest(category=category):
                result = self.evaluate("pump_water", {**common, "category": category})
                self.assertEqual(result.conclusion, Conclusion.LEVEL_1)
                self.assertEqual(result.calculated_metrics["计算流量_m3/h"], Decimal("300"))
                self.assertEqual(result.calculated_metrics["单级扬程_m"], Decimal("50"))
                self.assertEqual(
                    result.calculated_metrics["比转速"],
                    Decimal("162.50724812217753784673278280082570542858815880464"),
                )
                self.assertEqual(
                    tuple(result.calculated_metrics[f"C{i}"] for i in range(1, 4)),
                    coefficients,
                )
                lookup = result.lookups[0]
                self.assertEqual(lookup["data_id"], data_id)
                self.assertEqual(lookup["source_pages"], "9-10")
                self.assertEqual(lookup["flow_boundary"], {
                    "min": "5", "max": "300",
                    "min_inclusive": True, "max_inclusive": True,
                })
                self.assertEqual(result.limits["1级效率_%"], level_one)

    def test_water_pump_multistage_flow_100_switches_to_open_upper_band(self):
        """普通多级泵Q=100属于表3-07，超过100后才进入表3-08。"""
        common = {
            "category": "多级",
            "suction": "单吸",
            "head_m": 100,
            "rated_speed_rpm": 2900,
            "stages": 2,
            "pump_efficiency": 90,
        }
        lower = self.evaluate("pump_water", {**common, "flow_m3h": Decimal("100")})
        upper = self.evaluate("pump_water", {**common, "flow_m3h": Decimal("100.0001")})
        self.assertEqual(lower.conclusion, Conclusion.LEVEL_1)
        self.assertEqual(upper.conclusion, Conclusion.LEVEL_1)
        self.assertEqual(lower.lookups[0]["data_id"], "GB19762-T3-07")
        self.assertEqual(upper.lookups[0]["data_id"], "GB19762-T3-08")
        self.assertEqual(lower.lookups[0]["flow_boundary"], {
            "min": "5", "max": "100",
            "min_inclusive": True, "max_inclusive": True,
        })
        self.assertEqual(upper.lookups[0]["flow_boundary"], {
            "min": "100", "max": "3000",
            "min_inclusive": False, "max_inclusive": True,
        })
        self.assertEqual(
            tuple(lower.calculated_metrics[f"C{i}"] for i in range(1, 4)),
            (Decimal("139.33"), Decimal("142.33"), Decimal("150.33")),
        )
        self.assertEqual(
            tuple(upper.calculated_metrics[f"C{i}"] for i in range(1, 4)),
            (Decimal("140.33"), Decimal("142.33"), Decimal("150.33")),
        )

    def test_chemical_pump_uses_pdf_open_upper_boundaries_at_ns_60_and_120(self):
        values = {
            "category": "单级石油化工离心泵", "flow_m3h": 100,
            "head_m": 50, "rated_speed_rpm": 2900, "pump_efficiency": 80,
            "suction": "单吸", "stages": "1",
        }
        for ns, expected_min, expected_max, min_inclusive, max_inclusive in (
            (Decimal("60"), Decimal("60"), Decimal("120"), True, False),
            (Decimal("120"), Decimal("120"), Decimal("210"), True, True),
        ):
            with self.subTest(ns=ns), patch(
                "equipeffi.domain.evaluation.evaluators.pump._specific_speed",
                return_value=(ns, {"比转速": ns}),
            ):
                result = self.evaluate("pump_chemical", values)
            self.assertEqual(result.conclusion, Conclusion.LEVEL_1)
            boundary = result.lookups[0]["specific_speed_boundary"]
            self.assertEqual(Decimal(str(boundary["min"])), expected_min)
            self.assertEqual(Decimal(str(boundary["max"])), expected_max)
            self.assertEqual(boundary["min_inclusive"], min_inclusive)
            self.assertEqual(boundary["max_inclusive"], max_inclusive)

    def test_chemical_pump_flow_lower_boundary_is_open_at_q5(self):
        """GB 19762-2025表2第一流量档为5<Q≤300，Q=5不得被判级。"""
        result = self.evaluate("pump_chemical", {
            "category": "单级石油化工离心泵",
            "suction": "单吸",
            "stages": "1",
            "flow_m3h": Decimal("5"),
            "head_m": 50,
            "rated_speed_rpm": 2900,
            "pump_efficiency": 80,
        })
        self.assertEqual(result.conclusion, Conclusion.NOT_APPLICABLE)
        self.assertIn("要求总流量QBEP大于5", result.explanation)
        self.assertEqual(result.actual_metrics["泵效率_%"], Decimal("80"))
        self.assertEqual(result.calculated_metrics["计算流量_m3/h"], Decimal("5"))
        self.assertEqual(result.lookups[0]["match_status"], "流量档位未命中：总流量低于开区间下界")
        self.assertFalse(result.lookups[0]["flow_ranges"][0].get("min_inclusive", True))

        inside = self.evaluate("pump_chemical", {
            "category": "单级石油化工离心泵",
            "suction": "单吸",
            "stages": "1",
            "flow_m3h": Decimal("5.0001"),
            "head_m": 50,
            "rated_speed_rpm": 2900,
            "pump_efficiency": 80,
        })
        self.assertEqual(inside.conclusion, Conclusion.LEVEL_1)
        self.assertFalse(inside.lookups[0]["flow_boundary"]["min_inclusive"])

    def test_chemical_pump_flow_q300_uses_closed_upper_band_and_formula_evidence(self):
        """石化泵Q=300仍属5<Q≤300档，并保留规定点效率计算过程。"""
        result = self.evaluate("pump_chemical", {
            "category": "单级石油化工离心泵",
            "suction": "单吸",
            "stages": "1",
            "flow_m3h": 300,
            "head_m": 100,
            "rated_speed_rpm": 2900,
            "pump_efficiency": 90,
        })
        self.assertEqual(result.conclusion, Conclusion.LEVEL_1)
        self.assertEqual(result.calculated_metrics["计算流量_m3/h"], Decimal("300"))
        self.assertEqual(result.calculated_metrics["单级扬程_m"], Decimal("100"))
        self.assertEqual(
            result.calculated_metrics["比转速"],
            Decimal("96.627387853203055182367085849108176464830043275893"),
        )
        self.assertIn("基准效率_%", result.calculated_metrics)
        self.assertIn("效率修正值_%", result.calculated_metrics)
        self.assertIn("规定点效率_%", result.calculated_metrics)
        lookup = result.lookups[0]
        self.assertEqual(lookup["data_id"], "GB19762-R000012")
        self.assertEqual(lookup["offsets"], ["4", "1", "-6"])
        self.assertTrue(lookup["eta0_uses_delta"])
        self.assertEqual(lookup["flow_boundary"], {
            "min": 5, "max": 300,
            "min_inclusive": False, "max_inclusive": True,
        })
        self.assertEqual(lookup["specific_speed_boundary"], {
            "min": 60, "max": 120,
            "min_inclusive": True, "max_inclusive": False,
        })
        self.assertEqual(result.limits["1级效率_%"], Decimal("80.867618"))

    def test_chemical_multistage_lookup_retains_stage_count_and_single_stage_head(self):
        """多级化工泵应保留级数及除级数后的单级扬程，便于复核公式。"""
        result = self.evaluate("pump_chemical", {
            "category": "多级石油化工离心泵",
            "suction": "单吸",
            "flow_m3h": 100,
            "head_m": 100,
            "rated_speed_rpm": 2900,
            "stages": 2,
            "pump_efficiency": 80,
        })
        self.assertEqual(result.conclusion, Conclusion.LEVEL_1)
        self.assertEqual(result.calculated_metrics["单级扬程_m"], Decimal("50"))
        lookup = result.lookups[0]
        self.assertEqual(lookup["stages"], "2")
        self.assertEqual(lookup["parameters"]["单级扬程_m"], "50")
        self.assertEqual(lookup["data_id"], "GB19762-R000020")

    def test_chemical_multistage_q300_uses_eta0_without_delta_at_ns162(self):
        """石化多级泵Q=300、ns≈162.5命中闭区间并按η0=ηb计算。"""
        result = self.evaluate("pump_chemical", {
            "category": "多级石油化工离心泵",
            "suction": "单吸",
            "flow_m3h": 300,
            "head_m": 100,
            "rated_speed_rpm": 2900,
            "stages": 2,
            "pump_efficiency": 90,
        })
        self.assertEqual(result.conclusion, Conclusion.LEVEL_1)
        self.assertEqual(result.calculated_metrics["计算流量_m3/h"], Decimal("300"))
        self.assertEqual(result.calculated_metrics["单级扬程_m"], Decimal("50"))
        self.assertEqual(
            result.calculated_metrics["比转速"],
            Decimal("162.50724812217753784673278280082570542858815880464"),
        )
        self.assertEqual(result.calculated_metrics["效率修正值_%"], Decimal("0"))
        self.assertEqual(
            result.calculated_metrics["规定点效率_%"],
            result.calculated_metrics["基准效率_%"],
        )
        lookup = result.lookups[0]
        self.assertEqual(lookup["data_id"], "GB19762-R000021")
        self.assertEqual(lookup["stages"], "2")
        self.assertEqual(lookup["offsets"], ["1", "-1", "-5"])
        self.assertFalse(lookup["eta0_uses_delta"])
        self.assertEqual(lookup["flow_boundary"], {
            "min": 5, "max": 300,
            "min_inclusive": False, "max_inclusive": True,
        })
        self.assertEqual(lookup["specific_speed_boundary"], {
            "min": 120, "max": 210,
            "min_inclusive": True, "max_inclusive": True,
        })
        self.assertEqual(result.limits["1级效率_%"], Decimal("76.267562"))

    def test_chemical_pump_q_above_99999_is_allowed_by_open_upper_flow_range(self):
        """表2第二流量档为Q>300，无人为99999上限。"""
        result = self.evaluate("pump_chemical", {
            "category": "单级石油化工离心泵",
            "suction": "单吸",
            "stages": "1",
            "flow_m3h": Decimal("100000"),
            "head_m": 5000,
            "rated_speed_rpm": 2900,
            "pump_efficiency": 80,
        })
        self.assertEqual(result.conclusion, Conclusion.LEVEL_3)
        self.assertEqual(result.calculated_metrics["比转速"], Decimal("93.823603448604507505014701083136622423532335781577"))
        lookup = result.lookups[0]
        self.assertEqual(lookup["data_id"], "GB19762-R000016")
        self.assertIsNone(lookup["flow_boundary"]["max"])
        self.assertFalse(lookup["flow_boundary"]["min_inclusive"])

    def test_chemical_pump_prescribed_point_rule_at_ns210_retains_zero_delta_and_offsets(self):
        """表2的120≤ns≤210档应记录η0=ηb及三级偏移量。"""
        values = {
            "category": "单级石油化工离心泵",
            "suction": "单吸",
            "stages": "1",
            "flow_m3h": 100,
            "head_m": 50,
            "rated_speed_rpm": 2900,
            "pump_efficiency": 80,
        }
        with patch(
            "equipeffi.domain.evaluation.evaluators.pump._specific_speed",
            return_value=(Decimal("210"), {"比转速": Decimal("210")}),
        ):
            result = self.evaluate("pump_chemical", values)
        self.assertEqual(result.conclusion, Conclusion.LEVEL_1)
        self.assertEqual(result.calculated_metrics["效率修正值_%"], Decimal("0"))
        lookup = result.lookups[0]
        self.assertFalse(lookup["eta0_uses_delta"])
        self.assertEqual(lookup["offsets"], ["3", "1", "-6"])
        self.assertEqual(lookup["data_id"], "GB19762-R000013")

    def test_chemical_pump_ns_range_miss_retains_open_closed_specific_speed_bounds(self):
        """比转速未命中时仍应保留表2各档的开闭端点。"""
        values = {
            "category": "单级石油化工离心泵",
            "suction": "单吸",
            "stages": "1",
            "flow_m3h": 100,
            "head_m": 50,
            "rated_speed_rpm": 2900,
            "pump_efficiency": 80,
        }
        with patch(
            "equipeffi.domain.evaluation.evaluators.pump._specific_speed",
            return_value=(Decimal("300.0001"), {"比转速": Decimal("300.0001")}),
        ):
            result = self.evaluate("pump_chemical", values)
        self.assertEqual(result.conclusion, Conclusion.NOT_APPLICABLE)
        ranges = result.lookups[0]["specific_speed_ranges"]
        self.assertFalse(ranges[-1]["min_inclusive"])
        self.assertTrue(ranges[-1]["max_inclusive"])

    def test_chemical_pump_category_and_stage_count_conflict_does_not_silently_use_single_stage(self):
        """类别已说明单级时，级数大于1不能被忽略后继续查单级标准。"""
        result = self.evaluate("pump_chemical", {
            "category": "单级石油化工离心泵",
            "suction": "单吸",
            "flow_m3h": 100,
            "head_m": 50,
            "rated_speed_rpm": 2900,
            "stages": 2,
            "pump_efficiency": 80,
        })
        self.assertEqual(result.conclusion, Conclusion.UNABLE_TO_JUDGE)
        self.assertIn("级数", result.explanation)
        self.assertEqual(result.actual_metrics["泵效率_%"], Decimal("80"))
        self.assertEqual(result.calculated_metrics["输出功率_kW"], Decimal("13.6250"))
        lookup = result.lookups[0]
        self.assertEqual(lookup["match_status"], "泵级数与设备类别冲突")
        self.assertEqual(lookup["category"], "单级")
        self.assertEqual(lookup["stages"], "2")
        self.assertEqual(lookup["candidate_types"], ["单级", "多级"])
        self.assertEqual(lookup["source_pages"], "8-9")
        self.assertEqual(len(lookup["data_ids"]), 16)
        self.assertEqual(lookup["data_ids"][0], "GB19762-R000011")
        self.assertEqual(lookup["data_ids"][-1], "GB19762-R000026")
        standard_step = next(item for item in result.trace if item.get("step_type") == "标准查询结果")
        self.assertEqual(standard_step["data_ids"], lookup["data_ids"])

    def test_chemical_pump_unknown_category_does_not_default_to_single_stage(self):
        """未知泵型不得静默按单级套用GB 19762-2025表2。"""
        result = self.evaluate("pump_chemical", {
            "category": "未知化工泵",
            "suction": "单吸",
            "stages": "1",
            "flow_m3h": 100,
            "head_m": 50,
            "rated_speed_rpm": 2900,
            "pump_efficiency": 80,
        })
        self.assertEqual(result.conclusion, Conclusion.UNABLE_TO_JUDGE)
        self.assertIn("类别", result.explanation)
        self.assertEqual(result.category_status, "UNRESOLVED")
        self.assertEqual(result.evaluation_status, "INVALID_INPUT")
        self.assertEqual(result.issue_codes, ["CATEGORY_UNRESOLVED"])
        self.assertEqual(result.actual_metrics, {})
        self.assertEqual(result.calculated_metrics, {})
        self.assertEqual(result.lookups, [])
