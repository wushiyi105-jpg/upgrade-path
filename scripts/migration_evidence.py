"""CI evidence: upgrade real legacy schemas and the preview-trust gate.

This script does not call a model or run the product's test suite.  It creates
the pre-Alembic schemas published by the 0.3.1 and 0.3.2 code, an early 0.4.0
database with empty project defaults, preserves rows, runs the same ``Store``
initialization used by the product, and records the result.  It also verifies
that an unknown schema is rejected before any stamp.
"""
from __future__ import annotations

import json
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from app import domain
from app.migrations import _config, current_revision
from app.store import Store, plan_digest

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "artifacts" / "migration"
TIMESTAMP = "2026-12-06T00:00:00+00:00"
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
CREATE INDEX idx_plans_project ON plans(project_id, created_at);
CREATE INDEX idx_ai_project ON ai_runs(project_id, created_at);
CREATE INDEX idx_pending_project ON pending_runs(project_id, created_at);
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


def _insert_sample(database: Path, *, pending: bool, remote_calls: int = 0) -> dict:
    project = domain.validate_project(
        {
            "name": "legacy-billing",
            "repo": "acme/legacy-billing",
            "package_manager": "pip",
            "current_version": "1.4.2",
            "target_version": "2.0.0",
            "notes": "pre-Alembic sample",
            "dependencies": "sqlalchemy | 1.4.2 | 2.0.0 | breaking",
        }
    )
    plan = domain.build_plan(project)
    with closing(sqlite3.connect(database)) as conn:
        conn.execute(
            "INSERT INTO projects (id,name,repo,package_manager,current_version,target_version,notes,dependencies,created_at,updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                "legacy-project",
                project["name"],
                project["repo"],
                project["package_manager"],
                project["current_version"],
                project["target_version"],
                project["notes"],
                json.dumps(project["dependencies"], ensure_ascii=False),
                TIMESTAMP,
                TIMESTAMP,
            ),
        )
        columns = "id,project_id,score,decision,summary,data,created_at,updated_at"
        values = [
            "legacy-plan",
            "legacy-project",
            plan["score"],
            plan["decision"],
            plan["summary"],
            json.dumps(plan, ensure_ascii=False),
            TIMESTAMP,
            TIMESTAMP,
        ]
        existing = {row[1] for row in conn.execute("PRAGMA table_info(plans)")}
        if "version" in existing:
            columns = "id,project_id,score,decision,summary,data,version,created_at,updated_at"
            values = values[:6] + [1] + values[6:]
        conn.execute(f"INSERT INTO plans ({columns}) VALUES ({','.join('?' for _ in values)})", values)
        conn.execute(
            "INSERT INTO settings (key,value,updated_at) VALUES (?,?,?)",
            ("legacy_setting", json.dumps("kept", ensure_ascii=False), TIMESTAMP),
        )
        if pending:
            pending_columns = {
                "id": "legacy-pending",
                "project_id": "legacy-project",
                "plan_id": "legacy-plan",
                "capability": "judge",
                "payload": "{}",
                "messages": json.dumps([{"role": "user", "content": "legacy"}], ensure_ascii=False),
                "preview": "[user]\nlegacy",
                "request_json": json.dumps(
                    {"plan_version": 1, "plan_digest": plan_digest(plan)}, ensure_ascii=False
                ),
                "provider": "byok",
                "model": "synthetic-model",
                "status": "pending",
                "error": "",
                "claim_token": "",
                "created_at": TIMESTAMP,
                "expires_at": FUTURE,
                "started_at": None,
                "finished_at": None,
            }
            existing_pending = {row[1] for row in conn.execute("PRAGMA table_info(pending_runs)")}
            if "plan_version" in existing_pending:
                pending_columns.update(
                    {
                        "plan_version": 1,
                        "plan_digest": plan_digest(plan),
                        "plan_snapshot": json.dumps(plan, ensure_ascii=False),
                    }
                )
            if "remote_calls" in existing_pending:
                pending_columns["remote_calls"] = remote_calls
            names = list(pending_columns)
            conn.execute(
                f"INSERT INTO pending_runs ({','.join(names)}) VALUES ({','.join('?' for _ in names)})",
                [pending_columns[name] for name in names],
            )
        conn.commit()
    return {"project": project, "plan": plan}


def _case(tmp: Path, name: str, ddl: str, *, pending: bool, remote_calls: int = 0) -> dict:
    database = tmp / f"{name}.db"
    with closing(sqlite3.connect(database)) as conn:
        conn.executescript(ddl)
        conn.commit()
    sample = _insert_sample(database, pending=pending, remote_calls=remote_calls)
    store = Store(database)
    preserved_project = store.get_project("legacy-project")
    preserved_plan = store.get_plan("legacy-plan")
    pending_row = store.get_pending("legacy-pending") if pending else None
    # Exercise a write path and reopen the database to prove the repaired
    # columns are usable, not merely present in PRAGMA output.
    store.update_project(
        "legacy-project",
        {
            **preserved_project,
            "notes": "updated after " + name,
        },
    )
    updated_plan = store.update_plan(
        "legacy-plan",
        sample["plan"],
        expected_version=1,
        expected_digest=plan_digest(sample["plan"]),
    )
    reopen = Store(database)
    with closing(sqlite3.connect(database)) as conn:
        columns = {
            "plans": {row[1] for row in conn.execute("PRAGMA table_info(plans)")},
            "pending_runs": {row[1] for row in conn.execute("PRAGMA table_info(pending_runs)")},
            "remote_attempts": {
                row[1] for row in conn.execute("PRAGMA table_info(remote_attempts)")
            },
        }
        counts = {
            table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("projects", "plans", "ai_runs", "pending_runs", "settings", "remote_attempts")
        }
    return {
        "case": name,
        "from": name,
        "to": current_revision(database),
        "project_preserved": bool(
            preserved_project and preserved_project["name"] == "legacy-billing"
        ),
        "plan_preserved": bool(
            preserved_plan and preserved_plan["decision"] == sample["plan"]["decision"]
        ),
        "plan_version_after_write": updated_plan["version"],
        "reopen_project_kept": bool(
            reopen.get_project("legacy-project")["notes"] == "updated after " + name
        ),
        "legacy_pending_status": pending_row["status"] if pending_row else None,
        "legacy_pending_error": pending_row["error"] if pending_row else None,
        "legacy_pending_preview_schema": pending_row["preview_schema"] if pending_row else None,
        "pending_columns": sorted(columns["pending_runs"]),
        "plan_columns": sorted(columns["plans"]),
        "remote_attempt_columns": sorted(columns["remote_attempts"]),
        "counts": counts,
    }


