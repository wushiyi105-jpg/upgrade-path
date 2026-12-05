from __future__ import annotations

import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _id() -> str:
    return uuid.uuid4().hex[:12]


class Store:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path or os.environ.get("APP_DB", "data/app.db"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init()

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        conn = self._conn()
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init(self) -> None:
        with self._db() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    repo TEXT NOT NULL DEFAULT '',
                    package_manager TEXT NOT NULL DEFAULT 'pip',
                    current_version TEXT NOT NULL,
                    target_version TEXT NOT NULL,
                    notes TEXT NOT NULL DEFAULT '',
                    dependencies TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS plans (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    score INTEGER NOT NULL,
                    decision TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    data TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS ai_runs (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    plan_id TEXT,
                    capability TEXT NOT NULL,
                    input TEXT NOT NULL,
                    output TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_plans_project ON plans(project_id, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_ai_project ON ai_runs(project_id, created_at DESC);
                """
            )

    def create_project(self, project: dict[str, Any]) -> dict[str, Any]:
        pid = _id()
        now = _now()
        with self._db() as conn:
            conn.execute(
                "INSERT INTO projects (id,name,repo,package_manager,current_version,target_version,notes,dependencies,created_at,updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    pid,
                    project["name"],
                    project.get("repo", ""),
                    project.get("package_manager", "pip"),
                    project["current_version"],
                    project["target_version"],
                    project.get("notes", ""),
                    json.dumps(project.get("dependencies", []), ensure_ascii=False),
                    now,
                    now,
                ),
            )
        return self.get_project(pid)  # type: ignore[return-value]

    def list_projects(self) -> list[dict[str, Any]]:
        with self._db() as conn:
            rows = conn.execute("SELECT * FROM projects ORDER BY updated_at DESC").fetchall()
        return [self._project(row) for row in rows]

    def get_project(self, pid: str) -> dict[str, Any] | None:
        with self._db() as conn:
            row = conn.execute("SELECT * FROM projects WHERE id = ?", (pid,)).fetchone()
        return self._project(row) if row else None

    def update_project(self, pid: str, project: dict[str, Any]) -> dict[str, Any]:
        now = _now()
        with self._db() as conn:
            conn.execute(
                "UPDATE projects SET name=?,repo=?,package_manager=?,current_version=?,target_version=?,notes=?,dependencies=?,updated_at=? WHERE id=?",
                (
                    project["name"],
                    project.get("repo", ""),
                    project.get("package_manager", "pip"),
                    project["current_version"],
                    project["target_version"],
                    project.get("notes", ""),
                    json.dumps(project.get("dependencies", []), ensure_ascii=False),
                    now,
                    pid,
                ),
            )
        return self.get_project(pid)  # type: ignore[return-value]

    def save_plan(self, project_id: str, plan: dict[str, Any]) -> dict[str, Any]:
        plan_id = _id()
        now = _now()
        with self._db() as conn:
            conn.execute(
                "INSERT INTO plans (id,project_id,score,decision,summary,data,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)",
                (
                    plan_id,
                    project_id,
                    int(plan.get("score", 0)),
                    plan.get("decision", "canary"),
                    plan.get("summary", ""),
                    json.dumps(plan, ensure_ascii=False),
                    now,
                    now,
                ),
            )
            conn.execute("UPDATE projects SET updated_at=? WHERE id=?", (now, project_id))
        return self.get_plan(plan_id)  # type: ignore[return-value]

    def update_plan(self, plan_id: str, plan: dict[str, Any]) -> dict[str, Any]:
        now = _now()
        with self._db() as conn:
            conn.execute(
                "UPDATE plans SET score=?,decision=?,summary=?,data=?,updated_at=? WHERE id=?",
                (
                    int(plan.get("score", 0)),
                    plan.get("decision", "canary"),
                    plan.get("summary", ""),
                    json.dumps(plan, ensure_ascii=False),
                    now,
                    plan_id,
                ),
            )
            row = conn.execute("SELECT project_id FROM plans WHERE id=?", (plan_id,)).fetchone()
            if row:
                conn.execute("UPDATE projects SET updated_at=? WHERE id=?", (now, row["project_id"]))
        return self.get_plan(plan_id)  # type: ignore[return-value]

    def get_plan(self, plan_id: str) -> dict[str, Any] | None:
        with self._db() as conn:
            row = conn.execute("SELECT * FROM plans WHERE id=?", (plan_id,)).fetchone()
        return self._plan(row) if row else None

    def latest_plan(self, project_id: str) -> dict[str, Any] | None:
        with self._db() as conn:
            row = conn.execute(
                "SELECT * FROM plans WHERE project_id=? ORDER BY created_at DESC, rowid DESC LIMIT 1",
                (project_id,),
            ).fetchone()
        return self._plan(row) if row else None

    def save_ai_run(
        self, project_id: str, plan_id: str | None, capability: str, payload: dict[str, Any], output: dict[str, Any]
    ) -> dict[str, Any]:
        rid = _id()
        now = _now()
        with self._db() as conn:
            conn.execute(
                "INSERT INTO ai_runs (id,project_id,plan_id,capability,input,output,created_at) VALUES (?,?,?,?,?,?,?)",
                (
                    rid,
                    project_id,
                    plan_id,
                    capability,
                    json.dumps(payload, ensure_ascii=False),
                    json.dumps(output, ensure_ascii=False),
                    now,
                ),
            )
        return self.get_ai_run(rid)  # type: ignore[return-value]

    def get_ai_run(self, rid: str) -> dict[str, Any] | None:
        with self._db() as conn:
            row = conn.execute("SELECT * FROM ai_runs WHERE id=?", (rid,)).fetchone()
        return self._ai_run(row) if row else None

    def list_ai_runs(self, project_id: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        with self._db() as conn:
            if project_id:
                rows = conn.execute(
                    "SELECT * FROM ai_runs WHERE project_id=? ORDER BY created_at DESC, rowid DESC LIMIT ?",
                    (project_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM ai_runs ORDER BY created_at DESC, rowid DESC LIMIT ?", (limit,)
                ).fetchall()
        return [self._ai_run(row) for row in rows]

    def get_settings(self) -> dict[str, Any]:
        defaults = {
            "provider_mode": "local-simulation",
            "model_name": "upgrade-path-local",
            "base_url": "",
            "key_hint": "",
            "note": "本地模拟能力，不调用外部模型；真实模型连接需用户自行配置与验证。",
        }
        with self._db() as conn:
            rows = conn.execute("SELECT key,value FROM settings").fetchall()
        for row in rows:
            try:
                defaults[row["key"]] = json.loads(row["value"])
            except json.JSONDecodeError:
                defaults[row["key"]] = row["value"]
        return defaults

    def save_settings(self, values: dict[str, Any]) -> dict[str, Any]:
        now = _now()
        allowed = {"provider_mode", "model_name", "base_url", "key_hint", "note"}
        with self._db() as conn:
            for key, value in values.items():
                if key in allowed:
                    conn.execute(
                        "INSERT INTO settings (key,value,updated_at) VALUES (?,?,?)"
                        " ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at",
                        (key, json.dumps(value, ensure_ascii=False), now),
                    )
        return self.get_settings()

    def stats(self) -> dict[str, int]:
        with self._db() as conn:
            projects = conn.execute("SELECT COUNT(*) AS n FROM projects").fetchone()["n"]
            plans = conn.execute("SELECT COUNT(*) AS n FROM plans").fetchone()["n"]
            blocked = conn.execute("SELECT COUNT(*) AS n FROM plans WHERE decision='block'").fetchone()["n"]
            runs = conn.execute("SELECT COUNT(*) AS n FROM ai_runs").fetchone()["n"]
            done = 0
            for row in conn.execute("SELECT data FROM plans").fetchall():
                data = json.loads(row["data"])
                done += sum(1 for task in data.get("tasks", []) if task.get("status") == "done")
        return {"projects": projects, "plans": plans, "blocked": blocked, "runs": runs, "tasks_done": done}

    @staticmethod
    def _project(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "name": row["name"],
            "repo": row["repo"],
            "package_manager": row["package_manager"],
            "current_version": row["current_version"],
            "target_version": row["target_version"],
            "notes": row["notes"],
            "dependencies": json.loads(row["dependencies"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    @staticmethod
    def _plan(row: sqlite3.Row) -> dict[str, Any]:
        data = json.loads(row["data"])
        return {
            "id": row["id"],
            "project_id": row["project_id"],
            "score": row["score"],
            "decision": row["decision"],
            "summary": row["summary"],
            "data": data,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    @staticmethod
    def _ai_run(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "project_id": row["project_id"],
            "plan_id": row["plan_id"],
            "capability": row["capability"],
            "input": json.loads(row["input"]),
            "output": json.loads(row["output"]),
            "created_at": row["created_at"],
        }
