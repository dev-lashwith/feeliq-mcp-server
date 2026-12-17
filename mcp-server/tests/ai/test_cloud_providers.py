from __future__ import annotations

import base64
import json
from typing import Any

import httpx
import pytest

import app.core.config as config_module
from app.ai.core.registry import ProviderRecord
from app.ai.providers.base import AIProvider, ProviderError, StandardizedRequest
from app.ai.providers.openai_compat import OpenAICompatibleProvider
from app.ai.services.crypto import encrypt_secret


PNG_BYTES = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00"
JPEG_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01"


def test_cloud_package_exports_and_defaults():
    from app.ai.providers.cloud import (
        CustomCloudProvider,
        GeminiProvider,
        GroqProvider,
        OpenAIProvider,
        OpenRouterProvider,
        SarvamProvider,
    )

    openrouter = OpenRouterProvider(api_key="or-key")
    assert isinstance(openrouter, OpenAICompatibleProvider)
    assert openrouter.provider_type == "openrouter"
    assert openrouter.category == "cloud"
    assert openrouter.base_url == "https://openrouter.ai/api/v1"

    gemini = GeminiProvider(api_key="gem-key")
    assert isinstance(gemini, AIProvider)
    assert gemini.provider_type == "gemini"
    assert gemini.category == "cloud"
    assert gemini.base_url == "https://generativelanguage.googleapis.com/v1beta"

    sarvam = SarvamProvider(api_key="sarvam-key")
    assert isinstance(sarvam, OpenAICompatibleProvider)
    assert sarvam.provider_type == "sarvam"
    assert sarvam.category == "cloud"
    assert sarvam.base_url == "https://api.sarvam.ai/v1"

    openai = OpenAIProvider(api_key="oa-key")
    assert isinstance(openai, OpenAICompatibleProvider)
    assert openai.provider_type == "openai"
    assert openai.category == "cloud"
    assert openai.base_url == "https://api.openai.com/v1"

    groq = GroqProvider(api_key="groq-key")
    assert isinstance(groq, OpenAICompatibleProvider)
    assert groq.provider_type == "groq"
    assert groq.category == "cloud"
    assert groq.base_url == "https://api.groq.com/openai/v1"
    assert groq.max_tokens_field == "max_completion_tokens"

    custom = CustomCloudProvider(base_url="https://llm.example.com/v1/", api_key="c-key")
    assert isinstance(custom, OpenAICompatibleProvider)
    assert custom.provider_type == "custom_cloud"
    assert custom.category == "cloud"
    assert custom.base_url == "https://llm.example.com/v1"


