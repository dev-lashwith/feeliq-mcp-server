import base64
import asyncio
import re
from contextlib import asynccontextmanager
from io import BytesIO
from pathlib import Path

import cv2
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, Side
from pydantic import BaseModel

from .config import CORS_ALLOWED_ORIGINS, MAX_IMAGE_PIXELS, MAX_UPLOAD_BYTES
from .crop import CropDetectionError, decode_upload, detect_timetable_crop
from .grid import GridDetectionError, analyze_table_grid
from .ollama_client import OllamaError, ollama_status
from .validation import TableValidationError, validate_and_complete_table
from .document_api import router as document_router
from .mcp_server import mcp, mcp_http_app
from .admin_security import authenticate_mcp_key, check_mcp_rate_limit, current_mcp_key_id, current_mcp_key_scope
from .database import initialize_database
from .processing import extract_table_from_crop


@asynccontextmanager
async def lifespan(_app: FastAPI):
    initialize_database()
    async with mcp.session_manager.run():
        yield


app = FastAPI(
    title="Timetable Analyzer API",
    version="1.0.0",
    docs_url=None,
    redoc_url=None,
    description=(
        "Interactive API reference and test console for the Timetable Analyzer backend. "
        "Use **Try it out** to send requests. The saved-document workflow requires a PDF; "
        "the one-shot preview and extraction routes accept an image or PDF. "
        "Timetable extraction and faculty analysis require the configured Ollama vision model. "
        "The MCP Streamable HTTP endpoint is available separately at `/mcp`."
    ),
    openapi_tags=[
        {"name": "Status", "description": "Backend and Ollama readiness."},
        {"name": "One-shot analysis", "description": "Preview or extract an image/PDF without storing it."},
        {"name": "Documents", "description": "Upload and list stored PDF documents."},
        {"name": "Pages", "description": "Inspect source pages and review or replace a crop."},
        {"name": "Timetables", "description": "Extract, inspect, correct, approve, and verify saved timetable data."},
        {"name": "Export", "description": "Export a validated timetable as an Excel workbook."},
    ],
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in CORS_ALLOWED_ORIGINS.split(",") if origin.strip()],
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["*"],
    expose_headers=["Mcp-Session-Id"],
)


@app.middleware("http")
async def require_mcp_api_key(request, call_next):
    if request.url.path.rstrip("/") == "/mcp" and request.method != "OPTIONS":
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


class Cell(BaseModel):
    row: int
    column: int
    rowspan: int = 1
    colspan: int = 1
    text: str = ""


class Table(BaseModel):
    model_config = {
        "json_schema_extra": {
            "examples": [{
                "row_count": 2,
                "column_count": 2,
                "column_widths": [120, 120],
                "row_heights": [40, 40],
                "cells": [
                    {"row": 0, "column": 0, "rowspan": 1, "colspan": 1, "text": "Time"},
                    {"row": 0, "column": 1, "rowspan": 1, "colspan": 1, "text": "Monday"},
                    {"row": 1, "column": 0, "rowspan": 1, "colspan": 1, "text": "09:00"},
                    {"row": 1, "column": 1, "rowspan": 1, "colspan": 1, "text": "Mathematics"},
                ],
            }],
        }
    }
    row_count: int
    column_count: int
    column_widths: list[int] | None = None
    row_heights: list[int] | None = None
    cells: list[Cell]
    class_name: str | None = None
    stream: str | None = None
    section: str | None = None
    semester: str | None = None
    academic_session: str | None = None
    room: str | None = None


app.include_router(document_router)


MAX_CONSTRAINT_LENGTH = 80


def _clean_constraint(value: str | None, label: str) -> str | None:
    if value is None:
        return None
    cleaned = " ".join(value.split())
    if len(cleaned) > MAX_CONSTRAINT_LENGTH:
        raise HTTPException(
            status_code=422,
            detail=f"The {label} is too long. Maximum length is {MAX_CONSTRAINT_LENGTH} characters.",
        )
    return cleaned or None


def _read_constraints(class_name: str | None, stream: str | None, section: str | None) -> dict:
    return {
        "class_name": _clean_constraint(class_name, "class"),
        "stream": _clean_constraint(stream, "stream"),
        "section": _clean_constraint(section, "section"),
    }


async def _read_upload(file: UploadFile) -> bytes:
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File is too large. Maximum upload size is 20 MB.")
    if not data:
        raise HTTPException(status_code=400, detail="Choose an image or PDF first.")
    return data


def _image_from_upload(data: bytes):
    try:
        decoded = decode_upload(data)
    except CropDetectionError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    if decoded.image.shape[0] * decoded.image.shape[1] > MAX_IMAGE_PIXELS:
        raise HTTPException(status_code=413, detail="Image dimensions are too large. Maximum is 40 megapixels.")
    return decoded


@app.get(
    "/api/health",
    tags=["Status"],
    summary="Check backend and Ollama status",
    description="Returns Ollama reachability, the configured vision model, and installed model names.",
)
async def health() -> dict:
    return await ollama_status()


