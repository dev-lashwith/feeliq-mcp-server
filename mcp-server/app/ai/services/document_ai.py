from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
import re
import time
from typing import Any
import uuid

import cv2
import numpy as np

from ...core import config as core_config
from ...vision import ollama_client as legacy_vision
from ...vision.grid import GridCell
from ...vision.ollama_client import (
    EXTRACTION_PROMPT,
    PAGE_EXTRACTION_SCHEMA,
    OllamaError,
    _build_cell_sheet,
    _cell_crop,
    _normalize_cell_text,
    _parse_faculty_response,
)
from ...vision.page_analysis import format_ocr_lines, normalize_page_extraction
from ..core.registry import ModelRecord, ProviderRecord, RegistrySnapshot, get_ai_registry
from ..core.router import get_ai_router
from ..core.routing_policy import RouteCandidate
from ..guardrails.cost_guard import CostGuard
from ..guardrails.input_guard import InputGuard
from ..guardrails.model_guard import ModelGuard
from ..guardrails.privacy_guard import PrivacyGuard
from ..providers.base import ProviderError, StandardizedRequest
from ..providers.factory import build_provider
from .fallback_manager import _NON_RETRYABLE_FAILURE_KINDS, _resolve_pii_mode
from .model_selection import get_ai_execution_service
from .usage_tracker import record_failure, record_usage


_CLOUD_BATCH_SIZE = 6
_CLOUD_PAGE_MAX_SIDE = 1280


def _build_provider_for_record(
    record: ProviderRecord,
    *,
    decrypted_key: str = "",
) -> Any:
    """Instantiate an AIProvider adapter for `record` (patched cleanly in unit tests)."""
    return build_provider(record, decrypted_key=decrypted_key)


def _decode_png_bytes(raw: bytes) -> np.ndarray | None:
    arr = np.frombuffer(raw, dtype=np.uint8)
    if arr.size == 0:
        return None
    return cv2.imdecode(arr, cv2.IMREAD_COLOR)


def _encode_png_bytes(image: np.ndarray) -> bytes:
    ok, encoded = cv2.imencode(".png", image)
    if not ok:
        raise ProviderError("Could not encode image as PNG.", failure_kind="invalid_response")
    return encoded.tobytes()


def _encode_page_image(image: np.ndarray, *, is_cloud: bool) -> tuple[np.ndarray, bytes]:
    page_img = image
    if is_cloud:
        height, width = image.shape[:2]
        max_side = max(height, width)
        if max_side > _CLOUD_PAGE_MAX_SIDE:
            scale = float(_CLOUD_PAGE_MAX_SIDE) / float(max_side)
            page_img = cv2.resize(
                image,
                (max(1, int(width * scale)), max(1, int(height * scale))),
                interpolation=cv2.INTER_AREA,
            )
        ok, encoded = cv2.imencode(".jpg", page_img, [cv2.IMWRITE_JPEG_QUALITY, 85])
    else:
        ok, encoded = cv2.imencode(".png", page_img)
    if not ok:
        raise ProviderError(
            "Could not encode the original page for whole-page analysis.",
            failure_kind="invalid_response",
        )
    return page_img, encoded.tobytes()


def _parse_batch_entries(raw: str, expected_ids: set[int]) -> dict[int, str]:
    candidate = re.sub(r"<think>.*?</think>", "", (raw or "").strip(), flags=re.DOTALL).strip()
    candidate = re.sub(r"^```(?:json)?\s*|\s*```$", "", candidate, flags=re.IGNORECASE).strip()
    parsed: Any = None
    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError:
        for idx, ch in enumerate(candidate):
            if ch in "{[":
                try:
                    parsed, _ = json.JSONDecoder().raw_decode(candidate[idx:])
                    break
                except json.JSONDecodeError:
                    continue

    items: list[Any] = []
    if isinstance(parsed, dict):
        for key in ("cells", "items", "texts"):
            if isinstance(parsed.get(key), list):
                items = parsed[key]
                break
    elif isinstance(parsed, list):
        items = parsed

    out: dict[int, str] = {}
    for entry in items:
        if not isinstance(entry, dict) or "id" not in entry:
            continue
        try:
            cid = int(entry["id"])
        except (TypeError, ValueError):
            continue
        if cid in expected_ids:
            out[cid] = _normalize_cell_text(str(entry.get("text") or ""))
    return out