def test_openrouter_list_models_pricing_capabilities_and_zdr_check():
    from app.ai.providers.cloud.openrouter import OpenRouterProvider

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/models":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "openrouter/free",
                            "name": "OpenRouter Free Router",
                            "context_length": 131072,
                            "architecture": {"input_modalities": ["text", "image"]},
                            "pricing": {"prompt": "0", "completion": "0"},
                            "supported_parameters": ["response_format", "tools"],
                        },
                        {
                            "id": "qwen/qwen2.5-vl-72b-instruct:free",
                            "name": "Qwen 2.5 VL 72B (free)",
                            "context_length": 32768,
                            "architecture": {"input_modalities": ["text", "image", "file"]},
                            "pricing": {"prompt": "0", "completion": "0"},
                            "supported_parameters": ["structured_outputs", "response_format"],
                        },
                        {
                            "id": "anthropic/claude-sonnet-4",
                            "name": "Claude Sonnet 4",
                            "context_length": 200000,
                            "architecture": {"input_modalities": ["text", "image", "file"]},
                            "pricing": {"prompt": "0.000003", "completion": "0.000015"},
                            "supported_parameters": ["structured_outputs", "tools", "reasoning"],
                        },
                        {
                            "id": "meta-llama/llama-3.1-8b-instruct",
                            "name": "Llama 3.1 8B",
                            "context_length": 8192,
                            "architecture": {"input_modalities": ["text"]},
                            "pricing": {"prompt": "0.0000001", "completion": "0.0000002"},
                            "supported_parameters": ["temperature", "max_tokens"],
                        },
                    ]
                },
            )
        if request.url.path == "/api/v1/models/anthropic/claude-sonnet-4/endpoints":
            return httpx.Response(
                200,
                json={
                    "data": {
                        "id": "anthropic/claude-sonnet-4",
                        "endpoints": [
                            {"name": "Anthropic", "zdr": True, "data_retention": False},
                        ],
                    }
                },
            )
        if request.url.path == "/api/v1/models/meta-llama/llama-3.1-8b-instruct/endpoints":
            return httpx.Response(
                200,
                json={
                    "data": {
                        "id": "meta-llama/llama-3.1-8b-instruct",
                        "endpoints": [
                            {"name": "Hosted", "zdr": False, "data_retention": True},
                        ],
                    }
                },
            )
        return httpx.Response(404, json={"error": {"message": "not found"}})

    provider = OpenRouterProvider(
        provider_id="prov-or",
        api_key="sk-or-v1-test",
        transport=httpx.MockTransport(handler),
    )

    models = provider.list_models()
    by_id = {m.model_id: m for m in models}
    assert set(by_id.keys()) == {
        "openrouter/free",
        "qwen/qwen2.5-vl-72b-instruct:free",
        "anthropic/claude-sonnet-4",
        "meta-llama/llama-3.1-8b-instruct",
    }

    free_router = by_id["openrouter/free"]
    assert free_router.pricing["is_free"] is True
    assert free_router.pricing["prompt_per_1m"] == 0.0
    assert free_router.capabilities["vision"] is True
    assert free_router.capabilities["json_output"] is True

    qwen_free = by_id["qwen/qwen2.5-vl-72b-instruct:free"]
    assert qwen_free.pricing["is_free"] is True
    assert qwen_free.capabilities["vision"] is True
    assert qwen_free.capabilities["pdf"] is True
    assert qwen_free.capabilities["json_output"] is True

    claude = by_id["anthropic/claude-sonnet-4"]
    assert claude.pricing["is_free"] is False
    assert claude.pricing["prompt_per_1m"] == pytest.approx(3.0)
    assert claude.pricing["completion_per_1m"] == pytest.approx(15.0)
    assert claude.capabilities["reasoning"] is True
    assert claude.capabilities["function_calling"] is True
    assert claude.capabilities["json_output"] is True

    llama = by_id["meta-llama/llama-3.1-8b-instruct"]
    assert llama.pricing["is_free"] is False
    assert llama.capabilities["json_output"] is False
    assert llama.capabilities["vision"] is False

    assert provider.check_model_zdr("anthropic/claude-sonnet-4") is True
    assert provider.check_model_zdr("meta-llama/llama-3.1-8b-instruct") is False
    assert provider.check_model_zdr("openrouter/free") is None


def test_openrouter_infer_zdr_headers_cost_resolved_model_and_retries():
    from app.ai.providers.cloud.openrouter import OpenRouterProvider

    captured: list[tuple[dict[str, str], dict[str, Any]]] = []
    call_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        body = json.loads(request.content.decode("utf-8"))
        captured.append((dict(request.headers), body))
        if call_count == 1:
            # Simulate reasoning unsupported -> fallback retry without reasoning
            return httpx.Response(400, json={"error": {"message": "reasoning parameter not supported"}})
        if call_count == 2:
            # Simulate length truncation with empty content -> retry with higher max_tokens
            return httpx.Response(
                200,
                json={
                    "id": "gen-1",
                    "model": "qwen/qwen2.5-vl-72b-instruct:free",
                    "choices": [{"finish_reason": "length", "message": {"content": ""}}],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 0},
                },
            )
        return httpx.Response(
            200,
            json={
                "id": "gen-2",
                "model": "qwen/qwen2.5-vl-72b-instruct:free",
                "provider": "Chutes",
                "choices": [{"finish_reason": "stop", "message": {"content": '{"ok": true}'}}],
                "usage": {"prompt_tokens": 120, "completion_tokens": 18, "cost": 0.0},
            },
        )

    provider = OpenRouterProvider(
        provider_id="prov-or-1",
        api_key="sk-or-test",
        selected_model="openrouter/free",
        settings={"max_paid_cost_per_request": 0.05, "zdr_required": True, "data_collection": "deny"},
        transport=httpx.MockTransport(handler),
    )

    resp = provider.infer(
        StandardizedRequest(
            task_type="vision",
            prompt="Read cell",
            images=[PNG_BYTES],
            response_format={"type": "json_object"},
            max_tokens=256,
        )
    )

    assert call_count == 3
    first_headers, first_body = captured[0]
    assert first_headers["authorization"] == "Bearer sk-or-test"
    assert first_headers["http-referer"] == config_module.OPENROUTER_SITE_URL
    assert first_headers["x-title"] == config_module.OPENROUTER_APP_NAME
    assert first_body["provider"]["data_collection"] == "deny"
    assert first_body["provider"]["zdr"] is True
    assert first_body["provider"]["max_price"] == 0.05
    assert first_body["reasoning"] == {"enabled": False}

    assert "reasoning" not in captured[1][1]
    assert captured[2][1]["max_tokens"] >= 2048

    assert resp.text == '{"ok": true}'
    assert resp.requested_model == "openrouter/free"
    assert resp.resolved_model == "qwen/qwen2.5-vl-72b-instruct:free"
    assert resp.resolved_upstream_provider == "Chutes"
    assert resp.usage.input_tokens == 120
    assert resp.usage.output_tokens == 18
    assert resp.usage.reported_cost_usd == 0.0
    assert resp.is_free is True

    # Paid openrouter/auto execution captures reported cost and marks is_free=False
    paid_provider = OpenRouterProvider(
        provider_id="prov-or-2",
        api_key="sk-or-test",
        selected_model="openrouter/auto",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(
                200,
                json={
                    "model": "openai/gpt-4o-mini",
                    "provider": "OpenAI",
                    "choices": [{"finish_reason": "stop", "message": {"content": "done"}}],
                    "usage": {"prompt_tokens": 50, "completion_tokens": 10, "cost": 0.00042},
                },
            )
        ),
    )
    paid_resp = paid_provider.infer(StandardizedRequest(task_type="text", prompt="Hi"))
    assert paid_resp.resolved_model == "openai/gpt-4o-mini"
    assert paid_resp.usage.reported_cost_usd == pytest.approx(0.00042)
    assert paid_resp.is_free is False


