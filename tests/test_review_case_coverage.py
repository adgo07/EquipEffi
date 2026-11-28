"""A manual review set advertised as all equipment must include each declared profile."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools import build_standard_review_cases as cases


class ReviewCaseCoverageTests(unittest.TestCase):
    def test_removing_the_only_axial_fan_case_is_reported(self):
        without_axial = tuple(row for row in cases.MORE if row[0] != "axial_fan")
        with TemporaryDirectory() as directory, patch.object(cases, "MORE", without_axial):
            with self.assertRaisesRegex(ValueError, "axial_fan"):
                cases.build(Path(directory))