def _parse_single_cell_response(raw: str, cell_id: int) -> str:
    batch_map = _parse_batch_entries(raw, {cell_id})
    if cell_id in batch_map:
        return batch_map[cell_id]

    cleaned = re.sub(r"<think>.*?</think>", "", (raw or "").strip(), flags=re.DOTALL).strip()
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE).strip()
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict) and "text" in parsed:
            return _normalize_cell_text(str(parsed.get("text") or ""))
    except ValueError:
        pass
    return _normalize_cell_text(cleaned)


def _extract_single_cell_sync(
    cell_id: int,
    cell_bytes: bytes,
    *,
    ocr_layout: dict[str, Any] | None = None,
    document_id: str | None = None,
    user_id: str | None = None,
) -> str:
    service = get_ai_execution_service()
    cell_arr = _decode_png_bytes(cell_bytes)
    prompt = (
        f"{EXTRACTION_PROMPT}\n"
        f'Return strict JSON matching: {{"cells": [{{"id": {cell_id}, "text": "..."}}]}} '
        f'(use "" if blank or unclear).'
    )
    request = StandardizedRequest(
        task_type="table_extraction",
        prompt=prompt,
        images=[cell_bytes],
        image_arrays=[cell_arr] if cell_arr is not None else None,
        ocr_layout=ocr_layout,
        response_format={"type": "json_object"},
        max_tokens=512,
        temperature=0.0,
    )
    response = service.execute(
        request,
        document_id=document_id,
        user_id=user_id,
        expected_ids={cell_id},
    )
    return _parse_single_cell_response(response.text, cell_id)


def _extract_batch_sync(
    batch: list[tuple[int, bytes]],
    *,
    ocr_layout: dict[str, Any] | None = None,
    document_id: str | None = None,
    user_id: str | None = None,
) -> dict[int, str]:
    try:
        sheet_bytes = _build_cell_sheet(batch)
    except OllamaError as err:
        raise ProviderError(str(err), failure_kind="invalid_response") from err

    sheet_arr = _decode_png_bytes(sheet_bytes)
    expected_ids = [cid for cid, _ in batch]
    expected_set = set(expected_ids)
    prompt = (
        "This image contains timetable cells inside bordered boxes labeled with headers like ID=0, ID=1, etc.\n"
        f"For each cell ID in {expected_ids}, transcribe the exact text inside that cell box "
        "(do NOT include the ID=... header label). Preserve punctuation and use \\n for line breaks inside a cell. "
        'If blank or unclear, use an empty string "".\n'
        'Return strict JSON matching: {"cells": [{"id": 0, "text": "..."}]}'
    )
    request = StandardizedRequest(
        task_type="table_extraction",
        prompt=prompt,
        images=[sheet_bytes],
        image_arrays=[sheet_arr] if sheet_arr is not None else None,
        ocr_layout=ocr_layout,
        response_format={"type": "json_object"},
        max_tokens=512,
        temperature=0.0,
    )
    response = get_ai_execution_service().execute(
        request,
        document_id=document_id,
        user_id=user_id,
        expected_ids=expected_set,
    )
    parsed = _parse_batch_entries(response.text, expected_set)
    for cid, cell_bytes in batch:
        if cid not in parsed:
            parsed[cid] = _extract_single_cell_sync(
                cid,
                cell_bytes,
                ocr_layout=ocr_layout,
                document_id=document_id,
                user_id=user_id,
            )
    return parsed


