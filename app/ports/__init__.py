"""Ports used by Upgrade Path's application and interface layers.

These protocols contain only methods that the running product actually calls.
The SQLite and OpenAI-compatible implementations live under ``app.adapters``.
"""
from __future__ import annotations

from typing import Any, Protocol


class ModelClient(Protocol):
    def complete(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        messages: list[dict[str, str]],
        max_tokens: int,
        timeout: float,
    ) -> Any:
        """Perform one bounded chat-completions request."""


class StorePort(Protocol):
    def create_project(self, project: dict[str, Any]) -> dict[str, Any]: ...

    def list_projects(self) -> list[dict[str, Any]]: ...

    def save_settings(self, settings: dict[str, Any]) -> dict[str, Any]: ...

    def stats(self) -> dict[str, Any]: ...

    def get_settings(self) -> dict[str, Any]: ...

    def get_api_key(self) -> str: ...

    def decrypt_key(self, encrypted: str) -> str: ...

    def get_project(self, pid: str) -> dict[str, Any] | None: ...

    def latest_plan(self, project_id: str) -> dict[str, Any] | None: ...

    def save_plan(self, project_id: str, plan: dict[str, Any]) -> dict[str, Any]: ...

    def update_plan(
        self,
        plan_id: str,
        plan: dict[str, Any],
        *,
        expected_version: int | None = None,
        expected_digest: str | None = None,
    ) -> dict[str, Any]: ...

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
    ) -> dict[str, Any]: ...

    def get_pending(self, run_id: str, project_id: str | None = None) -> dict[str, Any] | None: ...

    def claim_pending(self, run_id: str, project_id: str) -> dict[str, Any]: ...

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
    ) -> bool: ...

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
    ) -> bool: ...

    def fail_pending(self, run_id: str, error: str, *, claim_token: str = "") -> bool: ...

    def cancel_pending(self, run_id: str, project_id: str) -> bool: ...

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
    ) -> dict[str, Any]: ...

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
    ) -> dict[str, Any]: ...

    def finalize_plan_draft(
        self,
        run_id: str,
        project_id: str,
        output: dict[str, Any],
        *,
        provider: str = "local-draft",
        allowed_statuses: tuple[str, ...] = ("failed", "expired"),
    ) -> bool: ...

    def get_ai_run(self, rid: str) -> dict[str, Any] | None: ...

    def list_ai_runs(self, project_id: str | None = None, limit: int = 20) -> list[dict[str, Any]]: ...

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
    ) -> dict[str, Any]: ...


__all__ = ["ModelClient", "StorePort"]
