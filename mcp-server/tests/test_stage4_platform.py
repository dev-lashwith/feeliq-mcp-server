import base64
import json
from io import BytesIO

from openpyxl import load_workbook
import pytest

import app.admin_security as admin_security
import app.database as database_module
from app.mcp_api_main import mcp_documentation, openapi_document, require_mcp_api_key
from app.mcp_server import (
    approve_timetable,
    audit_campus_schedules,
    check_backend_status,
    delete_document,
    export_campus_schedule_report,
    find_proxy_teacher,
    mcp,
    reindex_schedules,
    resource_schedule_clashes,
    resource_schedule_workload,
    resource_timetable_list,
)


async def _inline_to_thread(fn, *args, **kwargs):
    return fn(*args, **kwargs)


def _run_coro(coro):
    try:
        coro.send(None)
    except StopIteration as exc:
        return exc.value
    raise AssertionError("Coroutine yielded unexpectedly")


def test_api_key_scopes_enforce_read_extract_and_approve():
    assert admin_security.scope_allows("approve", "read")
    assert admin_security.scope_allows("approve", "extract")
    assert admin_security.scope_allows("extract", "read")
    assert not admin_security.scope_allows("read", "extract")
    assert not admin_security.scope_allows("extract", "approve")

    tok = admin_security.current_mcp_key_scope.set("read")
    try:
        with pytest.raises(PermissionError, match="requires 'extract'"):
            _run_coro(reindex_schedules())
        with pytest.raises(PermissionError, match="requires 'approve'"):
            _run_coro(delete_document("doc-1"))
    finally:
        admin_security.current_mcp_key_scope.reset(tok)

    tok = admin_security.current_mcp_key_scope.set("extract")
    try:
        with pytest.raises(PermissionError, match="requires 'approve'"):
            _run_coro(approve_timetable("tt-1"))
    finally:
        admin_security.current_mcp_key_scope.reset(tok)


def test_rate_limiter_blocks_over_quota_with_429(monkeypatch, tmp_path):
    storage = tmp_path / "store"
    monkeypatch.setattr(database_module, "DATABASE_PATH", storage / "timetable_analyzer.sqlite3")
    monkeypatch.setattr(database_module, "STORAGE_ROOT", storage)
    monkeypatch.setattr(database_module, "_initialized", False)
    database_module.initialize_database()
    monkeypatch.setattr("asyncio.to_thread", _inline_to_thread)
    monkeypatch.setattr(
        "app.mcp_api_main.authenticate_mcp_key",
        lambda _k: {"key_id": "rl-key", "user_id": "u1", "scope": "read", "rate_limit_per_min": 2},
    )

    class _DummyURL:
        path = "/mcp/auth-check"

    class _DummyRequest:
        url = _DummyURL()
        method = "GET"
        headers = {"authorization": "Bearer timetable_live_dummy"}

    async def _ok(_req):
        from fastapi.responses import JSONResponse
        return JSONResponse({"ok": True})

    r1 = _run_coro(require_mcp_api_key(_DummyRequest(), _ok))
    r2 = _run_coro(require_mcp_api_key(_DummyRequest(), _ok))
    r3 = _run_coro(require_mcp_api_key(_DummyRequest(), _ok))
    assert r1.status_code == 200
    assert r1.headers["X-RateLimit-Limit"] == "2"
    assert r1.headers["X-RateLimit-Remaining"] == "1"
    assert r2.status_code == 200
    assert r2.headers["X-RateLimit-Remaining"] == "0"
    assert r3.status_code == 429
    assert r3.headers["X-RateLimit-Remaining"] == "0"
    assert int(r3.headers["Retry-After"]) >= 1


def test_consolidated_report_export_resources_prompts_and_openapi(monkeypatch, tmp_path):
    storage = tmp_path / "store"
    monkeypatch.setattr(database_module, "DATABASE_PATH", storage / "timetable_analyzer.sqlite3")
    monkeypatch.setattr(database_module, "STORAGE_ROOT", storage)
    monkeypatch.setattr(database_module, "_initialized", False)
    database_module.initialize_database()

    report = _run_coro(export_campus_schedule_report())
    assert report["filename"] == "campus_schedule_report.xlsx"
    wb = load_workbook(BytesIO(base64.b64decode(report["file_base64"])))
    assert wb.sheetnames == ["Timetables Overview", "Master Schedule", "Faculty Workload", "Clash Audit"]

    assert json.loads(_run_coro(resource_timetable_list())) == {"timetables": []}
    assert json.loads(resource_schedule_clashes())["faculty_clash_count"] == 0
    assert json.loads(resource_schedule_workload())["faculty_count"] == 0
    assert "detect_schedule_clashes" in audit_campus_schedules()
    assert "find_free_faculty" in find_proxy_teacher("Monday", "09:00", "10:00")

    class _DocReq:
        base_url = "http://localhost:8000/"

    schema = json.loads(_run_coro(openapi_document(_DocReq())).body.decode("utf-8"))
    assert "/mcp/tools/export_campus_schedule_report" in schema["paths"]
    assert "/mcp/tools/find_free_faculty" in schema["paths"]
    assert "/mcp/tools/detect_schedule_clashes" in schema["paths"]
    upload_props = schema["paths"]["/mcp/tools/upload_pdf"]["post"]["requestBody"]["content"]["application/json"]["schema"]["properties"]
    assert "ctx" not in upload_props
    assert schema["x-mcp"]["toolCount"] == 26

    docs_resp = _run_coro(mcp_documentation())
    docs_html = docs_resp.body.decode("utf-8")
    assert docs_resp.status_code == 200
    for marker in (
        "swagger-ui",
        "/openapi.json",
        "Timetable Analyzer MCP API - OpenAPI",
        "/assets/feeliq-logo.png",
        "26 MCP Tools",
        "4 MCP Resources",
        "audit_campus_schedules",
    ):
        assert marker in docs_html


def test_rest_tool_call_handles_missing_mcp_request_context(monkeypatch):
    from mcp.server.fastmcp import Context
    from app.mcp_server import _report_progress, mcp

    ctx = Context(fastmcp=mcp)
    assert _run_coro(_report_progress(ctx, 0.1, 1.0, "progress")) is None