def _extract_cell_texts_sync(
    image: np.ndarray,
    cells: list[GridCell],
    prefilled_texts: dict[int, str] | None = None,
    *,
    ocr_layout: dict[str, Any] | None = None,
    document_id: str | None = None,
    user_id: str | None = None,
) -> str:
    prefilled = prefilled_texts or {}
    visible_cells: list[tuple[int, bytes]] = []
    texts: dict[int, str] = {}

    for cell_id, cell in enumerate(cells):
        if cell_id in prefilled:
            texts[cell_id] = prefilled[cell_id]
            continue
        cell_image, visible_text = _cell_crop(image, cell)
        if visible_text:
            visible_cells.append((cell_id, cell_image))
        else:
            texts[cell_id] = ""

    visible_ids = [cid for cid, _ in visible_cells]
    if not visible_cells:
        return json.dumps(
            {
                "texts": [{"id": cid, "text": texts[cid]} for cid in sorted(texts)],
                "visible_ids": visible_ids,
            },
            ensure_ascii=False,
        )

    probe_req = StandardizedRequest(
        task_type="table_extraction",
        prompt="Transcribe timetable cells.",
        images=[visible_cells[0][1]],
    )
    candidates = get_ai_router().plan_candidates(probe_req)
    top_candidate = candidates[0] if candidates else None
    is_cloud = top_candidate is not None and top_candidate.provider.category == "cloud"
    raw_concurrency = (
        (top_candidate.provider.settings_json or {}).get("concurrency")
        if top_candidate is not None
        else None
    )
    concurrency = max(1, int(raw_concurrency)) if raw_concurrency is not None else (1 if is_cloud else 4)

    if is_cloud and len(visible_cells) > 1:
        batches = [
            visible_cells[idx : idx + _CLOUD_BATCH_SIZE]
            for idx in range(0, len(visible_cells), _CLOUD_BATCH_SIZE)
        ]
        if concurrency > 1 and len(batches) > 1:
            with ThreadPoolExecutor(max_workers=min(concurrency, len(batches))) as executor:
                for batch_map in executor.map(
                    lambda item: _extract_batch_sync(
                        item,
                        ocr_layout=ocr_layout,
                        document_id=document_id,
                        user_id=user_id,
                    ),
                    batches,
                ):
                    texts.update(batch_map)
        else:
            for batch in batches:
                texts.update(
                    _extract_batch_sync(
                        batch,
                        ocr_layout=ocr_layout,
                        document_id=document_id,
                        user_id=user_id,
                    )
                )
    else:
        def _run_one(item: tuple[int, bytes]) -> tuple[int, str]:
            cid, cell_bytes = item
            return cid, _extract_single_cell_sync(
                cid,
                cell_bytes,
                ocr_layout=ocr_layout,
                document_id=document_id,
                user_id=user_id,
            )

        if concurrency > 1 and len(visible_cells) > 1:
            with ThreadPoolExecutor(max_workers=min(concurrency, len(visible_cells))) as executor:
                for cid, content in executor.map(_run_one, visible_cells):
                    texts[cid] = content
        else:
            for cid, content in map(_run_one, visible_cells):
                texts[cid] = content

    result = {
        "texts": [{"id": cid, "text": texts[cid]} for cid in sorted(texts)],
        "visible_ids": visible_ids,
    }
    return json.dumps(result, ensure_ascii=False)


async def extract_cell_texts(
    image: np.ndarray,
    cells: list[GridCell],
    prefilled_texts: dict[int, str] | None = None,
    *,
    ocr_layout: dict[str, Any] | None = None,
    document_id: str | None = None,
    user_id: str | None = None,
) -> str:
    """Transcribe non-blank timetable cells via AI Core with batching and prefill support."""
    if legacy_vision._call_ollama is not legacy_vision._DEFAULT_CALL_OLLAMA:
        return await asyncio.to_thread(legacy_vision._transcribe_cells, image, cells, prefilled_texts)
    return await asyncio.to_thread(
        _extract_cell_texts_sync,
        image,
        cells,
        prefilled_texts,
        ocr_layout=ocr_layout,
        document_id=document_id,
        user_id=user_id,
    )


def _is_sarvam_document_parse_candidate(
    candidate: RouteCandidate,
    snapshot: RegistrySnapshot,
) -> bool:
    if candidate.provider.provider_type != "sarvam":
        return False
    cfg = candidate.provider.settings_json or {}
    if cfg.get("document_parse") is False or cfg.get("enable_document_parse") is False:
        return False
    if candidate.model is not None:
        return bool(
            candidate.model.capabilities.get("pdf")
            or candidate.model.capabilities.get("ocr")
        )
    if (candidate.model_id or "").strip() == "sarvam-document-intelligence":
        return True
    provider_models = snapshot.models_by_provider.get(candidate.provider.id, [])
    return any(
        m.is_enabled and (m.capabilities.get("pdf") or m.capabilities.get("ocr"))
        for m in provider_models
    )


def _stage1_estimated_cost(model: ModelRecord | None) -> float | None:
    if model is None:
        return None
    raw = (model.pricing or {}).get("estimated_request_cost_usd")
    if raw is None:
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _build_page_evidence(ocr_layout: dict[str, Any] | None) -> dict[str, Any]:
    layout = ocr_layout if isinstance(ocr_layout, dict) else {}
    return {
        "ocr_source": layout.get("source"),
        "ocr_lines": format_ocr_lines(layout),
        "layout": layout.get("layout", {}),
    }


