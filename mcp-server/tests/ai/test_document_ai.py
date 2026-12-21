from __future__ import annotations

import ast
import asyncio
import json
from pathlib import Path
from typing import Any

import cv2
import httpx
import numpy as np
import pytest

import app.core.config as config_module
import app.core.database as database_module
from app.ai.core.registry import get_ai_registry
from app.ai.providers.base import ProviderError
from app.ai.services.crypto import encrypt_secret
from app.vision.grid import GridCell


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


def test_extract_cell_texts_preserves_prefilled_batches_cloud_and_falls_back_missing_ids(monkeypatch):
    from app.ai.services import document_ai

    monkeypatch.setattr(config_module, "AI_ENCRYPTION_KEY", "test-doc-ai-key")
    monkeypatch.setattr(config_module, "LOCAL_MODELS", False)
    monkeypatch.setattr(config_module, "CLOUD_MODELS", True)

    with database_module.database() as conn:
        _clear_ai_tables(conn)
        pid = _insert_provider(
            conn,
            name="Groq Vision",
            provider_type="groq",
            category="cloud",
            base_url="https://api.groq.com/openai/v1",
            api_key="gsk_test_doc_ai",
            selected_model="qwen/qwen3.8-27b",
            settings_json={"is_free_tier": True, "concurrency": 1, "max_retries": 0},
            zdr_attested=True,
            no_training_attested=True,
            is_default=True,
            priority=10,
        )
        _insert_model(
            conn,
            provider_id=pid,
            model_id="qwen/qwen3.8-27b",
            capabilities={"text": True, "vision": True, "json_output": True},
            pricing={"is_free": True},
            zdr_eligible=True,
        )
        conn.execute("UPDATE ai.settings SET config_version = config_version + 1 WHERE id = 1")
    get_ai_registry().invalidate()

    # Cell 0 is prefilled, Cell 1 & Cell 2 have ink, Cell 3 is blank
    img = np.full((80, 480, 3), 255, dtype=np.uint8)
    cv2.putText(img, "PRE", (15, 50), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 2)
    cv2.putText(img, "DSA", (135, 50), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 2)
    cv2.putText(img, "DBMS", (255, 50), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 2)
    cells = [
        GridCell(row=0, column=idx, rowspan=1, colspan=1, x=idx * 120, y=0, width=120, height=80)
        for idx in range(4)
    ]

    seen_requests: list[tuple[str, list[str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        content = body["messages"][0]["content"]
        prompt_text = content[0]["text"]
        image_urls = [c["image_url"]["url"] for c in content if c.get("type") == "image_url"]
        seen_requests.append((prompt_text, image_urls))
        if len(seen_requests) == 1:
            # Batch sheet request: intentionally omit ID=2 to trigger single-cell fallback!
            assert image_urls[0].startswith("data:image/jpeg;base64,")
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": json.dumps({"cells": [{"id": 1, "text": "DSA Lab"}]})}}]},
            )
        # Single-cell fallback for missing ID=2
        assert "2" in prompt_text
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": json.dumps({"cells": [{"id": 2, "text": "DBMS"}]})}}]},
        )

    transport = httpx.MockTransport(handler)
    service = document_ai.get_ai_execution_service()
    orig_execute = service.execute
    captured_requests: list[Any] = []

    def spying_execute(req, **kwargs):
        captured_requests.append(req)
        kwargs.setdefault("transport_factory", lambda _rec: transport)
        return orig_execute(req, **kwargs)

    monkeypatch.setattr(service, "execute", spying_execute)

    raw_json = asyncio.run(
        document_ai.extract_cell_texts(
            img,
            cells,
            prefilled_texts={0: "Prefilled Header"},
            ocr_layout={"source": "ocr", "words": []},
        )
    )
    payload = json.loads(raw_json)
    assert payload == {
        "texts": [
            {"id": 0, "text": "Prefilled Header"},
            {"id": 1, "text": "DSA Lab"},
            {"id": 2, "text": "DBMS"},
            {"id": 3, "text": ""},
        ],
        "visible_ids": [1, 2],
    }
    assert len(seen_requests) == 2
    assert len(captured_requests) == 2
    assert captured_requests[0].task_type == "table_extraction"
    assert captured_requests[0].image_arrays is not None and len(captured_requests[0].image_arrays) == 1
    assert captured_requests[0].ocr_layout == {"source": "ocr", "words": []}


def test_extract_page_entities_composite_sarvam_pipeline_links_usage_and_enforces_cost_guard(monkeypatch):
    from app.ai.services import document_ai

    monkeypatch.setattr(config_module, "AI_ENCRYPTION_KEY", "test-sarvam-composite-key")
    monkeypatch.setattr(config_module, "LOCAL_MODELS", False)
    monkeypatch.setattr(config_module, "CLOUD_MODELS", True)

    with database_module.database() as conn:
        _clear_ai_tables(conn)
        sarvam_pid = _insert_provider(
            conn,
            name="Sarvam AI",
            provider_type="sarvam",
            category="cloud",
            base_url="https://api.sarvam.ai/v1",
            api_key="sarvam_test_key",
            selected_model="sarvam-document-intelligence",
            settings_json={"poll_interval_seconds": 0.0, "is_free_tier": False},
            zdr_attested=True,
            no_training_attested=True,
            is_default=True,
            priority=10,
        )
        sarvam_doc_mid = _insert_model(
            conn,
            provider_id=sarvam_pid,
            model_id="sarvam-document-intelligence",
            capabilities={"text": False, "vision": True, "pdf": True, "ocr": True, "json_output": False},
            pricing={"is_free": False, "estimated_request_cost_usd": 0.02},
            zdr_eligible=True,
        )
        groq_pid = _insert_provider(
            conn,
            name="Groq Structurer",
            provider_type="groq",
            category="cloud",
            base_url="https://api.groq.com/openai/v1",
            api_key="gsk_structurer_key",
            selected_model="llama-3.3-70b-versatile",
            settings_json={"is_free_tier": True, "max_retries": 0},
            zdr_attested=True,
            no_training_attested=True,
            is_default=False,
            priority=20,
        )
        _insert_model(
            conn,
            provider_id=groq_pid,
            model_id="llama-3.3-70b-versatile",
            capabilities={"text": True, "vision": False, "json_output": True},
            pricing={"is_free": True},
            zdr_eligible=True,
        )
        conn.execute(
            """UPDATE ai.routing_profiles
               SET preferred_provider_id = %s::uuid,
                   preferred_model_id = %s::uuid,
                   allow_paid_fallback = TRUE
               WHERE task_type = 'document'""",
            (sarvam_pid, sarvam_doc_mid),
        )
        conn.execute("UPDATE ai.settings SET config_version = config_version + 1 WHERE id = 1")
    get_ai_registry().invalidate()

    sarvam_calls: list[tuple[str, str]] = []
    groq_prompts: list[str] = []

    def composite_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        sarvam_calls.append((request.method, url))
        if "api.sarvam.ai" in url:
            if request.method == "POST" and url.endswith("/document-intelligence/jobs"):
                return httpx.Response(200, json={"job_id": "job-77"})
            if request.method == "POST" and url.endswith("/document-intelligence/jobs/job-77/files"):
                return httpx.Response(200, json={"ok": True})
            if request.method == "GET" and url.endswith("/document-intelligence/jobs/job-77"):
                return httpx.Response(
                    200,
                    json={
                        "job_state": "completed",
                        "markdown": "# Faculty Legend\n- CS401 Operating Systems — Prof. R. Kumar (RK)",
                    },
                )
        if "api.groq.com" in url:
            body = json.loads(request.content.decode("utf-8"))
            groq_prompts.append(str(body["messages"][-1]["content"]))
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "faculty": [
                                            {
                                                "name": "Prof. R. Kumar",
                                                "abbreviation": "RK",
                                                "confidence": 0.95,
                                                "evidence": "Prof. R. Kumar (RK)",
                                            }
                                        ],
                                        "subjects": [
                                            {
                                                "name": "Operating Systems",
                                                "code": "CS401",
                                                "abbreviation": "OS",
                                                "confidence": 0.92,
                                                "evidence": "CS401 Operating Systems",
                                            }
                                        ],
                                        "relationships": [
                                            {
                                                "subject_name": "Operating Systems",
                                                "subject_code": "CS401",
                                                "subject_abbreviation": "OS",
                                                "faculty_name": "Prof. R. Kumar",
                                                "faculty_abbreviation": "RK",
                                                "batch": "",
                                                "room": "CV 301",
                                                "confidence": 0.9,
                                                "evidence": "CS401 — RK",
                                            }
                                        ],
                                        "page_details": [
                                            {
                                                "class_name": "Year 3",
                                                "stream": "AI&DS",
                                                "section": "A",
                                                "semester": "5",
                                                "academic_session": "2026-2027",
                                                "room": "CV 301",
                                                "department": "AI & DS",
                                                "class_teacher": "Prof. R. Kumar",
                                                "confidence": 0.88,
                                                "evidence": "Year 3 AI&DS",
                                            }
                                        ],
                                    }
                                )
                            }
                        }
                    ],
                    "usage": {"prompt_tokens": 120, "completion_tokens": 80},
                },
            )
        return httpx.Response(404, text="unexpected")

    transport = httpx.MockTransport(composite_handler)
    service = document_ai.get_ai_execution_service()
    orig_execute = service.execute
    monkeypatch.setattr(
        service,
        "execute",
        lambda req, **kw: orig_execute(req, **{**kw, "transport_factory": lambda _rec: transport}),
    )
    monkeypatch.setattr(
        document_ai,
        "_build_provider_for_record",
        lambda rec, **kw: document_ai.build_provider(rec, **{**kw, "transport": transport}),
    )

    page_img = np.full((160, 240, 3), 255, dtype=np.uint8)
    result = asyncio.run(
        document_ai.extract_page_entities(
            page_img,
            {"source": "pdf_text", "words": [], "layout": {"width": 240, "height": 160}},
            source_document_bytes=b"%PDF-1.4\n%fake\n",
        )
    )

    assert result["faculty"][0]["name"] == "Prof. R. Kumar"
    assert result["subjects"][0]["code"] == "CS401"
    assert result["relationships"][0]["faculty_abbreviation"] == "RK"
    assert result["page_details"][0]["room"] == "CV 301"
    assert any("Prof. R. Kumar" in prompt for prompt in groq_prompts)

    with database_module.database() as conn:
        logs = conn.execute(
            """SELECT request_id::text AS request_id, task_type, provider_type, requested_model, success
               FROM ai.usage_logs
               ORDER BY id ASC"""
        ).fetchall()
    assert len(logs) == 2
    assert logs[0]["request_id"] == logs[1]["request_id"]
    assert logs[0]["provider_type"] == "sarvam"
    assert logs[0]["success"] is True
    assert logs[1]["task_type"] == "text"
    assert logs[1]["provider_type"] == "groq"
    assert logs[1]["success"] is True

    # Verify CostGuard blocks Stage 1 when daily budget is exceeded
    with database_module.database() as conn:
        conn.execute(
            "UPDATE ai.settings SET daily_budget_usd = 0.01, config_version = config_version + 1 WHERE id = 1"
        )
    get_ai_registry().invalidate()

    with pytest.raises(ProviderError) as exc_info:
        asyncio.run(
            document_ai.extract_page_entities(
                page_img,
                {"source": "pdf_text", "words": [], "layout": {"width": 240, "height": 160}},
                source_document_bytes=b"%PDF-1.4\n%fake\n",
            )
        )
    assert exc_info.value.failure_kind == "budget_exceeded"


