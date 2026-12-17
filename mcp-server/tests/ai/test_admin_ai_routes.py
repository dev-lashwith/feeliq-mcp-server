from __future__ import annotations

import json
import uuid
from typing import Any

from fastapi.testclient import TestClient
import httpx
import pytest

import app.admin.admin_main as admin_main
import app.core.config as config_module
import app.core.database as database_module
import app.security.admin_security as admin_security
from app.ai.core import model_manager
from app.ai.core.registry import get_ai_registry
from app.ai.providers.base import ConnectionTestResult, ModelDescriptor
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
    conn.execute(
        """UPDATE ai.routing_profiles
           SET preferred_category = 'auto',
               preferred_provider_id = NULL,
               preferred_model_id = NULL,
               allow_paid_fallback = FALSE,
               max_retries = 2,
               pii_mode = 'redact_sensitive',
               require_output_validation = CASE
                   WHEN task_type IN ('document', 'table_extraction') THEN TRUE
                   ELSE FALSE
               END,
               is_active = TRUE,
               updated_by = 'system'"""
    )
    conn.execute(
        """UPDATE ai.guardrails
           SET is_enabled = TRUE,
               updated_by = 'system'"""
    )


def _setup_admin_client(monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, dict[str, str], str]:
    monkeypatch.setattr(config_module, "AI_ENCRYPTION_KEY", "test-admin-ai-master-key")
    get_ai_registry().invalidate()

    database_module.initialize_database()
    admin_email = "ai-admin@localhost"
    raw_token = "test-admin-session-token-12345"
    with database_module.database() as conn:
        _clear_ai_tables(conn)
        conn.execute(
            """INSERT INTO access.admin_users(email, display_name, password_hash, role, is_active)
               VALUES (%s, %s, %s, 'superadmin', TRUE)
               ON CONFLICT (email) DO UPDATE SET is_active = TRUE""",
            (admin_email, "AI Admin", admin_security.hash_password("SuperAdminPass123!")),
        )
        admin_row = conn.execute(
            "SELECT id FROM access.admin_users WHERE email = %s",
            (admin_email,),
        ).fetchone()
        assert admin_row is not None
        conn.execute(
            """INSERT INTO access.admin_sessions(
                   token_hash, admin_user_id, expires_at, ip_address, user_agent, last_seen_at, created_by, updated_by
               )
               VALUES (%s, %s, '2099-01-01T00:00:00+00:00', '127.0.0.1', 'pytest', '2026-01-01T00:00:00+00:00', %s, %s)""",
            (admin_security.token_hash(raw_token), admin_row["id"], admin_email, admin_email),
        )

    client = TestClient(admin_main.app)
    headers = {"Authorization": f"Bearer {raw_token}"}
    return client, headers, admin_email


def test_admin_ai_routes_require_authentication(monkeypatch: pytest.MonkeyPatch):
    client, _headers, _email = _setup_admin_client(monkeypatch)
    fake_uuid = str(uuid.uuid4())

    endpoints = [
        ("GET", "/admin/ai/master-status", None),
        ("GET", "/admin/ai/providers", None),
        ("POST", "/admin/ai/providers", {"name": "X", "provider_type": "ollama", "category": "local"}),
        ("PATCH", f"/admin/ai/providers/{fake_uuid}", {"is_active": False}),
        ("DELETE", f"/admin/ai/providers/{fake_uuid}", None),
        ("POST", "/admin/ai/providers/probe", {"provider_type": "ollama", "category": "local"}),
        ("POST", f"/admin/ai/providers/{fake_uuid}/test", None),
        ("POST", f"/admin/ai/providers/{fake_uuid}/refresh-models", None),
        ("GET", f"/admin/ai/providers/{fake_uuid}/models", None),
        ("PATCH", f"/admin/ai/providers/{fake_uuid}/models/{fake_uuid}", {"is_enabled": False}),
        ("GET", "/admin/ai/settings", None),
        ("PUT", "/admin/ai/settings", {"default_routing_mode": "local_first"}),
        ("GET", "/admin/ai/routing-profiles", None),
        ("PUT", "/admin/ai/routing-profiles/text", {"preferred_category": "local"}),
        ("GET", "/admin/ai/guardrails", None),
        ("PUT", "/admin/ai/guardrails", {"policy_key": "system_limits", "scope": "system", "config_json": {}, "is_enabled": True}),
        ("GET", "/admin/ai/versions", None),
        ("POST", "/admin/ai/versions/1/rollback", None),
        ("GET", "/admin/ai/analytics", None),
    ]

    for method, path, body in endpoints:
        res_unauth = client.request(method, path, json=body)
        assert res_unauth.status_code == 401, f"{method} {path} did not reject unauthenticated request"

        res_bad = client.request(
            method,
            path,
            json=body,
            headers={"Authorization": "Bearer invalid-token"},
        )
        assert res_bad.status_code == 401, f"{method} {path} did not reject invalid token"