def _execute_sarvam_composite_pipeline(
    image: np.ndarray,
    ocr_layout: dict[str, Any],
    candidate: RouteCandidate,
    snapshot: RegistrySnapshot,
    *,
    shared_request_id: str,
    document_id: str | None = None,
    user_id: str | None = None,
    source_document_bytes: bytes | None = None,
) -> dict[str, Any]:
    """Stage 1: Sarvam Document Intelligence parse -> Stage 2: JSON structuring LLM."""
    png_bytes = _encode_png_bytes(image)
    stage1_raw_req = StandardizedRequest(
        task_type="document",
        prompt="Parse source timetable document into Markdown.",
        images=[png_bytes],
        image_arrays=[image],
        ocr_layout=ocr_layout,
        extra={"file_bytes": source_document_bytes} if source_document_bytes else {},
    )

    pii_mode = _resolve_pii_mode(snapshot, "document")
    pii_redacted_count = 0
    started = time.perf_counter()

    try:
        InputGuard.validate(stage1_raw_req, snapshot)
        ModelGuard.assert_eligible(
            candidate.provider,
            candidate.model,
            "document",
            snapshot,
            required_capabilities={"ocr"},
        )
        PrivacyGuard.assert_provider_privacy(candidate.provider, candidate.model, snapshot.settings)
        sanitized_stage1_req, pii_redacted_count = PrivacyGuard.sanitize_for_provider(
            stage1_raw_req,
            candidate.provider,
            pii_mode,
        )
        CostGuard.assert_within_budget(
            candidate.provider,
            candidate.model,
            snapshot,
            is_free_route=candidate.is_free_tier,
            request=sanitized_stage1_req,
        )

        if source_document_bytes and pii_redacted_count == 0:
            parse_bytes = source_document_bytes
            is_pdf_bytes = source_document_bytes.lstrip().startswith(b"%PDF")
            mime_type = "application/pdf" if is_pdf_bytes else "image/png"
            filename = "page.pdf" if is_pdf_bytes else "page.png"
        else:
            has_masked_image = bool(sanitized_stage1_req.images and sanitized_stage1_req.images[0])
            if pii_redacted_count > 0 and source_document_bytes and not has_masked_image:
                raise ProviderError(
                    "Sensitive PII detected in OCR text without visual bounding boxes; refusing unmasked cloud image transmission",
                    failure_kind="privacy_rejected",
                    provider_type=candidate.provider.provider_type,
                )
            parse_bytes = sanitized_stage1_req.images[0] if has_masked_image else png_bytes
            mime_type = "image/png"
            filename = "page.png"

        max_retries = max(0, int(candidate.max_retries))
        parsed_doc: dict[str, Any] = {}
        markdown = ""
        for retry_idx in range(max_retries + 1):
            try:
                adapter = _build_provider_for_record(
                    candidate.provider,
                    decrypted_key=candidate.provider.decrypt_api_key(),
                )
                parsed_doc = adapter.parse_document(parse_bytes, mime_type=mime_type, filename=filename)
                markdown = str(parsed_doc.get("markdown") or "").strip()
                if not markdown:
                    raise ProviderError(
                        "Sarvam document parse returned empty markdown.",
                        failure_kind="invalid_response",
                        provider_type=candidate.provider.provider_type,
                    )
                break
            except ProviderError as call_err:
                if call_err.failure_kind in _NON_RETRYABLE_FAILURE_KINDS or retry_idx >= max_retries:
                    raise
                record_failure(
                    candidate.provider.id,
                    candidate.model_id,
                    "document",
                    call_err.failure_kind,
                    str(call_err),
                )
                if call_err.retry_after_seconds is not None and call_err.retry_after_seconds > 0:
                    delay = min(float(call_err.retry_after_seconds), 30.0)
                else:
                    delay = min(16.0, 0.5 * (2**retry_idx))
                time.sleep(delay)
    except ProviderError as err:
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        record_failure(
            candidate.provider.id,
            candidate.model_id,
            "document",
            err.failure_kind,
            str(err),
        )
        record_usage(
            request_id=shared_request_id,
            task_type="document",
            category_requested="auto",
            provider=candidate.provider,
            model=candidate.model,
            requested_model=candidate.model_id,
            resolved_model="",
            is_free=candidate.is_free_tier,
            fallback_used=False,
            attempts=1,
            latency_ms=elapsed_ms,
            success=False,
            error_code=err.failure_kind,
            error_message=str(err),
            privacy_verified=(err.failure_kind != "privacy_rejected"),
            pii_redacted_count=pii_redacted_count,
            document_id=document_id,
            user_id=user_id,
        )
        raise

    stage1_latency_ms = int((time.perf_counter() - started) * 1000)
    record_usage(
        request_id=shared_request_id,
        task_type="document",
        category_requested="auto",
        provider=candidate.provider,
        model=candidate.model,
        requested_model=candidate.model_id,
        resolved_model=candidate.model_id,
        is_free=candidate.is_free_tier,
        fallback_used=False,
        attempts=1,
        latency_ms=stage1_latency_ms,
        success=True,
        privacy_verified=True,
        pii_redacted_count=pii_redacted_count,
        document_id=document_id,
        user_id=user_id,
        estimated_cost_usd=_stage1_estimated_cost(candidate.model),
    )

    sanitized_ocr_layout = (
        sanitized_stage1_req.ocr_layout
        if isinstance(sanitized_stage1_req.ocr_layout, dict)
        else ocr_layout
    )
    evidence = _build_page_evidence(sanitized_ocr_layout)
    structuring_prompt = (
        "Structure the parsed timetable page Markdown below into strict JSON with keys: "
        "`faculty`, `subjects`, `relationships`, `page_details`.\n"
        "1. `page_details`: header/footer details (department, class_name, stream, section, semester, academic_session, room, class_teacher).\n"
        "2. `subjects`: every course/subject in the legend/table (name, code, short timetable abbreviation if visible).\n"
        "3. `faculty`: every distinct instructor/faculty member (name and abbreviation if given; leave unknown field empty).\n"
        "4. `relationships`: subject-to-faculty assignments linking subject_code, subject_name, subject_abbreviation, "
        "faculty_name, faculty_abbreviation, lab batch (e.g. A1/A2/A3), and room if shown.\n"
        "Return EVERY distinct subject, faculty member, and batch relationship with confidence from 0 to 1 "
        "and a short verbatim evidence snippet.\n\n"
        f"Parsed document Markdown:\n{markdown}\n\n"
        f"Supporting OCR and layout evidence:\n{json.dumps(evidence, ensure_ascii=False)}"
    )
    stage2_req = StandardizedRequest(
        task_type="text",
        prompt=structuring_prompt,
        ocr_layout=sanitized_ocr_layout,
        response_format={
            "type": "json_schema",
            "json_schema": {
                "name": "timetable_page_extraction",
                "strict": True,
                "schema": PAGE_EXTRACTION_SCHEMA,
            },
        },
        max_tokens=2048,
        temperature=0.0,
        validation_task_type="document",
        required_capabilities={"text", "json_output"},
    )

    stage2_response = get_ai_execution_service().execute(
        stage2_req,
        document_id=document_id,
        user_id=user_id,
        request_id=shared_request_id,
    )

    try:
        parsed = _parse_faculty_response(stage2_response.text)
    except OllamaError as err:
        raise ProviderError(
            str(err),
            failure_kind="invalid_response",
            provider_type=stage2_response.provider_type,
        ) from err
    return normalize_page_extraction(parsed)


