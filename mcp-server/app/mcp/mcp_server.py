from __future__ import annotations

import base64
import binascii
import asyncio
import json
import logging
import re
import time
from io import BytesIO
from pathlib import Path
from typing import Any, Callable, Literal, TypeVar, overload
from functools import wraps
from urllib.parse import urlparse

from fastapi import HTTPException
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.datastructures import UploadFile

from ..core.config import CORS_ALLOWED_ORIGINS, MAX_UPLOAD_BYTES, MCP_ALLOWED_HOSTS
from ..security.admin_security import current_mcp_key_id, current_mcp_key_scope, record_mcp_usage, scope_allows


def _build_mcp_transport_security() -> TransportSecuritySettings:
    allowed_hosts = [
        "127.0.0.1:*",
        "127.0.0.1",
        "localhost:*",
        "localhost",
        "[::1]:*",
        "mcp-api:*",
        "mcp-api",
        "host.docker.internal:*",
        "host.docker.internal",
    ]
    allowed_origins = [
        "http://127.0.0.1:*",
        "https://127.0.0.1:*",
        "http://127.0.0.1",
        "http://localhost:*",
        "https://localhost:*",
        "http://localhost",
        "http://[::1]:*",
        "https://[::1]:*",
    ]
    for extra in (h.strip() for h in MCP_ALLOWED_HOSTS.split(",") if h.strip()):
        if extra not in allowed_hosts:
            allowed_hosts.append(extra)
    for origin in (o.strip() for o in CORS_ALLOWED_ORIGINS.split(",") if o.strip()):
        if origin not in allowed_origins:
            allowed_origins.append(origin)
        netloc = urlparse(origin).netloc
        if netloc and netloc not in allowed_hosts:
            allowed_hosts.append(netloc)
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=allowed_hosts,
        allowed_origins=allowed_origins,
    )


mcp = FastMCP(
    "Timetable Analyzer",
    max_request_body_size=28 * 1024 * 1024,
    transport_security=_build_mcp_transport_security(),
    instructions=(
        "Use the Timetable Analyzer MCP API to upload timetable files, review crop detection, extract grid data, "
        "analyze faculty, save corrections, approve versions, and export workbooks. "
        "Check crop_status and review the returned table before approving it."
    ),
)
mcp_http_app = mcp.streamable_http_app()


F = TypeVar("F", bound=Callable[..., Any])


@overload
def track_mcp_tool(function: F, *, scope: str = "read") -> F: ...


@overload
def track_mcp_tool(function: None = None, *, scope: str = "read") -> Callable[[F], F]: ...


def track_mcp_tool(function: F | None = None, *, scope: str = "read") -> F | Callable[[F], F]:
    """Enforce key scope and record per-key tool usage without storing documents or arguments."""
    def decorator(fn: F) -> F:
        @wraps(fn)
        async def tracked(*args, **kwargs):
            held_scope = current_mcp_key_scope.get()
            if not scope_allows(held_scope, scope):
                raise PermissionError(
                    f"API key scope '{held_scope}' cannot run '{fn.__name__}' (requires '{scope}')."
                )
            started = time.perf_counter()
            success = False
            try:
                result = await fn(*args, **kwargs)
                success = True
                return result
            finally:
                key_id = current_mcp_key_id.get()
                if key_id:
                    duration_ms = round((time.perf_counter() - started) * 1000)
                    try:
                        await asyncio.to_thread(record_mcp_usage, key_id, fn.__name__, success, duration_ms)
                    except Exception:
                        logging.getLogger(__name__).exception("Could not record MCP tool usage.")

        return tracked  # type: ignore[return-value]

    if function is not None:
        return decorator(function)
    return decorator


async def _backend_call(handler, *args, **kwargs) -> Any:
    """Call an existing FastAPI handler and present its HTTP errors as tool errors."""
    try:
        return await handler(*args, **kwargs)
    except HTTPException as error:
        raise ValueError(f"Backend returned HTTP {error.status_code}: {error.detail}") from error


