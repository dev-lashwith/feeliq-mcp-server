from __future__ import annotations

import importlib
from pathlib import Path

import pytest

import app.core.config as config_module
import app.core.database as database_module


def test_master_config_switches_and_legacy_preservation(monkeypatch):
    try:
        assert isinstance(config_module.LOCAL_MODELS, bool)
        assert isinstance(config_module.CLOUD_MODELS, bool)
        assert isinstance(config_module.AI_ENCRYPTION_KEY, str)

        # Preserve legacy config constants
        for attr in (
            "USE_OLLAMA_MODEL",
            "USE_GROQ_MODEL",
            "USE_OPENROUTER_MODEL",
            "OLLAMA_BASE_URL",
            "OLLAMA_MODEL",
            "GROQ_BASE_URL",
            "OPENROUTER_BASE_URL",
            "STORAGE_ROOT",
            "MCP_KEY_PEPPER",
        ):
            assert hasattr(config_module, attr)

        monkeypatch.setattr("dotenv.load_dotenv", lambda *args, **kwargs: False)
        monkeypatch.delenv("LOCAL_MODELS", raising=False)
        monkeypatch.delenv("CLOUD_MODELS", raising=False)
        monkeypatch.setenv("USE_GROQ_MODEL", "false")
        monkeypatch.setenv("USE_OPENROUTER_MODEL", "false")
        reloaded = importlib.reload(config_module)
        assert reloaded.LOCAL_MODELS is True
        assert reloaded.CLOUD_MODELS is False

        monkeypatch.setenv("USE_OPENROUTER_MODEL", "true")
        reloaded = importlib.reload(config_module)
        assert reloaded.CLOUD_MODELS is True

        monkeypatch.setenv("CLOUD_MODELS", "false")
        monkeypatch.setenv("LOCAL_MODELS", "false")
        reloaded = importlib.reload(config_module)
        assert reloaded.CLOUD_MODELS is False
        assert reloaded.LOCAL_MODELS is False
    finally:
        monkeypatch.undo()
        importlib.reload(config_module)


def test_0004_migration_creates_ai_schema_tables_rls_and_seed_defaults():
    migration_file = database_module.MIGRATIONS_PATH / "0004_ai_core_management.sql"
    assert migration_file.exists(), "0004_ai_core_management.sql must exist"
    sql = migration_file.read_text(encoding="utf-8")

    expected_tables = {
        "providers",
        "models",
        "settings",
        "routing_profiles",
        "guardrails",
        "usage_logs",
        "cost_logs",
        "model_failures",
        "audit_logs",
        "config_versions",
    }

    with database_module.database() as connection:
        # Execute twice inside transaction to verify full idempotency
        connection.execute(sql)
        connection.execute(sql)

        tables = connection.execute(
            """SELECT c.relname AS table_name,
                      c.relrowsecurity AS rls_enabled,
                      c.relforcerowsecurity AS rls_forced
               FROM pg_class c
               JOIN pg_namespace n ON n.oid = c.relnamespace
               WHERE n.nspname = 'ai' AND c.relkind = 'r'"""
        ).fetchall()
        found_tables = {row["table_name"]: row for row in tables}
        assert set(found_tables.keys()) == expected_tables
        for name, row in found_tables.items():
            assert row["rls_enabled"] is True, f"ai.{name} RLS not enabled"
            assert row["rls_forced"] is True, f"ai.{name} RLS not forced"

        policies = connection.execute(
            """SELECT tablename, policyname
               FROM pg_policies
               WHERE schemaname = 'ai'"""
        ).fetchall()
        policy_map = {row["tablename"]: row["policyname"] for row in policies}
        for name in expected_tables:
            assert policy_map.get(name) == "server_role_access", f"ai.{name} missing server_role_access policy"

        audit_cols = connection.execute(
            """SELECT table_name,
                      COUNT(CASE WHEN column_name IN ('created_by', 'updated_by') THEN 1 END) AS cnt
               FROM information_schema.columns
               WHERE table_schema = 'ai'
               GROUP BY table_name"""
        ).fetchall()
        for row in audit_cols:
            assert row["cnt"] == 2, f"ai.{row['table_name']} missing created_by/updated_by"

        provider_cols = {
            row["column_name"]
            for row in connection.execute(
                """SELECT column_name FROM information_schema.columns
                   WHERE table_schema = 'ai' AND table_name = 'providers'"""
            ).fetchall()
        }
        assert {
            "zdr_attested",
            "no_training_attested",
            "privacy_notes",
            "attested_by",
            "attested_at",
            "encrypted_api_key",
            "key_hint",
        }.issubset(provider_cols)

        settings = connection.execute("SELECT * FROM ai.settings WHERE id = 1").fetchone()
        assert settings is not None
        assert settings["config_version"] == 1
        assert settings["default_routing_mode"] == "auto"
        assert settings["default_timeout_seconds"] == 120
        assert settings["require_zdr_for_cloud"] is True
        assert settings["deny_training_providers"] is True
        assert settings["enable_pii_protection"] is True

        profiles = connection.execute("SELECT * FROM ai.routing_profiles").fetchall()
        profile_map = {row["task_type"]: row for row in profiles}
        assert set(profile_map.keys()) == {
            "text",
            "vision",
            "document",
            "ocr",
            "table_extraction",
            "reasoning",
            "embedding",
            "classification",
        }
        assert profile_map["table_extraction"]["pii_mode"] == "redact_sensitive"
        assert profile_map["table_extraction"]["require_output_validation"] is True
        assert profile_map["document"]["pii_mode"] == "redact_sensitive"
        assert profile_map["document"]["require_output_validation"] is True

        guardrails = connection.execute("SELECT scope, is_enabled FROM ai.guardrails").fetchall()
        assert {"system", "ai", "output"}.issubset({row["scope"] for row in guardrails})