def test_master_status_and_encryption_key_sources(monkeypatch: pytest.MonkeyPatch, tmp_path):
    client, headers, _email = _setup_admin_client(monkeypatch)

    resp = client.get("/admin/ai/master-status", headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["local_models_enabled"] == bool(config_module.LOCAL_MODELS)
    assert data["cloud_models_enabled"] == bool(config_module.CLOUD_MODELS)
    assert data["config_version"] == 1
    assert data["encryption_key_source"] == "env_ai_key"
    assert data["encryption_configured"] is True

    monkeypatch.setattr(config_module, "AI_ENCRYPTION_KEY", "")
    monkeypatch.setattr(config_module, "MCP_KEY_PEPPER", "pepper-secret")
    resp_pepper = client.get("/admin/ai/master-status", headers=headers)
    assert resp_pepper.status_code == 200
    assert resp_pepper.json()["encryption_key_source"] == "env_pepper"
    assert resp_pepper.json()["encryption_configured"] is True

    monkeypatch.setattr(config_module, "MCP_KEY_PEPPER", "")
    monkeypatch.setattr(config_module, "STORAGE_ROOT", tmp_path)
    resp_local = client.get("/admin/ai/master-status", headers=headers)
    assert resp_local.status_code == 200
    assert resp_local.json()["encryption_key_source"] == "local_file"
    assert resp_local.json()["encryption_configured"] is False


def test_provider_crud_secret_masking_attestation_and_audit(monkeypatch: pytest.MonkeyPatch):
    client, headers, admin_email = _setup_admin_client(monkeypatch)

    raw_secret = "sk-or-v1-supersecret9876543210"
    create_resp = client.post(
        "/admin/ai/providers",
        headers=headers,
        json={
            "name": "OpenRouter Primary",
            "provider_type": "openrouter",
            "category": "cloud",
            "base_url": "https://openrouter.ai/api/v1",
            "api_key": raw_secret,
            "selected_model": "openrouter/free",
            "settings_json": {"zdr_required": True, "data_collection": "deny"},
            "zdr_attested": False,
            "no_training_attested": False,
            "is_active": True,
            "is_default": True,
            "priority": 20,
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    created = create_resp.json()
    provider_id = created["id"]

    # Secret hygiene on response
    serialized_create = json.dumps(created)
    assert raw_secret not in serialized_create
    assert "api_key" not in created
    assert "encrypted_api_key" not in created
    assert created["has_api_key"] is True
    assert created["key_hint"] == "...3210"
    assert created["attested_by"] is None
    assert created["attested_at"] is None
    assert created["is_default"] is True

    # Verify DB stores encrypted secret and audit log never exposes plaintext/ciphertext
    with database_module.database() as conn:
        db_row = conn.execute("SELECT encrypted_api_key FROM ai.providers WHERE id = %s::uuid", (provider_id,)).fetchone()
        assert db_row is not None
        assert db_row["encrypted_api_key"] != raw_secret
        assert decrypt_secret(db_row["encrypted_api_key"]) == raw_secret

        audit_rows = conn.execute(
            "SELECT action, details_json FROM ai.audit_logs ORDER BY id ASC"
        ).fetchall()
        audit_text = json.dumps(audit_rows)
        assert raw_secret not in audit_text
        assert db_row["encrypted_api_key"] not in audit_text
        assert any(r["action"] == "provider.created" for r in audit_rows)
        assert any(r["action"] == "config_version.bump" for r in audit_rows)

        cfg = conn.execute("SELECT config_version FROM ai.settings WHERE id = 1").fetchone()
        assert cfg is not None and cfg["config_version"] == 2

    # Duplicate name -> 409
    dup_resp = client.post(
        "/admin/ai/providers",
        headers=headers,
        json={
            "name": "OpenRouter Primary",
            "provider_type": "openrouter",
            "category": "cloud",
            "base_url": "https://openrouter.ai/api/v1",
        },
    )
    assert dup_resp.status_code == 409

    # Create a second cloud provider as default -> clears sibling cloud is_default
    groq_secret = "gsk_test_groq_key_abcd"
    groq_resp = client.post(
        "/admin/ai/providers",
        headers=headers,
        json={
            "name": "Groq Cloud",
            "provider_type": "groq",
            "category": "cloud",
            "base_url": "https://api.groq.com/openai/v1",
            "api_key": groq_secret,
            "selected_model": "qwen/qwen3.8-27b",
            "is_default": True,
            "priority": 15,
        },
    )
    assert groq_resp.status_code == 201
    groq_id = groq_resp.json()["id"]

    # Create a local default provider -> does NOT clear cloud default
    ollama_resp = client.post(
        "/admin/ai/providers",
        headers=headers,
        json={
            "name": "Ollama Local",
            "provider_type": "ollama",
            "category": "local",
            "base_url": "http://localhost:11434",
            "selected_model": "minicpm-v4.6:latest",
            "is_default": True,
            "priority": 10,
        },
    )
    assert ollama_resp.status_code == 201

    list_resp = client.get("/admin/ai/providers", headers=headers)
    assert list_resp.status_code == 200
    providers_by_id = {p["id"]: p for p in list_resp.json()}
    assert raw_secret not in json.dumps(list_resp.json())
    assert groq_secret not in json.dumps(list_resp.json())
    assert providers_by_id[provider_id]["is_default"] is False
    assert providers_by_id[groq_id]["is_default"] is True
    assert providers_by_id[ollama_resp.json()["id"]]["is_default"] is True

    # PATCH with empty api_key preserves existing encrypted key, and sets attestations
    patch_resp = client.patch(
        f"/admin/ai/providers/{provider_id}",
        headers=headers,
        json={
            "api_key": "",
            "zdr_attested": True,
            "no_training_attested": True,
            "privacy_notes": "OpenRouter ZDR enterprise policy confirmed",
            "is_default": True,
        },
    )
    assert patch_resp.status_code == 200
    patched = patch_resp.json()
    assert patched["has_api_key"] is True
    assert patched["key_hint"] == "...3210"
    assert patched["zdr_attested"] is True
    assert patched["no_training_attested"] is True
    assert patched["attested_by"] == admin_email
    assert patched["attested_at"] is not None
    assert patched["is_default"] is True

    with database_module.database() as conn:
        db_row = conn.execute("SELECT encrypted_api_key FROM ai.providers WHERE id = %s::uuid", (provider_id,)).fetchone()
        assert db_row is not None
        assert decrypt_secret(db_row["encrypted_api_key"]) == raw_secret

    # PATCH rotating api_key, then clearing attestation, then clearing api_key
    new_secret = "sk-or-v1-rotated5555"
    rot_resp = client.patch(
        f"/admin/ai/providers/{provider_id}",
        headers=headers,
        json={"api_key": new_secret},
    )
    assert rot_resp.status_code == 200
    assert rot_resp.json()["key_hint"] == "...5555"
    assert new_secret not in json.dumps(rot_resp.json())

    clear_resp = client.patch(
        f"/admin/ai/providers/{provider_id}",
        headers=headers,
        json={"clear_api_key": True, "zdr_attested": False, "no_training_attested": False},
    )
    assert clear_resp.status_code == 200
    assert clear_resp.json()["has_api_key"] is False
    assert clear_resp.json()["key_hint"] == ""
    assert clear_resp.json()["attested_by"] is None
    assert clear_resp.json()["attested_at"] is None

    # DELETE provider
    del_resp = client.delete(f"/admin/ai/providers/{groq_id}", headers=headers)
    assert del_resp.status_code == 200
    assert del_resp.json()["deleted"] is True
    assert client.delete(f"/admin/ai/providers/{groq_id}", headers=headers).status_code == 404


def test_provider_privacy_and_category_validation_blocks_silent_bypass(monkeypatch: pytest.MonkeyPatch):
    client, headers, _email = _setup_admin_client(monkeypatch)

    # 1. Cloud provider_type cannot masquerade as local category
    bad_cat = client.post(
        "/admin/ai/providers",
        headers=headers,
        json={
            "name": "Sneaky OpenRouter",
            "provider_type": "openrouter",
            "category": "local",
            "base_url": "https://openrouter.ai/api/v1",
        },
    )
    assert bad_cat.status_code == 422

    # 2. Local provider_type cannot masquerade as cloud category
    bad_local = client.post(
        "/admin/ai/providers",
        headers=headers,
        json={
            "name": "Sneaky Ollama",
            "provider_type": "ollama",
            "category": "cloud",
            "base_url": "http://localhost:11434",
        },
    )
    assert bad_local.status_code == 422

    # 3. Probe also rejects category mismatch
    bad_probe = client.post(
        "/admin/ai/providers/probe",
        headers=headers,
        json={
            "provider_type": "openai",
            "category": "local",
            "base_url": "https://api.openai.com/v1",
        },
    )
    assert bad_probe.status_code == 422

    # 4. OpenRouter disabling ZDR or data_collection='deny' is rejected when global ZDR/deny-training is active
    bad_or_zdr = client.post(
        "/admin/ai/providers",
        headers=headers,
        json={
            "name": "Unprotected OpenRouter",
            "provider_type": "openrouter",
            "category": "cloud",
            "base_url": "https://openrouter.ai/api/v1",
            "settings_json": {"zdr_required": False},
        },
    )
    assert bad_or_zdr.status_code == 422

    bad_or_dc = client.post(
        "/admin/ai/providers",
        headers=headers,
        json={
            "name": "Data Collecting OpenRouter",
            "provider_type": "openrouter",
            "category": "cloud",
            "base_url": "https://openrouter.ai/api/v1",
            "settings_json": {"data_collection": "allow"},
        },
    )
    assert bad_or_dc.status_code == 422

    # Non-boolean zdr_required (e.g. string "false") is also rejected
    bad_type = client.post(
        "/admin/ai/providers",
        headers=headers,
        json={
            "name": "Bad Type OpenRouter",
            "provider_type": "openrouter",
            "category": "cloud",
            "base_url": "https://openrouter.ai/api/v1",
            "settings_json": {"zdr_required": "false"},
        },
    )
    assert bad_type.status_code == 422

    # Valid OpenRouter create, then PATCH attempting to disable zdr_required -> 422
    ok_or = client.post(
        "/admin/ai/providers",
        headers=headers,
        json={
            "name": "Strict OpenRouter",
            "provider_type": "openrouter",
            "category": "cloud",
            "base_url": "https://openrouter.ai/api/v1",
            "settings_json": {"zdr_required": True, "data_collection": "deny"},
        },
    )
    assert ok_or.status_code == 201
    or_id = ok_or.json()["id"]

    bypass_patch = client.patch(
        f"/admin/ai/providers/{or_id}",
        headers=headers,
        json={"settings_json": {"zdr_required": False, "data_collection": "allow"}},
    )
    assert bypass_patch.status_code == 422

    # Invalid URL scheme -> 422
    bad_url = client.post(
        "/admin/ai/providers",
        headers=headers,
        json={
            "name": "File URL Provider",
            "provider_type": "custom_local",
            "category": "local",
            "base_url": "file:///etc/passwd",
        },
    )
    assert bad_url.status_code == 422


def test_probe_test_refresh_and_model_filtering(monkeypatch: pytest.MonkeyPatch):
    client, headers, _email = _setup_admin_client(monkeypatch)

    probe_secret = "sk-or-v1-probeonly7777"
    seen_probe_keys: list[str | None] = []

    def fake_probe_provider(provider_or_type, **kwargs):
        seen_probe_keys.append(kwargs.get("api_key"))
        return (
            ConnectionTestResult(
                ok=True,
                status="connected",
                message="Connected cleanly",
                latency_ms=34,
                discovered_models=2,
            ),
            [
                ModelDescriptor(
                    model_id="openrouter/free",
                    display_name="OpenRouter Free Router",
                    capabilities={"text": True, "vision": True, "ocr": True},
                    context_length=128000,
                    pricing={"is_free": True, "prompt_per_1m": 0.0, "completion_per_1m": 0.0},
                    zdr_eligible=True,
                ),
                ModelDescriptor(
                    model_id="meta-llama/llama-3.3-70b-instruct",
                    display_name="Llama 3.3 70B",
                    capabilities={"text": True, "vision": False},
                    context_length=131072,
                    pricing={"is_free": False, "prompt_per_1m": 0.2, "completion_per_1m": 0.4},
                    zdr_eligible=False,
                ),
            ],
        )

    monkeypatch.setattr(model_manager, "probe_provider", fake_probe_provider)

    probe_resp = client.post(
        "/admin/ai/providers/probe",
        headers=headers,
        json={
            "provider_type": "openrouter",
            "category": "cloud",
            "base_url": "https://openrouter.ai/api/v1",
            "api_key": probe_secret,
        },
    )
    assert probe_resp.status_code == 200, probe_resp.text
    probe_data = probe_resp.json()
    assert probe_data["ok"] is True
    assert probe_data["discovered_models"] == 2
    assert len(probe_data["models"]) == 2
    assert probe_secret not in json.dumps(probe_data)
    assert seen_probe_keys == [probe_secret]
    # Probe must NOT persist any provider row
    assert client.get("/admin/ai/providers", headers=headers).json() == []

    # Create provider, then test & refresh models using mocked OpenRouter transport
    create_resp = client.post(
        "/admin/ai/providers",
        headers=headers,
        json={
            "name": "OpenRouter Mocked",
            "provider_type": "openrouter",
            "category": "cloud",
            "base_url": "https://openrouter.ai/api/v1",
            "api_key": "sk-or-v1-livekey8888",
            "selected_model": "openrouter/free",
        },
    )
    assert create_resp.status_code == 201
    provider_id = create_resp.json()["id"]

    def fake_test_connection(pid: str, actor: str = "admin", **kwargs):
        with database_module.database() as conn:
            conn.execute(
                "UPDATE ai.providers SET status = 'connected', last_error = NULL, last_tested_at = NOW() WHERE id = %s::uuid",
                (pid,),
            )
            conn.execute(
                """INSERT INTO ai.audit_logs (actor, action, target_type, target_id, details_json, created_by, updated_by)
                   VALUES (%s, 'provider.test_connection', 'provider', %s, '{"ok": true}'::jsonb, %s, %s)""",
                (actor, pid, actor, actor),
            )
        return ConnectionTestResult(ok=True, status="connected", message="OK", latency_ms=25, discovered_models=3)

    monkeypatch.setattr(model_manager, "test_provider_connection", fake_test_connection)
    test_resp = client.post(f"/admin/ai/providers/{provider_id}/test", headers=headers)
    assert test_resp.status_code == 200
    assert test_resp.json()["ok"] is True
    assert test_resp.json()["status"] == "connected"

    # Mock refresh_provider_models via httpx.MockTransport passed through build_provider
    def transport_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "qwen/qwen2.5-vl-72b-instruct",
                            "name": "Qwen 2.5 VL 72B",
                            "context_length": 32768,
                            "architecture": {"modality": "text+image->text", "input_modalities": ["text", "image"]},
                            "pricing": {"prompt": "0", "completion": "0"},
                        },
                        {
                            "id": "openai/gpt-4o-mini",
                            "name": "GPT-4o Mini",
                            "context_length": 128000,
                            "architecture": {"modality": "text+image->text", "input_modalities": ["text", "image"]},
                            "pricing": {"prompt": "0.00000015", "completion": "0.0000006"},
                        },
                        {
                            "id": "deepseek/deepseek-chat",
                            "name": "DeepSeek Chat",
                            "context_length": 64000,
                            "architecture": {"modality": "text->text", "input_modalities": ["text"]},
                            "pricing": {"prompt": "0.0000002", "completion": "0.0000004"},
                        },
                    ]
                },
            )
        if "/endpoints" in request.url.path:
            if "qwen2.5-vl" in request.url.path:
                return httpx.Response(200, json={"data": {"endpoints": [{"zdr": True}]}})
            if "gpt-4o-mini" in request.url.path:
                return httpx.Response(200, json={"data": {"endpoints": [{"zdr": False}]}})
            return httpx.Response(200, json={"data": {"endpoints": [{"zdr": True}]}})
        return httpx.Response(404)

    real_build_provider = model_manager.build_provider
    monkeypatch.setattr(
        model_manager,
        "build_provider",
        lambda rec, decrypted_key="", transport=None: real_build_provider(
            rec, decrypted_key=decrypted_key, transport=httpx.MockTransport(transport_handler)
        ),
    )

    refresh_resp = client.post(f"/admin/ai/providers/{provider_id}/refresh-models", headers=headers)
    assert refresh_resp.status_code == 200, refresh_resp.text
    refreshed_models = refresh_resp.json()
    assert len(refreshed_models) == 3

    # Filter by q
    q_resp = client.get(f"/admin/ai/providers/{provider_id}/models?q=qwen", headers=headers)
    assert q_resp.status_code == 200
    assert [m["model_id"] for m in q_resp.json()] == ["qwen/qwen2.5-vl-72b-instruct"]

    # Filter by capability=vision
    vis_resp = client.get(f"/admin/ai/providers/{provider_id}/models?capability=vision", headers=headers)
    assert vis_resp.status_code == 200
    assert {m["model_id"] for m in vis_resp.json()} == {"qwen/qwen2.5-vl-72b-instruct", "openai/gpt-4o-mini"}

    # Filter by zdr_only=true
    zdr_resp = client.get(f"/admin/ai/providers/{provider_id}/models?zdr_only=true", headers=headers)
    assert zdr_resp.status_code == 200
    assert {m["model_id"] for m in zdr_resp.json()} == {"qwen/qwen2.5-vl-72b-instruct", "deepseek/deepseek-chat"}

    # Combined capability + zdr_only
    combo_resp = client.get(f"/admin/ai/providers/{provider_id}/models?capability=vision&zdr_only=true", headers=headers)
    assert combo_resp.status_code == 200
    assert [m["model_id"] for m in combo_resp.json()] == ["qwen/qwen2.5-vl-72b-instruct"]

    # Toggle model is_enabled
    target_model = combo_resp.json()[0]
    toggle_resp = client.patch(
        f"/admin/ai/providers/{provider_id}/models/{target_model['id']}",
        headers=headers,
        json={"is_enabled": False},
    )
    assert toggle_resp.status_code == 200
    assert toggle_resp.json()["is_enabled"] is False


