from __future__ import annotations

import csv
import io
import re
import shutil
import subprocess
from typing import Any

import cv2
import numpy as np
import pymupdf


def extract_page_metadata_hints(text: str) -> dict[str, str | None]:
    """Extract common header fields (semester, section, session, room, stream) from OCR/PDF text."""
    hints: dict[str, str | None] = {
        "class_name": None,
        "stream": None,
        "section": None,
        "semester": None,
        "academic_session": None,
        "room": None,
    }
    if not text:
        return hints

    session_match = re.search(r"(?:Session|Academic\s*(?:Year|Session))\s*[:\-]?\s*(?:AY\s*)?(\d{4}\s*[-–/]\s*\d{2,4})", text, re.IGNORECASE)
    if session_match:
        hints["academic_session"] = re.sub(r"\s+", "", session_match.group(1)).replace("–", "-")

    room_match = re.search(r"Room\s*(?:No\.?|Number)?\s*[:\-]\s*([A-Za-z0-9][A-Za-z0-9\-/ ]{0,24}?)(?=\s+(?:Class|Session|Semester|Sec|Teacher|Faculty|Sub|$))", text, re.IGNORECASE)
    if room_match:
        hints["room"] = " ".join(room_match.group(1).split())

    class_match = re.search(r"Class\s*[:\-]\s*([^\n:]{2,60}?)(?=\s+(?:Room|Session|Class\s*Teacher|Sub|$))", text, re.IGNORECASE)
    if class_match:
        raw_class = " ".join(class_match.group(1).split())
        hints["class_name"] = raw_class[:80]
        sem_match = re.search(r"(\d+(?:st|nd|rd|th)?)\s*sem(?:ester)?", raw_class, re.IGNORECASE)
        if sem_match:
            hints["semester"] = sem_match.group(1)
        paren_sec = re.search(r"\(([^)]+)\)\s*[-–]?\s*([A-Za-z0-9]{1,4})\b", raw_class)
        if paren_sec:
            hints["stream"] = paren_sec.group(1).strip()[:80]
            hints["section"] = paren_sec.group(2).strip()[:80]

    if not hints["semester"]:
        sem_fallback = re.search(r"(?:Sem(?:ester)?)\s*[:\-]?\s*(\d+(?:st|nd|rd|th)?|[IVX]+)", text, re.IGNORECASE)
        if sem_fallback:
            hints["semester"] = sem_fallback.group(1)

    if not hints["section"]:
        sec_fallback = re.search(r"(?:Section|Sec)\s*[:\-]\s*([A-Za-z0-9]{1,8})\b", text, re.IGNORECASE)
        if sec_fallback:
            hints["section"] = sec_fallback.group(1)

    if not hints["stream"]:
        dept_match = re.search(r"DEPARTMENT\s+OF\s+([A-Z0-9 &/\-]{3,60}?)(?=\s+(?:TTO|CTTO|HOD|PRINCIPAL|Time|$))", text)
        if dept_match:
            hints["stream"] = " ".join(dept_match.group(1).split()).title()[:80]

    return hints


def map_pdf_words_to_cells(ocr_layout: dict | None, crop_box: dict | None, cells: list) -> dict[int, str]:
    """Map positioned PDF text words directly into unwarped grid cells when exact digital words exist."""
    if not isinstance(ocr_layout, dict) or ocr_layout.get("source") != "pdf_text":
        return {}
    if not isinstance(crop_box, dict):
        return {}
    words = ocr_layout.get("words") or []
    if not words:
        return {}

    offset_x = float(crop_box.get("x", 0))
    offset_y = float(crop_box.get("y", 0))
    crop_w = float(crop_box.get("width", 0))
    crop_h = float(crop_box.get("height", 0))
    if crop_w <= 0 or crop_h <= 0:
        return {}

    local_words: list[tuple[float, float, float, str]] = []
    for word in words:
        box = word.get("bbox")
        text = str(word.get("text", "")).strip()
        if not text or not isinstance(box, (list, tuple)) or len(box) != 4:
            continue
        cx = (float(box[0]) + float(box[2])) / 2.0 - offset_x
        cy = (float(box[1]) + float(box[3])) / 2.0 - offset_y
        if 0 <= cx <= crop_w and 0 <= cy <= crop_h:
            local_words.append((cx, cy, float(box[0]) - offset_x, text))

    mapped: dict[int, str] = {}
    for cell_id, cell in enumerate(cells):
        inside = [
            (cy, wx, text)
            for cx, cy, wx, text in local_words
            if cell.x <= cx <= cell.x + cell.width and cell.y <= cy <= cell.y + cell.height
        ]
        if not inside:
            continue
        inside.sort(key=lambda item: (round(item[0] / 8.0), item[1]))
        lines: list[list[str]] = []
        last_y: float | None = None
        for cy, _wx, text in inside:
            if last_y is None or abs(cy - last_y) > 10.0:
                lines.append([text])
                last_y = cy
            else:
                lines[-1].append(text)
        mapped[cell_id] = "\n".join(" ".join(line) for line in lines).strip()
    return mapped


