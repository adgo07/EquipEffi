"""规则版本与表源的独立检验，损坏资源不得作为业务资料不足。"""
from hashlib import sha256
from importlib import resources
import json
from unittest import TestCase

from equipeffi.composition import create_extended_analysis_service


class ExtendedRuleAssetTests(TestCase):
    def test_changed_threshold_is_rejected_even_when_the_json_is_still_valid(self):
        from equipeffi.domain.devices.extended.reference_data import decode_standard_data

        filename = "air_water_candidate.json"
        data = resources.files("equipeffi").joinpath("resources", "standards", filename).read_bytes()
        table = json.loads(data)
        table["submersible"]["2"]["rows"][0][2][0] = "88"
        damaged = json.dumps(table, ensure_ascii=False).encode()
        with self.assertRaisesRegex(ValueError, "完整性"):
            decode_standard_data(filename, damaged)
        self.assertEqual(decode_standard_data(filename, data)[1], sha256(data).hexdigest())

    def test_source_rebuild_does_not_change_standard_rule_version(self):
        from unittest.mock import patch
        from equipeffi.domain.devices.extended.reference_data import rule_identity

        standard = "GB 28381-2026"
        before = rule_identity(standard)
        with patch("equipeffi.domain.devices.extended.reference_data._fingerprints",
                   return_value={standard: {"sha256": "0" * 64}}):
            rebuilt = rule_identity(standard)
        self.assertEqual(before["rule_version"], rebuilt["rule_version"])
        self.assertNotEqual(before["calculator_version"], rebuilt["calculator_version"])
        self.assertNotEqual(before["calculator_sha256"], rebuilt["calculator_sha256"])

        from equipeffi.domain.devices.extended.rule_versions import STANDARD_RULE_VERSIONS
        from tools.build_extended_rule_fingerprints import build_manifest

        packaged = build_manifest()
        fan = "GB 19761-2020"
        with patch.dict(STANDARD_RULE_VERSIONS, {fan: "next-test-revision"}):
            updated = build_manifest()
        self.assertEqual(packaged[standard], updated[standard])
        self.assertNotEqual(packaged[fan]["rule_version"], updated[fan]["rule_version"])

    def test_packaged_rule_fingerprints_match_the_implementation_that_will_run(self):
        from tools.build_extended_rule_fingerprints import build_manifest
        current = create_extended_analysis_service(with_persistence=False)
        stored = json.loads(resources.files("equipeffi").joinpath(
            "resources", "standards", "extended_rule_fingerprints.json").read_bytes())
        self.assertEqual(build_manifest(), stored)
        for key, profile in current.profiles.items():
            with self.subTest(profile=key):
                self.assertEqual(current.packs[key]["rule_version"], stored[profile["standard"]]["rule_version"])
                self.assertEqual(current.packs[key]["calculator_sha256"],
                                 stored[profile["standard"]]["sha256"])
                self.assertEqual(len(current.packs[key]["calculator_sha256"]), 64)
                self.assertTrue(current.packs[key]["calculator_version"])
