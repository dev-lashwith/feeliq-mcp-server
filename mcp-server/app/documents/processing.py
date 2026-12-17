from __future__ import annotations

import copy
from typing import Any

import numpy as np

from ..vision.grid import analyze_table_grid
from ..ai.providers.base import ProviderError
from ..ai.services.document_ai import extract_cell_texts
from ..vision.page_analysis import map_pdf_words_to_cells
from ..vision.validation import apply_cell_texts, validate_and_complete_table


def decode_model_json(content: str) -> Any:
    import json

    candidate = content.strip()
    if candidate.startswith("```"):
        candidate = candidate.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    try:
        return json.loads(candidate)
    except json.JSONDecodeError as error:
        raise ProviderError(
            f"The model response was not valid JSON near character {error.pos}.",
            failure_kind="invalid_response",
        ) from error


def _extract_entry_xyxy(entry: dict[str, Any]) -> tuple[float, float, float, float, str] | None:
    box = entry.get("bbox")
    key = "bbox"
    if box is None:
        box = entry.get("box")
        key = "box"
    if isinstance(box, (list, tuple)) and len(box) == 4:
        try:
            return float(box[0]), float(box[1]), float(box[2]), float(box[3]), f"{key}_list"
        except (TypeError, ValueError):
            return None
    if isinstance(box, dict):
        if all(k in box for k in ("x0", "y0", "x1", "y1")):
            try:
                return float(box["x0"]), float(box["y0"]), float(box["x1"]), float(box["y1"]), f"{key}_xyxy"
            except (TypeError, ValueError):
                return None
        if all(k in box for k in ("x", "y", "width", "height")):
            try:
                x0, y0 = float(box["x"]), float(box["y"])
                return x0, y0, x0 + float(box["width"]), y0 + float(box["height"]), f"{key}_xywh"
            except (TypeError, ValueError):
                return None
    if all(k in entry for k in ("x0", "y0", "x1", "y1")):
        try:
            return float(entry["x0"]), float(entry["y0"]), float(entry["x1"]), float(entry["y1"]), "flat_xyxy"
        except (TypeError, ValueError):
            return None
    if all(k in entry for k in ("x", "y", "width", "height")):
        try:
            x0, y0 = float(entry["x"]), float(entry["y"])
            return x0, y0, x0 + float(entry["width"]), y0 + float(entry["height"]), "flat_xywh"
        except (TypeError, ValueError):
            return None
    if all(k in entry for k in ("left", "top", "width", "height")):
        try:
            x0, y0 = float(entry["left"]), float(entry["top"])
            return x0, y0, x0 + float(entry["width"]), y0 + float(entry["height"]), "flat_ltwh"
        except (TypeError, ValueError):
            return None
    return None


def _translate_entry_to_crop(
    entry: dict[str, Any],
    x1: float,
    y1: float,
    x2: float,
    y2: float,
) -> dict[str, Any] | None:
    parsed = _extract_entry_xyxy(entry)
    if parsed is None:
        return None
    bx0, by0, bx1, by1, shape = parsed
    if bx1 < x1 or bx0 > x2 or by1 < y1 or by0 > y2:
        return None
    nx0 = bx0 - x1
    ny0 = by0 - y1
    nx1 = bx1 - x1
    ny1 = by1 - y1
    copied = copy.deepcopy(entry)
    if shape == "bbox_list":
        copied["bbox"] = [nx0, ny0, nx1, ny1]
    elif shape == "box_list":
        copied["box"] = [nx0, ny0, nx1, ny1]
    elif shape == "bbox_xyxy":
        copied["bbox"] = {**copied["bbox"], "x0": nx0, "y0": ny0, "x1": nx1, "y1": ny1}
    elif shape == "box_xyxy":
        copied["box"] = {**copied["box"], "x0": nx0, "y0": ny0, "x1": nx1, "y1": ny1}
    elif shape == "bbox_xywh":
        copied["bbox"] = {**copied["bbox"], "x": nx0, "y": ny0}
    elif shape == "box_xywh":
        copied["box"] = {**copied["box"], "x": nx0, "y": ny0}
    elif shape == "flat_xyxy":
        copied["x0"], copied["y0"], copied["x1"], copied["y1"] = nx0, ny0, nx1, ny1
    elif shape == "flat_xywh":
        copied["x"], copied["y"] = nx0, ny0
    elif shape == "flat_ltwh":
        copied["left"], copied["top"] = nx0, ny0
    return copied