def test_openrouter_maps_zdr_rejection_and_402_budget_exceeded():
    from app.ai.providers.cloud.openrouter import OpenRouterProvider

    zdr_provider = OpenRouterProvider(
        api_key="sk-or-test",
        selected_model="openrouter/free",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(
                404,
                json={"error": {"message": "No matching endpoints found for zero data retention policy"}},
            )
        ),
    )
    with pytest.raises(ProviderError) as exc_info:
        zdr_provider.infer(StandardizedRequest(task_type="text", prompt="Hello"))
    assert exc_info.value.failure_kind == "privacy_rejected"

    budget_provider = OpenRouterProvider(
        api_key="sk-or-test",
        selected_model="openrouter/auto",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(402, json={"error": {"message": "Insufficient credits"}})
        ),
    )
    with pytest.raises(ProviderError) as budget_exc:
        budget_provider.infer(StandardizedRequest(task_type="text", prompt="Hello"))
    assert budget_exc.value.failure_kind == "budget_exceeded"


def test_gemini_error_mapping_and_embedding():
    from app.ai.providers.cloud.gemini import GeminiProvider

    bad_key = GeminiProvider(
        api_key="invalid",
        selected_model="gemini-2.5-flash",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(400, json={"error": {"message": "API_KEY_INVALID"}})
        ),
    )
    with pytest.raises(ProviderError) as auth_exc:
        bad_key.infer(StandardizedRequest(task_type="text", prompt="Hi"))
    assert auth_exc.value.failure_kind == "auth_error"

    rate_limited = GeminiProvider(
        api_key="valid",
        selected_model="gemini-2.5-flash",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(429, headers={"retry-after": "5"}, json={"error": {"message": "Quota"}})
        ),
    )
    with pytest.raises(ProviderError) as rl_exc:
        rate_limited.infer(StandardizedRequest(task_type="text", prompt="Hi"))
    assert rl_exc.value.failure_kind == "rate_limit"
    assert rl_exc.value.retry_after_seconds == 5.0

    def timeout_handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    timed_out = GeminiProvider(
        api_key="valid",
        selected_model="gemini-2.5-flash",
        timeout_seconds=15.0,
        transport=httpx.MockTransport(timeout_handler),
    )
    with pytest.raises(ProviderError) as to_exc:
        timed_out.infer(StandardizedRequest(task_type="text", prompt="Hi"))
    assert to_exc.value.failure_kind == "timeout"

    embed_provider = GeminiProvider(
        api_key="valid",
        selected_model="text-embedding-004",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json={"embedding": {"values": [0.1, 0.2, 0.3]}})
        ),
    )
    embed_resp = embed_provider.infer(StandardizedRequest(task_type="embedding", prompt="timetable"))
    assert json.loads(embed_resp.text) == [0.1, 0.2, 0.3]
    assert embed_resp.raw_metadata["embedding_dimensions"] == 3


