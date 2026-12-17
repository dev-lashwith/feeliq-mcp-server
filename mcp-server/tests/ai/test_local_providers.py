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


def test_local_package_exports_and_provider_defaults():
    from app.ai.providers.local import (
        CustomLocalProvider,
        LMStudioProvider,
        OllamaProvider,
        VLLMProvider,
    )

    ollama = OllamaProvider()
    assert isinstance(ollama, AIProvider)
    assert ollama.provider_type == "ollama"
    assert ollama.category == "local"
    assert ollama.base_url == "http://localhost:11434"

    lmstudio = LMStudioProvider()
    assert isinstance(lmstudio, OpenAICompatibleProvider)
    assert lmstudio.provider_type == "lmstudio"
    assert lmstudio.category == "local"
    assert lmstudio.base_url == "http://localhost:1234/v1"

    vllm = VLLMProvider()
    assert isinstance(vllm, OpenAICompatibleProvider)
    assert vllm.provider_type == "vllm"
    assert vllm.category == "local"
    assert vllm.base_url == "http://localhost:8000/v1"

    custom = CustomLocalProvider(base_url="http://127.0.0.1:9001/v1/")
    assert isinstance(custom, OpenAICompatibleProvider)
    assert custom.provider_type == "custom_local"
    assert custom.category == "local"
    assert custom.base_url == "http://127.0.0.1:9001/v1"


def test_ollama_test_connection_and_list_models_with_show_and_fallback():
    from app.ai.providers.local.ollama import OllamaProvider

    seen_requests: list[tuple[str, str, dict[str, Any] | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8")) if request.content else None
        seen_requests.append((request.method, request.url.path, body))
        if request.url.path == "/api/tags":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "minicpm-v4.6:latest",
                            "details": {"family": "qwen2", "families": ["qwen2", "clip"]},
                        },
                        {
                            "name": "nomic-embed-text:latest",
                            "details": {"family": "nomic-bert"},
                        },
                        {
                            "name": "deepseek-r1:8b",
                            "details": {"family": "llama"},
                        },
                        {
                            "name": "custom-internal-vlm:latest",
                            "details": {"family": "llama"},
                        },
                    ]
                },
            )
        if request.url.path == "/api/show":
            model_name = (body or {}).get("model") or (body or {}).get("name")
            if model_name == "custom-internal-vlm:latest":
                return httpx.Response(
                    200,
                    json={
                        "capabilities": ["completion", "vision", "tools"],
                        "model_info": {
                            "general.architecture": "qwen2vl",
                            "qwen2vl.context_length": 32768,
                        },
                    },
                )
            if model_name == "minicpm-v4.6:latest":
                # Simulate /api/show failure to verify heuristic fallback works
                return httpx.Response(500, json={"error": "show failed"})
            if model_name == "nomic-embed-text:latest":
                return httpx.Response(
                    200,
                    json={
                        "capabilities": ["embedding"],
                        "model_info": {"nomic-bert.context_length": 8192},
                    },
                )
            if model_name == "deepseek-r1:8b":
                return httpx.Response(
                    200,
                    json={
                        "capabilities": ["completion", "thinking"],
                        "model_info": {"llama.context_length": 65536},
                    },
                )
        return httpx.Response(404, json={"error": "not found"})

    provider = OllamaProvider(
        provider_id="prov-ollama",
        base_url="http://localhost:11434/",
        selected_model="minicpm-v4.6:latest",
        transport=httpx.MockTransport(handler),
    )

    conn = provider.test_connection()
    assert conn.ok is True
    assert conn.status == "connected"
    assert conn.discovered_models == 4

    models = provider.list_models()
    by_id = {m.model_id: m for m in models}
    assert set(by_id.keys()) == {
        "minicpm-v4.6:latest",
        "nomic-embed-text:latest",
        "deepseek-r1:8b",
        "custom-internal-vlm:latest",
    }

    minicpm = by_id["minicpm-v4.6:latest"]
    assert minicpm.capabilities["vision"] is True
    assert minicpm.capabilities["text"] is True
    assert minicpm.capabilities["json_output"] is True
    assert minicpm.capabilities["embeddings"] is False

    embed = by_id["nomic-embed-text:latest"]
    assert embed.capabilities["embeddings"] is True
    assert embed.capabilities["text"] is False
    assert embed.capabilities["vision"] is False
    assert embed.context_length == 8192

    r1 = by_id["deepseek-r1:8b"]
    assert r1.capabilities["reasoning"] is True
    assert r1.capabilities["text"] is True
    assert r1.context_length == 65536

    custom_vlm = by_id["custom-internal-vlm:latest"]
    assert custom_vlm.capabilities["vision"] is True
    assert custom_vlm.capabilities["function_calling"] is True
    assert custom_vlm.context_length == 32768

    assert provider.get_capabilities("minicpm-v4.6:latest")["vision"] is True
    assert provider.get_capabilities("llava:13b")["vision"] is True
    assert provider.get_capabilities("qwen2.5-vl:7b")["vision"] is True


