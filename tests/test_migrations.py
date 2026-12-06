import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from app import domain
from app.migrations import current_revision, detect_legacy_schema
from app.store import Store, plan_digest

TS = "2026-12-06T00:00:00+00:00"
FUTURE = "2099-01-01T00:00:00+00:00"

DDL_031 = """
CREATE TABLE projects (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, repo TEXT NOT NULL DEFAULT '',
  package_manager TEXT NOT NULL DEFAULT 'pip', current_version TEXT NOT NULL,
  target_version TEXT NOT NULL, notes TEXT NOT NULL DEFAULT '',
  dependencies TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE plans (
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL, score INTEGER NOT NULL,
  decision TEXT NOT NULL, summary TEXT NOT NULL, data TEXT NOT NULL,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);
CREATE TABLE ai_runs (
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL, plan_id TEXT,
  capability TEXT NOT NULL, input TEXT NOT NULL, output TEXT NOT NULL,
  provider TEXT NOT NULL DEFAULT 'local', model TEXT NOT NULL DEFAULT '',
  latency_ms INTEGER NOT NULL DEFAULT 0, input_tokens INTEGER NOT NULL DEFAULT 0,
  output_tokens INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);
CREATE TABLE pending_runs (
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL, plan_id TEXT NOT NULL,
  capability TEXT NOT NULL, payload TEXT NOT NULL, messages TEXT NOT NULL,
  preview TEXT NOT NULL, request_json TEXT NOT NULL, provider TEXT NOT NULL,
  model TEXT NOT NULL, status TEXT NOT NULL, error TEXT NOT NULL DEFAULT '',
  claim_token TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL, started_at TEXT, finished_at TEXT,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);
CREATE TABLE settings (
  key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL
);
"""

DDL_032 = DDL_031.replace(
    "decision TEXT NOT NULL, summary TEXT NOT NULL, data TEXT NOT NULL,",
    "decision TEXT NOT NULL, summary TEXT NOT NULL, data TEXT NOT NULL,"
    " version INTEGER NOT NULL DEFAULT 1,",
).replace(
    "request_json TEXT NOT NULL, provider TEXT NOT NULL,",
    "request_json TEXT NOT NULL, plan_version INTEGER NOT NULL DEFAULT 0,"
    " plan_digest TEXT NOT NULL DEFAULT '', plan_snapshot TEXT NOT NULL DEFAULT '{}',"
    " provider TEXT NOT NULL,",
)


class MigrationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "legacy.db"

    def tearDown(self):
        self.tmp.cleanup()

    def _schema(self, ddl: str):
        with closing(sqlite3.connect(self.path)) as conn:
            conn.executescript(ddl)
            conn.commit()

    def _seed(self, *, plan_version: bool):
        project = domain.validate_project(
            {
                "name": "legacy-billing",
                "repo": "acme/legacy",
                "current_version": "1.4.2",
                "target_version": "2.0.0",
                "dependencies": "sqlalchemy | 1.4.2 | 2.0.0 | breaking",
            }
        )
        plan = domain.build_plan(project)
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute(
                "INSERT INTO projects (id,name,repo,package_manager,current_version,target_version,notes,dependencies,created_at,updated_at)"
                " VALUES ('p','legacy-billing','acme/legacy','pip','1.4.2','2.0.0','','[]',?,?)",
                (TS, TS),
            )
            if plan_version:
                conn.execute(
                    "INSERT INTO plans (id,project_id,score,decision,summary,data,version,created_at,updated_at)"
                    " VALUES ('pl','p',? ,?,?,?,1,?,?)",
                    (plan["score"], plan["decision"], plan["summary"], json.dumps(plan), TS, TS),
                )
            else:
                conn.execute(
                    "INSERT INTO plans (id,project_id,score,decision,summary,data,created_at,updated_at)"
                    " VALUES ('pl','p',?,?,?,?,?,?)",
                    (plan["score"], plan["decision"], plan["summary"], json.dumps(plan), TS, TS),
                )
            conn.execute(
                "INSERT INTO settings (key,value,updated_at) VALUES ('legacy_setting',?,'" + TS + "')",
                (json.dumps("kept"),),
            )
            columns = "id,project_id,plan_id,capability,payload,messages,preview,request_json,provider,model,status,error,claim_token,created_at,expires_at,started_at,finished_at"
            values = [
                "pending",
                "p",
                "pl",
                "judge",
                "{}",
                "[]",
                "",
                "{}",
                "byok",
                "synthetic",
                "pending",
                "",
                "",
                TS,
                FUTURE,
                None,
                None,
            ]
            if plan_version:
                columns += ",plan_version,plan_digest,plan_snapshot"
                values += [1, plan_digest(plan), json.dumps(plan)]
            conn.execute(
                f"INSERT INTO pending_runs ({columns}) VALUES ({','.join('?' for _ in values)})",
                values,
            )
            conn.commit()
        return project, plan

    def _insert_observe_running(self, plan: dict):
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute(
                "INSERT INTO pending_runs ("
                "id,project_id,plan_id,capability,payload,messages,preview,request_json,"
                "plan_version,plan_digest,plan_snapshot,provider,model,status,error,"
                "claim_token,created_at,expires_at,started_at,finished_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    "observe-running",
                    "p",
                    "pl",
                    "observe",
                    json.dumps({"output": "PASS test_contract"}),
                    json.dumps([{"role": "user", "content": "legacy observe"}]),
                    "[user]\nlegacy observe",
                    "{}",
                    1,
                    plan_digest(plan),
                    json.dumps(plan),
                    "byok",
                    "synthetic",
                    "running",
                    "",
                    "legacy-claim-token",
                    TS,
                    FUTURE,
                    TS,
                    None,
                ),
            )
            conn.commit()

    def test_032_pending_is_expired_because_project_snapshot_is_untrusted(self):
        self._schema(DDL_032)
        self._seed(plan_version=True)
        self.assertEqual(detect_legacy_schema(self.path), "0.3.2")

        store = Store(self.path)
        self.assertEqual(current_revision(self.path), "0004_preview_trust")
        pending = store.get_pending("pending")
        self.assertEqual(pending["status"], "expired")
        self.assertEqual(pending["preview_schema"], 0)
        self.assertIn("可信项目快照", pending["error"])
        self.assertEqual(pending["plan_version"], 1)
        self.assertEqual(pending["plan_snapshot"]["score"], store.get_plan("pl")["data"]["score"])
        with closing(sqlite3.connect(self.path)) as conn:
            self.assertEqual(
                conn.execute(
                    "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='remote_attempts'"
                ).fetchone()[0],
                1,
            )

    def test_032_observe_and_judge_pending_are_expired_with_data_preserved(self):
        self._schema(DDL_032)
        project, plan = self._seed(plan_version=True)
        self._insert_observe_running(plan)

        store = Store(self.path)
        self.assertEqual(current_revision(self.path), "0004_preview_trust")
        for run_id in ("pending", "observe-running"):
            row = store.get_pending(run_id)
            self.assertEqual(row["status"], "expired")
            self.assertIn("可信", row["error"])
        self.assertEqual(store.get_project("p")["name"], project["name"])
        self.assertEqual(store.get_plan("pl")["data"]["score"], plan["score"])
        self.assertEqual(store.get_settings()["legacy_setting"], "kept")
        with closing(sqlite3.connect(self.path)) as conn:
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM pending_runs").fetchone()[0], 2
            )

    def test_versioned_040_bad_defaults_are_expired(self):
        self._schema(DDL_032)
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute(
                "ALTER TABLE pending_runs ADD COLUMN project_snapshot TEXT NOT NULL DEFAULT '{}'"
            )
            conn.execute(
                "ALTER TABLE pending_runs ADD COLUMN project_digest TEXT NOT NULL DEFAULT ''"
            )
            conn.execute(
                "ALTER TABLE pending_runs ADD COLUMN observe_step INTEGER NOT NULL DEFAULT 1"
            )
            conn.execute(
                "ALTER TABLE pending_runs ADD COLUMN trace_json TEXT NOT NULL DEFAULT '[]'"
            )
            conn.execute(
                "ALTER TABLE pending_runs ADD COLUMN remote_calls INTEGER NOT NULL DEFAULT 0"
            )
            conn.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
            conn.execute(
                "INSERT INTO alembic_version (version_num) VALUES ('0003_remote_attempts')"
            )
            conn.commit()
        self._seed(plan_version=True)

        store = Store(self.path)
        self.assertEqual(current_revision(self.path), "0004_preview_trust")
        pending = store.get_pending("pending")
        self.assertEqual(pending["status"], "expired")
        self.assertEqual(pending["preview_schema"], 0)
        self.assertEqual(pending["project_snapshot"], {})
        self.assertIn("可信项目快照", pending["error"])
        self.assertEqual(store.get_project("p")["name"], "legacy-billing")
        self.assertEqual(store.get_settings()["legacy_setting"], "kept")

    def test_031_is_repaired_in_order_and_old_pending_is_expired(self):
        self._schema(DDL_031)
        project, plan = self._seed(plan_version=False)
        self.assertEqual(detect_legacy_schema(self.path), "0.3.1")

        store = Store(self.path)
        self.assertEqual(current_revision(self.path), "0004_preview_trust")
        self.assertEqual(store.get_project("p")["name"], "legacy-billing")
        self.assertEqual(store.get_plan("pl")["version"], 1)
        self.assertEqual(store.get_plan("pl")["data"]["score"], plan["score"])
        pending = store.get_pending("pending")
        self.assertEqual(pending["status"], "expired")
        self.assertIn("旧版待确认记录", pending["error"])

        updated = store.update_plan(
            "pl", plan, expected_version=1, expected_digest=plan_digest(plan)
        )
        self.assertEqual(updated["version"], 2)
        # Reopening a migrated database must be idempotent and retain data.
        reopened = Store(self.path)
        self.assertEqual(reopened.get_project("p")["name"], project["name"])
        self.assertEqual(reopened.get_plan("pl")["version"], 2)

    def test_unknown_or_partial_schema_is_rejected_before_stamp(self):
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute("CREATE TABLE projects (id TEXT PRIMARY KEY)")
            conn.commit()
        with self.assertRaisesRegex(ValueError, "无法识别"):
            Store(self.path)
        with closing(sqlite3.connect(self.path)) as conn:
            exists = conn.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='alembic_version'"
            ).fetchone()[0]
        self.assertEqual(exists, 0)

    def test_partial_plan_version_signature_is_rejected(self):
        self._schema(DDL_031)
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute("ALTER TABLE plans ADD COLUMN version INTEGER NOT NULL DEFAULT 1")
            conn.commit()
        with self.assertRaisesRegex(ValueError, "计划版本列"):
            Store(self.path)


if __name__ == "__main__":
    unittest.main()