@app.post(
    "/api/preview",
    tags=["One-shot analysis"],
    summary="Preview an image or PDF crop",
    description=(
        "Upload one image or PDF as multipart form data. Returns the selected source page, crop coordinates, "
        "grid dimensions, and a base64 PNG preview. This route does not save the document. "
        "Optional form fields: `class_name`, `stream`, and `section`."
    ),
)
async def preview(
    file: UploadFile = File(...),
    class_name: str | None = Form(None),
    stream: str | None = Form(None),
    section: str | None = Form(None),
) -> dict:
    constraints = _read_constraints(class_name, stream, section)
    data = await _read_upload(file)
    decoded = _image_from_upload(data)
    try:
        crop = detect_timetable_crop(decoded.image)
        grid = analyze_table_grid(crop.image)
    except CropDetectionError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except GridDetectionError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    success, encoded = cv2.imencode(".png", grid.image)
    if not success:
        raise HTTPException(status_code=500, detail="Could not prepare the cropped image preview.")
    return {
        "crop_png_base64": base64.b64encode(encoded.tobytes()).decode("ascii"),
        "crop": {"x": crop.x, "y": crop.y, "width": crop.width, "height": crop.height},
        "crop_confidence": crop.confidence,
        "crop_review_required": crop.review_required,
        "original": {"width": crop.original_width, "height": crop.original_height},
        "grid": {
            "row_count": grid.row_count,
            "column_count": grid.column_count,
            "cell_count": len(grid.cells),
            "width": grid.image.shape[1],
            "height": grid.image.shape[0],
            "column_widths": grid.column_widths,
            "row_heights": grid.row_heights,
        },
        "constraints": constraints,
        "source_page": decoded.page,
        "source_page_count": decoded.page_count,
        "source_png_base64": (
            base64.b64encode(decoded.source_png).decode("ascii") if decoded.source_png else None
        ),
    }


@app.post(
    "/api/extract",
    tags=["One-shot analysis"],
    summary="Extract a timetable from an image or PDF",
    description=(
        "Upload an image or PDF as multipart form data. The backend detects the crop and grid, then reads cell text "
        "with the configured Ollama vision model. The source file is not retained. Optional form fields: `class_name`, "
        "`stream`, and `section`. Returns the table, confidence, and validation warnings."
    ),
)
async def extract(
    file: UploadFile = File(...),
    class_name: str | None = Form(None),
    stream: str | None = Form(None),
    section: str | None = Form(None),
) -> dict:
    constraints = _read_constraints(class_name, stream, section)
    data = await _read_upload(file)
    decoded = _image_from_upload(data)
    try:
        crop = detect_timetable_crop(decoded.image)
        table, warnings, confidence = await extract_table_from_crop(crop.image, constraints)
    except CropDetectionError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except GridDetectionError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except TableValidationError as error:
        raise HTTPException(status_code=422, detail={"message": error.message, "errors": error.errors}) from error
    except OllamaError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error
    return {
        "table": table,
        "confidence": confidence,
        "validation": {"valid": True, "errors": [], "warnings": warnings},
    }


@app.post(
    "/api/export",
    tags=["Export"],
    summary="Export a timetable to Excel",
    description="""Send a JSON timetable matching the `Table` schema. The response is an `.xlsx` file.

`Table` includes a valid sample body. Pixel widths and heights default when omitted; merged cells use `rowspan` and `colspan`.""",
)
async def export(table: Table) -> StreamingResponse:
    raw = table.model_dump()
    try:
        checked, _ = validate_and_complete_table(raw)
    except TableValidationError as error:
        raise HTTPException(status_code=422, detail={"message": error.message, "errors": error.errors}) from error

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Timetable"
    thin = Side(style="thin", color="536273")
    for row in range(checked["row_count"]):
        sheet.row_dimensions[row + 1].height = max(12, checked["row_heights"][row] * 0.75)
        for column in range(checked["column_count"]):
            cell = sheet.cell(row + 1, column + 1)
            cell.border = Border(left=thin, right=thin, top=thin, bottom=thin)
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell.font = Font(name="Aptos", size=11)
    for column, pixel_width in enumerate(checked["column_widths"], start=1):
        sheet.column_dimensions[sheet.cell(1, column).column_letter].width = max(3, pixel_width / 7)
    for item in checked["cells"]:
        row, column = item["row"] + 1, item["column"] + 1
        sheet.cell(row, column).value = item["text"]
        if item["rowspan"] > 1 or item["colspan"] > 1:
            sheet.merge_cells(
                start_row=row,
                start_column=column,
                end_row=row + item["rowspan"] - 1,
                end_column=column + item["colspan"] - 1,
            )
    details = workbook.create_sheet("Details")
    details["A1"] = "Timetable details"
    details["A1"].font = Font(name="Aptos", size=13, bold=True)
    for index, (label, value) in enumerate(
        (("Class", table.class_name), ("Stream", table.stream), ("Section", table.section),
         ("Semester", table.semester), ("Academic session", table.academic_session), ("Room", table.room)),
        start=3,
    ):
        details.cell(index, 1, label).font = Font(name="Aptos", size=11, bold=True)
        details.cell(index, 2, value or "")
    details.column_dimensions["A"].width = 14
    details.column_dimensions["B"].width = 32
    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    filename_parts = [
        cleaned
        for part in (table.class_name, table.stream, table.section)
        if part
        if (cleaned := re.sub(r"[^A-Za-z0-9]+", "-", part).strip("-"))
    ]
    filename = f"timetable_{'_'.join(filename_parts)}.xlsx" if filename_parts else "timetable.xlsx"
    headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers=headers,
    )


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
async def mcp_landing_page() -> HTMLResponse:
    page = Path(__file__).with_name("index.html").read_text(encoding="utf-8")
    return HTMLResponse(page)


@app.get("/mcp/docs", response_class=HTMLResponse, summary="MCP server documentation")
async def mcp_documentation() -> HTMLResponse:
    return get_swagger_ui_html(
        openapi_url="/openapi.json",
        title="Timetable Analyzer API - Swagger UI",
    )


app.mount("/assets", StaticFiles(directory=Path(__file__).with_name("assets")), name="assets")

# Mount after the existing API and documentation routes so their paths and behavior remain unchanged.
app.mount("/", mcp_http_app)
