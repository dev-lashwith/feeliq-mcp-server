from __future__ import annotations

import copy
from dataclasses import dataclass, replace
import re
from typing import Any, Literal

import cv2
import numpy as np

from ..core.registry import AISettingsRecord, ModelRecord, ProviderRecord
from ..providers.base import ProviderError, StandardizedRequest


_EMAIL_PATTERN = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_CANDIDATE_PATTERN = re.compile(
    r"(?<!\w)(?:\+\d{1,3}[\s.-]?)?(?:\(\d{2,5}\)|\d{2,5})(?:[\s.-]?\d{2,5}){1,4}\b"
)
_PREFIXED_STUDENT_ID_PATTERN = re.compile(
    r"\b(?:STU|REG|ENRL|ROLL|SID)[-_]?\d{3,}[A-Za-z0-9-]*\b",
    re.IGNORECASE,
)
_LABELED_ID_PATTERN = re.compile(
    r"(\b(?:Roll\s*(?:No\.?|Number|#)|Student\s*(?:ID|No\.?|Number)|Reg(?:istration)?\s*(?:No\.?|Number|ID)|ID\s*(?:No\.?|Number)?)\s*[:#-]\s*)([A-Za-z0-9][A-Za-z0-9/-]{2,24})\b",
    re.IGNORECASE,
)
_SSN_PATTERN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_AADHAAR_PATTERN = re.compile(r"\b\d{4}[\s-]\d{4}[\s-]\d{4}\b")
_PAN_PATTERN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
_LABELED_NATIONAL_ID_PATTERN = re.compile(
    r"(\b(?:SSN|Aadhaar|Passport|National\s*ID|Tax\s*ID)\s*[:#-]?\s*)([A-Za-z0-9-]{4,20})\b",
    re.IGNORECASE,
)


def _is_valid_phone_match(matched: str) -> bool:
    digits = sum(ch.isdigit() for ch in matched)
    if matched.lstrip().startswith("+"):
        return digits >= 8
    return digits >= 10


def _redact_phones(text: str) -> tuple[str, int]:
    count = 0

    def _replace(match: re.Match[str]) -> str:
        nonlocal count
        candidate = match.group(0)
        if not _is_valid_phone_match(candidate):
            return candidate
        count += 1
        return "[REDACTED_PHONE]"

    updated = _PHONE_CANDIDATE_PATTERN.sub(_replace, text)
    return updated, count


def _redact_text(text: str) -> tuple[str, int]:
    """Redact sensitive PII tokens while preserving instructor and subject names."""
    if not text:
        return text, 0

    total = 0
    updated, n_email = _EMAIL_PATTERN.subn("[REDACTED_EMAIL]", text)
    total += n_email

    updated, n_ssn = _SSN_PATTERN.subn("[REDACTED_ID]", updated)
    total += n_ssn

    updated, n_aadhaar = _AADHAAR_PATTERN.subn("[REDACTED_ID]", updated)
    total += n_aadhaar

    updated, n_pan = _PAN_PATTERN.subn("[REDACTED_ID]", updated)
    total += n_pan

    updated, n_nat = _LABELED_NATIONAL_ID_PATTERN.subn(r"\1[REDACTED_ID]", updated)
    total += n_nat

    updated, n_stu = _PREFIXED_STUDENT_ID_PATTERN.subn("[REDACTED_ID]", updated)
    total += n_stu

    updated, n_lbl = _LABELED_ID_PATTERN.subn(r"\1[REDACTED_ID]", updated)
    total += n_lbl

    updated, n_phone = _redact_phones(updated)
    total += n_phone

    return updated, total


def _contains_pii(text: str) -> bool:
    _, count = _redact_text(text)
    return count > 0


def _scan_ocr_layout_has_pii(obj: Any) -> bool:
    if isinstance(obj, str):
        return _contains_pii(obj)
    if isinstance(obj, list):
        return any(_scan_ocr_layout_has_pii(item) for item in obj)
    if isinstance(obj, dict):
        words = obj.get("words")
        if isinstance(words, list) and _find_multiword_pii_indices(words):
            return True
        return any(_scan_ocr_layout_has_pii(val) for val in obj.values())
    return False


