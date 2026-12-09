from __future__ import annotations

import csv
import io
import re
import shutil
import subprocess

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
            cleaned = {field: " ".join(str(item.get(field) or "").split()) for field in fields}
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