def test_documents_package_has_zero_direct_provider_imports():
    repo_root = Path(__file__).resolve().parents[2]
    forbidden_tokens = ("ollama_client", "ollama", "groq", "openrouter", "sarvam", "openai")
    for rel_path in ("app/documents/processing.py", "app/documents/document_api.py"):
        source = (repo_root / rel_path).read_text(encoding="utf-8")
        tree = ast.parse(source)
        imported_modules: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported_modules.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported_modules.append(node.module or "")
        for mod in imported_modules:
            lowered = mod.lower()
            assert not any(tok in lowered for tok in forbidden_tokens), (
                f"{rel_path} must not directly import provider module '{mod}'"
            )


def test_ai_backend_status_reports_ai_core_and_health_compatible_keys(monkeypatch):
    from app.ai.services import document_ai

    monkeypatch.setattr(config_module, "LOCAL_MODELS", True)
    monkeypatch.setattr(config_module, "CLOUD_MODELS", False)

    with database_module.database() as conn:
        _clear_ai_tables(conn)
        _insert_provider(
            conn,
            name="Ollama Local",
            provider_type="ollama",
            category="local",
            base_url="http://localhost:11434",
            selected_model="minicpm-v4.6:latest",
            is_default=True,
            priority=10,
        )
        conn.execute("UPDATE ai.settings SET config_version = config_version + 1 WHERE id = 1")
    get_ai_registry().invalidate()

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith("/api/tags"):
            return httpx.Response(200, json={"models": [{"name": "minicpm-v4.6:latest"}]})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(
        document_ai,
        "_build_provider_for_record",
        lambda rec, **kw: document_ai.build_provider(rec, **{**kw, "transport": transport}),
    )

    status = asyncio.run(document_ai.ai_backend_status())
    assert status["local_models_enabled"] is True
    assert status["cloud_models_enabled"] is False
    assert status["config_version"] >= 2
    assert len(status["providers"]) == 1
    assert status["ai_provider"] == "ollama"
    assert status["provider_reachable"] is True
    assert status["ollama_reachable"] is True
    assert status["groq_reachable"] is False
    assert status["openrouter_reachable"] is False
    assert status["configured_model"] == "minicpm-v4.6:latest"
    assert "minicpm-v4.6:latest" in status["installed_models"]


