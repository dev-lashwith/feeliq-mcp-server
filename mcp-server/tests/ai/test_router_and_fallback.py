from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

import httpx
import pytest

import app.core.config as config_module
import app.core.database as database_module
from app.ai.core.registry import ProviderRecord, bump_config_version, get_ai_registry
from app.ai.providers.base import ProviderError, StandardizedRequest
from app.ai.services.crypto import encrypt_secret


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
    conn.execute(
        """UPDATE ai.routing_profiles
           SET preferred_category = 'auto',
               preferred_provider_id = NULL,
               preferred_model_id = NULL,
               allow_paid_fallback = FALSE,
               max_retries = 2,
               pii_mode = 'redact_sensitive',
               is_active = TRUE,
               updated_by = 'system'"""
    )


def _insert_provider(
    conn: Any,
    *,
    name: str,
    provider_type: str,
    category: str,
    base_url: str = "",
    api_key: str | None = None,
    selected_model: str = "",
    settings_json: dict[str, Any] | None = None,
    zdr_attested: bool = False,
    no_training_attested: bool = False,
    is_active: bool = True,
    is_default: bool = False,
    priority: int = 100,
) -> str:
    encrypted = encrypt_secret(api_key) if api_key else None
    key_hint = f"...{api_key[-4:]}" if api_key and len(api_key) >= 4 else ""
    row = conn.execute(
        """INSERT INTO ai.providers (
               name, provider_type, category, base_url,
               encrypted_api_key, key_hint, selected_model,
               settings_json, zdr_attested, no_training_attested,
               is_active, is_default, priority, status,
               created_by, updated_by
           )
           VALUES (
               %s, %s, %s, %s,
               %s, %s, %s,
               %s::jsonb, %s, %s,
               %s, %s, %s, 'connected',
               'test', 'test'
           )
           RETURNING id""",
        (
            name,
            provider_type,
            category,
            base_url,
            encrypted,
            key_hint,
            selected_model,
            json.dumps(settings_json or {}),
            zdr_attested,
            no_training_attested,
            is_active,
            is_default,
            priority,
        ),
    ).fetchone()
    assert row is not None
    return str(row["id"])


def _insert_model(
    conn: Any,
    *,
    provider_id: str,
    model_id: str,
    capabilities: dict[str, bool],
    pricing: dict[str, Any] | None = None,
    zdr_eligible: bool | None = None,
    is_enabled: bool = True,
) -> str:
    row = conn.execute(
        """INSERT INTO ai.models (
               provider_id, model_id, display_name,
               capabilities_json, context_length, pricing_json,
               zdr_eligible, is_enabled, created_by, updated_by
           )
           VALUES (%s::uuid, %s, %s, %s::jsonb, 32768, %s::jsonb, %s, %s, 'test', 'test')
           RETURNING id""",
        (
            provider_id,
            model_id,
            model_id,
            json.dumps(capabilities),
            json.dumps(pricing or {}),
            zdr_eligible,
            is_enabled,
        ),
    ).fetchone()
    assert row is not None
    return str(row["id"])


def test_capability_manager_required_capabilities():
    from app.ai.core.capability_manager import CapabilityManager

    assert CapabilityManager.required_capabilities(
        StandardizedRequest(task_type="vision", prompt="describe")
    ) == {"vision"}
    assert CapabilityManager.required_capabilities(
        StandardizedRequest(task_type="table_extraction", prompt="extract")
    ) == {"vision", "json_output"}
    assert CapabilityManager.required_capabilities(
        StandardizedRequest(task_type="document", prompt="parse")
    ) == {"text", "json_output"}
    assert CapabilityManager.required_capabilities(
        StandardizedRequest(task_type="document", prompt="parse", images=[b"png"])
    ) == {"text", "json_output", "vision"}
    assert CapabilityManager.required_capabilities(
        StandardizedRequest(task_type="embedding", prompt="hello")
    ) == {"embeddings"}
    assert CapabilityManager.required_capabilities(
        StandardizedRequest(task_type="ocr", prompt="ocr")
    ) == {"ocr"}
    assert CapabilityManager.required_capabilities(
        StandardizedRequest(task_type="reasoning", prompt="think")
    ) == {"reasoning"}
    assert CapabilityManager.required_capabilities(
        StandardizedRequest(
            task_type="classification",
            prompt="classify",
            response_format={"type": "json_object"},
        )
    ) == {"text", "json_output"}


def test_master_switch_local_only_never_executes_cloud(monkeypatch):
    from app.ai.core.router import AIRouter
    from app.ai.services.model_selection import AIExecutionService

    monkeypatch.setattr(config_module, "AI_ENCRYPTION_KEY", "test-master-switch-key")
    monkeypatch.setattr(config_module, "LOCAL_MODELS", True)
    monkeypatch.setattr(config_module, "CLOUD_MODELS", False)

    with database_module.database() as conn:
        _clear_ai_tables(conn)
        ollama_id = _insert_provider(
            conn,
            name="Ollama Local",
            provider_type="ollama",
            category="local",
            base_url="http://localhost:11434",
            selected_model="minicpm-v4.6:latest",
            priority=10,
        )
        groq_id = _insert_provider(
            conn,
            name="Groq Attested",
            provider_type="groq",
            category="cloud",
            base_url="https://api.groq.com/openai/v1",
            api_key="gsk_test_1234",
            selected_model="llama-3.3-70b-versatile",
            zdr_attested=True,
            no_training_attested=True,
            priority=20,
        )
        _insert_model(
            conn,
            provider_id=ollama_id,
            model_id="minicpm-v4.6:latest",
            capabilities={"text": True, "vision": True, "json_output": True},
        )
        _insert_model(
            conn,
            provider_id=groq_id,
            model_id="llama-3.3-70b-versatile",
            capabilities={"text": True, "vision": True, "json_output": True},
            pricing={"is_free": True},
        )
        bump_config_version(conn, actor="test", summary="local_only switch test")

    get_ai_registry().invalidate()
    router = AIRouter()
    req = StandardizedRequest(task_type="text", prompt="Summarize timetable")
    candidates = router.plan_candidates(req)
    assert len(candidates) == 1
    assert candidates[0].provider.category == "local"
    assert candidates[0].provider.id == ollama_id

    cloud_calls: list[str] = []

    def transport_factory(prov: ProviderRecord) -> httpx.BaseTransport:
        def handler(http_req: httpx.Request) -> httpx.Response:
            if prov.category == "cloud":
                cloud_calls.append(prov.id)
                return httpx.Response(200, json={"choices": [{"message": {"content": "cloud"}}]})
            return httpx.Response(
                200,
                json={
                    "model": "minicpm-v4.6:latest",
                    "message": {"content": "local ok"},
                    "done": True,
                    "prompt_eval_count": 10,
                    "eval_count": 5,
                },
            )

        return httpx.MockTransport(handler)

    service = AIExecutionService()
    resp = service.execute(req, transport_factory=transport_factory)
    assert resp.text == "local ok"
    assert resp.provider_id == ollama_id
    assert cloud_calls == []

    # Even if local fails, cloud is NEVER called when CLOUD_MODELS=False
    def failing_local_transport(prov: ProviderRecord) -> httpx.BaseTransport:
        def handler(http_req: httpx.Request) -> httpx.Response:
            if prov.category == "cloud":
                cloud_calls.append(prov.id)
            return httpx.Response(503, json={"error": "ollama down"})

        return httpx.MockTransport(handler)

    monkeypatch.setattr("time.sleep", lambda _sec: None)
    with pytest.raises(ProviderError):
        service.execute(req, transport_factory=failing_local_transport)
    assert cloud_calls == []


