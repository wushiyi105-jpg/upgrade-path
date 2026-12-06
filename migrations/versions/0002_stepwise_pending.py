"""stepwise observation confirmation and per-call budget

Revision ID: 0002_stepwise_pending
Revises: 0001_initial
Create Date: 2026-12-06
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002_stepwise_pending"
down_revision = "0001_initial"
branch_labels = None
depends_on = None

COLUMNS = (
    ("project_snapshot", sa.Text(), "'{}'"),
    ("project_digest", sa.Text(), "''"),
    ("observe_step", sa.Integer(), "1"),
    ("trace_json", sa.Text(), "'[]'"),
    ("remote_calls", sa.Integer(), "0"),
)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing = {column["name"] for column in inspector.get_columns("pending_runs")}
    for name, type_, default in COLUMNS:
        if name not in existing:
            op.add_column(
                "pending_runs",
                sa.Column(name, type_, nullable=False, server_default=default),
            )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing = {column["name"] for column in inspector.get_columns("pending_runs")}
    with op.batch_alter_table("pending_runs") as batch:
        for name, _, _ in reversed(COLUMNS):
            if name in existing:
                batch.drop_column(name)