def _find_multiword_pii_indices(words: list[Any]) -> set[int]:
    """Detect PII spans across adjacent OCR word tokens (e.g. `Roll` `No:` `22CS045`)."""
    flagged: set[int] = set()
    n = len(words)
    for start in range(n):
        if not isinstance(words[start], dict):
            continue
        for window in range(2, 6):
            end = start + window
            if end > n:
                break
            chunk = words[start:end]
            if not all(isinstance(w, dict) for w in chunk):
                continue
            tokens = [str(w.get("text") or "").strip() for w in chunk]
            if any(not tok for tok in tokens):
                continue
            joined = " ".join(tokens)
            # Compute character offsets of each token inside `joined`
            spans: list[tuple[int, int, int]] = []
            cursor = 0
            for idx, tok in enumerate(tokens):
                spans.append((start + idx, cursor, cursor + len(tok)))
                cursor += len(tok) + 1

            for pattern, is_phone in (
                (_EMAIL_PATTERN, False),
                (_SSN_PATTERN, False),
                (_AADHAAR_PATTERN, False),
                (_PAN_PATTERN, False),
                (_PREFIXED_STUDENT_ID_PATTERN, False),
                (_PHONE_CANDIDATE_PATTERN, True),
            ):
                for match in pattern.finditer(joined):
                    if is_phone and not _is_valid_phone_match(match.group(0)):
                        continue
                    m0, m1 = match.span()
                    for word_idx, w0, w1 in spans:
                        if w0 < m1 and w1 > m0:
                            flagged.add(word_idx)

            for lbl_pattern in (_LABELED_ID_PATTERN, _LABELED_NATIONAL_ID_PATTERN):
                for match in lbl_pattern.finditer(joined):
                    v0, v1 = match.span(2)
                    for word_idx, w0, w1 in spans:
                        if w0 < v1 and w1 > v0:
                            flagged.add(word_idx)
    return flagged


def _extract_raw_bbox(entry: dict[str, Any]) -> tuple[float, float, float, float, bool] | None:
    """Extract `(a, b, c, d, is_xywh)` from common OCR word/line bbox shapes."""
    box = entry.get("bbox")
    if box is None:
        box = entry.get("box")

    if isinstance(box, (list, tuple)) and len(box) == 4:
        try:
            return float(box[0]), float(box[1]), float(box[2]), float(box[3]), False
        except (TypeError, ValueError):
            return None

    source = box if isinstance(box, dict) else entry
    if all(k in source for k in ("x0", "y0", "x1", "y1")):
        try:
            return (
                float(source["x0"]),
                float(source["y0"]),
                float(source["x1"]),
                float(source["y1"]),
                False,
            )
        except (TypeError, ValueError):
            return None

    if all(k in source for k in ("x", "y", "width", "height")):
        try:
            return (
                float(source["x"]),
                float(source["y"]),
                float(source["width"]),
                float(source["height"]),
                True,
            )
        except (TypeError, ValueError):
            return None

    if all(k in source for k in ("left", "top", "width", "height")):
        try:
            return (
                float(source["left"]),
                float(source["top"]),
                float(source["width"]),
                float(source["height"]),
                True,
            )
        except (TypeError, ValueError):
            return None

    return None


def _to_pixel_rect(
    entry: dict[str, Any],
    img_width: int,
    img_height: int,
) -> tuple[int, int, int, int] | None:
    parsed = _extract_raw_bbox(entry)
    if parsed is None:
        return None
    a, b, c, d, is_xywh = parsed
    x0, y0 = a, b
    x1, y1 = (a + c, b + d) if is_xywh else (c, d)

    coords = (a, b, c, d)
    is_normalized = all(0.0 <= v <= 1.0 for v in coords) and (
        any(0.0 < v < 1.0 for v in coords)
        or (x1 <= 1.0 and y1 <= 1.0 and max(img_width, img_height) > 10)
    )
    if is_normalized:
        px0 = int(round(x0 * img_width))
        py0 = int(round(y0 * img_height))
        px1 = int(round(x1 * img_width))
        py1 = int(round(y1 * img_height))
    else:
        px0 = int(round(x0))
        py0 = int(round(y0))
        px1 = int(round(x1))
        py1 = int(round(y1))

    px0 = max(0, min(img_width - 1, px0))
    py0 = max(0, min(img_height - 1, py0))
    px1 = max(0, min(img_width, px1))
    py1 = max(0, min(img_height, py1))
    if px1 <= px0 or py1 <= py0:
        return None
    return px0, py0, px1, py1