async def _report_progress(
    ctx: Context | None,
    progress: float,
    total: float = 1.0,
    message: str | None = None,
) -> None:
    """Emit MCP progress notifications only when running inside an active MCP request context."""
    if ctx is None:
        return
    try:
        await ctx.report_progress(progress, total, message)
    except (ValueError, LookupError):
        return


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


async def _upload_pdf(data: bytes, filename: str, metadata: dict[str, str | None]) -> dict:
    from ..documents.document_api import upload_document

    file = UploadFile(file=BytesIO(data), filename=filename)
    return await _backend_call(upload_document, file=file, **metadata)


async def _upload_image(data: bytes, filename: str, metadata: dict[str, str | None]) -> dict:
    from ..documents.document_api import upload_image_document

    file = UploadFile(file=BytesIO(data), filename=filename)
    return await _backend_call(upload_image_document, file=file, **metadata)


async def _read_page_image(page_id: str, image_kind: Literal["source", "crop"]) -> dict:
    from ..core.config import STORAGE_ROOT
    from ..core.database import database, is_valid_uuid
    from ..core.storage_backend import read_bytes

    if not is_valid_uuid(page_id):
        raise ValueError("Page not found.")
    with database() as connection:
        row = connection.execute("SELECT image_path, crop_path FROM core.pages WHERE id = %s", (page_id,)).fetchone()
    if not row:
        raise ValueError("Page not found.")
    path_text = row["image_path"] if image_kind == "source" else row["crop_path"]
    if not path_text:
        raise ValueError("No timetable crop is saved for this page yet.")
    image_data = read_bytes(path_text, storage_root=STORAGE_ROOT)
    if not image_data:
        raise ValueError(f"The saved {image_kind} image is not available.")
    return {
        "page_id": page_id,
        "image_kind": image_kind,
        "media_type": "image/png",
        "image_base64": base64.b64encode(image_data).decode("ascii"),
    }


@mcp.tool()
@track_mcp_tool
async def check_backend_status() -> dict:
    """Check AI backend reachability, active provider configuration, and installed models."""
    from ..ai.services.document_ai import ai_backend_status

    return await ai_backend_status()


@mcp.tool()
@track_mcp_tool
async def list_documents() -> dict:
    """List PDFs already stored by the Timetable Analyzer MCP API."""
    from ..documents.document_api import list_documents as backend_list_documents

    return await _backend_call(backend_list_documents)


@mcp.tool()
@track_mcp_tool
async def list_timetables() -> dict:
    """List saved timetable pages, crop review state, and verification status."""
    from ..documents.document_api import list_timetables as backend_list_timetables

    return await _backend_call(backend_list_timetables)


@mcp.tool()
@track_mcp_tool
async def get_timetable(timetable_id: str) -> dict:
    """Get the saved timetable, source-page details, versions, and latest faculty extraction."""
    from ..documents.document_api import get_timetable as backend_get_timetable

    return await _backend_call(backend_get_timetable, timetable_id)


@mcp.tool()
@track_mcp_tool
async def get_page_image(page_id: str, image_kind: Literal["source", "crop"] = "source") -> dict:
    """Return a saved source-page or crop image as base64 PNG for MCP clients."""
    return await _read_page_image(page_id, image_kind)


@mcp.tool()
@track_mcp_tool(scope="extract")
async def upload_pdf(
    pdf_base64: str,
    filename: str = "timetable.pdf",
    class_name: str | None = None,
    stream: str | None = None,
    section: str | None = None,
    semester: str | None = None,
    academic_session: str | None = None,
    room: str | None = None,
    ctx: Context | None = None,
) -> dict:
    """Upload a PDF as base64, render its pages, detect timetable crops, and save it."""
    await _report_progress(ctx, 0.1, 1.0, "Decoding PDF and rendering pages...")
    data = _decode_file(pdf_base64)
    safe_name = Path(filename.replace("\\", "/")).name or "timetable.pdf"
    result = await _upload_pdf(data, safe_name, {
        "class_name": class_name,
        "stream": stream,
        "section": section,
        "semester": semester,
        "academic_session": academic_session,
        "room": room,
    })
    await _report_progress(ctx, 1.0, 1.0, f"Processed {result.get('page_count', 0)} page(s).")
    return result


