import sqlite3
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app import ai, domain
from app.store import PlanConflictError, Store, plan_digest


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
        self.assertEqual(output["kind"], "local-draft")
        self.assertFalse(output["model_driven"])
        run = self.store.save_ai_run(project["id"], plan["id"], "judge", {}, output, provider="local-draft")
        self.assertEqual(run["capability"], "judge")
        self.assertEqual(len(self.store.list_ai_runs(project["id"])), 1)
        saved = self.store.save_settings({"model_name": "local-test", "provider_mode": "local-simulation"})
        self.assertEqual(saved["model_name"], "local-test")
        self.assertEqual(saved["provider_mode"], "local-simulation")

    def test_default_settings_require_model_configuration(self):
        settings = self.store.get_settings()
        self.assertEqual(settings["provider_mode"], "byok")
        self.assertEqual(settings["model_name"], "")
        self.assertEqual(settings["base_url"], "")
        self.assertFalse(settings["has_api_key"])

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

    def test_plan_version_compare_and_finalize_conflict(self):
        project = self.store.create_project(self._project())
        plan = self.store.save_plan(project["id"], domain.build_plan(project))
        self.assertEqual(plan["version"], 1)
        pending = self.store.create_pending(
            project["id"],
            plan["id"],
            "observe",
            {"output": "PASS test_contract"},
            [{"role": "user", "content": "hi"}],
            "[user]\nhi",
            {"plan_version": 1, "plan_digest": plan_digest(plan["data"])},
            provider="byok",
            model="synthetic",
            daily_limit=10,
        )
        with sqlite3.connect(self.store.path) as conn:
            conn.execute(
                "UPDATE pending_runs SET status='running', claim_token='token-2', started_at=? WHERE id=?",
                (datetime.now(timezone.utc).isoformat(timespec="seconds"), pending["id"]),
            )
        changed = self.store.update_plan(
            plan["id"],
            domain.toggle_task(plan["data"], 0),
            expected_version=1,
            expected_digest=plan_digest(plan["data"]),
        )
        self.assertEqual(changed["version"], 2)
        with self.assertRaisesRegex(PlanConflictError, "计划已更新"):
            self.store.update_plan(
                plan["id"],
                domain.toggle_task(plan["data"], 1),
                expected_version=1,
                expected_digest=plan_digest(plan["data"]),
            )
        self.assertFalse(
            self.store.finalize_pending(
                pending["id"],
                project["id"],
                plan["id"],
                "observe",
                {"output": "PASS test_contract"},
                {"title": "stale"},
                claim_token="token-2",
                plan_update={"score": 0, "decision": "go", "summary": "stale", "tasks": []},
            )
        )
        self.assertEqual(self.store.list_ai_runs(project["id"]), [])
        self.assertEqual(self.store.latest_plan(project["id"])["version"], 2)
        self.assertEqual(self.store.get_pending(pending["id"])["status"], "failed")

    def _byok_setup(self, daily_limit: int = 1):
        project = self.store.create_project(self._project())
        plan = self.store.save_plan(project["id"], domain.build_plan(project))
        settings = self.store.save_settings(
            {
                "provider_mode": "byok",
                "base_url": "http://127.0.0.1:9/v1",
                "model_name": "synthetic-model",
                "api_key": "sk-test-secret-1234",
                "timeout_seconds": "2",
                "max_output_tokens": "128",
                "daily_run_limit": str(daily_limit),
            }
        )
        return project, plan, settings

    def _pending(self, project, plan, settings, capability="judge", messages=None):
        return self.store.create_pending(
            project["id"],
            plan["id"],
            capability,
            {},
            messages or [{"role": "user", "content": "hi"}],
            "[user]\nhi",
            {
                "key_fingerprint": settings["key_fingerprint"],
                "config_generation": settings["config_generation"],
                "plan_version": plan["version"],
                "plan_digest": plan_digest(plan["data"]),
            },
            provider="byok",
            model="synthetic-model",
            daily_limit=10,
        )

    def test_multistep_pending_attempt_still_counts_against_budget(self):
        project, plan, settings = self._byok_setup(daily_limit=1)
        pending = self._pending(project, plan, settings, capability="observe")
        claimed = self.store.claim_pending(pending["id"], project["id"])
        self.assertEqual(self.store.remote_attempts_today(), 1)
        self.assertTrue(
            self.store.advance_observe_pending(
                pending["id"],
                project["id"],
                claimed["claim_token"],
                plan_snapshot=plan["data"],
                trace=[{"tool": "read_validation_output"}],
                step=2,
                messages=[{"role": "user", "content": "next"}],
                preview="[user]\nnext",
                request_json=dict(pending["request"], plan_version=plan["version"]),
            )
        )
        self.assertEqual(self.store.get_pending(pending["id"])["status"], "pending")
        with self.assertRaisesRegex(ValueError, "预算已用完"):
            self.store.claim_pending(pending["id"], project["id"])
        self.assertEqual(self.store.remote_attempts_today(), 1)
        self.assertTrue(self.store.cancel_pending(pending["id"], project["id"]))
        self.assertEqual(self.store.remote_attempts_today(), 1)

    def test_claim_expires_untrusted_preview_before_spending_attempt(self):
        project, plan, settings = self._byok_setup(daily_limit=1)
        pending = self._pending(project, plan, settings)
        with sqlite3.connect(self.store.path) as conn:
            conn.execute(
                "UPDATE pending_runs SET preview_schema=0, project_snapshot='{}',"
                " project_digest='' WHERE id=?",
                (pending["id"],),
            )
        expired = self.store.get_pending(pending["id"])
        self.assertEqual(expired["status"], "expired")
        self.assertIn("可信", expired["error"])
        with self.assertRaisesRegex(ValueError, "已失效"):
            self.store.claim_pending(pending["id"], project["id"])
        self.assertEqual(self.store.remote_attempts_today(), 0)

    def test_failed_and_cancelled_attempts_are_never_removed(self):
        project, plan, settings = self._byok_setup(daily_limit=2)
        first = self._pending(project, plan, settings, messages=[{"role": "user", "content": "one"}])
        claimed = self.store.claim_pending(first["id"], project["id"])
        self.assertTrue(self.store.fail_pending(first["id"], "synthetic failure", claim_token=claimed["claim_token"]))
        second = self._pending(
            project,
            plan,
            settings,
            capability="observe",
            messages=[{"role": "user", "content": "two"}],
        )
        claimed = self.store.claim_pending(second["id"], project["id"])
        self.assertTrue(
            self.store.advance_observe_pending(
                second["id"],
                project["id"],
                claimed["claim_token"],
                plan_snapshot=plan["data"],
                trace=[{"step": 1, "tool": "read_validation_output", "observation": {"status": "pass"}}],
                step=2,
                messages=[{"role": "user", "content": "next"}],
                preview="[user]\nnext",
                request_json={},
            )
        )
        self.assertTrue(self.store.cancel_pending(second["id"], project["id"]))
        self.assertEqual(self.store.remote_attempts_today(), 2)

    def test_budget_uses_attempt_time_not_pending_created_at(self):
        project, plan, settings = self._byok_setup(daily_limit=2)
        first = self._pending(project, plan, settings)
        self.store.claim_pending(first["id"], project["id"])
        yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec="seconds")
        with sqlite3.connect(self.store.path) as conn:
            conn.execute(
                "UPDATE pending_runs SET created_at=? WHERE id=?", (yesterday, first["id"])
            )
            conn.execute(
                "INSERT INTO remote_attempts (id,pending_id,project_id,provider,attempted_at)"
                " VALUES ('yesterday','old','p','byok',?)",
                (yesterday,),
            )
        self.assertEqual(self.store.remote_attempts_today(), 1)
        second = self._pending(project, plan, settings, messages=[{"role": "user", "content": "two"}])
        self.store.claim_pending(second["id"], project["id"])
        self.assertEqual(self.store.remote_attempts_today(), 2)
        with self.assertRaisesRegex(ValueError, "预算已用完"):
            self.store.create_pending(
                project["id"],
                plan["id"],
                "explain",
                {},
                [{"role": "user", "content": "three"}],
                "[user]\nthree",
                {
                    "key_fingerprint": settings["key_fingerprint"],
                    "config_generation": settings["config_generation"],
                },
                provider="byok",
                model="synthetic-model",
                daily_limit=2,
            )

    def test_concurrent_claims_are_serialized_by_budget(self):
        project, plan, settings = self._byok_setup(daily_limit=1)
        first = self._pending(project, plan, settings, messages=[{"role": "user", "content": "one"}])
        second = self._pending(project, plan, settings, messages=[{"role": "user", "content": "two"}])
        results: list[str] = []
        lock = threading.Lock()

        def claim(pending_id: str):
            try:
                self.store.claim_pending(pending_id, project["id"])
                outcome = "ok"
            except ValueError as exc:
                outcome = "budget" if "预算已用完" in str(exc) else "other"
            with lock:
                results.append(outcome)

        threads = [
            threading.Thread(target=claim, args=(first["id"],)),
            threading.Thread(target=claim, args=(second["id"],)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=5)
        self.assertEqual(sorted(results), ["budget", "ok"])
        self.assertEqual(self.store.remote_attempts_today(), 1)

    def test_stats(self):
        project = self.store.create_project(self._project())
        self.store.save_plan(project["id"], domain.build_plan(project))
        stats = self.store.stats()
        self.assertEqual(stats["projects"], 1)
        self.assertEqual(stats["plans"], 1)
        self.assertEqual(stats["blocked"], 1)


if __name__ == "__main__":
    unittest.main()
