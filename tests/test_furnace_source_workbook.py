"""第七章分项表值及源页纠正，经正式应用入口执行。"""
from contextlib import closing
from datetime import date
from decimal import Decimal
from pathlib import Path
import re
import unittest

from openpyxl import load_workbook

from equipeffi.application.services.extended_analysis import ExtendedRequest
from equipeffi.composition import create_extended_analysis_service


BOOK = Path(__file__).resolve().parents[1] / "specs/equipment_efficiency/source_standards/gbt36561_2018/data/GBT36561_2018_TABLE_VALUES.xlsx"
GRADES = ("一等", "二等", "三等")


def number_list(text):
    return [Decimal(n) for n in re.findall(r"\d+(?:\.\d+)?", text)]


class FurnaceSourceWorkbookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.service = create_extended_analysis_service(with_persistence=False)
        with closing(load_workbook(BOOK, read_only=True, data_only=True)) as book:
            cls.rows = list(book["正文表值"].values)

    def cells(self, number):
        return [r for r in self.rows if str(r[1]) == str(number)]

    def assess(self, profile, **facts):
        return self.service.evaluate(ExtendedRequest(
            {"category_id": "furnace_" + profile, **{k: str(v) for k, v in facts.items()}}, date(2026, 11, 25)
        )).ui_conclusion

    def test_table8_all_26_specifications_and_strict_source_symbols(self):
        cells = self.cells(8)
        self.assertEqual(len(cells), 78)
        furnace_labels = {"井式炉/中温炉": "井式中温炉", "井式炉/回火炉": "井式回火炉",
                          "井式炉/气体渗碳(氮)炉": "井式气体渗碳（氮）炉"}
        for offset in range(0, len(cells), 3):
            first = cells[offset]
            _, name = first[2].split(" ", 1)
            facts = {"furnace": furnace_labels.get(name, name)}
            condition = first[7].split("；")[0]
            numbers = number_list(condition)
            if numbers:
                # Original PDF p.11 has >65, although the historical workbook shows ≥65.
                input_value = numbers[-1]
                if len(numbers) == 1 and (">" in condition or name == "台车炉"):
                    input_value += Decimal("0.01")
                facts["rated_temperature" if "℃" in condition else "rated_power"] = input_value
            profile = "comparable_fuel" if first[6] == "kgce/t" else "comparable_electric"
            for grade, row in zip(GRADES, cells[offset:offset + 3]):
                # PDF p.11: both 辊底炉 first-grade ceilings use a strict less-than sign.
                expected = "无法判定" if name == "辊底炉" and grade == "一等" else grade
                with self.subTest(cell=row[0]):
                    self.assertEqual(self.assess(profile, **facts, reported_consumption=row[5]), expected)
            high = Decimal(str(cells[offset + 2][5])) + Decimal(".001")
            self.assertEqual(self.assess(profile, **facts, reported_consumption=high), "等外")

    def test_table10_both_measurement_points_in_all_temperature_groups(self):
        cells = self.cells(10)
        self.assertEqual(len(cells), 60)
        for offset in range(0, 60, 6):
            row = cells[offset]
            name = row[2].replace("/内热式", "（内热式）").replace("/外热式", "（外热式）")
            temp = number_list(row[7].split("；")[0])[0]
            for shell in range(3):
                for door in range(3):
                    with self.subTest(row=row[0], shell=shell, door=door):
                        conclusion = self.assess("surface_rise", furnace=name, rated_temperature=temp,
                                                 shell_rise=cells[offset + shell][5], door_rise=cells[offset + 3 + door][5])
                        self.assertEqual(conclusion, f"炉壳温升：{GRADES[shell]}；炉门或炉盖温升：{GRADES[door]}")

    def test_table11_all_16_time_limits_and_overruns(self):
        cells = self.cells(11)
        self.assertEqual(len(cells), 16)
        for row in cells:
            parts = row[7].split("；")
            facts = dict(furnace=row[2], large_volume="否")
            if row[2] != "底装料立式多用炉":
                facts["rated_temperature"] = number_list(parts[0])[0]
                numbers = number_list(parts[1])
                facts["heated_volume"] = (numbers[0] + numbers[-1]) / 2 if len(numbers) > 1 else numbers[0] / 2
            for increment, expected in ((0, "符合"), (Decimal(".0001"), "不符合")):
                with self.subTest(cell=row[0], increment=increment):
                    self.assertEqual(self.assess("heatup_time", **facts, heatup_time=Decimal(str(row[5])) + increment),
                                     expected)

    def test_table12_all_30_grading_thresholds(self):
        cells = self.cells(12)
        self.assertEqual(len(cells), 30)
        for offset in range(0, 30, 3):
            row = cells[offset]
            kind = row[2].split("/")[-1] if row[2].startswith("间歇式/") else row[2].split("/")[0]
            first = row[7].split("；")[0]
            power = number_list(first)[0] + (Decimal(".01") if ">" in first else 0)
            for grade, cell in zip(GRADES, cells[offset:offset + 3]):
                with self.subTest(cell=cell[0]):
                    self.assertEqual(self.assess("idle_loss", furnace=kind, rated_temperature=950, rated_power=power,
                                                 special_furnace="否", idle_loss_ratio_percent=cell[5]), grade)
