from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

import app.core.config as config_module
import app.core.database as database_module
from app.ai.services.crypto import decrypt_secret, encrypt_secret


def _clear_ai_tables(conn: Any) -> None:
    conn.execute("DELETE FROM ai.cost_logs")
    conn.execute("DELETE FROM ai.usage_logs")
    conn.execute("DELETE FROM ai.model_failures")
    conn.execute("DELETE FROM ai.models")
    conn.execute("DELETE FROM ai.providers")
    conn.execute("DELETE FROM ai.config_versions")
    conn.execute("DELETE FROM ai.audit_logs")
    conn.execute(
        """UPDATE ai.settings
           SET config_version = 1,
               default_routing_mode = 'auto',
               default_timeout_seconds = 120,
               monthly_budget_usd = NULL,
               daily_budget_usd = NULL,
               require_zdr_for_cloud = TRUE,
               deny_training_providers = TRUE,
               enable_pii_protection = TRUE,
               updated_by = 'system'
           WHERE id = 1"""
    )


def test_registry_snapshot_reloads_when_config_version_increments_externally():
    from app.ai.core.registry import AIRegistry

    with database_module.database() as conn:
        _clear_ai_tables(conn)

    registry = AIRegistry()
    snap1 = registry.get_snapshot()
    assert snap1.config_version == 1
    assert snap1.settings.default_routing_mode == "auto"
    assert snap1.providers == []
    assert "table_extraction" in snap1.routing_profiles
    assert "system_limits" in snap1.guardrails

    # Repeat call with unchanged version returns cached snapshot instance
    snap1_cached = registry.get_snapshot()
    assert snap1_cached is snap1

    # Simulate another container (e.g. admin-api) updating settings and bumping config_version
    with database_module.database() as conn:
        conn.execute(
            """UPDATE ai.settings
               SET config_version = config_version + 1,
                   default_routing_mode = 'local_first',
                   updated_by = 'admin-api'
               WHERE id = 1"""
        )

    snap2 = registry.get_snapshot()
    assert snap2 is not snap1
    assert snap2.config_version == 2
    assert snap2.settings.default_routing_mode == "local_first"


