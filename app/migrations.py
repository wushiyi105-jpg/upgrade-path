"""Versioned database migration runner.

The SQLite adapter calls :func:`upgrade_database` on startup.  Alembic owns the
schema versions.  A pre-Alembic database is *not* stamped blindly: its shape is
classified first, then Alembic runs from the base revision so ``0001_initial``
can repair a 0.3.1 database in place and ``0002``/``0003`` can apply the later
changes without losing data.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from alembic import command
from alembic.config import Config

BASELINE_REVISION = "0001_initial"
LEGACY_031 = "0.3.1"
LEGACY_032 = "0.3.2"

_REQUIRED_TABLES = {"projects", "plans", "ai_runs", "pending_runs", "settings"}
_REQUIRED_COLUMNS = {
    "projects": {
        "id",
        "name",
        "repo",
        "package_manager",
        "current_version",
        "target_version",
        "notes",
        "dependencies",
        "created_at",
        "updated_at",
    },
    "plans": {
        "id",
        "project_id",
        "score",
        "decision",
        "summary",
        "data",
        "created_at",
        "updated_at",
    },
    "ai_runs": {
        "id",
        "project_id",
        "plan_id",
        "capability",
        "input",
        "output",
        "provider",
        "model",
        "latency_ms",
        "input_tokens",
        "output_tokens",
        "created_at",
    },
    "pending_runs": {
        "id",
        "project_id",
        "plan_id",
        "capability",
        "payload",
        "messages",
        "preview",
        "request_json",
        "provider",
        "model",
        "status",
        "error",
        "claim_token",
        "created_at",
        "expires_at",
        "started_at",
        "finished_at",
    },
    "settings": {"key", "value", "updated_at"},
}
_PENDING_PLAN_COLUMNS = {"plan_version", "plan_digest", "plan_snapshot"}


def _script_location() -> Path:
    try:
        import migrations

        return Path(migrations.__file__).resolve().parent
    except ImportError:
        # Direct ``python scripts/...`` runs put scripts/ on sys.path rather
        # than the repository root; the source-tree location is still known.
        return Path(__file__).resolve().parents[1] / "migrations"


def _config(database: Path) -> Config:
    config = Config()
    config.set_main_option("script_location", str(_script_location()))
    config.set_main_option("sqlalchemy.url", f"sqlite:///{database.as_posix()}")
    return config


def _connect(database: Path) -> sqlite3.Connection:
    return sqlite3.connect(database)


def _table_names(database: Path) -> set[str]:
    conn = _connect(database)
    try:
        rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    finally:
        conn.close()
    return {str(row[0]) for row in rows}


def _columns(database: Path, table: str) -> set[str]:
    conn = _connect(database)
    try:
        rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    finally:
        conn.close()
    return {str(row[1]) for row in rows}


def detect_legacy_schema(database: str | Path) -> str:
    """Classify a pre-Alembic database or reject an unknown/incomplete one.

    Only the two published schemas this product can upgrade are accepted.  A
    database with missing tables, missing required columns, or a mixture of the
    0.3.1 and 0.3.2 signatures is rejected before any stamp or DDL runs.
    """
    path = Path(database)
    names = _table_names(path)
    if not names:
        return "empty"
    if "alembic_version" in names:
        return "versioned"
    missing_tables = _REQUIRED_TABLES - names
    if missing_tables:
        raise ValueError(
            "无法识别的旧数据库 schema：缺少表 "
            + ", ".join(sorted(missing_tables))
            + "；未执行迁移"
        )
    columns = {table: _columns(path, table) for table in _REQUIRED_TABLES}
    for table, required in _REQUIRED_COLUMNS.items():
        missing = required - columns[table]
        if missing:
            raise ValueError(
                f"无法识别的旧数据库 schema：{table} 缺少列 "
                + ", ".join(sorted(missing))
                + "；未执行迁移"
            )
    has_plan_version = "version" in columns["plans"]
    pending_plan_fields = _PENDING_PLAN_COLUMNS & columns["pending_runs"]
    if has_plan_version and pending_plan_fields == _PENDING_PLAN_COLUMNS:
        return LEGACY_032
    if not has_plan_version and not pending_plan_fields:
        return LEGACY_031
    raise ValueError(
        "无法识别的旧数据库 schema：计划版本列与待确认计划快照列不完整；未执行迁移"
    )


def current_revision(database: str | Path) -> str:
    path = Path(database)
    if not path.exists():
        return ""
    names = _table_names(path)
    if "alembic_version" not in names:
        return ""
    conn = _connect(path)
    try:
        row = conn.execute("SELECT version_num FROM alembic_version").fetchone()
    finally:
        conn.close()
    return str(row[0]) if row else ""


def upgrade_database(database: str | Path) -> str:
    """Upgrade an empty, known legacy or already-versioned SQLite database."""
    path = Path(database)
    path.parent.mkdir(parents=True, exist_ok=True)
    config = _config(path)
    tables = _table_names(path)
    if tables and "alembic_version" not in tables:
        detect_legacy_schema(path)
        # Do not stamp here.  Running from the base revision lets 0001 detect
        # existing 0.3.1 tables, add only the missing baseline columns and
        # preserve rows, then 0002/0003 continue in order.
    command.upgrade(config, "head")
    return current_revision(path)


__all__ = [
    "BASELINE_REVISION",
    "LEGACY_031",
    "LEGACY_032",
    "current_revision",
    "detect_legacy_schema",
    "upgrade_database",
]