def test_ollama_infer_vision_json_think_stripping_and_embeddings():
    from app.ai.providers.local.ollama import OllamaProvider

    requests_seen: list[tuple[str, dict[str, Any]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        requests_seen.append((request.url.path, body))
        if request.url.path == "/api/chat":
            return httpx.Response(
                200,
                json={
                    "model": "minicpm-v4.6:latest",
                    "message": {
                        "role": "assistant",
                        "content": '<think>internal reasoning</think>\n{"slots": ["09:00"]}',
                    },
                    "done_reason": "stop",
                    "prompt_eval_count": 145,
                    "eval_count": 28,
                    "total_duration": 512000000,
                },
            )
        if request.url.path == "/api/embeddings":
            return httpx.Response(
                200,
                json={
                    "model": "nomic-embed-text:latest",
                    "embedding": [0.25, -0.5, 0.75],
                    "prompt_eval_count": 9,
                },
            )
        return httpx.Response(404, json={"error": "unexpected path"})

    provider = OllamaProvider(
        provider_id="prov-ollama-1",
        selected_model="minicpm-v4.6:latest",
        settings={"num_ctx": 8192},
        transport=httpx.MockTransport(handler),
    )

    schema = {
        "type": "json_schema",
        "json_schema": {
            "name": "timetable_extract",
            "strict": True,
            "schema": {"type": "object", "properties": {"slots": {"type": "array"}}},
        },
    }
    vision_resp = provider.infer(
        StandardizedRequest(
            task_type="vision",
            prompt="Extract slots",
            system_prompt="Return strict JSON",
            images=[PNG_BYTES, JPEG_BYTES],
            response_format=schema,
            max_tokens=512,
            temperature=0.1,
        )
    )

    assert vision_resp.text == '{"slots": ["09:00"]}'
    assert vision_resp.provider_id == "prov-ollama-1"
    assert vision_resp.provider_type == "ollama"
    assert vision_resp.requested_model == "minicpm-v4.6:latest"
    assert vision_resp.resolved_model == "minicpm-v4.6:latest"
    assert vision_resp.is_free is True
    assert vision_resp.usage.input_tokens == 145
    assert vision_resp.usage.output_tokens == 28
    assert vision_resp.usage.reported_cost_usd == 0.0

    chat_path, chat_body = requests_seen[0]
    assert chat_path == "/api/chat"
    assert chat_body["stream"] is False
    assert chat_body["think"] is False
    assert chat_body["format"] == {"type": "object", "properties": {"slots": {"type": "array"}}}
    assert chat_body["options"] == {"temperature": 0.1, "num_predict": 512, "num_ctx": 8192}
    assert chat_body["messages"][0] == {"role": "system", "content": "Return strict JSON"}
    assert chat_body["messages"][1]["role"] == "user"
    assert chat_body["messages"][1]["content"] == "Extract slots"
    assert chat_body["messages"][1]["images"] == [
        base64.b64encode(PNG_BYTES).decode("ascii"),
        base64.b64encode(JPEG_BYTES).decode("ascii"),
    ]

    # Embedding request
    emb_resp = provider.infer(
        StandardizedRequest(
            task_type="embedding",
            prompt="CS101 Data Structures",
            model_override="nomic-embed-text:latest",
        )
    )
    assert json.loads(emb_resp.text) == [0.25, -0.5, 0.75]
    assert emb_resp.is_free is True
    assert emb_resp.usage.input_tokens == 9
    assert emb_resp.usage.output_tokens == 0
    assert emb_resp.usage.reported_cost_usd == 0.0
    emb_path, emb_body = requests_seen[1]
    assert emb_path == "/api/embeddings"
    assert emb_body == {"model": "nomic-embed-text:latest", "prompt": "CS101 Data Structures"}


def test_ollama_error_mapping_404_and_network_failure():
    from app.ai.providers.local.ollama import OllamaProvider

    missing_provider = OllamaProvider(
        selected_model="missing:latest",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(404, json={"error": "model 'missing:latest' not found"})
        ),
    )
    with pytest.raises(ProviderError) as exc_404:
        missing_provider.infer(StandardizedRequest(task_type="text", prompt="hello"))
    assert exc_404.value.failure_kind == "unavailable"
    assert exc_404.value.status_code == 404
    assert exc_404.value.provider_type == "ollama"

    def raise_connect_error(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused", request=request)

    offline_provider = OllamaProvider(
        selected_model="minicpm-v4.6:latest",
        transport=httpx.MockTransport(raise_connect_error),
    )
    conn = offline_provider.test_connection()
    assert conn.ok is False
    assert conn.status == "error"

    with pytest.raises(ProviderError) as exc_net:
        offline_provider.infer(StandardizedRequest(task_type="text", prompt="hello"))
    assert exc_net.value.failure_kind == "unavailable"
    assert exc_net.value.provider_type == "ollama"


@pytest.mark.parametrize(
    ("cls_name", "expected_type", "expected_default_url"),
    [
        ("LMStudioProvider", "lmstudio", "http://localhost:1234/v1"),
        ("VLLMProvider", "vllm", "http://localhost:8000/v1"),
    ],
)
def test_lmstudio_and_vllm_openai_compatible_local_providers(
    cls_name: str,
    expected_type: str,
    expected_default_url: str,
):
    from app.ai.providers import local as local_pkg

    provider_cls = getattr(local_pkg, cls_name)
    requests_seen: list[tuple[str, str, dict[str, Any] | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8")) if request.content else None
        requests_seen.append((request.method, str(request.url), body))
        if request.url.path.endswith("/models"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"id": "qwen2.5-vl-7b-instruct", "max_model_len": 32768},
                        {"id": "qwen2.5-7b-instruct", "context_length": 16384},
                    ]
                },
            )
        if request.url.path.endswith("/chat/completions"):
            return httpx.Response(
                200,
                json={
                    "id": "chatcmpl-local-1",
                    "model": (body or {}).get("model"),
                    "choices": [
                        {
                            "finish_reason": "stop",
                            "message": {"content": '<think>check</think>{"ok": true}'},
                        }
                    ],
                    "usage": {"prompt_tokens": 22, "completion_tokens": 7},
                },
            )
        return httpx.Response(404)

    provider = provider_cls(
        provider_id=f"prov-{expected_type}",
        selected_model="qwen2.5-vl-7b-instruct",
        transport=httpx.MockTransport(handler),
    )

    conn = provider.test_connection()
    assert conn.ok is True
    assert conn.status == "connected"
    assert conn.discovered_models == 2

    models = provider.list_models()
    assert [m.model_id for m in models] == ["qwen2.5-vl-7b-instruct", "qwen2.5-7b-instruct"]
    assert models[0].capabilities["vision"] is True
    assert models[0].context_length == 32768

    # Vision request
    vision_resp = provider.infer(
        StandardizedRequest(
            task_type="vision",
            prompt="Read cell",
            images=[PNG_BYTES],
            response_format={"type": "json_object"},
        )
    )
    assert vision_resp.text == '{"ok": true}'
    assert vision_resp.is_free is True
    assert vision_resp.usage.reported_cost_usd == 0.0
    assert vision_resp.provider_type == expected_type

    # Text JSON request
    text_resp = provider.infer(
        StandardizedRequest(
            task_type="text",
            prompt="Classify",
            model_override="qwen2.5-7b-instruct",
            response_format={"type": "json_object"},
        )
    )
    assert text_resp.text == '{"ok": true}'
    assert text_resp.is_free is True
    assert text_resp.usage.reported_cost_usd == 0.0

    chat_calls = [item for item in requests_seen if item[1].endswith("/chat/completions")]
    assert chat_calls[0][1] == f"{expected_default_url}/chat/completions"
    first_chat_body = chat_calls[0][2]
    second_chat_body = chat_calls[1][2]
    assert first_chat_body is not None
    assert second_chat_body is not None
    vision_msg = first_chat_body["messages"][0]
    assert vision_msg["content"][1]["type"] == "image_url"
    assert vision_msg["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert second_chat_body["response_format"] == {"type": "json_object"}


def test_custom_local_provider_with_bearer_token_and_custom_headers(monkeypatch):
    from app.ai.providers.local.custom import CustomLocalProvider

    monkeypatch.setattr(config_module, "AI_ENCRYPTION_KEY", "test-custom-local-key")
    record = ProviderRecord(
        id="prov-custom-1",
        name="Campus Local Gateway",
        provider_type="custom_local",
        category="local",
        base_url="http://10.0.0.25:8080/v1",
        encrypted_api_key=encrypt_secret("local-secret-token"),
        key_hint="...oken",
        selected_model="llava-next-8b",
        extra_headers_json={"X-Local-Gateway": "feeliq-lab"},
    )

    captured_headers: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_headers.append(dict(request.headers))
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "llava-next-8b"}]})
        if request.url.path.endswith("/chat/completions"):
            return httpx.Response(
                200,
                json={
                    "model": "llava-next-8b",
                    "choices": [{"finish_reason": "stop", "message": {"content": '{"room": "B-204"}'}}],
                    "usage": {"prompt_tokens": 15, "completion_tokens": 6},
                },
            )
        return httpx.Response(404)

    provider = CustomLocalProvider(record, transport=httpx.MockTransport(handler))
    conn = provider.test_connection()
    assert conn.ok is True
    assert conn.discovered_models == 1

    resp = provider.infer(
        StandardizedRequest(
            task_type="vision",
            prompt="Extract room",
            images=[PNG_BYTES],
            response_format={"type": "json_object"},
        )
    )
    assert resp.text == '{"room": "B-204"}'
    assert resp.provider_type == "custom_local"
    assert resp.is_free is True
    assert resp.usage.reported_cost_usd == 0.0

    for hdrs in captured_headers:
        assert hdrs["authorization"] == "Bearer local-secret-token"
        assert hdrs["x-local-gateway"] == "feeliq-lab"

    # Without bearer token, Authorization header should be omitted
    no_auth_headers: list[dict[str, str]] = []
    no_auth = CustomLocalProvider(
        base_url="http://localhost:8081/v1",
        selected_model="qwen2.5-7b",
        transport=httpx.MockTransport(
            lambda req: (
                no_auth_headers.append(dict(req.headers)),
                httpx.Response(200, json={"data": [{"id": "qwen2.5-7b"}]}),
            )[1]
        ),
    )
    assert no_auth.list_models()[0].model_id == "qwen2.5-7b"
    assert "authorization" not in no_auth_headers[0]