def test_seed_legacy_providers_from_env_and_idempotency(monkeypatch):
    from app.ai.core.registry import AIRegistry, seed_legacy_providers_from_env

    with database_module.database() as conn:
        _clear_ai_tables(conn)

    monkeypatch.setattr(config_module, "AI_ENCRYPTION_KEY", "test-seed-master-key")
    monkeypatch.setattr(config_module, "LOCAL_MODELS", True)
    monkeypatch.setattr(config_module, "CLOUD_MODELS", True)
    monkeypatch.setattr(config_module, "USE_OLLAMA_MODEL", True)
    monkeypatch.setattr(config_module, "USE_GROQ_MODEL", False)
    monkeypatch.setattr(config_module, "USE_OPENROUTER_MODEL", False)
    monkeypatch.setattr(config_module, "OLLAMA_BASE_URL", "http://localhost:11434")
    monkeypatch.setattr(config_module, "OLLAMA_MODEL", "minicpm-v4.6:latest")
    monkeypatch.setattr(config_module, "GROQ_API_KEY", "gsk_test_seed_1234")
    monkeypatch.setattr(config_module, "GROQ_BASE_URL", "https://api.groq.com/openai/v1")
    monkeypatch.setattr(config_module, "GROQ_MODEL", "qwen/qwen3.8-27b")
    monkeypatch.setattr(config_module, "OPENROUTER_API_KEY", "sk-or-v1-seed-5678")
    monkeypatch.setattr(config_module, "OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
    monkeypatch.setattr(config_module, "OPENROUTER_MODEL", "qwen/qwen2.5-vl-72b-instruct")

    seeded_first = seed_legacy_providers_from_env()
    assert seeded_first is True

    registry = AIRegistry()
    snap = registry.get_snapshot(force_refresh=True)
    by_type = {p.provider_type: p for p in snap.providers}
    assert {"ollama", "groq", "openrouter"}.issubset(by_type.keys())

    ollama = by_type["ollama"]
    assert ollama.category == "local"
    assert ollama.base_url == "http://localhost:11434"
    assert ollama.selected_model == "minicpm-v4.6:latest"
    assert ollama.is_default is True

    groq = by_type["groq"]
    assert groq.category == "cloud"
    assert groq.zdr_attested is False
    assert groq.no_training_attested is False
    assert groq.key_hint == "...1234"
    assert decrypt_secret(groq.encrypted_api_key or "") == "gsk_test_seed_1234"

    openrouter = by_type["openrouter"]
    assert openrouter.category == "cloud"
    assert openrouter.zdr_attested is False
    assert openrouter.no_training_attested is False
    assert openrouter.key_hint == "...5678"
    assert decrypt_secret(openrouter.encrypted_api_key or "") == "sk-or-v1-seed-5678"
    assert openrouter.extra_headers_json.get("X-Title") == config_module.OPENROUTER_APP_NAME

    # Repeat call must be idempotent
    seeded_second = seed_legacy_providers_from_env()
    assert seeded_second is False

    with database_module.database() as conn:
        row = conn.execute("SELECT COUNT(*) AS cnt FROM ai.providers").fetchone()
        assert row is not None and row["cnt"] == 3


def test_bump_config_version_and_rollback_preserves_encrypted_api_key(monkeypatch):
    from app.ai.core.registry import (
        AIRegistry,
        bump_config_version,
        rollback_to_version,
    )

    monkeypatch.setattr(config_module, "AI_ENCRYPTION_KEY", "test-rollback-master-key")

    with database_module.database() as conn:
        _clear_ai_tables(conn)
        encrypted_key = encrypt_secret("sk-or-v1-preserve-9999")
        inserted = conn.execute(
            """INSERT INTO ai.providers (
                   name, provider_type, category, base_url,
                   encrypted_api_key, key_hint, selected_model,
                   is_active, is_default, priority, created_by, updated_by
               )
               VALUES (
                   'OpenRouter Test', 'openrouter', 'cloud', 'https://openrouter.ai/api/v1',
                   %s, '...9999', 'qwen/qwen2.5-vl-72b-instruct',
                   TRUE, TRUE, 20, 'admin', 'admin'
               )
               RETURNING id""",
            (encrypted_key,),
        ).fetchone()
        assert inserted is not None
        provider_id = inserted["id"]

        v2 = bump_config_version(conn, actor="admin@test", summary="Baseline provider config")
        assert v2 == 2

        # Mutate provider + settings + guardrail + routing profile, then bump v3
        conn.execute(
            """UPDATE ai.providers
               SET selected_model = 'broken-model-x',
                   is_active = FALSE,
                   updated_by = 'admin@test'
               WHERE id = %s::uuid""",
            (provider_id,),
        )
        conn.execute(
            """UPDATE ai.settings
               SET default_routing_mode = 'cloud_only',
                   default_timeout_seconds = 45,
                   updated_by = 'admin@test'
               WHERE id = 1"""
        )
        conn.execute(
            """UPDATE ai.routing_profiles
               SET preferred_category = 'cloud_only',
                   allow_paid_fallback = TRUE,
                   updated_by = 'admin@test'
               WHERE task_type = 'table_extraction'"""
        )
        conn.execute(
            """UPDATE ai.guardrails
               SET is_enabled = FALSE,
                   updated_by = 'admin@test'
               WHERE policy_key = 'ai_privacy_and_cost'"""
        )
        v3 = bump_config_version(conn, actor="admin@test", summary="Broken change")
        assert v3 == 3

    # Rollback to v2
    v4 = rollback_to_version(v2, actor="admin@test")
    assert v4 > v3

    snap = AIRegistry().get_snapshot()
    assert snap.config_version == v4
    assert snap.settings.default_routing_mode == "auto"
    assert snap.settings.default_timeout_seconds == 120
    assert snap.routing_profiles["table_extraction"].preferred_category == "auto"
    assert snap.routing_profiles["table_extraction"].allow_paid_fallback is False
    assert snap.guardrails["ai_privacy_and_cost"].is_enabled is True

    restored = snap.providers_by_id[provider_id]
    assert restored.selected_model == "qwen/qwen2.5-vl-72b-instruct"
    assert restored.is_active is True
    # Crucial: encrypted_api_key was NOT wiped or overwritten by rollback
    assert restored.encrypted_api_key == encrypted_key
    assert decrypt_secret(restored.encrypted_api_key or "") == "sk-or-v1-preserve-9999"

    # Snapshot JSON must not store raw encrypted_api_key
    with database_module.database() as conn:
        ver_row = conn.execute(
            "SELECT snapshot_json FROM ai.config_versions WHERE version_number = %s",
            (v2,),
        ).fetchone()
        assert ver_row is not None
        serialized = json.dumps(ver_row["snapshot_json"])
        assert encrypted_key not in serialized
        assert "sk-or-v1-preserve-9999" not in serialized


def test_openai_compatible_provider_infer_vision_fallback_and_errors():
    from app.ai.providers.base import ProviderError, StandardizedRequest
    from app.ai.providers.openai_compat import OpenAICompatibleProvider

    calls: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path.endswith("/models"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"id": "qwen/qwen2.5-vl-72b-instruct", "context_length": 32768},
                        {"id": "text-embedding-3-small"},
                    ]
                },
            )
        body = json.loads(request.content.decode("utf-8"))
        calls.append({"headers": dict(request.headers), "body": body})

        # Simulate response_format rejection on first try
        if "response_format" in body:
            return httpx.Response(
                400,
                json={"error": {"message": "response_format json_schema is not supported"}},
            )
        return httpx.Response(
            200,
            json={
                "model": "qwen/qwen2.5-vl-72b-instruct",
                "choices": [
                    {
                        "message": {
                            "content": "<think>reasoning steps</think>\n{\"ok\": true}"
                        },
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 120, "completion_tokens": 15},
            },
        )

    transport = httpx.MockTransport(handler)
    provider = OpenAICompatibleProvider(
        provider_id="prov-1",
        provider_type="openrouter",
        category="cloud",
        base_url="https://openrouter.ai/api/v1",
        api_key="sk-or-test-key",
        selected_model="qwen/qwen2.5-vl-72b-instruct",
        extra_headers={"X-Title": "FeelIQ"},
        transport=transport,
    )

    conn_res = provider.test_connection()
    assert conn_res.ok is True
    assert conn_res.discovered_models == 2

    caps = provider.get_capabilities("qwen/qwen2.5-vl-72b-instruct")
    assert caps["vision"] is True
    assert caps["text"] is True

    resp = provider.infer(
        StandardizedRequest(
            task_type="vision",
            prompt="Extract JSON",
            system_prompt="You are precise.",
            images=[b"\x89PNG\r\n\x1a\nfake"],
            response_format={"type": "json_schema", "json_schema": {"name": "test", "schema": {}}},
        )
    )
    assert resp.text == '{"ok": true}'
    assert resp.usage.input_tokens == 120
    assert resp.usage.output_tokens == 15
    assert len(calls) == 2  # 1st with response_format -> 400, 2nd fallback without response_format
    assert calls[0]["headers"]["authorization"] == "Bearer sk-or-test-key"
    assert calls[0]["headers"]["x-title"] == "FeelIQ"
    user_msg = calls[1]["body"]["messages"][1]
    assert user_msg["content"][1]["type"] == "image_url"
    assert user_msg["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")

    # Error mapping checks: 401 -> auth_error, 402 -> budget_exceeded, 429 -> rate_limit, timeout -> timeout
    def err_handler(status: int, headers: dict[str, str] | None = None, exc: Exception | None = None):
        def _h(req: httpx.Request) -> httpx.Response:
            if exc is not None:
                raise exc
            return httpx.Response(status, headers=headers or {}, json={"error": {"message": f"err {status}"}})
        return httpx.MockTransport(_h)

    for status, expected_kind, hdrs in [
        (401, "auth_error", {}),
        (403, "auth_error", {}),
        (402, "budget_exceeded", {}),
        (429, "rate_limit", {"Retry-After": "12.5"}),
    ]:
        err_provider = OpenAICompatibleProvider(
            provider_id="prov-err",
            provider_type="groq",
            category="cloud",
            base_url="https://api.groq.com/openai/v1",
            api_key="gsk_bad",
            selected_model="qwen/qwen3.8-27b",
            transport=err_handler(status, hdrs),
        )
        with pytest.raises(ProviderError) as exc_info:
            err_provider.infer(StandardizedRequest(task_type="text", prompt="hi"))
        assert exc_info.value.failure_kind == expected_kind
        assert exc_info.value.status_code == status
        if status == 429:
            assert exc_info.value.retry_after_seconds == pytest.approx(12.5)

    timeout_provider = OpenAICompatibleProvider(
        provider_id="prov-to",
        provider_type="groq",
        category="cloud",
        base_url="https://api.groq.com/openai/v1",
        api_key="gsk_to",
        selected_model="qwen/qwen3.8-27b",
        transport=err_handler(500, exc=httpx.ReadTimeout("timed out")),
    )
    with pytest.raises(ProviderError) as exc_info:
        timeout_provider.infer(StandardizedRequest(task_type="text", prompt="hi"))
    assert exc_info.value.failure_kind == "timeout"


def test_openai_compatible_provider_from_record_embeddings_and_reset_parsing(monkeypatch):
    from app.ai.core.registry import ProviderRecord
    from app.ai.providers.base import ProviderError, StandardizedRequest
    from app.ai.providers.openai_compat import OpenAICompatibleProvider

    monkeypatch.setattr(config_module, "AI_ENCRYPTION_KEY", "test-record-provider-key")
    record = ProviderRecord(
        id="prov-rec-1",
        name="Local vLLM",
        provider_type="vllm",
        category="local",
        base_url="http://localhost:8000/v1",
        encrypted_api_key=encrypt_secret("local-token-42"),
        key_hint="...n-42",
        selected_model="nomic-embed-text",
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/embeddings"):
            return httpx.Response(
                200,
                json={
                    "model": "nomic-embed-text",
                    "data": [{"embedding": [0.1, 0.2, 0.3]}],
                    "usage": {"prompt_tokens": 5},
                },
            )
        if request.url.path.endswith("/models"):
            return httpx.Response(503, json={"error": {"message": "service unavailable"}})
        return httpx.Response(
            429,
            headers={"x-ratelimit-reset-tokens": "1m5.5s"},
            json={"error": {"message": "TPM limit reached"}},
        )

    provider = OpenAICompatibleProvider(record, transport=httpx.MockTransport(handler))
    assert provider.api_key == "local-token-42"

    conn_fail = provider.test_connection()
    assert conn_fail.ok is False
    assert conn_fail.status == "error"

    emb_resp = provider.infer(StandardizedRequest(task_type="embedding", prompt="hello"))
    assert json.loads(emb_resp.text) == [0.1, 0.2, 0.3]
    assert emb_resp.is_free is True
    assert emb_resp.usage.reported_cost_usd == 0.0

    with pytest.raises(ProviderError) as exc_info:
        provider.infer(StandardizedRequest(task_type="text", prompt="hi"))
    assert exc_info.value.failure_kind == "rate_limit"
    assert exc_info.value.retry_after_seconds == pytest.approx(65.5)


def test_parse_duration_seconds_handles_milliseconds_and_compound_units():
    from app.ai.providers.openai_compat import OpenAICompatibleMixin

    assert OpenAICompatibleMixin.parse_duration_seconds("500ms") == pytest.approx(0.5)
    assert OpenAICompatibleMixin.parse_duration_seconds("1m500ms") == pytest.approx(60.5)
    assert OpenAICompatibleMixin.parse_duration_seconds("49.162s") == pytest.approx(49.162)
    assert OpenAICompatibleMixin.parse_duration_seconds("1h2m3s") == pytest.approx(3723.0)
    assert OpenAICompatibleMixin.parse_duration_seconds("12.5") == pytest.approx(12.5)
    assert OpenAICompatibleMixin.parse_duration_seconds("") is None


def test_seed_legacy_providers_acquires_advisory_xact_lock(monkeypatch):
    from contextlib import contextmanager
    from app.ai.core.registry import seed_legacy_providers_from_env

    with database_module.database() as conn:
        _clear_ai_tables(conn)

    monkeypatch.setattr(config_module, "AI_ENCRYPTION_KEY", "test-lock-master-key")
    monkeypatch.setattr(config_module, "LOCAL_MODELS", True)
    monkeypatch.setattr(config_module, "CLOUD_MODELS", False)
    monkeypatch.setattr(config_module, "USE_OLLAMA_MODEL", True)
    monkeypatch.setattr(config_module, "USE_GROQ_MODEL", False)
    monkeypatch.setattr(config_module, "USE_OPENROUTER_MODEL", False)
    monkeypatch.setattr(config_module, "GROQ_API_KEY", "")
    monkeypatch.setattr(config_module, "OPENROUTER_API_KEY", "")

    executed_sql: list[str] = []
    real_database = database_module.database

    class _SpyConn:
        def __init__(self, inner: Any) -> None:
            self._inner = inner

        def execute(self, sql: str, params: Any = None) -> Any:
            executed_sql.append(" ".join(str(sql).split()))
            return self._inner.execute(sql, params)

        def __getattr__(self, name: str) -> Any:
            return getattr(self._inner, name)

    @contextmanager
    def _spy_database():
        with real_database() as inner:
            yield _SpyConn(inner)

    monkeypatch.setattr(database_module, "database", _spy_database)

    assert seed_legacy_providers_from_env() is True
    assert seed_legacy_providers_from_env() is False

    lock_indices = [
        idx for idx, stmt in enumerate(executed_sql) if "pg_advisory_xact_lock" in stmt
    ]
    count_indices = [
        idx for idx, stmt in enumerate(executed_sql) if "COUNT(*)" in stmt and "ai.providers" in stmt
    ]
    assert len(lock_indices) == 2
    assert len(count_indices) == 2
    assert lock_indices[0] < count_indices[0]
    assert lock_indices[1] < count_indices[1]


def test_ollama_seed_is_default_gated_and_rollback_clears_key_hint(monkeypatch):
    from app.ai.core.registry import bump_config_version, rollback_to_version, seed_legacy_providers_from_env

    with database_module.database() as conn:
        _clear_ai_tables(conn)

    # When LOCAL_MODELS=False and USE_OLLAMA_MODEL=True, Ollama seed must not be is_default=True
    monkeypatch.setattr(config_module, "AI_ENCRYPTION_KEY", "test-seed-gate-key")
    monkeypatch.setattr(config_module, "LOCAL_MODELS", False)
    monkeypatch.setattr(config_module, "CLOUD_MODELS", True)
    monkeypatch.setattr(config_module, "USE_OLLAMA_MODEL", True)
    monkeypatch.setattr(config_module, "USE_GROQ_MODEL", False)
    monkeypatch.setattr(config_module, "USE_OPENROUTER_MODEL", False)
    monkeypatch.setattr(config_module, "GROQ_API_KEY", "")
    monkeypatch.setattr(config_module, "OPENROUTER_API_KEY", "")

    assert seed_legacy_providers_from_env() is True
    with database_module.database() as conn:
        ollama_row = conn.execute(
            "SELECT is_active, is_default FROM ai.providers WHERE provider_type = 'ollama'"
        ).fetchone()
        assert ollama_row is not None
        assert ollama_row["is_active"] is False
        assert ollama_row["is_default"] is False

        # Rollback re-inserting deleted provider with encrypted_api_key=NULL must clear key_hint=""
        row = conn.execute(
            """INSERT INTO ai.providers (
                   name, provider_type, category, base_url,
                   encrypted_api_key, key_hint, selected_model,
                   created_by, updated_by
               )
               VALUES ('Temp OpenAI', 'openai', 'cloud', 'https://api.openai.com/v1', 'enc-val', '...9999', 'gpt-4o', 'test', 'test')
               RETURNING id"""
        ).fetchone()
        assert row is not None
        pid = str(row["id"])
        v1 = bump_config_version(conn, actor="test", summary="with temp openai")
        conn.execute("DELETE FROM ai.providers WHERE id = %s::uuid", (pid,))
        bump_config_version(conn, actor="test", summary="deleted temp openai")

    rollback_to_version(v1, actor="test")
    with database_module.database() as conn:
        restored = conn.execute(
            "SELECT encrypted_api_key, key_hint FROM ai.providers WHERE id = %s::uuid",
            (pid,),
        ).fetchone()
        assert restored is not None
        assert restored["encrypted_api_key"] is None
        assert restored["key_hint"] == ""

