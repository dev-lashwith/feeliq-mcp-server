from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from mcp.server.fastmcp.exceptions import ToolError

from .admin_security import (
    authenticate_mcp_key,
    check_mcp_rate_limit,
    current_mcp_auth_info,
    current_mcp_key_id,
    current_mcp_key_scope,
    enforce_mcp_bearer_auth,
    get_platform_settings,
)
from .config import CORS_ALLOWED_ORIGINS
from .database import initialize_database
from .document_api import get_page_crop as backend_get_page_crop
from .document_api import get_page_image as backend_get_page_image
from .mcp_openapi import build_openapi_schema, tool_result_payload
from .mcp_server import mcp, mcp_http_app
from .ollama_client import ollama_status
from .studio_api import router as studio_router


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
        or path == "/mcp/whoami"
        or path.startswith("/mcp/tools/")
        or path.startswith("/api/pages/")
    )
    if protected and get_platform_settings().get("maintenance_mode"):
        return JSONResponse(
            {"detail": "The MCP API is temporarily in maintenance mode. Please try again later."},
            status_code=503,
        )
    return await enforce_mcp_bearer_auth(
        request,
        call_next,
        protected=protected,
        auth_fn=authenticate_mcp_key,
        rate_limit_fn=check_mcp_rate_limit,
    )


@app.get("/health", summary="Check MCP API readiness")
async def health() -> dict:
    return {"mcp_server": "ready", **(await ollama_status())}


@app.get("/mcp/auth-check", summary="Check an MCP API key")
async def auth_check() -> dict:
    return {"authenticated": current_mcp_key_id.get() is not None}


@app.get("/mcp/whoami", summary="Inspect the authenticated MCP API key")
async def whoami() -> dict:
    info = current_mcp_auth_info.get() or {}
    return {
        "authenticated": current_mcp_key_id.get() is not None,
        "key_id": current_mcp_key_id.get(),
        "key_name": info.get("key_name"),
        "key_prefix": info.get("key_prefix"),
        "scope": info.get("scope", current_mcp_key_scope.get()),
        "user_id": info.get("user_id"),
        "user_name": info.get("user_name"),
        "user_email": info.get("user_email"),
        "rate_limit_per_min": info.get("rate_limit_per_min"),
        "allowed_cidrs": info.get("allowed_cidrs") or "",
        "expires_at": info.get("expires_at"),
    }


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


@app.get("/studio", response_class=HTMLResponse, include_in_schema=False)
@app.get("/studio/login", response_class=HTMLResponse, include_in_schema=False)
async def studio_portal() -> HTMLResponse:
    page = Path(__file__).with_name("studio.html").read_text(encoding="utf-8")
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
async def page_image_endpoint(page_id: str) -> Response:
    return await backend_get_page_image(page_id)


@app.get("/api/pages/{page_id}/crop", include_in_schema=False)
async def page_crop_endpoint(page_id: str) -> Response:
    return await backend_get_page_crop(page_id)


for _studio_route in studio_router.routes:
    app.router.routes.append(_studio_route)
app.mount("/assets", StaticFiles(directory=Path(__file__).with_name("assets")), name="assets")

# FastMCP owns the /mcp route within this mounted application.
app.mount("/", mcp_http_app)
