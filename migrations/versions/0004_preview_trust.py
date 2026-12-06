"""expire pending runs that do not have a trusted 0.4 preview

Revision ID: 0004_preview_trust
Revises: 0003_remote_attempts
Create Date: 2026-12-06

0.3.2 and early 0.4.0 rows can have ``project_snapshot='{}'`` and an empty
``project_digest`` after the stepwise columns were added with defaults.  They
must not be sent with an empty project or without the per-step authorization
that the current code requires.  ``preview_schema`` is set to 1 only by the new
preview writer; any older pending/running row is kept for audit but expired and
must be previewed again.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "0004_preview_trust"
down_revision = "0003_remote_attempts"
branch_labels = None
depends_on = None

PREVIEW_SCHEMA = 1


def _digest(value: object) -> str:
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _object(value: object) -> dict:
    try:
        parsed = json.loads(str(value or "{}"))
    except (TypeError, ValueError, json.JSONDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _messages(value: object) -> list:
    try:
        parsed = json.loads(str(value or "[]"))
    except (TypeError, ValueError, json.JSONDecodeError):
        return []
    return parsed if isinstance(parsed, list) else []


def _trace(value: object) -> list:
    try:
        parsed = json.loads(str(value or "[]"))
    except (TypeError, ValueError, json.JSONDecodeError):
        return []
    return parsed if isinstance(parsed, list) else []


def _legacy_reason() -> str:
    return (
        "旧版待确认记录缺少可信项目快照/摘要或逐步观察授权，"
        "已安全失效；请重新预览"
    )


def _untrusted_reason(row: Any) -> str:
    try:
        if int(row["preview_schema"] or 0) != PREVIEW_SCHEMA:
            return _legacy_reason()
    except (KeyError, TypeError, ValueError):
        return _legacy_reason()

    project = _object(row["project_snapshot"])
    project_digest = str(row["project_digest"] or "")
    if not project or not project_digest or _digest(project) != project_digest:
        return "旧版待确认记录缺少可信项目快照/摘要，已安全失效；请重新预览"

    request = _object(row["request_json"])
    messages = _messages(row["messages"])
    if not messages or request.get("content_digest") != _digest(messages):
        return "旧版待确认记录缺少完整发送摘要，已安全失效；请重新预览"
    if request.get("project_digest") != project_digest:
        return "旧版待确认记录缺少完整项目绑定，已安全失效；请重新预览"

    plan = _object(row["plan_snapshot"])
    if not plan:
        return "旧版待确认记录缺少可信计划快照，已安全失效；请重新预览"
    plan_digest_value = str(row["plan_digest"] or "")
    if str(request.get("plan_digest", "")) != plan_digest_value:
        return "旧版待确认记录缺少完整计划绑定，已安全失效；请重新预览"
    try:
        if int(request.get("plan_version", -1)) != int(row["plan_version"] or 0):
            return "旧版待确认记录的计划版本不一致，已安全失效；请重新预览"
    except (TypeError, ValueError):
        return "旧版待确认记录的计划版本不一致，已安全失效；请重新预览"
    is_observe = str(row["capability"] or "") == "observe"
    if not is_observe and _digest(plan) != plan_digest_value:
        return "旧版待确认记录的计划摘要不一致，已安全失效；请重新预览"

    if is_observe:
        try:
            step = int(row["observe_step"] or 0)
            request_step = int(request.get("observe_step", 0) or 0)
            max_steps = int(request.get("max_model_steps", 0) or 0)
        except (TypeError, ValueError):
            return "旧版逐步观察记录缺少逐步授权，已安全失效；请重新预览"
        if not 1 <= step <= 3 or request_step != step or max_steps < step:
            return "旧版逐步观察记录缺少逐步授权，已安全失效；请重新预览"
        if step == 1 and _digest(plan) != plan_digest_value:
            return "旧版逐步观察记录的计划摘要不一致，已安全失效；请重新预览"
        if step > 1 and not _trace(row["trace_json"]):
            return "旧版逐步观察记录缺少已确认工具轨迹，已安全失效；请重新预览"
    return ""


def upgrade() -> None:
    bind = op.get_bind()
    existing = {column["name"] for column in sa.inspect(bind).get_columns("pending_runs")}
    if "preview_schema" not in existing:
        op.add_column(
            "pending_runs",
            sa.Column("preview_schema", sa.Integer(), nullable=False, server_default="0"),
        )

    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows = bind.execute(
        sa.text("SELECT * FROM pending_runs WHERE status IN ('pending','running')")
    ).mappings().all()
    for row in rows:
        reason = _untrusted_reason(row)
        if not reason:
            continue
        bind.execute(
            sa.text(
                "UPDATE pending_runs SET status='expired', error=:error, "
                "finished_at=COALESCE(finished_at, :now) "
                "WHERE id=:id AND status IN ('pending','running')"
            ),
            {"error": reason, "now": now, "id": row["id"]},
        )


def downgrade() -> None:
    bind = op.get_bind()
    existing = {column["name"] for column in sa.inspect(bind).get_columns("pending_runs")}
    if "preview_schema" in existing:
        with op.batch_alter_table("pending_runs") as batch:
            batch.drop_column("preview_schema")
