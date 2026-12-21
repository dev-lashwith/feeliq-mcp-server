from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from ...core import config as core_config
from ..guardrails.model_guard import ModelGuard
from ..guardrails.privacy_guard import PrivacyGuard
from ..providers.base import ProviderError, StandardizedRequest
from .capability_manager import CapabilityManager
from .registry import (
    ModelRecord,
    ProviderRecord,
    RegistrySnapshot,
    RoutingProfileRecord,
)


@dataclass(slots=True)
class RouteCandidate:
    """Single executable provider/model candidate produced by routing policy."""

    provider: ProviderRecord
    model: ModelRecord | None
    model_id: str
    is_free_tier: bool
    is_openrouter_auto_paid: bool
    max_retries: int
    score: float
    extra_request: dict[str, Any] = field(default_factory=dict)


def _is_free_candidate(provider: ProviderRecord, model: ModelRecord | None, model_id: str) -> bool:
    if provider.category == "local":
        return True
    cleaned = (model_id or "").strip()
    if cleaned == "openrouter/free" or cleaned.endswith(":free"):
        return True
    if cleaned == "openrouter/auto":
        return False
    if model is not None:
        pricing = model.pricing or {}
        if pricing.get("is_free") is True:
            return True
        if pricing.get("is_free") is False:
            return False
        prompt_rate = pricing.get("prompt_per_1m")
        comp_rate = pricing.get("completion_per_1m")
        if prompt_rate == 0 and comp_rate == 0:
            return True
    settings = provider.settings_json or {}
    if settings.get("is_free_tier") is True or settings.get("free_tier") is True:
        return True
    if settings.get("is_free_tier") is False or settings.get("free_tier") is False:
        return False
    if provider.provider_type == "groq":
        return True
    return False


def _resolve_effective_category_filter(
    category_lock: Literal["any", "local_only", "cloud_only"],
    snapshot: RegistrySnapshot,
    profile: RoutingProfileRecord | None,
) -> Literal["any", "local_only", "cloud_only"]:
    if category_lock in {"local_only", "cloud_only"}:
        return category_lock
    if profile is not None and profile.is_active:
        if profile.preferred_category == "local_only":
            return "local_only"
        if profile.preferred_category == "cloud_only":
            return "cloud_only"
    if snapshot.settings.default_routing_mode == "local_only":
        return "local_only"
    if snapshot.settings.default_routing_mode == "cloud_only":
        return "cloud_only"
    return "any"


def _prefer_cloud_over_local(
    category_lock: Literal["any", "local_only", "cloud_only"],
    snapshot: RegistrySnapshot,
    profile: RoutingProfileRecord | None,
) -> bool:
    if category_lock != "any":
        return False
    if profile is not None and profile.is_active:
        if profile.preferred_category == "cloud":
            return True
        if profile.preferred_category in {"local", "local_only"}:
            return False
    return snapshot.settings.default_routing_mode == "cloud_first"


def _resolve_allow_paid_fallback(
    explicit_override: bool | None,
    request: StandardizedRequest,
    profile: RoutingProfileRecord | None,
) -> bool:
    if explicit_override is not None:
        return bool(explicit_override)
    if "allow_paid_fallback" in (request.extra or {}):
        return bool(request.extra["allow_paid_fallback"])
    if profile is not None and profile.is_active:
        return bool(profile.allow_paid_fallback)
    return False


def _select_standard_provider_models(
    provider: ProviderRecord,
    provider_models: list[ModelRecord],
    request: StandardizedRequest,
    profile: RoutingProfileRecord | None,
    required_caps: set[str],
    hard_caps: set[str],
) -> list[tuple[ModelRecord | None, str]]:
    by_id = {m.id: m for m in provider_models}
    by_model_id = {m.model_id: m for m in provider_models}

    if request.model_override:
        override = request.model_override.strip()
        matched = by_model_id.get(override)
        return [(matched, override)]

    selected: list[tuple[ModelRecord | None, str]] = []
    seen_model_ids: set[str] = set()

    if profile is not None and profile.is_active and profile.preferred_model_id:
        pref_model = by_id.get(profile.preferred_model_id)
        if pref_model is not None and pref_model.is_enabled:
            if CapabilityManager.model_supports_capabilities(pref_model, hard_caps):
                selected.append((pref_model, pref_model.model_id))
                seen_model_ids.add(pref_model.model_id)

    sel_mid = (provider.selected_model or "").strip()
    if sel_mid and sel_mid not in seen_model_ids:
        sel_record = by_model_id.get(sel_mid)
        if sel_record is None:
            selected.append((None, sel_mid))
            seen_model_ids.add(sel_mid)
        elif sel_record.is_enabled and CapabilityManager.model_supports_capabilities(sel_record, hard_caps):
            selected.append((sel_record, sel_record.model_id))
            seen_model_ids.add(sel_record.model_id)

    if not selected:
        capable = [
            m
            for m in provider_models
            if m.is_enabled and CapabilityManager.model_supports_capabilities(m, hard_caps)
        ]
        capable.sort(
            key=lambda m: (
                0 if _is_free_candidate(provider, m, m.model_id) else 1,
                -CapabilityManager.capability_match_score(m, required_caps),
                m.model_id,
            )
        )
        for m in capable[:2]:
            if m.model_id not in seen_model_ids:
                selected.append((m, m.model_id))
                seen_model_ids.add(m.model_id)

    return selected


