import base64
from unittest.mock import AsyncMock, patch

import cv2
import numpy as np

import app.database as database_module
import app.document_api as document_api
import app.ollama_client as ollama_client
from app.grid import GridCell
from app.mcp_server import analyze_faculty_table, get_timetable, upload_image, verify_faculty_extraction
from app.page_analysis import (
    extract_legend_from_page,
    extract_page_metadata_hints,
    format_ocr_lines,
    map_pdf_words_to_cells,
    merge_page_extractions,
)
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


def test_extract_legend_from_page_parses_ruled_faculty_and_batches():
    img = np.full((700, 1200, 3), 255, dtype=np.uint8)
    # Main top timetable grid (y=50..250).
    for x in [60, 400, 800, 1140]:
        cv2.line(img, (x, 50), (x, 250), (0, 0, 0), 2)
    for y in [50, 150, 250]:
        cv2.line(img, (60, y), (1140, y), (0, 0, 0), 2)
    # Bottom faculty legend grid (y=300..620) with Sub Code | Subject | Faculty/Sign | A1 | A2.
    xs = [60, 200, 480, 740, 940, 1140]
    for x in xs:
        cv2.line(img, (x, 300), (x, 620), (0, 0, 0), 2)
    ys = [300, 360, 480, 620]
    for y in ys:
        cv2.line(img, (60, y), (1140, y), (0, 0, 0), 2)

    words = [
        {"text": "Sub", "bbox": [75, 315, 110, 340]},
        {"text": "Code", "bbox": [115, 315, 170, 340]},
        {"text": "Subject", "bbox": [220, 315, 320, 340]},
        {"text": "Faculty/Sign", "bbox": [500, 315, 650, 340]},
        {"text": "A1", "bbox": [780, 315, 820, 340]},
        {"text": "A2", "bbox": [980, 315, 1020, 340]},
        # Row 1 left + right batch subject banner (across A1..A2).
        {"text": "1BCS303", "bbox": [75, 390, 175, 415]},
        {"text": "Digital", "bbox": [220, 390, 290, 415]},
        {"text": "Design", "bbox": [298, 390, 370, 415]},
        {"text": "Prof.", "bbox": [500, 385, 550, 410]},
        {"text": "Abdul", "bbox": [556, 385, 620, 410]},
        {"text": "Ashiq", "bbox": [626, 385, 685, 410]},
        {"text": "O", "bbox": [690, 385, 710, 410]},
        {"text": "K", "bbox": [500, 420, 520, 445]},
        {"text": "1BCSL306", "bbox": [770, 395, 890, 420]},
        {"text": "Data", "bbox": [910, 395, 960, 420]},
        {"text": "Lab", "bbox": [970, 395, 1020, 420]},
        # Row 2 left + right A1/A2 faculty.
        {"text": "1BCS304", "bbox": [75, 520, 175, 545]},
        {"text": "Operating", "bbox": [220, 520, 330, 545]},
        {"text": "Systems", "bbox": [338, 520, 440, 545]},
        {"text": "Ms.", "bbox": [500, 520, 535, 545]},
        {"text": "Greeshmitha", "bbox": [540, 520, 690, 545]},
        {"text": "Prof.", "bbox": [755, 510, 800, 535]},
        {"text": "Vijay", "bbox": [806, 510, 860, 535]},
        {"text": "Prof.", "bbox": [755, 555, 800, 580]},
        {"text": "Pratima", "bbox": [806, 555, 885, 580]},
        {"text": "Prof.", "bbox": [955, 520, 1000, 545]},
        {"text": "Raju", "bbox": [1006, 520, 1060, 545]},
    ]
    ocr_layout = {
        "source": "pdf_text",
        "text": "Class : 3rd semester (AINDS)-A Room No. : CV 301 Class Teacher : Ms. Greeshmitha Session : AY 2026-2027",
        "words": words,
        "layout": {"width": 1200, "height": 700},
    }
    crop_box = {"x": 60, "y": 50, "width": 1080, "height": 200}

    assert "Operating Systems" in format_ocr_lines(ocr_layout)
    extracted = extract_legend_from_page(img, ocr_layout, crop_box)
    faculty_names = {f["name"] for f in extracted["faculty"]}
    subject_codes = {s["code"] for s in extracted["subjects"] if s["code"]}
    assert {"1BCS303", "1BCSL306", "1BCS304"} <= subject_codes
    assert {"Prof. Abdul Ashiq O K", "Ms. Greeshmitha", "Prof. Vijay", "Prof. Pratima", "Prof. Raju"} <= faculty_names
    assert any(r["batch"] == "A1" and r["subject_code"] == "1BCSL306" and r["faculty_name"] == "Prof. Vijay" for r in extracted["relationships"])
    assert any(r["batch"] == "A2" and r["subject_code"] == "1BCSL306" and r["faculty_name"] == "Prof. Raju" for r in extracted["relationships"])

    merged = merge_page_extractions({"subjects": [{"name": "Operating Systems", "code": "1BCS304", "abbreviation": "OS"}], "faculty": [], "relationships": [], "page_details": []}, extracted)
    os_subj = next(s for s in merged["subjects"] if s["code"] == "1BCS304")
    assert os_subj["abbreviation"] == "OS"
