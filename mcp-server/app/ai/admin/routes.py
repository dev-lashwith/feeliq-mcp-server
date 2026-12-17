from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import threading
import time
from typing import Any, Literal
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ...admin.admin_api import require_admin
from ...core import config as core_config
from ...core import database as database_module
from ...security.admin_security import audit_admin_action
from ..core import model_manager
from ..core.registry import (
    _ensure_settings_row,
    bump_config_version,
    get_ai_registry,
    rollback_to_version,
)
from ..providers.base import ProviderError
from ..schemas import (
    AIAnalyticsResponse,
    AISettingsPayload,
    ConfigVersionSummary,
    ConnectionTestResult,
    GuardrailPayload,
    ModelCapabilities,
    ModelSummary,
    ModelToggleUpdate,
    PiiMode,
    PreferredCategory,
    ProviderCategory,
    ProviderCreate,
    ProviderProbeRequest,
    ProviderStatus,
    ProviderSummary,
    ProviderType,
    ProviderUpdate,
    RoutingProfilePayload,
    TaskTypeLiteral,
)
from ..services.crypto import encrypt_secret, encryption_key_source, mask_secret_hint
from ..services.usage_tracker import _sanitize_summary


router = APIRouter(prefix="/admin/ai", tags=["Admin AI"])

LOCAL_PROVIDER_TYPES: frozenset[str] = frozenset({"ollama", "lmstudio", "vllm", "custom_local"})
CLOUD_PROVIDER_TYPES: frozenset[str] = frozenset(
    {"openrouter", "gemini", "sarvam", "openai", "groq", "custom_cloud"}
)
VALID_TASK_TYPES: frozenset[str] = frozenset(
    {
        "text",
        "vision",
        "document",
        "ocr",
        "table_extraction",
        "reasoning",
        "embedding",
        "classification",
    }
)
_SENSITIVE_AUDIT_KEYS: frozenset[str] = frozenset(
    {
        "api_key",
        "encrypted_api_key",
        "password",
        "secret",
        "token",
        "authorization",
        "x-api-key",
    }
)
_WINDOW_DELTAS: dict[str, timedelta] = {
    "24h": timedelta(hours=24),
    "7d": timedelta(days=7),
    "30d": timedelta(days=30),
}

ADMIN_AI_RATE_LIMIT_PER_MIN = 240
_rate_lock = threading.Lock()
_rate_buckets: dict[str, tuple[int, int]] = {}


class ProviderCreateRequest(ProviderCreate):
    """Create payload optionally carrying pre-probed model metadata."""

    discovered_models: list[dict[str, Any]] | None = None


class RoutingProfileUpdate(BaseModel):
    """Partial or full update payload for a per-task routing profile."""

    task_type: TaskTypeLiteral | None = None
    preferred_category: PreferredCategory = "auto"
    preferred_provider_id: str | None = None
    preferred_model_id: str | None = None
    allow_paid_fallback: bool = False
    max_retries: int = Field(default=2, ge=0, le=10)
    pii_mode: PiiMode = "redact_sensitive"
    require_output_validation: bool = False
    is_active: bool = True