def test_settings_routing_profiles_guardrails_and_rollback_preserves_key(monkeypatch: pytest.MonkeyPatch):
    client, headers, _email = _setup_admin_client(monkeypatch)

    secret = "sk-or-v1-keepme9999"
    p_resp = client.post(
        "/admin/ai/providers",
        headers=headers,
        json={
            "name": "Rollback OpenRouter",
            "provider_type": "openrouter",
            "category": "cloud",
            "base_url": "https://openrouter.ai/api/v1",
            "api_key": secret,
            "selected_model": "qwen/qwen2.5-vl-72b-instruct",
            "zdr_attested": True,
            "no_training_attested": True,
            "is_default": True,
        },
    )
    assert p_resp.status_code == 201
    provider_id = p_resp.json()["id"]

    # Insert a model row for routing profile test
    with database_module.database() as conn:
        m_row = conn.execute(
            """INSERT INTO ai.models (provider_id, model_id, display_name, is_enabled, created_by, updated_by)
               VALUES (%s::uuid, 'qwen/qwen2.5-vl-72b-instruct', 'Qwen VL', TRUE, 'test', 'test')
               RETURNING id""",
            (provider_id,),
        ).fetchone()
        assert m_row is not None
        model_row_id = str(m_row["id"])

    # Baseline version after provider creation
    versions_before = client.get("/admin/ai/versions", headers=headers).json()
    baseline_version = versions_before[0]["version_number"]
    assert baseline_version == 2

    # Update settings
    s_get = client.get("/admin/ai/settings", headers=headers)
    assert s_get.status_code == 200
    assert s_get.json()["default_routing_mode"] == "auto"

    s_put = client.put(
        "/admin/ai/settings",
        headers=headers,
        json={
            "default_routing_mode": "local_first",
            "default_timeout_seconds": 90,
            "daily_budget_usd": 2.5,
        },
    )
    assert s_put.status_code == 200
    assert s_put.json()["default_routing_mode"] == "local_first"
    assert s_put.json()["default_timeout_seconds"] == 90
    assert s_put.json()["daily_budget_usd"] == pytest.approx(2.5)
    assert s_put.json()["require_zdr_for_cloud"] is True

    # Update routing profile
    rp_list = client.get("/admin/ai/routing-profiles", headers=headers)
    assert rp_list.status_code == 200
    assert len(rp_list.json()) >= 8

    rp_put = client.put(
        "/admin/ai/routing-profiles/table_extraction",
        headers=headers,
        json={
            "preferred_category": "cloud",
            "preferred_provider_id": provider_id,
            "preferred_model_id": model_row_id,
            "allow_paid_fallback": True,
            "max_retries": 4,
            "pii_mode": "block_external",
        },
    )
    assert rp_put.status_code == 200
    assert rp_put.json()["preferred_category"] == "cloud"
    assert rp_put.json()["allow_paid_fallback"] is True
    assert rp_put.json()["require_output_validation"] is True

    # Update guardrails (single and list)
    gr_list = client.get("/admin/ai/guardrails", headers=headers)
    assert gr_list.status_code == 200
    assert len(gr_list.json()) >= 3

    gr_put = client.put(
        "/admin/ai/guardrails",
        headers=headers,
        json={
            "policy_key": "ai_privacy_and_cost",
            "scope": "ai",
            "config_json": {"max_paid_cost_per_request_usd": 0.05},
            "is_enabled": False,
        },
    )
    assert gr_put.status_code == 200
    assert gr_put.json()["is_enabled"] is False

    # Mutate provider selected_model
    client.patch(
        f"/admin/ai/providers/{provider_id}",
        headers=headers,
        json={"selected_model": "broken/model-v2"},
    )

    # Verify versions list contains snapshots without any secret
    vers = client.get("/admin/ai/versions?include_snapshot=true", headers=headers)
    assert vers.status_code == 200
    assert secret not in json.dumps(vers.json())

    # Rollback to baseline_version
    rb = client.post(f"/admin/ai/versions/{baseline_version}/rollback", headers=headers)
    assert rb.status_code == 200
    assert rb.json()["rolled_back_to"] == baseline_version
    assert rb.json()["config_version"] > baseline_version

    # Verify restored state AND preserved encrypted_api_key
    restored_provider = [p for p in client.get("/admin/ai/providers", headers=headers).json() if p["id"] == provider_id][0]
    assert restored_provider["selected_model"] == "qwen/qwen2.5-vl-72b-instruct"
    assert restored_provider["has_api_key"] is True
    assert restored_provider["key_hint"] == "...9999"

    with database_module.database() as conn:
        db_row = conn.execute("SELECT encrypted_api_key FROM ai.providers WHERE id = %s::uuid", (provider_id,)).fetchone()
        assert db_row is not None
        assert decrypt_secret(db_row["encrypted_api_key"]) == secret

        audit_actions = [r["action"] for r in conn.execute("SELECT action FROM ai.audit_logs").fetchall()]
        assert "settings.updated" in audit_actions
        assert "routing_profile.updated" in audit_actions
        assert "guardrails.updated" in audit_actions
        assert "config_version.rollback" in audit_actions

    restored_settings = client.get("/admin/ai/settings", headers=headers).json()
    assert restored_settings["default_routing_mode"] == "auto"
    assert restored_settings["default_timeout_seconds"] == 120

    restored_profiles = {p["task_type"]: p for p in client.get("/admin/ai/routing-profiles", headers=headers).json()}
    assert restored_profiles["table_extraction"]["preferred_category"] == "auto"
    assert restored_profiles["table_extraction"]["allow_paid_fallback"] is False

    restored_guardrails = {g["policy_key"]: g for g in client.get("/admin/ai/guardrails", headers=headers).json()}
    assert restored_guardrails["ai_privacy_and_cost"]["is_enabled"] is True

    # Non-existent version rollback -> 404
    assert client.post("/admin/ai/versions/99999/rollback", headers=headers).status_code == 404


