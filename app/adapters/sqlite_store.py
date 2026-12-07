from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .. import security
from ..migrations import upgrade_database

PREVIEW_SCHEMA = 1


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _later(minutes: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat(timespec="seconds")


def _id() -> str:
    return uuid.uuid4().hex[:12]


def plan_digest(plan: dict[str, Any]) -> str:
    """Stable digest of the exact plan JSON used for a preview."""
    canonical = json.dumps(plan, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def messages_digest(messages: list[dict[str, str]]) -> str:
    """Digest of the exact messages that may be sent to the model."""
    canonical = json.dumps(messages, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def preview_trust_error(pending: dict[str, Any]) -> str:
    """Return why a stored pending preview is not safe to send, or ``""``.

    The check is deliberately stricter than the old ``if digest:`` branch:
    empty project snapshots and rows written before ``preview_schema`` are not
    recoverable by guessing, so they must be expired and previewed again.
    """
    try:
        if int(pending.get("preview_schema") or 0) != PREVIEW_SCHEMA:
            return "旧版待确认记录缺少可信预览版本，已安全失效；请重新预览"
        project = pending.get("project_snapshot")
        project_digest = str(pending.get("project_digest") or "")
        if not isinstance(project, dict) or not project or not project_digest:
            return "旧版待确认记录缺少可信项目快照/摘要，已安全失效；请重新预览"
        if plan_digest(project) != project_digest:
            return "旧版待确认记录的项目摘要不一致，已安全失效；请重新预览"
        request = pending.get("request") or {}
        messages = pending.get("messages") or []
        if not isinstance(messages, list) or not messages:
            return "旧版待确认记录缺少完整发送消息，已安全失效；请重新预览"
        if request.get("content_digest") != messages_digest(messages):
            return "旧版待确认记录缺少完整发送摘要，已安全失效；请重新预览"
        if str(request.get("project_digest") or "") != project_digest:
            return "旧版待确认记录缺少完整项目绑定，已安全失效；请重新预览"
        # A plan-generation request has no plan yet.  Its authorization is bound
        # to the project snapshot and the exact prompt; the plan row is created
        # only after the model output passes validation.
        if str(pending.get("capability") or "") == "plan":
            return ""
        plan = pending.get("plan_snapshot")
        if not isinstance(plan, dict) or not plan:
            return "旧版待确认记录缺少可信计划快照，已安全失效；请重新预览"
        plan_digest_value = str(pending.get("plan_digest") or "")
        if str(request.get("plan_digest") or "") != plan_digest_value:
            return "旧版待确认记录缺少完整计划绑定，已安全失效；请重新预览"
        if int(request.get("plan_version", -1)) != int(pending.get("plan_version", -2)):
            return "旧版待确认记录的计划版本不一致，已安全失效；请重新预览"
        is_observe = str(pending.get("capability") or "") == "observe"
        if not is_observe and plan_digest(plan) != plan_digest_value:
            return "旧版待确认记录的计划摘要不一致，已安全失效；请重新预览"
        if is_observe:
            step = int(pending.get("observe_step") or 0)
            request_step = int(request.get("observe_step", 0) or 0)
            max_steps = int(request.get("max_model_steps", 0) or 0)
            if not 1 <= step <= 3 or request_step != step or max_steps < step:
                return "旧版逐步观察记录缺少逐步授权，已安全失效；请重新预览"
            if step == 1 and plan_digest(plan) != plan_digest_value:
                return "旧版逐步观察记录的计划摘要不一致，已安全失效；请重新预览"
            trace = pending.get("trace") or []
            if step > 1 and not trace:
                return "旧版逐步观察记录缺少已确认工具轨迹，已安全失效；请重新预览"
    except (AttributeError, TypeError, ValueError):
        return "旧版待确认记录无法核对，已安全失效；请重新预览"
    return ""


class PlanConflictError(ValueError):
    """The plan changed after a preview or while a model request was in flight."""


class Store:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path or os.environ.get("APP_DB", "data/app.db"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.key_path = self.path.parent / ".byok.key"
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
        upgrade_database(self.path)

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
                "INSERT INTO plans (id,project_id,score,decision,summary,data,version,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    plan_id,
                    project_id,
                    int(plan.get("score", 0)),
                    plan.get("decision", "canary"),
                    plan.get("summary", ""),
                    json.dumps(plan, ensure_ascii=False),
                    1,
                    now,
                    now,
                ),
            )
            conn.execute("UPDATE projects SET updated_at=? WHERE id=?", (now, project_id))
        return self.get_plan(plan_id)  # type: ignore[return-value]

    def update_plan(
        self,
        plan_id: str,
        plan: dict[str, Any],
        *,
        expected_version: int | None = None,
        expected_digest: str | None = None,
    ) -> dict[str, Any]:
        """Update a plan with an optional compare-and-swap guard.

        Every successful update increments ``version``.  A caller that read a
        plan for a preview can pass the version and digest it actually used; a
        concurrent edit then raises ``PlanConflictError`` instead of being
        overwritten by stale data.
        """
        now = _now()
        with self._db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT version,data FROM plans WHERE id=?", (plan_id,)
            ).fetchone()
            if not row:
                raise PlanConflictError("计划不存在")
            current_version = int(row["version"])
            current_digest = plan_digest(json.loads(row["data"]))
            if expected_version is not None and current_version != int(expected_version):
                raise PlanConflictError(
                    f"计划已更新（当前 v{current_version}，预览 v{expected_version}），旧结果未写入"
                )
            if expected_digest is not None and current_digest != expected_digest:
                raise PlanConflictError("计划内容摘要已变化，旧结果未写入")
            next_version = current_version + 1
            conn.execute(
                "UPDATE plans SET score=?,decision=?,summary=?,data=?,version=?,updated_at=? WHERE id=?",
                (
                    int(plan.get("score", 0)),
                    plan.get("decision", "canary"),
                    plan.get("summary", ""),
                    json.dumps(plan, ensure_ascii=False),
                    next_version,
                    now,
                    plan_id,
                ),
            )
            project = conn.execute(
                "SELECT project_id FROM plans WHERE id=?", (plan_id,)
            ).fetchone()
            if project:
                conn.execute(
                    "UPDATE projects SET updated_at=? WHERE id=?", (now, project["project_id"])
                )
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
        self,
        project_id: str,
        plan_id: str | None,
        capability: str,
        payload: dict[str, Any],
        output: dict[str, Any],
        *,
        provider: str = "local",
        model: str = "",
        latency_ms: int = 0,
        input_tokens: int = 0,
        output_tokens: int = 0,
    ) -> dict[str, Any]:
        rid = _id()
        now = _now()
        with self._db() as conn:
            conn.execute(
                "INSERT INTO ai_runs (id,project_id,plan_id,capability,input,output,provider,model,latency_ms,input_tokens,output_tokens,created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    rid,
                    project_id,
                    plan_id,
                    capability,
                    json.dumps(payload, ensure_ascii=False),
                    json.dumps(output, ensure_ascii=False),
                    provider,
                    model,
                    max(0, int(latency_ms)),
                    max(0, int(input_tokens)),
                    max(0, int(output_tokens)),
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
        defaults: dict[str, Any] = {
            "provider_mode": "byok",
            "model_name": "",
            "base_url": "",
            "key_hint": "",
            "note": "核心能力默认要求配置 OpenAI 兼容模型；未配置时显示“模型任务不可用”，本地规则不会代跑。",
            "timeout_seconds": 20,
            "max_output_tokens": 600,
            "daily_run_limit": 20,
            "config_generation": 1,
            "has_api_key": False,
        }
        with self._db() as conn:
            rows = conn.execute("SELECT key,value FROM settings").fetchall()
        has_key = False
        for row in rows:
            key = row["key"]
            try:
                value = json.loads(row["value"])
            except json.JSONDecodeError:
                value = row["value"]
            if key == "api_key_enc":
                has_key = True
                continue
            defaults[key] = value
        try:
            defaults["config_generation"] = max(1, int(defaults.get("config_generation", 1)))
        except (TypeError, ValueError):
            defaults["config_generation"] = 1
        defaults["has_api_key"] = has_key
        return defaults

    @staticmethod
    def _int_setting(values: dict[str, Any], key: str, current: Any, low: int, high: int) -> int:
        raw = values.get(key, current)
        try:
            number = int(raw)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{key} 必须是整数") from exc
        if not low <= number <= high:
            raise ValueError(f"{key} 必须在 {low} 到 {high} 之间")
        return number

    def save_settings(self, values: dict[str, Any]) -> dict[str, Any]:
        current = self.get_settings()
        mode = str(values.get("provider_mode", current["provider_mode"])).strip()
        if mode not in {"local-simulation", "byok"}:
            raise ValueError("运行模式只能是“BYOK 模型”或“本地演示（非 AI 结果）”")
        base_url = str(values.get("base_url", current.get("base_url", ""))).strip()
        model_name = str(values.get("model_name", current.get("model_name", ""))).strip()
        timeout_seconds = self._int_setting(values, "timeout_seconds", current["timeout_seconds"], 1, 60)
        max_output_tokens = self._int_setting(values, "max_output_tokens", current["max_output_tokens"], 64, 4000)
        daily_run_limit = self._int_setting(values, "daily_run_limit", current["daily_run_limit"], 1, 200)
        api_key = str(values.get("api_key", "")).strip()
        clear_key = str(values.get("clear_key", "")).lower() in {"1", "true", "yes", "on"}
        if mode == "byok":
            parsed = urlparse(base_url)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                raise ValueError("BYOK 端点必须是 http:// 或 https:// 地址")
            if not model_name or model_name == "upgrade-path-local":
                raise ValueError("BYOK 模式必须填写真实模型名称")
            if not api_key and not current.get("has_api_key"):
                raise ValueError("BYOK 模式必须先保存 API Key")
        normalized: dict[str, Any] = {
            "provider_mode": mode,
            "base_url": base_url,
            "model_name": model_name or ("upgrade-path-local" if mode == "local-simulation" else ""),
            "note": str(values.get("note", current.get("note", "")))[:2000],
            "timeout_seconds": timeout_seconds,
            "max_output_tokens": max_output_tokens,
            "daily_run_limit": daily_run_limit,
        }
        now = _now()
        with self._db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT value FROM settings WHERE key='config_generation'").fetchone()
            try:
                generation = int(json.loads(row["value"])) if row else 1
            except (TypeError, ValueError):
                generation = 1
            normalized["config_generation"] = generation + 1
            for key, value in normalized.items():
                conn.execute(
                    "INSERT INTO settings (key,value,updated_at) VALUES (?,?,?)"
                    " ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at",
                    (key, json.dumps(value, ensure_ascii=False), now),
                )
            if api_key:
                encrypted = security.encrypt_secret(api_key, self.key_path)
                hint = "••••" + api_key[-4:] if len(api_key) >= 8 else "已保存"
                fingerprint = hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:12]
                for key, value in (
                    ("api_key_enc", encrypted),
                    ("key_hint", hint),
                    ("key_fingerprint", fingerprint),
                ):
                    conn.execute(
                        "INSERT INTO settings (key,value,updated_at) VALUES (?,?,?)"
                        " ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at",
                        (key, json.dumps(value, ensure_ascii=False), now),
                    )
            elif clear_key:
                conn.execute(
                    "DELETE FROM settings WHERE key IN ('api_key_enc','key_hint','key_fingerprint')"
                )
        return self.get_settings()

    def get_key_ciphertext(self) -> str:
        with self._db() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key='api_key_enc'").fetchone()
        if not row:
            raise ValueError("还没有保存 BYOK API Key")
        return str(json.loads(row["value"]))

    def get_api_key(self) -> str:
        return self.decrypt_key(self.get_key_ciphertext())

    def decrypt_key(self, encrypted: str) -> str:
        return security.decrypt_secret(encrypted, self.key_path)

    def _attempts_today(self, conn: sqlite3.Connection) -> int:
        """Count actual BYOK request attempts issued today (UTC).

        ``remote_attempts`` is append-only and is written in the same
        transaction that authorizes the request, before any network call.  It
        therefore counts pending, expired, cancelled, failed and completed rows
        identically, and it is not affected by a pending row being returned to
        the ``pending`` state for a later step.
        """
        now = datetime.now(timezone.utc)
        start = now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat(
            timespec="seconds"
        )
        end = (now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)).isoformat(
            timespec="seconds"
        )
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM remote_attempts"
            " WHERE provider='byok' AND attempted_at>=? AND attempted_at<?",
            (start, end),
        ).fetchone()
        return int(row["n"])

    def remote_attempts_today(self) -> int:
        with self._db() as conn:
            return self._attempts_today(conn)

    def _recover_pending(self) -> None:
        now = datetime.now(timezone.utc)
        expired = now.isoformat(timespec="seconds")
        stale = (now - timedelta(minutes=10)).isoformat(timespec="seconds")
        with self._db() as conn:
            rows = conn.execute(
                "SELECT * FROM pending_runs WHERE status IN ('pending','running')"
            ).fetchall()
            for row in rows:
                try:
                    pending = self._pending(row)
                except (TypeError, ValueError, json.JSONDecodeError):
                    reason = "旧版待确认记录无法解析，已安全失效；请重新预览"
                else:
                    reason = preview_trust_error(pending)
                if reason:
                    conn.execute(
                        "UPDATE pending_runs SET status='expired', error=?, finished_at=?"
                        " WHERE id=? AND status IN ('pending','running')",
                        (reason, expired, row["id"]),
                    )
            conn.execute(
                "UPDATE pending_runs SET status='expired', finished_at=? WHERE status='pending' AND expires_at<=?",
                (expired, expired),
            )
            conn.execute(
                "UPDATE pending_runs SET status='failed', error='执行中断：超过 10 分钟未完成，可回退本地能力'"
                " , finished_at=? WHERE status='running' AND started_at<=?",
                (expired, stale),
            )

    def create_pending(
        self,
        project_id: str,
        plan_id: str,
        capability: str,
        payload: dict[str, Any],
        messages: list[dict[str, str]],
        preview: str,
        request_json: dict[str, Any],
        *,
        provider: str,
        model: str,
        daily_limit: int,
        plan_snapshot: dict[str, Any] | None = None,
        plan_version: int | None = None,
        plan_digest_value: str = "",
        project_snapshot: dict[str, Any] | None = None,
        project_digest: str = "",
        observe_step: int = 1,
    ) -> dict[str, Any]:
        run_id = _id()
        now = _now()
        if plan_snapshot is None or plan_version is None or not plan_digest_value:
            plan_row = self.get_plan(plan_id)
            if not plan_row:
                raise ValueError("计划不存在")
            if plan_snapshot is None:
                plan_snapshot = plan_row["data"]
            if plan_version is None:
                plan_version = int(plan_row["version"])
            if not plan_digest_value:
                plan_digest_value = plan_digest(plan_snapshot)
        if not plan_snapshot or plan_digest(plan_snapshot) != plan_digest_value:
            raise ValueError("计划快照与摘要不一致")
        if project_snapshot is None or not project_snapshot:
            project_row = self.get_project(project_id)
            if not project_row:
                raise ValueError("项目不存在")
            project_snapshot = project_row
        computed_project_digest = plan_digest(project_snapshot)
        if project_digest and project_digest != computed_project_digest:
            raise ValueError("项目快照与摘要不一致")
        project_digest = computed_project_digest

        request_payload = dict(request_json)
        content_digest = messages_digest(messages)
        if request_payload.get("content_digest") not in (None, "", content_digest):
            raise ValueError("发送消息与摘要不一致")
        if request_payload.get("project_digest") not in (None, "", project_digest):
            raise ValueError("项目快照与请求摘要不一致")
        if request_payload.get("plan_digest") not in (None, "", plan_digest_value):
            raise ValueError("计划快照与请求摘要不一致")
        if request_payload.get("plan_version") not in (None, int(plan_version)):
            raise ValueError("计划版本与请求摘要不一致")
        request_payload["content_digest"] = content_digest
        request_payload["project_digest"] = project_digest
        request_payload["plan_digest"] = plan_digest_value
        request_payload["plan_version"] = int(plan_version)
        request_payload["observe_step"] = int(observe_step)
        request_payload.setdefault(
            "max_model_steps", 3 if capability == "observe" else 1
        )
        if int(request_payload["max_model_steps"]) < int(observe_step):
            raise ValueError("逐步授权上限小于当前步骤")
        with self._db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if self._attempts_today(conn) >= daily_limit:
                raise ValueError(f"今日 BYOK 调用预算已用完（上限 {daily_limit} 次）")
            conn.execute(
                "INSERT INTO pending_runs (id,project_id,plan_id,capability,payload,messages,preview,request_json,plan_version,plan_digest,plan_snapshot,project_snapshot,project_digest,observe_step,preview_schema,trace_json,remote_calls,provider,model,status,error,created_at,expires_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    run_id,
                    project_id,
                    plan_id,
                    capability,
                    json.dumps(payload, ensure_ascii=False),
                    json.dumps(messages, ensure_ascii=False),
                    preview,
                    json.dumps(request_payload, ensure_ascii=False),
                    int(plan_version),
                    plan_digest_value,
                    json.dumps(plan_snapshot, ensure_ascii=False),
                    json.dumps(project_snapshot, ensure_ascii=False),
                    project_digest,
                    int(observe_step),
                    PREVIEW_SCHEMA,
                    "[]",
                    0,
                    provider,
                    model,
                    "pending",
                    "",
                    now,
                    _later(10),
                ),
            )
        return self.get_pending(run_id, project_id)  # type: ignore[return-value]

    def create_plan_pending(
        self,
        project_id: str,
        payload: dict[str, Any],
        messages: list[dict[str, str]],
        preview: str,
        request_json: dict[str, Any],
        *,
        provider: str,
        model: str,
        daily_limit: int,
        project_snapshot: dict[str, Any],
        project_digest: str,
    ) -> dict[str, Any]:
        """Create an authorization row for model plan generation.

        There is no plan row yet: the row is bound to the exact project snapshot
        and prompt.  A plan is written only when the confirmed model output
        passes ``domain.validate_model_plan`` in the same transaction.
        """
        run_id = _id()
        now = _now()
        if not isinstance(project_snapshot, dict) or not project_snapshot:
            raise ValueError("项目快照不能为空")
        computed_digest = plan_digest(project_snapshot)
        if project_digest and project_digest != computed_digest:
            raise ValueError("项目快照与摘要不一致")
        request_payload = dict(request_json)
        content_digest = messages_digest(messages)
        if request_payload.get("content_digest") not in (None, "", content_digest):
            raise ValueError("发送消息与摘要不一致")
        if request_payload.get("project_digest") not in (None, "", computed_digest):
            raise ValueError("项目快照与请求摘要不一致")
        request_payload.update(
            {
                "content_digest": content_digest,
                "project_digest": computed_digest,
                "capability": "plan",
                "plan_version": 0,
                "plan_digest": "",
                "observe_step": 1,
                "max_model_steps": 1,
            }
        )
        with self._db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if self._attempts_today(conn) >= daily_limit:
                raise ValueError(f"今日 BYOK 调用预算已用完（上限 {daily_limit} 次）")
            conn.execute(
                "INSERT INTO pending_runs (id,project_id,plan_id,capability,payload,messages,preview,request_json,plan_version,plan_digest,plan_snapshot,project_snapshot,project_digest,observe_step,preview_schema,trace_json,remote_calls,provider,model,status,error,created_at,expires_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    run_id,
                    project_id,
                    "",
                    "plan",
                    json.dumps(payload, ensure_ascii=False),
                    json.dumps(messages, ensure_ascii=False),
                    preview,
                    json.dumps(request_payload, ensure_ascii=False),
                    0,
                    "",
                    "{}",
                    json.dumps(project_snapshot, ensure_ascii=False),
                    computed_digest,
                    1,
                    PREVIEW_SCHEMA,
                    "[]",
                    0,
                    provider,
                    model,
                    "pending",
                    "",
                    now,
                    _later(10),
                ),
            )
        return self.get_pending(run_id, project_id)  # type: ignore[return-value]

    def get_pending(self, run_id: str, project_id: str | None = None) -> dict[str, Any] | None:
        self._recover_pending()
        with self._db() as conn:
            if project_id:
                row = conn.execute(
                    "SELECT * FROM pending_runs WHERE id=? AND project_id=?", (run_id, project_id)
                ).fetchone()
            else:
                row = conn.execute("SELECT * FROM pending_runs WHERE id=?", (run_id,)).fetchone()
        return self._pending(row) if row else None

    def claim_pending(self, run_id: str, project_id: str) -> dict[str, Any]:
        """Atomically bind the confirmation to the saved settings generation.

        The settings row, ciphertext reference and pending state are read under
        one ``BEGIN IMMEDIATE`` transaction.  If the operator changed any setting
        or replaced/deleted the Key after the preview, confirmation is refused
        before a network request is made.
        """
        self._recover_pending()
        now = _now()
        with self._db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM pending_runs WHERE id=? AND project_id=?", (run_id, project_id)
            ).fetchone()
            if not row:
                raise ValueError("发送确认不存在")
            if row["status"] != "pending":
                if row["status"] == "expired" and row["error"]:
                    raise ValueError(f"这次发送已失效：{row['error']}")
                raise ValueError(f"这次发送已是 {row['status']} 状态，不能重复确认")
            if row["expires_at"] <= now:
                conn.execute("UPDATE pending_runs SET status='expired', finished_at=? WHERE id=?", (now, run_id))
                raise ValueError("发送确认已过期，请重新发起")
            stored = self._pending(row)
            trust_error = preview_trust_error(stored)
            if trust_error:
                conn.execute(
                    "UPDATE pending_runs SET status='expired', error=?, finished_at=?"
                    " WHERE id=? AND status='pending'",
                    (trust_error, now, run_id),
                )
                conn.commit()
                raise ValueError(trust_error)
            settings_rows = conn.execute("SELECT key,value FROM settings").fetchall()
            settings: dict[str, Any] = {}
            for setting in settings_rows:
                try:
                    settings[setting["key"]] = json.loads(setting["value"])
                except json.JSONDecodeError:
                    settings[setting["key"]] = setting["value"]
            generation = int(settings.get("config_generation", 1))
            encrypted = settings.get("api_key_enc")
            request = json.loads(row["request_json"])
            def refuse(message: str) -> None:
                conn.execute(
                    "UPDATE pending_runs SET status='failed', error=?, finished_at=?"
                    " WHERE id=? AND status='pending'",
                    (message, now, run_id),
                )
                conn.commit()
                raise ValueError(message)

            if not encrypted:
                refuse("API Key 已删除，未发送；请重新预览，或回退本地能力")
            if request.get("key_fingerprint") != settings.get("key_fingerprint"):
                refuse("API Key 已变更，未发送；请重新预览，或回退本地能力")
            if int(request.get("config_generation", -1)) != generation:
                refuse("模型配置已更新，未发送；请重新预览，或回退本地能力")
            expected_project_digest = str(row["project_digest"] or "")
            if not expected_project_digest:
                refuse("项目摘要缺失，未发送；请重新预览，系统已保留当前项目")
            project_row = conn.execute(
                "SELECT * FROM projects WHERE id=?", (project_id,)
            ).fetchone()
            if not project_row:
                refuse("项目已不存在，未发送")
            if plan_digest(self._project(project_row)) != expected_project_digest:
                refuse(
                    "项目已更新，旧预览未发送；请重新预览，系统已保留当前项目"
                )
            if str(row["capability"] or "") == "plan":
                # Plan generation is bound to the project snapshot and prompt
                # only; there is no plan row to compare yet.
                pass
            else:
                plan_row = conn.execute(
                    "SELECT version,data FROM plans WHERE id=?", (row["plan_id"],)
                ).fetchone()
                if not plan_row:
                    refuse("计划已不存在，未发送；请重新生成计划")
                expected_version = int(row["plan_version"] or request.get("plan_version", 0))
                expected_digest = str(row["plan_digest"] or request.get("plan_digest", ""))
                current_digest = plan_digest(json.loads(plan_row["data"]))
                if int(plan_row["version"]) != expected_version or current_digest != expected_digest:
                    refuse(
                        "计划已更新，旧预览未发送；请重新预览，系统已保留当前计划"
                    )
            daily_limit = int(settings.get("daily_run_limit", 20))
            if self._attempts_today(conn) >= daily_limit:
                raise ValueError(f"今日 BYOK 调用预算已用完（上限 {daily_limit} 次）")
            token = uuid.uuid4().hex
            # The attempt row is inserted before the network call and in the
            # same transaction as the claim.  If the process dies after this
            # point, the budget still treats the authorization as consumed.
            conn.execute(
                "INSERT INTO remote_attempts"
                " (id,pending_id,project_id,provider,attempted_at) VALUES (?,?,?,?,?)",
                (uuid.uuid4().hex, run_id, project_id, str(row["provider"] or "byok"), now),
            )
            conn.execute(
                "UPDATE pending_runs SET status='running', claim_token=?, started_at=?, remote_calls=remote_calls+1"
                " WHERE id=? AND status='pending'",
                (token, now, run_id),
            )
        claimed = self.get_pending(run_id, project_id)
        if not claimed or claimed["status"] != "running":
            raise ValueError("发送确认未能领取，请刷新后重试")
        claimed["claim_token"] = token
        claimed["api_key_enc"] = str(encrypted)
        return claimed

    def advance_observe_pending(
        self,
        run_id: str,
        project_id: str,
        claim_token: str,
        *,
        plan_snapshot: dict[str, Any],
        trace: list[dict[str, Any]],
        step: int,
        messages: list[dict[str, str]],
        preview: str,
        request_json: dict[str, Any],
    ) -> bool:
        """Persist the actual next-step preview and return to ``pending``.

        The completed step's claim token is consumed.  The next request cannot
        be sent until the user confirms this new preview, which contains the
        actual registered-tool observation from the previous step.
        """
        with self._db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT request_json FROM pending_runs"
                " WHERE id=? AND project_id=? AND status='running' AND claim_token=?",
                (run_id, project_id, claim_token),
            ).fetchone()
            if not row:
                return False
            merged = json.loads(row["request_json"])
            merged.update(request_json)
            merged["observe_step"] = int(step)
            merged["content_digest"] = messages_digest(messages)
            if not merged.get("project_digest") or not merged.get("plan_digest"):
                return False
            if int(merged.get("max_model_steps", 0) or 0) < int(step):
                return False
            cursor = conn.execute(
                "UPDATE pending_runs SET status='pending', messages=?, preview=?, request_json=?,"
                " plan_snapshot=?, observe_step=?, preview_schema=?, trace_json=?, claim_token='',"
                " started_at=NULL, finished_at=NULL, expires_at=?"
                " WHERE id=? AND project_id=? AND status='running' AND claim_token=?",
                (
                    json.dumps(messages, ensure_ascii=False),
                    preview,
                    json.dumps(merged, ensure_ascii=False),
                    json.dumps(plan_snapshot, ensure_ascii=False),
                    int(step),
                    PREVIEW_SCHEMA,
                    json.dumps(trace, ensure_ascii=False),
                    _later(10),
                    run_id,
                    project_id,
                    claim_token,
                ),
            )
            return cursor.rowcount == 1

    def finalize_pending(
        self,
        run_id: str,
        project_id: str,
        plan_id: str,
        capability: str,
        payload: dict[str, Any],
        output: dict[str, Any],
        *,
        claim_token: str = "",
        provider: str = "byok",
        model: str = "",
        latency_ms: int = 0,
        input_tokens: int = 0,
        output_tokens: int = 0,
        plan_update: dict[str, Any] | None = None,
        trace: list[dict[str, Any]] | None = None,
        allowed_statuses: tuple[str, ...] = ("running",),
    ) -> bool:
        """Write the result and terminal state in one transaction.

        A late result after timeout recovery (or after a fallback completed the
        pending row) no longer matches ``running``/``claim_token``, so it cannot
        flip the row back to completed or add a second ai_run.
        """
        now = _now()
        with self._db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM pending_runs WHERE id=? AND project_id=?", (run_id, project_id)
            ).fetchone()
            if not row or row["status"] not in allowed_statuses:
                return False
            if claim_token and str(row["claim_token"]) != claim_token:
                return False
            plan_row = conn.execute(
                "SELECT version,data FROM plans WHERE id=?", (plan_id,)
            ).fetchone()
            expected_version = int(row["plan_version"] or 0)
            expected_digest = str(row["plan_digest"] or "")
            if not plan_row:
                conn.execute(
                    "UPDATE pending_runs SET status='failed', error=?, finished_at=?"
                    " WHERE id=? AND status IN ({})".format(
                        ",".join("?" for _ in allowed_statuses)
                    ),
                    ("计划已不存在，结果未写入；当前计划已保留", now, run_id, *allowed_statuses),
                )
                return False
            current_version = int(plan_row["version"])
            current_digest = plan_digest(json.loads(plan_row["data"]))
            if current_version != expected_version or current_digest != expected_digest:
                conn.execute(
                    "UPDATE pending_runs SET status='failed', error=?, finished_at=?"
                    " WHERE id=? AND status IN ({})".format(
                        ",".join("?" for _ in allowed_statuses)
                    ),
                    (
                        (
                            f"计划已更新（当前 v{current_version}，预览 v{expected_version}），"
                            "旧结果未写入；当前计划已保留，请重新运行"
                        ),
                        now,
                        run_id,
                        *allowed_statuses,
                    ),
                )
                return False
            if plan_update is not None:
                cursor = conn.execute(
                    "UPDATE plans SET score=?,decision=?,summary=?,data=?,version=version+1,updated_at=?"
                    " WHERE id=? AND version=?",
                    (
                        int(plan_update.get("score", 0)),
                        plan_update.get("decision", "canary"),
                        plan_update.get("summary", ""),
                        json.dumps(plan_update, ensure_ascii=False),
                        now,
                        plan_id,
                        expected_version,
                    ),
                )
                if cursor.rowcount != 1:
                    conn.execute(
                        "UPDATE pending_runs SET status='failed', error=?, finished_at=?"
                        " WHERE id=? AND status IN ({})".format(
                            ",".join("?" for _ in allowed_statuses)
                        ),
                        ("计划在提交时发生变化，结果未写入；当前计划已保留", now, run_id, *allowed_statuses),
                    )
                    return False
            rid = _id()
            conn.execute(
                "INSERT INTO ai_runs (id,project_id,plan_id,capability,input,output,provider,model,latency_ms,input_tokens,output_tokens,created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    rid,
                    project_id,
                    plan_id,
                    capability,
                    json.dumps(payload, ensure_ascii=False),
                    json.dumps(output, ensure_ascii=False),
                    provider,
                    model,
                    max(0, int(latency_ms)),
                    max(0, int(input_tokens)),
                    max(0, int(output_tokens)),
                    now,
                ),
            )
            conn.execute("UPDATE projects SET updated_at=? WHERE id=?", (now, project_id))
            placeholders = ",".join("?" for _ in allowed_statuses)
            params: list[Any] = [now, json.dumps(trace or [], ensure_ascii=False), run_id, *allowed_statuses]
            if claim_token:
                cursor = conn.execute(
                    f"UPDATE pending_runs SET status='completed', error='', finished_at=?, trace_json=?"
                    f" WHERE id=? AND status IN ({placeholders}) AND claim_token=?",
                    (*params, claim_token),
                )
            else:
                cursor = conn.execute(
                    f"UPDATE pending_runs SET status='completed', error='', finished_at=?, trace_json=?"
                    f" WHERE id=? AND status IN ({placeholders})",
                    tuple(params),
                )
            if cursor.rowcount != 1:
                raise RuntimeError("发送状态在写入结果时发生变化")
        return True

    def commit_plan_pending(
        self,
        run_id: str,
        project_id: str,
        claim_token: str,
        plan: dict[str, Any],
        output: dict[str, Any],
        *,
        provider: str,
        model: str,
        latency_ms: int,
        input_tokens: int,
        output_tokens: int,
    ) -> dict[str, Any]:
        """Validate-bound plan commit: project check, plan insert and audit in one transaction."""
        now = _now()
        with self._db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM pending_runs WHERE id=? AND project_id=?", (run_id, project_id)
            ).fetchone()
            if not row or row["status"] != "running" or str(row["claim_token"]) != claim_token:
                return {"ok": False, "error": "发送状态已变化，计划未写入；当前计划已保留", "plan_version": 0}
            project_row = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
            if not project_row:
                return {"ok": False, "error": "项目已不存在，计划未写入", "plan_version": 0}
            if plan_digest(self._project(project_row)) != str(row["project_digest"] or ""):
                conn.execute(
                    "UPDATE pending_runs SET status='failed', error=?, finished_at=?"
                    " WHERE id=? AND status='running' AND claim_token=?",
                    ("项目已更新，模型计划未写入；当前计划已保留，请重新生成", now, run_id, claim_token),
                )
                return {"ok": False, "error": "项目已更新，模型计划未写入；当前计划已保留，请重新生成", "plan_version": 0}
            request = json.loads(row["request_json"])
            if messages_digest(json.loads(row["messages"])) != request.get("content_digest"):
                return {"ok": False, "error": "发送内容摘要不一致，计划未写入", "plan_version": 0}
            max_row = conn.execute(
                "SELECT MAX(version) AS v FROM plans WHERE project_id=?", (project_id,)
            ).fetchone()
            next_version = int(max_row["v"] or 0) + 1
            plan_id = _id()
            conn.execute(
                "INSERT INTO plans (id,project_id,score,decision,summary,data,version,created_at,updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    plan_id,
                    project_id,
                    int(plan.get("score", 0)),
                    plan.get("decision", "canary"),
                    plan.get("summary", ""),
                    json.dumps(plan, ensure_ascii=False),
                    next_version,
                    now,
                    now,
                ),
            )
            rid = _id()
            conn.execute(
                "INSERT INTO ai_runs (id,project_id,plan_id,capability,input,output,provider,model,latency_ms,input_tokens,output_tokens,created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    rid,
                    project_id,
                    plan_id,
                    "plan",
                    json.dumps({"project_id": project_id}, ensure_ascii=False),
                    json.dumps(output, ensure_ascii=False),
                    provider,
                    model,
                    max(0, int(latency_ms)),
                    max(0, int(input_tokens)),
                    max(0, int(output_tokens)),
                    now,
                ),
            )
            cursor = conn.execute(
                "UPDATE pending_runs SET status='completed', error='', finished_at=?"
                " WHERE id=? AND status='running' AND claim_token=?",
                (now, run_id, claim_token),
            )
            if cursor.rowcount != 1:
                raise RuntimeError("发送状态在写入计划时发生变化")
            conn.execute("UPDATE projects SET updated_at=? WHERE id=?", (now, project_id))
        return {"ok": True, "error": "", "plan_version": next_version, "plan_id": plan_id}

    def finalize_plan_draft(
        self,
        run_id: str,
        project_id: str,
        output: dict[str, Any],
        *,
        provider: str = "local-draft",
        allowed_statuses: tuple[str, ...] = ("failed", "expired"),
    ) -> bool:
        """Record an explicitly labelled rule draft; never write a plan row."""
        now = _now()
        placeholders = ",".join("?" for _ in allowed_statuses)
        with self._db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT status FROM pending_runs WHERE id=? AND project_id=?", (run_id, project_id)
            ).fetchone()
            if not row or row["status"] not in allowed_statuses:
                return False
            rid = _id()
            conn.execute(
                "INSERT INTO ai_runs (id,project_id,plan_id,capability,input,output,provider,model,latency_ms,input_tokens,output_tokens,created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    rid,
                    project_id,
                    None,
                    "plan",
                    json.dumps({"project_id": project_id, "draft": True}, ensure_ascii=False),
                    json.dumps(output, ensure_ascii=False),
                    provider,
                    "",
                    0,
                    0,
                    0,
                    now,
                ),
            )
            cursor = conn.execute(
                f"UPDATE pending_runs SET status='completed', error='', finished_at=?"
                f" WHERE id=? AND status IN ({placeholders})",
                (now, run_id, *allowed_statuses),
            )
            return cursor.rowcount == 1

    def fail_pending(self, run_id: str, error: str, *, claim_token: str = "") -> bool:
        with self._db() as conn:
            if claim_token:
                cursor = conn.execute(
                    "UPDATE pending_runs SET status='failed', error=?, finished_at=?"
                    " WHERE id=? AND status='running' AND claim_token=?",
                    (str(error)[:1200], _now(), run_id, claim_token),
                )
            else:
                cursor = conn.execute(
                    "UPDATE pending_runs SET status='failed', error=?, finished_at=?"
                    " WHERE id=? AND status IN ('pending','running')",
                    (str(error)[:1200], _now(), run_id),
                )
            return cursor.rowcount == 1

    def cancel_pending(self, run_id: str, project_id: str) -> bool:
        with self._db() as conn:
            cursor = conn.execute(
                "UPDATE pending_runs SET status='cancelled', finished_at=? WHERE id=? AND project_id=? AND status='pending'",
                (_now(), run_id, project_id),
            )
            return cursor.rowcount == 1

    def list_pending(self, project_id: str, limit: int = 6) -> list[dict[str, Any]]:
        self._recover_pending()
        with self._db() as conn:
            rows = conn.execute(
                "SELECT * FROM pending_runs WHERE project_id=? ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (project_id, limit),
            ).fetchall()
        return [self._pending(row) for row in rows]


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
            "version": int(row["version"]),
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
            "provider": row["provider"],
            "model": row["model"],
            "latency_ms": row["latency_ms"],
            "input_tokens": row["input_tokens"],
            "output_tokens": row["output_tokens"],
            "created_at": row["created_at"],
        }

    @staticmethod
    def _pending(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "project_id": row["project_id"],
            "plan_id": row["plan_id"],
            "capability": row["capability"],
            "payload": json.loads(row["payload"]),
            "messages": json.loads(row["messages"]),
            "preview": row["preview"],
            "request": json.loads(row["request_json"]),
            "plan_version": int(row["plan_version"]),
            "plan_digest": row["plan_digest"],
            "plan_snapshot": json.loads(row["plan_snapshot"]),
            "project_snapshot": json.loads(row["project_snapshot"]),
            "project_digest": row["project_digest"],
            "observe_step": int(row["observe_step"]),
            "preview_schema": int(row["preview_schema"]),
            "trace": json.loads(row["trace_json"]),
            "remote_calls": int(row["remote_calls"]),
            "provider": row["provider"],
            "model": row["model"],
            "status": row["status"],
            "error": row["error"],
            "claim_token": row["claim_token"],
            "created_at": row["created_at"],
            "expires_at": row["expires_at"],
            "started_at": row["started_at"],
            "finished_at": row["finished_at"],
        }
