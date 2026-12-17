from __future__ import annotations

from datetime import datetime, timezone
import re
import uuid
from typing import Any

from ...core import database as database_module
from ..core.registry import ModelRecord, ProviderRecord
from ..providers.base import FailureKind


_VALID_FAILURE_KINDS: frozenset[str] = frozenset(
    {
        "unavailable",
        "timeout",
        "rate_limit",
        "invalid_response",
        "context_exceeded",
        "unsupported_vision",
        "privacy_rejected",
        "budget_exceeded",
        "auth_error",
        "unknown",
    }
)

_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(?:sk-or-v1-|sk-proj-|sk-|gsk_|AIza)[A-Za-z0-9_-]{6,}\b"),
    re.compile(r"(Bearer\s+)[A-Za-z0-9._-]{6,}", re.IGNORECASE),
    re.compile(r"((?:api[_-]?key|token|secret|password)\s*[:=]\s*)([^\s,;'\"]+)", re.IGNORECASE),
)


def _sanitize_summary(text: str | None, *, max_len: int = 240) -> str:
    cleaned = " ".join(str(text or "").split())
    if not cleaned:
        return ""
    for idx, pattern in enumerate(_SECRET_PATTERNS):
        if idx == 0:
            cleaned = pattern.sub("[REDACTED_KEY]", cleaned)
        else:
            cleaned = pattern.sub(r"\1[REDACTED_KEY]", cleaned)
    return cleaned[:max_len]


def _uuid_or_none(value: str | None) -> str | None:
    if value and database_module.is_valid_uuid(value):
        return str(uuid.UUID(str(value).strip()))
    return None


def _valid_request_uuid(request_id: str | None) -> str:
    parsed = _uuid_or_none(request_id)
    return parsed if parsed is not None else str(uuid.uuid4())


