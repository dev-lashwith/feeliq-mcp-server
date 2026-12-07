from __future__ import annotations

import base64
import binascii
import asyncio
import logging
import re
import time
from io import BytesIO
from pathlib import Path
from typing import Any, Literal
from functools import wraps

from fastapi import HTTPException
from mcp.server.fastmcp import FastMCP
from starlette.datastructures import UploadFile

from .config import MAX_UPLOAD_BYTES, MCP_INBOX_DIR
from .admin_security import current_mcp_key_id, record_mcp_usage


mcp = FastMCP(
    "Timetable Analyzer",
    max_request_body_size=28 * 1024 * 1024,
    instructions=(
        "Use the Timetable Analyzer MCP API to upload timetable files, review crop detection, extract grid data, "
        "analyze faculty, save corrections, approve versions, and export workbooks. "
        "Check crop_status and review the returned table before approving it."
    ),
)
mcp_http_app = mcp.streamable_http_app()


def track_mcp_tool(function):
    """Record per-key tool usage without storing user documents or tool arguments."""
    @wraps(function)
    async def tracked(*args, **kwargs):
        started = time.perf_counter()
        success = False
        try:
            result = await function(*args, **kwargs)
            success = True
            return result
        finally:
            key_id = current_mcp_key_id.get()
            if key_id:
                duration_ms = round((time.perf_counter() - started) * 1000)
                try:
                    await asyncio.to_thread(record_mcp_usage, key_id, function.__name__, success, duration_ms)
                except Exception:
                    logging.getLogger(__name__).exception("Could not record MCP tool usage.")

    return tracked


async def _backend_call(handler, *args, **kwargs) -> Any:
    """Call an existing FastAPI handler and present its HTTP errors as tool errors."""
    try:
        return await handler(*args, **kwargs)
    except HTTPException as error:
        raise ValueError(f"Backend returned HTTP {error.status_code}: {error.detail}") from error