def _meta_router_row_eligible(
    row: ModelRecord | None,
    request: StandardizedRequest,
    hard_caps: set[str],
) -> tuple[bool, ModelRecord | None]:
    """Check whether an OpenRouter virtual meta-router (`openrouter/free`, `openrouter/auto`) is eligible."""
    if request.task_type == "embedding" or "embeddings" in hard_caps:
        return False, None
    if row is None:
        return True, None
    if not row.is_enabled or row.zdr_eligible is False:
        return False, None
    if row.capabilities.get("embeddings") is True and row.capabilities.get("text") is False:
        return False, None
    if CapabilityManager.model_supports_capabilities(row, hard_caps):
        return True, row
    # OpenRouter `/models` may omit vision/ocr flags on virtual meta-router entries.
    if hard_caps <= {"vision", "ocr"}:
        return True, None
    return False, None


def _select_openrouter_models(
    provider: ProviderRecord,
    provider_models: list[ModelRecord],
    request: StandardizedRequest,
    profile: RoutingProfileRecord | None,
    hard_caps: set[str],
    allow_paid_fallback: bool,
) -> list[tuple[ModelRecord | None, str, bool]]:
    """Return `(model_record, model_id, is_openrouter_auto_paid)` tuples for OpenRouter."""
    by_id = {m.id: m for m in provider_models}
    by_model_id = {m.model_id: m for m in provider_models}

    if request.model_override:
        override = request.model_override.strip()
        matched = by_model_id.get(override)
        return [(matched, override, override == "openrouter/auto")]

    selected: list[tuple[ModelRecord | None, str, bool]] = []
    seen_model_ids: set[str] = set()

    if profile is not None and profile.is_active and profile.preferred_model_id:
        pref_model = by_id.get(profile.preferred_model_id)
        if pref_model is not None and pref_model.is_enabled:
            if CapabilityManager.model_supports_capabilities(pref_model, hard_caps):
                is_free = _is_free_candidate(provider, pref_model, pref_model.model_id)
                if is_free or allow_paid_fallback:
                    selected.append(
                        (pref_model, pref_model.model_id, pref_model.model_id == "openrouter/auto")
                    )
                    seen_model_ids.add(pref_model.model_id)

    settings_json = provider.settings_json or {}
    selection_mode = str(settings_json.get("selection_mode") or "auto").strip().lower()
    free_first = settings_json.get("free_first", True) is not False
    paid_fallback = settings_json.get("paid_fallback", True) is not False

    sel_mid = (provider.selected_model or "").strip()
    if selection_mode == "manual" and sel_mid:
        if sel_mid not in seen_model_ids:
            sel_record = by_model_id.get(sel_mid)
            if sel_record is None or (
                sel_record.is_enabled and CapabilityManager.model_supports_capabilities(sel_record, hard_caps)
            ):
                if _is_free_candidate(provider, sel_record, sel_mid) or allow_paid_fallback:
                    selected.append((sel_record, sel_mid, False))
                    seen_model_ids.add(sel_mid)
        return selected

    if sel_mid.endswith(":free") and sel_mid not in seen_model_ids:
        sel_record = by_model_id.get(sel_mid)
        if sel_record is None or (
            sel_record.is_enabled and CapabilityManager.model_supports_capabilities(sel_record, hard_caps)
        ):
            selected.append((sel_record, sel_mid, False))
            seen_model_ids.add(sel_mid)

    if free_first and "openrouter/free" not in seen_model_ids:
        free_row = by_model_id.get("openrouter/free")
        ok_free, usable_free_row = _meta_router_row_eligible(free_row, request, hard_caps)
        if ok_free:
            selected.append((usable_free_row, "openrouter/free", False))
            seen_model_ids.add("openrouter/free")

    if allow_paid_fallback and paid_fallback and "openrouter/auto" not in seen_model_ids:
        auto_row = by_model_id.get("openrouter/auto")
        ok_auto, usable_auto_row = _meta_router_row_eligible(auto_row, request, hard_caps)
        if ok_auto:
            selected.append((usable_auto_row, "openrouter/auto", True))
            seen_model_ids.add("openrouter/auto")

    return selected