def test_master_switch_cloud_only_ignores_local_and_category_lock(monkeypatch):
    from app.ai.core.router import AIRouter

    monkeypatch.setattr(config_module, "AI_ENCRYPTION_KEY", "test-cloud-switch-key")
    monkeypatch.setattr(config_module, "LOCAL_MODELS", True)
    monkeypatch.setattr(config_module, "CLOUD_MODELS", True)

    with database_module.database() as conn:
        _clear_ai_tables(conn)
        ollama_id = _insert_provider(
            conn,
            name="Ollama Local",
            provider_type="ollama",
            category="local",
            base_url="http://localhost:11434",
            selected_model="minicpm-v4.6:latest",
            priority=10,
        )
        groq_id = _insert_provider(
            conn,
            name="Groq Attested",
            provider_type="groq",
            category="cloud",
            base_url="https://api.groq.com/openai/v1",
            api_key="gsk_test_1234",
            selected_model="llama-3.3-70b-versatile",
            zdr_attested=True,
            no_training_attested=True,
            priority=20,
        )
        _insert_model(
            conn,
            provider_id=ollama_id,
            model_id="minicpm-v4.6:latest",
            capabilities={"text": True, "vision": True, "json_output": True},
        )
        _insert_model(
            conn,
            provider_id=groq_id,
            model_id="llama-3.3-70b-versatile",
            capabilities={"text": True, "vision": True, "json_output": True},
            pricing={"is_free": True},
        )
        bump_config_version(conn, actor="test", summary="category lock test")

    get_ai_registry().invalidate()
    router = AIRouter()
    req = StandardizedRequest(task_type="text", prompt="Hello")

    # category_lock overrides work when both master switches are True
    local_only = router.plan_candidates(req, category_lock="local_only")
    assert [c.provider.id for c in local_only] == [ollama_id]

    cloud_only = router.plan_candidates(req, category_lock="cloud_only")
    assert [c.provider.id for c in cloud_only] == [groq_id]

    # When LOCAL_MODELS=False, local is completely ignored
    monkeypatch.setattr(config_module, "LOCAL_MODELS", False)
    monkeypatch.setattr(config_module, "CLOUD_MODELS", True)
    cloud_env = router.plan_candidates(req)
    assert all(c.provider.category == "cloud" for c in cloud_env)
    assert [c.provider.id for c in cloud_env] == [groq_id]


