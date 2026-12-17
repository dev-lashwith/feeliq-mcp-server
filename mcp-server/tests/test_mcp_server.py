import base64
import json
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
import pymupdf
import pytest

import app.documents.document_api as document_api
from app.api.main import app


@pytest.fixture
def isolated_store(monkeypatch, tmp_path):
    storage = tmp_path / "store"
    monkeypatch.setattr(document_api, "STORAGE_ROOT", storage)
    monkeypatch.setattr(
        "app.api.main.authenticate_mcp_key",
        lambda _key: {"key_id": None, "user_id": None, "scope": "approve", "rate_limit_per_min": 100},
    )


def make_pdf() -> bytes:
    document = pymupdf.open()
    page = document.new_page(width=612, height=792)
    x0, y0, x1, y1 = 60, 90, 552, 690
    for x in [x0, 158, 256, 354, 452, x1]:
        page.draw_line((x, y0), (x, y1), color=(0, 0, 0), width=2)
    for y in [y0, 190, 290, 390, 490, 590, y1]:
        page.draw_line((x0, y), (x1, y), color=(0, 0, 0), width=2)
    content = document.tobytes()
    document.close()
    return content


def read_event_stream(response) -> dict:
    messages = [line[6:] for line in response.text.splitlines() if line.startswith("data: ")]
    assert messages, response.text
    return json.loads(messages[-1])


def post_rpc(client, payload: dict, session_id: str | None = None):
    headers = {
        "Accept": "application/json, text/event-stream",
        "Authorization": "Bearer test-key",
    }
    if session_id:
        headers["Mcp-Session-Id"] = session_id
    return client.post("/mcp", json=payload, headers=headers)


def test_streamable_http_exposes_tools_and_reuses_saved_document_pipeline(isolated_store):
    with TestClient(app, base_url="http://localhost:8000") as client:
        initialized = post_rpc(client, {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "pytest", "version": "1.0"},
            },
        })
        assert initialized.status_code == 200, initialized.text
        session_id = initialized.headers["Mcp-Session-Id"]
        assert read_event_stream(initialized)["result"]["serverInfo"]["name"] == "Timetable Analyzer"

        acknowledged = post_rpc(client, {
            "jsonrpc": "2.0", "method": "notifications/initialized",
        }, session_id)
        assert acknowledged.status_code == 202

        listed = post_rpc(client, {
            "jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {},
        }, session_id)
        tool_names = {tool["name"] for tool in read_event_stream(listed)["result"]["tools"]}
        assert {"upload_pdf", "extract_timetable", "analyze_faculty_table", "approve_timetable"} <= tool_names

        pdf_data = base64.b64encode(make_pdf()).decode("ascii")
        with patch("app.documents.document_api.extract_table_from_crop", new_callable=AsyncMock) as extraction:
            extraction.return_value = ({
                "row_count": 1,
                "column_count": 1,
                "column_widths": [120],
                "row_heights": [40],
                "cells": [{"row": 0, "column": 0, "rowspan": 1, "colspan": 1, "text": "Mon"}],
            }, [], 0.88)

            uploaded = post_rpc(client, {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "upload_pdf", "arguments": {
                    "pdf_base64": pdf_data, "filename": "from-mcp.pdf", "class_name": "Year 2",
                }},
            }, session_id)
            upload_result = read_event_stream(uploaded)["result"]
            upload_body = json.loads(upload_result["content"][0]["text"])
            timetable_id = upload_body["pages"][0]["timetable_id"]
            assert upload_body["filename"] == "from-mcp.pdf"
            assert upload_body["pages"][0]["crop_status"] in {"detected", "review_required"}

            extracted = post_rpc(client, {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "extract_timetable", "arguments": {"timetable_id": timetable_id}},
            }, session_id)
            extraction_result = read_event_stream(extracted)["result"]
            extraction_body = json.loads(extraction_result["content"][0]["text"])
            assert extraction_body["table"]["cells"][0]["text"] == "Mon"
            assert extraction_body["verification_status"] == "unverified"
            extraction.assert_awaited_once()

        saved = post_rpc(client, {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "get_timetable", "arguments": {"timetable_id": timetable_id}},
        }, session_id)
        snapshot = json.loads(read_event_stream(saved)["result"]["content"][0]["text"])
        assert snapshot["original_extraction"]["cells"][0]["text"] == "Mon"


def test_mcp_accepts_docker_proxy_host_and_workbench_origin():
    import asyncio
    from starlette.requests import Request
    from mcp.server.transport_security import TransportSecurityMiddleware
    from app.mcp.mcp_server import _build_mcp_transport_security

    security = TransportSecurityMiddleware(_build_mcp_transport_security())
    assert "mcp-api:*" in security.settings.allowed_hosts
    assert "http://127.0.0.1:*" in security.settings.allowed_origins

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/mcp",
        "headers": [
            (b"host", b"mcp-api:8000"),
            (b"origin", b"http://127.0.0.1:3030"),
            (b"content-type", b"application/json"),
        ],
    }
    req = Request(scope)
    assert asyncio.run(security.validate_request(req, is_post=True)) is None

    bad_req = Request({
        "type": "http",
        "method": "POST",
        "path": "/mcp",
        "headers": [
            (b"host", b"evil.attacker:8000"),
            (b"content-type", b"application/json"),
        ],
    })
    blocked = asyncio.run(security.validate_request(bad_req, is_post=True))
    assert blocked is not None and blocked.status_code == 421