@dataclass(slots=True)
class _PageContext:
    explicit_page: int | None = None
    from_page_number: bool = False
    implicit_page_idx: int | None = None


@dataclass(slots=True)
class _CollectedPiiBox:
    entry: dict[str, Any]
    page_ctx: _PageContext


def _extract_int_field(mapping: dict[str, Any], key: str) -> int | None:
    raw = mapping.get(key)
    if isinstance(raw, bool) or not isinstance(raw, int):
        return None
    return raw


def _child_page_context(
    node: dict[str, Any],
    parent_ctx: _PageContext,
    observed_page_values: set[int],
    *,
    implicit_page_idx: int | None = None,
) -> _PageContext:
    page_num = _extract_int_field(node, "page_number")
    page_val = _extract_int_field(node, "page")
    if page_val is not None:
        observed_page_values.add(page_val)
    if page_num is not None:
        return _PageContext(
            explicit_page=page_num,
            from_page_number=True,
            implicit_page_idx=implicit_page_idx if implicit_page_idx is not None else parent_ctx.implicit_page_idx,
        )
    if page_val is not None:
        return _PageContext(
            explicit_page=page_val,
            from_page_number=False,
            implicit_page_idx=implicit_page_idx if implicit_page_idx is not None else parent_ctx.implicit_page_idx,
        )
    if implicit_page_idx is not None:
        return _PageContext(
            explicit_page=None,
            from_page_number=False,
            implicit_page_idx=implicit_page_idx,
        )
    return parent_ctx


def _redact_dict_remaining_keys(
    mapping: dict[str, Any],
    *,
    skip_keys: set[str],
    count_box: list[int],
    pii_boxes: list[_CollectedPiiBox],
    page_ctx: _PageContext,
    observed_page_values: set[int],
) -> dict[str, Any]:
    copied: dict[str, Any] = {}
    for key, val in mapping.items():
        if key in skip_keys:
            continue
        copied[key] = _collect_pii_boxes_and_redact_ocr(
            val,
            count_box,
            pii_boxes,
            page_ctx=page_ctx,
            observed_page_values=observed_page_values,
        )
    return copied