def _unknown_schema(tmp: Path) -> dict:
    database = tmp / "unknown.db"
    with closing(sqlite3.connect(database)) as conn:
        conn.execute("CREATE TABLE projects (id TEXT PRIMARY KEY)")
        conn.commit()
    try:
        Store(database)
    except ValueError as exc:
        with closing(sqlite3.connect(database)) as conn:
            version_table = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='alembic_version'"
            ).fetchone()
        return {"case": "unknown", "rejected": True, "error": str(exc), "stamped": bool(version_table)}
    return {"case": "unknown", "rejected": False, "error": "", "stamped": True}


def _attempt_ledger_case(tmp: Path) -> dict:
    database = tmp / "attempt-ledger.db"
    from alembic import command

    config = _config(database)
    command.upgrade(config, "0002_stepwise_pending")
    with closing(sqlite3.connect(database)) as conn:
        conn.execute(
            "INSERT INTO projects (id,name,repo,package_manager,current_version,target_version,notes,dependencies,created_at,updated_at)"
            " VALUES ('p','p','','pip','1','2','','[]',?,?)",
            (TIMESTAMP, TIMESTAMP),
        )
        conn.execute(
            "INSERT INTO plans (id,project_id,score,decision,summary,data,version,created_at,updated_at)"
            " VALUES ('pl','p',0,'go','','{}',1,?,?)",
            (TIMESTAMP, TIMESTAMP),
        )
        conn.execute(
            "INSERT INTO pending_runs (id,project_id,plan_id,capability,payload,messages,preview,request_json,"
            "plan_version,plan_digest,plan_snapshot,provider,model,status,error,claim_token,created_at,expires_at,"
            "started_at,finished_at,project_snapshot,project_digest,observe_step,trace_json,remote_calls)"
            " VALUES ('old','p','pl','judge','{}','[]','','{}',1,'','{}','byok','m','completed','','',?,?,?,?, '{}','',1,'[]',2)",
            (TIMESTAMP, TIMESTAMP, TIMESTAMP, TIMESTAMP),
        )
        # Simulate the previous 0002 quoted-default bug.
        conn.execute(
            "UPDATE pending_runs SET project_snapshot=? , project_digest=?, trace_json=? WHERE id='old'",
            ("'{}'", "''", "'[]'"),
        )
        conn.commit()
    store = Store(database)
    with closing(sqlite3.connect(database)) as conn:
        attempts = conn.execute(
            "SELECT COUNT(*) FROM remote_attempts WHERE pending_id='old'"
        ).fetchone()[0]
        normalized = conn.execute(
            "SELECT project_snapshot, project_digest, trace_json FROM pending_runs WHERE id='old'"
        ).fetchone()
        revision = current_revision(database)
    return {
        "case": "0.4.0 remote_calls backfill",
        "to": revision,
        "backfilled_attempts": int(attempts),
        "remote_attempts_today": store.remote_attempts_today(),
        "normalized_defaults": list(normalized),
    }


def _bad_defaults_case(tmp: Path) -> dict:
    """An early 0.4.0 database stamped at 0003 but with empty project columns."""
    database = tmp / "0.4.0-bad-defaults.db"
    with closing(sqlite3.connect(database)) as conn:
        conn.executescript(DDL_032)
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
        conn.execute("INSERT INTO alembic_version (version_num) VALUES ('0003_remote_attempts')")
        conn.commit()
    sample = _insert_sample(database, pending=True)
    store = Store(database)
    pending = store.get_pending("legacy-pending")
    return {
        "case": "0.4.0 empty project defaults",
        "from": "0003_remote_attempts",
        "to": current_revision(database),
        "project_preserved": store.get_project("legacy-project")["name"] == sample["project"]["name"],
        "settings_preserved": store.get_settings().get("legacy_setting") == "kept",
        "legacy_pending_status": pending["status"],
        "legacy_pending_error": pending["error"],
        "legacy_pending_preview_schema": pending["preview_schema"],
        "empty_project_snapshot": pending["project_snapshot"] == {},
    }


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        cases = [
            _case(tmp, "0.3.1", DDL_031, pending=True),
            _case(tmp, "0.3.2", DDL_032, pending=True),
            _bad_defaults_case(tmp),
            _attempt_ledger_case(tmp),
            _unknown_schema(tmp),
        ]
    evidence = {
        "head": "0004_preview_trust",
        "cases": cases,
        "all_known_upgraded": all(case.get("to") == "0004_preview_trust" for case in cases if case["case"] != "unknown"),
        "unknown_rejected_without_stamp": bool(cases[-1].get("rejected") and not cases[-1].get("stamped")),
    }
    output = OUT / "migration-evidence.json"
    output.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"ok": True, "output": str(output), "evidence": evidence}, ensure_ascii=False))


if __name__ == "__main__":
    main()