def _extract_page_entities_sync(
    image: np.ndarray,
    ocr_layout: dict[str, Any],
    *,
    document_id: str | None = None,
    user_id: str | None = None,
    source_document_bytes: bytes | None = None,
) -> dict[str, Any]:
    shared_request_id = str(uuid.uuid4())
    snapshot = get_ai_registry().get_snapshot()
    probe_png = _encode_png_bytes(image)
    probe_req = StandardizedRequest(
        task_type="document",
        prompt="Analyze original timetable page.",
        images=[probe_png],
        image_arrays=[image],
        ocr_layout=ocr_layout,
    )
    candidates = get_ai_router().plan_candidates(probe_req, snapshot=snapshot)
    budget_halt = False
    last_sarvam_error: ProviderError | None = None
    fallback_used = False
    idx = 0
    while idx < len(candidates):
        cand = candidates[idx]
        if budget_halt and not cand.is_free_tier:
            idx += 1
            continue
        if not _is_sarvam_document_parse_candidate(cand, snapshot):
            break
        try:
            return _execute_sarvam_composite_pipeline(
                image,
                ocr_layout,
                cand,
                snapshot,
                shared_request_id=shared_request_id,
                document_id=document_id,
                user_id=user_id,
                source_document_bytes=source_document_bytes,
            )
        except ProviderError as err:
            if err.failure_kind == "privacy_rejected":
                raise
            last_sarvam_error = err
            fallback_used = True
            if err.failure_kind == "budget_exceeded" and not cand.is_free_tier:
                budget_halt = True
            idx += 1

    remaining_candidates = [
        cand
        for cand in candidates[idx:]
        if not (budget_halt and not cand.is_free_tier)
    ]
    if last_sarvam_error is not None and not remaining_candidates:
        raise last_sarvam_error

    active_candidates = remaining_candidates if fallback_used else candidates
    is_cloud = bool(active_candidates) and active_candidates[0].provider.category == "cloud"
    page_img, encoded_bytes = _encode_page_image(image, is_cloud=is_cloud)
    evidence = _build_page_evidence(ocr_layout)
    prompt = (
        "Analyze the complete original source timetable page and extract structured legend and header metadata:\n"
        "1. `page_details`: header/footer details (department, class_name, stream, section, semester, academic_session, room, class_teacher).\n"
        "2. `subjects`: every course/subject in the legend/table (name, code, short timetable abbreviation if visible).\n"
        "3. `faculty`: every distinct instructor/faculty member (name and abbreviation if given; leave unknown field empty).\n"
        "4. `relationships`: subject-to-faculty assignments linking subject_code, subject_name, subject_abbreviation, faculty_name, "
        "faculty_abbreviation, lab batch (e.g. A1/A2/A3), and room if shown.\n"
        "Use the line-by-line OCR text below to read small text accurately and verify against the page image. Return EVERY distinct subject, "
        "faculty member, and batch relationship with confidence from 0 to 1 and a short verbatim evidence snippet.\nSupporting OCR and layout evidence:\n"
        + json.dumps(evidence, ensure_ascii=False)
    )
    if is_cloud:
        prompt += "\nReturn valid JSON matching keys: faculty, subjects, relationships, page_details."

    request = StandardizedRequest(
        task_type="document",
        prompt=prompt,
        images=[encoded_bytes],
        image_arrays=[page_img],
        ocr_layout=ocr_layout,
        response_format={
            "type": "json_schema",
            "json_schema": {
                "name": "timetable_page_extraction",
                "strict": True,
                "schema": PAGE_EXTRACTION_SCHEMA,
            },
        },
        max_tokens=1536 if is_cloud else 4096,
        temperature=0.0,
    )
    execute_kwargs: dict[str, Any] = {
        "document_id": document_id,
        "user_id": user_id,
        "request_id": shared_request_id,
    }
    if fallback_used:
        execute_kwargs["candidates"] = active_candidates
        execute_kwargs["prior_fallback"] = True
    response = get_ai_execution_service().execute(request, **execute_kwargs)
    try:
        parsed = _parse_faculty_response(response.text)
    except OllamaError as err:
        raise ProviderError(
            str(err),
            failure_kind="invalid_response",
            provider_type=response.provider_type,
        ) from err
    return normalize_page_extraction(parsed)