def test_auto_free_first_escalation_local_to_groq_to_openrouter_free_to_auto(monkeypatch):
    from app.ai.core.router import AIRouter
    from app.ai.services.model_selection import AIExecutionService

    monkeypatch.setattr(config_module, "AI_ENCRYPTION_KEY", "test-escalation-key")
    monkeypatch.setattr(config_module, "LOCAL_MODELS", True)
    monkeypatch.setattr(config_module, "CLOUD_MODELS", True)
    monkeypatch.setattr("time.sleep", lambda _sec: None)

    with database_module.database() as conn:
        _clear_ai_tables(conn)
        ollama_id = _insert_provider(
            conn,
            name="Ollama",
            provider_type="ollama",
            category="local",
            base_url="http://localhost:11434",
            selected_model="minicpm-v4.6:latest",
            priority=10,
        )
        groq_id = _insert_provider(
            conn,
            name="Groq",
            provider_type="groq",
            category="cloud",
            base_url="https://api.groq.com/openai/v1",
            api_key="gsk_test_8888",
            selected_model="llama-3.2-90b-vision-preview",
            settings_json={"max_retries": 0},
            zdr_attested=True,
            no_training_attested=True,
            priority=20,
        )
        or_id = _insert_provider(
            conn,
            name="OpenRouter",
            provider_type="openrouter",
            category="cloud",
            base_url="https://openrouter.ai/api/v1",
            api_key="sk-or-v1-test-9999",
            selected_model="qwen/qwen2.5-vl-72b-instruct",
            settings_json={"zdr_required": True, "data_collection": "deny"},
            priority=30,
        )
        _insert_model(
            conn,
            provider_id=ollama_id,
            model_id="minicpm-v4.6:latest",
            capabilities={"text": True, "vision": True, "json_output": True},
        )
        _insert_model(
            conn,
            provider_id=groq_id,
            model_id="llama-3.2-90b-vision-preview",
            capabilities={"text": True, "vision": True, "json_output": True},
            pricing={"is_free": True},
        )
        conn.execute(
            """UPDATE ai.routing_profiles
               SET allow_paid_fallback = TRUE,
                   max_retries = 2,
                   updated_by = 'test'
               WHERE task_type = 'table_extraction'"""
        )
        bump_config_version(conn, actor="test", summary="escalation test")

    get_ai_registry().invalidate()
    router = AIRouter()
    req = StandardizedRequest(
        task_type="table_extraction",
        prompt="Extract cell text for Prof. Rao CS301",
        images=[b"\x89PNG\r\n\x1a\nfake"],
    )
    candidates = router.plan_candidates(req)
    assert [(c.provider.provider_type, c.model_id, c.is_free_tier, c.is_openrouter_auto_paid) for c in candidates] == [
        ("ollama", "minicpm-v4.6:latest", True, False),
        ("groq", "llama-3.2-90b-vision-preview", True, False),
        ("openrouter", "openrouter/free", True, False),
        ("openrouter", "openrouter/auto", False, True),
    ]
    # free_retries=2 on openrouter/free
    assert candidates[2].max_retries == 2

    call_trace: list[tuple[str, str]] = []

    def transport_factory(prov: ProviderRecord) -> httpx.BaseTransport:
        def handler(http_req: httpx.Request) -> httpx.Response:
            body = json.loads(http_req.content.decode("utf-8"))
            model_name = str(body.get("model") or "")
            call_trace.append((prov.provider_type, model_name))
            if prov.provider_type == "ollama":
                return httpx.Response(503, json={"error": "local overloaded"})
            if prov.provider_type == "groq":
                return httpx.Response(429, json={"error": {"message": "groq rate limit"}})
            if prov.provider_type == "openrouter" and model_name == "openrouter/free":
                return httpx.Response(429, json={"error": {"message": "free tier rate limit"}})
            if prov.provider_type == "openrouter" and model_name == "openrouter/auto":
                return httpx.Response(
                    200,
                    json={
                        "model": "anthropic/claude-sonnet-4",
                        "provider": "Anthropic",
                        "choices": [
                            {
                                "message": {
                                    "content": json.dumps({"cells": [{"id": 1, "text": "CS301"}]})
                                },
                                "finish_reason": "stop",
                            }
                        ],
                        "usage": {"prompt_tokens": 100, "completion_tokens": 25, "cost": 0.0025},
                    },
                )
            raise AssertionError(f"Unexpected call: {prov.provider_type} {model_name}")

        return httpx.MockTransport(handler)

    req_id = str(uuid.uuid4())
    service = AIExecutionService()
    resp = service.execute(
        req,
        expected_ids={1},
        request_id=req_id,
        transport_factory=transport_factory,
    )

    assert resp.resolved_model == "anthropic/claude-sonnet-4"
    assert resp.resolved_upstream_provider == "Anthropic"
    assert resp.is_free is False
    # openrouter/free tried 3 times (1 initial + 2 retries), ONLY THEN openrouter/auto once
    assert [m for pt, m in call_trace if pt == "openrouter"] == [
        "openrouter/free",
        "openrouter/free",
        "openrouter/free",
        "openrouter/auto",
    ]
    assert call_trace[0][0] == "ollama"
    assert any(pt == "groq" for pt, _ in call_trace)

    with database_module.database() as conn:
        usage = conn.execute(
            "SELECT * FROM ai.usage_logs WHERE request_id = %s::uuid",
            (req_id,),
        ).fetchone()
        assert usage is not None
        assert usage["success"] is True
        assert usage["resolved_model"] == "anthropic/claude-sonnet-4"
        assert usage["resolved_upstream_provider"] == "Anthropic"
        assert usage["is_free"] is False
        assert usage["fallback_used"] is True
        assert usage["attempts"] == len(call_trace)

        cost = conn.execute(
            "SELECT * FROM ai.cost_logs WHERE usage_log_id = %s",
            (usage["id"],),
        ).fetchone()
        assert cost is not None
        assert float(cost["reported_cost_usd"]) == pytest.approx(0.0025)

        failures = conn.execute(
            "SELECT provider_id::text AS provider_id, model_id, failure_kind FROM ai.model_failures"
        ).fetchall()
        assert any(f["provider_id"] == or_id and f["model_id"] == "openrouter/free" for f in failures)


def test_openrouter_free_privacy_rejected_stops_without_paid_auto_escalation(monkeypatch):
    from app.ai.services.model_selection import AIExecutionService

    monkeypatch.setattr(config_module, "AI_ENCRYPTION_KEY", "test-zdr-block-key")
    monkeypatch.setattr(config_module, "LOCAL_MODELS", False)
    monkeypatch.setattr(config_module, "CLOUD_MODELS", True)

    with database_module.database() as conn:
        _clear_ai_tables(conn)
        or_id = _insert_provider(
            conn,
            name="OpenRouter",
            provider_type="openrouter",
            category="cloud",
            base_url="https://openrouter.ai/api/v1",
            api_key="sk-or-v1-test-4444",
            selected_model="qwen/qwen2.5-vl-72b-instruct",
            settings_json={"zdr_required": True, "data_collection": "deny"},
            priority=30,
        )
        conn.execute(
            """UPDATE ai.routing_profiles
               SET allow_paid_fallback = TRUE,
                   max_retries = 2,
                   updated_by = 'test'
               WHERE task_type = 'text'"""
        )
        bump_config_version(conn, actor="test", summary="openrouter zdr block")

    get_ai_registry().invalidate()
    called_models: list[str] = []

    def transport_factory(prov: ProviderRecord) -> httpx.BaseTransport:
        def handler(http_req: httpx.Request) -> httpx.Response:
            body = json.loads(http_req.content.decode("utf-8"))
            model_name = str(body.get("model") or "")
            called_models.append(model_name)
            if model_name == "openrouter/free":
                return httpx.Response(
                    404,
                    json={
                        "error": {
                            "message": "No endpoints found matching your data policy (Zero Data Retention)"
                        }
                    },
                )
            raise AssertionError(f"Should never escalate to paid model: {model_name}")

        return httpx.MockTransport(handler)

    req_id = str(uuid.uuid4())
    service = AIExecutionService()
    with pytest.raises(ProviderError) as exc_info:
        service.execute(
            StandardizedRequest(task_type="text", prompt="Classify department"),
            request_id=req_id,
            transport_factory=transport_factory,
        )

    assert exc_info.value.failure_kind == "privacy_rejected"
    assert called_models == ["openrouter/free"]

    with database_module.database() as conn:
        fail_row = conn.execute(
            "SELECT * FROM ai.model_failures WHERE provider_id = %s::uuid",
            (or_id,),
        ).fetchone()
        assert fail_row is not None
        assert fail_row["model_id"] == "openrouter/free"
        assert fail_row["failure_kind"] == "privacy_rejected"

        usage_row = conn.execute(
            "SELECT * FROM ai.usage_logs WHERE request_id = %s::uuid",
            (req_id,),
        ).fetchone()
        assert usage_row is not None
        assert usage_row["success"] is False
        assert usage_row["error_code"] == "privacy_rejected"