def _decode_file(file_base64: str) -> bytes:
    encoded = re.sub(r"\s+", "", file_base64)
    maximum_encoded_size = 4 * ((MAX_UPLOAD_BYTES + 2) // 3)
    if len(encoded) > maximum_encoded_size:
        raise ValueError("File exceeds the 20 MB upload limit.")
    try:
        data = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as error:
        raise ValueError("file_base64 must contain standard base64-encoded file bytes.") from error
    if not data:
        raise ValueError("The file is empty.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError("File exceeds the 20 MB upload limit.")
    return data


def _safe_inbox_file(filename: str) -> Path:
    normalized = filename.replace("\\", "/")
    if not normalized or normalized in {".", ".."} or Path(normalized).name != normalized:
        raise ValueError("filename must be a single file name inside the MCP inbox.")
    path = (MCP_INBOX_DIR / normalized).resolve()
    if path.parent != MCP_INBOX_DIR:
        raise ValueError("filename must stay inside the MCP inbox.")
    if not path.is_file():
        raise ValueError(f"PDF not found in the MCP inbox: {normalized}")
    if path.stat().st_size > MAX_UPLOAD_BYTES:
        raise ValueError("PDF exceeds the 20 MB upload limit.")
    return path


async def _upload_pdf(data: bytes, filename: str, metadata: dict[str, str | None]) -> dict:
    from .document_api import upload_document

    file = UploadFile(file=BytesIO(data), filename=filename)
    return await _backend_call(upload_document, file=file, **metadata)


async def _read_page_image(page_id: str, image_kind: Literal["source", "crop"]) -> dict:
    from .database import database

    with database() as connection:
        row = connection.execute("SELECT image_path, crop_path FROM pages WHERE id = ?", (page_id,)).fetchone()
    if not row:
        raise ValueError("Page not found.")
    path_text = row["image_path"] if image_kind == "source" else row["crop_path"]
    if not path_text:
        raise ValueError("No timetable crop is saved for this page yet.")
    path = Path(path_text)
    if not path.is_file():
        raise ValueError(f"The saved {image_kind} image is not available.")
    try:
        image_data = path.read_bytes()
    except OSError as error:
        raise ValueError(f"Could not read the saved {image_kind} image.") from error
    return {
        "page_id": page_id,
        "image_kind": image_kind,
        "media_type": "image/png",
        "image_base64": base64.b64encode(image_data).decode("ascii"),
    }


@mcp.tool()
@track_mcp_tool
async def check_backend_status() -> dict:
    """Check whether the MCP API server can reach the configured local Ollama model service."""
    from .ollama_client import ollama_status

    return await ollama_status()


@mcp.tool()
@track_mcp_tool
async def list_documents() -> dict:
    """List PDFs already stored by the Timetable Analyzer MCP API."""
    from .document_api import list_documents as backend_list_documents

    return await _backend_call(backend_list_documents)


@mcp.tool()
@track_mcp_tool
async def list_timetables() -> dict:
    """List saved timetable pages, crop review state, and verification status."""
    from .document_api import list_timetables as backend_list_timetables

    return await _backend_call(backend_list_timetables)


@mcp.tool()
@track_mcp_tool
async def get_timetable(timetable_id: str) -> dict:
    """Get the saved timetable, source-page details, versions, and latest faculty extraction."""
    from .document_api import get_timetable as backend_get_timetable

    return await _backend_call(backend_get_timetable, timetable_id)


@mcp.tool()
@track_mcp_tool
async def get_page_image(page_id: str, image_kind: Literal["source", "crop"] = "source") -> dict:
    """Return a saved source-page or crop image as base64 PNG for MCP clients."""
    return await _read_page_image(page_id, image_kind)


@mcp.tool()
@track_mcp_tool
async def upload_pdf(
    pdf_base64: str,
    filename: str = "timetable.pdf",
    class_name: str | None = None,
    stream: str | None = None,
    section: str | None = None,
    semester: str | None = None,
    academic_session: str | None = None,
    room: str | None = None,
) -> dict:
    """Upload a PDF as base64, render its pages, detect timetable crops, and save it."""
    data = _decode_file(pdf_base64)
    safe_name = Path(filename.replace("\\", "/")).name or "timetable.pdf"
    return await _upload_pdf(data, safe_name, {
        "class_name": class_name,
        "stream": stream,
        "section": section,
        "semester": semester,
        "academic_session": academic_session,
        "room": room,
    })


@mcp.tool()
@track_mcp_tool
async def preview_image(
    file_base64: str,
    filename: str = "timetable.png",
    class_name: str | None = None,
    stream: str | None = None,
    section: str | None = None,
) -> dict:
    """Preview a detected crop and grid for an image or PDF without saving the source file."""
    from .main import preview

    data = _decode_file(file_base64)
    safe_name = Path(filename.replace("\\", "/")).name or "timetable.png"
    file = UploadFile(file=BytesIO(data), filename=safe_name)
    return await _backend_call(preview, file=file, class_name=class_name, stream=stream, section=section)


@mcp.tool()
@track_mcp_tool
async def extract_image_or_pdf(
    file_base64: str,
    filename: str = "timetable.pdf",
    class_name: str | None = None,
    stream: str | None = None,
    section: str | None = None,
) -> dict:
    """Run the existing one-shot extraction on a base64-encoded timetable image or PDF without saving it."""
    from .main import extract

    data = _decode_file(file_base64)
    safe_name = Path(filename.replace("\\", "/")).name or "timetable.pdf"
    file = UploadFile(file=BytesIO(data), filename=safe_name)
    return await _backend_call(extract, file=file, class_name=class_name, stream=stream, section=section)


@mcp.tool()
@track_mcp_tool
async def upload_pdf_from_inbox(
    filename: str,
    class_name: str | None = None,
    stream: str | None = None,
    section: str | None = None,
    semester: str | None = None,
    academic_session: str | None = None,
    room: str | None = None,
) -> dict:
    """Upload a PDF from the configured MCP inbox folder by file name."""
    path = _safe_inbox_file(filename)
    return await _upload_pdf(path.read_bytes(), path.name, {
        "class_name": class_name,
        "stream": stream,
        "section": section,
        "semester": semester,
        "academic_session": academic_session,
        "room": room,
    })


@mcp.tool()
@track_mcp_tool
async def set_manual_crop(
    page_id: str,
    x: int,
    y: int,
    width: int,
    height: int,
    class_name: str | None = None,
    stream: str | None = None,
    section: str | None = None,
    semester: str | None = None,
    academic_session: str | None = None,
    room: str | None = None,
) -> dict:
    """Save a reviewed crop for a page when automatic timetable detection missed it."""
    from .document_api import CropCoordinates, save_manual_crop

    coordinates = CropCoordinates(
        x=x, y=y, width=width, height=height, class_name=class_name, stream=stream,
        section=section, semester=semester, academic_session=academic_session, room=room,
    )
    return await _backend_call(save_manual_crop, page_id, coordinates)


@mcp.tool()
@track_mcp_tool
async def extract_timetable(timetable_id: str) -> dict:
    """Run the saved crop through the existing grid and Ollama timetable extraction pipeline."""
    from .document_api import extract_timetable as backend_extract_timetable

    return await _backend_call(backend_extract_timetable, timetable_id)


@mcp.tool()
@track_mcp_tool
async def analyze_faculty_table(timetable_id: str) -> dict:
    """Analyze the complete original source page for its faculty names and abbreviations."""
    from .document_api import analyze_original_page

    return await _backend_call(analyze_original_page, timetable_id)


@mcp.tool()
@track_mcp_tool
async def save_timetable_corrections(
    timetable_id: str,
    table: dict[str, Any],
    metadata: dict[str, Any] | None = None,
) -> dict:
    """Save an edited timetable as a corrected, reviewable version."""
    from .document_api import save_corrected_timetable

    return await _backend_call(save_corrected_timetable, timetable_id, {"table": table, "metadata": metadata})


@mcp.tool()
@track_mcp_tool
async def approve_timetable(
    timetable_id: str,
    table: dict[str, Any] | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict:
    """Approve a reviewed timetable, optionally supplying the current edited table and metadata."""
    from .document_api import approve_timetable as backend_approve_timetable

    payload = {"table": table, "metadata": metadata} if table is not None or metadata is not None else None
    return await _backend_call(backend_approve_timetable, timetable_id, payload)


@mcp.tool()
@track_mcp_tool
async def verify_faculty_extraction(
    timetable_id: str,
    verification_status: Literal["verified", "needs_review"],
    data: dict[str, Any] | None = None,
) -> dict:
    """Mark the latest faculty extraction verified or needing review, optionally with reviewed data."""
    from .document_api import verify_page_extraction

    return await _backend_call(
        verify_page_extraction,
        timetable_id,
        {"verification_status": verification_status, "data": data},
    )


@mcp.tool()
@track_mcp_tool
async def export_timetable(table: dict[str, Any]) -> dict:
    """Export the provided timetable data to an Excel workbook returned as base64."""
    from .main import Table, export

    response = await _backend_call(export, Table.model_validate(table))
    workbook_bytes = b"".join([chunk async for chunk in response.body_iterator])
    return {
        "filename": response.headers.get("Content-Disposition", 'attachment; filename="timetable.xlsx"'),
        "media_type": response.media_type or "application/octet-stream",
        "file_base64": base64.b64encode(workbook_bytes).decode("ascii"),
    }