def _scope_ocr_layout_to_crop(ocr_layout: dict | None, crop_box: dict | None) -> dict | None:
    """Translate OCR layout boxes to crop coordinates and filter items to the crop region."""
    if not isinstance(ocr_layout, dict):
        return ocr_layout
    if not isinstance(crop_box, dict):
        return copy.deepcopy(ocr_layout)

    crop_w = float(crop_box.get("width", 0))
    crop_h = float(crop_box.get("height", 0))
    if crop_w <= 0 or crop_h <= 0:
        return copy.deepcopy(ocr_layout)

    x1 = float(crop_box.get("x", 0))
    y1 = float(crop_box.get("y", 0))
    x2 = x1 + crop_w
    y2 = y1 + crop_h

    scoped = copy.deepcopy(ocr_layout)
    raw_words = ocr_layout.get("words")
    kept_words: list[Any] = []
    if isinstance(raw_words, list) and raw_words:
        for item in raw_words:
            if isinstance(item, dict):
                translated = _translate_entry_to_crop(item, x1, y1, x2, y2)
                if translated is not None:
                    kept_words.append(translated)
        scoped["words"] = kept_words
        scoped["text"] = " ".join(
            str(w.get("text") or "").strip() for w in kept_words if isinstance(w, dict) and str(w.get("text") or "").strip()
        )

    raw_lines = ocr_layout.get("lines")
    if isinstance(raw_lines, list) and raw_lines:
        kept_lines: list[Any] = []
        for line in raw_lines:
            if not isinstance(line, dict):
                continue
            translated_line = _translate_entry_to_crop(line, x1, y1, x2, y2)
            nested_words = line.get("words")
            kept_nested: list[Any] = []
            if isinstance(nested_words, list):
                for nw in nested_words:
                    if isinstance(nw, dict):
                        t_nw = _translate_entry_to_crop(nw, x1, y1, x2, y2)
                        if t_nw is not None:
                            kept_nested.append(t_nw)
            if translated_line is not None or kept_nested:
                target_line = translated_line if translated_line is not None else copy.deepcopy(line)
                if isinstance(nested_words, list):
                    target_line["words"] = kept_nested
                    if not translated_line:
                        target_line["text"] = " ".join(
                            str(w.get("text") or "").strip()
                            for w in kept_nested
                            if isinstance(w, dict) and str(w.get("text") or "").strip()
                        )
                kept_lines.append(target_line)
        scoped["lines"] = kept_lines
        if not kept_words and (not isinstance(raw_words, list) or not raw_words):
            scoped["text"] = " ".join(
                str(ln.get("text") or "").strip() for ln in kept_lines if isinstance(ln, dict) and str(ln.get("text") or "").strip()
            )

    if isinstance(scoped.get("layout"), dict):
        scoped["layout"] = {
            **scoped["layout"],
            "width": int(round(crop_w)),
            "height": int(round(crop_h)),
        }
    return scoped


async def extract_table_from_crop(
    image: np.ndarray,
    metadata: dict | None = None,
    *,
    ocr_layout: dict | None = None,
    crop_box: dict | None = None,
    document_id: str | None = None,
    user_id: str | None = None,
) -> tuple[dict, list[str], float]:
    grid = analyze_table_grid(image)
    prefilled: dict[int, str] = {}
    if ocr_layout and crop_box:
        expected_h = int(crop_box.get("height", 0))
        expected_w = int(crop_box.get("width", 0))
        actual_h, actual_w = grid.image.shape[:2]
        if abs(actual_h - expected_h) <= 4 and abs(actual_w - expected_w) <= 4:
            prefilled = map_pdf_words_to_cells(ocr_layout, crop_box, grid.cells)
    scoped_ocr_layout = _scope_ocr_layout_to_crop(ocr_layout, crop_box)
    if prefilled:
        content = await extract_cell_texts(
            grid.image,
            grid.cells,
            prefilled_texts=prefilled,
            ocr_layout=scoped_ocr_layout,
            document_id=document_id,
            user_id=user_id,
        )
    else:
        content = await extract_cell_texts(
            grid.image,
            grid.cells,
            ocr_layout=scoped_ocr_layout,
            document_id=document_id,
            user_id=user_id,
        )
    raw_texts = decode_model_json(content)
    geometry = {
        "row_count": grid.row_count,
        "column_count": grid.column_count,
        "column_widths": grid.column_widths,
        "row_heights": grid.row_heights,
        "cells": [
            {"row": cell.row, "column": cell.column, "rowspan": cell.rowspan,
             "colspan": cell.colspan, "text": ""}
            for cell in grid.cells
        ],
    }
    with_text, text_warnings = apply_cell_texts(geometry, raw_texts)
    table, warnings = validate_and_complete_table(with_text)
    table.update(metadata or {})
    warnings.extend(text_warnings)
    confidence = max(0.2, min(0.95, 0.9 - 0.07 * len(warnings)))
    return table, warnings, round(confidence, 3)
