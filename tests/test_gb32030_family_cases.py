"""按原页预期回放五个产品族的单台评价，保留案例编号供定位。"""

from datetime import date
from fractions import Fraction
import json
from pathlib import Path
import unittest

from equipeffi.application.services.extended_analysis import ExtendedRequest
from equipeffi.composition import create_extended_analysis_service


CASES = Path(__file__).parent / "fixtures" / "gb32030_cases"


def exact_numbers(values):
    return [None if value is None else Fraction(value) for value in values]


class PumpReferenceCases(unittest.TestCase):
    def test_five_product_families(self):
        application = create_extended_analysis_service(with_persistence=False)
        seen_ids = set()
        families = set()
        for filename in ("small.json", "large_sewage.json", "well_mixed.json"):
            for case in json.loads((CASES / filename).read_bytes()):
                with self.subTest(case=case["id"], source=case["standard_source"]):
                    self.assertNotIn(case["id"], seen_ids)
                    seen_ids.add(case["id"])
                    families.add(case["inputs"]["category_id"])
                    result = application.evaluate(ExtendedRequest(case["inputs"], date(2026, 12, 1)))
                    expect = case["expected"]
                    self.assertEqual(
                        (expect["status"], expect["conclusion"], expect["grade"]),
                        (result.evaluation_status, result.ui_conclusion, result.grade), result.explanation,
                    )
                    self.assertFalse(set(expect) - {"status", "conclusion", "grade", "thresholds",
                                     "reason_contains", "display_thresholds", "source_assets", "source_contains"})
                    if "thresholds" in expect:
                        self.assertEqual(exact_numbers(expect["thresholds"]),
                                         exact_numbers(result.references.get("exact_thresholds", ())))
                    if "display_thresholds" in expect:
                        self.assertEqual(list(result.thresholds), expect["display_thresholds"])
                    if "reason_contains" in expect:
                        self.assertIn(expect["reason_contains"], result.explanation)
                    hashes = result.references.get("source_sha256", {})
                    for digest in hashes.values():
                        self.assertRegex(digest, r"^[0-9a-f]{64}$")
                    for asset in expect.get("source_assets", ()):
                        self.assertIn(asset, hashes)
                    sources = " ".join(result.references.get("sources", ()))
                    for reference in expect.get("source_contains", ()):
                        self.assertIn(reference, sources)
        self.assertEqual(families, {"submersible_small", "submersible_large", "submersible_sewage",
                                    "submersible_well", "submersible_mixed"})