def test_local_providers_pin_category_ollama_strips_both_and_reasoning_word_boundary():
    from app.ai.providers.local.custom import CustomLocalProvider
    from app.ai.providers.local.lmstudio import LMStudioProvider
    from app.ai.providers.local.ollama import OllamaProvider
    from app.ai.providers.local.vllm import VLLMProvider
    from app.ai.providers.openai_compat import infer_model_capabilities

    # Local providers must pin category="local" even if cloud is passed
    for cls in (OllamaProvider, LMStudioProvider, VLLMProvider, CustomLocalProvider):
        inst = cls(category="cloud", base_url="http://localhost:11434")
        assert inst.category == "local"

    # Word-boundary matching for o1/o3 reasoning hints
    assert infer_model_capabilities("openai/o1-preview")["reasoning"] is True
    assert infer_model_capabilities("o3-mini")["reasoning"] is True
    assert infer_model_capabilities("audio1-transcribe")["reasoning"] is False
    assert infer_model_capabilities("proto3-vision")["reasoning"] is False

    # Ollama strips both format and think across repeated 400/422 responses
    seen_payloads: list[dict[str, Any]] = []

    def ollama_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/chat":
            body = json.loads(request.content.decode("utf-8"))
            seen_payloads.append(body)
            if len(seen_payloads) == 1:
                return httpx.Response(400, json={"error": "unknown field: format"})
            if len(seen_payloads) == 2:
                return httpx.Response(400, json={"error": "unknown field: think"})
            return httpx.Response(
                200,
                json={"model": "llama3", "message": {"content": "ok"}, "prompt_eval_count": 5, "eval_count": 2},
            )
        return httpx.Response(404)

    ollama = OllamaProvider(
        base_url="http://localhost:11434",
        selected_model="llama3",
        transport=httpx.MockTransport(ollama_handler),
    )
    resp = ollama.infer(
        StandardizedRequest(
            task_type="text",
            prompt="Hi",
            response_format={"type": "json_object"},
        )
    )
    assert resp.text == "ok"
    assert len(seen_payloads) == 3
    assert "format" in seen_payloads[0] and "think" in seen_payloads[0]
    assert "format" not in seen_payloads[1] and "think" in seen_payloads[1]
    assert "format" not in seen_payloads[2] and "think" not in seen_payloads[2]
