from __future__ import annotations

from dataclasses import replace
import time
import uuid
from typing import Any, Callable, Literal, cast

import httpx

from ...core import database as database_module
from ..core.capability_manager import CapabilityManager
from ..core.registry import ProviderRecord, RegistrySnapshot
from ..core.routing_policy import RouteCandidate
from ..guardrails.cost_guard import CostGuard
from ..guardrails.input_guard import InputGuard
from ..guardrails.model_guard import ModelGuard
from ..guardrails.output_guard import OutputGuard
from ..guardrails.privacy_guard import PrivacyGuard
from ..providers.base import ProviderError, StandardizedRequest, StandardizedResponse
from ..providers.factory import build_provider
from .usage_tracker import record_failure, record_usage


_NON_RETRYABLE_FAILURE_KINDS: frozenset[str] = frozenset(
    {
        "privacy_rejected",
        "budget_exceeded",
        "auth_error",
        "context_exceeded",
        "unsupported_vision",
    }
)


def _resolve_pii_mode(
    snapshot: RegistrySnapshot,
    task_type: str,
) -> Literal["none", "redact_sensitive", "block_external"]:
    if not snapshot.settings.enable_pii_protection:
        return "none"
    profile = snapshot.routing_profiles.get(task_type)
    if profile is not None and profile.is_active:
        mode = (profile.pii_mode or "redact_sensitive").strip()
        if mode in {"none", "redact_sensitive", "block_external"}:
            return cast(Literal["none", "redact_sensitive", "block_external"], mode)
    return "redact_sensitive"


def _resolve_output_validation(snapshot: RegistrySnapshot, task_type: str) -> bool:
    profile = snapshot.routing_profiles.get(task_type)
    if profile is not None and profile.is_active:
        return bool(profile.require_output_validation)
    return task_type in {"table_extraction", "document"}


