from __future__ import annotations

import threading
from typing import Literal

from ...core import database as database_module
from ..providers.base import StandardizedRequest
from .registry import AIRegistry, RegistrySnapshot, get_ai_registry
from .routing_policy import RouteCandidate, build_route_candidates


def fetch_recent_failures(*, window_minutes: int = 15) -> dict[tuple[str, str], int]:
    """Query recent rolling failure counts per `(provider_id, model_id)` from `ai.model_failures`."""
    minutes = max(1, int(window_minutes))
    counts: dict[tuple[str, str], int] = {}
    with database_module.database() as conn:
        rows = conn.execute(
            """SELECT provider_id::text AS provider_id,
                      model_id,
                      COUNT(*) AS cnt
               FROM ai.model_failures
               WHERE provider_id IS NOT NULL
                 AND created_at >= NOW() - (%s * INTERVAL '1 minute')
               GROUP BY provider_id, model_id""",
            (minutes,),
        ).fetchall()
    for row in rows:
        pid = str(row.get("provider_id") or "")
        mid = str(row.get("model_id") or "")
        if pid:
            counts[(pid, mid)] = int(row.get("cnt") or 0)
    return counts


class AIRouter:
    """Health-aware, capability-aware, privacy-first AI candidate planner."""

    def __init__(
        self,
        *,
        registry: AIRegistry | None = None,
        snapshot: RegistrySnapshot | None = None,
        failure_window_minutes: int = 15,
    ) -> None:
        self._registry = registry or get_ai_registry()
        self._snapshot = snapshot
        self._failure_window_minutes = max(1, int(failure_window_minutes))

    def plan_candidates(
        self,
        request: StandardizedRequest,
        *,
        category_lock: Literal["any", "local_only", "cloud_only"] = "any",
        recent_failures: dict[tuple[str, str], int] | None = None,
        snapshot: RegistrySnapshot | None = None,
        allow_paid_fallback: bool | None = None,
    ) -> list[RouteCandidate]:
        """Return ordered `RouteCandidate` objects eligible to execute `request`."""
        active_snapshot = snapshot or self._snapshot or self._registry.get_snapshot()
        failures_map = (
            recent_failures
            if recent_failures is not None
            else fetch_recent_failures(window_minutes=self._failure_window_minutes)
        )
        return build_route_candidates(
            active_snapshot,
            request,
            category_lock=category_lock,
            recent_failures=failures_map,
            allow_paid_fallback=allow_paid_fallback,
        )


_ROUTER_LOCK = threading.Lock()
_ROUTER_INSTANCE: AIRouter | None = None


def get_ai_router() -> AIRouter:
    """Return the process-wide `AIRouter` singleton."""
    global _ROUTER_INSTANCE
    with _ROUTER_LOCK:
        if _ROUTER_INSTANCE is None:
            _ROUTER_INSTANCE = AIRouter()
        return _ROUTER_INSTANCE