@mcp.tool()
@track_mcp_tool(scope="extract")
async def upload_image(
    image_base64: str,
    filename: str = "timetable.png",
    class_name: str | None = None,
    stream: str | None = None,
    section: str | None = None,
    semester: str | None = None,
    academic_session: str | None = None,
    room: str | None = None,
    ctx: Context | None = None,
) -> dict:
    """Upload a PNG/JPEG/WebP timetable image as base64, detect its crop, and save it."""
    await _report_progress(ctx, 0.1, 1.0, "Decoding image and detecting grid...")
    data = _decode_file(image_base64)
    safe_name = Path(filename.replace("\\", "/")).name or "timetable.png"
    result = await _upload_image(data, safe_name, {
        "class_name": class_name,
        "stream": stream,
        "section": section,
        "semester": semester,
        "academic_session": academic_session,
        "room": room,
    })
    await _report_progress(ctx, 1.0, 1.0, "Image uploaded.")
    return result


@mcp.tool()
@track_mcp_tool(scope="approve")
async def delete_document(document_id: str) -> dict:
    """Delete a stored document along with its pages, timetables, versions, and files."""
    from ..documents.document_api import delete_document as backend_delete_document

    return await _backend_call(backend_delete_document, document_id)


@mcp.tool()
@track_mcp_tool(scope="approve")
async def delete_timetable(timetable_id: str) -> dict:
    """Delete a saved timetable, its extracted versions, and its faculty extractions."""
    from ..documents.document_api import delete_timetable as backend_delete_timetable

    return await _backend_call(backend_delete_timetable, timetable_id)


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
    from ..api.main import preview

    data = _decode_file(file_base64)
    safe_name = Path(filename.replace("\\", "/")).name or "timetable.png"
    file = UploadFile(file=BytesIO(data), filename=safe_name)
    return await _backend_call(preview, file=file, class_name=class_name, stream=stream, section=section)


@mcp.tool()
@track_mcp_tool(scope="extract")
async def extract_image_or_pdf(
    file_base64: str,
    filename: str = "timetable.pdf",
    class_name: str | None = None,
    stream: str | None = None,
    section: str | None = None,
) -> dict:
    """Run the existing one-shot extraction on a base64-encoded timetable image or PDF without saving it."""
    from ..api.main import extract

    data = _decode_file(file_base64)
    safe_name = Path(filename.replace("\\", "/")).name or "timetable.pdf"
    file = UploadFile(file=BytesIO(data), filename=safe_name)
    return await _backend_call(extract, file=file, class_name=class_name, stream=stream, section=section)


@mcp.tool()
@track_mcp_tool(scope="extract")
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
    from ..documents.document_api import CropCoordinates, save_manual_crop

    coordinates = CropCoordinates(
        x=x, y=y, width=width, height=height, class_name=class_name, stream=stream,
        section=section, semester=semester, academic_session=academic_session, room=room,
    )
    return await _backend_call(save_manual_crop, page_id, coordinates)


@mcp.tool()
@track_mcp_tool(scope="extract")
async def extract_timetable(timetable_id: str, ctx: Context | None = None) -> dict:
    """Run the saved crop through the existing grid and Ollama timetable extraction pipeline."""
    from ..documents.document_api import extract_timetable as backend_extract_timetable

    await _report_progress(ctx, 0.1, 1.0, "Running grid detection and cell transcription...")
    result = await _backend_call(backend_extract_timetable, timetable_id)
    await _report_progress(ctx, 1.0, 1.0, "Timetable extracted.")
    return result


@mcp.tool()
@track_mcp_tool(scope="extract")
async def analyze_faculty_table(timetable_id: str, ctx: Context | None = None) -> dict:
    """Analyze the complete original source page for subjects, faculty legends, relationships, and metadata."""
    from ..documents.document_api import analyze_original_page

    await _report_progress(ctx, 0.1, 1.0, "Analyzing original source page legend and metadata...")
    result = await _backend_call(analyze_original_page, timetable_id)
    await _report_progress(ctx, 1.0, 1.0, "Source page analysis complete.")
    return result