def test_extract_page_entities_non_sarvam_cloud_scales_jpeg(monkeypatch):
    from app.ai.services import document_ai

    monkeypatch.setattr(config_module, "AI_ENCRYPTION_KEY", "test-standard-doc-key")
    monkeypatch.setattr(config_module, "LOCAL_MODELS", False)
    monkeypatch.setattr(config_module, "CLOUD_MODELS", True)

    with database_module.database() as conn:
        _clear_ai_tables(conn)
        pid = _insert_provider(
            conn,
            name="Groq Doc",
            provider_type="groq",
            category="cloud",
            base_url="https://api.groq.com/openai/v1",
            api_key="gsk_doc_key",
            selected_model="qwen/qwen3.8-27b",
            settings_json={"is_free_tier": True, "max_retries": 0},
            zdr_attested=True,
            no_training_attested=True,
            is_default=True,
            priority=10,
        )
        _insert_model(
            conn,
            provider_id=pid,
            model_id="qwen/qwen3.8-27b",
            capabilities={"text": True, "vision": True, "json_output": True},
            pricing={"is_free": True},
            zdr_eligible=True,
        )
        conn.execute("UPDATE ai.settings SET config_version = config_version + 1 WHERE id = 1")
    get_ai_registry().invalidate()

    captured: list[Any] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured.append(body)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "faculty": [
                                        {
                                            "name": "Dr. Rao",
                                            "abbreviation": "DR",
                                            "confidence": 0.9,
                                            "evidence": "DR - Dr. Rao",
                                        }
                                    ],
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
    service = document_ai.get_ai_execution_service()
    orig_execute = service.execute
    seen_reqs: list[Any] = []

    def spying_execute(req, **kw):
        seen_reqs.append(req)
        return orig_execute(req, **{**kw, "transport_factory": lambda _rec: transport})

    monkeypatch.setattr(service, "execute", spying_execute)

    big_page = np.full((2560, 1920, 3), 255, dtype=np.uint8)
    result = asyncio.run(
        document_ai.extract_page_entities(
            big_page,
            {"source": "ocr", "words": [], "layout": {"width": 1920, "height": 2560}},
        )
    )
    assert result["faculty"][0]["name"] == "Dr. Rao"
    assert seen_reqs[0].task_type == "document"
    assert seen_reqs[0].images[0].startswith(b"\xff\xd8\xff")
    assert max(seen_reqs[0].image_arrays[0].shape[:2]) == 1280
    assert document_ai.active_extraction_model_label() == "qwen/qwen3.8-27b"