def test_sarvam_parse_document_errors_and_groq_429_exhaustion(monkeypatch):
    import app.ai.providers.cloud.groq as groq_module
    from app.ai.providers.cloud.groq import GroqProvider
    from app.ai.providers.cloud.sarvam import SarvamProvider

    def failed_job_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/jobs") and request.method == "POST":
            return httpx.Response(200, json={"job_id": "job-fail"})
        if request.url.path.endswith("/files"):
            return httpx.Response(200, json={"ok": True})
        if request.url.path.endswith("/jobs/job-fail"):
            return httpx.Response(200, json={"job_id": "job-fail", "job_state": "Failed", "error_message": "corrupt pdf"})
        return httpx.Response(404)

    sarvam_fail = SarvamProvider(
        api_key="sarvam-secret",
        settings={"poll_interval_seconds": 0.0},
        transport=httpx.MockTransport(failed_job_handler),
    )
    with pytest.raises(ProviderError) as fail_exc:
        sarvam_fail.parse_document(b"%PDF-broken")
    assert fail_exc.value.failure_kind == "invalid_response"

    monkeypatch.setattr(groq_module, "_groq_pace_until", 0.0)
    monkeypatch.setattr(groq_module.time, "sleep", lambda sec: None)
    groq_429 = GroqProvider(
        api_key="gsk-test",
        selected_model="qwen/qwen3.8-27b",
        settings={"max_retries": 1},
        transport=httpx.MockTransport(
            lambda req: httpx.Response(
                429,
                headers={"retry-after": "2.0"},
                json={"error": {"message": "Too many requests"}},
            )
        ),
    )
    with pytest.raises(ProviderError) as groq_exc:
        groq_429.infer(StandardizedRequest(task_type="text", prompt="Hello"))
    assert groq_exc.value.failure_kind == "rate_limit"
    assert groq_exc.value.retry_after_seconds == 2.0
    assert not groq_module._groq_call_lock.locked()


def test_gemini_list_models_and_generate_content():
    from app.ai.providers.cloud.gemini import GeminiProvider

    seen_requests: list[tuple[str, str, dict[str, str], dict[str, Any] | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8")) if request.content else None
        seen_requests.append((request.method, request.url.path, dict(request.headers), body))
        if request.url.path == "/v1beta/models":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "models/gemini-2.5-flash",
                            "displayName": "Gemini 2.5 Flash",
                            "inputTokenLimit": 1048576,
                            "supportedGenerationMethods": ["generateContent", "countTokens"],
                        },
                        {
                            "name": "models/text-embedding-004",
                            "displayName": "Text Embedding 004",
                            "inputTokenLimit": 2048,
                            "supportedGenerationMethods": ["embedContent"],
                        },
                    ]
                },
            )
        if request.url.path == "/v1beta/models/gemini-2.5-flash:generateContent":
            return httpx.Response(
                200,
                json={
                    "modelVersion": "gemini-2.5-flash-001",
                    "candidates": [
                        {
                            "finishReason": "STOP",
                            "content": {"parts": [{"text": '{"cell": "CS101"}'}]},
                        }
                    ],
                    "usageMetadata": {
                        "promptTokenCount": 42,
                        "candidatesTokenCount": 9,
                    },
                },
            )
        return httpx.Response(404)

    provider = GeminiProvider(
        provider_id="prov-gemini",
        api_key="AIza-secret-key",
        selected_model="gemini-2.5-flash",
        transport=httpx.MockTransport(handler),
    )

    conn = provider.test_connection()
    assert conn.ok is True
    assert conn.discovered_models == 2

    models = provider.list_models()
    by_id = {m.model_id: m for m in models}
    assert by_id["gemini-2.5-flash"].capabilities["vision"] is True
    assert by_id["gemini-2.5-flash"].capabilities["text"] is True
    assert by_id["gemini-2.5-flash"].context_length == 1048576
    assert by_id["text-embedding-004"].capabilities["embeddings"] is True
    assert by_id["text-embedding-004"].capabilities["vision"] is False

    resp = provider.infer(
        StandardizedRequest(
            task_type="vision",
            prompt="Extract cell",
            system_prompt="Return JSON only.",
            images=[JPEG_BYTES],
            response_format={"type": "json_object"},
            temperature=0.1,
            max_tokens=512,
        )
    )
    assert resp.text == '{"cell": "CS101"}'
    assert resp.provider_type == "gemini"
    assert resp.resolved_model == "gemini-2.5-flash-001"
    assert resp.usage.input_tokens == 42
    assert resp.usage.output_tokens == 9
    assert resp.is_free is False

    gen_call = [item for item in seen_requests if item[1].endswith(":generateContent")][0]
    assert gen_call[2]["x-goog-api-key"] == "AIza-secret-key"
    gen_body = gen_call[3]
    assert gen_body is not None
    assert gen_body["systemInstruction"] == {"parts": [{"text": "Return JSON only."}]}
    assert gen_body["generationConfig"]["responseMimeType"] == "application/json"
    assert gen_body["generationConfig"]["maxOutputTokens"] == 512
    parts = gen_body["contents"][0]["parts"]
    assert parts[0] == {"text": "Extract cell"}
    assert parts[1]["inlineData"]["mimeType"] == "image/jpeg"
    assert parts[1]["inlineData"]["data"] == base64.b64encode(JPEG_BYTES).decode("ascii")