def _require_admin_with_rate_limit(admin: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    limit = int(ADMIN_AI_RATE_LIMIT_PER_MIN)
    if limit > 0:
        bucket = int(time.time() // 60)
        key = str(admin.get("id") or admin.get("email") or "admin")
        with _rate_lock:
            prev_bucket, count = _rate_buckets.get(key, (bucket, 0))
            next_count = count + 1 if prev_bucket == bucket else 1
            _rate_buckets[key] = (bucket, next_count)
            stale = [k for k, (b, _) in _rate_buckets.items() if b < bucket - 1]
            for stale_key in stale:
                _rate_buckets.pop(stale_key, None)
        if next_count > limit:
            retry_after = max(1, 60 - int(time.time() % 60))
            raise HTTPException(
                status_code=429,
                detail="Admin AI control plane rate limit exceeded. Slow down and retry.",
                headers={"Retry-After": str(retry_after)},
            )
    return admin


def _actor_from_admin(admin: dict[str, Any]) -> str:
    return str(admin.get("email") or admin.get("id") or "admin")


def _to_float_or_none(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value))
    except ValueError:
        return None


def _to_float(value: Any) -> float:
    parsed = _to_float_or_none(value)
    return parsed if parsed is not None else 0.0


def _is_unique_violation(error: Exception) -> bool:
    text = str(error).lower()
    return "unique constraint failed" in text or "duplicate key value violates unique constraint" in text


def _sanitize_audit_value(value: Any) -> Any:
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for k, v in value.items():
            key_str = str(k)
            if key_str.strip().lower() in _SENSITIVE_AUDIT_KEYS:
                cleaned[key_str] = "[REDACTED]"
            else:
                cleaned[key_str] = _sanitize_audit_value(v)
        return cleaned
    if isinstance(value, list):
        return [_sanitize_audit_value(item) for item in value]
    if isinstance(value, str):
        return _sanitize_summary(value, max_len=500)
    return value


def _record_ai_audit(
    conn: Any,
    *,
    actor: str,
    action: str,
    target_type: str,
    target_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    safe_details = _sanitize_audit_value(details or {})
    conn.execute(
        """INSERT INTO ai.audit_logs (
               actor, action, target_type, target_id, details_json, created_by, updated_by
           )
           VALUES (%s, %s, %s, %s, %s::jsonb, %s, %s)""",
        (actor, action, target_type, target_id, json.dumps(safe_details), actor, actor),
    )


def _mirror_admin_audit(
    admin: dict[str, Any],
    *,
    action: str,
    target_type: str,
    target_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    raw_id = admin.get("id")
    admin_id = int(raw_id) if isinstance(raw_id, int) else None
    safe_details = _sanitize_audit_value(details or {})
    audit_admin_action(
        admin_id,
        f"ai.{action}",
        target_type,
        target_id,
        details=safe_details,
        admin_email=_actor_from_admin(admin),
    )


def _validate_provider_category(provider_type: str, category: str) -> None:
    if provider_type in LOCAL_PROVIDER_TYPES and category != "local":
        raise HTTPException(
            status_code=422,
            detail=f"Provider type '{provider_type}' must use category='local'.",
        )
    if provider_type in CLOUD_PROVIDER_TYPES and category != "cloud":
        raise HTTPException(
            status_code=422,
            detail=f"Provider type '{provider_type}' must use category='cloud'.",
        )


def _validate_base_url(base_url: str) -> str:
    cleaned = (base_url or "").strip().rstrip("/")
    if not cleaned:
        return ""
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise HTTPException(
            status_code=422,
            detail="base_url must be a valid http:// or https:// URL.",
        )
    return cleaned


def _validate_openrouter_privacy(
    provider_type: str,
    settings_json: dict[str, Any] | None,
    *,
    require_zdr_for_cloud: bool,
    deny_training_providers: bool,
) -> None:
    if provider_type != "openrouter" or not settings_json:
        return

    for flag_key in ("zdr_required", "zdr"):
        if flag_key in settings_json and settings_json[flag_key] is not None:
            if not isinstance(settings_json[flag_key], bool):
                raise HTTPException(
                    status_code=422,
                    detail=f"OpenRouter settings_json.{flag_key} must be a boolean.",
                )

    if (
        "zdr_required" in settings_json
        and "zdr" in settings_json
        and isinstance(settings_json["zdr_required"], bool)
        and isinstance(settings_json["zdr"], bool)
        and settings_json["zdr_required"] != settings_json["zdr"]
    ):
        raise HTTPException(
            status_code=422,
            detail="Conflicting zdr_required and zdr flags in OpenRouter settings_json.",
        )

    dc_norm: str | None = None
    if "data_collection" in settings_json and settings_json["data_collection"] is not None:
        raw_dc = settings_json["data_collection"]
        if not isinstance(raw_dc, str) or raw_dc.strip().lower() not in {"deny", "allow"}:
            raise HTTPException(
                status_code=422,
                detail="OpenRouter settings_json.data_collection must be 'deny' or 'allow'.",
            )
        dc_norm = raw_dc.strip().lower()

    zdr_flag: bool | None = None
    if isinstance(settings_json.get("zdr_required"), bool):
        zdr_flag = settings_json["zdr_required"]
    elif isinstance(settings_json.get("zdr"), bool):
        zdr_flag = settings_json["zdr"]

    if zdr_flag is False and require_zdr_for_cloud:
        raise HTTPException(
            status_code=422,
            detail="Cannot disable OpenRouter ZDR routing while global require_zdr_for_cloud is enabled.",
        )
    if dc_norm == "allow" and deny_training_providers:
        raise HTTPException(
            status_code=422,
            detail="Cannot set OpenRouter data_collection='allow' while global deny_training_providers is enabled.",
        )
    if zdr_flag is True and dc_norm == "allow":
        raise HTTPException(
            status_code=422,
            detail="Conflicting OpenRouter privacy settings: zdr_required=true cannot be combined with data_collection='allow'.",
        )


def _sanitized_headers(raw_headers: Any) -> dict[str, str]:
    parsed = database_module.parse_json_field(raw_headers, {})
    if not isinstance(parsed, dict):
        return {}
    result: dict[str, str] = {}
    for k, v in parsed.items():
        key = str(k)
        val = str(v)
        if key.strip().lower() in _SENSITIVE_AUDIT_KEYS:
            result[key] = mask_secret_hint(val) or "[REDACTED]"
        else:
            result[key] = val
    return result


def _row_to_provider_summary(row: dict[str, Any]) -> ProviderSummary:
    raw_settings = database_module.parse_json_field(row.get("settings_json"), {})
    settings = dict(raw_settings) if isinstance(raw_settings, dict) else {}
    ptype: ProviderType = row["provider_type"]
    cat: ProviderCategory = row["category"]
    status_val: ProviderStatus = row.get("status") or "untested"
    return ProviderSummary(
        id=str(row["id"]),
        name=str(row["name"]),
        provider_type=ptype,
        category=cat,
        base_url=str(row.get("base_url") or ""),
        has_api_key=bool(row.get("encrypted_api_key")),
        key_hint=str(row.get("key_hint") or ""),
        selected_model=str(row.get("selected_model") or ""),
        extra_headers_json=_sanitized_headers(row.get("extra_headers_json")),
        settings_json=settings,
        zdr_attested=bool(row.get("zdr_attested", False)),
        no_training_attested=bool(row.get("no_training_attested", False)),
        privacy_notes=str(row.get("privacy_notes") or ""),
        attested_by=row.get("attested_by"),
        attested_at=row.get("attested_at"),
        is_active=bool(row.get("is_active", True)),
        is_default=bool(row.get("is_default", False)),
        priority=int(row.get("priority", 100)),
        status=status_val,
        last_error=row.get("last_error"),
        last_tested_at=row.get("last_tested_at"),
        created_by=str(row.get("created_by") or "system"),
        updated_by=str(row.get("updated_by") or "system"),
        created_at=row.get("created_at"),
        updated_at=row.get("updated_at"),
    )


def _row_to_model_summary(row: dict[str, Any]) -> ModelSummary:
    raw_caps = database_module.parse_json_field(row.get("capabilities_json"), {})
    caps_dict = dict(raw_caps) if isinstance(raw_caps, dict) else {}
    raw_pricing = database_module.parse_json_field(row.get("pricing_json"), {})
    pricing = dict(raw_pricing) if isinstance(raw_pricing, dict) else {}
    ctx = row.get("context_length")
    return ModelSummary(
        id=str(row["id"]),
        provider_id=str(row["provider_id"]),
        model_id=str(row["model_id"]),
        display_name=str(row.get("display_name") or ""),
        capabilities_json=ModelCapabilities(**{k: bool(v) for k, v in caps_dict.items() if k in ModelCapabilities.model_fields}),
        context_length=int(ctx) if isinstance(ctx, (int, float)) else None,
        pricing_json=pricing,
        zdr_eligible=row.get("zdr_eligible") if isinstance(row.get("zdr_eligible"), bool) else None,
        privacy_checked_at=row.get("privacy_checked_at"),
        is_enabled=bool(row.get("is_enabled", True)),
        created_by=str(row.get("created_by") or "system"),
        updated_by=str(row.get("updated_by") or "system"),
    )


def _row_to_settings_payload(row: dict[str, Any]) -> AISettingsPayload:
    return AISettingsPayload(
        config_version=int(row["config_version"]),
        default_routing_mode=row["default_routing_mode"],
        default_timeout_seconds=int(row["default_timeout_seconds"]),
        monthly_budget_usd=_to_float_or_none(row.get("monthly_budget_usd")),
        daily_budget_usd=_to_float_or_none(row.get("daily_budget_usd")),
        require_zdr_for_cloud=bool(row["require_zdr_for_cloud"]),
        deny_training_providers=bool(row["deny_training_providers"]),
        enable_pii_protection=bool(row["enable_pii_protection"]),
        updated_by=row.get("updated_by"),
        updated_at=row.get("updated_at"),
    )


def _row_to_routing_profile_payload(row: dict[str, Any]) -> RoutingProfilePayload:
    return RoutingProfilePayload(
        task_type=row["task_type"],
        preferred_category=row["preferred_category"],
        preferred_provider_id=row.get("preferred_provider_id"),
        preferred_model_id=row.get("preferred_model_id"),
        allow_paid_fallback=bool(row.get("allow_paid_fallback", False)),
        max_retries=int(row.get("max_retries", 2)),
        pii_mode=row.get("pii_mode") or "redact_sensitive",
        require_output_validation=bool(row.get("require_output_validation", False)),
        is_active=bool(row.get("is_active", True)),
        updated_by=row.get("updated_by"),
        updated_at=row.get("updated_at"),
    )


def _row_to_guardrail_payload(row: dict[str, Any]) -> GuardrailPayload:
    raw_cfg = database_module.parse_json_field(row.get("config_json"), {})
    return GuardrailPayload(
        policy_key=str(row["policy_key"]),
        scope=row["scope"],
        config_json=dict(raw_cfg) if isinstance(raw_cfg, dict) else {},
        is_enabled=bool(row.get("is_enabled", True)),
        updated_by=row.get("updated_by"),
        updated_at=row.get("updated_at"),
    )


def _upsert_discovered_models(
    conn: Any,
    *,
    provider_id: str,
    models: list[dict[str, Any]],
    actor: str,
) -> None:
    for item in models:
        if not isinstance(item, dict):
            continue
        model_id = str(item.get("model_id") or "").strip()
        if not model_id:
            continue
        display_name = str(item.get("display_name") or model_id).strip()
        caps = item.get("capabilities") or item.get("capabilities_json") or {}
        if not isinstance(caps, dict):
            caps = {}
        pricing = item.get("pricing") or item.get("pricing_json") or {}
        if not isinstance(pricing, dict):
            pricing = {}
        ctx_raw = item.get("context_length")
        ctx_val = int(ctx_raw) if isinstance(ctx_raw, (int, float)) and not isinstance(ctx_raw, bool) else None
        zdr_val = item.get("zdr_eligible") if isinstance(item.get("zdr_eligible"), bool) else None
        conn.execute(
            """INSERT INTO ai.models (
                   provider_id, model_id, display_name,
                   capabilities_json, context_length, pricing_json,
                   zdr_eligible, is_enabled, created_by, updated_by
               )
               VALUES (%s::uuid, %s, %s, %s::jsonb, %s, %s::jsonb, %s, TRUE, %s, %s)
               ON CONFLICT (provider_id, model_id) DO UPDATE SET
                   display_name = excluded.display_name,
                   capabilities_json = excluded.capabilities_json,
                   context_length = excluded.context_length,
                   pricing_json = excluded.pricing_json,
                   zdr_eligible = COALESCE(excluded.zdr_eligible, ai.models.zdr_eligible),
                   updated_by = excluded.updated_by,
                   updated_at = NOW()""",
            (
                provider_id,
                model_id,
                display_name,
                json.dumps(caps),
                ctx_val,
                json.dumps(pricing),
                zdr_val,
                actor,
                actor,
            ),
        )


def _assert_provider_exists(conn: Any, provider_id: str) -> dict[str, Any]:
    if not database_module.require_pg_uuid(provider_id):
        raise HTTPException(status_code=404, detail="AI provider not found.")
    row = conn.execute(
        "SELECT * FROM ai.providers WHERE id = %s::uuid",
        (provider_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="AI provider not found.")
    return row


@router.get("/master-status", summary="Get AI control plane master status")
async def get_master_status(admin: dict[str, Any] = Depends(_require_admin_with_rate_limit)) -> dict[str, Any]:
    snapshot = get_ai_registry().get_snapshot()
    key_source = encryption_key_source()
    return {
        "local_models_enabled": bool(core_config.LOCAL_MODELS),
        "cloud_models_enabled": bool(core_config.CLOUD_MODELS),
        "config_version": snapshot.config_version,
        "encryption_key_source": key_source,
        "encryption_configured": key_source in {"env_ai_key", "env_pepper"},
        "default_routing_mode": snapshot.settings.default_routing_mode,
        "require_zdr_for_cloud": snapshot.settings.require_zdr_for_cloud,
        "deny_training_providers": snapshot.settings.deny_training_providers,
        "enable_pii_protection": snapshot.settings.enable_pii_protection,
        "providers_count": len(snapshot.providers),
        "active_providers_count": sum(1 for p in snapshot.providers if p.is_active),
    }


@router.get("/providers", response_model=list[ProviderSummary], summary="List configured AI providers")
async def list_providers(admin: dict[str, Any] = Depends(_require_admin_with_rate_limit)) -> list[ProviderSummary]:
    with database_module.database() as conn:
        rows = conn.execute(
            """SELECT id, name, provider_type, category, base_url,
                      encrypted_api_key, key_hint, selected_model,
                      extra_headers_json, settings_json,
                      zdr_attested, no_training_attested, privacy_notes,
                      attested_by, attested_at, is_active, is_default,
                      priority, status, last_error, last_tested_at,
                      created_by, updated_by, created_at, updated_at
               FROM ai.providers
               ORDER BY priority ASC, created_at ASC, name ASC"""
        ).fetchall()
    return [_row_to_provider_summary(row) for row in rows]


@router.post("/providers", status_code=201, response_model=ProviderSummary, summary="Create an AI provider")
async def create_provider(
    payload: ProviderCreateRequest,
    admin: dict[str, Any] = Depends(_require_admin_with_rate_limit),
) -> ProviderSummary:
    actor = _actor_from_admin(admin)
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Provider name cannot be blank.")
    _validate_provider_category(payload.provider_type, payload.category)
    cleaned_url = _validate_base_url(payload.base_url)

    raw_secret = (payload.api_key or "").strip()
    encrypted_key = encrypt_secret(raw_secret) if raw_secret else None
    key_hint = mask_secret_hint(raw_secret) if raw_secret else ""

    with database_module.database() as conn:
        settings_row = _ensure_settings_row(conn)
        _validate_openrouter_privacy(
            payload.provider_type,
            payload.settings_json,
            require_zdr_for_cloud=bool(settings_row["require_zdr_for_cloud"]),
            deny_training_providers=bool(settings_row["deny_training_providers"]),
        )

        if payload.is_default:
            conn.execute(
                """UPDATE ai.providers
                   SET is_default = FALSE, updated_by = %s, updated_at = NOW()
                   WHERE category = %s AND is_default = TRUE""",
                (actor, payload.category),
            )

        attested_by = actor if (payload.zdr_attested or payload.no_training_attested) else None
        attested_at = datetime.now(timezone.utc) if attested_by is not None else None

        try:
            inserted = conn.execute(
                """INSERT INTO ai.providers (
                       name, provider_type, category, base_url,
                       encrypted_api_key, key_hint, selected_model,
                       extra_headers_json, settings_json,
                       zdr_attested, no_training_attested, privacy_notes,
                       attested_by, attested_at,
                       is_active, is_default, priority, status,
                       created_by, updated_by
                   )
                   VALUES (
                       %s, %s, %s, %s,
                       %s, %s, %s,
                       %s::jsonb, %s::jsonb,
                       %s, %s, %s,
                       %s, %s,
                       %s, %s, %s, 'untested',
                       %s, %s
                   )
                   RETURNING *""",
                (
                    name,
                    payload.provider_type,
                    payload.category,
                    cleaned_url,
                    encrypted_key,
                    key_hint,
                    payload.selected_model.strip(),
                    json.dumps(payload.extra_headers_json or {}),
                    json.dumps(payload.settings_json or {}),
                    bool(payload.zdr_attested),
                    bool(payload.no_training_attested),
                    payload.privacy_notes.strip(),
                    attested_by,
                    attested_at,
                    bool(payload.is_active),
                    bool(payload.is_default),
                    int(payload.priority),
                    actor,
                    actor,
                ),
            ).fetchone()
        except Exception as exc:
            if _is_unique_violation(exc):
                raise HTTPException(status_code=409, detail="An AI provider with this name already exists.") from exc
            raise

        assert inserted is not None
        new_id = str(inserted["id"])
        if payload.discovered_models:
            _upsert_discovered_models(conn, provider_id=new_id, models=payload.discovered_models, actor=actor)

        audit_details = {
            "name": name,
            "provider_type": payload.provider_type,
            "category": payload.category,
            "has_api_key": bool(encrypted_key),
            "key_hint": key_hint,
            "zdr_attested": bool(payload.zdr_attested),
            "no_training_attested": bool(payload.no_training_attested),
            "is_active": bool(payload.is_active),
            "is_default": bool(payload.is_default),
        }
        _record_ai_audit(
            conn,
            actor=actor,
            action="provider.created",
            target_type="provider",
            target_id=new_id,
            details=audit_details,
        )
        bump_config_version(conn, actor=actor, summary=f"Created AI provider {name}")

    get_ai_registry().invalidate()
    _mirror_admin_audit(
        admin,
        action="provider.created",
        target_type="provider",
        target_id=new_id,
        details=audit_details,
    )
    return _row_to_provider_summary(inserted)


@router.patch("/providers/{provider_id}", response_model=ProviderSummary, summary="Update an AI provider")
async def update_provider(
    provider_id: str,
    payload: ProviderUpdate,
    admin: dict[str, Any] = Depends(_require_admin_with_rate_limit),
) -> ProviderSummary:
    actor = _actor_from_admin(admin)

    with database_module.database() as conn:
        existing = _assert_provider_exists(conn, provider_id)
        settings_row = _ensure_settings_row(conn)

        next_name = payload.name.strip() if payload.name is not None else str(existing["name"])
        if not next_name:
            raise HTTPException(status_code=422, detail="Provider name cannot be blank.")

        next_url = (
            _validate_base_url(payload.base_url)
            if payload.base_url is not None
            else str(existing.get("base_url") or "")
        )

        if payload.clear_api_key:
            next_encrypted_key = None
            next_key_hint = ""
        elif payload.api_key is not None and payload.api_key.strip():
            cleaned_secret = payload.api_key.strip()
            next_encrypted_key = encrypt_secret(cleaned_secret)
            next_key_hint = mask_secret_hint(cleaned_secret)
        else:
            next_encrypted_key = existing.get("encrypted_api_key")
            next_key_hint = str(existing.get("key_hint") or "")

        next_selected_model = (
            payload.selected_model.strip()
            if payload.selected_model is not None
            else str(existing.get("selected_model") or "")
        )
        next_headers = (
            payload.extra_headers_json
            if payload.extra_headers_json is not None
            else database_module.parse_json_field(existing.get("extra_headers_json"), {})
        )
        next_settings = (
            payload.settings_json
            if payload.settings_json is not None
            else database_module.parse_json_field(existing.get("settings_json"), {})
        )
        _validate_openrouter_privacy(
            str(existing["provider_type"]),
            next_settings if isinstance(next_settings, dict) else {},
            require_zdr_for_cloud=bool(settings_row["require_zdr_for_cloud"]),
            deny_training_providers=bool(settings_row["deny_training_providers"]),
        )

        prev_zdr = bool(existing.get("zdr_attested", False))
        prev_no_train = bool(existing.get("no_training_attested", False))
        next_zdr = bool(payload.zdr_attested) if payload.zdr_attested is not None else prev_zdr
        next_no_train = (
            bool(payload.no_training_attested)
            if payload.no_training_attested is not None
            else prev_no_train
        )
        next_privacy_notes = (
            payload.privacy_notes.strip()
            if payload.privacy_notes is not None
            else str(existing.get("privacy_notes") or "")
        )

        if not next_zdr and not next_no_train:
            next_attested_by = None
            next_attested_at = None
        elif (next_zdr and not prev_zdr) or (next_no_train and not prev_no_train) or not existing.get("attested_by"):
            next_attested_by = actor
            next_attested_at = datetime.now(timezone.utc)
        else:
            next_attested_by = existing.get("attested_by")
            next_attested_at = existing.get("attested_at")

        next_active = bool(payload.is_active) if payload.is_active is not None else bool(existing.get("is_active", True))
        next_default = bool(payload.is_default) if payload.is_default is not None else bool(existing.get("is_default", False))
        next_priority = int(payload.priority) if payload.priority is not None else int(existing.get("priority", 100))

        if next_default:
            conn.execute(
                """UPDATE ai.providers
                   SET is_default = FALSE, updated_by = %s, updated_at = NOW()
                   WHERE category = %s AND id <> %s::uuid AND is_default = TRUE""",
                (actor, existing["category"], provider_id),
            )

        try:
            updated = conn.execute(
                """UPDATE ai.providers
                   SET name = %s,
                       base_url = %s,
                       encrypted_api_key = %s,
                       key_hint = %s,
                       selected_model = %s,
                       extra_headers_json = %s::jsonb,
                       settings_json = %s::jsonb,
                       zdr_attested = %s,
                       no_training_attested = %s,
                       privacy_notes = %s,
                       attested_by = %s,
                       attested_at = %s,
                       is_active = %s,
                       is_default = %s,
                       priority = %s,
                       updated_by = %s,
                       updated_at = NOW()
                   WHERE id = %s::uuid
                   RETURNING *""",
                (
                    next_name,
                    next_url,
                    next_encrypted_key,
                    next_key_hint,
                    next_selected_model,
                    json.dumps(next_headers if isinstance(next_headers, dict) else {}),
                    json.dumps(next_settings if isinstance(next_settings, dict) else {}),
                    next_zdr,
                    next_no_train,
                    next_privacy_notes,
                    next_attested_by,
                    next_attested_at,
                    next_active,
                    next_default,
                    next_priority,
                    actor,
                    provider_id,
                ),
            ).fetchone()
        except Exception as exc:
            if _is_unique_violation(exc):
                raise HTTPException(status_code=409, detail="An AI provider with this name already exists.") from exc
            raise

        assert updated is not None
        changed_fields = sorted(payload.model_fields_set - {"api_key"})
        if payload.api_key and payload.api_key.strip():
            changed_fields.append("api_key_rotated")
        audit_details = {
            "name": next_name,
            "changed_fields": changed_fields,
            "has_api_key": bool(next_encrypted_key),
            "key_hint": next_key_hint,
            "zdr_attested": next_zdr,
            "no_training_attested": next_no_train,
            "is_active": next_active,
            "is_default": next_default,
        }
        _record_ai_audit(
            conn,
            actor=actor,
            action="provider.updated",
            target_type="provider",
            target_id=provider_id,
            details=audit_details,
        )
        bump_config_version(conn, actor=actor, summary=f"Updated AI provider {next_name}")

    get_ai_registry().invalidate()
    _mirror_admin_audit(
        admin,
        action="provider.updated",
        target_type="provider",
        target_id=provider_id,
        details=audit_details,
    )
    return _row_to_provider_summary(updated)


@router.delete("/providers/{provider_id}", summary="Delete an AI provider")
async def delete_provider(
    provider_id: str,
    admin: dict[str, Any] = Depends(_require_admin_with_rate_limit),
) -> dict[str, Any]:
    actor = _actor_from_admin(admin)

    with database_module.database() as conn:
        existing = _assert_provider_exists(conn, provider_id)
        conn.execute("DELETE FROM ai.providers WHERE id = %s::uuid", (provider_id,))
        audit_details = {
            "name": str(existing["name"]),
            "provider_type": str(existing["provider_type"]),
            "category": str(existing["category"]),
        }
        _record_ai_audit(
            conn,
            actor=actor,
            action="provider.deleted",
            target_type="provider",
            target_id=provider_id,
            details=audit_details,
        )
        bump_config_version(conn, actor=actor, summary=f"Deleted AI provider {existing['name']}")

    get_ai_registry().invalidate()
    _mirror_admin_audit(
        admin,
        action="provider.deleted",
        target_type="provider",
        target_id=provider_id,
        details=audit_details,
    )
    return {"deleted": True, "id": provider_id}


@router.post("/providers/probe", response_model=ConnectionTestResult, summary="Probe an unsaved AI provider configuration")
async def probe_provider_endpoint(
    payload: ProviderProbeRequest,
    admin: dict[str, Any] = Depends(_require_admin_with_rate_limit),
) -> ConnectionTestResult:
    _validate_provider_category(payload.provider_type, payload.category)
    cleaned_url = _validate_base_url(payload.base_url)

    with database_module.database() as conn:
        settings_row = _ensure_settings_row(conn)
        _validate_openrouter_privacy(
            payload.provider_type,
            payload.settings_json,
            require_zdr_for_cloud=bool(settings_row["require_zdr_for_cloud"]),
            deny_training_providers=bool(settings_row["deny_training_providers"]),
        )
        if payload.provider_id is not None and payload.provider_id.strip():
            _assert_provider_exists(conn, payload.provider_id.strip())

    raw_key = payload.api_key.strip() if payload.api_key is not None and payload.api_key.strip() else None
    result, models = model_manager.probe_provider(
        payload.provider_type,
        category=payload.category,
        base_url=cleaned_url,
        api_key=raw_key,
        provider_id=payload.provider_id.strip() if payload.provider_id else None,
        selected_model=payload.selected_model.strip(),
        extra_headers_json=payload.extra_headers_json,
        settings_json=payload.settings_json,
    )
    model_dicts = [
        {
            "model_id": desc.model_id,
            "display_name": desc.display_name,
            "capabilities": dict(desc.capabilities),
            "context_length": desc.context_length,
            "pricing": dict(desc.pricing),
            "zdr_eligible": desc.zdr_eligible,
        }
        for desc in models
    ]
    return ConnectionTestResult(
        ok=result.ok,
        status=result.status,
        message=_sanitize_summary(result.message, max_len=400),
        latency_ms=result.latency_ms,
        discovered_models=result.discovered_models or len(model_dicts),
        models=model_dicts,
    )


@router.post("/providers/{provider_id}/test", response_model=ConnectionTestResult, summary="Test a stored AI provider connection")
async def test_provider(
    provider_id: str,
    admin: dict[str, Any] = Depends(_require_admin_with_rate_limit),
) -> ConnectionTestResult:
    actor = _actor_from_admin(admin)
    if not database_module.require_pg_uuid(provider_id):
        raise HTTPException(status_code=404, detail="AI provider not found.")
    try:
        result = model_manager.test_provider_connection(provider_id, actor=actor)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    _mirror_admin_audit(
        admin,
        action="provider.tested",
        target_type="provider",
        target_id=provider_id,
        details={"ok": result.ok, "status": result.status, "latency_ms": result.latency_ms},
    )
    return ConnectionTestResult(
        ok=result.ok,
        status=result.status,
        message=_sanitize_summary(result.message, max_len=400),
        latency_ms=result.latency_ms,
        discovered_models=result.discovered_models,
        models=[],
    )


@router.post("/providers/{provider_id}/refresh-models", response_model=list[ModelSummary], summary="Refresh synced models for a provider")
async def refresh_models(
    provider_id: str,
    admin: dict[str, Any] = Depends(_require_admin_with_rate_limit),
) -> list[ModelSummary]:
    actor = _actor_from_admin(admin)
    if not database_module.require_pg_uuid(provider_id):
        raise HTTPException(status_code=404, detail="AI provider not found.")
    try:
        model_manager.refresh_provider_models(provider_id, actor=actor)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ProviderError as exc:
        raise HTTPException(status_code=502, detail=_sanitize_summary(str(exc), max_len=400)) from exc

    with database_module.database() as conn:
        rows = conn.execute(
            "SELECT * FROM ai.models WHERE provider_id = %s::uuid ORDER BY model_id ASC",
            (provider_id,),
        ).fetchall()

    _mirror_admin_audit(
        admin,
        action="provider.models_refreshed",
        target_type="provider",
        target_id=provider_id,
        details={"models_count": len(rows)},
    )
    return [_row_to_model_summary(row) for row in rows]


@router.get("/providers/{provider_id}/models", response_model=list[ModelSummary], summary="List synced models for a provider")
async def list_provider_models(
    provider_id: str,
    q: str = Query(default="", max_length=120),
    capability: str | None = Query(default=None, max_length=40),
    zdr_only: bool = Query(default=False),
    admin: dict[str, Any] = Depends(_require_admin_with_rate_limit),
) -> list[ModelSummary]:
    with database_module.database() as conn:
        _assert_provider_exists(conn, provider_id)
        rows = conn.execute(
            "SELECT * FROM ai.models WHERE provider_id = %s::uuid ORDER BY model_id ASC",
            (provider_id,),
        ).fetchall()

    models = [_row_to_model_summary(row) for row in rows]
    search = q.strip().lower()
    cap_filter = capability.strip().lower() if capability and capability.strip() else None

    filtered: list[ModelSummary] = []
    for item in models:
        if search and search not in item.model_id.lower() and search not in item.display_name.lower():
            continue
        if zdr_only and item.zdr_eligible is not True:
            continue
        if cap_filter is not None:
            caps_map = item.capabilities_json.model_dump()
            if not caps_map.get(cap_filter):
                continue
        filtered.append(item)
    return filtered


@router.patch(
    "/providers/{provider_id}/models/{model_row_id}",
    response_model=ModelSummary,
    summary="Enable or disable a synced model",
)
async def toggle_provider_model(
    provider_id: str,
    model_row_id: str,
    payload: ModelToggleUpdate,
    admin: dict[str, Any] = Depends(_require_admin_with_rate_limit),
) -> ModelSummary:
    if not database_module.require_pg_uuid(provider_id) or not database_module.require_pg_uuid(model_row_id):
        raise HTTPException(status_code=404, detail="AI model not found.")

    actor = _actor_from_admin(admin)
    with database_module.database() as conn:
        updated = conn.execute(
            """UPDATE ai.models
               SET is_enabled = %s,
                   updated_by = %s,
                   updated_at = NOW()
               WHERE id = %s::uuid AND provider_id = %s::uuid
               RETURNING *""",
            (bool(payload.is_enabled), actor, model_row_id, provider_id),
        ).fetchone()
        if updated is None:
            raise HTTPException(status_code=404, detail="AI model not found.")

        audit_details = {
            "provider_id": provider_id,
            "model_id": str(updated["model_id"]),
            "is_enabled": bool(payload.is_enabled),
        }
        _record_ai_audit(
            conn,
            actor=actor,
            action="model.toggled",
            target_type="model",
            target_id=model_row_id,
            details=audit_details,
        )
        bump_config_version(
            conn,
            actor=actor,
            summary=f"{'Enabled' if payload.is_enabled else 'Disabled'} model {updated['model_id']}",
        )

    get_ai_registry().invalidate()
    _mirror_admin_audit(
        admin,
        action="model.toggled",
        target_type="model",
        target_id=model_row_id,
        details=audit_details,
    )
    return _row_to_model_summary(updated)


@router.get("/settings", response_model=AISettingsPayload, summary="Read global AI control plane settings")
async def get_ai_settings(admin: dict[str, Any] = Depends(_require_admin_with_rate_limit)) -> AISettingsPayload:
    with database_module.database() as conn:
        row = _ensure_settings_row(conn)
    return _row_to_settings_payload(row)


@router.put("/settings", response_model=AISettingsPayload, summary="Update global AI control plane settings")
async def update_ai_settings(
    payload: AISettingsPayload,
    admin: dict[str, Any] = Depends(_require_admin_with_rate_limit),
) -> AISettingsPayload:
    actor = _actor_from_admin(admin)
    fields = payload.model_fields_set

    with database_module.database() as conn:
        current = _ensure_settings_row(conn)
        next_mode = payload.default_routing_mode if "default_routing_mode" in fields else current["default_routing_mode"]
        next_timeout = (
            int(payload.default_timeout_seconds)
            if "default_timeout_seconds" in fields
            else int(current["default_timeout_seconds"])
        )
        next_monthly = (
            payload.monthly_budget_usd
            if "monthly_budget_usd" in fields
            else _to_float_or_none(current.get("monthly_budget_usd"))
        )
        next_daily = (
            payload.daily_budget_usd
            if "daily_budget_usd" in fields
            else _to_float_or_none(current.get("daily_budget_usd"))
        )
        next_zdr = (
            bool(payload.require_zdr_for_cloud)
            if "require_zdr_for_cloud" in fields
            else bool(current["require_zdr_for_cloud"])
        )
        next_deny_train = (
            bool(payload.deny_training_providers)
            if "deny_training_providers" in fields
            else bool(current["deny_training_providers"])
        )
        next_pii = (
            bool(payload.enable_pii_protection)
            if "enable_pii_protection" in fields
            else bool(current["enable_pii_protection"])
        )

        conn.execute(
            """UPDATE ai.settings
               SET default_routing_mode = %s,
                   default_timeout_seconds = %s,
                   monthly_budget_usd = %s,
                   daily_budget_usd = %s,
                   require_zdr_for_cloud = %s,
                   deny_training_providers = %s,
                   enable_pii_protection = %s,
                   updated_by = %s,
                   updated_at = NOW()
               WHERE id = 1""",
            (
                next_mode,
                next_timeout,
                next_monthly,
                next_daily,
                next_zdr,
                next_deny_train,
                next_pii,
                actor,
            ),
        )
        audit_details = {
            "default_routing_mode": next_mode,
            "default_timeout_seconds": next_timeout,
            "monthly_budget_usd": next_monthly,
            "daily_budget_usd": next_daily,
            "require_zdr_for_cloud": next_zdr,
            "deny_training_providers": next_deny_train,
            "enable_pii_protection": next_pii,
        }
        _record_ai_audit(
            conn,
            actor=actor,
            action="settings.updated",
            target_type="settings",
            target_id="1",
            details=audit_details,
        )
        bump_config_version(conn, actor=actor, summary="Updated AI control plane settings")
        updated = _ensure_settings_row(conn)

    get_ai_registry().invalidate()
    _mirror_admin_audit(
        admin,
        action="settings.updated",
        target_type="settings",
        target_id="1",
        details=audit_details,
    )
    return _row_to_settings_payload(updated)


@router.get("/routing-profiles", response_model=list[RoutingProfilePayload], summary="List per-task routing profiles")
async def list_routing_profiles(
    admin: dict[str, Any] = Depends(_require_admin_with_rate_limit),
) -> list[RoutingProfilePayload]:
    with database_module.database() as conn:
        rows = conn.execute("SELECT * FROM ai.routing_profiles ORDER BY task_type ASC").fetchall()
    return [_row_to_routing_profile_payload(row) for row in rows]


@router.put(
    "/routing-profiles/{task_type}",
    response_model=RoutingProfilePayload,
    summary="Update a per-task routing profile",
)
async def update_routing_profile(
    task_type: str,
    payload: RoutingProfileUpdate,
    admin: dict[str, Any] = Depends(_require_admin_with_rate_limit),
) -> RoutingProfilePayload:
    if task_type not in VALID_TASK_TYPES:
        raise HTTPException(status_code=422, detail=f"Invalid task_type '{task_type}'.")
    if payload.task_type is not None and payload.task_type != task_type:
        raise HTTPException(status_code=422, detail="Payload task_type does not match URL task_type.")

    actor = _actor_from_admin(admin)
    fields = payload.model_fields_set

    with database_module.database() as conn:
        existing = conn.execute(
            "SELECT * FROM ai.routing_profiles WHERE task_type = %s",
            (task_type,),
        ).fetchone()

        if "preferred_provider_id" in fields:
            raw_pid = (payload.preferred_provider_id or "").strip()
            pref_pid = raw_pid if raw_pid else None
        else:
            pref_pid = existing.get("preferred_provider_id") if existing else None

        if "preferred_model_id" in fields:
            raw_mid = (payload.preferred_model_id or "").strip()
            pref_mid = raw_mid if raw_mid else None
        else:
            pref_mid = existing.get("preferred_model_id") if existing else None

        if pref_pid is not None:
            _assert_provider_exists(conn, pref_pid)
        if pref_mid is not None:
            if not database_module.require_pg_uuid(pref_mid):
                raise HTTPException(status_code=404, detail="Preferred AI model not found.")
            model_row = conn.execute(
                "SELECT id, provider_id FROM ai.models WHERE id = %s::uuid",
                (pref_mid,),
            ).fetchone()
            if model_row is None:
                raise HTTPException(status_code=404, detail="Preferred AI model not found.")
            if pref_pid is not None and str(model_row["provider_id"]) != pref_pid:
                raise HTTPException(
                    status_code=422,
                    detail="preferred_model_id does not belong to preferred_provider_id.",
                )

        next_category = (
            payload.preferred_category
            if "preferred_category" in fields
            else (existing["preferred_category"] if existing else "auto")
        )
        next_paid = (
            bool(payload.allow_paid_fallback)
            if "allow_paid_fallback" in fields
            else (bool(existing["allow_paid_fallback"]) if existing else False)
        )
        next_retries = (
            int(payload.max_retries)
            if "max_retries" in fields
            else (int(existing["max_retries"]) if existing else 2)
        )
        next_pii = (
            payload.pii_mode
            if "pii_mode" in fields
            else (str(existing["pii_mode"]) if existing else "redact_sensitive")
        )
        next_validation = (
            bool(payload.require_output_validation)
            if "require_output_validation" in fields
            else (bool(existing["require_output_validation"]) if existing else False)
        )
        next_active = (
            bool(payload.is_active)
            if "is_active" in fields
            else (bool(existing["is_active"]) if existing else True)
        )

        updated = conn.execute(
            """INSERT INTO ai.routing_profiles (
                   task_type, preferred_category, preferred_provider_id, preferred_model_id,
                   allow_paid_fallback, max_retries, pii_mode, require_output_validation,
                   is_active, created_by, updated_by
               )
               VALUES (%s, %s, %s::uuid, %s::uuid, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (task_type) DO UPDATE SET
                   preferred_category = excluded.preferred_category,
                   preferred_provider_id = excluded.preferred_provider_id,
                   preferred_model_id = excluded.preferred_model_id,
                   allow_paid_fallback = excluded.allow_paid_fallback,
                   max_retries = excluded.max_retries,
                   pii_mode = excluded.pii_mode,
                   require_output_validation = excluded.require_output_validation,
                   is_active = excluded.is_active,
                   updated_by = excluded.updated_by,
                   updated_at = NOW()
               RETURNING *""",
            (
                task_type,
                next_category,
                pref_pid,
                pref_mid,
                next_paid,
                next_retries,
                next_pii,
                next_validation,
                next_active,
                actor,
                actor,
            ),
        ).fetchone()
        assert updated is not None

        audit_details = {
            "task_type": task_type,
            "preferred_category": next_category,
            "preferred_provider_id": pref_pid,
            "preferred_model_id": pref_mid,
            "allow_paid_fallback": next_paid,
            "max_retries": next_retries,
            "pii_mode": next_pii,
            "require_output_validation": next_validation,
            "is_active": next_active,
        }
        _record_ai_audit(
            conn,
            actor=actor,
            action="routing_profile.updated",
            target_type="routing_profile",
            target_id=task_type,
            details=audit_details,
        )
        bump_config_version(conn, actor=actor, summary=f"Updated routing profile {task_type}")

    get_ai_registry().invalidate()
    _mirror_admin_audit(
        admin,
        action="routing_profile.updated",
        target_type="routing_profile",
        target_id=task_type,
        details=audit_details,
    )
    return _row_to_routing_profile_payload(updated)


@router.get("/guardrails", response_model=list[GuardrailPayload], summary="List AI guardrail policies")
async def list_guardrails(
    admin: dict[str, Any] = Depends(_require_admin_with_rate_limit),
) -> list[GuardrailPayload]:
    with database_module.database() as conn:
        rows = conn.execute("SELECT * FROM ai.guardrails ORDER BY scope ASC, policy_key ASC").fetchall()
    return [_row_to_guardrail_payload(row) for row in rows]


@router.put(
    "/guardrails",
    response_model=GuardrailPayload | list[GuardrailPayload],
    summary="Update one or more AI guardrail policies",
)
async def update_guardrails(
    payload: GuardrailPayload | list[GuardrailPayload],
    admin: dict[str, Any] = Depends(_require_admin_with_rate_limit),
) -> GuardrailPayload | list[GuardrailPayload]:
    is_single = isinstance(payload, GuardrailPayload)
    items = [payload] if isinstance(payload, GuardrailPayload) else payload
    if not items:
        raise HTTPException(status_code=422, detail="At least one guardrail policy must be provided.")

    actor = _actor_from_admin(admin)
    updated_rows: list[GuardrailPayload] = []

    with database_module.database() as conn:
        for item in items:
            policy_key = item.policy_key.strip()
            if not policy_key:
                raise HTTPException(status_code=422, detail="Guardrail policy_key cannot be blank.")
            row = conn.execute(
                """INSERT INTO ai.guardrails (
                       policy_key, scope, config_json, is_enabled, created_by, updated_by
                   )
                   VALUES (%s, %s, %s::jsonb, %s, %s, %s)
                   ON CONFLICT (policy_key) DO UPDATE SET
                       scope = excluded.scope,
                       config_json = excluded.config_json,
                       is_enabled = excluded.is_enabled,
                       updated_by = excluded.updated_by,
                       updated_at = NOW()
                   RETURNING *""",
                (
                    policy_key,
                    item.scope,
                    json.dumps(item.config_json or {}),
                    bool(item.is_enabled),
                    actor,
                    actor,
                ),
            ).fetchone()
            assert row is not None
            updated_rows.append(_row_to_guardrail_payload(row))

        policy_keys = [r.policy_key for r in updated_rows]
        audit_details = {"policy_keys": policy_keys}
        _record_ai_audit(
            conn,
            actor=actor,
            action="guardrails.updated",
            target_type="guardrail",
            target_id=",".join(policy_keys),
            details=audit_details,
        )
        bump_config_version(conn, actor=actor, summary=f"Updated guardrails: {', '.join(policy_keys)}")

    get_ai_registry().invalidate()
    _mirror_admin_audit(
        admin,
        action="guardrails.updated",
        target_type="guardrail",
        target_id=",".join(policy_keys),
        details=audit_details,
    )
    return updated_rows[0] if is_single else updated_rows


@router.get("/versions", response_model=list[ConfigVersionSummary], summary="List AI configuration versions")
async def list_config_versions(
    limit: int = Query(default=50, ge=1, le=200),
    include_snapshot: bool = Query(default=False),
    admin: dict[str, Any] = Depends(_require_admin_with_rate_limit),
) -> list[ConfigVersionSummary]:
    with database_module.database() as conn:
        rows = conn.execute(
            """SELECT version_number, summary, created_by, created_at, snapshot_json
               FROM ai.config_versions
               ORDER BY version_number DESC
               LIMIT %s""",
            (limit,),
        ).fetchall()

    versions: list[ConfigVersionSummary] = []
    for row in rows:
        snap: dict[str, Any] | None = None
        if include_snapshot:
            parsed = database_module.parse_json_field(row.get("snapshot_json"), {})
            if isinstance(parsed, dict):
                snap = _sanitize_audit_value(parsed)
        versions.append(
            ConfigVersionSummary(
                version_number=int(row["version_number"]),
                summary=str(row.get("summary") or ""),
                created_by=str(row.get("created_by") or "system"),
                created_at=row.get("created_at"),
                snapshot_json=snap,
            )
        )
    return versions


@router.post("/versions/{version_number}/rollback", summary="Rollback AI configuration to a prior version")
async def rollback_config_version(
    version_number: int,
    admin: dict[str, Any] = Depends(_require_admin_with_rate_limit),
) -> dict[str, Any]:
    actor = _actor_from_admin(admin)
    try:
        new_version = rollback_to_version(version_number, actor=actor)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    _mirror_admin_audit(
        admin,
        action="config_version.rollback",
        target_type="config_version",
        target_id=str(version_number),
        details={"restored_from": version_number, "new_version": new_version},
    )
    return {"rolled_back_to": version_number, "config_version": new_version}


@router.get("/analytics", response_model=AIAnalyticsResponse, summary="Get aggregated AI telemetry and cost analytics")
async def get_ai_analytics(
    window: Literal["24h", "7d", "30d"] = Query(default="24h"),
    admin: dict[str, Any] = Depends(_require_admin_with_rate_limit),
) -> AIAnalyticsResponse:
    since_ts = datetime.now(timezone.utc) - _WINDOW_DELTAS[window]

    with database_module.database() as conn:
        totals_row = conn.execute(
            """SELECT
                   COUNT(*) AS total_requests,
                   COALESCE(SUM(CASE
                       WHEN COALESCE(p.category, CASE WHEN u.provider_type IN ('ollama', 'lmstudio', 'vllm', 'custom_local') THEN 'local' ELSE 'cloud' END) = 'local'
                       THEN 1 ELSE 0 END), 0) AS local_requests,
                   COALESCE(SUM(CASE
                       WHEN COALESCE(p.category, CASE WHEN u.provider_type IN ('ollama', 'lmstudio', 'vllm', 'custom_local') THEN 'local' ELSE 'cloud' END) = 'cloud'
                       THEN 1 ELSE 0 END), 0) AS cloud_requests,
                   COALESCE(SUM(CASE WHEN u.is_free THEN 1 ELSE 0 END), 0) AS free_requests,
                   COALESCE(SUM(CASE WHEN NOT u.is_free THEN 1 ELSE 0 END), 0) AS paid_requests,
                   COALESCE(SUM(CASE WHEN NOT u.success THEN 1 ELSE 0 END), 0) AS failed_requests,
                   COALESCE(SUM(u.input_tokens), 0) AS total_input_tokens,
                   COALESCE(SUM(u.output_tokens), 0) AS total_output_tokens,
                   COALESCE(AVG(u.latency_ms), 0) AS avg_latency_ms
               FROM ai.usage_logs u
               LEFT JOIN ai.providers p ON p.id = u.provider_id
               WHERE u.created_at >= %s""",
            (since_ts,),
        ).fetchone() or {}

        cost_row = conn.execute(
            """SELECT
                   COALESCE(SUM(estimated_cost_usd), 0) AS estimated_cost_usd,
                   COALESCE(SUM(COALESCE(reported_cost_usd, 0)), 0) AS reported_cost_usd,
                   COALESCE(SUM(COALESCE(reported_cost_usd, estimated_cost_usd, 0)), 0) AS total_cost_usd
               FROM ai.cost_logs
               WHERE created_at >= %s""",
            (since_ts,),
        ).fetchone() or {}

        by_model_rows = conn.execute(
            """SELECT
                   u.resolved_model,
                   u.provider_type,
                   u.is_free,
                   COUNT(*) AS requests,
                   COALESCE(SUM(u.input_tokens), 0) AS input_tokens,
                   COALESCE(SUM(u.output_tokens), 0) AS output_tokens,
                   COALESCE(SUM(COALESCE(c.total_usd, 0)), 0) AS cost_usd,
                   COALESCE(AVG(u.latency_ms), 0) AS avg_latency_ms,
                   COALESCE(SUM(CASE WHEN NOT u.success THEN 1 ELSE 0 END), 0) AS failures
               FROM ai.usage_logs u
               LEFT JOIN (
                   SELECT usage_log_id,
                          SUM(COALESCE(reported_cost_usd, estimated_cost_usd, 0)) AS total_usd
                   FROM ai.cost_logs
                   GROUP BY usage_log_id
               ) c ON c.usage_log_id = u.id
               WHERE u.created_at >= %s
               GROUP BY u.resolved_model, u.provider_type, u.is_free
               ORDER BY requests DESC, u.resolved_model ASC""",
            (since_ts,),
        ).fetchall()

        failure_rows = conn.execute(
            """SELECT f.id, f.provider_id, COALESCE(p.name, '') AS provider_name,
                      COALESCE(p.provider_type, '') AS provider_type,
                      f.model_id, f.task_type, f.failure_kind, f.error_summary, f.created_at
               FROM ai.model_failures f
               LEFT JOIN ai.providers p ON p.id = f.provider_id
               WHERE f.created_at >= %s
               ORDER BY f.created_at DESC
               LIMIT 25""",
            (since_ts,),
        ).fetchall()

        fallback_usage_failures: list[dict[str, Any]] = []
        if not failure_rows:
            fallback_usage_failures = conn.execute(
                """SELECT u.id, u.provider_id, COALESCE(p.name, '') AS provider_name,
                          u.provider_type, u.resolved_model AS model_id,
                          u.task_type, COALESCE(u.error_code, 'unknown') AS failure_kind,
                          COALESCE(u.error_message, '') AS error_summary, u.created_at
                   FROM ai.usage_logs u
                   LEFT JOIN ai.providers p ON p.id = u.provider_id
                   WHERE u.created_at >= %s AND u.success = FALSE
                   ORDER BY u.created_at DESC
                   LIMIT 25""",
                (since_ts,),
            ).fetchall()

    total_requests = int(totals_row.get("total_requests") or 0)
    failed_requests = int(totals_row.get("failed_requests") or 0)
    total_input = int(totals_row.get("total_input_tokens") or 0)
    total_output = int(totals_row.get("total_output_tokens") or 0)

    by_model: list[dict[str, Any]] = []
    for row in by_model_rows:
        in_tok = int(row.get("input_tokens") or 0)
        out_tok = int(row.get("output_tokens") or 0)
        by_model.append(
            {
                "resolved_model": str(row.get("resolved_model") or ""),
                "provider_type": str(row.get("provider_type") or ""),
                "is_free": bool(row.get("is_free", False)),
                "requests": int(row.get("requests") or 0),
                "input_tokens": in_tok,
                "output_tokens": out_tok,
                "tokens": in_tok + out_tok,
                "cost_usd": round(_to_float(row.get("cost_usd")), 6),
                "avg_latency_ms": round(_to_float(row.get("avg_latency_ms")), 2),
                "failures": int(row.get("failures") or 0),
            }
        )

    raw_failures = failure_rows if failure_rows else fallback_usage_failures
    recent_failures = [
        {
            "id": row["id"],
            "provider_id": row.get("provider_id"),
            "provider_name": str(row.get("provider_name") or ""),
            "provider_type": str(row.get("provider_type") or ""),
            "model_id": str(row.get("model_id") or ""),
            "task_type": str(row.get("task_type") or ""),
            "failure_kind": str(row.get("failure_kind") or "unknown"),
            "error_summary": _sanitize_summary(row.get("error_summary"), max_len=240),
            "created_at": row.get("created_at"),
        }
        for row in raw_failures
    ]

    return AIAnalyticsResponse(
        window=window,
        total_requests=total_requests,
        local_requests=int(totals_row.get("local_requests") or 0),
        cloud_requests=int(totals_row.get("cloud_requests") or 0),
        free_requests=int(totals_row.get("free_requests") or 0),
        paid_requests=int(totals_row.get("paid_requests") or 0),
        failed_requests=failed_requests,
        failure_rate=round(failed_requests / total_requests, 4) if total_requests > 0 else 0.0,
        total_input_tokens=total_input,
        total_output_tokens=total_output,
        total_tokens=total_input + total_output,
        estimated_cost_usd=round(_to_float(cost_row.get("estimated_cost_usd")), 6),
        reported_cost_usd=round(_to_float(cost_row.get("reported_cost_usd")), 6),
        total_cost_usd=round(_to_float(cost_row.get("total_cost_usd")), 6),
        avg_latency_ms=round(_to_float(totals_row.get("avg_latency_ms")), 2),
        by_model=by_model,
        recent_failures=recent_failures,
    )
