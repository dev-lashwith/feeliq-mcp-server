import asyncio
import json

import httpx
import numpy as np
import pytest

import app.vision.ollama_client as ollama_client
from app.vision.grid import GridCell
from app.vision.ollama_client import OllamaError, _parse_faculty_response


@pytest.fixture(autouse=True)
def legacy_provider_configuration(monkeypatch):
    # Most tests exercise the legacy provider flags independently of the host environment.
    monkeypatch.setattr(ollama_client, "MODEL_CATEGORIES_CONFIGURED", False)


def test_model_categories_allow_both_with_explicit_provider(monkeypatch):
    monkeypatch.setattr(ollama_client, "MODEL_CATEGORIES_CONFIGURED", True)
    monkeypatch.setattr(ollama_client, "USE_LOCAL_MODEL", True)
    monkeypatch.setattr(ollama_client, "USE_CLOUD_MODEL", True)
    for provider in ("ollama", "groq", "openrouter"):
        monkeypatch.setattr(ollama_client, "AI_MODEL_PROVIDER", provider)
        assert ollama_client.active_ai_provider() == provider
    monkeypatch.setattr(ollama_client, "AI_MODEL_PROVIDER", "")
    with pytest.raises(OllamaError, match="AI_MODEL_PROVIDER"):
        ollama_client.active_ai_provider()
    monkeypatch.setattr(ollama_client, "USE_CLOUD_MODEL", False)
    assert ollama_client.active_ai_provider() == "ollama"
    monkeypatch.setattr(ollama_client, "AI_MODEL_PROVIDER", "openrouter")
    with pytest.raises(OllamaError, match="enabled category"):
        ollama_client.active_ai_provider()
    monkeypatch.setattr(ollama_client, "AI_MODEL_PROVIDER", "")
    monkeypatch.setattr(ollama_client, "USE_LOCAL_MODEL", False)
    with pytest.raises(OllamaError, match="disabled"):
        ollama_client.active_ai_provider()


def faculty_row(name="R. Kumar", abbreviation="RK"):
    return {"name": name, "abbreviation": abbreviation, "confidence": 0.9, "evidence": f"{abbreviation} - {name}"}


def test_parse_faculty_response_accepts_fenced_json_with_preamble():
    content = "Faculty table found:\n```json\n{\"faculty\": [{\"name\": \"R. Kumar\", \"abbreviation\": \"RK\", \"confidence\": 0.9, \"evidence\": \"RK - R. Kumar\"}]}\n```"

    assert _parse_faculty_response(content) == {"faculty": [faculty_row()]}


def test_parse_faculty_response_accepts_wrapped_and_python_style_objects():
    content = "Result: {'data': {'faculty': [{'name': 'R. Kumar', 'abbreviation': 'RK', 'confidence': 0.9, 'evidence': 'RK - R. Kumar'}]}}"

    assert _parse_faculty_response(content) == {"faculty": [faculty_row()]}


def test_parse_faculty_response_accepts_a_direct_list():
    assert _parse_faculty_response([faculty_row()]) == {"faculty": [faculty_row()]}


def test_parse_faculty_response_reports_missing_faculty_list():
    with pytest.raises(OllamaError, match="did not contain a faculty list"):
        _parse_faculty_response("{\"subjects\": []}")


