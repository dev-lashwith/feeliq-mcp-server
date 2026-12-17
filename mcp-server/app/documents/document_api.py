from __future__ import annotations

import hashlib
import json
import uuid
from pathlib import Path

import pymupdf
from fastapi import APIRouter, Body, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

from ..security.admin_security import current_mcp_actor, current_mcp_auth_info
from ..core.config import MAX_IMAGE_PIXELS, MAX_PDF_PAGES, MAX_UPLOAD_BYTES, PDF_RENDER_DPI, STORAGE_ROOT
from ..vision.crop import CropDetectionError, _render_pdf_page, decode_image, detect_timetable_crop, is_pdf
from ..core.database import database, parse_json_field, require_pg_uuid
from ..vision.grid import GridDetectionError, analyze_table_grid
from ..ai.providers.base import ProviderError
from ..ai.services.document_ai import active_extraction_model_label, extract_page_entities
from ..vision.page_analysis import (
    analyze_page_layout,
    extract_legend_from_page,
    extract_page_metadata_hints,
    merge_page_extractions,
    normalize_page_extraction,
)
from .processing import extract_table_from_crop
from ..schedules.schedule_parser import sync_timetable_schedule
from ..core.storage_backend import (
    delete_document_assets,
    delete_object,
    object_key,
    read_bytes,
    read_cv_image,
    save_bytes,
    save_cv_image,
)
from ..vision.validation import TableValidationError, validate_and_complete_table


router = APIRouter(prefix="/api")


class CropCoordinates(BaseModel):
    x: int
    y: int
    width: int
    height: int
    class_name: str | None = None
    stream: str | None = None
    section: str | None = None
    semester: str | None = None
    academic_session: str | None = None
    room: str | None = None


def _metadata(
    class_name: str | None,
    stream: str | None,
    section: str | None,
    semester: str | None,
    academic_session: str | None,
    room: str | None,
) -> dict:
    result = {}
    for key, value, limit in (
        ("class_name", class_name, 80), ("stream", stream, 80), ("section", section, 80),
        ("semester", semester, 40), ("academic_session", academic_session, 80), ("room", room, 80),
    ):
        cleaned = " ".join((value or "").split())
        if len(cleaned) > limit:
            raise HTTPException(status_code=422, detail=f"{key.replace('_', ' ').title()} is too long.")
        result[key] = cleaned or None
    return result


def _metadata_from_payload(value: object, fallback: dict) -> dict:
    if value is None:
        return fallback
    if not isinstance(value, dict):
        raise HTTPException(status_code=422, detail="metadata must be an object.")
    return _metadata(value.get("class_name"), value.get("stream"), value.get("section"),
                     value.get("semester"), value.get("academic_session"), value.get("room"))


def _current_owner_user_id() -> str | None:
    info = current_mcp_auth_info.get() or {}
    uid = info.get("user_id")
    return str(uid) if uid else None


def _ensure_timetable(page_id: str, metadata: dict, owner_user_id: str | None = None) -> str:
    actor = current_mcp_actor()
    with database() as connection:
        row = connection.execute("SELECT id FROM core.timetables WHERE page_id = %s", (page_id,)).fetchone()
        if row:
            timetable_id = row["id"]
            connection.execute(
                "UPDATE core.timetables SET metadata_json = %s, updated_by = %s WHERE id = %s",
                (json.dumps(metadata), actor, timetable_id),
            )
            return timetable_id
        timetable_id = str(uuid.uuid4())
        connection.execute(
            "INSERT INTO core.timetables(id, page_id, owner_user_id, metadata_json, created_by, updated_by) VALUES (%s, %s, %s, %s, %s, %s)",
            (timetable_id, page_id, owner_user_id, json.dumps(metadata), actor, actor),
        )
        return timetable_id