def test_sarvam_chat_auth_and_parse_document_lifecycle():
    from app.ai.providers.cloud.sarvam import SarvamProvider

    poll_count = 0
    seen_headers: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal poll_count
        seen_headers.append(dict(request.headers))
        if request.url.path == "/v1/models":
            return httpx.Response(404, json={"detail": "Not Found"})
        if request.url.path == "/v1/chat/completions":
            return httpx.Response(
                200,
                json={
                    "model": "sarvam-m",
                    "choices": [{"finish_reason": "stop", "message": {"content": '{"status": "ok"}'}}],
                    "usage": {"prompt_tokens": 20, "completion_tokens": 5},
                },
            )
        if request.url.path == "/v1/document-intelligence/jobs" and request.method == "POST":
            return httpx.Response(200, json={"job_id": "job-42", "job_state": "Accepted"})
        if request.url.path == "/v1/document-intelligence/jobs/job-42/files" and request.method == "POST":
            return httpx.Response(200, json={"status": "uploaded"})
        if request.url.path == "/v1/document-intelligence/jobs/job-42" and request.method == "GET":
            poll_count += 1
            if poll_count == 1:
                return httpx.Response(200, json={"job_id": "job-42", "job_state": "Running"})
            return httpx.Response(200, json={"job_id": "job-42", "job_state": "Completed"})
        if request.url.path == "/v1/document-intelligence/jobs/job-42/download" and request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "markdown": "# Timetable\n\n| Day | 9:00 |\n| --- | --- |\n| Mon | CS101 |",
                    "pages": [{"page": 1, "markdown": "# Timetable"}],
                },
            )
        return httpx.Response(404)

    provider = SarvamProvider(
        provider_id="prov-sarvam",
        api_key="sarvam-secret",
        selected_model="sarvam-m",
        settings={"poll_interval_seconds": 0.0},
        transport=httpx.MockTransport(handler),
    )

    chat_resp = provider.infer(StandardizedRequest(task_type="text", prompt="Classify"))
    assert chat_resp.text == '{"status": "ok"}'
    assert chat_resp.provider_type == "sarvam"
    assert seen_headers[0]["api-subscription-key"] == "sarvam-secret"

    doc_result = provider.parse_document(b"%PDF-1.4 fake", mime_type="application/pdf", filename="tt.pdf")
    assert doc_result["provider_type"] == "sarvam"
    assert "Timetable" in doc_result["markdown"]
    assert len(doc_result["pages"]) == 1
    assert poll_count == 2

    # Auth failure must surface auth_error rather than static success
    bad_auth = SarvamProvider(
        api_key="bad-key",
        transport=httpx.MockTransport(lambda req: httpx.Response(401, json={"error": "unauthorized"})),
    )
    with pytest.raises(ProviderError) as auth_exc:
        bad_auth.list_models()
    assert auth_exc.value.failure_kind == "auth_error"
    assert bad_auth.test_connection().ok is False