async def extract_page_entities(
    image: np.ndarray,
    ocr_layout: dict[str, Any],
    *,
    document_id: str | None = None,
    user_id: str | None = None,
    source_document_bytes: bytes | None = None,
) -> dict[str, Any]:
    """Extract faculty, subjects, relationships, and page details via AI Core."""
    return await asyncio.to_thread(
        _extract_page_entities_sync,
        image,
        ocr_layout,
        document_id=document_id,
        user_id=user_id,
        source_document_bytes=source_document_bytes,
    )


def _select_active_default_provider(snapshot: RegistrySnapshot) -> ProviderRecord | None:
    eligible = [
        p
        for p in snapshot.providers
        if p.is_active
        and p.status != "disabled"
        and ((p.category == "local" and core_config.LOCAL_MODELS) or (p.category == "cloud" and core_config.CLOUD_MODELS))
    ]
    if not eligible:
        return None
    for p in eligible:
        if p.is_default:
            return p
    return eligible[0]


def active_extraction_model_label() -> str:
    """Return the active document extraction model label for storing in `page_extractions.model`."""
    snapshot = get_ai_registry().get_snapshot()
    profile = snapshot.routing_profiles.get("document")
    if profile is not None and profile.is_active:
        if profile.preferred_model_id:
            for model in snapshot.models:
                if model.id == profile.preferred_model_id and model.is_enabled:
                    return model.model_id
        if profile.preferred_provider_id:
            pref_prov = snapshot.providers_by_id.get(profile.preferred_provider_id)
            if pref_prov is not None and pref_prov.is_active and pref_prov.status != "disabled":
                if pref_prov.selected_model:
                    return pref_prov.selected_model
                return pref_prov.provider_type

    default_provider = _select_active_default_provider(snapshot)
    if default_provider is not None:
        return default_provider.selected_model or default_provider.provider_type

    if core_config.USE_OPENROUTER_MODEL:
        return core_config.OPENROUTER_MODEL
    if core_config.USE_GROQ_MODEL:
        return core_config.GROQ_MODEL
    if core_config.USE_OLLAMA_MODEL:
        return core_config.OLLAMA_MODEL
    return "ai-core"