def test_budget_exceeded_halts_paid_fallback_cleanly(monkeypatch):
    from app.ai.services.model_selection import AIExecutionService

    monkeypatch.setattr(config_module, "AI_ENCRYPTION_KEY", "test-budget-key")
    monkeypatch.setattr(config_module, "LOCAL_MODELS", False)
    monkeypatch.setattr(config_module, "CLOUD_MODELS", True)
    monkeypatch.setattr("time.sleep", lambda _sec: None)

    period = datetime.now(timezone.utc).strftime("%Y-%m")
    with database_module.database() as conn:
        _clear_ai_tables(conn)
        _insert_provider(
            conn,
            name="OpenRouter",
            provider_type="openrouter",
            category="cloud",
            base_url="https://openrouter.ai/api/v1",
            api_key="sk-or-v1-test-5555",
            selected_model="qwen/qwen2.5-vl-72b-instruct",
            settings_json={"zdr_required": True, "data_collection": "deny"},
            priority=30,
        )
        conn.execute(
            """UPDATE ai.settings
               SET daily_budget_usd = 0.50,
                   updated_by = 'test'
               WHERE id = 1"""
        )
        conn.execute(
            """UPDATE ai.routing_profiles
               SET allow_paid_fallback = TRUE,
                   max_retries = 0,
                   updated_by = 'test'
               WHERE task_type = 'text'"""
        )
        conn.execute(
            """INSERT INTO ai.cost_logs (model_id, estimated_cost_usd, reported_cost_usd, billing_period)
               VALUES ('prior-paid', 0.50, 0.50, %s)""",
            (period,),
        )
        bump_config_version(conn, actor="test", summary="budget exhausted")

    get_ai_registry().invalidate()
    called_models: list[str] = []

    def transport_factory(prov: ProviderRecord) -> httpx.BaseTransport:
        def handler(http_req: httpx.Request) -> httpx.Response:
            body = json.loads(http_req.content.decode("utf-8"))
            model_name = str(body.get("model") or "")
            called_models.append(model_name)
            if model_name == "openrouter/free":
                return httpx.Response(503, json={"error": {"message": "free unavailable"}})
            raise AssertionError(f"Paid model {model_name} should never be called over HTTP when budget exceeded!")

        return httpx.MockTransport(handler)

    service = AIExecutionService()
    with pytest.raises(ProviderError) as exc_info:
        service.execute(
            StandardizedRequest(task_type="text", prompt="Classify"),
            transport_factory=transport_factory,
        )

    assert exc_info.value.failure_kind == "budget_exceeded"
    assert called_models == ["openrouter/free"]

    with database_module.database() as conn:
        fail_row = conn.execute(
            "SELECT * FROM ai.model_failures WHERE failure_kind = 'budget_exceeded'"
        ).fetchone()
        assert fail_row is not None
        assert fail_row["model_id"] == "openrouter/auto"