def test_composite_sarvam_stage2_output_guard_rejects_missing_faculty(monkeypatch):
    from app.ai.services import document_ai

    monkeypatch.setattr(config_module, "AI_ENCRYPTION_KEY", "test-sarvam-guard-key")
    monkeypatch.setattr(config_module, "LOCAL_MODELS", False)
    monkeypatch.setattr(config_module, "CLOUD_MODELS", True)

    with database_module.database() as conn:
        _clear_ai_tables(conn)
        sarvam_pid = _insert_provider(
            conn,
            name="Sarvam AI",
            provider_type="sarvam",
            category="cloud",
            base_url="https://api.sarvam.ai/v1",
            api_key="sarvam_test_key",
            selected_model="sarvam-document-intelligence",
            settings_json={"poll_interval_seconds": 0.0, "is_free_tier": True},
            zdr_attested=True,
            no_training_attested=True,
            is_default=True,
            priority=10,
        )
        _insert_model(
            conn,
            provider_id=sarvam_pid,
            model_id="sarvam-document-intelligence",
            capabilities={"text": False, "vision": True, "pdf": True, "ocr": True, "json_output": False},
            pricing={"is_free": True},
            zdr_eligible=True,
        )
        groq_pid = _insert_provider(
            conn,
            name="Groq Structurer",
            provider_type="groq",
            category="cloud",
            base_url="https://api.groq.com/openai/v1",
            api_key="gsk_structurer_key",
            selected_model="llama-3.3-70b-versatile",
            settings_json={"is_free_tier": True, "max_retries": 0},
            zdr_attested=True,
            no_training_attested=True,
            priority=20,
        )
        _insert_model(
            conn,
            provider_id=groq_pid,
            model_id="llama-3.3-70b-versatile",
            capabilities={"text": True, "vision": False, "json_output": True},
            pricing={"is_free": True},
            zdr_eligible=True,
        )
        conn.execute("UPDATE ai.settings SET config_version = config_version + 1 WHERE id = 1")
    get_ai_registry().invalidate()

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "api.sarvam.ai" in url:
            if request.method == "POST" and url.endswith("/document-intelligence/jobs"):
                return httpx.Response(200, json={"job_id": "job-99"})
            if request.method == "POST" and url.endswith("/document-intelligence/jobs/job-99/files"):
                return httpx.Response(200, json={"ok": True})
            return httpx.Response(200, json={"job_state": "completed", "markdown": "# Timetable"})
        # Stage 2 returns valid JSON but missing required `faculty` list -> OutputGuard should reject
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"subjects": []})}}]})

    transport = httpx.MockTransport(handler)
    service = document_ai.get_ai_execution_service()
    orig_execute = service.execute
    monkeypatch.setattr(
        service,
        "execute",
        lambda req, **kw: orig_execute(req, **{**kw, "transport_factory": lambda _rec: transport}),
    )
    monkeypatch.setattr(
        document_ai,
        "_build_provider_for_record",
        lambda rec, **kw: document_ai.build_provider(rec, **{**kw, "transport": transport}),
    )

    page_img = np.full((120, 180, 3), 255, dtype=np.uint8)
    with pytest.raises(ProviderError) as exc_info:
        asyncio.run(
            document_ai.extract_page_entities(
                page_img,
                {"source": "ocr", "words": [], "layout": {"width": 180, "height": 120}},
            )
        )
    assert exc_info.value.failure_kind == "invalid_response"

    with database_module.database() as conn:
        logs = conn.execute(
            """SELECT request_id::text AS request_id, task_type, provider_type, success, error_code
               FROM ai.usage_logs
               ORDER BY id ASC"""
        ).fetchall()
    assert len(logs) == 2
    assert logs[0]["request_id"] == logs[1]["request_id"]
    assert logs[0]["success"] is True
    assert logs[1]["task_type"] == "text"
    assert logs[1]["success"] is False
    assert logs[1]["error_code"] == "invalid_response"