def _probe_provider_status(provider: ProviderRecord) -> tuple[bool, list[str]]:
    probe_record = replace(
        provider,
        settings_json={**(provider.settings_json or {}), "timeout_seconds": 3.0},
    )
    try:
        adapter = _build_provider_for_record(
            probe_record,
            decrypted_key=provider.decrypt_api_key(),
        )
    except Exception:
        return False, []

    try:
        if provider.provider_type == "ollama" and hasattr(adapter, "_fetch_tags"):
            with adapter._build_client() as client:
                raw_models = adapter._fetch_tags(client)
            installed = [
                str(item.get("name") or item.get("model") or "").strip()
                for item in raw_models
                if str(item.get("name") or item.get("model") or "").strip()
            ]
            return True, installed

        models = adapter.list_models()
        return True, [m.model_id for m in models if m.model_id]
    except Exception:
        return False, []


async def ai_backend_status() -> dict[str, Any]:
    """Return AI Core configuration summary plus backward-compatible `/health` keys."""
    snapshot = get_ai_registry().get_snapshot()
    providers_summary = [
        {
            "id": p.id,
            "name": p.name,
            "provider_type": p.provider_type,
            "category": p.category,
            "is_active": p.is_active,
            "is_default": p.is_default,
            "status": p.status,
            "selected_model": p.selected_model,
            "zdr_attested": p.zdr_attested,
            "no_training_attested": p.no_training_attested,
        }
        for p in snapshot.providers
    ]

    default_provider = _select_active_default_provider(snapshot)
    if default_provider is None:
        return {
            "local_models_enabled": bool(core_config.LOCAL_MODELS),
            "cloud_models_enabled": bool(core_config.CLOUD_MODELS),
            "config_version": snapshot.config_version,
            "default_routing_mode": snapshot.settings.default_routing_mode,
            "providers": providers_summary,
            "ai_provider": "none",
            "provider_reachable": False,
            "ollama_reachable": False,
            "groq_reachable": False,
            "openrouter_reachable": False,
            "base_url": None,
            "configured_model": None,
            "installed_models": [],
        }

    reachable, installed_models = await asyncio.to_thread(_probe_provider_status, default_provider)
    ai_provider = default_provider.provider_type
    payload: dict[str, Any] = {
        "local_models_enabled": bool(core_config.LOCAL_MODELS),
        "cloud_models_enabled": bool(core_config.CLOUD_MODELS),
        "config_version": snapshot.config_version,
        "default_routing_mode": snapshot.settings.default_routing_mode,
        "providers": providers_summary,
        "ai_provider": ai_provider,
        "provider_reachable": reachable,
        "ollama_reachable": reachable if ai_provider == "ollama" else False,
        "groq_reachable": reachable if ai_provider == "groq" else False,
        "openrouter_reachable": reachable if ai_provider == "openrouter" else False,
        "base_url": default_provider.base_url or None,
        "configured_model": default_provider.selected_model or None,
        "installed_models": installed_models,
    }
    if ai_provider == "groq":
        payload["groq_api_key_configured"] = default_provider.has_api_key
    elif ai_provider == "openrouter":
        payload["openrouter_api_key_configured"] = default_provider.has_api_key
    return payload