def test_recent_failures_deprioritize_unhealthy_model_and_logs_redact_pii_and_secrets(monkeypatch):
    from app.ai.core.router import AIRouter
    from app.ai.services.model_selection import AIExecutionService

    secret_key = "gsk_super_secret_key_9999"
    monkeypatch.setattr(config_module, "AI_ENCRYPTION_KEY", "test-health-and-pii-key")
    monkeypatch.setattr(config_module, "LOCAL_MODELS", False)
    monkeypatch.setattr(config_module, "CLOUD_MODELS", True)

    with database_module.database() as conn:
        _clear_ai_tables(conn)
        groq_bad_id = _insert_provider(
            conn,
            name="Groq Primary",
            provider_type="groq",
            category="cloud",
            base_url="https://api.groq.com/openai/v1",
            api_key=secret_key,
            selected_model="llama-3.3-70b-versatile",
            zdr_attested=True,
            no_training_attested=True,
            priority=10,
        )
        groq_good_id = _insert_provider(
            conn,
            name="Groq Backup",
            provider_type="groq",
            category="cloud",
            base_url="https://api.groq.com/openai/v1",
            api_key=secret_key,
            selected_model="qwen/qwen3.8-27b",
            zdr_attested=True,
            no_training_attested=True,
            priority=20,
        )
        _insert_model(
            conn,
            provider_id=groq_bad_id,
            model_id="llama-3.3-70b-versatile",
            capabilities={"text": True, "json_output": True},
            pricing={"is_free": True},
        )
        _insert_model(
            conn,
            provider_id=groq_good_id,
            model_id="qwen/qwen3.8-27b",
            capabilities={"text": True, "json_output": True},
            pricing={"is_free": True},
        )
        # 3 recent failures on Groq Primary deprioritize it behind Groq Backup
        for _ in range(3):
            conn.execute(
                """INSERT INTO ai.model_failures (
                       provider_id, model_id, task_type, failure_kind, error_summary
                   )
                   VALUES (%s::uuid, 'llama-3.3-70b-versatile', 'text', 'rate_limit', '429 limit')""",
                (groq_bad_id,),
            )
        bump_config_version(conn, actor="test", summary="health deprioritization test")

    get_ai_registry().invalidate()
    router = AIRouter()
    prompt_with_pii = (
        "Schedule Prof. Rao for CS301; student alice@university.edu phone +91 98765 43210"
    )
    req = StandardizedRequest(task_type="text", prompt=prompt_with_pii)

    candidates = router.plan_candidates(req)
    assert [c.provider.id for c in candidates] == [groq_good_id, groq_bad_id]

    captured_prompts: list[str] = []

    def transport_factory(prov: ProviderRecord) -> httpx.BaseTransport:
        def handler(http_req: httpx.Request) -> httpx.Response:
            body = json.loads(http_req.content.decode("utf-8"))
            captured_prompts.append(str(body["messages"][-1]["content"]))
            return httpx.Response(
                200,
                json={
                    "model": "qwen/qwen3.8-27b",
                    "choices": [{"message": {"content": "Prof. Rao CS301 parsed"}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 30, "completion_tokens": 10},
                },
            )

        return httpx.MockTransport(handler)

    req_id = str(uuid.uuid4())
    service = AIExecutionService()
    resp = service.execute(req, request_id=req_id, transport_factory=transport_factory)

    assert resp.provider_id == groq_good_id
    assert resp.resolved_model == "qwen/qwen3.8-27b"
    assert len(captured_prompts) == 1
    assert "Prof. Rao" in captured_prompts[0]
    assert "[REDACTED_EMAIL]" in captured_prompts[0]
    assert "[REDACTED_PHONE]" in captured_prompts[0]
    assert "alice@university.edu" not in captured_prompts[0]
    assert "98765 43210" not in captured_prompts[0]

    with database_module.database() as conn:
        usage = conn.execute(
            "SELECT * FROM ai.usage_logs WHERE request_id = %s::uuid",
            (req_id,),
        ).fetchone()
        assert usage is not None
        assert usage["resolved_model"] == "qwen/qwen3.8-27b"
        assert usage["pii_redacted_count"] == 2
        assert usage["is_free"] is True
        serialized_usage = json.dumps(usage, default=str)
        assert "alice@university.edu" not in serialized_usage
        assert "Prof. Rao" not in serialized_usage
        assert secret_key not in serialized_usage


def test_model_manager_probe_test_connection_and_refresh_models(monkeypatch):
    from app.ai.core.model_manager import (
        probe_provider,
        refresh_provider_models,
        test_provider_connection,
    )

    monkeypatch.setattr(config_module, "AI_ENCRYPTION_KEY", "test-model-manager-key")

    def handler(http_req: httpx.Request) -> httpx.Response:
        path = http_req.url.path
        if path.endswith("/models"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "qwen/qwen2.5-vl-72b-instruct:free",
                            "name": "Qwen2.5 VL 72B (free)",
                            "context_length": 32768,
                            "supported_parameters": ["structured_outputs", "tools"],
                            "architecture": {"input_modalities": ["text", "image"]},
                            "pricing": {"prompt": "0", "completion": "0"},
                        },
                        {
                            "id": "anthropic/claude-sonnet-4",
                            "name": "Claude Sonnet 4",
                            "context_length": 200000,
                            "supported_parameters": ["structured_outputs", "tools", "reasoning"],
                            "architecture": {"input_modalities": ["text", "image"]},
                            "pricing": {"prompt": "0.000003", "completion": "0.000015"},
                        },
                    ]
                },
            )
        if path.endswith("/endpoints"):
            if "qwen2.5-vl-72b-instruct" in path:
                return httpx.Response(200, json={"data": {"endpoints": [{"zdr": True}]}})
            return httpx.Response(200, json={"data": {"endpoints": [{"zdr": False}]}})
        return httpx.Response(404, json={"error": "not found"})

    transport = httpx.MockTransport(handler)

    conn_res, probed = probe_provider(
        "openrouter",
        category="cloud",
        base_url="https://openrouter.ai/api/v1",
        api_key="sk-or-probe-1234",
        transport=transport,
    )
    assert conn_res.ok is True
    assert conn_res.discovered_models == 2
    assert len(probed) == 2

    with database_module.database() as conn:
        _clear_ai_tables(conn)
        or_id = _insert_provider(
            conn,
            name="OpenRouter Sync",
            provider_type="openrouter",
            category="cloud",
            base_url="https://openrouter.ai/api/v1",
            api_key="sk-or-sync-1234",
            selected_model="qwen/qwen2.5-vl-72b-instruct:free",
        )
        conn.execute("UPDATE ai.providers SET status = 'untested' WHERE id = %s::uuid", (or_id,))

    res = test_provider_connection(or_id, actor="admin@test", transport=transport)
    assert res.ok is True
    assert res.status == "connected"

    refreshed = refresh_provider_models(or_id, actor="admin@test", check_zdr=True, transport=transport)
    assert len(refreshed) == 2

    snap = get_ai_registry().get_snapshot()
    synced = {m.model_id: m for m in snap.models_by_provider.get(or_id, [])}
    assert synced["qwen/qwen2.5-vl-72b-instruct:free"].zdr_eligible is True
    assert synced["qwen/qwen2.5-vl-72b-instruct:free"].pricing["is_free"] is True
    assert synced["qwen/qwen2.5-vl-72b-instruct:free"].privacy_checked_at is not None
    assert synced["anthropic/claude-sonnet-4"].zdr_eligible is False
    assert synced["anthropic/claude-sonnet-4"].pricing["prompt_per_1m"] == pytest.approx(3.0)
    assert snap.providers_by_id[or_id].status == "connected"
    assert snap.providers_by_id[or_id].last_tested_at is not None


