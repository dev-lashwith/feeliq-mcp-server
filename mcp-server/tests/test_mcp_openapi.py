import json
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from mcp.types import TextContent
import pytest

from app.mcp_api_main import app


@pytest.fixture(scope="module")
def client():
    # Used without a context manager so the MCP session manager lifespan starts once
    # in the real server, not once per test. These tests do not open an MCP session.
    return TestClient(app, base_url="http://localhost:8000")


def authorize(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.mcp_api_main.authenticate_mcp_key",
        lambda _key: {"key_id": "test-key", "user_id": 1},
    )


def test_openapi_document_lists_every_tool(client):
    response = client.get("/openapi.json")
    assert response.status_code == 200
    document = response.json()

    assert document["openapi"] == "3.1.0"
    assert document["components"]["securitySchemes"]["bearerAuth"]["scheme"] == "bearer"
    assert "/health" in document["paths"]
    assert "/mcp/auth-check" in document["paths"]
    assert "/mcp/tools/upload_pdf" in document["paths"]
    assert "/mcp/tools/export_timetable" in document["paths"]
    tool_paths = [path for path in document["paths"] if path.startswith("/mcp/tools/")]
    assert document["x-mcp"]["toolCount"] == len(tool_paths)

    upload_schema = document["paths"]["/mcp/tools/upload_pdf"]["post"]["requestBody"][
        "content"
    ]["application/json"]["schema"]
    assert upload_schema["required"] == ["pdf_base64"]

    assert client.get("/docs").status_code == 404
    landing = client.get("/")
    assert landing.status_code == 200
    assert "FeelIQ Technologies" in landing.text
    assert "/assets/feeliq-logo.png" in landing.text
    assert 'href="/mcp/docs"' in landing.text
    assert "MCP-API Docs" in landing.text
    assert "openAnalyzerModal" not in landing.text
    assert client.get("/assets/feeliq-logo.png").status_code == 200
    assert client.get("/assets/feeliq-emblem.png").status_code == 200
    docs = client.get("/mcp/docs")
    assert docs.status_code == 200
    assert "swagger-ui" in docs.text
    assert "/openapi.json" in docs.text
    assert "Timetable Analyzer MCP API - OpenAPI" in docs.text


def test_auth_check_requires_api_key(client):
    response = client.get("/mcp/auth-check")
    assert response.status_code == 401


def test_auth_check_accepts_valid_key(client, monkeypatch):
    authorize(monkeypatch)
    response = client.get(
        "/mcp/auth-check",
        headers={"Authorization": "Bearer timetable_live_test"},
    )
    assert response.status_code == 200
    assert response.json() == {"authenticated": True}


def test_tool_wrapper_requires_api_key(client):
    response = client.post("/mcp/tools/list_documents", json={})
    assert response.status_code == 401


def test_unknown_tool_returns_404(client, monkeypatch):
    authorize(monkeypatch)
    response = client.post(
        "/mcp/tools/not_a_tool",
        json={},
        headers={"Authorization": "Bearer timetable_live_test"},
    )
    assert response.status_code == 404


def test_tool_wrapper_returns_tool_json(client, monkeypatch):
    authorize(monkeypatch)
    with patch("app.mcp_api_main.mcp.call_tool", new_callable=AsyncMock) as call_tool:
        call_tool.return_value = [TextContent(type="text", text=json.dumps({"documents": []}))]
        response = client.post(
            "/mcp/tools/list_documents",
            json={},
            headers={"Authorization": "Bearer timetable_live_test"},
        )

    assert response.status_code == 200
    assert response.json() == {"documents": []}
    call_tool.assert_awaited_once_with("list_documents", {})
