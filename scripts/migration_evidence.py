"""CI evidence: migrate a pre-Alembic 0.3.2 sample to the current head.

This script does not call a model or run the product's test suite.  It creates
a 0.3.2-shaped database, stamps it as the Alembic baseline, upgrades it through
the SQLite adapter, and records the preserved data and new columns.
"""
from __future__ import annotations

import json
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from alembic import command

from app import domain
from app.migrations import _config, current_revision
from app.store import Store

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "artifacts" / "migration"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        database = Path(tmp) / "legacy-0.3.2.db"
        config = _config(database)
        command.upgrade(config, "0001_initial")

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
        timestamp = "2026-12-06T00:00:00+00:00"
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
                    timestamp,
                    timestamp,
                ),
            )
            conn.execute(
                "INSERT INTO plans (id,project_id,score,decision,summary,data,version,created_at,updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    "legacy-plan",
                    "legacy-project",
                    plan["score"],
                    plan["decision"],
                    plan["summary"],
                    json.dumps(plan, ensure_ascii=False),
                    1,
                    timestamp,
                    timestamp,
                ),
            )
            # Simulate a 0.3.2 database created by Store._init rather than Alembic.
            conn.execute("DROP TABLE alembic_version")
            conn.commit()

        store = Store(database)
        preserved_project = store.get_project("legacy-project")
        preserved_plan = store.get_plan("legacy-plan")
        with closing(sqlite3.connect(database)) as conn:
            columns = {
                row[1] for row in conn.execute("PRAGMA table_info(pending_runs)").fetchall()
            }
            counts = {
                table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in ("projects", "plans", "ai_runs", "pending_runs", "settings")
            }
        evidence = {
            "from": "pre-Alembic 0.3.2 sample",
            "to": current_revision(database),
            "project_preserved": bool(preserved_project and preserved_project["name"] == "legacy-billing"),
            "plan_preserved": bool(preserved_plan and preserved_plan["decision"] == plan["decision"]),
            "project_count": counts["projects"],
            "plan_count": counts["plans"],
            "pending_columns": sorted(columns),
            "has_stepwise_columns": {
                name: name in columns
                for name in (
                    "project_snapshot",
                    "project_digest",
                    "observe_step",
                    "trace_json",
                    "remote_calls",
                )
            },
            "counts": counts,
        }
        output = OUT / "migration-evidence.json"
        output.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"ok": True, "output": str(output), "evidence": evidence}, ensure_ascii=False))


if __name__ == "__main__":
    main()
