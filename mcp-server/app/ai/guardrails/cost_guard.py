from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from ...core import database as database_module
from ..core.registry import ModelRecord, ProviderRecord, RegistrySnapshot
from ..providers.base import ProviderError, StandardizedRequest


def _to_float(value: Any) -> float:
    if value is None:
        return 0.0
    if isinstance(value, Decimal):
        return float(value)
    return float(value)


def _to_optional_float(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return float(value)
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _max_per_request_cap(provider: ProviderRecord, snapshot: RegistrySnapshot) -> float | None:
    raw_prov = provider.settings_json.get("max_paid_cost_per_request_usd")
    if raw_prov is None:
        raw_prov = provider.settings_json.get("max_paid_cost_per_request")
    cap = _to_optional_float(raw_prov)
    for guardrail in snapshot.guardrails.values():
        if not guardrail.is_enabled or guardrail.scope != "ai":
            continue
        raw = guardrail.config.get("max_paid_cost_per_request_usd")
        if raw is None:
            raw = guardrail.config.get("max_paid_cost_per_request")
        parsed = _to_optional_float(raw)
        if parsed is not None:
            cap = parsed if cap is None else min(cap, parsed)
    return cap


def _estimate_request_cost(
    model: ModelRecord | None,
    request: StandardizedRequest | None,
) -> float | None:
    if model is None:
        return None
    pricing = model.pricing or {}
    explicit_est = _to_optional_float(pricing.get("estimated_request_cost_usd"))
    if explicit_est is not None:
        return explicit_est

    prompt_per_1m = _to_optional_float(pricing.get("prompt_per_1m"))
    completion_per_1m = _to_optional_float(pricing.get("completion_per_1m"))
    if prompt_per_1m is None and completion_per_1m is None:
        return None

    p_rate = prompt_per_1m or 0.0
    c_rate = completion_per_1m or 0.0
    if request is not None:
        text_chars = len(request.prompt or "") + len(request.system_prompt or "")
        img_count = max(len(request.images), len(request.image_arrays or []))
        est_input_tokens = (text_chars // 4) + (img_count * 1500)
        est_output_tokens = int(request.max_tokens)
    else:
        est_input_tokens = 1000
        est_output_tokens = 1000

    return (est_input_tokens / 1_000_000.0) * p_rate + (est_output_tokens / 1_000_000.0) * c_rate


def _is_free_model(model: ModelRecord | None) -> bool:
    if model is None:
        return False
    pricing = getattr(model, "pricing", None) or getattr(model, "pricing_json", None) or {}
    return bool(pricing.get("is_free"))


class CostGuard:
    """Enforces daily, monthly, and per-request USD spending caps for paid routes."""

    @staticmethod
    def assert_within_budget(
        provider: ProviderRecord,
        model: ModelRecord | None,
        snapshot: RegistrySnapshot,
        *,
        is_free_route: bool = False,
        estimated_cost_usd: float | None = None,
        request: StandardizedRequest | None = None,
    ) -> None:
        """Raise ProviderError('budget_exceeded') when a paid route exceeds budget limits."""
        if provider.category == "local" or is_free_route or _is_free_model(model):
            return

        daily_limit = snapshot.settings.daily_budget_usd
        monthly_limit = snapshot.settings.monthly_budget_usd

        if daily_limit is not None or monthly_limit is not None:
            now_utc = datetime.now(timezone.utc)
            day_start = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
            day_end = day_start + timedelta(days=1)
            billing_period = now_utc.strftime("%Y-%m")

            with database_module.database() as conn:
                if daily_limit is not None:
                    row = conn.execute(
                        """SELECT COALESCE(SUM(COALESCE(reported_cost_usd, estimated_cost_usd, 0)), 0) AS total_usd
                           FROM ai.cost_logs
                           WHERE created_at >= %s AND created_at < %s""",
                        (day_start, day_end),
                    ).fetchone()
                    daily_spent = _to_float(row["total_usd"]) if row else 0.0
                    if daily_spent >= daily_limit:
                        raise ProviderError(
                            f"Daily AI budget (${daily_limit:.4f}) exceeded (spent ${daily_spent:.4f}).",
                            failure_kind="budget_exceeded",
                            provider_type=provider.provider_type,
                        )

                if monthly_limit is not None:
                    row = conn.execute(
                        """SELECT COALESCE(SUM(COALESCE(reported_cost_usd, estimated_cost_usd, 0)), 0) AS total_usd
                           FROM ai.cost_logs
                           WHERE billing_period = %s""",
                        (billing_period,),
                    ).fetchone()
                    monthly_spent = _to_float(row["total_usd"]) if row else 0.0
                    if monthly_spent >= monthly_limit:
                        raise ProviderError(
                            f"Monthly AI budget (${monthly_limit:.4f}) exceeded (spent ${monthly_spent:.4f}).",
                            failure_kind="budget_exceeded",
                            provider_type=provider.provider_type,
                        )

        per_req_cap = _max_per_request_cap(provider, snapshot)
        est_cost = (
            estimated_cost_usd
            if estimated_cost_usd is not None
            else _estimate_request_cost(model, request)
        )
        if per_req_cap is not None and est_cost is not None and est_cost > per_req_cap:
            raise ProviderError(
                f"Estimated request cost (${est_cost:.4f}) exceeds per-request cap (${per_req_cap:.4f}).",
                failure_kind="budget_exceeded",
                provider_type=provider.provider_type,
            )