def test_output_guard_rejection_triggers_retry_and_fallback(monkeypatch):
    from app.ai.services.model_selection import AIExecutionService

    monkeypatch.setattr(config_module, "AI_ENCRYPTION_KEY", "test-output-guard-fallback-key")
    monkeypatch.setattr(config_module, "LOCAL_MODELS", True)
    monkeypatch.setattr(config_module, "CLOUD_MODELS", True)
    monkeypatch.setattr("time.sleep", lambda _sec: None)

    with database_module.database() as conn:
        _clear_ai_tables(conn)
        ollama_id = _insert_provider(
            conn,
            name="Ollama Local",
            provider_type="ollama",
            category="local",
            base_url="http://localhost:11434",
            selected_model="minicpm-v4.6:latest",
            settings_json={"free_retries": 1},
            priority=10,
        )
        groq_id = _insert_provider(
            conn,
            name="Groq Attested",
            provider_type="groq",
            category="cloud",
            base_url="https://api.groq.com/openai/v1",
            api_key="gsk_test_1234",
            selected_model="llama-3.2-90b-vision-preview",
            zdr_attested=True,
            no_training_attested=True,
            priority=20,
        )
        _insert_model(
            conn,
            provider_id=ollama_id,
            model_id="minicpm-v4.6:latest",
            capabilities={"text": True, "vision": True, "json_output": True},
        )
        _insert_model(
            conn,
            provider_id=groq_id,
            model_id="llama-3.2-90b-vision-preview",
            capabilities={"text": True, "vision": True, "json_output": True},
            pricing={"is_free": True},
        )
        bump_config_version(conn, actor="test", summary="output guard fallback test")

    get_ai_registry().invalidate()
    req_id = str(uuid.uuid4())
    req = StandardizedRequest(
        task_type="table_extraction",
        prompt="Extract cell 1",
        images=[b"\x89PNG\r\n\x1a\nfake"],
    )

    def transport_factory(prov: ProviderRecord) -> httpx.BaseTransport:
        def handler(http_req: httpx.Request) -> httpx.Response:
            if prov.provider_type == "ollama":
                return httpx.Response(
                    200,
                    json={
                        "model": "minicpm-v4.6:latest",
                        "message": {"content": "not valid json"},
                        "done": True,
                    },
                )
            return httpx.Response(
                200,
                json={
                    "model": "llama-3.2-90b-vision-preview",
                    "choices": [
                        {"message": {"content": json.dumps({"cells": [{"id": 1, "text": "CS101"}]})}}
                    ],
                    "usage": {"prompt_tokens": 20, "completion_tokens": 10},
                },
            )

        return httpx.MockTransport(handler)

    service = AIExecutionService()
    resp = service.execute(
        req,
        expected_ids={1},
        request_id=req_id,
        transport_factory=transport_factory,
    )
    assert resp.provider_id == groq_id
    assert json.loads(resp.text)["cells"][0]["text"] == "CS101"

    with database_module.database() as conn:
        usage = conn.execute(
            "SELECT * FROM ai.usage_logs WHERE request_id = %s::uuid",
            (req_id,),
        ).fetchone()
        assert usage is not None
        assert usage["fallback_used"] is True
        assert usage["attempts"] == 3  # Ollama (1 initial + 1 retry) + Groq (1)
        assert usage["category_requested"] == "auto"

        failures = conn.execute(
            "SELECT failure_kind FROM ai.model_failures WHERE provider_id = %s::uuid",
            (ollama_id,),
        ).fetchall()
        assert len(failures) == 2
        assert all(row["failure_kind"] == "invalid_response" for row in failures)


def test_embedding_skips_openrouter_meta_routers_and_honors_disabled_rows(monkeypatch):
    from app.ai.core.router import AIRouter

    monkeypatch.setattr(config_module, "AI_ENCRYPTION_KEY", "test-embedding-meta-key")
    monkeypatch.setattr(config_module, "LOCAL_MODELS", True)
    monkeypatch.setattr(config_module, "CLOUD_MODELS", True)

    with database_module.database() as conn:
        _clear_ai_tables(conn)
        ollama_id = _insert_provider(
            conn,
            name="Ollama Local",
            provider_type="ollama",
            category="local",
            base_url="http://localhost:11434",
            selected_model="nomic-embed-text",
            priority=10,
        )
        or_id = _insert_provider(
            conn,
            name="OpenRouter",
            provider_type="openrouter",
            category="cloud",
            base_url="https://openrouter.ai/api/v1",
            api_key="sk-or-v1-embed-test",
            settings_json={"zdr_required": True, "data_collection": "deny"},
            priority=30,
        )
        _insert_model(
            conn,
            provider_id=ollama_id,
            model_id="nomic-embed-text",
            capabilities={"text": False, "embeddings": True},
        )
        # Synced openrouter/free and openrouter/auto without embeddings capability
        _insert_model(
            conn,
            provider_id=or_id,
            model_id="openrouter/free",
            capabilities={"text": True, "vision": False, "embeddings": False},
            pricing={"is_free": True},
            zdr_eligible=True,
            is_enabled=True,
        )
        _insert_model(
            conn,
            provider_id=or_id,
            model_id="openrouter/auto",
            capabilities={"text": True, "vision": False, "embeddings": False},
            pricing={"is_free": False},
            zdr_eligible=True,
            is_enabled=True,
        )
        conn.execute(
            """UPDATE ai.routing_profiles
               SET allow_paid_fallback = TRUE,
                   updated_by = 'test'
               WHERE task_type = 'embedding'"""
        )
        bump_config_version(conn, actor="test", summary="embedding meta-router exclusion")

    get_ai_registry().invalidate()
    router = AIRouter()
    emb_req = StandardizedRequest(task_type="embedding", prompt="timetable chunk")

    # Local + cloud enabled: only Ollama embedding model is eligible; openrouter/free & auto are skipped
    cands = router.plan_candidates(emb_req)
    assert [(c.provider.id, c.model_id) for c in cands] == [(ollama_id, "nomic-embed-text")]

    # Cloud-only for embedding: neither openrouter/free nor openrouter/auto should be emitted
    assert router.plan_candidates(emb_req, category_lock="cloud_only") == []

    # Also verify unsynced openrouter/free + openrouter/auto are skipped for embedding
    with database_module.database() as conn:
        conn.execute("DELETE FROM ai.models WHERE provider_id = %s::uuid", (or_id,))
        bump_config_version(conn, actor="test", summary="unsynced openrouter embedding check")
    get_ai_registry().invalidate()
    assert router.plan_candidates(emb_req, category_lock="cloud_only") == []

    # Explicit is_enabled=False on openrouter/free row must be honored for chat/text tasks too
    with database_module.database() as conn:
        _insert_model(
            conn,
            provider_id=or_id,
            model_id="openrouter/free",
            capabilities={"text": True, "vision": True},
            pricing={"is_free": True},
            zdr_eligible=True,
            is_enabled=False,
        )
        bump_config_version(conn, actor="test", summary="disable openrouter/free row")
    get_ai_registry().invalidate()
    text_cands = router.plan_candidates(
        StandardizedRequest(task_type="text", prompt="hi"),
        category_lock="cloud_only",
    )
    assert all(c.model_id != "openrouter/free" for c in text_cands)