def test_analytics_windows_breakdown_and_sanitized_failures(monkeypatch: pytest.MonkeyPatch):
    client, headers, _email = _setup_admin_client(monkeypatch)

    with database_module.database() as conn:
        local_row = conn.execute(
            """INSERT INTO ai.providers (name, provider_type, category, base_url, selected_model, created_by, updated_by)
               VALUES ('Local Ollama', 'ollama', 'local', 'http://localhost:11434', 'minicpm-v4.6:latest', 'test', 'test')
               RETURNING id"""
        ).fetchone()
        assert local_row is not None
        local_pid = local_row["id"]
        cloud_row = conn.execute(
            """INSERT INTO ai.providers (name, provider_type, category, base_url, encrypted_api_key, key_hint, selected_model, created_by, updated_by)
               VALUES ('OpenRouter Analytics', 'openrouter', 'cloud', 'https://openrouter.ai/api/v1', %s, '...1234', 'openrouter/free', 'test', 'test')
               RETURNING id""",
            (encrypt_secret("sk-or-v1-analytics1234"),),
        ).fetchone()
        assert cloud_row is not None
        cloud_pid = cloud_row["id"]

        # 1. Local free success within 24h
        conn.execute(
            """INSERT INTO ai.usage_logs (
                   request_id, task_type, category_requested, provider_id, provider_type,
                   requested_model, resolved_model, is_free, input_tokens, output_tokens,
                   latency_ms, success, created_by, updated_by, created_at
               )
               VALUES (%s::uuid, 'table_extraction', 'local', %s::uuid, 'ollama', 'minicpm-v4.6:latest', 'minicpm-v4.6:latest', TRUE, 500, 100, 200, TRUE, 'test', 'test', NOW() - INTERVAL '2 hours')""",
            (str(uuid.uuid4()), local_pid),
        )

        # 2. Cloud free success within 24h
        conn.execute(
            """INSERT INTO ai.usage_logs (
                   request_id, task_type, category_requested, provider_id, provider_type,
                   requested_model, resolved_model, is_free, input_tokens, output_tokens,
                   latency_ms, success, created_by, updated_by, created_at
               )
               VALUES (%s::uuid, 'document', 'cloud', %s::uuid, 'openrouter', 'openrouter/free', 'qwen/qwen2.5-vl-72b:free', TRUE, 1000, 250, 400, TRUE, 'test', 'test', NOW() - INTERVAL '3 hours')""",
            (str(uuid.uuid4()), cloud_pid),
        )

        # 3. Cloud paid success within 24h with cost_log
        paid_row = conn.execute(
            """INSERT INTO ai.usage_logs (
                   request_id, task_type, category_requested, provider_id, provider_type,
                   requested_model, resolved_model, is_free, input_tokens, output_tokens,
                   latency_ms, success, created_by, updated_by, created_at
               )
               VALUES (%s::uuid, 'document', 'cloud', %s::uuid, 'openrouter', 'openai/gpt-4o', 'openai/gpt-4o', FALSE, 2000, 500, 600, TRUE, 'test', 'test', NOW() - INTERVAL '1 hour')
               RETURNING id""",
            (str(uuid.uuid4()), cloud_pid),
        ).fetchone()
        assert paid_row is not None
        paid_usage_id = paid_row["id"]
        conn.execute(
            """INSERT INTO ai.cost_logs (
                   usage_log_id, provider_id, model_id, estimated_cost_usd, reported_cost_usd, billing_period, created_by, updated_by, created_at
               )
               VALUES (%s, %s::uuid, 'openai/gpt-4o', 0.0125, 0.0150, '2026-12', 'test', 'test', NOW() - INTERVAL '1 hour')""",
            (paid_usage_id, cloud_pid),
        )

        # 4. Cloud paid failure within 24h
        conn.execute(
            """INSERT INTO ai.usage_logs (
                   request_id, task_type, category_requested, provider_id, provider_type,
                   requested_model, resolved_model, is_free, input_tokens, output_tokens,
                   latency_ms, success, error_code, error_message, created_by, updated_by, created_at
               )
               VALUES (%s::uuid, 'document', 'cloud', %s::uuid, 'openrouter', 'openai/gpt-4o', 'openai/gpt-4o', FALSE, 100, 0, 800, FALSE, 'rate_limit', '429 with Bearer sk-or-v1-leaked9999', 'test', 'test', NOW() - INTERVAL '30 minutes')""",
            (str(uuid.uuid4()), cloud_pid),
        )
        conn.execute(
            """INSERT INTO ai.model_failures (
                   provider_id, model_id, task_type, failure_kind, error_summary, created_by, updated_by, created_at
               )
               VALUES (%s::uuid, 'openai/gpt-4o', 'document', 'rate_limit', 'Upstream error Authorization: Bearer sk-or-v1-leaked9999 rate limited', 'test', 'test', NOW() - INTERVAL '30 minutes')""",
            (cloud_pid,),
        )

        # 5. Older local request (3 days ago -> excluded from 24h, included in 7d & 30d)
        conn.execute(
            """INSERT INTO ai.usage_logs (
                   request_id, task_type, category_requested, provider_id, provider_type,
                   requested_model, resolved_model, is_free, input_tokens, output_tokens,
                   latency_ms, success, created_by, updated_by, created_at
               )
               VALUES (%s::uuid, 'text', 'local', %s::uuid, 'ollama', 'minicpm-v4.6:latest', 'minicpm-v4.6:latest', TRUE, 300, 50, 100, TRUE, 'test', 'test', NOW() - INTERVAL '3 days')""",
            (str(uuid.uuid4()), local_pid),
        )

    # 24h window
    r24 = client.get("/admin/ai/analytics?window=24h", headers=headers)
    assert r24.status_code == 200, r24.text
    a24 = r24.json()
    assert a24["window"] == "24h"
    assert a24["total_requests"] == 4
    assert a24["local_requests"] == 1
    assert a24["cloud_requests"] == 3
    assert a24["free_requests"] == 2
    assert a24["paid_requests"] == 2
    assert a24["failed_requests"] == 1
    assert a24["failure_rate"] == pytest.approx(0.25)
    assert a24["total_input_tokens"] == 3600
    assert a24["total_output_tokens"] == 850
    assert a24["total_tokens"] == 4450
    assert a24["estimated_cost_usd"] == pytest.approx(0.0125)
    assert a24["reported_cost_usd"] == pytest.approx(0.0150)
    assert a24["total_cost_usd"] == pytest.approx(0.0150)
    assert a24["avg_latency_ms"] == pytest.approx(500.0)

    by_model = {m["resolved_model"]: m for m in a24["by_model"]}
    assert set(by_model.keys()) == {"minicpm-v4.6:latest", "qwen/qwen2.5-vl-72b:free", "openai/gpt-4o"}
    assert by_model["openai/gpt-4o"]["requests"] == 2
    assert by_model["openai/gpt-4o"]["failures"] == 1
    assert by_model["openai/gpt-4o"]["tokens"] == 2600
    assert by_model["openai/gpt-4o"]["cost_usd"] == pytest.approx(0.0150)
    assert by_model["openai/gpt-4o"]["is_free"] is False
    assert by_model["minicpm-v4.6:latest"]["provider_type"] == "ollama"

    # Failures must sanitize leaked API keys / Bearer tokens
    assert len(a24["recent_failures"]) == 1
    failures_json = json.dumps(a24["recent_failures"])
    assert "sk-or-v1-leaked9999" not in failures_json
    assert "[REDACTED_KEY]" in failures_json

    # 7d window includes the 3-day-old local call
    r7d = client.get("/admin/ai/analytics?window=7d", headers=headers)
    assert r7d.status_code == 200
    a7d = r7d.json()
    assert a7d["total_requests"] == 5
    assert a7d["local_requests"] == 2
    assert a7d["total_input_tokens"] == 3900

    # Invalid window -> 422
    assert client.get("/admin/ai/analytics?window=1y", headers=headers).status_code == 422