def test_ai_provider_toggle_validation(monkeypatch):
    monkeypatch.setattr(ollama_client, "USE_OLLAMA_MODEL", True)
    monkeypatch.setattr(ollama_client, "USE_GROQ_MODEL", False)
    monkeypatch.setattr(ollama_client, "USE_OPENROUTER_MODEL", False)
    assert ollama_client.active_ai_provider() == "ollama"
    assert ollama_client.active_ai_model() == ollama_client.OLLAMA_MODEL

    monkeypatch.setattr(ollama_client, "USE_OLLAMA_MODEL", False)
    monkeypatch.setattr(ollama_client, "USE_GROQ_MODEL", True)
    monkeypatch.setattr(ollama_client, "USE_OPENROUTER_MODEL", False)
    assert ollama_client.active_ai_provider() == "groq"
    assert ollama_client.active_ai_model() == ollama_client.GROQ_MODEL

    monkeypatch.setattr(ollama_client, "USE_OLLAMA_MODEL", False)
    monkeypatch.setattr(ollama_client, "USE_GROQ_MODEL", False)
    monkeypatch.setattr(ollama_client, "USE_OPENROUTER_MODEL", True)
    assert ollama_client.active_ai_provider() == "openrouter"
    assert ollama_client.active_ai_model() == ollama_client.OPENROUTER_MODEL

    monkeypatch.setattr(ollama_client, "USE_OLLAMA_MODEL", True)
    monkeypatch.setattr(ollama_client, "USE_GROQ_MODEL", True)
    monkeypatch.setattr(ollama_client, "USE_OPENROUTER_MODEL", False)
    with pytest.raises(OllamaError, match="only one AI provider"):
        ollama_client.active_ai_provider()
    invalid_status = asyncio.run(ollama_client.ollama_status())
    assert invalid_status["ai_provider"] == "invalid"
    assert invalid_status["provider_reachable"] is False

    monkeypatch.setattr(ollama_client, "USE_OLLAMA_MODEL", False)
    monkeypatch.setattr(ollama_client, "USE_GROQ_MODEL", True)
    monkeypatch.setattr(ollama_client, "USE_OPENROUTER_MODEL", True)
    with pytest.raises(OllamaError, match="only one AI provider"):
        ollama_client.active_ai_provider()

    monkeypatch.setattr(ollama_client, "USE_OLLAMA_MODEL", False)
    monkeypatch.setattr(ollama_client, "USE_GROQ_MODEL", False)
    monkeypatch.setattr(ollama_client, "USE_OPENROUTER_MODEL", False)
    with pytest.raises(OllamaError, match="No AI vision provider is enabled"):
        ollama_client.active_ai_provider()


def test_groq_cell_and_page_extraction_and_status(monkeypatch):
    monkeypatch.setattr(ollama_client, "USE_OLLAMA_MODEL", False)
    monkeypatch.setattr(ollama_client, "USE_GROQ_MODEL", True)
    monkeypatch.setattr(ollama_client, "USE_OPENROUTER_MODEL", False)
    monkeypatch.setattr(ollama_client, "GROQ_API_KEY", "gsk_test_secret")
    monkeypatch.setattr(ollama_client, "GROQ_BASE_URL", "https://api.groq.com/openai/v1")
    monkeypatch.setattr(ollama_client, "GROQ_MODEL", "qwen/qwen3.8-27b")
    monkeypatch.setattr(ollama_client, "GROQ_CONCURRENCY", 1)

    requests_seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8")) if request.content else None
        requests_seen.append((request.method, str(request.url), dict(request.headers), body))
        if request.method == "GET" and str(request.url).endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "qwen/qwen3.8-27b"}]})
        if body and body.get("response_format", {}).get("type") == "json_schema":
            return httpx.Response(400, text="json_schema unsupported for custom model")
        if body and body.get("response_format", {}).get("type") == "json_object":
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "faculty": [faculty_row()],
                                        "subjects": [],
                                        "relationships": [],
                                        "page_details": [],
                                    }
                                )
                            }
                        }
                    ]
                },
            )
        return httpx.Response(200, json={"choices": [{"message": {"content": "<think>reading cell</think>CS301\nDSA"}}]})

    transport = httpx.MockTransport(handler)
    real_client = httpx.Client
    monkeypatch.setattr(ollama_client.httpx, "Client", lambda *a, **kw: real_client(*a, transport=transport, **kw))

    img = np.full((60, 120, 3), 255, dtype=np.uint8)
    img[15:40, 20:95] = 0
    cells = [GridCell(row=0, column=0, rowspan=1, colspan=1, x=0, y=0, width=120, height=60)]
    cell_json = json.loads(ollama_client._transcribe_cells(img, cells))
    assert cell_json["texts"][0]["text"] == "CS301\nDSA"
    assert requests_seen[0][1] == "https://api.groq.com/openai/v1/chat/completions"
    assert requests_seen[0][2]["authorization"] == "Bearer gsk_test_secret"
    assert requests_seen[0][3]["messages"][0]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")

    page_res = ollama_client._extract_page_entities(img, {"source": "ocr", "lines": []})
    assert page_res["faculty"][0]["name"] == "R. Kumar"
    assert requests_seen[1][3]["response_format"]["type"] == "json_schema"
    assert requests_seen[2][3]["response_format"]["type"] == "json_object"

    status = asyncio.run(ollama_client.ollama_status())
    assert status["ai_provider"] == "groq"
    assert status["provider_reachable"] is True
    assert status["groq_reachable"] is True
    assert status["ollama_reachable"] is False
    assert status["configured_model"] == "qwen/qwen3.8-27b"