def test_groq_tpm_pacing_and_429_retry_floor(monkeypatch):
    import app.ai.providers.cloud.groq as groq_module
    from app.ai.providers.cloud.groq import GroqProvider

    monkeypatch.setattr(groq_module, "_groq_pace_until", 0.0)
    sleeps: list[float] = []
    monkeypatch.setattr(groq_module.time, "sleep", lambda sec: sleeps.append(float(sec)))

    call_num = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_num
        call_num += 1
        body = json.loads(request.content.decode("utf-8"))
        assert "max_completion_tokens" in body
        if call_num == 1:
            # First call succeeds but reports low remaining TPM budget -> schedules proactive pace
            return httpx.Response(
                200,
                headers={
                    "x-ratelimit-limit-tokens": "6000",
                    "x-ratelimit-remaining-tokens": "100",
                    "x-ratelimit-reset-tokens": "3.0s",
                },
                json={
                    "model": "qwen/qwen3.8-27b",
                    "choices": [{"finish_reason": "stop", "message": {"content": "first"}}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5},
                },
            )
        if call_num == 2:
            # Second call hits 429 with short retry-after -> retries after floor
            return httpx.Response(
                429,
                headers={"retry-after": "0.2", "x-ratelimit-reset-tokens": "1.5s"},
                json={"error": {"message": "Rate limit reached"}},
            )
        return httpx.Response(
            200,
            json={
                "model": "qwen/qwen3.8-27b",
                "choices": [{"finish_reason": "stop", "message": {"content": "second"}}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 6},
            },
        )

    provider = GroqProvider(
        provider_id="prov-groq",
        api_key="gsk-test",
        selected_model="qwen/qwen3.8-27b",
        transport=httpx.MockTransport(handler),
    )

    first = provider.infer(StandardizedRequest(task_type="text", prompt="First call", max_tokens=200))
    assert first.text == "first"
    assert groq_module._groq_pace_until > 0.0

    second = provider.infer(StandardizedRequest(task_type="text", prompt="Second call", max_tokens=200))
    assert second.text == "second"
    assert call_num == 3
    # 1 sleep for proactive TPM pacing (~3.5s) + 1 sleep for 429 retry floor (>= 1.0s, ~2.0s)
    assert len(sleeps) == 2
    assert sleeps[0] >= 2.5
    assert sleeps[1] >= 1.5


def test_openai_custom_cloud_and_build_provider_factory(monkeypatch):
    from app.ai.providers.cloud.custom import CustomCloudProvider
    from app.ai.providers.cloud.openai import OpenAIProvider
    from app.ai.providers.factory import build_provider

    monkeypatch.setattr(config_module, "AI_ENCRYPTION_KEY", "test-factory-encryption-key")

    def openai_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "gpt-4o-mini"}]})
        if request.url.path == "/v1/chat/completions":
            return httpx.Response(
                200,
                json={
                    "model": "gpt-4o-mini",
                    "choices": [{"finish_reason": "stop", "message": {"content": "hello"}}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 2},
                },
            )
        return httpx.Response(404)

    oa = OpenAIProvider(api_key="sk-oa", selected_model="gpt-4o-mini", transport=httpx.MockTransport(openai_handler))
    models = oa.list_models()
    assert models[0].pricing["is_free"] is False
    oa_resp = oa.infer(StandardizedRequest(task_type="text", prompt="Hi"))
    assert oa_resp.is_free is False

    custom_headers: list[dict[str, str]] = []
    custom = CustomCloudProvider(
        base_url="https://custom-cloud.example/v1",
        bearer_token="custom-tok",
        selected_model="llama-70b",
        extra_headers={"X-Tenant": "feeliq"},
        transport=httpx.MockTransport(
            lambda req: (
                custom_headers.append(dict(req.headers)),
                httpx.Response(
                    200,
                    json={
                        "model": "llama-70b",
                        "choices": [{"finish_reason": "stop", "message": {"content": "ok"}}],
                        "usage": {"prompt_tokens": 5, "completion_tokens": 1},
                    },
                ),
            )[1]
        ),
    )
    custom_resp = custom.infer(StandardizedRequest(task_type="text", prompt="Ping"))
    assert custom_resp.text == "ok"
    assert custom_headers[0]["authorization"] == "Bearer custom-tok"
    assert custom_headers[0]["x-tenant"] == "feeliq"

    for ptype, cat in [
        ("ollama", "local"),
        ("lmstudio", "local"),
        ("vllm", "local"),
        ("custom_local", "local"),
        ("openrouter", "cloud"),
        ("gemini", "cloud"),
        ("sarvam", "cloud"),
        ("openai", "cloud"),
        ("groq", "cloud"),
        ("custom_cloud", "cloud"),
    ]:
        rec = ProviderRecord(
            id=f"id-{ptype}",
            name=f"Name {ptype}",
            provider_type=ptype,
            category=cat,  # type: ignore[arg-type]
            base_url="https://example.invalid/v1" if ptype.startswith("custom") else "",
            encrypted_api_key=encrypt_secret("secret-val") if cat == "cloud" else None,
            selected_model="test-model",
        )
        built = build_provider(rec, "explicit-key" if ptype == "openai" else "")
        assert isinstance(built, AIProvider)
        assert built.provider_type == ptype
        assert built.category == cat

    bad_rec = ProviderRecord(
        id="id-unknown",
        name="Bad",
        provider_type="unknown_vendor",
        category="cloud",
    )
    with pytest.raises(ValueError):
        build_provider(bad_rec)