def test_composite_sarvam_stage2_falls_back_across_providers_and_redacts_pii_from_pdf(monkeypatch):
    from app.ai.services import document_ai

    monkeypatch.setattr(config_module, "AI_ENCRYPTION_KEY", "test-sarvam-pii-fallback-key")
    monkeypatch.setattr(config_module, "LOCAL_MODELS", False)
    monkeypatch.setattr(config_module, "CLOUD_MODELS", True)

    with database_module.database() as conn:
        _clear_ai_tables(conn)
        sarvam_pid = _insert_provider(
            conn,
            name="Sarvam AI",
            provider_type="sarvam",
            category="cloud",
            base_url="https://api.sarvam.ai/v1",
            api_key="sarvam_test_key",
            selected_model="sarvam-document-intelligence",
            settings_json={"poll_interval_seconds": 0.0, "is_free_tier": True},
            zdr_attested=True,
            no_training_attested=True,
            is_default=True,
            priority=10,
        )
        _insert_model(
            conn,
            provider_id=sarvam_pid,
            model_id="sarvam-document-intelligence",
            capabilities={"text": False, "vision": True, "pdf": True, "ocr": True, "json_output": False},
            pricing={"is_free": True},
            zdr_eligible=True,
        )
        groq_pid = _insert_provider(
            conn,
            name="Groq Bad JSON",
            provider_type="groq",
            category="cloud",
            base_url="https://api.groq.com/openai/v1",
            api_key="gsk_primary_key",
            selected_model="llama-3.3-70b-versatile",
            settings_json={"is_free_tier": True, "max_retries": 0},
            zdr_attested=True,
            no_training_attested=True,
            priority=20,
        )
        _insert_model(
            conn,
            provider_id=groq_pid,
            model_id="llama-3.3-70b-versatile",
            capabilities={"text": True, "vision": False, "json_output": True},
            pricing={"is_free": True},
            zdr_eligible=True,
        )
        openrouter_pid = _insert_provider(
            conn,
            name="OpenRouter Fallback",
            provider_type="openrouter",
            category="cloud",
            base_url="https://openrouter.ai/api/v1",
            api_key="sk-or-fallback-key",
            selected_model="meta-llama/llama-3.3-70b-instruct:free",
            settings_json={"is_free_tier": True, "max_retries": 0},
            zdr_attested=True,
            no_training_attested=True,
            priority=30,
        )
        _insert_model(
            conn,
            provider_id=openrouter_pid,
            model_id="meta-llama/llama-3.3-70b-instruct:free",
            capabilities={"text": True, "vision": False, "json_output": True},
            pricing={"is_free": True},
            zdr_eligible=True,
        )
        conn.execute("UPDATE ai.settings SET config_version = config_version + 1 WHERE id = 1")
    get_ai_registry().invalidate()

    uploaded_files: list[tuple[str, bytes]] = []
    stage2_prompts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "api.sarvam.ai" in url:
            if request.method == "POST" and url.endswith("/document-intelligence/jobs"):
                return httpx.Response(200, json={"job_id": "job-pii"})
            if request.method == "POST" and url.endswith("/document-intelligence/jobs/job-pii/files"):
                raw_body = request.content
                uploaded_files.append((request.headers.get("content-type", ""), raw_body))
                return httpx.Response(200, json={"ok": True})
            return httpx.Response(200, json={"job_state": "completed", "markdown": "# Timetable"})
        if "api.groq.com" in url:
            # Primary Stage 2 provider returns invalid document schema -> OutputGuard triggers fallback!
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"subjects": []})}}]})
        if "openrouter.ai" in url:
            body = json.loads(request.content.decode("utf-8"))
            stage2_prompts.append(str(body["messages"][-1]["content"]))
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "faculty": [
                                            {
                                                "name": "Prof. Nair",
                                                "abbreviation": "PN",
                                                "confidence": 0.9,
                                                "evidence": "PN",
                                            }
                                        ],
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
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    service = document_ai.get_ai_execution_service()
    orig_execute = service.execute
    monkeypatch.setattr(
        service,
        "execute",
        lambda req, **kw: orig_execute(req, **{**kw, "transport_factory": lambda _rec: transport}),
    )
    monkeypatch.setattr(
        document_ai,
        "_build_provider_for_record",
        lambda rec, **kw: document_ai.build_provider(rec, **{**kw, "transport": transport}),
    )

    page_img = np.full((120, 200, 3), 255, dtype=np.uint8)
    ocr_with_pii = {
        "source": "pdf_text",
        "words": [{"text": "alice@example.com", "bbox": [10, 10, 100, 30]}],
        "layout": {"width": 200, "height": 120},
    }
    raw_pdf_secret = b"%PDF-1.4\nalice@example.com secret\n"
    result = asyncio.run(
        document_ai.extract_page_entities(
            page_img,
            ocr_with_pii,
            source_document_bytes=raw_pdf_secret,
        )
    )

    assert result["faculty"][0]["name"] == "Prof. Nair"
    # Raw PDF bytes must NEVER be sent to Sarvam when PII was redacted; masked PNG must be sent instead
    assert len(uploaded_files) == 1
    assert b"%PDF-1.4" not in uploaded_files[0][1]
    assert b"page.png" in uploaded_files[0][1]
    assert b"\x89PNG\r\n\x1a\n" in uploaded_files[0][1]
    assert stage2_prompts and "alice@example.com" not in stage2_prompts[0]
    assert "[REDACTED_EMAIL]" in stage2_prompts[0]

    with database_module.database() as conn:
        logs = conn.execute(
            """SELECT provider_type, success, fallback_used, pii_redacted_count
               FROM ai.usage_logs
               ORDER BY id ASC"""
        ).fetchall()
    assert len(logs) == 2
    assert logs[0]["provider_type"] == "sarvam"
    assert logs[0]["pii_redacted_count"] >= 1
    assert logs[1]["provider_type"] == "openrouter"
    assert logs[1]["success"] is True
    assert logs[1]["fallback_used"] is True


