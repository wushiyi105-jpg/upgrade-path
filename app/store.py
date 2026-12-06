"""Backward-compatible import for the SQLite adapter.

The implementation lives in ``app.adapters.sqlite_store`` so the product has an
explicit ports/adapters boundary.  Existing imports of ``app.store.Store`` and
``app.store.plan_digest`` remain valid.
"""
from __future__ import annotations

from .adapters.sqlite_store import PlanConflictError, Store, plan_digest

__all__ = ["PlanConflictError", "Store", "plan_digest"]