def test_model_override_targets_only_owning_provider_and_respects_allow_paid_fallback(monkeypatch):
    from app.ai.core.router import AIRouter

    monkeypatch.setattr(config_module, "AI_ENCRYPTION_KEY", "test-model-override-key")
    monkeypatch.setattr(config_module, "LOCAL_MODELS", True)
    monkeypatch.setattr(config_module, "CLOUD_MODELS", True)

    with database_module.database() as conn:
        _clear_ai_tables(conn)
        ollama_id = _insert_provider(
            conn,
            name="Ollama Local",
            provider_type="ollama",
            category="local",
            base_url="http://localhost:11434",
            selected_model="minicpm-v4.6:latest",
            priority=10,
        )
        groq_id = _insert_provider(
            conn,
            name="Groq Attested",
            provider_type="groq",
            category="cloud",
            base_url="https://api.groq.com/openai/v1",
            api_key="gsk_test_override",
            selected_model="llama-3.3-70b-versatile",
            zdr_attested=True,
            no_training_attested=True,
            priority=20,
        )
        openai_id = _insert_provider(
            conn,
            name="OpenAI Attested",
            provider_type="openai",
            category="cloud",
            base_url="https://api.openai.com/v1",
            api_key="sk-proj-test-override",
            selected_model="gpt-4o",
            zdr_attested=True,
            no_training_attested=True,
            priority=30,
        )
        _insert_provider(
            conn,
            name="OpenRouter",
            provider_type="openrouter",
            category="cloud",
            base_url="https://openrouter.ai/api/v1",
            api_key="sk-or-v1-test-override",
            settings_json={"zdr_required": True, "data_collection": "deny"},
            priority=40,
        )
        _insert_model(
            conn,
            provider_id=ollama_id,
            model_id="minicpm-v4.6:latest",
            capabilities={"text": True, "vision": True, "json_output": True},
        )
        _insert_model(
            conn,
            provider_id=groq_id,
            model_id="llama-3.3-70b-versatile",
            capabilities={"text": True, "json_output": True},
            pricing={"is_free": True},
        )
        _insert_model(
            conn,
            provider_id=openai_id,
            model_id="gpt-4o",
            capabilities={"text": True, "vision": True, "json_output": True},
            pricing={"prompt_per_1m": 2.5, "completion_per_1m": 10.0, "is_free": False},
        )
        bump_config_version(conn, actor="test", summary="model_override ownership test")

    get_ai_registry().invalidate()
    router = AIRouter()

    # Known free model_override targets ONLY owning provider (Groq), never Ollama/OpenAI/OpenRouter
    groq_only = router.plan_candidates(
        StandardizedRequest(
            task_type="text",
            prompt="Summarize",
            model_override="llama-3.3-70b-versatile",
        )
    )
    assert [(c.provider.id, c.model_id) for c in groq_only] == [
        (groq_id, "llama-3.3-70b-versatile")
    ]

    # Paid model_override must still respect allow_paid_fallback=False
    blocked_paid = router.plan_candidates(
        StandardizedRequest(
            task_type="text",
            prompt="Summarize",
            model_override="gpt-4o",
        )
    )
    assert blocked_paid == []

    # Paid model_override with allow_paid_fallback=True targets ONLY owning provider (OpenAI)
    allowed_paid = router.plan_candidates(
        StandardizedRequest(
            task_type="text",
            prompt="Summarize",
            model_override="gpt-4o",
        ),
        allow_paid_fallback=True,
    )
    assert [(c.provider.id, c.model_id, c.is_free_tier) for c in allowed_paid] == [
        (openai_id, "gpt-4o", False)
    ]

    # Disabled owning provider must NOT cause model_override to leak to unrelated active providers
    with database_module.database() as conn:
        conn.execute("UPDATE ai.providers SET is_active = FALSE WHERE id = %s::uuid", (openai_id,))
        bump_config_version(conn, actor="test", summary="disable openai owner")
    get_ai_registry().invalidate()
    disabled_owner = router.plan_candidates(
        StandardizedRequest(
            task_type="text",
            prompt="Summarize",
            model_override="gpt-4o",
        ),
        allow_paid_fallback=True,
    )
    assert disabled_owner == []