def analyze_page_layout(image: np.ndarray, pdf_page: pymupdf.Page | None = None) -> dict:
    """Collect positioned PDF text, optional OCR text, and table-line layout cues."""
    words: list[dict] = []
    source = "pdf_text"
    if pdf_page is not None:
        scale_x = image.shape[1] / max(1, pdf_page.rect.width)
        scale_y = image.shape[0] / max(1, pdf_page.rect.height)
        for item in pdf_page.get_text("words"):
            if len(item) < 5 or not str(item[4]).strip():
                continue
            words.append({
                "text": str(item[4]),
                "bbox": [
                    round(item[0] * scale_x),
                    round(item[1] * scale_y),
                    round(item[2] * scale_x),
                    round(item[3] * scale_y),
                ],
            })

    if not words:
        source = "unavailable"
        executable = shutil.which("tesseract")
        success, encoded = cv2.imencode(".png", image)
        if executable and success:
            try:
                result = subprocess.run(
                    [executable, "stdin", "stdout", "--psm", "6", "tsv"],
                    input=encoded.tobytes(), capture_output=True, timeout=60, check=False,
                )
                if result.returncode == 0:
                    source = "tesseract"
                    reader = csv.DictReader(io.StringIO(result.stdout.decode("utf-8", errors="replace")), delimiter="\t")
                    for item in reader:
                        text = str(item.get("text", "")).strip()
                        if not text or item.get("level") != "5":
                            continue
                        x, y = int(item["left"]), int(item["top"])
                        words.append({"text": text, "bbox": [x, y, x + int(item["width"]), y + int(item["height"])]})
            except (OSError, ValueError, subprocess.TimeoutExpired):
                source = "unavailable"

    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    binary = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 31, 8
    )
    horizontal_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(12, image.shape[1] // 40), 1))
    vertical_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(12, image.shape[0] // 40)))
    horizontal = cv2.morphologyEx(binary, cv2.MORPH_OPEN, horizontal_kernel)
    vertical = cv2.morphologyEx(binary, cv2.MORPH_OPEN, vertical_kernel)
    horizontal_count = len(cv2.findContours(horizontal, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0])
    vertical_count = len(cv2.findContours(vertical, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0])
    return {
        "source": source,
        "text": " ".join(item["text"] for item in words),
        "words": words[:2500],
        "layout": {
            "width": int(image.shape[1]),
            "height": int(image.shape[0]),
            "horizontal_rule_regions": horizontal_count,
            "vertical_rule_regions": vertical_count,
        },
    }


def _group_words_into_lines(words: list[dict], y_tolerance: float = 10.0) -> list[dict]:
    """Group positioned words into reading-order horizontal lines."""
    positioned: list[tuple[float, float, str]] = []
    for word in words or []:
        box = word.get("bbox")
        text = str(word.get("text", "")).strip()
        if not text or not isinstance(box, (list, tuple)) or len(box) != 4:
            continue
        cy = (float(box[1]) + float(box[3])) / 2.0
        positioned.append((cy, float(box[0]), text))
    positioned.sort(key=lambda item: (item[0], item[1]))

    lines: list[dict] = []
    for cy, x0, text in positioned:
        if not lines or abs(cy - lines[-1]["y"]) > y_tolerance:
            lines.append({"y": cy, "items": [(x0, text)]})
        else:
            lines[-1]["items"].append((x0, text))
    for line in lines:
        line["items"].sort(key=lambda item: item[0])
        line["text"] = " ".join(text for _x, text in line["items"])
    return lines


def format_ocr_lines(ocr_layout: dict | None, max_chars: int = 8000) -> str:
    """Format positioned OCR/PDF words into compact line-by-line text for LLM prompts."""
    if not isinstance(ocr_layout, dict):
        return ""
    lines = _group_words_into_lines(ocr_layout.get("words") or [])
    if not lines:
        return str(ocr_layout.get("text", ""))[:max_chars]
    return "\n".join(line["text"] for line in lines)[:max_chars]


_FACULTY_TITLE_RE = re.compile(r"^(?:Prof|Dr|Mr|Ms|Mrs|Sri|Smt|Miss|Er|Col)\.?\b", re.IGNORECASE)
_HAS_FACULTY_TITLE_RE = re.compile(r"\b(?:Prof|Dr|Mr|Ms|Mrs|Sri|Smt)\.?\s+[A-Z]", re.IGNORECASE)
_CODE_PREFIX_RE = re.compile(r"^([A-Z0-9]{4,14})\s+(.+)$")


def _split_faculty_names(cell_text: str) -> list[str]:
    """Split multiline cell text into distinct faculty names while joining wrapped lines."""
    raw_lines = [" ".join(line.split()) for line in (cell_text or "").splitlines() if line.strip()]
    merged: list[str] = []
    for line in raw_lines:
        if merged and not _FACULTY_TITLE_RE.match(line) and _FACULTY_TITLE_RE.match(merged[-1]):
            merged[-1] = f"{merged[-1]} {line}".strip()
        else:
            merged.append(line)
    names: list[str] = []
    for entry in merged:
        for part in re.split(r"\s*/\s*", entry):
            cleaned = " ".join(part.split()).strip(" ,;")
            if cleaned and cleaned not in names:
                names.append(cleaned)
    return names


def _extract_page_detail_record(text: str) -> dict | None:
    """Extract normalized page_details record from header/footer OCR text."""
    hints = extract_page_metadata_hints(text)
    department = None
    dept_match = re.search(r"DEPARTMENT\s+OF\s+([A-Z0-9 &/\-]{3,60}?)(?=\s+(?:TTO|CTTO|HOD|PRINCIPAL|Time|$))", text)
    if dept_match:
        department = " ".join(dept_match.group(1).split())
    class_teacher = None
    ct_match = re.search(
        r"Class\s*Teacher\s*[:\-]\s*([^\n:]{2,50}?)(?=\s+(?:Session|Academic|Room|Class|Sub|Time|$))",
        text,
        re.IGNORECASE,
    )
    if ct_match:
        class_teacher = " ".join(ct_match.group(1).split())
    record = {
        "class_name": hints.get("class_name") or "",
        "stream": hints.get("stream") or "",
        "section": hints.get("section") or "",
        "semester": hints.get("semester") or "",
        "academic_session": hints.get("academic_session") or "",
        "room": hints.get("room") or "",
        "department": department or "",
        "class_teacher": class_teacher or "",
        "confidence": 0.95,
        "evidence": (hints.get("class_name") or department or "")[:200],
    }
    if any(record[k] for k in ("class_name", "stream", "section", "semester", "academic_session", "room", "department", "class_teacher")):
        return record
    return None


def _box_lines(words: list[dict], x0: float, x1: float, y0: float, y1: float) -> list[tuple[float, str]]:
    """Collect reading-order text lines whose word centers fall inside the box."""
    inside: list[tuple[float, float, str]] = []
    for word in words:
        box = word.get("bbox")
        text = str(word.get("text", "")).strip()
        if not text or not isinstance(box, (list, tuple)) or len(box) != 4:
            continue
        cx = (float(box[0]) + float(box[2])) / 2.0
        cy = (float(box[1]) + float(box[3])) / 2.0
        if x0 <= cx <= x1 and y0 <= cy <= y1:
            inside.append((cy, float(box[0]), text))
    inside.sort(key=lambda item: (round(item[0] / 8.0), item[1]))
    lines: list[tuple[float, list[str]]] = []
    for cy, _x, text in inside:
        if not lines or abs(cy - lines[-1][0]) > 10.0:
            lines.append((cy, [text]))
        else:
            lines[-1][1].append(text)
    return [(y, " ".join(tokens)) for y, tokens in lines]


def _pair_subject_faculty(subject_lines: list[tuple[float, str]], faculty_names: list[str], faculty_lines: list[tuple[float, str]]) -> list[tuple[int, str]]:
    """Pair multiline subject entries with corresponding faculty names inside one legend row."""
    if not subject_lines or not faculty_names:
        return []
    if len(subject_lines) == 1:
        return [(0, name) for name in faculty_names]
    if len(subject_lines) == len(faculty_names):
        return [(idx, faculty_names[idx]) for idx in range(len(subject_lines))]
    # Align by vertical position when e.g. 4 subjects have 3 instructors on the bottom lines.
    if len(faculty_names) < len(subject_lines):
        offset = len(subject_lines) - len(faculty_names)
        if faculty_lines and len(faculty_lines) >= len(faculty_names):
            top_dist = abs(faculty_lines[0][0] - subject_lines[0][0])
            bottom_dist = abs(faculty_lines[0][0] - subject_lines[offset][0])
            start = 0 if top_dist < bottom_dist else offset
        else:
            start = offset
        return [(start + idx, faculty_names[idx]) for idx in range(len(faculty_names)) if start + idx < len(subject_lines)]
    return [(min(idx, len(subject_lines) - 1), name) for idx, name in enumerate(faculty_names)]


def extract_legend_from_page(image: np.ndarray | None, ocr_layout: dict | None, crop_box: dict | None = None) -> dict:
    """Deterministically extract subjects, faculty, batch relationships, and header metadata from ruled legends."""
    words = (ocr_layout or {}).get("words") or []
    full_text = str((ocr_layout or {}).get("text") or "")
    detail = _extract_page_detail_record(full_text)
    base = normalize_page_extraction({"page_details": [detail] if detail else []})
    if not words or image is None:
        return base

    from .crop import CropDetectionError, detect_timetable_crop
    from .grid import GridDetectionError, analyze_table_grid

    y_start = int(crop_box["y"] + crop_box["height"] + 2) if isinstance(crop_box, dict) and crop_box.get("height") else 0
    search_regions = []
    if 0 < y_start < image.shape[0] - 80:
        search_regions.append((0, y_start, image[y_start:, :]))
    search_regions.append((0, 0, image))

    grid = None
    abs_x = 0
    abs_y = 0
    for rx, ry, region in search_regions:
        try:
            cand_crop = detect_timetable_crop(region, None)
            cand_abs_x = rx + cand_crop.x
            cand_abs_y = ry + cand_crop.y
            if isinstance(crop_box, dict) and ry == 0 and abs(cand_abs_y - crop_box.get("y", -1)) < 25:
                continue
            cand_grid = analyze_table_grid(cand_crop.image)
            header_cells = sorted([c for c in cand_grid.cells if c.row == 0], key=lambda c: c.column)
            header_joined = " ".join(
                " ".join(t for _y, t in _box_lines(words, cand_abs_x + c.x, cand_abs_x + c.x + c.width, cand_abs_y + c.y, cand_abs_y + c.y + c.height))
                for c in header_cells
            ).lower()
            if "subject" in header_joined and any(k in header_joined for k in ("faculty", "teacher", "instructor", "staff")):
                grid = cand_grid
                abs_x = cand_abs_x
                abs_y = cand_abs_y
                break
        except (CropDetectionError, GridDetectionError):
            continue

    if grid is None:
        return base

    y_edges = [0]
    for height in grid.row_heights:
        y_edges.append(y_edges[-1] + height)

    header_cells = sorted([c for c in grid.cells if c.row == 0], key=lambda c: c.column)
    col_bands: list[tuple[str, str, int, int]] = []
    for cell in header_cells:
        label = " ".join(
            t for _y, t in _box_lines(words, abs_x + cell.x, abs_x + cell.x + cell.width, abs_y + y_edges[0], abs_y + y_edges[1])
        ).strip()
        low = label.lower()
        if "code" in low:
            role = "code"
        elif "subject" in low:
            role = "subject"
        elif any(k in low for k in ("faculty", "teacher", "instructor", "staff")):
            role = "faculty"
        elif label:
            role = "batch"
        else:
            role = "other"
        col_bands.append((role, label, abs_x + cell.x, abs_x + cell.x + cell.width))

    subjects: list[dict] = []
    faculty: list[dict] = []
    relationships: list[dict] = []
    room_hint = (detail or {}).get("room", "")
    active_batch_subject: tuple[str, str] | None = None

    for row_idx in range(1, grid.row_count):
        ry0 = abs_y + y_edges[row_idx]
        ry1 = abs_y + y_edges[row_idx + 1]
        code_lines: list[str] = []
        subject_lines: list[tuple[float, str]] = []
        faculty_lines: list[tuple[float, str]] = []
        batch_cells: list[tuple[str, str]] = []

        for role, label, cx0, cx1 in col_bands:
            lines_in_cell = _box_lines(words, cx0, cx1, ry0, ry1)
            cell_text = "\n".join(txt for _y, txt in lines_in_cell)
            if role == "code":
                code_lines.extend(txt for _y, txt in lines_in_cell if txt)
            elif role == "subject":
                subject_lines.extend(lines_in_cell)
            elif role == "faculty":
                faculty_lines.extend(lines_in_cell)
            elif role == "batch":
                batch_cells.append((label, cell_text))

        # Left side: course code + subject + primary faculty.
        row_faculty = _split_faculty_names("\n".join(txt for _y, txt in faculty_lines))
        for fname in row_faculty:
            faculty.append({
                "name": fname,
                "abbreviation": "",
                "confidence": 0.95,
                "evidence": f"Legend row {row_idx}: {fname}",
            })
        if subject_lines:
            paired_map: dict[int, list[str]] = {}
            for s_idx, fname in _pair_subject_faculty(subject_lines, row_faculty, faculty_lines):
                paired_map.setdefault(s_idx, []).append(fname)
            for s_idx, (_sy, sname) in enumerate(subject_lines):
                scode = code_lines[s_idx] if s_idx < len(code_lines) else (code_lines[0] if len(code_lines) == 1 else "")
                subjects.append({
                    "name": sname,
                    "code": scode,
                    "abbreviation": "",
                    "confidence": 0.95,
                    "evidence": f"{scode} {sname}".strip(),
                })
                for fname in paired_map.get(s_idx, []):
                    relationships.append({
                        "subject_name": sname,
                        "subject_code": scode,
                        "subject_abbreviation": "",
                        "faculty_name": fname,
                        "faculty_abbreviation": "",
                        "batch": "",
                        "room": room_hint,
                        "confidence": 0.95,
                        "evidence": f"{scode} {sname} - {fname}".strip(),
                    })

        # Right side: lab / split-batch sub-header banners + per-batch faculty rows.
        banner_text = " ".join(" ".join(txt.split()) for _b, txt in batch_cells if txt.strip()).strip()
        if banner_text:
            if not _HAS_FACULTY_TITLE_RE.search(banner_text):
                code_match = _CODE_PREFIX_RE.match(banner_text)
                bcode = code_match.group(1) if code_match else ""
                bname = code_match.group(2) if code_match else banner_text
                active_batch_subject = (bcode, bname)
                subjects.append({
                    "name": bname,
                    "code": bcode,
                    "abbreviation": "",
                    "confidence": 0.92,
                    "evidence": banner_text,
                })
            elif active_batch_subject:
                bcode, bname = active_batch_subject
                for batch_label, cell_text in batch_cells:
                    for fname in _split_faculty_names(cell_text):
                        faculty.append({
                            "name": fname,
                            "abbreviation": "",
                            "confidence": 0.92,
                            "evidence": f"{batch_label}: {fname}",
                        })
                        relationships.append({
                            "subject_name": bname,
                            "subject_code": bcode,
                            "subject_abbreviation": "",
                            "faculty_name": fname,
                            "faculty_abbreviation": "",
                            "batch": batch_label,
                            "room": room_hint,
                            "confidence": 0.92,
                            "evidence": f"{bcode} {bname} ({batch_label}) - {fname}".strip(),
                        })

    return normalize_page_extraction({
        "subjects": subjects,
        "faculty": faculty,
        "relationships": relationships,
        "page_details": [detail] if detail else [],
    })


def merge_page_extractions(primary: dict, secondary: dict) -> dict:
    """Merge AI and deterministic page extractions while enriching abbreviations and avoiding duplicates."""
    merged_subjects = [dict(item) for item in primary.get("subjects", [])]
    for item in secondary.get("subjects", []):
        code_cf = item.get("code", "").casefold()
        name_cf = item.get("name", "").casefold()
        match = next(
            (
                cur for cur in merged_subjects
                if (code_cf and cur.get("code", "").casefold() == code_cf and cur.get("name", "").casefold() == name_cf)
                or (not code_cf and name_cf and cur.get("name", "").casefold() == name_cf)
            ),
            None,
        )
        if match:
            if not match.get("abbreviation") and item.get("abbreviation"):
                match["abbreviation"] = item["abbreviation"]
        else:
            merged_subjects.append(dict(item))

    merged_faculty = [dict(item) for item in primary.get("faculty", [])]
    for item in secondary.get("faculty", []):
        name_cf = item.get("name", "").casefold()
        match = next((cur for cur in merged_faculty if name_cf and cur.get("name", "").casefold() == name_cf), None)
        if match:
            if not match.get("abbreviation") and item.get("abbreviation"):
                match["abbreviation"] = item["abbreviation"]
        else:
            merged_faculty.append(dict(item))

    # Propagate known subject abbreviations onto relationships missing abbreviation.
    abbr_by_code = {s["code"].casefold(): s["abbreviation"] for s in merged_subjects if s.get("code") and s.get("abbreviation")}
    abbr_by_name = {s["name"].casefold(): s["abbreviation"] for s in merged_subjects if s.get("name") and s.get("abbreviation")}
    merged_rels = [dict(item) for item in primary.get("relationships", [])] + [dict(item) for item in secondary.get("relationships", [])]
    for rel in merged_rels:
        if not rel.get("subject_abbreviation"):
            rel["subject_abbreviation"] = (
                abbr_by_code.get(rel.get("subject_code", "").casefold())
                or abbr_by_name.get(rel.get("subject_name", "").casefold())
                or ""
            )

    p_details = primary.get("page_details") or []
    s_details = secondary.get("page_details") or []
    if p_details and s_details:
        combined_detail = dict(p_details[0])
        for key, value in s_details[0].items():
            if not combined_detail.get(key) and value:
                combined_detail[key] = value
        merged_details = [combined_detail]
    else:
        merged_details = list(p_details or s_details)

    return normalize_page_extraction({
        "subjects": merged_subjects,
        "faculty": merged_faculty,
        "relationships": merged_rels,
        "page_details": merged_details,
    })


def normalize_page_extraction(raw: object) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("The page analysis must be a JSON object.")

    def clean_items(key: str, fields: tuple[str, ...]) -> list[dict]:
        value = raw.get(key, [])
        if not isinstance(value, list):
            raise ValueError(f"{key} must be an array.")
        result: list[dict] = []
        seen: set[tuple[str, ...]] = set()
        for item in value[:500]:
            if not isinstance(item, dict):
                continue
            cleaned: dict[str, Any] = {field: " ".join(str(item.get(field) or "").split()) for field in fields}
            identity = tuple(cleaned[field].casefold() for field in fields)
            if not any(identity) or identity in seen:
                continue
            seen.add(identity)
            confidence = item.get("confidence", 0.5)
            try:
                cleaned["confidence"] = max(0.0, min(1.0, float(confidence)))
            except (TypeError, ValueError):
                cleaned["confidence"] = 0.5
            cleaned["evidence"] = " ".join(str(item.get("evidence") or "").split())[:500]
            cleaned["verification_status"] = "unverified"
            result.append(cleaned)
        return result

    subjects = clean_items("subjects", ("name", "code", "abbreviation"))
    faculty = clean_items("faculty", ("name", "abbreviation"))
    relationships = clean_items(
        "relationships",
        (
            "subject_name",
            "subject_code",
            "subject_abbreviation",
            "faculty_name",
            "faculty_abbreviation",
            "batch",
            "room",
        ),
    )
    return {
        "subjects": subjects,
        "faculty": faculty,
        "relationships": relationships,
        "page_details": clean_items(
            "page_details",
            ("class_name", "stream", "section", "semester", "academic_session", "room", "department", "class_teacher"),
        ),
        "verification_status": "unverified",
    }
