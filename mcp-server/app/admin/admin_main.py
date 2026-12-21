from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from .admin_api import router as admin_router
from ..ai.admin.routes import router as ai_admin_router
from ..ai.core.registry import seed_legacy_providers_from_env
from ..security.admin_security import bootstrap_admin
from ..core.database import database, initialize_database


@asynccontextmanager
async def lifespan(_app: FastAPI):
    initialize_database()
    bootstrap_admin()
    seed_legacy_providers_from_env()
    yield


app = FastAPI(
    title="Timetable Analyzer Admin",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=lifespan,
)
app.include_router(admin_router)
app.include_router(ai_admin_router)


@app.middleware("http")
async def add_admin_security_headers(request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/admin/health", include_in_schema=False)
async def admin_health() -> dict:
    with database() as connection:
        connection.execute("SELECT 1").fetchone()
    return {"status": "ok", "service": "admin"}


@app.get("/", include_in_schema=False)
async def dashboard() -> JSONResponse:
    return JSONResponse(
        {
            "service": "timetable-analyzer-admin-api",
            "ui": "nextjs-admin-web",
            "health": "/admin/health",
        }
    )
