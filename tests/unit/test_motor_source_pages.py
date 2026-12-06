import json
from pathlib import Path
import unittest


RESOURCE = Path(__file__).resolve().parents[2] / "src/equipeffi/resources/standards/motor_hv.json"


class MotorSourcePagesTests(unittest.TestCase):
    def test_high_voltage_tables_keep_their_pdf_page_ranges(self):
        tables = json.loads(RESOURCE.read_text(encoding="utf-8"))["tables"]
        self.assertEqual(
            {table["title"][:2]: table["source_pages"] for table in tables},
            {"表1": "7-9", "表2": "9-11", "表3": "11-13", "表4": "14-15",
             "表5": "16-17", "表6": "17-18"},
        )
