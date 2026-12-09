from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from mcp.server.fastmcp.exceptions import ToolError

from .admin_security import authenticate_mcp_key, check_mcp_rate_limit, current_mcp_key_id, current_mcp_key_scope
from .config import CORS_ALLOWED_ORIGINS
from .database import initialize_database
from .document_api import get_page_crop as backend_get_page_crop
from .document_api import get_page_image as backend_get_page_image
from .mcp_openapi import build_openapi_schema, tool_result_payload
from .mcp_server import mcp, mcp_http_app
from .ollama_client import ollama_status


@asynccontextmanager
async def lifespan(_app: FastAPI):
    initialize_database()
    async with mcp.session_manager.run():
        yield


app = FastAPI(
    title="Timetable Analyzer MCP API",
    version="1.0.0",
    description="Authenticated MCP Streamable HTTP API for timetable upload, analysis, review, and export.",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in CORS_ALLOWED_ORIGINS.split(",") if origin.strip()],
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["*"],
    expose_headers=["Mcp-Session-Id", "MCP-Protocol-Version"],
)


@app.middleware("http")
async def require_mcp_api_key(request, call_next):
    path = request.url.path.rstrip("/") or "/"
    protected = (
        path == "/mcp"
        or path == "/mcp/auth-check"
        or path.startswith("/mcp/tools/")
        or path.startswith("/api/pages/")
    )
    if protected and request.method != "OPTIONS":
        scheme, _, credential = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not credential.strip():
            return JSONResponse(
                {"detail": "A valid MCP API key is required in the Authorization: Bearer header."},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
        authenticated = await asyncio.to_thread(authenticate_mcp_key, credential.strip())
        if not authenticated:
            return JSONResponse(
                {"detail": "MCP API key is invalid, expired, revoked, or assigned to a suspended user."},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
        allowed, retry_after = check_mcp_rate_limit(
            str(authenticated["key_id"]),
            authenticated.get("rate_limit_per_min"),
        )
        if not allowed:
            return JSONResponse(
                {"detail": "Rate limit exceeded for this MCP API key. Slow down and retry."},
                status_code=429,
                headers={"Retry-After": str(retry_after)},
            )
        context_token = current_mcp_key_id.set(authenticated["key_id"])
        scope_token = current_mcp_key_scope.set(authenticated.get("scope", "approve"))
        try:
            return await call_next(request)
        finally:
            current_mcp_key_scope.reset(scope_token)
            current_mcp_key_id.reset(context_token)
    return await call_next(request)


@app.get("/health", summary="Check MCP API readiness")
async def health() -> dict:
    return {"mcp_server": "ready", **(await ollama_status())}


@app.get("/mcp/auth-check", summary="Check an MCP API key")
async def auth_check() -> dict:
    return {"authenticated": current_mcp_key_id.get() is not None}


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
async def mcp_landing_page() -> HTMLResponse:
    page = Path(__file__).with_name("index.html").read_text(encoding="utf-8")
    return HTMLResponse(page)


@app.get("/favicon.ico", include_in_schema=False)
async def favicon() -> FileResponse:
    return FileResponse(Path(__file__).with_name("assets") / "feeliq-emblem.png", media_type="image/png")


@app.get("/mcp/docs", response_class=HTMLResponse, summary="MCP server documentation")
async def mcp_documentation() -> HTMLResponse:
    page = Path(__file__).with_name("mcp_docs.html").read_text(encoding="utf-8")
    return HTMLResponse(page)


@app.get("/openapi.json", summary="OpenAPI description of the MCP tools", include_in_schema=False)
async def openapi_document(request: Request) -> JSONResponse:
    document = await build_openapi_schema(mcp, str(request.base_url).rstrip("/"))
    return JSONResponse(document)


@app.post("/mcp/tools/{tool_name}", tags=["MCP tools"], summary="Invoke an MCP tool")
async def invoke_mcp_tool(
    tool_name: str,
    arguments: dict[str, Any] | None = Body(default=None),
) -> Any:
    """Execute a registered MCP tool with the supplied JSON arguments."""
    tool_names = {tool.name for tool in await mcp.list_tools()}
    if tool_name not in tool_names:
        raise HTTPException(status_code=404, detail=f"Unknown MCP tool: {tool_name}")
    try:
        result = await mcp.call_tool(tool_name, arguments or {})
    except ToolError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return tool_result_payload(result)


@app.get("/api/pages/{page_id}/image", include_in_schema=False)
async def page_image_endpoint(page_id: str) -> FileResponse:
    return await backend_get_page_image(page_id)


@app.get("/api/pages/{page_id}/crop", include_in_schema=False)
async def page_crop_endpoint(page_id: str) -> FileResponse:
    return await backend_get_page_crop(page_id)


app.mount("/assets", StaticFiles(directory=Path(__file__).with_name("assets")), name="assets")

# FastMCP owns the /mcp route within this mounted application.
app.mount("/", mcp_http_app)
