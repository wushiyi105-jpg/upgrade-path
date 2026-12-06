"""repair legacy schemas and record per-attempt BYOK budget

Revision ID: 0003_remote_attempts
Revises: 0002_stepwise_pending
Create Date: 2026-12-06

``0001_initial`` repairs a pre-Alembic 0.3.1 database when Alembic is allowed to
run from the base revision.  This revision is also a safety net for databases
that were previously stamped at ``0001``/``0002`` while still missing columns.
It then creates the append-only attempt ledger used by the daily budget, so a
multi-step preview can never hide an already-issued request.
"""
from __future__ import annotations

from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision = "0003_remote_attempts"
down_revision = "0002_stepwise_pending"
branch_labels = None
depends_on = None

BASELINE_COLUMNS = (
    ("plans", "version", sa.Integer(), "1"),
    ("pending_runs", "plan_version", sa.Integer(), "0"),
    ("pending_runs", "plan_digest", sa.Text(), ""),
    ("pending_runs", "plan_snapshot", sa.Text(), "{}"),
)

STEPWISE_COLUMNS = (
    ("project_snapshot", sa.Text(), "{}"),
    ("project_digest", sa.Text(), ""),
    ("observe_step", sa.Integer(), "1"),
    ("trace_json", sa.Text(), "[]"),
    ("remote_calls", sa.Integer(), "0"),
)


def _existing_columns(table: str) -> set[str]:
    return {str(column["name"]) for column in sa.inspect(op.get_bind()).get_columns(table)}


def _ensure(table: str, columns: tuple[tuple[str, sa.types.TypeEngine, str], ...]) -> list[str]:
    existing = _existing_columns(table)
    added: list[str] = []
    for name, type_, default in columns:
        if name not in existing:
            op.add_column(
                table,
                sa.Column(name, type_, nullable=False, server_default=default),
            )
            added.append(name)
    return added


def upgrade() -> None:
    repaired = False
    for table, name, type_, default in BASELINE_COLUMNS:
        repaired = bool(_ensure(table, ((name, type_, default),))) or repaired
    repaired = bool(_ensure("pending_runs", STEPWISE_COLUMNS)) or repaired

    if repaired:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        op.execute(
            sa.text(
                "UPDATE pending_runs SET status='expired', "
                "error=:error, finished_at=COALESCE(finished_at, :now) "
                "WHERE status IN ('pending','running')"
            ).bindparams(
                error="旧 schema 升级补齐了缺失列，未完成的旧确认已安全失效；请重新生成计划",
                now=now,
            )
        )

    # 0002 historically used quoted server defaults (``'{}'`` / ``'[]'``), which
    # SQLite stored literally.  Normalize those exact legacy values before any
    # row is read as JSON; rows with real user JSON are left untouched.
    for column, bad, good in (
        ("project_snapshot", "'{}'", "{}"),
        ("project_digest", "''", ""),
        ("trace_json", "'[]'", "[]"),
    ):
        op.execute(
            sa.text(
                f"UPDATE pending_runs SET {column}=:good WHERE {column}=:bad"
            ).bindparams(good=good, bad=bad)
        )

    op.create_table(
        "remote_attempts",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("pending_id", sa.Text(), nullable=False),
        sa.Column("project_id", sa.Text(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False, server_default="byok"),
        sa.Column("attempted_at", sa.Text(), nullable=False),
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_remote_attempts_day "
        "ON remote_attempts(provider, attempted_at)"
    )

    # Backfill attempts that were counted only as a pending-row integer before
    # this ledger existed.  The original created_at is the only timestamp
    # available; using it is conservative for the day on which the request was
    # authorized, and it is never discarded by status changes.
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT id, project_id, provider, "
            "COALESCE(NULLIF(started_at,''), NULLIF(finished_at,''), created_at) AS attempted_at, "
            "remote_calls FROM pending_runs WHERE remote_calls > 0"
        )
    ).mappings()
    for row in rows:
        attempted_at = str(row["attempted_at"] or datetime.now(timezone.utc).isoformat(timespec="seconds"))
        for index in range(int(row["remote_calls"])):
            bind.execute(
                sa.text(
                    "INSERT OR IGNORE INTO remote_attempts "
                    "(id, pending_id, project_id, provider, attempted_at) "
                    "VALUES (:id, :pending_id, :project_id, :provider, :attempted_at)"
                ),
                {
                    "id": f"legacy-{row['id']}-{index}",
                    "pending_id": row["id"],
                    "project_id": row["project_id"],
                    "provider": row["provider"] or "byok",
                    "attempted_at": attempted_at,
                },
            )


def downgrade() -> None:
    op.drop_index("idx_remote_attempts_day", table_name="remote_attempts")
    op.drop_table("remote_attempts")