def test_sarvam_presigned_upload_and_download_url_origin_header_isolation():
    from app.ai.providers.cloud.sarvam import SarvamProvider

    recorded: list[tuple[str, str, dict[str, str]]] = []

    def off_origin_handler(request: httpx.Request) -> httpx.Response:
        recorded.append((request.method, str(request.url), dict(request.headers)))
        if request.url.host == "api.sarvam.ai" and request.url.path == "/v1/document-intelligence/jobs":
            return httpx.Response(
                200,
                json={
                    "job_id": "job-presigned-1",
                    "upload_url": "https://storage.s3.amazonaws.com/uploads/job-presigned-1.pdf?X-Amz-Signature=sig",
                },
            )
        if request.url.host == "storage.s3.amazonaws.com" and request.method == "PUT":
            return httpx.Response(200)
        if request.url.host == "api.sarvam.ai" and request.url.path == "/v1/document-intelligence/jobs/job-presigned-1":
            return httpx.Response(
                200,
                json={
                    "job_id": "job-presigned-1",
                    "job_state": "Completed",
                    "download_url": "https://storage.s3.amazonaws.com/outputs/job-presigned-1.json?X-Amz-Signature=sig2",
                },
            )
        if request.url.host == "storage.s3.amazonaws.com" and request.method == "GET":
            return httpx.Response(200, json={"markdown": "# Off-origin presigned OK"})
        return httpx.Response(404)

    provider = SarvamProvider(
        api_key="sarvam-secret-key",
        settings={"poll_interval_seconds": 0.0},
        transport=httpx.MockTransport(off_origin_handler),
    )
    res = provider.parse_document(b"%PDF-1.4", mime_type="application/pdf", filename="presigned.pdf")
    assert res["markdown"] == "# Off-origin presigned OK"

    put_req = [item for item in recorded if item[0] == "PUT"][0]
    assert "authorization" not in put_req[2]
    assert "api-subscription-key" not in put_req[2]

    off_origin_get = [
        item for item in recorded if item[0] == "GET" and "storage.s3.amazonaws.com" in item[1]
    ][0]
    assert "authorization" not in off_origin_get[2]
    assert "api-subscription-key" not in off_origin_get[2]

    # Same-origin download_url must continue to receive Sarvam auth headers
    same_origin_recorded: list[tuple[str, str, dict[str, str]]] = []

    def same_origin_handler(request: httpx.Request) -> httpx.Response:
        same_origin_recorded.append((request.method, str(request.url), dict(request.headers)))
        if request.url.path == "/v1/document-intelligence/jobs" and request.method == "POST":
            return httpx.Response(200, json={"job_id": "job-same-1"})
        if request.url.path == "/v1/document-intelligence/jobs/job-same-1/files":
            return httpx.Response(200, json={"ok": True})
        if request.url.path == "/v1/document-intelligence/jobs/job-same-1":
            return httpx.Response(
                200,
                json={
                    "job_id": "job-same-1",
                    "job_state": "Completed",
                    "download_url": "https://api.sarvam.ai/v1/document-intelligence/jobs/job-same-1/artifact",
                },
            )
        if request.url.path == "/v1/document-intelligence/jobs/job-same-1/artifact":
            return httpx.Response(200, json={"markdown": "# Same-origin OK"})
        return httpx.Response(404)

    same_provider = SarvamProvider(
        api_key="sarvam-secret-key",
        settings={"poll_interval_seconds": 0.0},
        transport=httpx.MockTransport(same_origin_handler),
    )
    same_res = same_provider.parse_document(b"%PDF-1.4")
    assert same_res["markdown"] == "# Same-origin OK"

    same_origin_get = [
        item for item in same_origin_recorded if item[0] == "GET" and item[1].endswith("/artifact")
    ][0]
    assert same_origin_get[2]["authorization"] == "Bearer sarvam-secret-key"
    assert same_origin_get[2]["api-subscription-key"] == "sarvam-secret-key"


