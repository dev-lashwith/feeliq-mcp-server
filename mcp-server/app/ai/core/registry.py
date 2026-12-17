from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
import json
import threading
import time
from typing import Any, Literal, cast

from ...core import config as core_config
from ...core import database as database_module
from ..services.crypto import decrypt_secret, encrypt_secret, mask_secret_hint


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


def _to_json_safe(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {str(k): _to_json_safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_to_json_safe(v) for v in value]
    return value


@dataclass(slots=True)
class ProviderRecord:
    """In-memory representation of an `ai.providers` row."""

    id: str
    name: str
    provider_type: str
    category: Literal["local", "cloud"]
    base_url: str = ""
    encrypted_api_key: str | None = field(default=None, repr=False)
    key_hint: str = ""
    selected_model: str = ""
    extra_headers_json: dict[str, str] = field(default_factory=dict)
    settings_json: dict[str, Any] = field(default_factory=dict)
    zdr_attested: bool = False
    no_training_attested: bool = False
    privacy_notes: str = ""
    attested_by: str | None = None
    attested_at: str | None = None
    is_active: bool = True
    is_default: bool = False
    priority: int = 100
    status: str = "untested"
    last_error: str | None = None
    last_tested_at: str | None = None
    created_by: str = "system"
    updated_by: str = "system"
    created_at: str | None = None
    updated_at: str | None = None

    @property
    def has_api_key(self) -> bool:
        return bool(self.encrypted_api_key)

    def decrypt_api_key(self) -> str:
        """Decrypt the stored provider API key on demand."""
        if not self.encrypted_api_key:
            return ""
        return decrypt_secret(self.encrypted_api_key)


@dataclass(slots=True)
class ModelRecord:
    """In-memory representation of an `ai.models` row."""

    id: str
    provider_id: str
    model_id: str
    display_name: str = ""
    capabilities: dict[str, bool] = field(default_factory=dict)
    context_length: int | None = None
    pricing: dict[str, Any] = field(default_factory=dict)
    zdr_eligible: bool | None = None
    privacy_checked_at: str | None = None
    is_enabled: bool = True
    created_by: str = "system"
    updated_by: str = "system"


@dataclass(slots=True)
class AISettingsRecord:
    """In-memory representation of the singleton `ai.settings` row (`id = 1`)."""

    config_version: int = 1
    default_routing_mode: str = "auto"
    default_timeout_seconds: int = 120
    monthly_budget_usd: float | None = None
    daily_budget_usd: float | None = None
    require_zdr_for_cloud: bool = True
    deny_training_providers: bool = True
    enable_pii_protection: bool = True
    updated_by: str = "system"
    updated_at: str | None = None


@dataclass(slots=True)
class RoutingProfileRecord:
    """In-memory representation of an `ai.routing_profiles` row."""

    task_type: str
    preferred_category: str = "auto"
    preferred_provider_id: str | None = None
    preferred_model_id: str | None = None
    allow_paid_fallback: bool = False
    max_retries: int = 2
    pii_mode: str = "redact_sensitive"
    require_output_validation: bool = False
    is_active: bool = True


@dataclass(slots=True)
class GuardrailRecord:
    """In-memory representation of an `ai.guardrails` row."""

    policy_key: str
    scope: str
    config: dict[str, Any] = field(default_factory=dict)
    is_enabled: bool = True


@dataclass(slots=True)
class RegistrySnapshot:
    """Consistent, immutable-by-convention AI configuration snapshot keyed by config_version."""

    config_version: int
    settings: AISettingsRecord
    providers: list[ProviderRecord]
    providers_by_id: dict[str, ProviderRecord]
    models: list[ModelRecord]
    models_by_provider: dict[str, list[ModelRecord]]
    routing_profiles: dict[str, RoutingProfileRecord]
    guardrails: dict[str, GuardrailRecord]
    loaded_at: float


def _ensure_settings_row(conn: Any) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM ai.settings WHERE id = 1").fetchone()
    if row is None:
        conn.execute(
            """INSERT INTO ai.settings (
                   id, config_version, default_routing_mode, default_timeout_seconds,
                   require_zdr_for_cloud, deny_training_providers, enable_pii_protection,
                   created_by, updated_by
               )
               VALUES (1, 1, 'auto', 120, TRUE, TRUE, TRUE, 'system', 'system')
               ON CONFLICT (id) DO NOTHING"""
        )
        row = conn.execute("SELECT * FROM ai.settings WHERE id = 1").fetchone()
    if row is None:
        raise RuntimeError("Failed to initialize singleton ai.settings row.")
    return row


def _row_to_settings(row: dict[str, Any]) -> AISettingsRecord:
    return AISettingsRecord(
        config_version=int(row["config_version"]),
        default_routing_mode=str(row["default_routing_mode"]),
        default_timeout_seconds=int(row["default_timeout_seconds"]),
        monthly_budget_usd=_to_float_or_none(row.get("monthly_budget_usd")),
        daily_budget_usd=_to_float_or_none(row.get("daily_budget_usd")),
        require_zdr_for_cloud=bool(row["require_zdr_for_cloud"]),
        deny_training_providers=bool(row["deny_training_providers"]),
        enable_pii_protection=bool(row["enable_pii_protection"]),
        updated_by=str(row.get("updated_by") or "system"),
        updated_at=row.get("updated_at"),
    )


def _row_to_provider(row: dict[str, Any]) -> ProviderRecord:
    raw_headers = database_module.parse_json_field(row.get("extra_headers_json"), {})
    headers = {str(k): str(v) for k, v in raw_headers.items()} if isinstance(raw_headers, dict) else {}
    raw_settings = database_module.parse_json_field(row.get("settings_json"), {})
    settings = dict(raw_settings) if isinstance(raw_settings, dict) else {}
    category = "local" if str(row.get("category")) == "local" else "cloud"
    return ProviderRecord(
        id=str(row["id"]),
        name=str(row["name"]),
        provider_type=str(row["provider_type"]),
        category=cast(Literal["local", "cloud"], category),
        base_url=str(row.get("base_url") or ""),
        encrypted_api_key=row.get("encrypted_api_key"),
        key_hint=str(row.get("key_hint") or ""),
        selected_model=str(row.get("selected_model") or ""),
        extra_headers_json=headers,
        settings_json=settings,
        zdr_attested=bool(row.get("zdr_attested", False)),
        no_training_attested=bool(row.get("no_training_attested", False)),
        privacy_notes=str(row.get("privacy_notes") or ""),
        attested_by=row.get("attested_by"),
        attested_at=row.get("attested_at"),
        is_active=bool(row.get("is_active", True)),
        is_default=bool(row.get("is_default", False)),
        priority=int(row.get("priority", 100)),
        status=str(row.get("status") or "untested"),
        last_error=row.get("last_error"),
        last_tested_at=row.get("last_tested_at"),
        created_by=str(row.get("created_by") or "system"),
        updated_by=str(row.get("updated_by") or "system"),
        created_at=row.get("created_at"),
        updated_at=row.get("updated_at"),
    )


def _row_to_model(row: dict[str, Any]) -> ModelRecord:
    raw_caps = database_module.parse_json_field(row.get("capabilities_json"), {})
    caps = {str(k): bool(v) for k, v in raw_caps.items()} if isinstance(raw_caps, dict) else {}
    raw_pricing = database_module.parse_json_field(row.get("pricing_json"), {})
    pricing = dict(raw_pricing) if isinstance(raw_pricing, dict) else {}
    ctx = row.get("context_length")
    return ModelRecord(
        id=str(row["id"]),
        provider_id=str(row["provider_id"]),
        model_id=str(row["model_id"]),
        display_name=str(row.get("display_name") or ""),
        capabilities=caps,
        context_length=int(ctx) if isinstance(ctx, (int, float)) else None,
        pricing=pricing,
        zdr_eligible=row.get("zdr_eligible") if isinstance(row.get("zdr_eligible"), bool) else None,
        privacy_checked_at=row.get("privacy_checked_at"),
        is_enabled=bool(row.get("is_enabled", True)),
        created_by=str(row.get("created_by") or "system"),
        updated_by=str(row.get("updated_by") or "system"),
    )


class AIRegistry:
    """Thread-safe cross-container registry cache invalidated via `ai.settings.config_version`."""

    def __init__(self, *, version_check_ttl_seconds: float = 0.0) -> None:
        self._lock = threading.RLock()
        self._snapshot: RegistrySnapshot | None = None
        self._last_version_check: float = 0.0
        self._version_check_ttl_seconds = max(0.0, float(version_check_ttl_seconds))

    def invalidate(self) -> None:
        """Drop the cached snapshot so the next `get_snapshot()` reloads from PostgreSQL."""
        with self._lock:
            self._snapshot = None
            self._last_version_check = 0.0

    def _fetch_current_version(self, conn: Any) -> int:
        row = conn.execute("SELECT config_version FROM ai.settings WHERE id = 1").fetchone()
        if row is None:
            row = _ensure_settings_row(conn)
        return int(row["config_version"])

    def _load_snapshot_from_conn(self, conn: Any) -> RegistrySnapshot:
        settings_row = _ensure_settings_row(conn)
        settings = _row_to_settings(settings_row)

        provider_rows = conn.execute(
            """SELECT * FROM ai.providers
               ORDER BY priority ASC, created_at ASC, name ASC"""
        ).fetchall()
        providers = [_row_to_provider(row) for row in provider_rows]
        providers_by_id = {p.id: p for p in providers}

        model_rows = conn.execute(
            """SELECT * FROM ai.models
               ORDER BY model_id ASC"""
        ).fetchall()
        models = [_row_to_model(row) for row in model_rows]
        models_by_provider: dict[str, list[ModelRecord]] = {}
        for model in models:
            models_by_provider.setdefault(model.provider_id, []).append(model)

        profile_rows = conn.execute(
            """SELECT * FROM ai.routing_profiles
               ORDER BY task_type ASC"""
        ).fetchall()
        routing_profiles: dict[str, RoutingProfileRecord] = {}
        for row in profile_rows:
            task_type = str(row["task_type"])
            routing_profiles[task_type] = RoutingProfileRecord(
                task_type=task_type,
                preferred_category=str(row.get("preferred_category") or "auto"),
                preferred_provider_id=row.get("preferred_provider_id"),
                preferred_model_id=row.get("preferred_model_id"),
                allow_paid_fallback=bool(row.get("allow_paid_fallback", False)),
                max_retries=int(row.get("max_retries", 2)),
                pii_mode=str(row.get("pii_mode") or "redact_sensitive"),
                require_output_validation=bool(row.get("require_output_validation", False)),
                is_active=bool(row.get("is_active", True)),
            )

        guardrail_rows = conn.execute(
            """SELECT * FROM ai.guardrails
               ORDER BY policy_key ASC"""
        ).fetchall()
        guardrails: dict[str, GuardrailRecord] = {}
        for row in guardrail_rows:
            policy_key = str(row["policy_key"])
            raw_cfg = database_module.parse_json_field(row.get("config_json"), {})
            guardrails[policy_key] = GuardrailRecord(
                policy_key=policy_key,
                scope=str(row["scope"]),
                config=dict(raw_cfg) if isinstance(raw_cfg, dict) else {},
                is_enabled=bool(row.get("is_enabled", True)),
            )

        return RegistrySnapshot(
            config_version=settings.config_version,
            settings=settings,
            providers=providers,
            providers_by_id=providers_by_id,
            models=models,
            models_by_provider=models_by_provider,
            routing_profiles=routing_profiles,
            guardrails=guardrails,
            loaded_at=time.monotonic(),
        )

    def get_snapshot(self, force_refresh: bool = False) -> RegistrySnapshot:
        """Return a fresh or cached RegistrySnapshot, auto-reloading when `config_version` advances."""
        with self._lock:
            now = time.monotonic()
            if (
                not force_refresh
                and self._snapshot is not None
                and self._version_check_ttl_seconds > 0.0
                and (now - self._last_version_check) < self._version_check_ttl_seconds
            ):
                return self._snapshot

            with database_module.database() as conn:
                if not force_refresh and self._snapshot is not None:
                    db_version = self._fetch_current_version(conn)
                    self._last_version_check = time.monotonic()
                    if db_version == self._snapshot.config_version:
                        return self._snapshot

                snapshot = self._load_snapshot_from_conn(conn)
                self._snapshot = snapshot
                self._last_version_check = time.monotonic()
                return snapshot


_REGISTRY_LOCK = threading.Lock()
_REGISTRY_INSTANCE: AIRegistry | None = None


def get_ai_registry() -> AIRegistry:
    """Return the process-wide AIRegistry singleton."""
    global _REGISTRY_INSTANCE
    with _REGISTRY_LOCK:
        if _REGISTRY_INSTANCE is None:
            _REGISTRY_INSTANCE = AIRegistry()
        return _REGISTRY_INSTANCE


def _capture_snapshot_payload(conn: Any) -> dict[str, Any]:
    """Capture a non-secret configuration snapshot of settings, providers, routing_profiles, and guardrails."""
    settings_row = _ensure_settings_row(conn)
    settings_payload = _to_json_safe(
        {
            "default_routing_mode": settings_row["default_routing_mode"],
            "default_timeout_seconds": int(settings_row["default_timeout_seconds"]),
            "monthly_budget_usd": _to_float_or_none(settings_row.get("monthly_budget_usd")),
            "daily_budget_usd": _to_float_or_none(settings_row.get("daily_budget_usd")),
            "require_zdr_for_cloud": bool(settings_row["require_zdr_for_cloud"]),
            "deny_training_providers": bool(settings_row["deny_training_providers"]),
            "enable_pii_protection": bool(settings_row["enable_pii_protection"]),
        }
    )

    provider_rows = conn.execute(
        """SELECT id, name, provider_type, category, base_url, key_hint,
                  selected_model, extra_headers_json, settings_json,
                  zdr_attested, no_training_attested, privacy_notes,
                  attested_by, attested_at, is_active, is_default,
                  priority, status
           FROM ai.providers
           ORDER BY priority ASC, created_at ASC, name ASC"""
    ).fetchall()
    providers_payload = [
        _to_json_safe(
            {
                "id": str(row["id"]),
                "name": str(row["name"]),
                "provider_type": str(row["provider_type"]),
                "category": str(row["category"]),
                "base_url": str(row.get("base_url") or ""),
                "key_hint": str(row.get("key_hint") or ""),
                "selected_model": str(row.get("selected_model") or ""),
                "extra_headers_json": database_module.parse_json_field(row.get("extra_headers_json"), {}),
                "settings_json": database_module.parse_json_field(row.get("settings_json"), {}),
                "zdr_attested": bool(row.get("zdr_attested", False)),
                "no_training_attested": bool(row.get("no_training_attested", False)),
                "privacy_notes": str(row.get("privacy_notes") or ""),
                "attested_by": row.get("attested_by"),
                "attested_at": row.get("attested_at"),
                "is_active": bool(row.get("is_active", True)),
                "is_default": bool(row.get("is_default", False)),
                "priority": int(row.get("priority", 100)),
                "status": str(row.get("status") or "untested"),
            }
        )
        for row in provider_rows
    ]

    profile_rows = conn.execute(
        """SELECT task_type, preferred_category, preferred_provider_id, preferred_model_id,
                  allow_paid_fallback, max_retries, pii_mode, require_output_validation, is_active
           FROM ai.routing_profiles
           ORDER BY task_type ASC"""
    ).fetchall()
    profiles_payload = [
        _to_json_safe(
            {
                "task_type": str(row["task_type"]),
                "preferred_category": str(row["preferred_category"]),
                "preferred_provider_id": row.get("preferred_provider_id"),
                "preferred_model_id": row.get("preferred_model_id"),
                "allow_paid_fallback": bool(row.get("allow_paid_fallback", False)),
                "max_retries": int(row.get("max_retries", 2)),
                "pii_mode": str(row.get("pii_mode") or "redact_sensitive"),
                "require_output_validation": bool(row.get("require_output_validation", False)),
                "is_active": bool(row.get("is_active", True)),
            }
        )
        for row in profile_rows
    ]

    guardrail_rows = conn.execute(
        """SELECT policy_key, scope, config_json, is_enabled
           FROM ai.guardrails
           ORDER BY policy_key ASC"""
    ).fetchall()
    guardrails_payload = [
        _to_json_safe(
            {
                "policy_key": str(row["policy_key"]),
                "scope": str(row["scope"]),
                "config_json": database_module.parse_json_field(row.get("config_json"), {}),
                "is_enabled": bool(row.get("is_enabled", True)),
            }
        )
        for row in guardrail_rows
    ]

    return {
        "settings": settings_payload,
        "providers": providers_payload,
        "routing_profiles": profiles_payload,
        "guardrails": guardrails_payload,
    }


def bump_config_version(connection: Any, actor: str, summary: str) -> int:
    """Increment `ai.settings.config_version`, store a non-secret snapshot, and append an audit log."""
    _ensure_settings_row(connection)
    updated = connection.execute(
        """UPDATE ai.settings
           SET config_version = config_version + 1,
               updated_by = %s,
               updated_at = NOW()
           WHERE id = 1
           RETURNING config_version""",
        (actor,),
    ).fetchone()
    if updated is None:
        raise RuntimeError("Failed to increment ai.settings.config_version.")
    new_version = int(updated["config_version"])

    snapshot = _capture_snapshot_payload(connection)
    snapshot["version_number"] = new_version
    connection.execute(
        """INSERT INTO ai.config_versions (
               version_number, snapshot_json, summary, created_by, updated_by
           )
           VALUES (%s, %s::jsonb, %s, %s, %s)
           ON CONFLICT (version_number) DO UPDATE SET
               snapshot_json = excluded.snapshot_json,
               summary = excluded.summary,
               updated_by = excluded.updated_by""",
        (new_version, json.dumps(snapshot), summary, actor, actor),
    )
    connection.execute(
        """INSERT INTO ai.audit_logs (
               actor, action, target_type, target_id, details_json, created_by, updated_by
           )
           VALUES (%s, 'config_version.bump', 'config_version', %s, %s::jsonb, %s, %s)""",
        (
            actor,
            str(new_version),
            json.dumps({"version_number": new_version, "summary": summary}),
            actor,
            actor,
        ),
    )
    return new_version


def rollback_to_version(version_number: int, actor: str) -> int:
    """Restore providers (without erasing encrypted_api_key), settings, profiles, and guardrails."""
    with database_module.database() as conn:
        row = conn.execute(
            "SELECT snapshot_json FROM ai.config_versions WHERE version_number = %s",
            (int(version_number),),
        ).fetchone()
        if row is None:
            raise ValueError(f"AI config version {version_number} not found.")

        snapshot = database_module.parse_json_field(row.get("snapshot_json"), {})
        if not isinstance(snapshot, dict):
            raise ValueError(f"AI config version {version_number} has invalid snapshot data.")

        # 1. Restore providers' non-secret fields without wiping encrypted_api_key
        snap_providers = snapshot.get("providers") or []
        snap_provider_ids: list[str] = []
        for item in snap_providers:
            if not isinstance(item, dict):
                continue
            pid = str(item.get("id") or "")
            if not pid:
                continue
            snap_provider_ids.append(pid)
            updated = conn.execute(
                """UPDATE ai.providers
                   SET name = %s,
                       provider_type = %s,
                       category = %s,
                       base_url = %s,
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
                   WHERE id = %s::uuid""",
                (
                    str(item["name"]),
                    str(item["provider_type"]),
                    str(item["category"]),
                    str(item.get("base_url") or ""),
                    str(item.get("selected_model") or ""),
                    json.dumps(item.get("extra_headers_json") or {}),
                    json.dumps(item.get("settings_json") or {}),
                    bool(item.get("zdr_attested", False)),
                    bool(item.get("no_training_attested", False)),
                    str(item.get("privacy_notes") or ""),
                    item.get("attested_by"),
                    item.get("attested_at"),
                    bool(item.get("is_active", True)),
                    bool(item.get("is_default", False)),
                    int(item.get("priority", 100)),
                    actor,
                    pid,
                ),
            )
            if updated.rowcount == 0:
                conn.execute(
                    """INSERT INTO ai.providers (
                           id, name, provider_type, category, base_url,
                           encrypted_api_key, key_hint, selected_model,
                           extra_headers_json, settings_json,
                           zdr_attested, no_training_attested, privacy_notes,
                           attested_by, attested_at, is_active, is_default,
                           priority, status, created_by, updated_by
                       )
                       VALUES (
                           %s::uuid, %s, %s, %s, %s,
                           NULL, %s, %s,
                           %s::jsonb, %s::jsonb,
                           %s, %s, %s,
                           %s, %s, %s, %s,
                           %s, %s, %s, %s
                       )""",
                    (
                        pid,
                        str(item["name"]),
                        str(item["provider_type"]),
                        str(item["category"]),
                        str(item.get("base_url") or ""),
                        str(item.get("key_hint") or ""),
                        str(item.get("selected_model") or ""),
                        json.dumps(item.get("extra_headers_json") or {}),
                        json.dumps(item.get("settings_json") or {}),
                        bool(item.get("zdr_attested", False)),
                        bool(item.get("no_training_attested", False)),
                        str(item.get("privacy_notes") or ""),
                        item.get("attested_by"),
                        item.get("attested_at"),
                        bool(item.get("is_active", True)),
                        bool(item.get("is_default", False)),
                        int(item.get("priority", 100)),
                        str(item.get("status") or "untested"),
                        actor,
                        actor,
                    ),
                )

        if snap_provider_ids:
            conn.execute(
                """UPDATE ai.providers
                   SET is_active = FALSE,
                       is_default = FALSE,
                       updated_by = %s,
                       updated_at = NOW()
                   WHERE NOT (id::text = ANY(%s))""",
                (actor, snap_provider_ids),
            )
        else:
            conn.execute(
                """UPDATE ai.providers
                   SET is_active = FALSE,
                       is_default = FALSE,
                       updated_by = %s,
                       updated_at = NOW()""",
                (actor,),
            )

        # 2. Restore global settings (except config_version, which increments monotonically)
        snap_settings = snapshot.get("settings")
        if isinstance(snap_settings, dict):
            _ensure_settings_row(conn)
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
                    str(snap_settings.get("default_routing_mode") or "auto"),
                    int(snap_settings.get("default_timeout_seconds") or 120),
                    snap_settings.get("monthly_budget_usd"),
                    snap_settings.get("daily_budget_usd"),
                    bool(snap_settings.get("require_zdr_for_cloud", True)),
                    bool(snap_settings.get("deny_training_providers", True)),
                    bool(snap_settings.get("enable_pii_protection", True)),
                    actor,
                ),
            )

        # 3. Restore routing profiles
        existing_provider_ids = {
            str(r["id"]) for r in conn.execute("SELECT id FROM ai.providers").fetchall()
        }
        existing_model_ids = {
            str(r["id"]) for r in conn.execute("SELECT id FROM ai.models").fetchall()
        }
        for prof in snapshot.get("routing_profiles") or []:
            if not isinstance(prof, dict) or not prof.get("task_type"):
                continue
            pref_pid = prof.get("preferred_provider_id")
            if pref_pid not in existing_provider_ids:
                pref_pid = None
            pref_mid = prof.get("preferred_model_id")
            if pref_mid not in existing_model_ids:
                pref_mid = None
            conn.execute(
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
                       updated_at = NOW()""",
                (
                    str(prof["task_type"]),
                    str(prof.get("preferred_category") or "auto"),
                    pref_pid,
                    pref_mid,
                    bool(prof.get("allow_paid_fallback", False)),
                    int(prof.get("max_retries", 2)),
                    str(prof.get("pii_mode") or "redact_sensitive"),
                    bool(prof.get("require_output_validation", False)),
                    bool(prof.get("is_active", True)),
                    actor,
                    actor,
                ),
            )

        # 4. Restore guardrails
        for gr in snapshot.get("guardrails") or []:
            if not isinstance(gr, dict) or not gr.get("policy_key"):
                continue
            conn.execute(
                """INSERT INTO ai.guardrails (
                       policy_key, scope, config_json, is_enabled, created_by, updated_by
                   )
                   VALUES (%s, %s, %s::jsonb, %s, %s, %s)
                   ON CONFLICT (policy_key) DO UPDATE SET
                       scope = excluded.scope,
                       config_json = excluded.config_json,
                       is_enabled = excluded.is_enabled,
                       updated_by = excluded.updated_by,
                       updated_at = NOW()""",
                (
                    str(gr["policy_key"]),
                    str(gr.get("scope") or "ai"),
                    json.dumps(gr.get("config_json") or {}),
                    bool(gr.get("is_enabled", True)),
                    actor,
                    actor,
                ),
            )

        new_version = bump_config_version(
            conn,
            actor=actor,
            summary=f"Rollback to version {version_number}",
        )
        conn.execute(
            """INSERT INTO ai.audit_logs (
                   actor, action, target_type, target_id, details_json, created_by, updated_by
               )
               VALUES (%s, 'config_version.rollback', 'config_version', %s, %s::jsonb, %s, %s)""",
            (
                actor,
                str(version_number),
                json.dumps({"restored_from": version_number, "new_version": new_version}),
                actor,
                actor,
            ),
        )

    get_ai_registry().invalidate()
    return new_version


def seed_legacy_providers_from_env() -> bool:
    """Seed `ai.providers` once from legacy `.env` settings when the table is empty."""
    with database_module.database() as conn:
        # Serialize concurrent multi-process startup seeding (e.g. mcp-api + admin-api)
        conn.execute("SELECT pg_advisory_xact_lock(7421902)")
        count_row = conn.execute("SELECT COUNT(*) AS cnt FROM ai.providers").fetchone()
        if count_row is not None and int(count_row["cnt"]) > 0:
            return False

        seeded_any = False

        if core_config.LOCAL_MODELS or core_config.USE_OLLAMA_MODEL or core_config.OLLAMA_BASE_URL:
            conn.execute(
                """INSERT INTO ai.providers (
                       name, provider_type, category, base_url,
                       encrypted_api_key, key_hint, selected_model,
                       extra_headers_json, settings_json,
                       zdr_attested, no_training_attested, privacy_notes,
                       is_active, is_default, priority, status,
                       created_by, updated_by
                   )
                   VALUES (
                       'Ollama Local', 'ollama', 'local', %s,
                       NULL, '', %s,
                       '{}'::jsonb, %s::jsonb,
                       TRUE, TRUE, 'Local self-hosted Ollama inference.',
                       %s, %s, 10, 'untested',
                       'system', 'system'
                   )""",
                (
                    core_config.OLLAMA_BASE_URL,
                    core_config.OLLAMA_MODEL,
                    json.dumps(
                        {
                            "timeout_seconds": core_config.OLLAMA_TIMEOUT_SECONDS,
                            "concurrency": core_config.OLLAMA_CONCURRENCY,
                        }
                    ),
                    bool(core_config.LOCAL_MODELS),
                    bool(core_config.USE_OLLAMA_MODEL),
                ),
            )
            seeded_any = True

        if core_config.GROQ_API_KEY or core_config.USE_GROQ_MODEL:
            groq_key = core_config.GROQ_API_KEY
            conn.execute(
                """INSERT INTO ai.providers (
                       name, provider_type, category, base_url,
                       encrypted_api_key, key_hint, selected_model,
                       extra_headers_json, settings_json,
                       zdr_attested, no_training_attested, privacy_notes,
                       is_active, is_default, priority, status,
                       created_by, updated_by
                   )
                   VALUES (
                       'Groq Cloud', 'groq', 'cloud', %s,
                       %s, %s, %s,
                       '{}'::jsonb, %s::jsonb,
                       FALSE, FALSE, 'Seeded from legacy .env; attest privacy before enabling strict ZDR cloud routing.',
                       %s, %s, 20, 'untested',
                       'system', 'system'
                   )""",
                (
                    core_config.GROQ_BASE_URL,
                    encrypt_secret(groq_key) if groq_key else None,
                    mask_secret_hint(groq_key),
                    core_config.GROQ_MODEL,
                    json.dumps(
                        {
                            "timeout_seconds": core_config.GROQ_TIMEOUT_SECONDS,
                            "concurrency": core_config.GROQ_CONCURRENCY,
                            "max_tokens_field": "max_completion_tokens",
                        }
                    ),
                    bool(core_config.CLOUD_MODELS or core_config.USE_GROQ_MODEL),
                    bool(core_config.USE_GROQ_MODEL),
                ),
            )
            seeded_any = True

        if core_config.OPENROUTER_API_KEY or core_config.USE_OPENROUTER_MODEL:
            or_key = core_config.OPENROUTER_API_KEY
            conn.execute(
                """INSERT INTO ai.providers (
                       name, provider_type, category, base_url,
                       encrypted_api_key, key_hint, selected_model,
                       extra_headers_json, settings_json,
                       zdr_attested, no_training_attested, privacy_notes,
                       is_active, is_default, priority, status,
                       created_by, updated_by
                   )
                   VALUES (
                       'OpenRouter Cloud', 'openrouter', 'cloud', %s,
                       %s, %s, %s,
                       %s::jsonb, %s::jsonb,
                       FALSE, FALSE, 'Seeded from legacy .env; attest privacy before enabling strict ZDR cloud routing.',
                       %s, %s, 30, 'untested',
                       'system', 'system'
                   )""",
                (
                    core_config.OPENROUTER_BASE_URL,
                    encrypt_secret(or_key) if or_key else None,
                    mask_secret_hint(or_key),
                    core_config.OPENROUTER_MODEL,
                    json.dumps(
                        {
                            "HTTP-Referer": core_config.OPENROUTER_SITE_URL,
                            "X-Title": core_config.OPENROUTER_APP_NAME,
                        }
                    ),
                    json.dumps(
                        {
                            "timeout_seconds": core_config.OPENROUTER_TIMEOUT_SECONDS,
                            "concurrency": core_config.OPENROUTER_CONCURRENCY,
                        }
                    ),
                    bool(core_config.CLOUD_MODELS or core_config.USE_OPENROUTER_MODEL),
                    bool(core_config.USE_OPENROUTER_MODEL),
                ),
            )
            seeded_any = True

        if not seeded_any:
            return False

        bump_config_version(conn, actor="system", summary="Seeded legacy .env AI providers")

    get_ai_registry().invalidate()
    return True
