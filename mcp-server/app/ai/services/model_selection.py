from __future__ import annotations

import threading
from typing import Callable, Literal

import httpx

from ..core.registry import AIRegistry, ProviderRecord, get_ai_registry
from ..core.router import AIRouter
from ..core.routing_policy import RouteCandidate
from ..providers.base import StandardizedRequest, StandardizedResponse
from .fallback_manager import FallbackManager


class AIExecutionService:
    """High-level AI execution facade combining registry, router, fallback, and telemetry."""

    def __init__(
        self,
        *,
        registry: AIRegistry | None = None,
        router: AIRouter | None = None,
        fallback_manager: FallbackManager | None = None,
    ) -> None:
        self._registry = registry or get_ai_registry()
        self._router = router or AIRouter(registry=self._registry)
        self._fallback_manager = fallback_manager or FallbackManager()

    def execute(
        self,
        request: StandardizedRequest,
        *,
        category_lock: Literal["any", "local_only", "cloud_only"] = "any",
        document_id: str | None = None,
        user_id: str | None = None,
        expected_ids: set[int] | None = None,
        request_id: str | None = None,
        transport_factory: Callable[[ProviderRecord], httpx.BaseTransport | None] | None = None,
        candidates: list[RouteCandidate] | None = None,
        prior_fallback: bool = False,
    ) -> StandardizedResponse:
        """Route `request` to eligible providers/models and execute with fallback & guardrails."""
        snapshot = self._registry.get_snapshot()
        planned = (
            candidates
            if candidates is not None
            else self._router.plan_candidates(
                request,
                category_lock=category_lock,
                snapshot=snapshot,
            )
        )
        return self._fallback_manager.execute_candidates(
            planned,
            request,
            snapshot,
            category_lock=category_lock,
            document_id=document_id,
            user_id=user_id,
            expected_ids=expected_ids,
            request_id=request_id,
            transport_factory=transport_factory,
            prior_fallback=prior_fallback,
        )


_EXECUTION_SERVICE_LOCK = threading.Lock()
_EXECUTION_SERVICE_INSTANCE: AIExecutionService | None = None


def get_ai_execution_service() -> AIExecutionService:
    """Return the process-wide `AIExecutionService` singleton."""
    global _EXECUTION_SERVICE_INSTANCE
    with _EXECUTION_SERVICE_LOCK:
        if _EXECUTION_SERVICE_INSTANCE is None:
            _EXECUTION_SERVICE_INSTANCE = AIExecutionService()
        return _EXECUTION_SERVICE_INSTANCE
