"""Independent efficiency-cell checks from the GB/T 2818—2014 printed tables."""

from fractions import Fraction
import unittest

from equipeffi.domain.devices.extended.well_submersible import _motor_guarantees, well_motor_guarantee


# PDF page, table, frame or single-phase filling, synchronous r/min, original efficiency cells.
# Each power is listed separately to catch merge-boundary errors.
SOURCE_CELLS = (
    (10, "4", "100", 3000, (("0.25", "51.0"), ("7.5", "71.0"))),
    (10, "4", "125", 3000, (("7.5", "75.0"), ("9.2", "75.0"), ("11", "76.0"), ("13", "76.0"))),
    (10, "4", "150", 3000, (("22", "81.0"), ("25", "81.0"), ("30", "81.5"), ("45", "81.5"))),
    (10, "4", "175", 3000, (("55", "82.5"), ("63", "82.5"))),
    (10, "4", "200", 3000, (("55", "85.5"), ("75", "85.5"), ("90", "86.0"), ("110", "86.0"))),
    (10, "4", "225", 3000, (("7.5", "78.5"), ("125", "87.5"))),
    (11, "4", "250", 1500, (("100", "86.0"), ("125", "86.0"), ("140", "87.0"), ("160", "87.0"))),
    (11, "4", "350", 3000, (("280", "89.0"), ("450", "89.0"))),
    (11, "4", "350", 1000, (("220", "88.5"), ("250", "88.0"), ("280", "88.0"), ("315", "89.0"))),
    (12, "4", "400", 3000, (("37", "85.0"), ("45", "85.0"), ("55", "85.0"), ("63", "86.0"),
                             ("90", "86.0"), ("500", "89.0"))),
    (12, "4", "450", 3000, (("55", "85.5"), ("63", "85.5"), ("75", "85.5"), ("90", "86.0"))),
    (12, "4", "500", 1500, (("315", "86.5"), ("355", "86.5"), ("400", "87.0"))),
    (12, "4", "500", 750, (("220", "85.0"), ("450", "87.0"), ("500", "87.0"))),
    (13, "5", "75", 3000, (("0.25", "53.0"), ("2.2", "70.0"))),
    (13, "5", "175", 3000, (("7.5", "78.0"), ("9.2", "78.0"), ("11", "79.0"), ("13", "79.0"))),
    (13, "5", "200", 3000, (("37", "85.0"), ("45", "85.0"), ("55", "85.5"), ("75", "85.5"))),
    (13, "5", "250", 3000, (("9.2", "79.0"), ("125", "88.0"), ("140", "88.0"), ("160", "88.0"))),
    (13, "5", "300", 3000, (("45", "86.0"), ("185", "89.0"), ("250", "89.0"))),
    (14, "6", "100", 3000, (("0.37", "67.0"), ("2.2", "73.0"), ("3", "73.0"), ("7.5", "76.0"))),
    (14, "6", "125", 3000, (("5.5", "77.0"), ("7.5", "77.0"), ("9.2", "78.0"), ("11", "78.0"))),
    (14, "6", "150", 3000, (("18.5", "82.0"), ("22", "82.0"), ("25", "83.0"), ("30", "83.0"))),
    (14, "7", "干式", 3000, (("0.25", "56.0"), ("4", "72.0"))),
    (14, "7", "屏蔽式", 3000, (("0.25", "52.0"), ("4", "68.0"))),
    (14, "7", "充油式", 3000, (("0.25", "52.0"), ("4", "68.0"))),
    (14, "7", "充水式", 3000, (("0.25", "43.0"), ("4", "65.0"))),
)


class WellMotorSourceTest(unittest.TestCase):
    def test_efficiency_cells_and_source_pages(self):
        entries, _, _ = _motor_guarantees()
        for page, table, frame, speed, cells in SOURCE_CELLS:
            for power, efficiency in cells:
                with self.subTest(page=page, table=table, frame=frame, speed=speed, power=power):
                    self.assertEqual(entries[(table, frame, Fraction(speed), Fraction(power))],
                                     (Fraction(efficiency), page))

    def test_hyphens_remain_missing(self):
        entries, _, _ = _motor_guarantees()
        for table, frame, speed, power in (
            ("4", "125", 3000, "1.1"), ("4", "175", 3000, "75"), ("4", "350", 1500, "400"),
            ("4", "500", 750, "185"), ("5", "75", 3000, "3"), ("5", "300", 3000, "37"),
            ("6", "100", 3000, "0.25"), ("7", "充水式", 3000, "5.5"),
        ):
            with self.subTest(table=table, frame=frame, speed=speed, power=power):
                self.assertNotIn((table, frame, Fraction(speed), Fraction(power)), entries)

    def test_table1_power_inconsistencies_are_not_corrected_silently(self):
        entries, frames, _ = _motor_guarantees()
        self.assertIn(Fraction("335"), set(map(Fraction, frames["500"]["1500"])))
        self.assertNotIn(Fraction("355"), set(map(Fraction, frames["500"]["1500"])))
        self.assertNotIn(("4", "500", Fraction(1500), Fraction(335)), entries)
        self.assertNotIn(Fraction("63"), set(map(Fraction, frames["450"]["3000"])))
        self.assertNotIn(Fraction("9.2"), set(map(Fraction, frames["250"]["3000"])))
        for model, variant, power, speed in (("YQS500-355", "充水式", "355", 1500),
                                            ("YQS450-63", "充水式", "63", 3000),
                                            ("YQSY250-9.2", "充油式", "9.2", 3000)):
            with self.subTest(model=model):
                automatic = well_motor_guarantee(model, variant, Fraction(power), Fraction(speed), 380, 50, "", None)
                self.assertIsNone(automatic.value)
                reported = well_motor_guarantee(model, variant, Fraction(power), Fraction(speed), 380, 50, "", Fraction(86))
                self.assertEqual(reported.value, Fraction(86))
                self.assertIn("EQP-STD-GB32030-009", " ".join(reported.sources))

    def test_table1_frame_400_includes_the_45_kw_printed_entry(self):
        _, frames, _ = _motor_guarantees()
        self.assertIn(Fraction("45"), set(map(Fraction, frames["400"]["3000"])))
        result = well_motor_guarantee("YQS400-45", "充水式", Fraction(45), Fraction(3000), 380, 50, "", None)
        self.assertEqual(result.value, Fraction(85))

    def test_frame_and_power_can_determine_the_synchronous_speed(self):
        for frame, power, speed in ((500, 125, 1500), (350, 450, 3000)):
            args = (f"YQS{frame}-{power}", "充水式", Fraction(power))
            by_power = well_motor_guarantee(*args, None, 380, 50, "", None)
            by_speed = well_motor_guarantee(*args, Fraction(speed), 380, 50, "", None)
            self.assertIsNotNone(by_power.value)
            self.assertEqual(by_speed.value, by_power.value)
            self.assertIn(f"唯一对应同步转速{speed}", str(by_power.sources))

    def test_table7_note_uses_the_printed_efficiency_as_percent_reference(self):
        cases = (("YQSDG100-4", "4", "72.0", "74.16"), ("YQSD75-0.25", "0.25", "43.0", "44.29"))
        for model, power, normal, capacitor in cases:
            for kind, expected in (("普通单相", normal), ("单相电容运转", capacitor)):
                with self.subTest(model=model, kind=kind):
                    result = well_motor_guarantee(model, "单相", Fraction(power), Fraction(3000), 220, 50, kind, None)
                    self.assertEqual(result.value, Fraction(expected))


if __name__ == "__main__":
    unittest.main()
