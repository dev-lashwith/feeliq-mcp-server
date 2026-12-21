from __future__ import annotations

from datetime import datetime, timezone
import json
from typing import Any, Literal
from urllib.parse import urlparse

import httpx

from ...core import database as database_module
from ..providers.base import (
    AIProvider,
    ConnectionTestResult,
    ModelDescriptor,
    ProviderError,
)
from ..providers.factory import build_provider
from ..services.crypto import sanitize_secret_text
from .registry import (
    ProviderRecord,
    _row_to_provider,
    bump_config_version,
    get_ai_registry,
)


def _normalize_base_url(url: str) -> str:
    cleaned = (url or "").strip()
    if not cleaned:
        return ""
    parsed = urlparse(cleaned)
    if parsed.scheme and parsed.netloc:
        return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}{parsed.path.rstrip('/')}"
    return cleaned.rstrip("/")


def _load_provider_record(conn: Any, provider_id: str) -> ProviderRecord:
    if not database_module.is_valid_uuid(provider_id):
        raise ValueError(f"Invalid provider_id UUID: {provider_id!r}")
    row = conn.execute(
        "SELECT * FROM ai.providers WHERE id = %s::uuid",
        (provider_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"AI provider {provider_id!r} not found.")
    return _row_to_provider(row)


def _prioritized_zdr_candidates(
    descriptors: list[ModelDescriptor],
    selected_model: str,
) -> list[ModelDescriptor]:
    def _rank(desc: ModelDescriptor) -> tuple[int, str]:
        mid = desc.model_id
        if selected_model and mid == selected_model:
            return (0, mid)
        if mid == "openrouter/free" or mid.endswith(":free"):
            return (1, mid)
        if desc.capabilities.get("vision") or desc.capabilities.get("pdf"):
            return (2, mid)
        return (3, mid)

    pending = [d for d in descriptors if d.zdr_eligible is None]
    pending.sort(key=_rank)
    return pending


def _apply_zdr_checks(
    adapter: AIProvider,
    record: ProviderRecord,
    descriptors: list[ModelDescriptor],
    *,
    check_zdr: bool,
    max_zdr_checks: int,
) -> set[str]:
    """Run ZDR checks where applicable and return model_ids whose privacy was checked."""
    checked_ids: set[str] = set()
    if not check_zdr:
        return checked_ids

    if record.category == "local":
        for desc in descriptors:
            if desc.zdr_eligible is None:
                desc.zdr_eligible = True
            checked_ids.add(desc.model_id)
        return checked_ids

    check_fn = getattr(adapter, "check_model_zdr", None)
    if callable(check_fn):
        for desc in _prioritized_zdr_candidates(descriptors, record.selected_model)[: max(0, max_zdr_checks)]:
            result = check_fn(desc.model_id)
            if isinstance(result, bool):
                desc.zdr_eligible = result
                checked_ids.add(desc.model_id)
            elif desc.zdr_eligible is not None:
                checked_ids.add(desc.model_id)

    for desc in descriptors:
        if desc.zdr_eligible is not None:
            checked_ids.add(desc.model_id)

    return checked_ids


def probe_provider(
    provider_or_type: ProviderRecord | str,
    *,
    category: Literal["local", "cloud"] | None = None,
    base_url: str = "",
    api_key: str | None = None,
    provider_id: str | None = None,
    selected_model: str = "",
    extra_headers_json: dict[str, str] | None = None,
    settings_json: dict[str, Any] | None = None,
    transport: httpx.BaseTransport | None = None,
    check_zdr: bool = False,
    max_zdr_checks: int = 25,
) -> tuple[ConnectionTestResult, list[ModelDescriptor]]:
    """Test connectivity and discover models for an unsaved or existing provider config."""
    resolved_key = api_key or ""
    if isinstance(provider_or_type, ProviderRecord):
        record = provider_or_type
        if api_key is None:
            resolved_key = record.decrypt_api_key()
    else:
        existing: ProviderRecord | None = None
        if provider_id and database_module.is_valid_uuid(provider_id):
            with database_module.database() as conn:
                row = conn.execute(
                    "SELECT * FROM ai.providers WHERE id = %s::uuid",
                    (provider_id,),
                ).fetchone()
                if row is not None:
                    existing = _row_to_provider(row)

        if existing is not None:
            has_explicit_key = api_key is not None and bool(api_key.strip())
            if (
                not has_explicit_key
                and existing.has_api_key
                and base_url.strip()
                and _normalize_base_url(base_url) != _normalize_base_url(existing.base_url)
            ):
                raise ValueError(
                    "Supply api_key explicitly when probing a custom base_url different from the saved provider."
                )
            if api_key is None:
                resolved_key = existing.decrypt_api_key()

        resolved_category: Literal["local", "cloud"] = (
            category
            if category in ("local", "cloud")
            else (
                existing.category
                if existing is not None
                else (
                    "local"
                    if provider_or_type in {"ollama", "lmstudio", "vllm", "custom_local"}
                    else "cloud"
                )
            )
        )
        record = ProviderRecord(
            id=provider_id or (existing.id if existing else "probe"),
            name=existing.name if existing else f"probe-{provider_or_type}",
            provider_type=provider_or_type,
            category=resolved_category,
            base_url=base_url or (existing.base_url if existing else ""),
            encrypted_api_key=existing.encrypted_api_key if existing else None,
            key_hint=existing.key_hint if existing else "",
            selected_model=selected_model or (existing.selected_model if existing else ""),
            extra_headers_json=(
                extra_headers_json
                if extra_headers_json is not None
                else (dict(existing.extra_headers_json) if existing else {})
            ),
            settings_json=(
                settings_json
                if settings_json is not None
                else (dict(existing.settings_json) if existing else {})
            ),
        )

    adapter = build_provider(record, decrypted_key=resolved_key, transport=transport)
    conn_result = adapter.test_connection()
    if not conn_result.ok:
        return (
            ConnectionTestResult(
                ok=False,
                status=conn_result.status,
                message=sanitize_secret_text(conn_result.message, max_len=300),
                latency_ms=conn_result.latency_ms,
                discovered_models=conn_result.discovered_models,
            ),
            [],
        )

    if conn_result.models is not None:
        models = list(conn_result.models)
    else:
        try:
            models = adapter.list_models()
        except ProviderError as exc:
            return (
                ConnectionTestResult(
                    ok=False,
                    status="error",
                    message=sanitize_secret_text(str(exc), max_len=300),
                    latency_ms=conn_result.latency_ms,
                    discovered_models=0,
                ),
                [],
            )

    if check_zdr and models:
        _apply_zdr_checks(
            adapter,
            record,
            models,
            check_zdr=True,
            max_zdr_checks=max_zdr_checks,
        )

    if models and conn_result.discovered_models == 0:
        conn_result = ConnectionTestResult(
            ok=conn_result.ok,
            status=conn_result.status,
            message=conn_result.message,
            latency_ms=conn_result.latency_ms,
            discovered_models=len(models),
        )
    return conn_result, models


def test_provider_connection(
    provider_id: str,
    actor: str = "admin",
    *,
    transport: httpx.BaseTransport | None = None,
) -> ConnectionTestResult:
    """Test a stored provider's connection and persist its status + `last_tested_at`."""
    with database_module.database() as conn:
        record = _load_provider_record(conn, provider_id)
        decrypted_key = record.decrypt_api_key()

    adapter = build_provider(record, decrypted_key=decrypted_key, transport=transport)
    result = adapter.test_connection()
    new_status = "connected" if result.ok else "error"
    safe_message = sanitize_secret_text(result.message, max_len=500)
    last_error = None if result.ok else (safe_message or "Connection test failed")

    with database_module.database() as conn:
        conn.execute(
            """UPDATE ai.providers
               SET status = %s,
                   last_error = %s,
                   last_tested_at = NOW(),
                   updated_by = %s,
                   updated_at = NOW()
               WHERE id = %s::uuid""",
            (new_status, last_error, actor, record.id),
        )
        conn.execute(
            """INSERT INTO ai.audit_logs (
                   actor, action, target_type, target_id, details_json, created_by, updated_by
               )
               VALUES (%s, 'provider.test_connection', 'provider', %s, %s::jsonb, %s, %s)""",
            (
                actor,
                record.id,
                json.dumps(
                    {
                        "ok": result.ok,
                        "status": new_status,
                        "latency_ms": result.latency_ms,
                        "discovered_models": result.discovered_models,
                    }
                ),
                actor,
                actor,
            ),
        )
        bump_config_version(
            conn,
            actor=actor,
            summary=f"Tested provider {record.name}: {new_status}",
        )

    get_ai_registry().invalidate()
    return ConnectionTestResult(
        ok=result.ok,
        status=result.status,
        message=safe_message,
        latency_ms=result.latency_ms,
        discovered_models=result.discovered_models,
    )


def refresh_provider_models(
    provider_id: str,
    actor: str = "admin",
    *,
    check_zdr: bool = True,
    max_zdr_checks: int = 50,
    transport: httpx.BaseTransport | None = None,
) -> list[ModelDescriptor]:
    """Fetch models, pricing, capabilities, and ZDR flags for `provider_id` and sync `ai.models`."""
    with database_module.database() as conn:
        record = _load_provider_record(conn, provider_id)
        decrypted_key = record.decrypt_api_key()

    adapter = build_provider(record, decrypted_key=decrypted_key, transport=transport)
    try:
        descriptors = adapter.list_models()
    except ProviderError as exc:
        safe_error = sanitize_secret_text(str(exc), max_len=500)
        with database_module.database() as conn:
            conn.execute(
                """UPDATE ai.providers
                   SET status = 'error',
                       last_error = %s,
                       last_tested_at = NOW(),
                       updated_by = %s,
                       updated_at = NOW()
                   WHERE id = %s::uuid""",
                (safe_error, actor, record.id),
            )
            bump_config_version(
                conn,
                actor=actor,
                summary=f"Model refresh failed for {record.name}",
            )
        get_ai_registry().invalidate()
        raise

    checked_ids = _apply_zdr_checks(
        adapter,
        record,
        descriptors,
        check_zdr=check_zdr,
        max_zdr_checks=max_zdr_checks,
    )
    checked_at = datetime.now(timezone.utc)

    with database_module.database() as conn:
        for desc in descriptors:
            privacy_ts = checked_at if desc.model_id in checked_ids else None
            conn.execute(
                """INSERT INTO ai.models (
                       provider_id, model_id, display_name,
                       capabilities_json, context_length, pricing_json,
                       zdr_eligible, privacy_checked_at,
                       is_enabled, created_by, updated_by
                   )
                   VALUES (
                       %s::uuid, %s, %s,
                       %s::jsonb, %s, %s::jsonb,
                       %s, %s,
                       TRUE, %s, %s
                   )
                   ON CONFLICT (provider_id, model_id) DO UPDATE SET
                       display_name = excluded.display_name,
                       capabilities_json = excluded.capabilities_json,
                       context_length = excluded.context_length,
                       pricing_json = excluded.pricing_json,
                       zdr_eligible = COALESCE(excluded.zdr_eligible, ai.models.zdr_eligible),
                       privacy_checked_at = COALESCE(excluded.privacy_checked_at, ai.models.privacy_checked_at),
                       updated_by = excluded.updated_by,
                       updated_at = NOW()""",
                (
                    record.id,
                    desc.model_id,
                    desc.display_name or desc.model_id,
                    json.dumps(desc.capabilities),
                    desc.context_length,
                    json.dumps(desc.pricing),
                    desc.zdr_eligible,
                    privacy_ts,
                    actor,
                    actor,
                ),
            )

        conn.execute(
            """UPDATE ai.providers
               SET status = 'connected',
                   last_error = NULL,
                   last_tested_at = NOW(),
                   updated_by = %s,
                   updated_at = NOW()
               WHERE id = %s::uuid""",
            (actor, record.id),
        )
        conn.execute(
            """INSERT INTO ai.audit_logs (
                   actor, action, target_type, target_id, details_json, created_by, updated_by
               )
               VALUES (%s, 'provider.refresh_models', 'provider', %s, %s::jsonb, %s, %s)""",
            (
                actor,
                record.id,
                json.dumps(
                    {
                        "discovered_models": len(descriptors),
                        "zdr_checked": len(checked_ids),
                    }
                ),
                actor,
                actor,
            ),
        )
        bump_config_version(
            conn,
            actor=actor,
            summary=f"Refreshed {len(descriptors)} models for {record.name}",
        )

    get_ai_registry().invalidate()
    return descriptors