def test_local_ollama_path_extract_cell_texts_and_page_entities_no_cloud_escalation(monkeypatch):
    from app.ai.services import document_ai

    monkeypatch.setattr(config_module, "AI_ENCRYPTION_KEY", "test-local-ollama-key")
    monkeypatch.setattr(config_module, "LOCAL_MODELS", True)
    monkeypatch.setattr(config_module, "CLOUD_MODELS", True)

    with database_module.database() as conn:
        _clear_ai_tables(conn)
        ollama_pid = _insert_provider(
            conn,
            name="Ollama Local",
            provider_type="ollama",
            category="local",
            base_url="http://localhost:11434",
            selected_model="minicpm-v4.6:latest",
            settings_json={"concurrency": 1},
            zdr_attested=True,
            no_training_attested=True,
            is_default=True,
            priority=10,
        )
        _insert_model(
            conn,
            provider_id=ollama_pid,
            model_id="minicpm-v4.6:latest",
            capabilities={"text": True, "vision": True, "json_output": True},
            pricing={"is_free": True},
        )
        cloud_pid = _insert_provider(
            conn,
            name="Groq Secondary",
            provider_type="groq",
            category="cloud",
            base_url="https://api.groq.com/openai/v1",
            api_key="gsk_should_not_be_called",
            selected_model="qwen/qwen3.8-27b",
            settings_json={"is_free_tier": True},
            zdr_attested=True,
            no_training_attested=True,
            priority=50,
        )
        _insert_model(
            conn,
            provider_id=cloud_pid,
            model_id="qwen/qwen3.8-27b",
            capabilities={"text": True, "vision": True, "json_output": True},
            pricing={"is_free": True},
            zdr_eligible=True,
        )
        conn.execute("UPDATE ai.settings SET config_version = config_version + 1 WHERE id = 1")
    get_ai_registry().invalidate()

    urls_called: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        urls_called.append(url)
        assert "localhost:11434/api/chat" in url
        body = json.loads(request.content.decode("utf-8"))
        assert body["model"] == "minicpm-v4.6:latest"
        prompt = body["messages"][0]["content"]
        if "Analyze the complete original source timetable page" in prompt:
            content = json.dumps(
                {
                    "faculty": [
                        {
                            "name": "Dr. Meera",
                            "abbreviation": "DM",
                            "confidence": 0.94,
                            "evidence": "DM - Dr. Meera",
                        }
                    ],
                    "subjects": [],
                    "relationships": [],
                    "page_details": [],
                }
            )
        else:
            content = json.dumps({"cells": [{"id": 0, "text": "CS301"}]})
        return httpx.Response(
            200,
            json={
                "model": "minicpm-v4.6:latest",
                "message": {"content": content},
                "prompt_eval_count": 40,
                "eval_count": 12,
            },
        )

    transport = httpx.MockTransport(handler)
    service = document_ai.get_ai_execution_service()
    orig_execute = service.execute
    monkeypatch.setattr(
        service,
        "execute",
        lambda req, **kw: orig_execute(req, **{**kw, "transport_factory": lambda _rec: transport}),
    )

    cell_img = np.full((80, 120, 3), 255, dtype=np.uint8)
    cv2.putText(cell_img, "CS301", (12, 48), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 0), 2)
    cells = [GridCell(row=0, column=0, rowspan=1, colspan=1, x=0, y=0, width=120, height=80)]

    cell_payload = json.loads(asyncio.run(document_ai.extract_cell_texts(cell_img, cells)))
    assert cell_payload == {"texts": [{"id": 0, "text": "CS301"}], "visible_ids": [0]}

    page_payload = asyncio.run(
        document_ai.extract_page_entities(
            cell_img,
            {"source": "ocr", "words": [], "layout": {"width": 120, "height": 80}},
        )
    )
    assert page_payload["faculty"][0]["name"] == "Dr. Meera"
    assert len(urls_called) == 2
    assert all("api.groq.com" not in url for url in urls_called)

    with database_module.database() as conn:
        logs = conn.execute(
            """SELECT task_type, provider_type, is_free, fallback_used, success
               FROM ai.usage_logs
               ORDER BY id ASC"""
        ).fetchall()
    assert len(logs) == 2
    assert logs[0]["task_type"] == "table_extraction"
    assert logs[1]["task_type"] == "document"
    assert all(row["provider_type"] == "ollama" and row["is_free"] and row["success"] and not row["fallback_used"] for row in logs)


def test_legacy_ollama_client_shims_delegate_to_document_ai(monkeypatch):
    import app.vision.ollama_client as ollama_client
    from app.ai.services import document_ai

    cell_calls: list[tuple[Any, ...]] = []
    page_calls: list[tuple[Any, ...]] = []

    async def fake_cell_texts(image, cells, prefilled_texts=None, **_kwargs):
        cell_calls.append((image, cells, prefilled_texts))
        return json.dumps({"texts": [{"id": 0, "text": "Delegated"}], "visible_ids": [0]})

    async def fake_page_entities(image, ocr_layout, **_kwargs):
        page_calls.append((image, ocr_layout))
        return {"faculty": [{"name": "Delegated Faculty"}], "subjects": [], "relationships": [], "page_details": []}

    monkeypatch.setattr(document_ai, "extract_cell_texts", fake_cell_texts)
    monkeypatch.setattr(document_ai, "extract_page_entities", fake_page_entities)

    img = np.full((60, 100, 3), 255, dtype=np.uint8)
    cells = [GridCell(row=0, column=0, rowspan=1, colspan=1, x=0, y=0, width=100, height=60)]
    cell_res = json.loads(asyncio.run(ollama_client.extract_cell_texts(img, cells, {0: "Pre"})))
    assert cell_res["texts"][0]["text"] == "Delegated"
    assert len(cell_calls) == 1

    page_res = asyncio.run(ollama_client.extract_page_entities(img, {"source": "ocr"}))
    assert page_res["faculty"][0]["name"] == "Delegated Faculty"
    assert len(page_calls) == 1

    async def failing_page_entities(*_args, **_kwargs):
        raise ProviderError("boom", failure_kind="unavailable")

    monkeypatch.setattr(document_ai, "extract_page_entities", failing_page_entities)
    with pytest.raises(ollama_client.OllamaError, match="boom"):
        asyncio.run(ollama_client.extract_page_entities(img, {"source": "ocr"}))