def build_route_candidates(
    snapshot: RegistrySnapshot,
    request: StandardizedRequest,
    *,
    category_lock: Literal["any", "local_only", "cloud_only"] = "any",
    recent_failures: dict[tuple[str, str], int] | None = None,
    allow_paid_fallback: bool | None = None,
) -> list[RouteCandidate]:
    """Filter, score, and order eligible provider/model candidates in free/local-first order."""
    profile = snapshot.routing_profiles.get(request.task_type)
    effective_lock = _resolve_effective_category_filter(category_lock, snapshot, profile)
    cloud_first = _prefer_cloud_over_local(effective_lock, snapshot, profile)
    paid_allowed = _resolve_allow_paid_fallback(allow_paid_fallback, request, profile)

    required_caps = CapabilityManager.required_capabilities(request)
    hard_caps = CapabilityManager.hard_capabilities(request)
    failures_map = recent_failures or {}
    base_retries = profile.max_retries if (profile is not None and profile.is_active) else 2

    candidates_with_sort_meta: list[tuple[tuple[int, int, float, int, str], RouteCandidate]] = []

    override_model_id = (request.model_override or "").strip()
    override_owner_ids = (
        {m.provider_id for m in snapshot.models if m.model_id == override_model_id}
        if override_model_id
        else set()
    )

    for provider in snapshot.providers:
        if provider.category == "local" and not core_config.LOCAL_MODELS:
            continue
        if provider.category == "cloud" and not core_config.CLOUD_MODELS:
            continue
        if effective_lock == "local_only" and provider.category != "local":
            continue
        if effective_lock == "cloud_only" and provider.category != "cloud":
            continue
        if not provider.is_active or provider.status == "disabled":
            continue
        if override_owner_ids and provider.id not in override_owner_ids:
            continue

        provider_models = snapshot.models_by_provider.get(provider.id, [])
        if provider.provider_type == "openrouter":
            raw_choices = _select_openrouter_models(
                provider,
                provider_models,
                request,
                profile,
                hard_caps,
                paid_allowed,
            )
        else:
            raw_choices = [
                (m, mid, False)
                for m, mid in _select_standard_provider_models(
                    provider,
                    provider_models,
                    request,
                    profile,
                    required_caps,
                    hard_caps,
                )
            ]

        for model_rec, model_id, is_openrouter_auto_paid in raw_choices:
            if not model_id:
                continue
            is_free_tier = _is_free_candidate(provider, model_rec, model_id)
            if not is_free_tier and not paid_allowed:
                continue

            item_hard_caps = CapabilityManager.hard_capabilities(request, model_rec)
            try:
                ModelGuard.assert_eligible(
                    provider,
                    model_rec,
                    request.task_type,
                    snapshot,
                    category_lock=effective_lock,
                    required_capabilities=item_hard_caps,
                )
                PrivacyGuard.assert_provider_privacy(provider, model_rec, snapshot.settings)
            except ProviderError:
                continue

            if provider.provider_type == "openrouter":
                extra_req: dict[str, Any] = {"zdr_required": snapshot.settings.require_zdr_for_cloud}
            else:
                extra_req = {}

            if is_free_tier:
                raw_free_retries = (provider.settings_json or {}).get("free_retries")
                max_retries = int(raw_free_retries) if raw_free_retries is not None else max(0, base_retries)
            else:
                max_retries = min(1, max(0, base_retries))

            if provider.category == "local":
                base_score = 700.0 if cloud_first else 1000.0
            elif is_free_tier and model_id != "openrouter/free":
                base_score = 1000.0 if cloud_first else 800.0
            elif model_id == "openrouter/free":
                base_score = 900.0 if cloud_first else 600.0
            elif not is_openrouter_auto_paid:
                base_score = 300.0
            else:
                base_score = 200.0

            score = base_score - float(provider.priority)
            if provider.is_default:
                score += 50.0
            if profile is not None and profile.is_active:
                if profile.preferred_provider_id and profile.preferred_provider_id == provider.id:
                    score += 150.0
                if profile.preferred_model_id and model_rec is not None and profile.preferred_model_id == model_rec.id:
                    score += 150.0

            score += 25.0 * CapabilityManager.capability_match_score(model_rec, required_caps)

            failure_count = failures_map.get((provider.id, model_id), 0)
            score -= failure_count * 100.0
            is_cooled_down = failure_count >= 3

            candidate = RouteCandidate(
                provider=provider,
                model=model_rec,
                model_id=model_id,
                is_free_tier=is_free_tier,
                is_openrouter_auto_paid=is_openrouter_auto_paid,
                max_retries=max_retries,
                score=score,
                extra_request=extra_req,
            )
            sort_key = (
                0 if is_free_tier else 1,
                1 if is_cooled_down else 0,
                -score,
                provider.priority,
                model_id,
            )
            candidates_with_sort_meta.append((sort_key, candidate))

    candidates_with_sort_meta.sort(key=lambda pair: pair[0])
    return [candidate for _, candidate in candidates_with_sort_meta]