@mcp.tool()
@track_mcp_tool(scope="extract")
async def save_timetable_corrections(
    timetable_id: str,
    table: dict[str, Any],
    metadata: dict[str, Any] | None = None,
) -> dict:
    """Save an edited timetable as a corrected, reviewable version."""
    from ..documents.document_api import save_corrected_timetable

    return await _backend_call(save_corrected_timetable, timetable_id, {"table": table, "metadata": metadata})


@mcp.tool()
@track_mcp_tool(scope="approve")
async def approve_timetable(
    timetable_id: str,
    table: dict[str, Any] | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict:
    """Approve a reviewed timetable, optionally supplying the current edited table and metadata."""
    from ..documents.document_api import approve_timetable as backend_approve_timetable

    payload = {"table": table, "metadata": metadata} if table is not None or metadata is not None else None
    return await _backend_call(backend_approve_timetable, timetable_id, payload)


@mcp.tool()
@track_mcp_tool(scope="approve")
async def verify_faculty_extraction(
    timetable_id: str,
    verification_status: Literal["verified", "needs_review"],
    data: dict[str, Any] | None = None,
) -> dict:
    """Mark the latest faculty extraction verified or needing review, optionally with reviewed data."""
    from ..documents.document_api import verify_page_extraction

    return await _backend_call(
        verify_page_extraction,
        timetable_id,
        {"verification_status": verification_status, "data": data},
    )


@mcp.tool()
@track_mcp_tool
async def export_timetable(table: dict[str, Any]) -> dict:
    """Export the provided timetable data to an Excel workbook returned as base64."""
    from ..api.main import Table, export

    response = await _backend_call(export, Table.model_validate(table))
    workbook_bytes = b"".join([chunk async for chunk in response.body_iterator])
    return {
        "filename": response.headers.get("Content-Disposition", 'attachment; filename="timetable.xlsx"'),
        "media_type": response.media_type or "application/octet-stream",
        "file_base64": base64.b64encode(workbook_bytes).decode("ascii"),
    }


@mcp.tool()
@track_mcp_tool(scope="extract")
async def reindex_schedules() -> dict:
    """Normalize all extracted timetable versions into queryable schedule slots."""
    from ..schedules.schedule_queries import reindex_all_schedules

    return reindex_all_schedules()


@mcp.tool()
@track_mcp_tool
async def query_timetable_slots(
    day: str | None = None,
    start_time: str | None = None,
    end_time: str | None = None,
    semester: str | None = None,
    section: str | None = None,
    stream: str | None = None,
    subject: str | None = None,
    room: str | None = None,
    faculty: str | None = None,
    include_breaks: bool = False,
    approved_only: bool = False,
) -> dict:
    """Filter normalized schedule slots by day, time window, semester, section, subject, room, or faculty."""
    from ..schedules.schedule_queries import query_schedule_slots

    return query_schedule_slots(
        day=day,
        start_time=start_time,
        end_time=end_time,
        semester=semester,
        section=section,
        stream=stream,
        subject=subject,
        room=room,
        faculty=faculty,
        include_breaks=include_breaks,
        approved_only=approved_only,
    )


@mcp.tool()
@track_mcp_tool
async def find_free_faculty(
    day: str,
    start_time: str,
    end_time: str | None = None,
    verified_only: bool = False,
) -> dict:
    """Find faculty members with no scheduled class during the given day and time window."""
    from ..schedules.schedule_queries import find_free_faculty as query_free_faculty

    return query_free_faculty(day=day, start_time=start_time, end_time=end_time, verified_only=verified_only)


@mcp.tool()
@track_mcp_tool
async def find_free_rooms(
    day: str,
    start_time: str,
    end_time: str | None = None,
) -> dict:
    """Find classrooms and labs not booked during the given day and time window."""
    from ..schedules.schedule_queries import find_free_rooms as query_free_rooms

    return query_free_rooms(day=day, start_time=start_time, end_time=end_time)


@mcp.tool()
@track_mcp_tool
async def get_faculty_schedule(faculty_query: str, day: str | None = None) -> dict:
    """Return a faculty member's weekly (or single-day) schedule and total scheduled hours."""
    from ..schedules.schedule_queries import get_faculty_schedule as query_faculty_schedule

    return query_faculty_schedule(faculty_query=faculty_query, day=day)


@mcp.tool()
@track_mcp_tool
async def get_weekly_workload_audit(approved_only: bool = False) -> dict:
    """Summarize total weekly sessions and teaching hours per faculty member across stored timetables."""
    from ..schedules.schedule_queries import weekly_workload_audit

    return weekly_workload_audit(approved_only=approved_only)


@mcp.tool()
@track_mcp_tool(scope="read")
async def detect_schedule_clashes(approved_only: bool = False) -> dict:
    """Detect faculty double-bookings, room/lab collisions, and unmapped subject slots across timetables."""
    from ..schedules.schedule_queries import detect_schedule_clashes as run_clash_audit

    return run_clash_audit(approved_only=approved_only)


@mcp.tool()
@track_mcp_tool(scope="read")
async def export_campus_schedule_report(approved_only: bool = False) -> dict:
    """Export a consolidated multi-sheet Excel report covering timetables, schedule slots, workload, and clashes."""
    from ..schedules.schedule_queries import build_campus_schedule_workbook

    workbook_bytes = build_campus_schedule_workbook(approved_only=approved_only)
    filename = "campus_schedule_approved.xlsx" if approved_only else "campus_schedule_report.xlsx"
    return {
        "filename": filename,
        "media_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "file_base64": base64.b64encode(workbook_bytes).decode("ascii"),
    }


@mcp.resource("timetable://list")
async def resource_timetable_list() -> str:
    """List saved timetables and verification state."""
    from ..documents.document_api import list_timetables as backend_list_timetables

    return json.dumps(await _backend_call(backend_list_timetables), indent=2)


@mcp.resource("timetable://{timetable_id}")
async def resource_timetable_snapshot(timetable_id: str) -> str:
    """Read a saved timetable snapshot, latest table version, and legend extraction."""
    from ..documents.document_api import get_timetable as backend_get_timetable

    return json.dumps(await _backend_call(backend_get_timetable, timetable_id), indent=2)


@mcp.resource("schedule://clashes")
def resource_schedule_clashes() -> str:
    """Live JSON audit of faculty clashes, room collisions, and unmapped slots."""
    from ..schedules.schedule_queries import detect_schedule_clashes as run_clash_audit

    return json.dumps(run_clash_audit(), indent=2)


@mcp.resource("schedule://workload")
def resource_schedule_workload() -> str:
    """Live JSON audit of faculty weekly sessions and teaching hours."""
    from ..schedules.schedule_queries import weekly_workload_audit

    return json.dumps(weekly_workload_audit(), indent=2)


@mcp.prompt()
def audit_campus_schedules() -> str:
    """Guided prompt to reindex timetables, check clashes, inspect unmapped legends, and summarize workload."""
    return (
        "Audit all stored campus timetables:\n"
        "1. Call `reindex_schedules()` to ensure normalized schedule slots reflect the latest edits.\n"
        "2. Call `detect_schedule_clashes()` and report any faculty double-bookings or room collisions.\n"
        "3. List any `unmapped_slots` and recommend running `analyze_faculty_table` or `verify_faculty_extraction`.\n"
        "4. Call `get_weekly_workload_audit()` and summarize weekly teaching hours per faculty member."
    )


@mcp.prompt()
def find_proxy_teacher(day: str, start_time: str, end_time: str = "") -> str:
    """Guided prompt to find free faculty and verify open classrooms for a substitution slot."""
    end_clause = f" to {end_time}" if end_time else ""
    return (
        f"Find an available proxy faculty member on {day} at {start_time}{end_clause}:\n"
        f"1. Call `find_free_faculty(day={day!r}, start_time={start_time!r}, end_time={(end_time or None)!r})`.\n"
        f"2. Call `find_free_rooms(day={day!r}, start_time={start_time!r}, end_time={(end_time or None)!r})` if a room change is needed.\n"
        "3. Present the top available verified faculty along with the current timetable verification status."
    )
