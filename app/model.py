"""Backward-compatible import for the OpenAI-compatible adapter.

The actual implementation lives in ``app.adapters.openai_http``.  Existing
callers and tests may keep importing ``app.model`` while new code depends on
the ``ModelClient`` port in ``app.ports``.
"""
from __future__ import annotations

from .adapters.openai_http import (
    MAX_RESPONSE_BYTES,
    ModelError,
    ModelResult,
    OpenAICompatibleClient,
    complete,
    endpoint,
)

__all__ = [
    "MAX_RESPONSE_BYTES",
    "ModelError",
    "ModelResult",
    "OpenAICompatibleClient",
    "complete",
    "endpoint",
]