def test_health_endpoints_and_mcp_tool_delegate_to_ai_backend_status(monkeypatch):
    from app.api.main import health as api_health
    from app.mcp.mcp_api_main import health as mcp_health
    from app.mcp.mcp_server import check_backend_status
    from app.ai.services import document_ai

    sample = {
        "local_models_enabled": True,
        "cloud_models_enabled": False,
        "config_version": 5,
        "default_routing_mode": "auto",
        "providers": [],
        "ai_provider": "ollama",
        "provider_reachable": True,
        "ollama_reachable": True,
        "groq_reachable": False,
        "openrouter_reachable": False,
        "base_url": "http://localhost:11434",
        "configured_model": "minicpm-v4.6:latest",
        "installed_models": ["minicpm-v4.6:latest"],
    }

    async def fake_status():
        return dict(sample)

    monkeypatch.setattr(document_ai, "ai_backend_status", fake_status)
    monkeypatch.setattr("app.api.main.ai_backend_status", fake_status)
    monkeypatch.setattr("app.mcp.mcp_api_main.ai_backend_status", fake_status)

    assert asyncio.run(api_health()) == sample
    assert asyncio.run(mcp_health()) == {"mcp_server": "ready", **sample}
    assert asyncio.run(check_backend_status()) == sample


def test_sarvam_stage1_fallback_retries_and_privacy_rejection(monkeypatch):
    from app.ai.services import document_ai

    monkeypatch.setattr(config_module, "AI_ENCRYPTION_KEY", "test-sarvam-fallback-key")
    monkeypatch.setattr(config_module, "LOCAL_MODELS", True)
    monkeypatch.setattr(config_module, "CLOUD_MODELS", True)

    with database_module.database() as conn:
        _clear_ai_tables(conn)
        sarvam_pid = _insert_provider(
            conn,
            name="Sarvam AI",
            provider_type="sarvam",
            category="cloud",
            base_url="https://api.sarvam.ai/v1",
            api_key="sarvam_fb_key",
            selected_model="sarvam-document-intelligence",
            settings_json={"poll_interval_seconds": 0.0, "is_free_tier": True, "max_retries": 1},
            zdr_attested=True,
            no_training_attested=True,
            priority=10,
        )
        sarvam_mid = _insert_model(
            conn,
            provider_id=sarvam_pid,
            model_id="sarvam-document-intelligence",
            capabilities={"text": False, "vision": True, "pdf": True, "ocr": True, "json_output": False},
            pricing={"is_free": True},
            zdr_eligible=True,
        )
        ollama_pid = _insert_provider(
            conn,
            name="Ollama Vision Fallback",
            provider_type="ollama",
            category="local",
            base_url="http://localhost:11434",
            selected_model="minicpm-v4.6:latest",
            settings_json={"max_retries": 0},
            priority=20,
        )
        _insert_model(
            conn,
            provider_id=ollama_pid,
            model_id="minicpm-v4.6:latest",
            capabilities={"text": True, "vision": True, "json_output": True},
        )
        conn.execute(
            """UPDATE ai.routing_profiles
               SET preferred_provider_id = %s::uuid,
                   preferred_model_id = %s::uuid,
                   allow_paid_fallback = TRUE,
                   max_retries = 1
               WHERE task_type = 'document'""",
            (sarvam_pid, sarvam_mid),
        )
        conn.execute("UPDATE ai.settings SET default_routing_mode = 'cloud_only', config_version = config_version + 1 WHERE id = 1")
    get_ai_registry().invalidate()

    sarvam_job_attempts = 0
    sarvam_status = 503

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal sarvam_job_attempts
        url = str(request.url)
        if "api.sarvam.ai" in url:
            sarvam_job_attempts += 1
            return httpx.Response(sarvam_status, json={"error": {"message": "Sarvam error"}})
        return httpx.Response(
            200,
            json={
                "model": "minicpm-v4.6:latest",
                "message": {
                    "content": json.dumps(
                        {
                            "faculty": [{"name": "Dr. Fallback", "abbreviation": "DF", "confidence": 0.9, "evidence": "DF"}],
                            "subjects": [],
                            "relationships": [],
                            "page_details": [],
                        }
                    )
                },
            },
        )

    transport = httpx.MockTransport(handler)
    service = document_ai.get_ai_execution_service()
    orig_execute = service.execute
    monkeypatch.setattr(
        service,
        "execute",
        lambda req, **kw: orig_execute(req, **{**kw, "transport_factory": lambda _rec: transport}),
    )
    monkeypatch.setattr(
        document_ai,
        "_build_provider_for_record",
        lambda rec, **kw: document_ai.build_provider(rec, **{**kw, "transport": transport}),
    )
    monkeypatch.setattr(document_ai.time, "sleep", lambda _s: None)

    page_img = np.full((120, 180, 3), 255, dtype=np.uint8)
    # 1. Unboxed OCR PII must fail with privacy_rejected and NEVER fall back or call Sarvam
    with pytest.raises(ProviderError) as priv_err:
        asyncio.run(
            document_ai.extract_page_entities(
                page_img,
                {"source": "ocr", "text": "Student email: leak@example.edu", "words": []},
                source_document_bytes=b"%PDF-1.4\n",
            )
        )
    assert priv_err.value.failure_kind == "privacy_rejected"
    assert sarvam_job_attempts == 0

    # 2. Non-policy Stage 1 error (503 unavailable) retries Sarvam per max_retries=1 (2 calls) then falls back to Ollama
    with database_module.database() as conn:
        conn.execute("UPDATE ai.settings SET default_routing_mode = 'cloud_first', config_version = config_version + 1 WHERE id = 1")
    get_ai_registry().invalidate()

    res = asyncio.run(
        document_ai.extract_page_entities(
            page_img,
            {"source": "ocr", "words": [], "layout": {"width": 180, "height": 120}},
        )
    )
    assert res["faculty"][0]["name"] == "Dr. Fallback"
    assert sarvam_job_attempts == 2

    with database_module.database() as conn:
        logs = conn.execute(
            """SELECT request_id::text AS request_id, provider_type, success, fallback_used
               FROM ai.usage_logs
               ORDER BY id DESC
               LIMIT 2"""
        ).fetchall()
    assert len(logs) == 2
    assert logs[0]["request_id"] == logs[1]["request_id"]
    assert logs[0]["provider_type"] == "ollama" and logs[0]["success"] is True and logs[0]["fallback_used"] is True
    assert logs[1]["provider_type"] == "sarvam" and logs[1]["success"] is False

    # 3. Paid Sarvam budget_exceeded falls back to free Ollama when free candidates follow (respecting budget_halt)
    sarvam_job_attempts = 0
    with database_module.database() as conn:
        conn.execute(
            "UPDATE ai.providers SET settings_json = %s::jsonb WHERE id = %s::uuid",
            (json.dumps({"poll_interval_seconds": 0.0, "is_free_tier": False, "max_retries": 0}), sarvam_pid),
        )
        conn.execute(
            "UPDATE ai.models SET pricing_json = %s::jsonb WHERE id = %s::uuid",
            (json.dumps({"is_free": False, "estimated_request_cost_usd": 0.05}), sarvam_mid),
        )
        conn.execute("UPDATE ai.settings SET daily_budget_usd = 0.0, config_version = config_version + 1 WHERE id = 1")
    get_ai_registry().invalidate()
    router = document_ai.get_ai_router()
    orig_plan = router.plan_candidates
    monkeypatch.setattr(
        router,
        "plan_candidates",
        lambda req, **kw: sorted(orig_plan(req, **kw), key=lambda c: 0 if c.provider.id == sarvam_pid else 1),
    )
    res_budget = asyncio.run(
        document_ai.extract_page_entities(
            page_img,
            {"source": "ocr", "words": [], "layout": {"width": 180, "height": 120}},
        )
    )
    assert res_budget["faculty"][0]["name"] == "Dr. Fallback"
    assert sarvam_job_attempts == 0


