import unittest
from app import domain


class UpgradePathTest(unittest.TestCase):
    def test_major_upgrade_is_high_risk(self):
        result = domain.create({"project": "api", "current_version": "1.4.2", "target_version": "2.0.0", "dependency": "lib"})
        self.assertEqual(result["upgrade_type"], "major")
        self.assertEqual(result["risk"], "high")

    def test_assess_adds_blocker(self):
        result = domain.create({"project": "api", "current_version": "1.0.0", "target_version": "2.0.0", "dependency": "lib"})
        assessed = domain.act({"result": result}, "assess", {})
        self.assertTrue(assessed["blockers"])
        self.assertEqual(assessed["status"], "assessed")

    def test_bad_version_rejected(self):
        with self.assertRaises(ValueError):
            domain.create({"current_version": "1.2", "target_version": "1.3.0"})