def _collect_pii_boxes_and_redact_ocr(
    obj: Any,
    count_box: list[int],
    pii_boxes: list[_CollectedPiiBox],
    *,
    page_ctx: _PageContext | None = None,
    observed_page_values: set[int] | None = None,
) -> Any:
    """Deep-redact OCR structures while collecting PII bbox entries with page context."""
    active_ctx = page_ctx or _PageContext()
    seen_pages = observed_page_values if observed_page_values is not None else set()

    if isinstance(obj, str):
        redacted, n = _redact_text(obj)
        count_box[0] += n
        return redacted

    if isinstance(obj, list):
        return [
            _collect_pii_boxes_and_redact_ocr(
                item,
                count_box,
                pii_boxes,
                page_ctx=active_ctx,
                observed_page_values=seen_pages,
            )
            for item in obj
        ]

    if isinstance(obj, dict):
        node_ctx = _child_page_context(obj, active_ctx, seen_pages)
        result: dict[str, Any] = {}
        words = obj.get("words")
        multiword_flags = _find_multiword_pii_indices(words) if isinstance(words, list) else set()

        for key, value in obj.items():
            if key == "pages" and isinstance(value, list):
                new_pages: list[Any] = []
                for p_idx, page_item in enumerate(value):
                    if isinstance(page_item, dict):
                        p_ctx = _child_page_context(
                            page_item,
                            node_ctx,
                            seen_pages,
                            implicit_page_idx=p_idx,
                        )
                        new_pages.append(
                            _collect_pii_boxes_and_redact_ocr(
                                page_item,
                                count_box,
                                pii_boxes,
                                page_ctx=p_ctx,
                                observed_page_values=seen_pages,
                            )
                        )
                    else:
                        new_pages.append(
                            _collect_pii_boxes_and_redact_ocr(
                                page_item,
                                count_box,
                                pii_boxes,
                                page_ctx=_PageContext(implicit_page_idx=p_idx),
                                observed_page_values=seen_pages,
                            )
                        )
                result[key] = new_pages
            elif key == "words" and isinstance(value, list):
                new_words: list[Any] = []
                for idx, word_item in enumerate(value):
                    if isinstance(word_item, dict):
                        word_ctx = _child_page_context(word_item, node_ctx, seen_pages)
                        copied_word = _redact_dict_remaining_keys(
                            word_item,
                            skip_keys={"text"},
                            count_box=count_box,
                            pii_boxes=pii_boxes,
                            page_ctx=word_ctx,
                            observed_page_values=seen_pages,
                        )
                        if "text" in word_item:
                            orig_text = str(word_item.get("text") or "")
                            redacted_text, n = _redact_text(orig_text)
                            if n > 0 or idx in multiword_flags:
                                pii_boxes.append(_CollectedPiiBox(entry=word_item, page_ctx=word_ctx))
                                if n == 0 and idx in multiword_flags:
                                    redacted_text = "[REDACTED_ID]"
                                    count_box[0] += 1
                                else:
                                    count_box[0] += n
                            copied_word["text"] = redacted_text
                        new_words.append(copied_word)
                    else:
                        new_words.append(
                            _collect_pii_boxes_and_redact_ocr(
                                word_item,
                                count_box,
                                pii_boxes,
                                page_ctx=node_ctx,
                                observed_page_values=seen_pages,
                            )
                        )
                result[key] = new_words
            elif key == "lines" and isinstance(value, list):
                new_lines: list[Any] = []
                for line_item in value:
                    if isinstance(line_item, dict):
                        line_ctx = _child_page_context(line_item, node_ctx, seen_pages)
                        nested_boxes: list[_CollectedPiiBox] = []
                        line_had_text_pii = _contains_pii(str(line_item.get("text") or ""))
                        copied_line = _collect_pii_boxes_and_redact_ocr(
                            line_item,
                            count_box,
                            nested_boxes,
                            page_ctx=line_ctx,
                            observed_page_values=seen_pages,
                        )
                        has_nested_bbox = any(
                            _extract_raw_bbox(box.entry) is not None for box in nested_boxes
                        )
                        pii_boxes.extend(nested_boxes)
                        if line_had_text_pii and not has_nested_bbox:
                            pii_boxes.append(_CollectedPiiBox(entry=line_item, page_ctx=line_ctx))
                        new_lines.append(copied_line)
                    else:
                        new_lines.append(
                            _collect_pii_boxes_and_redact_ocr(
                                line_item,
                                count_box,
                                pii_boxes,
                                page_ctx=node_ctx,
                                observed_page_values=seen_pages,
                            )
                        )
                result[key] = new_lines
            else:
                result[key] = _collect_pii_boxes_and_redact_ocr(
                    value,
                    count_box,
                    pii_boxes,
                    page_ctx=node_ctx,
                    observed_page_values=seen_pages,
                )
        return result

    return copy.deepcopy(obj)


def _resolve_entry_pages(
    pii_boxes: list[_CollectedPiiBox],
    observed_page_values: set[int],
    total_pages: int,
) -> list[tuple[dict[str, Any], int | None]]:
    """Resolve collected boxes to 0-based image indices, handling 0-based and 1-based page tags."""
    uses_one_based_page = (
        bool(observed_page_values)
        and (0 not in observed_page_values)
        and all(1 <= p <= total_pages for p in observed_page_values)
    )
    resolved: list[tuple[dict[str, Any], int | None]] = []
    for box in pii_boxes:
        ctx = box.page_ctx
        if ctx.explicit_page is not None:
            page_idx = (
                ctx.explicit_page - 1
                if (ctx.from_page_number or uses_one_based_page)
                else ctx.explicit_page
            )
        elif ctx.implicit_page_idx is not None:
            page_idx = ctx.implicit_page_idx
        else:
            page_idx = None
        resolved.append((box.entry, page_idx))
    return resolved