def test_extract_table_from_crop_passes_crop_scoped_ocr_layout_for_privacy(monkeypatch):
    from app.documents import processing
    from app.vision.grid import GridCell, TableGrid

    crop_img = np.full((100, 200, 3), 255, dtype=np.uint8)
    fake_grid = TableGrid(
        image=crop_img,
        row_count=1,
        column_count=1,
        row_heights=[100],
        column_widths=[200],
        cells=[GridCell(row=0, column=0, rowspan=1, colspan=1, x=0, y=0, width=200, height=100)],
    )
    monkeypatch.setattr(processing, "analyze_table_grid", lambda _img: fake_grid)

    captured_ocr_layouts: list[dict[str, Any] | None] = []

    async def fake_extract_cell_texts(_img, _cells, prefilled_texts=None, **kwargs):
        captured_ocr_layouts.append(kwargs.get("ocr_layout"))
        return json.dumps({"texts": [{"id": 0, "text": "CS101"}], "visible_ids": [0]})

    monkeypatch.setattr(processing, "extract_cell_texts", fake_extract_cell_texts)

    full_page_ocr = {
        "source": "tesseract",
        "text": "Header alice@example.edu Body CS101",
        "words": [
            {"text": "alice@example.edu", "bbox": [10, 10, 120, 30]},
            {"text": "CS101", "bbox": [120, 220, 180, 250]},
        ],
        "layout": {"width": 500, "height": 500},
    }
    # Crop box [100, 200, 300, 300] excludes alice@example.edu and translates CS101 to [20, 20, 80, 50]
    table, _warnings, _conf = asyncio.run(
        processing.extract_table_from_crop(
            crop_img,
            ocr_layout=full_page_ocr,
            crop_box={"x": 100, "y": 200, "width": 200, "height": 100},
        )
    )
    assert table["cells"][0]["text"] == "CS101"
    assert len(captured_ocr_layouts) == 1
    scoped = captured_ocr_layouts[0]
    assert scoped is not None
    assert scoped["text"] == "CS101"
    assert scoped["words"] == [{"text": "CS101", "bbox": [20.0, 20.0, 80.0, 50.0]}]
    assert scoped["layout"] == {"width": 200, "height": 100}

    # Crop box covering PII includes only that PII for PrivacyGuard awareness
    asyncio.run(
        processing.extract_table_from_crop(
            crop_img,
            ocr_layout=full_page_ocr,
            crop_box={"x": 0, "y": 0, "width": 200, "height": 100},
        )
    )
    scoped_pii = captured_ocr_layouts[1]
    assert scoped_pii is not None
    assert scoped_pii["text"] == "alice@example.edu"
    assert scoped_pii["words"] == [{"text": "alice@example.edu", "bbox": [10.0, 10.0, 120.0, 30.0]}]

