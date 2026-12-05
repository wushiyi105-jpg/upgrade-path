import tempfile
import unittest
from pathlib import Path

from app import ai, domain
from app.store import Store


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "app.db")

    def tearDown(self):
        self.tmp.cleanup()

    def _project(self):
        return domain.validate_project(
            {
                "name": "billing-api",
                "repo": "acme/billing",
                "current_version": "1.4.2",
                "target_version": "2.0.0",
                "dependencies": "sqlalchemy | 1.4.2 | 2.0.0 | breaking",
            }
        )

    def test_project_and_plan_round_trip(self):
        project = self.store.create_project(self._project())
        self.assertEqual(self.store.get_project(project["id"])["name"], "billing-api")
        plan = domain.build_plan(project)
        saved = self.store.save_plan(project["id"], plan)
        self.assertEqual(saved["decision"], "block")
        latest = self.store.latest_plan(project["id"])
        self.assertEqual(latest["id"], saved["id"])
        self.assertEqual(latest["data"]["score"], plan["score"])

    def test_ai_run_and_settings(self):
        project = self.store.create_project(self._project())
        plan = self.store.save_plan(project["id"], domain.build_plan(project))
        output = ai.run("judge", project, plan["data"])
        run = self.store.save_ai_run(project["id"], plan["id"], "judge", {}, output)
        self.assertEqual(run["capability"], "judge")
        self.assertEqual(len(self.store.list_ai_runs(project["id"])), 1)
        saved = self.store.save_settings({"model_name": "local-test", "provider_mode": "local-simulation"})
        self.assertEqual(saved["model_name"], "local-test")
        self.assertEqual(saved["provider_mode"], "local-simulation")

    def test_stats(self):
        project = self.store.create_project(self._project())
        self.store.save_plan(project["id"], domain.build_plan(project))
        stats = self.store.stats()
        self.assertEqual(stats["projects"], 1)
        self.assertEqual(stats["plans"], 1)
        self.assertEqual(stats["blocked"], 1)


if __name__ == "__main__":
    unittest.main()
