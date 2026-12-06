"""Versioned database migration runner.

The SQLite adapter calls :func:`upgrade_database` on startup.  Alembic owns the
schema versions; an existing pre-Alembic database is stamped at the 0.3.2
baseline and then upgraded, so data already in ``projects``, ``plans``,
``ai_runs`` and ``settings`` is preserved.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from alembic import command
from alembic.config import Config

BASELINE_REVISION = "0001_initial"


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


def _table_names(database: Path) -> set[str]:
    conn = sqlite3.connect(database)
    try:
        rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    finally:
        conn.close()
    return {str(row[0]) for row in rows}


def current_revision(database: str | Path) -> str:
    path = Path(database)
    if not path.exists():
        return ""
    names = _table_names(path)
    if "alembic_version" not in names:
        return ""
    conn = sqlite3.connect(path)
    try:
        row = conn.execute("SELECT version_num FROM alembic_version").fetchone()
    finally:
        conn.close()
    return str(row[0]) if row else ""


def upgrade_database(database: str | Path) -> str:
    """Upgrade an empty, legacy or already-versioned SQLite database to head."""
    path = Path(database)
    path.parent.mkdir(parents=True, exist_ok=True)
    config = _config(path)
    tables = _table_names(path)
    if tables and "alembic_version" not in tables:
        # 0.3.2 and earlier created tables through Store._init rather than
        # Alembic.  Treat that schema as the first revision, then apply 0002.
        command.stamp(config, BASELINE_REVISION)
    command.upgrade(config, "head")
    return current_revision(path)


__all__ = ["BASELINE_REVISION", "current_revision", "upgrade_database"]