def test_groq_batch_sheet_and_429_retry_after(monkeypatch):
    monkeypatch.setattr(ollama_client, "USE_OLLAMA_MODEL", False)
    monkeypatch.setattr(ollama_client, "USE_GROQ_MODEL", True)
    monkeypatch.setattr(ollama_client, "USE_OPENROUTER_MODEL", False)
    monkeypatch.setattr(ollama_client, "GROQ_API_KEY", "gsk_test_secret")
    monkeypatch.setattr(ollama_client, "GROQ_MODEL", "qwen/qwen3.8-27b")
    monkeypatch.setattr(ollama_client, "GROQ_CONCURRENCY", 1)

    sleeps = []
    monkeypatch.setattr(ollama_client.time, "sleep", lambda s: sleeps.append(s))

    attempts = {"count": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        if attempts["count"] == 1:
            return httpx.Response(429, headers={"retry-after": "1.5"}, text="rate limit")
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "cells": [
                                        {"id": 0, "text": "Day"},
                                        {"id": 1, "text": "09:00"},
                                        {"id": 2, "text": "CS301"},
                                    ]
                                }
                            )
                        }
                    }
                ]
            },
        )

    transport = httpx.MockTransport(handler)
    real_client = httpx.Client
    monkeypatch.setattr(ollama_client.httpx, "Client", lambda *a, **kw: real_client(*a, transport=transport, **kw))

    img = np.full((60, 360, 3), 255, dtype=np.uint8)
    for idx in range(3):
        img[15:40, idx * 120 + 20 : idx * 120 + 95] = 0
    cells = [
        GridCell(row=0, column=idx, rowspan=1, colspan=1, x=idx * 120, y=0, width=120, height=60)
        for idx in range(3)
    ]
    res = json.loads(ollama_client._transcribe_cells(img, cells))
    assert attempts["count"] == 2
    assert len(sleeps) == 1 and sleeps[0] >= 1.5
    assert [item["text"] for item in res["texts"]] == ["Day", "09:00", "CS301"]


