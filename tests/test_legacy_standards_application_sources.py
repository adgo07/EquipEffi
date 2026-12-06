"""Independent source-workbook oracles through the composed Application services."""

from collections import defaultdict
from contextlib import closing
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
import unittest

from openpyxl import load_workbook

from equipeffi.application.services.compressor_analysis_service import CompressorAnalysisRequest
from equipeffi.application.services.transformer_analysis_service import TransformerAnalysisRequest
from equipeffi.composition import create_compressor_analysis_service, create_transformer_analysis_service
from tests.unit.test_transformer_v21_pack import read_source_cells


ROOT = Path(__file__).resolve().parents[1]
COMPRESSOR_SOURCE = ROOT / "specs/equipment_efficiency/source_standards/gb19153_2019/data/GB19153_2019_标准表值.xlsx"
COMPRESSOR_CATEGORIES = (
    "oil_injected_rotary", "variable_speed_oil_injected_rotary", "reciprocating",
    "oil_free_reciprocating", "portable_lubricated", "portable_oil_free",
)
COOLING = {
    "风冷": "AIR", "液冷": "LIQUID",
    "表内非括号值": "AIR", "表内未分冷却": None,
}
IMPEDANCE = {
    27: {"A": ("12", "36", "21"), "B": ("12", "44", "29"), "C": ("18", "50", "35")},
    28: {"A": ("12", "36", "21"), "B": ("12", "44", "29"), "C": ("14.5", "44", "29")},
}
VOLTAGE = {29: "6", 30: "6", 31: "10", 32: "10", 33: "35", 34: "35", 35: "66"}


def transformer_request(contract, table, row):
    category = f"GB20052-T{table:02d}"
    values = {"category_id": category, "capacity_kva": row["B"]}
    conditions = {}
    if row.get("C"):
        conditions["core_material"] = {"电工钢带": "electrical_steel", "非晶合金": "amorphous_alloy"}[row["C"]]
    if row.get("D"):
        conditions["vector_group"] = {"Dyn11/Yzn11": "dyn11_yzn11", "Yyn0": "yyn0"}[row["D"]]
    if row.get("E"):
        conditions["thermal_class"] = row["E"][0]
    if table >= 29:
        conditions["renewable_type"] = "wind"
        values.update(hv_rated_voltage_kv=VOLTAGE[table], lv_rated_voltage_kv="0.4")
    if conditions:
        option = next(option for option in contract.condition_options(category) if option.values == conditions)
        values["standard_conditions"] = option.condition_id

    if table == 2 and Decimal(row["B"]) == 630:
        values["uk_rated_percent"] = {"4.0%": "4", "6.0%～8.0%": "7"}[row["F"]]
    if table in (8, 14, 15):
        values["lv_rated_voltage_kv"] = (
            "66" if table == 14 else "69" if row.get("F") == "低压66/69kV特殊组" else "35"
        )
    if table in IMPEDANCE:
        fields = ("uk_hm_rated_percent", "uk_hl_rated_percent", "uk_ml_rated_percent")
        values.update(zip(fields, IMPEDANCE[table][row["F"]], strict=True))
    return values


def transformer_limits_w(row):
    units = {"W": Decimal(1), "kW": Decimal(1000)}
    return tuple(
        (Decimal(row[p0]) * units[row["M"]], Decimal(row[pk]) * units[row["N"]])
        for p0, pk in (("G", "H"), ("I", "J"), ("K", "L"))
    )


def compressor_values(table, power, pressure, cooling, specific_power):
    power_field = "rated_motor_output_power_kw" if table <= 4 else "rated_input_power_kw"
    values = dict(category_id=COMPRESSOR_CATEGORIES[table - 1],
                  rated_discharge_pressure_mpa=str(pressure),
                  specific_power_kw_per_m3_min=str(specific_power))
    values[power_field] = str(power)
    if cooling:
        values["cooling_method"] = cooling
    return values


