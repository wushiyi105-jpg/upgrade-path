import sqlite3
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

    def test_late_result_cannot_overwrite_recovered_or_completed_pending(self):
        project = self.store.create_project(self._project())
        plan = self.store.save_plan(project["id"], domain.build_plan(project))
        pending = self.store.create_pending(
            project["id"],
            plan["id"],
            "judge",
            {},
            [{"role": "user", "content": "hi"}],
            "[user]\nhi",
            {"config_generation": 1, "key_fingerprint": "test"},
            provider="byok",
            model="synthetic",
            daily_limit=10,
        )
        with sqlite3.connect(self.store.path) as conn:
            conn.execute(
                "UPDATE pending_runs SET status='running', claim_token='token-1', started_at='2000-01-01T00:00:00+00:00' WHERE id=?",
                (pending["id"],),
            )
        # A stale worker with the wrong lease cannot write a result.
        self.assertFalse(
            self.store.finalize_pending(
                pending["id"],
                project["id"],
                plan["id"],
                "judge",
                {},
                {"title": "late"},
                claim_token="wrong-token",
            )
        )
        self.assertEqual(self.store.list_ai_runs(project["id"]), [])
        self.assertTrue(
            self.store.finalize_pending(
                pending["id"],
                project["id"],
                plan["id"],
                "judge",
                {},
                {"title": "winner"},
                claim_token="token-1",
            )
        )
        # Replaying the same completion is idempotently refused, not duplicated.
        self.assertFalse(
            self.store.finalize_pending(
                pending["id"],
                project["id"],
                plan["id"],
                "judge",
                {},
                {"title": "duplicate"},
                claim_token="token-1",
            )
        )
        self.assertEqual(len(self.store.list_ai_runs(project["id"])), 1)

    def test_stats(self):
        project = self.store.create_project(self._project())
        self.store.save_plan(project["id"], domain.build_plan(project))
        stats = self.store.stats()
        self.assertEqual(stats["projects"], 1)
        self.assertEqual(stats["plans"], 1)
        self.assertEqual(stats["blocked"], 1)


if __name__ == "__main__":
    unittest.main()