def test_crypto_roundtrip_with_env_ai_key(monkeypatch):
    from app.ai.services.crypto import (
        decrypt_secret,
        encrypt_secret,
        encryption_key_source,
    )

    monkeypatch.setattr(config_module, "AI_ENCRYPTION_KEY", "test-ai-master-secret-key")
    monkeypatch.setattr(config_module, "MCP_KEY_PEPPER", "ignored-when-ai-key-set")

    assert encryption_key_source() == "env_ai_key"
    plaintext = "sk-or-v1-secret1234"
    ciphertext = encrypt_secret(plaintext)
    assert ciphertext != plaintext
    assert "secret1234" not in ciphertext
    assert decrypt_secret(ciphertext) == plaintext
    assert encrypt_secret("") == ""
    assert decrypt_secret("") == ""


def test_crypto_roundtrip_with_mcp_key_pepper_fallback(monkeypatch):
    from app.ai.services.crypto import (
        decrypt_secret,
        encrypt_secret,
        encryption_key_source,
    )

    monkeypatch.setattr(config_module, "AI_ENCRYPTION_KEY", "")
    monkeypatch.setattr(config_module, "MCP_KEY_PEPPER", "pepper-fallback-secret")

    assert encryption_key_source() == "env_pepper"
    ciphertext = encrypt_secret("gsk_test_9999")
    assert ciphertext != "gsk_test_9999"
    assert decrypt_secret(ciphertext) == "gsk_test_9999"

    monkeypatch.setattr(config_module, "AI_ENCRYPTION_KEY", "different-key")
    with pytest.raises(ValueError):
        decrypt_secret(ciphertext)


def test_crypto_roundtrip_with_local_master_key_file(monkeypatch, tmp_path):
    from app.ai.services.crypto import (
        decrypt_secret,
        encrypt_secret,
        encryption_key_source,
    )

    storage = tmp_path / "ai_storage"
    monkeypatch.setattr(config_module, "AI_ENCRYPTION_KEY", "")
    monkeypatch.setattr(config_module, "MCP_KEY_PEPPER", "")
    monkeypatch.setattr(config_module, "STORAGE_ROOT", storage)

    assert encryption_key_source() == "local_file"
    ciphertext = encrypt_secret("local-key-secret-5678")
    key_file = Path(storage) / ".ai_master_key"
    assert key_file.exists()
    persisted = key_file.read_text(encoding="utf-8").strip()
    assert len(persisted) >= 32
    assert decrypt_secret(ciphertext) == "local-key-secret-5678"


def test_mask_secret_hint():
    from app.ai.services.crypto import mask_secret_hint

    assert mask_secret_hint("") == ""
    assert mask_secret_hint("   ") == ""
    assert mask_secret_hint("a") == "***"
    assert mask_secret_hint("abcd") == "***"
    assert mask_secret_hint("sk-or-v1-secret1234") == "...1234"