def _to_float_or_none(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _compute_estimated_cost(
    model: ModelRecord | None,
    input_tokens: int,
    output_tokens: int,
    reported_cost_usd: float | None,
    is_free: bool,
) -> float:
    if is_free and (reported_cost_usd is None or reported_cost_usd <= 0.0):
        return 0.0
    if model is not None:
        pricing = model.pricing or {}
        p_rate = _to_float_or_none(pricing.get("prompt_per_1m"))
        c_rate = _to_float_or_none(pricing.get("completion_per_1m"))
        if p_rate is not None or c_rate is not None:
            return round(
                (max(0, input_tokens) / 1_000_000.0) * (p_rate or 0.0)
                + (max(0, output_tokens) / 1_000_000.0) * (c_rate or 0.0),
                6,
            )
    if reported_cost_usd is not None and reported_cost_usd > 0.0:
        return round(float(reported_cost_usd), 6)
    return 0.0


def record_failure(
    provider_id: str | None,
    model_id: str,
    task_type: str,
    failure_kind: FailureKind | str,
    error_summary: str,
    *,
    actor: str = "system",
) -> None:
    """Persist a rolling failure telemetry record into `ai.model_failures` without secrets."""
    kind = str(failure_kind) if str(failure_kind) in _VALID_FAILURE_KINDS else "unknown"
    safe_summary = _sanitize_summary(error_summary)
    pid = _uuid_or_none(provider_id)

    with database_module.database() as conn:
        conn.execute(
            """INSERT INTO ai.model_failures (
                   provider_id, model_id, task_type, failure_kind, error_summary,
                   created_by, updated_by
               )
               VALUES (%s::uuid, %s, %s, %s, %s, %s, %s)""",
            (
                pid,
                str(model_id or "")[:255],
                str(task_type or "")[:64],
                kind,
                safe_summary,
                actor,
                actor,
            ),
        )


def record_usage(
    *,
    request_id: str | None,
    task_type: str,
    category_requested: str = "auto",
    provider: ProviderRecord | None = None,
    provider_id: str | None = None,
    provider_type: str = "",
    model: ModelRecord | None = None,
    requested_model: str = "",
    resolved_model: str = "",
    resolved_upstream_provider: str = "",
    is_free: bool = True,
    fallback_used: bool = False,
    attempts: int = 1,
    input_tokens: int = 0,
    output_tokens: int = 0,
    latency_ms: int = 0,
    success: bool = True,
    error_code: str | None = None,
    error_message: str | None = None,
    privacy_verified: bool = False,
    pii_redacted_count: int = 0,
    document_id: str | None = None,
    user_id: str | None = None,
    reported_cost_usd: float | None = None,
    estimated_cost_usd: float | None = None,
    actor: str = "system",
) -> int | None:
    """Persist inference telemetry into `ai.usage_logs` and (when paid/non-zero) `ai.cost_logs`."""
    resolved_pid = _uuid_or_none(provider.id if provider is not None else provider_id)
    resolved_ptype = provider.provider_type if provider is not None else (provider_type or "unknown")
    req_uuid = _valid_request_uuid(request_id)
    doc_uuid = _uuid_or_none(document_id)
    user_uuid = _uuid_or_none(user_id)
    safe_err_msg = _sanitize_summary(error_message) if error_message else None

    est_cost = (
        round(float(estimated_cost_usd), 6)
        if estimated_cost_usd is not None
        else _compute_estimated_cost(
            model,
            input_tokens,
            output_tokens,
            reported_cost_usd,
            is_free,
        )
    )

    with database_module.database() as conn:
        row = conn.execute(
            """INSERT INTO ai.usage_logs (
                   request_id, task_type, category_requested,
                   provider_id, provider_type, requested_model,
                   resolved_model, resolved_upstream_provider,
                   is_free, fallback_used, attempts,
                   input_tokens, output_tokens, latency_ms,
                   success, error_code, error_message,
                   privacy_verified, pii_redacted_count,
                   document_id, user_id,
                   created_by, updated_by
               )
               VALUES (
                   %s::uuid, %s, %s,
                   %s::uuid, %s, %s,
                   %s, %s,
                   %s, %s, %s,
                   %s, %s, %s,
                   %s, %s, %s,
                   %s, %s,
                   %s::uuid, %s::uuid,
                   %s, %s
               )
               RETURNING id""",
            (
                req_uuid,
                str(task_type),
                str(category_requested or "auto"),
                resolved_pid,
                str(resolved_ptype),
                str(requested_model or "")[:255],
                str(resolved_model or requested_model or "")[:255],
                str(resolved_upstream_provider or "")[:255],
                bool(is_free),
                bool(fallback_used),
                max(1, int(attempts)),
                max(0, int(input_tokens)),
                max(0, int(output_tokens)),
                max(0, int(latency_ms)),
                bool(success),
                str(error_code)[:64] if error_code else None,
                safe_err_msg,
                bool(privacy_verified),
                max(0, int(pii_redacted_count)),
                doc_uuid,
                user_uuid,
                actor,
                actor,
            ),
        ).fetchone()
        usage_log_id = int(row["id"]) if row is not None and row.get("id") is not None else None

        should_log_cost = success and (
            not is_free
            or est_cost > 0.0
            or (reported_cost_usd is not None and reported_cost_usd > 0.0)
        )
        if should_log_cost:
            billing_period = datetime.now(timezone.utc).strftime("%Y-%m")
            conn.execute(
                """INSERT INTO ai.cost_logs (
                       usage_log_id, provider_id, model_id,
                       estimated_cost_usd, reported_cost_usd, billing_period,
                       created_by, updated_by
                   )
                   VALUES (%s, %s::uuid, %s, %s, %s, %s, %s, %s)""",
                (
                    usage_log_id,
                    resolved_pid,
                    str(resolved_model or requested_model or "")[:255],
                    est_cost,
                    round(float(reported_cost_usd), 6) if reported_cost_usd is not None else None,
                    billing_period,
                    actor,
                    actor,
                ),
            )

    return usage_log_id