def _get_timetable_row(timetable_id: str):
    if not require_pg_uuid(timetable_id):
        raise HTTPException(status_code=404, detail="Timetable not found.")
    with database() as connection:
        row = connection.execute(
            """SELECT t.id AS timetable_id, t.page_id, t.metadata_json, p.document_id,
                      p.page_number, p.image_path, p.crop_path, p.crop_json,
                      p.crop_confidence, p.crop_status, p.width, p.height, p.ocr_json,
                      d.filename, d.storage_dir
               FROM core.timetables t JOIN core.pages p ON p.id = t.page_id
               JOIN core.documents d ON d.id = p.document_id WHERE t.id = %s""",
            (timetable_id,),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Timetable not found.")
    return row


def _merge_metadata_defaults(existing: dict, hints: dict) -> dict:
    merged = dict(existing)
    for key in ("class_name", "stream", "section", "semester", "academic_session", "room"):
        if not merged.get(key) and hints.get(key):
            cleaned = " ".join(str(hints[key]).split())
            if cleaned:
                merged[key] = cleaned[: (40 if key == "semester" else 80)]
    return merged


def _find_duplicate_document_id(sha256_digest: str) -> str | None:
    with database() as connection:
        row = connection.execute(
            "SELECT id FROM core.documents WHERE sha256 = %s ORDER BY uploaded_at ASC LIMIT 1",
            (sha256_digest,),
        ).fetchone()
    return row["id"] if row else None


def _save_rendered_page(
    *,
    index: int,
    image,
    pdf_page,
    document_id: str,
    storage_dir_key: str,
    metadata: dict,
    filename: str,
    sha256_digest: str,
    page_count: int,
    owner_user_id: str | None = None,
) -> dict:
    height, width = image.shape[:2]
    if height * width > MAX_IMAGE_PIXELS:
        raise HTTPException(status_code=413, detail=f"Rendered page {index + 1} exceeds the 40 megapixel limit.")
    page_id = str(uuid.uuid4())
    image_key = object_key(document_id, "pages", f"page_{index + 1:04d}.png")
    try:
        image_path_ref = save_cv_image(image_key, image, storage_root=STORAGE_ROOT)
    except Exception as error:
        raise HTTPException(status_code=500, detail=f"Could not save rendered page {index + 1}.") from error
    layout = analyze_page_layout(image, pdf_page)
    crop_path_ref = None
    crop_json = None
    crop_confidence = None
    crop_status = "not_found"
    timetable_id = None
    grid_info = None
    try:
        crop = detect_timetable_crop(image, layout["words"])
        crop_key = object_key(document_id, "crops", f"page_{index + 1:04d}.png")
        try:
            crop_path_ref = save_cv_image(crop_key, crop.image, storage_root=STORAGE_ROOT)
        except Exception as error:
            raise HTTPException(status_code=500, detail=f"Could not save page {index + 1}'s crop.") from error
        crop_json = {"x": crop.x, "y": crop.y, "width": crop.width, "height": crop.height}
        crop_confidence = crop.confidence
        crop_status = "review_required" if crop.review_required else "detected"
        try:
            grid = analyze_table_grid(crop.image)
            grid_info = {
                "row_count": grid.row_count, "column_count": grid.column_count,
                "cell_count": len(grid.cells), "width": grid.image.shape[1], "height": grid.image.shape[0],
                "column_widths": grid.column_widths, "row_heights": grid.row_heights,
            }
        except GridDetectionError:
            crop_status = "review_required"
    except CropDetectionError:
        pass

    actor = current_mcp_actor()
    with database() as connection:
        if index == 0:
            connection.execute(
                """INSERT INTO core.documents(id, owner_user_id, filename, storage_dir, sha256, page_count, created_by, updated_by)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT(id) DO NOTHING""",
                (document_id, owner_user_id, filename, storage_dir_key, sha256_digest, page_count, actor, actor),
            )
        connection.execute(
            """INSERT INTO core.pages(id, document_id, page_number, image_path, width, height,
               crop_path, crop_json, crop_confidence, crop_status, ocr_json, created_by, updated_by)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (page_id, document_id, index + 1, image_path_ref, width, height,
             crop_path_ref, json.dumps(crop_json) if crop_json else None,
             crop_confidence, crop_status, json.dumps(layout, ensure_ascii=False), actor, actor),
        )
    if crop_path_ref:
        inferred = extract_page_metadata_hints(layout.get("text", ""))
        effective_metadata = _merge_metadata_defaults(metadata, inferred)
        timetable_id = _ensure_timetable(page_id, effective_metadata, owner_user_id=owner_user_id)
    return {
        "id": page_id, "page_number": index + 1, "width": width, "height": height,
        "crop": crop_json, "crop_confidence": crop_confidence, "crop_status": crop_status,
        "grid": grid_info,
        "image_url": f"/api/pages/{page_id}/image",
        "crop_url": f"/api/pages/{page_id}/crop" if crop_path_ref else None,
        "timetable_id": timetable_id,
    }


def _latest_version(connection, timetable_id: str, source: str | None = None):
    if source:
        return connection.execute(
            "SELECT * FROM core.timetable_versions WHERE timetable_id = %s AND source = %s ORDER BY version_number DESC LIMIT 1",
            (timetable_id, source),
        ).fetchone()
    return connection.execute(
        "SELECT * FROM core.timetable_versions WHERE timetable_id = %s ORDER BY version_number DESC LIMIT 1",
        (timetable_id,),
    ).fetchone()


def _snapshot(timetable_id: str) -> dict:
    row = _get_timetable_row(timetable_id)
    metadata = parse_json_field(row["metadata_json"], {})
    with database() as connection:
        latest = _latest_version(connection, timetable_id)
        original = _latest_version(connection, timetable_id, "ai_original")
        extraction = connection.execute(
            "SELECT * FROM core.page_extractions WHERE timetable_id = %s ORDER BY id DESC LIMIT 1",
            (timetable_id,),
        ).fetchone()
    return {
        "id": timetable_id,
        "metadata": metadata,
        "page": {
            "id": row["page_id"], "document_id": row["document_id"], "document_name": row["filename"],
            "page_number": row["page_number"], "width": row["width"], "height": row["height"],
            "crop": parse_json_field(row["crop_json"]),
            "crop_confidence": row["crop_confidence"], "crop_status": row["crop_status"],
            "image_url": f"/api/pages/{row['page_id']}/image",
            "crop_url": f"/api/pages/{row['page_id']}/crop" if row["crop_path"] else None,
        },
        "table": parse_json_field(latest["table_json"]) if latest else None,
        "version": dict(latest) if latest else None,
        "original_extraction": parse_json_field(original["table_json"]) if original else None,
        "page_extraction": {
            "id": extraction["id"], "model": extraction["model"],
            "prompt_version": extraction["prompt_version"],
            "ocr": parse_json_field(extraction["ocr_json"]),
            "data": parse_json_field(extraction["extraction_json"]),
            "confidence": extraction["confidence"],
            "verification_status": extraction["verification_status"],
            "created_at": extraction["created_at"],
        } if extraction else None,
    }


@router.post(
    "/documents/upload",
    tags=["Documents"],
    summary="Upload a PDF and detect timetable pages",
    description="""Send a PDF as `multipart/form-data` using the required `file` field. Optional form fields are `class_name`, `stream`, `section`, `semester`, `academic_session`, and `room`.

The response contains a document ID and one entry per rendered page. A page may have a `timetable_id` when an automatic crop candidate was found; check `crop_status` and review uncertain crops before extracting.""",
)
async def upload_document(
    file: UploadFile = File(...),
    class_name: str | None = Form(None),
    stream: str | None = Form(None),
    section: str | None = Form(None),
    semester: str | None = Form(None),
    academic_session: str | None = Form(None),
    room: str | None = Form(None),
) -> dict:
    metadata = _metadata(class_name, stream, section, semester, academic_session, room)
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File is too large. Maximum upload size is 20 MB.")
    if not data or not is_pdf(data):
        raise HTTPException(status_code=415, detail="Upload a valid PDF to save and split its pages.")

    try:
        source_pdf = pymupdf.open(stream=data, filetype="pdf")
    except Exception as error:
        raise HTTPException(status_code=422, detail="The uploaded PDF could not be opened.") from error

    sha256_digest = hashlib.sha256(data).hexdigest()
    duplicate_of = _find_duplicate_document_id(sha256_digest)
    document_id = str(uuid.uuid4())
    owner_user_id = _current_owner_user_id()
    filename = Path(str(file.filename or "timetable.pdf").replace("\\", "/")).name or "timetable.pdf"
    page_count = source_pdf.page_count
    if source_pdf.is_encrypted:
        source_pdf.close()
        raise HTTPException(status_code=422, detail="Password-protected PDFs are not supported.")
    if not page_count:
        source_pdf.close()
        raise HTTPException(status_code=422, detail="The uploaded PDF has no pages.")
    if page_count > MAX_PDF_PAGES:
        source_pdf.close()
        raise HTTPException(status_code=413, detail=f"PDF has {page_count} pages; the current limit is {MAX_PDF_PAGES}.")

    try:
        save_bytes(object_key(document_id, "original.pdf"), data, "application/pdf", storage_root=STORAGE_ROOT)
    except Exception as error:
        source_pdf.close()
        raise HTTPException(status_code=500, detail="Could not store uploaded PDF.") from error

    page_results: list[dict] = []
    try:
        for index in range(page_count):
            pdf_page = source_pdf.load_page(index)
            image = _render_pdf_page(pdf_page, PDF_RENDER_DPI / 72)
            page_results.append(
                _save_rendered_page(
                    index=index,
                    image=image,
                    pdf_page=pdf_page,
                    document_id=document_id,
                    storage_dir_key=document_id,
                    metadata=metadata,
                    filename=filename,
                    sha256_digest=sha256_digest,
                    page_count=page_count,
                    owner_user_id=owner_user_id,
                )
            )
    except Exception:
        source_pdf.close()
        with database() as connection:
            connection.execute("DELETE FROM core.documents WHERE id = %s", (document_id,))
        delete_document_assets(document_id, storage_root=STORAGE_ROOT)
        raise
    finally:
        if not source_pdf.is_closed:
            source_pdf.close()

    return {
        "id": document_id, "filename": filename, "page_count": page_count,
        "original_pdf_stored": True, "duplicate_of": duplicate_of, "pages": page_results,
    }


@router.post(
    "/documents/upload-image",
    tags=["Documents"],
    summary="Upload an image timetable and detect its crop",
    description="Accepts a PNG, JPEG, or WebP timetable image, runs automatic crop and grid detection, and stores it in the saved timetable workflow.",
)
async def upload_image_document(
    file: UploadFile = File(...),
    class_name: str | None = Form(None),
    stream: str | None = Form(None),
    section: str | None = Form(None),
    semester: str | None = Form(None),
    academic_session: str | None = Form(None),
    room: str | None = Form(None),
) -> dict:
    metadata = _metadata(class_name, stream, section, semester, academic_session, room)
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File is too large. Maximum upload size is 20 MB.")
    if not data:
        raise HTTPException(status_code=400, detail="Choose an image first.")
    if is_pdf(data):
        raise HTTPException(status_code=415, detail="Use PDF upload for PDF documents; this endpoint expects an image.")
    try:
        image = decode_image(data)
    except CropDetectionError as error:
        raise HTTPException(status_code=415, detail=str(error)) from error
    if image.shape[0] * image.shape[1] > MAX_IMAGE_PIXELS:
        raise HTTPException(status_code=413, detail="Image dimensions are too large. Maximum is 40 megapixels.")

    sha256_digest = hashlib.sha256(data).hexdigest()
    duplicate_of = _find_duplicate_document_id(sha256_digest)
    document_id = str(uuid.uuid4())
    owner_user_id = _current_owner_user_id()
    filename = Path(str(file.filename or "timetable.png").replace("\\", "/")).name or "timetable.png"
    try:
        page_result = _save_rendered_page(
            index=0,
            image=image,
            pdf_page=None,
            document_id=document_id,
            storage_dir_key=document_id,
            metadata=metadata,
            filename=filename,
            sha256_digest=sha256_digest,
            page_count=1,
            owner_user_id=owner_user_id,
        )
    except Exception:
        with database() as connection:
            connection.execute("DELETE FROM core.documents WHERE id = %s", (document_id,))
        delete_document_assets(document_id, storage_root=STORAGE_ROOT)
        raise

    return {
        "id": document_id, "filename": filename, "page_count": 1,
        "original_pdf_stored": False, "duplicate_of": duplicate_of, "pages": [page_result],
    }


@router.delete(
    "/documents/{document_id}",
    tags=["Documents"],
    summary="Delete a stored document and its saved artifacts",
    description="Deletes the document, its pages, timetables, versions, extractions, and stored files.",
)
async def delete_document(document_id: str) -> dict:
    if not require_pg_uuid(document_id):
        raise HTTPException(status_code=404, detail="Document not found.")
    with database() as connection:
        doc = connection.execute(
            "SELECT id, filename, storage_dir FROM core.documents WHERE id = %s", (document_id,)
        ).fetchone()
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found.")
        page_row = connection.execute(
            "SELECT COUNT(*) AS count FROM core.pages WHERE document_id = %s", (document_id,)
        ).fetchone()
        page_count = int(page_row["count"]) if page_row else 0
        timetable_row = connection.execute(
            """SELECT COUNT(*) AS count FROM core.timetables t
               JOIN core.pages p ON p.id = t.page_id WHERE p.document_id = %s""",
            (document_id,),
        ).fetchone()
        timetable_count = int(timetable_row["count"]) if timetable_row else 0
        connection.execute("DELETE FROM core.documents WHERE id = %s", (document_id,))
    delete_document_assets(document_id, doc["storage_dir"], storage_root=STORAGE_ROOT)
    return {
        "deleted": True,
        "document_id": document_id,
        "filename": doc["filename"],
        "deleted_pages": page_count,
        "deleted_timetables": timetable_count,
    }


@router.delete(
    "/timetables/{timetable_id}",
    tags=["Timetables"],
    summary="Delete a timetable and its extracted versions",
    description="Deletes the timetable record, versions, faculty extractions, and resets the source page crop state.",
)
async def delete_timetable(timetable_id: str) -> dict:
    row = _get_timetable_row(timetable_id)
    with database() as connection:
        version_row = connection.execute(
            "SELECT COUNT(*) AS count FROM core.timetable_versions WHERE timetable_id = %s", (timetable_id,)
        ).fetchone()
        version_count = int(version_row["count"]) if version_row else 0
        extraction_row = connection.execute(
            "SELECT COUNT(*) AS count FROM core.page_extractions WHERE timetable_id = %s", (timetable_id,)
        ).fetchone()
        extraction_count = int(extraction_row["count"]) if extraction_row else 0
        connection.execute("DELETE FROM core.timetables WHERE id = %s", (timetable_id,))
        connection.execute(
            "UPDATE core.pages SET crop_path = NULL, crop_json = NULL, crop_confidence = NULL, crop_status = 'not_found', updated_by = %s WHERE id = %s",
            (current_mcp_actor(), row["page_id"]),
        )
    if row["crop_path"]:
        delete_object(row["crop_path"], storage_root=STORAGE_ROOT)
    return {
        "deleted": True,
        "timetable_id": timetable_id,
        "page_id": row["page_id"],
        "deleted_versions": version_count,
        "deleted_extractions": extraction_count,
    }


@router.get(
    "/documents",
    tags=["Documents"],
    summary="List stored documents",
    description="Returns stored PDF names, page counts, IDs, and upload times.",
)
async def list_documents() -> dict:
    with database() as connection:
        rows = connection.execute("SELECT id, filename, page_count, uploaded_at FROM core.documents ORDER BY uploaded_at DESC").fetchall()
    return {"documents": [dict(row) for row in rows]}


@router.get(
    "/timetables",
    tags=["Timetables"],
    summary="List timetable pages",
    description="Returns pages with saved crop candidates, metadata, crop review state, and latest verification status.",
)
async def list_timetables() -> dict:
    with database() as connection:
        rows = connection.execute(
            """SELECT t.id, t.metadata_json, d.filename, p.page_number, p.crop_status,
                      p.crop_confidence, p.id AS page_id,
                      (SELECT verification_status FROM core.timetable_versions v WHERE v.timetable_id = t.id
                       ORDER BY version_number DESC LIMIT 1) AS verification_status
               FROM core.timetables t JOIN core.pages p ON p.id = t.page_id
               JOIN core.documents d ON d.id = p.document_id
               WHERE p.crop_path IS NOT NULL ORDER BY d.uploaded_at DESC, p.page_number"""
        ).fetchall()
    return {"timetables": [
        {"id": row["id"], "metadata": parse_json_field(row["metadata_json"], {}), "document_name": row["filename"],
         "page_number": row["page_number"], "page_id": row["page_id"], "crop_status": row["crop_status"],
         "crop_confidence": row["crop_confidence"], "verification_status": row["verification_status"] or "unverified"}
        for row in rows
    ]}


@router.get(
    "/pages/{page_id}/image",
    tags=["Pages"],
    summary="Get a rendered source page",
    description="Returns the original PDF page as a PNG image. Use the page ID returned by PDF upload.",
)
async def get_page_image(page_id: str) -> Response:
    if not require_pg_uuid(page_id):
        raise HTTPException(status_code=404, detail="Page image not found.")
    with database() as connection:
        row = connection.execute("SELECT image_path FROM core.pages WHERE id = %s", (page_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Page image not found.")
    data = read_bytes(row["image_path"], storage_root=STORAGE_ROOT)
    if not data:
        raise HTTPException(status_code=404, detail="Page image not found.")
    return Response(content=data, media_type="image/png")


@router.get(
    "/pages/{page_id}/crop",
    tags=["Pages"],
    summary="Get the current timetable crop",
    description="Returns the saved crop as a PNG image. A crop may be replaced with `POST /api/pages/{page_id}/crop`.",
)
async def get_page_crop(page_id: str) -> Response:
    if not require_pg_uuid(page_id):
        raise HTTPException(status_code=404, detail="No timetable crop has been saved for this page.")
    with database() as connection:
        row = connection.execute("SELECT crop_path FROM core.pages WHERE id = %s", (page_id,)).fetchone()
    if not row or not row["crop_path"]:
        raise HTTPException(status_code=404, detail="No timetable crop has been saved for this page.")
    data = read_bytes(row["crop_path"], storage_root=STORAGE_ROOT)
    if not data:
        raise HTTPException(status_code=404, detail="No timetable crop has been saved for this page.")
    return Response(content=data, media_type="image/png")


@router.post(
    "/pages/{page_id}/crop",
    tags=["Pages"],
    summary="Save a reviewed crop",
    description="""Provide crop coordinates in source-page pixels. Coordinates must be at least 40×40 pixels and remain inside the rendered page. Optional metadata fields can update class details.

Example request body:

```json
{"x": 120, "y": 150, "width": 1200, "height": 1500, "class_name": "Year 2"}
```

The response includes the timetable ID and detected grid dimensions when available.""",
)
async def save_manual_crop(page_id: str, coordinates: CropCoordinates) -> dict:
    if not require_pg_uuid(page_id):
        raise HTTPException(status_code=404, detail="Page not found.")
    with database() as connection:
        page = connection.execute("SELECT * FROM core.pages WHERE id = %s", (page_id,)).fetchone()
    if not page:
        raise HTTPException(status_code=404, detail="Page not found.")
    x, y, width, height = coordinates.x, coordinates.y, coordinates.width, coordinates.height
    if x < 0 or y < 0 or width < 40 or height < 40 or x + width > page["width"] or y + height > page["height"]:
        raise HTTPException(status_code=422, detail="Crop coordinates must stay inside the source page and include at least 40 by 40 pixels.")
    if width * height >= page["width"] * page["height"] * 0.99:
        raise HTTPException(status_code=422, detail="Select only the timetable area, leaving some page margin outside the crop.")
    image = read_cv_image(page["image_path"], storage_root=STORAGE_ROOT)
    if image is None:
        raise HTTPException(status_code=500, detail="Could not read the saved page image.")
    cropped = image[y : y + height, x : x + width]
    crop_key = object_key(page["document_id"], "crops", f"page_{page['page_number']:04d}_manual.png")
    try:
        crop_path_ref = save_cv_image(crop_key, cropped, storage_root=STORAGE_ROOT)
    except Exception as error:
        raise HTTPException(status_code=500, detail="Could not save the manual crop.") from error
    metadata = _metadata(coordinates.class_name, coordinates.stream, coordinates.section,
                         coordinates.semester, coordinates.academic_session, coordinates.room)
    owner_user_id = _current_owner_user_id()
    actor = current_mcp_actor()
    with database() as connection:
        timetable = connection.execute("SELECT id, metadata_json FROM core.timetables WHERE page_id = %s", (page_id,)).fetchone()
        if timetable:
            timetable_id = timetable["id"]
            metadata = parse_json_field(timetable["metadata_json"], {})
            if any(getattr(coordinates, key) for key in ("class_name", "stream", "section", "semester", "academic_session", "room")):
                metadata = _metadata(coordinates.class_name, coordinates.stream, coordinates.section,
                                     coordinates.semester, coordinates.academic_session, coordinates.room)
                connection.execute("UPDATE core.timetables SET metadata_json = %s, updated_by = %s WHERE id = %s",
                                   (json.dumps(metadata), actor, timetable_id))
        else:
            timetable_id = str(uuid.uuid4())
            connection.execute("INSERT INTO core.timetables(id, page_id, owner_user_id, metadata_json, created_by, updated_by) VALUES (%s, %s, %s, %s, %s, %s)",
                               (timetable_id, page_id, owner_user_id, json.dumps(metadata), actor, actor))
        connection.execute(
            "UPDATE core.pages SET crop_path = %s, crop_json = %s, crop_confidence = 1.0, crop_status = 'manually_reviewed', updated_by = %s WHERE id = %s",
            (crop_path_ref, json.dumps({"x": x, "y": y, "width": width, "height": height}), actor, page_id),
        )
    try:
        grid = analyze_table_grid(cropped)
        grid_info = {"row_count": grid.row_count, "column_count": grid.column_count,
                     "cell_count": len(grid.cells), "width": grid.image.shape[1], "height": grid.image.shape[0],
                     "column_widths": grid.column_widths, "row_heights": grid.row_heights}
    except GridDetectionError:
        grid_info = None
    return {"timetable_id": timetable_id, "crop": {"x": x, "y": y, "width": width, "height": height},
            "crop_confidence": 1.0, "crop_status": "manually_reviewed", "crop_url": f"/api/pages/{page_id}/crop",
            "metadata": metadata, "grid": grid_info}


@router.get(
    "/timetables/{timetable_id}",
    tags=["Timetables"],
    summary="Get a timetable and its history",
    description="Returns metadata, source-page details, the latest table version, original AI extraction, and latest faculty extraction.",
)
async def get_timetable(timetable_id: str) -> dict:
    return _snapshot(timetable_id)


@router.post(
    "/timetables/{timetable_id}/extract",
    tags=["Timetables"],
    summary="Extract a saved timetable",
    description="Runs the saved crop through grid detection and the configured Ollama vision model. Stores an `ai_original` version; manual corrections remain separate.",
)
async def extract_timetable(timetable_id: str) -> dict:
    row = _get_timetable_row(timetable_id)
    if not row["crop_path"]:
        raise HTTPException(status_code=422, detail="This page needs a timetable crop before extraction.")
    image = read_cv_image(row["crop_path"], storage_root=STORAGE_ROOT)
    if image is None:
        raise HTTPException(status_code=500, detail="Could not read the saved timetable crop.")
    ocr_layout = parse_json_field(row["ocr_json"])
    crop_box = parse_json_field(row["crop_json"])
    auth_info = current_mcp_auth_info.get() or {}
    try:
        table, warnings, confidence = await extract_table_from_crop(
            image,
            parse_json_field(row["metadata_json"], {}),
            ocr_layout=ocr_layout,
            crop_box=crop_box,
            document_id=str(row["document_id"]) if row.get("document_id") else None,
            user_id=auth_info.get("user_id"),
        )
    except (GridDetectionError, TableValidationError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except ProviderError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error
    actor = current_mcp_actor()
    with database() as connection:
        next_version_row = connection.execute(
            "SELECT COALESCE(MAX(version_number), 0) + 1 AS next FROM core.timetable_versions WHERE timetable_id = %s",
            (timetable_id,),
        ).fetchone()
        version_number = int(next_version_row["next"]) if next_version_row else 1
        connection.execute(
            """INSERT INTO core.timetable_versions(timetable_id, version_number, source, verification_status, confidence, table_json, created_by, updated_by)
               VALUES (%s, %s, 'ai_original', 'unverified', %s, %s, %s, %s)""",
            (timetable_id, version_number, confidence, json.dumps(table, ensure_ascii=False), actor, actor),
        )
    sync_timetable_schedule(timetable_id)
    return {"table": table, "original_extraction": table, "version": version_number,
            "verification_status": "unverified", "confidence": confidence,
            "validation": {"valid": True, "errors": [], "warnings": warnings}}


@router.put(
    "/timetables/{timetable_id}",
    tags=["Timetables"],
    summary="Save timetable corrections",
    description="""Save a corrected version while retaining the original AI extraction. Send `table` and optionally `metadata`.

Example request body:

```json
{"table": {"row_count": 1, "column_count": 1, "cells": [{"row": 0, "column": 0, "text": "Mathematics"}]}, "metadata": {"class_name": "Year 2"}}
```""",
)
async def save_corrected_timetable(timetable_id: str, payload: dict = Body(...)) -> dict:
    timetable_row = _get_timetable_row(timetable_id)
    metadata = _metadata_from_payload(payload.get("metadata"), parse_json_field(timetable_row["metadata_json"], {}))
    raw = payload.get("table", payload)
    try:
        checked, warnings = validate_and_complete_table(raw)
    except TableValidationError as error:
        raise HTTPException(status_code=422, detail={"message": error.message, "errors": error.errors}) from error
    checked.update(metadata)
    actor = current_mcp_actor()
    with database() as connection:
        connection.execute("UPDATE core.timetables SET metadata_json = %s, updated_by = %s WHERE id = %s", (json.dumps(metadata), actor, timetable_id))
        previous = _latest_version(connection, timetable_id)
        version_number = (previous["version_number"] if previous else 0) + 1
        connection.execute(
            """INSERT INTO core.timetable_versions(timetable_id, version_number, source, verification_status, confidence, table_json, created_by, updated_by)
               VALUES (%s, %s, 'corrected', 'reviewed', %s, %s, %s, %s)""",
            (timetable_id, version_number, previous["confidence"] if previous else None,
             json.dumps(checked, ensure_ascii=False), actor, actor),
        )
        connection.execute(
            "INSERT INTO core.verification_log(timetable_id, item_type, status, details_json, created_by, updated_by) VALUES (%s, 'timetable', 'reviewed', %s, %s, %s)",
            (timetable_id, json.dumps({"version": version_number}), actor, actor),
        )
    sync_timetable_schedule(timetable_id)
    return {"table": checked, "version": version_number, "verification_status": "reviewed", "warnings": warnings}


@router.post(
    "/timetables/{timetable_id}/approve",
    tags=["Timetables"],
    summary="Approve a timetable",
    description="Creates an approved version from the latest saved table. Optionally send a `table` and/or `metadata` to approve edits that have not yet been saved as corrections.",
)
async def approve_timetable(timetable_id: str, payload: dict | None = Body(default=None)) -> dict:
    timetable_row = _get_timetable_row(timetable_id)
    metadata = _metadata_from_payload(payload.get("metadata") if payload else None,
                                      parse_json_field(timetable_row["metadata_json"], {}))
    with database() as connection:
        previous = _latest_version(connection, timetable_id)
        if not previous and not (payload and payload.get("table")):
            raise HTTPException(status_code=422, detail="Extract or save a timetable before approving it.")
        if payload and payload.get("table"):
            raw = payload["table"]
        else:
            assert previous is not None
            raw = parse_json_field(previous["table_json"])
        try:
            checked, warnings = validate_and_complete_table(raw)
        except TableValidationError as error:
            raise HTTPException(status_code=422, detail={"message": error.message, "errors": error.errors}) from error
        checked.update(metadata)
        version_number = (previous["version_number"] if previous else 0) + 1
        actor = current_mcp_actor()
        connection.execute("UPDATE core.timetables SET metadata_json = %s, updated_by = %s WHERE id = %s", (json.dumps(metadata), actor, timetable_id))
        connection.execute(
            """INSERT INTO core.timetable_versions(timetable_id, version_number, source, verification_status, confidence, table_json, created_by, updated_by)
               VALUES (%s, %s, 'approved', 'approved', %s, %s, %s, %s)""",
            (timetable_id, version_number, previous["confidence"] if previous else None,
             json.dumps(checked, ensure_ascii=False), actor, actor),
        )
        connection.execute(
            "INSERT INTO core.verification_log(timetable_id, item_type, status, details_json, created_by, updated_by) VALUES (%s, 'timetable', 'approved', %s, %s, %s)",
            (timetable_id, json.dumps({"version": version_number}), actor, actor),
        )
    sync_timetable_schedule(timetable_id)
    return {"table": checked, "version": version_number, "verification_status": "approved", "warnings": warnings}


@router.post(
    "/timetables/{timetable_id}/analyze-page",
    tags=["Timetables"],
    summary="Analyze faculty from the source page",
    description="Analyzes the complete original PDF page, not the timetable crop, for faculty names and abbreviations. Stores the result as an unverified page extraction.",
)
async def analyze_original_page(timetable_id: str) -> dict:
    row = _get_timetable_row(timetable_id)
    image = read_cv_image(row["image_path"], storage_root=STORAGE_ROOT)
    if image is None:
        raise HTTPException(status_code=500, detail="Could not read the original source page.")
    pdf_bytes = read_bytes(object_key(row["document_id"], "original.pdf"), storage_root=STORAGE_ROOT)
    ocr_layout = None
    stored_layout = parse_json_field(row["ocr_json"])
    if isinstance(stored_layout, dict) and isinstance(stored_layout.get("layout"), dict):
        ocr_layout = stored_layout
    crop_box = parse_json_field(row["crop_json"])
    deterministic = extract_legend_from_page(image, ocr_layout, crop_box)
    auth_info = current_mcp_auth_info.get() or {}
    source_page_bytes: bytes | None = None
    try:
        if ocr_layout is None:
            if pdf_bytes:
                with pymupdf.open(stream=pdf_bytes, filetype="pdf") as document:
                    pdf_page = document.load_page(row["page_number"] - 1)
                    ocr_layout = analyze_page_layout(image, pdf_page)
                    single_doc = pymupdf.open()
                    single_doc.insert_pdf(document, from_page=row["page_number"] - 1, to_page=row["page_number"] - 1)
                    source_page_bytes = single_doc.tobytes()
                    single_doc.close()
            else:
                ocr_layout = analyze_page_layout(image, None)
            deterministic = extract_legend_from_page(image, ocr_layout, crop_box)
        elif pdf_bytes:
            try:
                with pymupdf.open(stream=pdf_bytes, filetype="pdf") as document:
                    single_doc = pymupdf.open()
                    single_doc.insert_pdf(document, from_page=row["page_number"] - 1, to_page=row["page_number"] - 1)
                    source_page_bytes = single_doc.tobytes()
                    single_doc.close()
            except Exception:
                source_page_bytes = None
        raw = await extract_page_entities(
            image,
            ocr_layout,
            document_id=str(row["document_id"]) if row.get("document_id") else None,
            user_id=auth_info.get("user_id"),
            source_document_bytes=source_page_bytes,
        )
        ai_extraction = normalize_page_extraction(raw)
        extraction = merge_page_extractions(ai_extraction, deterministic)
    except ProviderError as error:
        if deterministic["faculty"] or deterministic["subjects"]:
            extraction = deterministic
        else:
            raise HTTPException(status_code=502, detail=str(error)) from error
    except ValueError as error:
        if deterministic["faculty"] or deterministic["subjects"]:
            extraction = deterministic
        else:
            raise HTTPException(status_code=502, detail=f"The page extraction could not be validated: {error}") from error
    confidence_values = [
        item["confidence"]
        for key in ("faculty", "subjects", "relationships")
        for item in extraction[key]
    ]
    confidence = round(sum(confidence_values) / len(confidence_values), 3) if confidence_values else None
    existing_metadata = parse_json_field(row["metadata_json"], {})
    if extraction["page_details"]:
        existing_metadata = _merge_metadata_defaults(existing_metadata, extraction["page_details"][0])
    actor = current_mcp_actor()
    model_name = active_extraction_model_label()
    with database() as connection:
        connection.execute(
            "UPDATE core.timetables SET metadata_json = %s, updated_by = %s WHERE id = %s",
            (json.dumps(existing_metadata, ensure_ascii=False), actor, timetable_id),
        )
        connection.execute(
            """INSERT INTO core.page_extractions(timetable_id, model, prompt_version, ocr_json, extraction_json,
               confidence, verification_status, created_by, updated_by) VALUES (%s, %s, 'full-page-v2', %s, %s, %s, 'unverified', %s, %s)""",
            (timetable_id, model_name, json.dumps(ocr_layout, ensure_ascii=False),
             json.dumps(extraction, ensure_ascii=False), confidence, actor, actor),
        )
        connection.execute(
            "INSERT INTO core.verification_log(timetable_id, item_type, status, details_json, created_by, updated_by) VALUES (%s, 'page_extraction', 'unverified', %s, %s, %s)",
            (timetable_id, json.dumps({"model": model_name, "ocr_source": (ocr_layout or {}).get("source")}), actor, actor),
        )
    sync_timetable_schedule(timetable_id)
    return {"data": extraction, "confidence": confidence, "verification_status": "unverified",
            "model": model_name, "prompt_version": "full-page-v2",
            "metadata": existing_metadata, "source_page": row["page_number"], "ocr": ocr_layout}


@router.post(
    "/timetables/{timetable_id}/page-extraction/verify",
    tags=["Timetables"],
    summary="Verify faculty extraction",
    description="Set `verification_status` to `verified` or `needs_review`. An optional `data` object can contain the reviewed page extraction.",
)
async def verify_page_extraction(timetable_id: str, payload: dict = Body(...)) -> dict:
    timetable_row = _get_timetable_row(timetable_id)
    status = payload.get("verification_status")
    if status not in {"verified", "needs_review"}:
        raise HTTPException(status_code=422, detail="verification_status must be 'verified' or 'needs_review'.")
    existing_metadata = parse_json_field(timetable_row["metadata_json"], {})
    with database() as connection:
        previous = connection.execute(
            "SELECT * FROM core.page_extractions WHERE timetable_id = %s ORDER BY id DESC LIMIT 1", (timetable_id,)
        ).fetchone()
        if not previous:
            raise HTTPException(status_code=422, detail="Analyze the original page before verifying its values.")
        extraction = parse_json_field(previous["extraction_json"], {})
        if payload.get("data") is not None:
            try:
                extraction = normalize_page_extraction(payload["data"])
            except ValueError as error:
                raise HTTPException(status_code=422, detail=str(error)) from error
        for key in ("subjects", "faculty", "relationships", "page_details"):
            for item in extraction[key]:
                item["verification_status"] = status
        actor = current_mcp_actor()
        if status == "verified" and extraction["page_details"]:
            existing_metadata = _merge_metadata_defaults(existing_metadata, extraction["page_details"][0])
            connection.execute(
                "UPDATE core.timetables SET metadata_json = %s, updated_by = %s WHERE id = %s",
                (json.dumps(existing_metadata, ensure_ascii=False), actor, timetable_id),
            )
        connection.execute(
            """INSERT INTO core.page_extractions(timetable_id, model, prompt_version, ocr_json, extraction_json,
               confidence, verification_status, created_by, updated_by) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (timetable_id, previous["model"], previous["prompt_version"],
             previous["ocr_json"] if isinstance(previous["ocr_json"], str) else json.dumps(previous["ocr_json"], ensure_ascii=False),
             json.dumps(extraction, ensure_ascii=False), previous["confidence"], status, actor, actor),
        )
        connection.execute(
            "INSERT INTO core.verification_log(timetable_id, item_type, status, details_json, created_by, updated_by) VALUES (%s, 'page_extraction', %s, %s, %s, %s)",
            (timetable_id, status, json.dumps({"extraction_id": previous["id"]}), actor, actor),
        )
    sync_timetable_schedule(timetable_id)
    return {"data": extraction, "verification_status": status, "metadata": existing_metadata}