class LegacyStandardsApplicationSourceTests(unittest.TestCase):
    def test_all_frozen_transformer_rows_reach_the_correct_application_branch(self):
        source = read_source_cells()
        self.assertEqual((len({name for name, _ in source}), len(source)), (35, 589))
        service = create_transformer_analysis_service(with_persistence=False)
        for (sheet, number), row in source.items():
            with self.subTest(source=f"{sheet}!B{number}:N{number}", capacity=row["B"]):
                table = int(sheet[1:])
                values = transformer_request(service.input_contract, table, row)
                limits = transformer_limits_w(row)
                p0, pk = limits[-1]
                values.update(no_load_loss_w=str(p0), load_loss_w=str(pk))
                expected_grade = next(str(level) for level, (n, l) in enumerate(limits, 1) if p0 <= n and pk <= l)
                result = service.evaluate(TransformerAnalysisRequest(values))
                self.assertEqual((result.evaluation_status, result.grade), ("SUCCESS", expected_grade))
                self.assertEqual(result.thresholds, {
                    f"{metric}_{grade}": limit
                    for grade, (no_load, load) in enumerate(limits, 1)
                    for metric, limit in (("no_load_loss", no_load), ("load_loss", load))
                })
                self.assertTrue(any(
                    (source_row["source_sheet"], source_row["source_row"], source_row["source_row_id"])
                    == (sheet, number, row["A"])
                    for candidate in result.trace for source_row in candidate["sources"]
                ))

    def test_all_compressor_source_cells_keep_their_limits_dashes_and_locations(self):
        service = create_compressor_analysis_service(with_persistence=False)
        numeric = dashes = absent = 0
        with closing(load_workbook(COMPRESSOR_SOURCE, read_only=True, data_only=True)) as source:
            for table, sheet in enumerate((source[f"表{n}"] for n in range(1, 7)), 1):
                groups = defaultdict(dict)
                for row_num, row in enumerate(sheet.iter_rows(min_row=6, max_col=14, values_only=True), 6):
                    power, _, grade, pressure, cooling, _, value, unit, pdf, _, page_row, page_col, _, literal = row
                    self.assertEqual(unit, "kW/(m³/min)")
                    column = COOLING[cooling]
                    group = groups[(power, pressure, column)]
                    self.assertNotIn(grade, group)
                    group[grade] = (row_num, value, pdf, page_row, page_col, literal)
                for (power, pressure, cooling), rows in groups.items():
                    with self.subTest(table=table, power=power, pressure=pressure, cooling=cooling):
                        self.assertEqual(set(rows), {1, 2, 3})
                        limits = [rows[grade][1] for grade in range(1, 4)]
                        has_dash = "—" in limits
                        sample = "1" if has_dash else limits[-1]
                        values = compressor_values(table, power, pressure, cooling, sample)
                        result = service.evaluate(CompressorAnalysisRequest(values))
                        self.assertEqual(result.references["table_number"], table)
                        self.assertEqual(Fraction(result.references["selected_power_kw"]), Fraction(str(power)))
                        self.assertEqual(Fraction(result.references["selected_pressure_mpa"]), Fraction(str(pressure)))
                        self.assertEqual(result.references["cooling_method"], cooling or "NOT_APPLICABLE")
                        if has_dash:
                            self.assertEqual((result.evaluation_status, result.grade, result.reason_codes),
                                             ("INSUFFICIENT_DATA", None, ("SOURCE_DASH",)))
                        else:
                            expected = next(str(index) for index, limit in enumerate(limits, 1) if limit >= sample)
                            self.assertEqual((result.evaluation_status, result.grade), ("SUCCESS", expected))
                        for grade, evidence in enumerate(result.references["source_cells"], 1):
                            row_num, value, pdf, page_row, page_col, literal = rows[grade]
                            address = f"{sheet.title}!G{row_num}"
                            self.assertEqual(
                                (evidence["source_cell"], evidence["source_pdf_page"],
                                 evidence["source_table_row"], evidence["source_table_column"], evidence["source_text"]),
                                (address, pdf, page_row, page_col, literal),
                            )
                            threshold = result.thresholds[f"grade_{grade}"]
                            self.assertEqual(threshold["source_cell"], address)
                            if value == "—":
                                self.assertEqual((threshold["state"], threshold["value"], threshold["display_text"]),
                                                 ("NO_INDICATOR", None, "—"))
                                dashes += 1
                            else:
                                self.assertEqual(Fraction(threshold["value"]), Fraction(str(value)))
                                display = literal.split("[")
                                expected_text = display[-1].rstrip("]") if cooling == "LIQUID" else display[0]
                                self.assertEqual(threshold["display_text"], expected_text)
                                numeric += 1
                        if cooling == "AIR" and (power, pressure, "LIQUID") not in groups:
                            missing = service.evaluate(CompressorAnalysisRequest(values | {"cooling_method": "LIQUID"}))
                            self.assertEqual((missing.evaluation_status, missing.reason_codes),
                                             ("INSUFFICIENT_DATA", ("COOLING_UNRESOLVED",)))
                            self.assertFalse(missing.thresholds)
                            absent += 1
        self.assertEqual((numeric, dashes), (2502, 417))
        self.assertGreater(absent, 0)


if __name__ == "__main__":
    unittest.main()
