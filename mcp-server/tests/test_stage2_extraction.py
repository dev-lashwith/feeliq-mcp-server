import base64
from unittest.mock import AsyncMock, patch

import cv2
import numpy as np

import app.database as database_module
import app.document_api as document_api
import app.ollama_client as ollama_client
from app.grid import GridCell
from app.mcp_server import analyze_faculty_table, get_timetable, upload_image, verify_faculty_extraction
from app.page_analysis import extract_page_metadata_hints, map_pdf_words_to_cells
from app.processing import extract_table_from_crop


async def _inline_threadpool(fn, *args):
    return fn(*args)


def _run_coro(coro):
    try:
        coro.send(None)
    except StopIteration as exc:
        return exc.value
    raise AssertionError("Coroutine yielded unexpectedly")


def _make_grid_image() -> np.ndarray:
    img = np.full((300, 500, 3), 255, dtype=np.uint8)
    for x in [40, 180, 320, 460]:
        cv2.line(img, (x, 40), (x, 260), (0, 0, 0), 2)
    for y in [40, 110, 185, 260]:
        cv2.line(img, (40, y), (460, y), (0, 0, 0), 2)
    return img


def test_extract_page_metadata_hints_parses_real_college_header():
    text = (
        "DEPARTMENT OF ARTIFICIAL INTELLIGENCE & DATA SCIENCE TTO CTTO HOD "
        "Class : 3rd semester (AINDS)-A Room No. : CV 301 Class Teacher : Ms. Greeshmitha "
        "Session : AY 2026-2027 Sub Code Subject Faculty"
    )
    hints = extract_page_metadata_hints(text)
    assert hints["semester"] == "3rd"
    assert hints["stream"] == "AINDS"
    assert hints["section"] == "A"
    assert hints["room"] == "CV 301"
    assert hints["academic_session"] == "2026-2027"
    assert hints["class_name"] == "3rd semester (AINDS)-A"


def test_map_pdf_words_to_cells_and_fast_path_skip_ollama(monkeypatch):
    img = np.full((220, 420, 3), 255, dtype=np.uint8)
    for x in [0, 140, 280, 419]:
        cv2.line(img, (x, 0), (x, 219), (0, 0, 0), 2)
    for y in [0, 73, 146, 219]:
        cv2.line(img, (0, y), (419, y), (0, 0, 0), 2)
    cv2.putText(img, "X", (200, 190), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 0), 2)

    crop_box = {"x": 50, "y": 80, "width": 420, "height": 220}
    ocr_layout = {
        "source": "pdf_text",
        "words": [
            {"text": "Monday", "bbox": [65, 95, 125, 115]},
            {"text": "DSA", "bbox": [210, 165, 250, 185]},
            {"text": "Lab", "bbox": [210, 190, 250, 210]},
        ],
    }
    calls: list[int] = []
    monkeypatch.setattr(ollama_client, "_call_ollama", lambda _img: (calls.append(1) or "FallbackText"))
    monkeypatch.setattr("asyncio.to_thread", _inline_threadpool)

    table, _warnings, _confidence = _run_coro(
        extract_table_from_crop(img, {"semester": "3"}, ocr_layout=ocr_layout, crop_box=crop_box)
    )
    cell_map = {(c["row"], c["column"]): c["text"] for c in table["cells"]}
    assert cell_map[(0, 0)] == "Monday"
    assert cell_map[(1, 1)] == "DSA\nLab"
    assert cell_map[(2, 1)] == "FallbackText"
    assert len(calls) == 1


def test_analyze_and_verify_full_page_preserves_subjects_relationships_and_autofills_metadata(monkeypatch, tmp_path):
    storage = tmp_path / "store"
    monkeypatch.setattr(database_module, "DATABASE_PATH", storage / "timetable_analyzer.sqlite3")
    monkeypatch.setattr(database_module, "STORAGE_ROOT", storage)
    monkeypatch.setattr(database_module, "_initialized", False)
    monkeypatch.setattr(document_api, "STORAGE_ROOT", storage)

    ok, encoded = cv2.imencode(".png", _make_grid_image())
    assert ok
    img_b64 = base64.b64encode(encoded.tobytes()).decode("ascii")

    with patch("starlette.datastructures.run_in_threadpool", _inline_threadpool):
        uploaded = _run_coro(
            upload_image(image_base64=img_b64, filename="tt.png", section="A")
        )
    tt_id = uploaded["pages"][0]["timetable_id"]

    mock_entities = {
        "subjects": [{"name": "Operating Systems", "code": "1BCS304", "abbreviation": "OS", "confidence": 0.94, "evidence": "1BCS304 Operating Systems"}],
        "faculty": [{"name": "Ms. Greeshmitha", "abbreviation": "GR", "confidence": 0.96, "evidence": "Ms. Greeshmitha"}],
        "relationships": [
            {
                "subject_name": "Operating Systems",
                "subject_code": "1BCS304",
                "subject_abbreviation": "OS",
                "faculty_name": "Ms. Greeshmitha",
                "faculty_abbreviation": "GR",
                "batch": "",
                "room": "CV 301",
                "confidence": 0.92,
                "evidence": "1BCS304 Operating Systems Ms. Greeshmitha",
            }
        ],
        "page_details": [
            {
                "class_name": "3rd semester (AINDS)-A",
                "stream": "AINDS",
                "section": "B",
                "semester": "3",
                "academic_session": "2026-2027",
                "room": "CV 301",
                "department": "AI & DS",
                "class_teacher": "Ms. Greeshmitha",
                "confidence": 0.9,
                "evidence": "Class : 3rd semester (AINDS)-A",
            }
        ],
    }

    with patch("app.document_api.extract_page_entities", new_callable=AsyncMock) as mock_extract:
        mock_extract.return_value = mock_entities
        analyzed = _run_coro(analyze_faculty_table(tt_id))

    assert analyzed["prompt_version"] == "full-page-v2"
    assert analyzed["data"]["subjects"][0]["abbreviation"] == "OS"
    assert analyzed["data"]["relationships"][0]["faculty_name"] == "Ms. Greeshmitha"
    # Existing manual section="A" must NOT be overwritten; missing semester/room/session auto-fill.
    assert analyzed["metadata"]["section"] == "A"
    assert analyzed["metadata"]["semester"] == "3"
    assert analyzed["metadata"]["room"] == "CV 301"
    assert analyzed["metadata"]["academic_session"] == "2026-2027"

    verified = _run_coro(verify_faculty_extraction(tt_id, "verified"))
    assert verified["verification_status"] == "verified"
    assert verified["data"]["subjects"][0]["verification_status"] == "verified"
    assert verified["data"]["relationships"][0]["verification_status"] == "verified"

    snapshot = _run_coro(get_timetable(tt_id))
    assert snapshot["metadata"]["semester"] == "3"
    assert snapshot["page_extraction"]["prompt_version"] == "full-page-v2"