def test_openrouter_length_retry_maps_http_error_and_auth_precedes_zdr(monkeypatch):
    from app.ai.providers.cloud.openrouter import OpenRouterProvider

    # 1. 401/403 containing ZDR keywords must map to auth_error, not privacy_rejected
    resp_401 = httpx.Response(
        401,
        json={"error": {"message": "Invalid API key while checking zdr data_collection"}},
    )
    mapped_401 = OpenRouterProvider.map_http_error(resp_401, provider_type="openrouter", model="m1")
    assert mapped_401.failure_kind == "auth_error"

    # 2. finish_reason="length" boosted retry returning >= 400 raises map_http_error instead of invalid_response
    call_idx = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal call_idx
        call_idx += 1
        if call_idx == 1:
            return httpx.Response(
                200,
                json={
                    "model": "qwen/qwen3-free",
                    "choices": [{"finish_reason": "length", "message": {"content": ""}}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 10},
                },
            )
        return httpx.Response(429, headers={"retry-after": "5"}, json={"error": {"message": "Rate limit"}})

    provider = OpenRouterProvider(
        api_key="sk-or-v1-test",
        selected_model="openrouter/free",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(ProviderError) as err_info:
        provider.infer(StandardizedRequest(task_type="text", prompt="Hello", max_tokens=64))
    assert err_info.value.failure_kind == "rate_limit"
    assert call_idx == 2


def test_gemini_pagination_sarvam_list_download_and_groq_400_pace(monkeypatch):
    from app.ai.providers.cloud import groq as groq_module
    from app.ai.providers.cloud.gemini import GeminiProvider
    from app.ai.providers.cloud.sarvam import SarvamProvider

    # 1. Gemini /models follows nextPageToken
    gemini_pages: list[str | None] = []

    def gemini_handler(request: httpx.Request) -> httpx.Response:
        tok = request.url.params.get("pageToken")
        gemini_pages.append(tok)
        if tok is None:
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "models/gemini-2.5-flash",
                            "supportedGenerationMethods": ["generateContent"],
                        }
                    ],
                    "nextPageToken": "page-2",
                },
            )
        return httpx.Response(
            200,
            json={
                "models": [
                    {
                        "name": "models/gemini-2.5-pro",
                        "supportedGenerationMethods": ["generateContent"],
                    }
                ]
            },
        )

    gem = GeminiProvider(api_key="AIzaTest", transport=httpx.MockTransport(gemini_handler))
    gem_models = gem.list_models()
    assert gemini_pages == [None, "page-2"]
    assert [m.model_id for m in gem_models] == ["gemini-2.5-flash", "gemini-2.5-pro"]

    # 2. Sarvam download handles top-level list JSON payload
    def sarvam_list_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/jobs") and request.method == "POST":
            return httpx.Response(200, json={"job_id": "job-list-1"})
        if request.url.path.endswith("/files"):
            return httpx.Response(200, json={"ok": True})
        if request.url.path.endswith("/job-list-1"):
            return httpx.Response(200, json={"job_state": "Completed"})
        if request.url.path.endswith("/download"):
            return httpx.Response(200, json=[{"markdown": "# Page 1"}, {"markdown": "# Page 2"}])
        return httpx.Response(404)

    sarvam = SarvamProvider(
        api_key="sarvam-key",
        settings={"poll_interval_seconds": 0.0},
        transport=httpx.MockTransport(sarvam_list_handler),
    )
    sarvam_out = sarvam.parse_document(b"%PDF-1.4")
    assert sarvam_out["markdown"] == "# Page 1\n\n# Page 2"

    # 3. Groq 400/422 retry stays under _groq_call_lock and updates proactive pace
    monkeypatch.setattr(groq_module.time, "sleep", lambda _s: None)
    with groq_module._groq_rate_lock:
        groq_module._groq_pace_until = 0.0

    groq_calls = 0

    def groq_handler(_request: httpx.Request) -> httpx.Response:
        nonlocal groq_calls
        groq_calls += 1
        if groq_calls == 1:
            return httpx.Response(400, json={"error": {"message": "response_format unsupported"}})
        return httpx.Response(
            200,
            headers={
                "x-ratelimit-limit-tokens": "6000",
                "x-ratelimit-remaining-tokens": "10",
                "x-ratelimit-reset-tokens": "4.0s",
            },
            json={
                "model": "llama-3.3-70b-versatile",
                "choices": [{"finish_reason": "stop", "message": {"content": "ok"}}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 2},
            },
        )

    groq_prov = groq_module.GroqProvider(
        api_key="gsk-test",
        selected_model="llama-3.3-70b-versatile",
        transport=httpx.MockTransport(groq_handler),
    )
    groq_resp = groq_prov.infer(
        StandardizedRequest(
            task_type="text",
            prompt="Hi",
            response_format={"type": "json_object"},
            max_tokens=200,
        )
    )
    assert groq_resp.text == "ok"
    assert groq_calls == 2
    assert groq_module._groq_pace_until > 0.0