def _draw_opaque_masks(
    image: np.ndarray,
    entries: list[tuple[dict[str, Any], int | None]],
    *,
    page_index: int,
    total_pages: int,
) -> tuple[np.ndarray, bool]:
    masked = image.copy()
    height, width = masked.shape[:2]
    if masked.ndim == 2:
        fill_color: Any = 0
    elif masked.shape[2] == 4:
        fill_color = (0, 0, 0, 255)
    else:
        fill_color = (0, 0, 0)
    did_mask = False

    for entry, resolved_page in entries:
        if total_pages > 1 and resolved_page is not None and resolved_page != page_index:
            continue
        rect = _to_pixel_rect(entry, width, height)
        if rect is None:
            continue
        px0, py0, px1, py1 = rect
        cv2.rectangle(masked, (px0, py0), (px1, py1), fill_color, thickness=-1)
        did_mask = True

    return masked, did_mask


def _encode_png(image: np.ndarray) -> bytes:
    ok, encoded = cv2.imencode(".png", image)
    if not ok:
        raise ProviderError(
            "Failed to encode sanitized image payload.",
            failure_kind="invalid_response",
        )
    return encoded.tobytes()


class PrivacyGuard:
    """Enforces ZDR / no-training attestations and hybrid text + visual PII sanitization."""

    @staticmethod
    def assert_provider_privacy(
        provider: ProviderRecord,
        model: ModelRecord | None,
        settings: AISettingsRecord,
        *,
        strict_zdr_override: bool | None = None,
    ) -> None:
        """Verify that a target provider/model satisfies ZDR and no-training policies."""
        if provider.category == "local":
            return

        require_zdr = (
            strict_zdr_override if strict_zdr_override is not None else settings.require_zdr_for_cloud
        )
        deny_training = settings.deny_training_providers

        if provider.provider_type == "openrouter":
            if require_zdr or deny_training:
                cfg = provider.settings_json or {}
                if cfg.get("zdr_required") is False or cfg.get("zdr") is False:
                    raise ProviderError(
                        f"OpenRouter provider '{provider.name}' disables zdr_required.",
                        failure_kind="privacy_rejected",
                        provider_type=provider.provider_type,
                    )
                if "data_collection" in cfg and str(cfg["data_collection"]).strip().lower() != "deny":
                    raise ProviderError(
                        f"OpenRouter provider '{provider.name}' does not enforce data_collection='deny'.",
                        failure_kind="privacy_rejected",
                        provider_type=provider.provider_type,
                    )
            if require_zdr and model is not None and model.zdr_eligible is False:
                raise ProviderError(
                    f"Model '{model.model_id}' is marked zdr_eligible=False on OpenRouter.",
                    failure_kind="privacy_rejected",
                    provider_type=provider.provider_type,
                )
            return

        if require_zdr and provider.zdr_attested is not True:
            raise ProviderError(
                f"Cloud provider '{provider.name}' ({provider.provider_type}) lacks ZDR attestation.",
                failure_kind="privacy_rejected",
                provider_type=provider.provider_type,
            )
        if deny_training and provider.no_training_attested is not True:
            raise ProviderError(
                f"Cloud provider '{provider.name}' ({provider.provider_type}) lacks no-training attestation.",
                failure_kind="privacy_rejected",
                provider_type=provider.provider_type,
            )
        if require_zdr and model is not None and model.zdr_eligible is False:
            raise ProviderError(
                f"Model '{model.model_id}' is marked zdr_eligible=False.",
                failure_kind="privacy_rejected",
                provider_type=provider.provider_type,
            )

    @staticmethod
    def sanitize_for_provider(
        request: StandardizedRequest,
        provider: ProviderRecord,
        pii_mode: Literal["none", "redact_sensitive", "block_external"],
    ) -> tuple[StandardizedRequest, int]:
        """Sanitize or block sensitive PII for cloud providers while preserving timetable names."""
        if provider.category == "local" or pii_mode == "none":
            return request, 0

        if pii_mode == "block_external":
            has_pii = (
                _contains_pii(request.prompt)
                or _contains_pii(request.system_prompt)
                or _scan_ocr_layout_has_pii(request.ocr_layout)
            )
            if has_pii:
                raise ProviderError(
                    "Sensitive PII detected and blocked for external cloud provider.",
                    failure_kind="privacy_rejected",
                    provider_type=provider.provider_type,
                )
            return request, 0

        redacted_prompt, n_prompt = _redact_text(request.prompt)
        redacted_sys, n_sys = _redact_text(request.system_prompt)
        ocr_count_box = [0]
        pii_boxes: list[_CollectedPiiBox] = []
        observed_page_values: set[int] = set()
        redacted_ocr = (
            _collect_pii_boxes_and_redact_ocr(
                request.ocr_layout,
                ocr_count_box,
                pii_boxes,
                observed_page_values=observed_page_values,
            )
            if request.ocr_layout is not None
            else None
        )
        total_redacted = n_prompt + n_sys + ocr_count_box[0]

        new_image_arrays: list[Any] | None = (
            [arr.copy() for arr in request.image_arrays] if request.image_arrays is not None else None
        )
        new_images = list(request.images)
        has_visual_payload = bool(
            new_images
            or new_image_arrays
            or (request.extra or {}).get("file_bytes")
            or (request.extra or {}).get("document_bytes")
        )
        any_masked = False

        if pii_boxes:
            if new_image_arrays is not None:
                resolved_entries = _resolve_entry_pages(
                    pii_boxes,
                    observed_page_values,
                    len(new_image_arrays),
                )
                masked_arrays: list[Any] = []
                for idx, arr in enumerate(new_image_arrays):
                    if isinstance(arr, np.ndarray):
                        masked, did_mask = _draw_opaque_masks(
                            arr,
                            resolved_entries,
                            page_index=idx,
                            total_pages=len(new_image_arrays),
                        )
                        masked_arrays.append(masked)
                        any_masked = any_masked or did_mask
                    else:
                        masked_arrays.append(arr)
                new_image_arrays = masked_arrays
                if any_masked:
                    new_images = [
                        _encode_png(arr) if isinstance(arr, np.ndarray) else raw
                        for arr, raw in zip(
                            new_image_arrays,
                            new_images if len(new_images) == len(new_image_arrays) else [b""] * len(new_image_arrays),
                        )
                    ]
            elif new_images:
                resolved_entries = _resolve_entry_pages(
                    pii_boxes,
                    observed_page_values,
                    len(new_images),
                )
                masked_bytes: list[bytes] = []
                for idx, raw_bytes in enumerate(new_images):
                    buf = np.frombuffer(raw_bytes, dtype=np.uint8)
                    decoded = cv2.imdecode(buf, cv2.IMREAD_UNCHANGED)
                    if decoded is None:
                        masked_bytes.append(raw_bytes)
                        continue
                    masked, did_mask = _draw_opaque_masks(
                        decoded,
                        resolved_entries,
                        page_index=idx,
                        total_pages=len(new_images),
                    )
                    any_masked = any_masked or did_mask
                    masked_bytes.append(_encode_png(masked) if did_mask else raw_bytes)
                new_images = masked_bytes

        if ocr_count_box[0] > 0 and has_visual_payload and (not pii_boxes or not any_masked):
            raise ProviderError(
                "Sensitive PII detected in OCR text without visual bounding boxes; refusing unmasked cloud image transmission",
                failure_kind="privacy_rejected",
                provider_type=provider.provider_type,
            )

        sanitized = replace(
            request,
            prompt=redacted_prompt,
            system_prompt=redacted_sys,
            images=new_images,
            image_arrays=new_image_arrays,
            ocr_layout=redacted_ocr,
        )
        return sanitized, total_redacted