def test_ai_pydantic_schemas_validation():
    from app.ai.schemas.model import ModelCapabilities, ModelSummary, ModelToggleUpdate
    from app.ai.schemas.provider import (
        ConnectionTestResult,
        ProviderCreate,
        ProviderProbeRequest,
        ProviderSummary,
        ProviderUpdate,
    )
    from app.ai.schemas.routing import (
        AIAnalyticsResponse,
        AISettingsPayload,
        ConfigVersionSummary,
        GuardrailPayload,
        RoutingProfilePayload,
    )

    create = ProviderCreate(
        name="OpenRouter Primary",
        provider_type="openrouter",
        category="cloud",
        base_url="https://openrouter.ai/api/v1",
        api_key="sk-or-v1-secret1234",
    )
    assert create.priority == 100

    update = ProviderUpdate(is_active=False)
    assert update.is_active is False

    probe = ProviderProbeRequest(
        provider_type="ollama",
        category="local",
        base_url="http://localhost:11434",
    )
    assert probe.provider_type == "ollama"

    summary = ProviderSummary(
        id="00000000-0000-0000-0000-000000000001",
        name="OpenRouter Primary",
        provider_type="openrouter",
        category="cloud",
        base_url="https://openrouter.ai/api/v1",
        has_api_key=True,
        key_hint="...1234",
    )
    dumped = summary.model_dump()
    assert "api_key" not in dumped
    assert "encrypted_api_key" not in dumped

    conn_res = ConnectionTestResult(ok=True, status="connected", latency_ms=42, discovered_models=3)
    assert conn_res.ok is True

    caps = ModelCapabilities(text=True, vision=True)
    model_sum = ModelSummary(
        id="00000000-0000-0000-0000-000000000002",
        provider_id=summary.id,
        model_id="openrouter/free",
        display_name="OpenRouter Free",
        capabilities_json=caps,
    )
    assert model_sum.capabilities_json.vision is True
    assert ModelToggleUpdate(is_enabled=False).is_enabled is False

    settings = AISettingsPayload()
    assert settings.default_routing_mode == "auto"
    profile = RoutingProfilePayload(task_type="table_extraction", require_output_validation=True)
    assert profile.pii_mode == "redact_sensitive"
    guardrail = GuardrailPayload(policy_key="system_limits", scope="system", config_json={"max_images": 16})
    assert guardrail.is_enabled is True
    version = ConfigVersionSummary(version_number=1, summary="Initial")
    assert version.version_number == 1
    analytics = AIAnalyticsResponse(window="24h", total_requests=10)
    assert analytics.total_requests == 10


def test_local_master_key_atomic_creation_and_json_secret_scrubbing(tmp_path, monkeypatch):
    import os
    from app.ai.services import crypto

    monkeypatch.setattr(config_module, "AI_ENCRYPTION_KEY", "")
    monkeypatch.setattr(config_module, "MCP_KEY_PEPPER", "")
    monkeypatch.setattr(config_module, "STORAGE_ROOT", str(tmp_path))

    # Simulate FileExistsError race during O_EXCL open -> re-reads winner's key cleanly
    key_file = tmp_path / ".ai_master_key"
    real_open = os.open

    def racing_open(path, flags, mode=0o777):
        if str(path).endswith(".ai_master_key") and (flags & os.O_EXCL):
            key_file.write_text("concurrent-boot-master-key", encoding="utf-8")
            raise FileExistsError("simulated concurrent boot")
        return real_open(path, flags, mode)

    monkeypatch.setattr(os, "open", racing_open)
    loaded = crypto._load_or_create_local_master_key()
    assert loaded == b"concurrent-boot-master-key"

    # Fresh atomic creation path
    key_file.unlink()
    monkeypatch.setattr(os, "open", real_open)
    created = crypto._load_or_create_local_master_key()
    assert len(created) >= 32
    assert key_file.read_text(encoding="utf-8").encode("utf-8") == created

    # JSON-quoted headers and keys scrubbed without breaking normal prose
    scrubbed_json = crypto.sanitize_secret_text(
        '{"x-api-key": "secret123", "api_key": "abc"} x-goog-api-key: "xyz"'
    )
    assert "secret123" not in scrubbed_json
    assert "abc" not in scrubbed_json
    assert "xyz" not in scrubbed_json
    assert scrubbed_json.count("[REDACTED_KEY]") == 3

    prose = "The token count exceeded password policy because secret key was missing"
    assert crypto.sanitize_secret_text(prose) == prose