def test_groq_proactive_tpm_pacing_and_reset_header_floor(monkeypatch):
    import json as json_mod
    import time as time_mod
    import httpx
    from app.vision import ollama_client as oc

    monkeypatch.setattr(oc, "GROQ_API_KEY", "test-key")
    monkeypatch.setattr(oc, "GROQ_MODEL", "qwen/qwen3.8-27b")
    monkeypatch.setattr(oc, "GROQ_CONCURRENCY", 1)
    monkeypatch.setattr(oc, "_groq_pace_until", 0.0)

    slept: list[float] = []
    monkeypatch.setattr(time_mod, "sleep", lambda sec: slept.append(sec))

    responses = [
        httpx.Response(
            200,
            headers={
                "x-ratelimit-limit-tokens": "8000",
                "x-ratelimit-remaining-tokens": "1669",
                "x-ratelimit-reset-tokens": "12s",
            },
            json={"choices": [{"message": {"content": '{"ok": 1}'}}]},
        ),
        httpx.Response(
            429,
            headers={
                "retry-after": "0",
                "x-ratelimit-reset-tokens": "20s",
                "x-ratelimit-remaining-requests": "50",
            },
            json={"error": {"message": "Rate limit reached"}},
        ),
        httpx.Response(
            200,
            headers={
                "x-ratelimit-limit-tokens": "8000",
                "x-ratelimit-remaining-tokens": "7500",
                "x-ratelimit-reset-tokens": "1s",
            },
            json={"choices": [{"message": {"content": '{"ok": 2}'}}]},
        ),
    ]
    call_idx = {"i": 0}

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, *args, **kwargs):
            idx = call_idx["i"]
            call_idx["i"] += 1
            return responses[idx]

    monkeypatch.setattr(httpx, "Client", FakeClient)

    try:
        msgs = [{"role": "user", "content": [{"type": "text", "text": "read"}, {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,AA=="}}]}]
        first = oc._call_openai_chat(msgs, max_tokens=512, provider="groq")
        assert json_mod.loads(first) == {"ok": 1}
        assert slept == []

        second = oc._call_openai_chat(msgs, max_tokens=512, provider="groq")
        assert json_mod.loads(second) == {"ok": 2}
        # First sleep is proactive pace (~12.5s), second is 429 reset_tokens floor (20.5s) not retry-after 0!
        assert len(slept) == 2
        assert 11.5 <= slept[0] <= 13.0
        assert slept[1] == 20.5
    finally:
        monkeypatch.setattr(oc, "_groq_pace_until", 0.0)


def test_openrouter_batch_page_extraction_and_status(monkeypatch):
    monkeypatch.setattr(ollama_client, "USE_OLLAMA_MODEL", False)
    monkeypatch.setattr(ollama_client, "USE_GROQ_MODEL", False)
    monkeypatch.setattr(ollama_client, "USE_OPENROUTER_MODEL", True)
    monkeypatch.setattr(ollama_client, "OPENROUTER_API_KEY", "sk-or-test-secret")
    monkeypatch.setattr(ollama_client, "OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
    monkeypatch.setattr(ollama_client, "OPENROUTER_MODEL", "qwen/qwen2.5-vl-72b-instruct")
    monkeypatch.setattr(ollama_client, "OPENROUTER_CONCURRENCY", 2)

    requests_seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8")) if request.content else None
        requests_seen.append((request.method, str(request.url), dict(request.headers), body))
        if request.method == "GET" and str(request.url).endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "qwen/qwen2.5-vl-72b-instruct"}]})
        if body and isinstance(body.get("response_format"), dict):
            fmt_type = body["response_format"].get("type")
            if fmt_type == "json_schema":
                return httpx.Response(400, text="json_schema unsupported")
            if fmt_type == "json_object" and "Analyze the complete original source timetable page" in str(body["messages"]):
                return httpx.Response(422, text="response_format json_object rejected")
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {"cells": [{"id": 0, "text": "Day"}, {"id": 1, "text": "09:00"}]}
                                )
                            }
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "faculty": [faculty_row()],
                                    "subjects": [],
                                    "relationships": [],
                                    "page_details": [],
                                }
                            )
                        }
                    }
                ]
            },
        )

    transport = httpx.MockTransport(handler)
    real_client = httpx.Client
    monkeypatch.setattr(ollama_client.httpx, "Client", lambda *a, **kw: real_client(*a, transport=transport, **kw))

    img = np.full((60, 240, 3), 255, dtype=np.uint8)
    for idx in range(2):
        img[15:40, idx * 120 + 20 : idx * 120 + 95] = 0
    cells = [
        GridCell(row=0, column=idx, rowspan=1, colspan=1, x=idx * 120, y=0, width=120, height=60)
        for idx in range(2)
    ]
    res = json.loads(ollama_client._transcribe_cells(img, cells))
    assert [item["text"] for item in res["texts"]] == ["Day", "09:00"]
    assert requests_seen[0][1] == "https://openrouter.ai/api/v1/chat/completions"
    assert requests_seen[0][2]["authorization"] == "Bearer sk-or-test-secret"
    assert "http-referer" in requests_seen[0][2] and "x-title" in requests_seen[0][2]
    assert requests_seen[0][3]["max_tokens"] == 512
    assert all(
        request[3]["provider"] == {"zdr": True, "data_collection": "deny"}
        for request in requests_seen
        if request[1].endswith("/chat/completions")
    )
    assert requests_seen[0][3]["messages"][0]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,")

    page_res = ollama_client._extract_page_entities(img, {"source": "ocr", "lines": []})
    assert page_res["faculty"][0]["name"] == "R. Kumar"
    assert requests_seen[1][3]["response_format"]["type"] == "json_schema"
    assert requests_seen[2][3]["response_format"]["type"] == "json_object"
    assert "response_format" not in requests_seen[3][3]

    status = asyncio.run(ollama_client.ollama_status())
    assert status["ai_provider"] == "openrouter"
    assert status["provider_reachable"] is True
    assert status["openrouter_reachable"] is True
    assert status["openrouter_api_key_configured"] is True
    assert status["groq_reachable"] is False
    assert status["ollama_reachable"] is False
    assert status["configured_model"] == "qwen/qwen2.5-vl-72b-instruct"