def test_openrouter_manual_mode_and_free_paid_flags_and_global_routing_lock(monkeypatch):
    from app.ai.core.router import AIRouter

    monkeypatch.setattr(config_module, "AI_ENCRYPTION_KEY", "test-openrouter-manual-key")
    monkeypatch.setattr(config_module, "LOCAL_MODELS", True)
    monkeypatch.setattr(config_module, "CLOUD_MODELS", True)

    with database_module.database() as conn:
        _clear_ai_tables(conn)
        ollama_id = _insert_provider(
            conn,
            name="Ollama Local",
            provider_type="ollama",
            category="local",
            base_url="http://localhost:11434",
            selected_model="llama3.2:latest",
            priority=10,
        )
        _insert_model(
            conn,
            provider_id=ollama_id,
            model_id="llama3.2:latest",
            capabilities={"text": True, "json_output": True},
        )
        or_id = _insert_provider(
            conn,
            name="OpenRouter Manual",
            provider_type="openrouter",
            category="cloud",
            base_url="https://openrouter.ai/api/v1",
            api_key="sk-or-v1-manualtest",
            selected_model="anthropic/claude-3.5-sonnet",
            settings_json={
                "selection_mode": "manual",
                "free_first": True,
                "paid_fallback": True,
                "zdr_required": True,
                "data_collection": "deny",
            },
            priority=20,
        )
        _insert_model(
            conn,
            provider_id=or_id,
            model_id="anthropic/claude-3.5-sonnet",
            capabilities={"text": True, "json_output": True},
            pricing={"prompt_per_1m": 3.0, "completion_per_1m": 15.0, "is_free": False},
            zdr_eligible=True,
        )
        # Global local_only with soft profile preferred_category='cloud' must enforce local_only
        conn.execute("UPDATE ai.settings SET default_routing_mode = 'local_only' WHERE id = 1")
        conn.execute(
            "UPDATE ai.routing_profiles SET preferred_category = 'cloud', allow_paid_fallback = TRUE WHERE task_type = 'text'"
        )
        bump_config_version(conn, actor="test", summary="local_only vs soft cloud profile")

    get_ai_registry().invalidate()
    router = AIRouter()
    local_locked = router.plan_candidates(StandardizedRequest(task_type="text", prompt="Hello"))
    assert [c.provider.category for c in local_locked] == ["local"]

    # Switch global to cloud_only with soft profile preferred_category='local' -> cloud_only wins
    with database_module.database() as conn:
        conn.execute("UPDATE ai.settings SET default_routing_mode = 'cloud_only' WHERE id = 1")
        conn.execute(
            "UPDATE ai.routing_profiles SET preferred_category = 'local', allow_paid_fallback = TRUE WHERE task_type = 'text'"
        )
        bump_config_version(conn, actor="test", summary="cloud_only vs soft local profile")
    get_ai_registry().invalidate()

    manual_paid = router.plan_candidates(StandardizedRequest(task_type="text", prompt="Hello"))
    assert [(c.provider.id, c.model_id, c.is_free_tier) for c in manual_paid] == [
        (or_id, "anthropic/claude-3.5-sonnet", False)
    ]

    # Manual paid selected_model must be blocked when allow_paid_fallback=False
    assert (
        router.plan_candidates(
            StandardizedRequest(task_type="text", prompt="Hello"),
            allow_paid_fallback=False,
        )
        == []
    )

    # Auto mode respects free_first=False and paid_fallback=False
    with database_module.database() as conn:
        conn.execute(
            """UPDATE ai.providers
               SET selected_model = '',
                   settings_json = %s::jsonb
               WHERE id = %s::uuid""",
            (
                json.dumps(
                    {
                        "selection_mode": "auto",
                        "free_first": False,
                        "paid_fallback": False,
                        "zdr_required": True,
                        "data_collection": "deny",
                    }
                ),
                or_id,
            ),
        )
        bump_config_version(conn, actor="test", summary="openrouter auto flags disabled")
    get_ai_registry().invalidate()

    assert (
        router.plan_candidates(
            StandardizedRequest(task_type="text", prompt="Hello"),
            allow_paid_fallback=True,
        )
        == []
    )


def test_probe_provider_reuses_models_and_failure_fallback_used_uses_max_idx(monkeypatch):
    from app.ai.core import model_manager
    from app.ai.core.registry import AISettingsRecord, RegistrySnapshot, RoutingProfileRecord
    from app.ai.core.routing_policy import RouteCandidate
    from app.ai.services.fallback_manager import FallbackManager

    monkeypatch.setattr(config_module, "AI_ENCRYPTION_KEY", "test-probe-reuse-key")
    models_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal models_calls
        if request.url.path.endswith("/models"):
            models_calls += 1
            return httpx.Response(200, json={"data": [{"id": "gpt-4o-mini"}]})
        return httpx.Response(404)

    conn_res, models = model_manager.probe_provider(
        "openai",
        category="cloud",
        base_url="https://api.openai.com/v1",
        api_key="sk-proj-test",
        transport=httpx.MockTransport(handler),
    )
    assert conn_res.ok is True
    assert len(models) == 1
    assert models_calls == 1

    # Failure path: candidate 0 fails with budget_exceeded after 1 retry/attempt, candidate 1 never tried -> fallback_used=False
    with database_module.database() as conn:
        _clear_ai_tables(conn)
        p1_id = _insert_provider(
            conn,
            name="Paid 1",
            provider_type="openai",
            category="cloud",
            base_url="https://api.openai.com/v1",
            api_key="sk-proj-p1",
            selected_model="gpt-4o",
            zdr_attested=True,
            no_training_attested=True,
        )
        p2_id = _insert_provider(
            conn,
            name="Paid 2",
            provider_type="openai",
            category="cloud",
            base_url="https://api.openai.com/v1",
            api_key="sk-proj-p2",
            selected_model="gpt-4o-mini",
            zdr_attested=True,
            no_training_attested=True,
        )
        get_ai_registry().invalidate()
        snap = get_ai_registry().get_snapshot()

    cands = [
        RouteCandidate(
            provider=snap.providers_by_id[p1_id],
            model=None,
            model_id="gpt-4o",
            is_free_tier=False,
            is_openrouter_auto_paid=False,
            max_retries=1,
            score=100.0,
        ),
        RouteCandidate(
            provider=snap.providers_by_id[p2_id],
            model=None,
            model_id="gpt-4o-mini",
            is_free_tier=False,
            is_openrouter_auto_paid=False,
            max_retries=0,
            score=90.0,
        ),
    ]
    req_id = str(uuid.uuid4())
    with pytest.raises(ProviderError):
        FallbackManager().execute_candidates(
            cands,
            StandardizedRequest(task_type="text", prompt="Hi"),
            RegistrySnapshot(
                config_version=snap.config_version,
                settings=AISettingsRecord(daily_budget_usd=0.0, require_zdr_for_cloud=True, deny_training_providers=True),
                providers=snap.providers,
                providers_by_id=snap.providers_by_id,
                models=snap.models,
                models_by_provider=snap.models_by_provider,
                routing_profiles={"text": RoutingProfileRecord(task_type="text", allow_paid_fallback=True, max_retries=1)},
                guardrails=snap.guardrails,
                loaded_at=0.0,
            ),
            request_id=req_id,
            transport_factory=lambda _rec: httpx.MockTransport(
                lambda _req: httpx.Response(402, json={"error": {"message": "Insufficient credits"}})
            ),
            sleep_fn=lambda _s: None,
        )
    with database_module.database() as conn:
        usage = conn.execute(
            "SELECT fallback_used FROM ai.usage_logs WHERE request_id = %s::uuid",
            (req_id,),
        ).fetchone()
    assert usage is not None
    assert usage["fallback_used"] is False