def test_rate_limiting_and_edge_case_validations(monkeypatch: pytest.MonkeyPatch):
    import app.ai.admin.routes as ai_admin_routes
    from app.ai.providers.base import ProviderError

    client, headers, _email = _setup_admin_client(monkeypatch)

    # Create provider with pre-discovered models and verify cascade on delete
    create_resp = client.post(
        "/admin/ai/providers",
        headers=headers,
        json={
            "name": "Ollama With Models",
            "provider_type": "ollama",
            "category": "local",
            "base_url": "http://localhost:11434",
            "selected_model": "minicpm-v4.6:latest",
            "extra_headers_json": {"Authorization": "Bearer secret-header-9999"},
            "discovered_models": [
                {
                    "model_id": "minicpm-v4.6:latest",
                    "display_name": "MiniCPM V4.6",
                    "capabilities": {"text": True, "vision": True},
                    "context_length": 32768,
                    "pricing": {"is_free": True},
                    "zdr_eligible": True,
                }
            ],
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    pid = created["id"]
    assert "secret-header-9999" not in json.dumps(created)

    models_resp = client.get(f"/admin/ai/providers/{pid}/models", headers=headers)
    assert models_resp.status_code == 200
    assert len(models_resp.json()) == 1

    # Invalid routing profile task_type / model-provider mismatch
    assert client.put("/admin/ai/routing-profiles/invalid_task", headers=headers, json={"preferred_category": "local"}).status_code == 422
    assert client.put(
        "/admin/ai/routing-profiles/text",
        headers=headers,
        json={"preferred_provider_id": str(uuid.uuid4())},
    ).status_code == 404

    # Batch guardrails update & empty list rejection
    assert client.put("/admin/ai/guardrails", headers=headers, json=[]).status_code == 422
    batch_gr = client.put(
        "/admin/ai/guardrails",
        headers=headers,
        json=[
            {"policy_key": "system_limits", "scope": "system", "config_json": {"max_images": 8}, "is_enabled": True},
            {"policy_key": "output_validation", "scope": "output", "config_json": {"require_valid_json_for_structured": True}, "is_enabled": True},
        ],
    )
    assert batch_gr.status_code == 200
    assert len(batch_gr.json()) == 2

    # Refresh failure -> 502 without leaking secret
    def fail_refresh(provider_id: str, actor: str = "admin", **kwargs):
        raise ProviderError("Upstream failed with Authorization: Bearer sk-or-v1-secret7777", failure_kind="unavailable")

    monkeypatch.setattr(model_manager, "refresh_provider_models", fail_refresh)
    err_refresh = client.post(f"/admin/ai/providers/{pid}/refresh-models", headers=headers)
    assert err_refresh.status_code == 502
    assert "sk-or-v1-secret7777" not in err_refresh.text
    assert "[REDACTED_KEY]" in err_refresh.text

    # Delete cascades models
    assert client.delete(f"/admin/ai/providers/{pid}", headers=headers).status_code == 200
    with database_module.database() as conn:
        cnt = conn.execute("SELECT COUNT(*) AS cnt FROM ai.models WHERE provider_id = %s::uuid", (pid,)).fetchone()
        assert cnt is not None and cnt["cnt"] == 0

    # Rate limit enforcement
    with ai_admin_routes._rate_lock:
        ai_admin_routes._rate_buckets.clear()
    monkeypatch.setattr(ai_admin_routes, "ADMIN_AI_RATE_LIMIT_PER_MIN", 2)
    assert client.get("/admin/ai/master-status", headers=headers).status_code == 200
    assert client.get("/admin/ai/master-status", headers=headers).status_code == 200
    limited = client.get("/admin/ai/master-status", headers=headers)
    assert limited.status_code == 429
    assert "Retry-After" in limited.headers
    with ai_admin_routes._rate_lock:
        ai_admin_routes._rate_buckets.clear()



def test_last_error_sanitization_and_admin_audit_mirror(monkeypatch: pytest.MonkeyPatch):
    client, headers, _email = _setup_admin_client(monkeypatch)
    secret = "AIzaSySecretKey1234567890"

    create_resp = client.post(
        "/admin/ai/providers",
        headers=headers,
        json={
            "name": "Gemini Audited",
            "provider_type": "gemini",
            "category": "cloud",
            "base_url": "https://generativelanguage.googleapis.com/v1beta",
            "api_key": secret,
            "extra_headers_json": {
                "x-goog-api-key": "goog-header-secret-1111",
                "api-subscription-key": "sub-key-secret-2222",
                "proxy-authorization": "Bearer proxy-secret-3333",
                "x-auth-token": "auth-tok-secret-4444",
                "X-Custom-Safe": "ok",
            },
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    pid = created["id"]
    serialized = json.dumps(created)
    for leaked in (
        secret,
        "goog-header-secret-1111",
        "sub-key-secret-2222",
        "proxy-secret-3333",
        "auth-tok-secret-4444",
    ):
        assert leaked not in serialized
    assert created["extra_headers_json"]["X-Custom-Safe"] == "ok"

    # Verify telemetry.admin_audit recorded ai.provider.created cleanly
    with database_module.database() as conn:
        audit_rows = conn.execute(
            "SELECT action, target_type, target_id, details_json FROM telemetry.admin_audit ORDER BY id ASC"
        ).fetchall()
        assert any(r["action"] == "ai.provider.created" and r["target_id"] == pid for r in audit_rows)
        assert secret not in json.dumps(audit_rows, default=str)

    # Mock failed test_provider_connection returning secrets in message & verify DB last_error is sanitized
    def transport_err(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401,
            json={
                "error": {
                    "message": "Auth failed for https://generativelanguage.googleapis.com/v1beta?key=AIzaSyLeakedQuery999 with Authorization: Bearer sk-or-v1-leaked8888 and x-goog-api-key: AIzaSyHeader777"
                }
            },
        )

    real_build_provider = model_manager.build_provider
    monkeypatch.setattr(
        model_manager,
        "build_provider",
        lambda rec, decrypted_key="", transport=None: real_build_provider(
            rec, decrypted_key=decrypted_key, transport=httpx.MockTransport(transport_err)
        ),
    )

    test_resp = client.post(f"/admin/ai/providers/{pid}/test", headers=headers)
    assert test_resp.status_code == 200
    assert test_resp.json()["ok"] is False
    for leaked in ("AIzaSyLeakedQuery999", "sk-or-v1-leaked8888", "AIzaSyHeader777"):
        assert leaked not in test_resp.json()["message"]

    with database_module.database() as conn:
        db_row = conn.execute("SELECT last_error FROM ai.providers WHERE id = %s::uuid", (pid,)).fetchone()
        assert db_row is not None and db_row["last_error"]
        for leaked in ("AIzaSyLeakedQuery999", "sk-or-v1-leaked8888", "AIzaSyHeader777"):
            assert leaked not in db_row["last_error"]

        # Even if a legacy/raw last_error existed in DB, GET /admin/ai/providers scrubs it on read
        conn.execute(
            "UPDATE ai.providers SET last_error = %s WHERE id = %s::uuid",
            ("Raw leak Bearer sk-proj-rawdb1234 and ?api_key=rawquery5678", pid),
        )

    providers_list = client.get("/admin/ai/providers", headers=headers).json()
    target = [p for p in providers_list if p["id"] == pid][0]
    assert "sk-proj-rawdb1234" not in (target["last_error"] or "")
    assert "rawquery5678" not in (target["last_error"] or "")
    assert "[REDACTED_KEY]" in (target["last_error"] or "")


def test_cloud_ssrf_and_stored_key_exfiltration_prevention(monkeypatch: pytest.MonkeyPatch):
    import socket

    client, headers, _email = _setup_admin_client(monkeypatch)

    # 1. Cloud SSRF URLs blocked across create, probe, and patch
    ssrf_urls = [
        "http://169.254.169.254/latest/meta-data",
        "http://127.0.0.1:8080/v1",
        "http://localhost:11434/v1",
        "http://10.0.0.5/v1",
        "http://172.16.0.10/v1",
        "http://192.168.1.50/v1",
        "http://[::1]:8000/v1",
        "http://0.0.0.0:8000/v1",
        "http://metadata.google.internal/computeMetadata/v1",
        "https://llm.internal/v1",
        "https://printer.local/v1",
    ]
    for bad_url in ssrf_urls:
        r_create = client.post(
            "/admin/ai/providers",
            headers=headers,
            json={
                "name": f"SSRF {bad_url}",
                "provider_type": "custom_cloud",
                "category": "cloud",
                "base_url": bad_url,
            },
        )
        assert r_create.status_code == 422, f"Expected 422 for cloud create {bad_url}"

        r_probe = client.post(
            "/admin/ai/providers/probe",
            headers=headers,
            json={
                "provider_type": "custom_cloud",
                "category": "cloud",
                "base_url": bad_url,
            },
        )
        assert r_probe.status_code == 422, f"Expected 422 for cloud probe {bad_url}"

    # DNS resolution returning loopback must also be rejected for cloud
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))
        ],
    )
    dns_ssrf = client.post(
        "/admin/ai/providers",
        headers=headers,
        json={
            "name": "DNS Rebind Cloud",
            "provider_type": "custom_cloud",
            "category": "cloud",
            "base_url": "https://evil-rebind.example.com/v1",
        },
    )
    assert dns_ssrf.status_code == 422

    # Reset socket.getaddrinfo to offline-safe public DNS miss (or no-op) for remaining checks
    def _offline_gai(host, port, *args, **kwargs):
        raise socket.gaierror("offline test sandbox")

    monkeypatch.setattr(socket, "getaddrinfo", _offline_gai)

    # Local category MUST still allow 127.0.0.1 and localhost
    local_ok = client.post(
        "/admin/ai/providers",
        headers=headers,
        json={
            "name": "Local Loopback Ollama",
            "provider_type": "ollama",
            "category": "local",
            "base_url": "http://127.0.0.1:11434",
        },
    )
    assert local_ok.status_code == 201

    # 2. Stored-key exfiltration protection in /probe and PATCH
    cloud_resp = client.post(
        "/admin/ai/providers",
        headers=headers,
        json={
            "name": "Protected OpenAI",
            "provider_type": "openai",
            "category": "cloud",
            "base_url": "https://api.openai.com/v1",
            "api_key": "sk-proj-storedkey123456",
        },
    )
    assert cloud_resp.status_code == 201
    cloud_id = cloud_resp.json()["id"]

    # /probe with provider_id + different base_url WITHOUT api_key -> 400
    exfil_probe = client.post(
        "/admin/ai/providers/probe",
        headers=headers,
        json={
            "provider_type": "openai",
            "category": "cloud",
            "provider_id": cloud_id,
            "base_url": "https://attacker.example.com/v1",
        },
    )
    assert exfil_probe.status_code == 400

    # Also test model_manager.probe_provider directly (defense-in-depth)
    with pytest.raises(ValueError, match="Supply api_key explicitly"):
        model_manager.probe_provider(
            "openai",
            category="cloud",
            provider_id=cloud_id,
            base_url="https://attacker.example.com/v1",
        )

    # /probe with provider_id + different base_url WITH explicit replacement api_key -> allowed
    monkeypatch.setattr(
        model_manager,
        "probe_provider",
        lambda *args, **kwargs: (
            ConnectionTestResult(ok=True, status="connected", message="OK", latency_ms=10, discovered_models=0),
            [],
        ),
    )
    ok_probe_new_key = client.post(
        "/admin/ai/providers/probe",
        headers=headers,
        json={
            "provider_type": "openai",
            "category": "cloud",
            "provider_id": cloud_id,
            "base_url": "https://custom-proxy.example.com/v1",
            "api_key": "sk-proj-newkey999999",
        },
    )
    assert ok_probe_new_key.status_code == 200

    # PATCH changing base_url host/scheme on provider with stored key without new api_key or clear_api_key -> 400
    exfil_patch = client.patch(
        f"/admin/ai/providers/{cloud_id}",
        headers=headers,
        json={"base_url": "https://attacker.example.com/v1"},
    )
    assert exfil_patch.status_code == 400

    # PATCH changing base_url host WITH new api_key -> 200
    ok_patch_new_key = client.patch(
        f"/admin/ai/providers/{cloud_id}",
        headers=headers,
        json={"base_url": "https://custom-proxy.example.com/v1", "api_key": "sk-proj-rotated777777"},
    )
    assert ok_patch_new_key.status_code == 200
    assert ok_patch_new_key.json()["key_hint"] == "...7777"

    # CGNAT 100.64.0.0/10 and multicast 224.0.0.1 must be blocked for cloud base_url
    for blocked_ip in ("http://100.64.0.1/v1", "http://224.0.0.1/v1"):
        blocked_resp = client.post(
            "/admin/ai/providers",
            headers=headers,
            json={
                "name": "Blocked Non-Global Cloud",
                "provider_type": "custom_cloud",
                "category": "cloud",
                "base_url": blocked_ip,
            },
        )
        assert blocked_resp.status_code == 422

    # PUT /admin/ai/settings must return the post-bump config_version
    before_settings = client.get("/admin/ai/settings", headers=headers).json()
    put_settings = client.put(
        "/admin/ai/settings",
        headers=headers,
        json={"default_timeout_seconds": 95},
    )
    assert put_settings.status_code == 200
    assert put_settings.json()["config_version"] == before_settings["config_version"] + 1