class FallbackManager:
    """Executes ordered route candidates with per-attempt guardrails, retries, and telemetry."""

    def execute_candidates(
        self,
        candidates: list[RouteCandidate],
        request: StandardizedRequest,
        snapshot: RegistrySnapshot,
        *,
        category_lock: Literal["any", "local_only", "cloud_only"] = "any",
        document_id: str | None = None,
        user_id: str | None = None,
        expected_ids: set[int] | None = None,
        request_id: str | None = None,
        actor: str = "system",
        transport_factory: Callable[[ProviderRecord], httpx.BaseTransport | None] | None = None,
        sleep_fn: Callable[[float], None] | None = None,
        prior_fallback: bool = False,
    ) -> StandardizedResponse:
        """Execute `candidates` until one passes all guardrails & inference, or raise `ProviderError`."""
        InputGuard.validate(request, snapshot)

        req_uuid = (
            str(uuid.UUID(str(request_id).strip()))
            if request_id and database_module.is_valid_uuid(request_id)
            else str(uuid.uuid4())
        )
        category_requested = "auto" if category_lock == "any" else category_lock
        if not candidates:
            err = ProviderError(
                "No eligible AI providers or models available for this request.",
                failure_kind="unavailable",
            )
            record_usage(
                request_id=req_uuid,
                task_type=request.task_type,
                category_requested=category_requested,
                provider=None,
                provider_type="none",
                requested_model=request.model_override or "",
                resolved_model="",
                is_free=True,
                fallback_used=False,
                attempts=1,
                success=False,
                error_code=err.failure_kind,
                error_message=str(err),
                privacy_verified=False,
                pii_redacted_count=0,
                document_id=document_id,
                user_id=user_id,
                actor=actor,
            )
            raise err

        pii_mode = _resolve_pii_mode(snapshot, request.task_type)
        validation_task = request.validation_task_type or request.task_type
        require_output_validation = _resolve_output_validation(snapshot, validation_task)
        sleeper = sleep_fn if sleep_fn is not None else time.sleep

        total_attempts = 0
        max_candidate_idx = 0
        last_error: ProviderError | None = None
        last_provider: ProviderRecord | None = None
        last_model_id: str = ""
        last_is_free: bool = True
        last_pii_count: int = 0
        privacy_blocked_paid_auto = False
        budget_halt = False

        for idx, candidate in enumerate(candidates):
            if budget_halt and not candidate.is_free_tier:
                break
            if privacy_blocked_paid_auto and (
                candidate.is_openrouter_auto_paid
                or (candidate.provider.provider_type == "openrouter" and not candidate.is_free_tier)
            ):
                continue

            max_candidate_idx = max(max_candidate_idx, idx)
            last_provider = candidate.provider
            last_model_id = candidate.model_id
            last_is_free = candidate.is_free_tier

            # 1. Per-attempt pre-flight guardrails (ModelGuard -> PrivacyGuard -> CostGuard)
            try:
                hard_caps = CapabilityManager.hard_capabilities(request, candidate.model)
                ModelGuard.assert_eligible(
                    candidate.provider,
                    candidate.model,
                    request.task_type,
                    snapshot,
                    category_lock=category_lock,
                    required_capabilities=hard_caps,
                )
                PrivacyGuard.assert_provider_privacy(
                    candidate.provider,
                    candidate.model,
                    snapshot.settings,
                )
                sanitized_request, pii_redacted_count = PrivacyGuard.sanitize_for_provider(
                    request,
                    candidate.provider,
                    pii_mode,
                )
                last_pii_count = pii_redacted_count
                CostGuard.assert_within_budget(
                    candidate.provider,
                    candidate.model,
                    snapshot,
                    is_free_route=candidate.is_free_tier,
                    request=sanitized_request,
                )
            except ProviderError as guard_err:
                last_error = guard_err
                record_failure(
                    candidate.provider.id,
                    candidate.model_id,
                    request.task_type,
                    guard_err.failure_kind,
                    str(guard_err),
                    actor=actor,
                )
                if guard_err.failure_kind == "privacy_rejected" and candidate.model_id == "openrouter/free":
                    privacy_blocked_paid_auto = True
                if guard_err.failure_kind == "budget_exceeded" and not candidate.is_free_tier:
                    budget_halt = True
                    break
                continue

            merged_extra: dict[str, Any] = {
                **(sanitized_request.extra or {}),
                **(candidate.extra_request or {}),
            }
            resolved_timeout = sanitized_request.timeout_seconds
            if resolved_timeout is None:
                raw_prov_to = (candidate.provider.settings_json or {}).get("timeout_seconds")
                resolved_timeout = (
                    float(raw_prov_to)
                    if raw_prov_to is not None
                    else float(snapshot.settings.default_timeout_seconds)
                )

            effective_request = replace(
                sanitized_request,
                model_override=candidate.model_id,
                extra=merged_extra,
                timeout_seconds=resolved_timeout,
            )

            decrypted_key = candidate.provider.decrypt_api_key()
            transport = (
                transport_factory(candidate.provider)
                if transport_factory is not None
                else None
            )
            adapter = build_provider(
                candidate.provider,
                decrypted_key=decrypted_key,
                transport=transport,
            )

            # 2. Inference + OutputGuard with retry/backoff for transient errors
            for retry_idx in range(max(0, candidate.max_retries) + 1):
                total_attempts += 1
                try:
                    response = adapter.infer(effective_request)
                    is_valid, reason = OutputGuard.validate(
                        response,
                        validation_task,
                        expected_ids=expected_ids,
                        require_validation=require_output_validation,
                        expect_json=(effective_request.response_format is not None),
                    )
                    if not is_valid:
                        raise ProviderError(
                            f"OutputGuard rejected response: {reason}",
                            failure_kind="invalid_response",
                            provider_type=candidate.provider.provider_type,
                        )

                    if response.usage.reported_cost_usd is not None:
                        resolved_is_free = response.usage.reported_cost_usd == 0.0
                    elif candidate.is_free_tier:
                        resolved_is_free = True
                    else:
                        resolved_is_free = bool(response.is_free)
                    response.is_free = resolved_is_free

                    record_usage(
                        request_id=req_uuid,
                        task_type=request.task_type,
                        category_requested=category_requested,
                        provider=candidate.provider,
                        model=candidate.model,
                        requested_model=candidate.model_id,
                        resolved_model=response.resolved_model or candidate.model_id,
                        resolved_upstream_provider=response.resolved_upstream_provider,
                        is_free=resolved_is_free,
                        fallback_used=(prior_fallback or idx > 0),
                        attempts=total_attempts,
                        input_tokens=response.usage.input_tokens,
                        output_tokens=response.usage.output_tokens,
                        latency_ms=response.latency_ms,
                        success=True,
                        privacy_verified=True,
                        pii_redacted_count=pii_redacted_count,
                        document_id=document_id,
                        user_id=user_id,
                        reported_cost_usd=response.usage.reported_cost_usd,
                        actor=actor,
                    )
                    return response

                except ProviderError as call_err:
                    last_error = call_err
                    record_failure(
                        candidate.provider.id,
                        candidate.model_id,
                        request.task_type,
                        call_err.failure_kind,
                        str(call_err),
                        actor=actor,
                    )
                    if call_err.failure_kind == "privacy_rejected" and candidate.model_id == "openrouter/free":
                        privacy_blocked_paid_auto = True
                    if call_err.failure_kind == "budget_exceeded" and not candidate.is_free_tier:
                        budget_halt = True

                    if call_err.failure_kind in _NON_RETRYABLE_FAILURE_KINDS:
                        break

                    if retry_idx < candidate.max_retries:
                        if call_err.retry_after_seconds is not None and call_err.retry_after_seconds > 0:
                            delay = min(float(call_err.retry_after_seconds), 30.0)
                        else:
                            delay = min(16.0, 0.5 * (2**retry_idx))
                        sleeper(delay)
                        continue
                    break

            if budget_halt:
                break
            if privacy_blocked_paid_auto:
                remaining = candidates[idx + 1 :]
                if all(
                    c.is_openrouter_auto_paid or (c.provider.provider_type == "openrouter" and not c.is_free_tier)
                    for c in remaining
                ):
                    break

        final_error = last_error or ProviderError(
            "All eligible AI candidates failed.",
            failure_kind="unavailable",
        )
        record_usage(
            request_id=req_uuid,
            task_type=request.task_type,
            category_requested=category_requested,
            provider=last_provider,
            provider_type=last_provider.provider_type if last_provider is not None else "unknown",
            requested_model=last_model_id or (request.model_override or ""),
            resolved_model="",
            is_free=last_is_free,
            fallback_used=(prior_fallback or max_candidate_idx > 0),
            attempts=max(1, total_attempts),
            success=False,
            error_code=final_error.failure_kind,
            error_message=str(final_error),
            privacy_verified=False,
            pii_redacted_count=last_pii_count,
            document_id=document_id,
            user_id=user_id,
            actor=actor,
        )
        raise final_error
