"""initial 0.3.2 schema baseline

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-06

This revision also upgrades a pre-Alembic 0.3.1 database in place.  The original
0.3.1 ``Store._init`` created the same tables but lacked ``plans.version`` and
the pending plan snapshot columns.  A legacy database is therefore not stamped
blindly: Alembic runs this revision, missing columns are added with defaults,
and any in-flight old confirmation is explicitly expired.
"""
from __future__ import annotations

from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None

PLAN_OPTIONAL_COLUMNS = (
    ("version", sa.Integer(), "1"),
)

PENDING_OPTIONAL_COLUMNS = (
    ("plan_version", sa.Integer(), "0"),
    ("plan_digest", sa.Text(), ""),
    ("plan_snapshot", sa.Text(), "{}"),
)


def _inspector() -> sa.Inspector:
    return sa.inspect(op.get_bind())


def _columns(table: str) -> set[str]:
    return {str(column["name"]) for column in _inspector().get_columns(table)}


def _ensure_columns(
    table: str, columns: tuple[tuple[str, sa.types.TypeEngine, str], ...]
) -> list[str]:
    existing = _columns(table)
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
    inspector = _inspector()

    if not inspector.has_table("projects"):
        op.create_table(
            "projects",
            sa.Column("id", sa.Text(), primary_key=True),
            sa.Column("name", sa.Text(), nullable=False),
            sa.Column("repo", sa.Text(), nullable=False, server_default=""),
            sa.Column("package_manager", sa.Text(), nullable=False, server_default="pip"),
            sa.Column("current_version", sa.Text(), nullable=False),
            sa.Column("target_version", sa.Text(), nullable=False),
            sa.Column("notes", sa.Text(), nullable=False, server_default=""),
            sa.Column("dependencies", sa.Text(), nullable=False, server_default="[]"),
            sa.Column("created_at", sa.Text(), nullable=False),
            sa.Column("updated_at", sa.Text(), nullable=False),
        )

    if not inspector.has_table("plans"):
        op.create_table(
            "plans",
            sa.Column("id", sa.Text(), primary_key=True),
            sa.Column("project_id", sa.Text(), nullable=False),
            sa.Column("score", sa.Integer(), nullable=False),
            sa.Column("decision", sa.Text(), nullable=False),
            sa.Column("summary", sa.Text(), nullable=False),
            sa.Column("data", sa.Text(), nullable=False),
            sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("created_at", sa.Text(), nullable=False),
            sa.Column("updated_at", sa.Text(), nullable=False),
            sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        )

    if not inspector.has_table("ai_runs"):
        op.create_table(
            "ai_runs",
            sa.Column("id", sa.Text(), primary_key=True),
            sa.Column("project_id", sa.Text(), nullable=False),
            sa.Column("plan_id", sa.Text(), nullable=True),
            sa.Column("capability", sa.Text(), nullable=False),
            sa.Column("input", sa.Text(), nullable=False),
            sa.Column("output", sa.Text(), nullable=False),
            sa.Column("provider", sa.Text(), nullable=False, server_default="local"),
            sa.Column("model", sa.Text(), nullable=False, server_default=""),
            sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("input_tokens", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("output_tokens", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.Text(), nullable=False),
            sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        )

    if not inspector.has_table("pending_runs"):
        op.create_table(
            "pending_runs",
            sa.Column("id", sa.Text(), primary_key=True),
            sa.Column("project_id", sa.Text(), nullable=False),
            sa.Column("plan_id", sa.Text(), nullable=False),
            sa.Column("capability", sa.Text(), nullable=False),
            sa.Column("payload", sa.Text(), nullable=False),
            sa.Column("messages", sa.Text(), nullable=False),
            sa.Column("preview", sa.Text(), nullable=False),
            sa.Column("request_json", sa.Text(), nullable=False),
            sa.Column("plan_version", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("plan_digest", sa.Text(), nullable=False, server_default=""),
            sa.Column("plan_snapshot", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("provider", sa.Text(), nullable=False),
            sa.Column("model", sa.Text(), nullable=False),
            sa.Column("status", sa.Text(), nullable=False),
            sa.Column("error", sa.Text(), nullable=False, server_default=""),
            sa.Column("claim_token", sa.Text(), nullable=False, server_default=""),
            sa.Column("created_at", sa.Text(), nullable=False),
            sa.Column("expires_at", sa.Text(), nullable=False),
            sa.Column("started_at", sa.Text(), nullable=True),
            sa.Column("finished_at", sa.Text(), nullable=True),
            sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        )

    if not inspector.has_table("settings"):
        op.create_table(
            "settings",
            sa.Column("key", sa.Text(), primary_key=True),
            sa.Column("value", sa.Text(), nullable=False),
            sa.Column("updated_at", sa.Text(), nullable=False),
        )

    added_plan_columns = _ensure_columns("plans", PLAN_OPTIONAL_COLUMNS)
    added_pending_columns = _ensure_columns("pending_runs", PENDING_OPTIONAL_COLUMNS)

    # 0.3.1 pending rows predate plan-version binding.  They cannot be sent
    # safely because there is no snapshot to compare against.  Keep the rows for
    # audit, but make the terminal state explicit and recoverable by re-preview.
    if added_plan_columns or added_pending_columns:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        op.execute(
            sa.text(
                "UPDATE pending_runs SET status='expired', "
                "error=:error, finished_at=COALESCE(finished_at, :now) "
                "WHERE status IN ('pending','running')"
            ).bindparams(
                error="旧版待确认记录缺少计划快照，已在 0.3.2 迁移时失效；请重新生成计划",
                now=now,
            )
        )

    # SQLite supports IF NOT EXISTS for indexes.  This keeps the compatibility
    # path safe for a legacy database whose indexes already exist.
    op.execute("CREATE INDEX IF NOT EXISTS idx_plans_project ON plans(project_id, created_at)")
    op.execute("CREATE INDEX IF NOT EXISTS idx_ai_project ON ai_runs(project_id, created_at)")
    op.execute("CREATE INDEX IF NOT EXISTS idx_pending_project ON pending_runs(project_id, created_at)")


def downgrade() -> None:
    op.drop_index("idx_pending_project", table_name="pending_runs")
    op.drop_index("idx_ai_project", table_name="ai_runs")
    op.drop_index("idx_plans_project", table_name="plans")
    op.drop_table("settings")
    op.drop_table("pending_runs")
    op.drop_table("ai_runs")
    op.drop_table("plans")
    op.drop_table("projects")
