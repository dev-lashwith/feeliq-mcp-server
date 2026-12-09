from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse

from .admin_api import router as admin_router
from .admin_security import bootstrap_admin
from .database import database, initialize_database


@asynccontextmanager
async def lifespan(_app: FastAPI):
    initialize_database()
    bootstrap_admin()
    yield


app = FastAPI(
    title="Timetable Analyzer Admin",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=lifespan,
)
app.include_router(admin_router)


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


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
async def dashboard() -> HTMLResponse:
    page = Path(__file__).with_name("admin_dashboard.html").read_text(encoding="utf-8")
    return HTMLResponse(page)
