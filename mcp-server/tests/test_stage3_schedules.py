import base64
from unittest.mock import patch

import cv2
import numpy as np

import app.database as database_module
import app.document_api as document_api
from app.mcp_server import (
    approve_timetable,
    detect_schedule_clashes,
    find_free_faculty,
    find_free_rooms,
    get_faculty_schedule,
    get_weekly_workload_audit,
    query_timetable_slots,
    reindex_schedules,
    save_timetable_corrections,
    upload_image,
    verify_faculty_extraction,
)
from app.schedule_parser import parse_cell_segments, parse_time_range, parse_timetable_slots


async def _inline_threadpool(fn, *args):
    return fn(*args)


def _run_coro(coro):
    try:
        coro.send(None)
    except StopIteration as exc:
        return exc.value
    raise AssertionError("Coroutine yielded unexpectedly")


def _make_grid_png() -> str:
    img = np.full((300, 500, 3), 255, dtype=np.uint8)
    for x in [40, 180, 320, 460]:
        cv2.line(img, (x, 40), (x, 260), (0, 0, 0), 2)
    for y in [40, 110, 185, 260]:
        cv2.line(img, (40, y), (460, y), (0, 0, 0), 2)
    ok, encoded = cv2.imencode(".png", img)
    assert ok
    return base64.b64encode(encoded.tobytes()).decode("ascii")


def test_parse_time_range_handles_college_formats():
    assert parse_time_range("08:00- 09:00 AM") == ("08:00", "09:00", 480, 540)
    assert parse_time_range("11:20 - 12:20 PM") == ("11:20", "12:20", 680, 740)
    assert parse_time_range("12:20- 13:00 PM") == ("12:20", "13:00", 740, 780)
    assert parse_time_range("02:00 - 03:00") == ("14:00", "15:00", 840, 900)


def test_parse_timetable_slots_splits_labs_ignores_breaks_and_maps_faculty():
    table = {
        "row_count": 3,
        "column_count": 5,
        "cells": [
            {"row": 0, "column": 0, "rowspan": 1, "colspan": 1, "text": "Day"},
            {"row": 0, "column": 1, "rowspan": 1, "colspan": 1, "text": "08:00- 09:00 AM"},
            {"row": 0, "column": 2, "rowspan": 1, "colspan": 1, "text": "10:00- 10:20 AM"},
            {"row": 0, "column": 3, "rowspan": 1, "colspan": 1, "text": "10:20 - 11:20 AM"},
            {"row": 0, "column": 4, "rowspan": 1, "colspan": 1, "text": "11:20 - 12:20 PM"},
            {"row": 1, "column": 0, "rowspan": 1, "colspan": 1, "text": "Monday"},
            {"row": 1, "column": 1, "rowspan": 1, "colspan": 1, "text": "DSA"},
            {"row": 1, "column": 2, "rowspan": 2, "colspan": 1, "text": "SHORT BREAK"},
            {"row": 1, "column": 3, "rowspan": 1, "colspan": 2, "text": "DSA(A3-503)/GIT(A1-505)/JAVA(A2-506)"},
            {"row": 2, "column": 0, "rowspan": 1, "colspan": 1, "text": "Tuesday"},
            {"row": 2, "column": 1, "rowspan": 1, "colspan": 1, "text": "OS"},
        ],
    }
    extraction = {
        "subjects": [
            {"name": "Data Structures and Applications", "code": "1BCS305", "abbreviation": "DSA"},
            {"name": "Operating Systems", "code": "1BCS304", "abbreviation": "OS"},
        ],
        "faculty": [
            {"name": "Prof. Janvi Rajeev", "abbreviation": "JR"},
            {"name": "Ms. Greeshmitha", "abbreviation": "GR"},
            {"name": "Prof. Apoorva G R", "abbreviation": "AG"},
        ],
        "relationships": [
            {"subject_name": "Data Structures and Applications", "subject_code": "1BCS305", "subject_abbreviation": "DSA", "faculty_name": "Prof. Janvi Rajeev", "faculty_abbreviation": "JR", "batch": ""},
            {"subject_name": "Operating Systems", "subject_code": "1BCS304", "subject_abbreviation": "OS", "faculty_name": "Ms. Greeshmitha", "faculty_abbreviation": "GR", "batch": ""},
            {"subject_name": "Java Lab", "subject_code": "1BCSL302", "subject_abbreviation": "JAVA", "faculty_name": "Prof. Apoorva G R", "faculty_abbreviation": "AG", "batch": "A2"},
        ],
    }
    slots = parse_timetable_slots(table, {"room": "CV 301"}, extraction)
    non_breaks = [s for s in slots if not s["is_break"]]
    breaks = [s for s in slots if s["is_break"]]
    assert len(breaks) == 2
    assert len(non_breaks) == 5

    mon_dsa = [s for s in non_breaks if s["day_of_week"] == "Monday" and s["start_time"] == "08:00"][0]
    assert mon_dsa["faculty_name"] == "Prof. Janvi Rajeev"
    assert mon_dsa["room"] == "CV 301"

    lab_java = [s for s in non_breaks if s["subject_text"] == "JAVA"][0]
    assert lab_java["batch"] == "A2"
    assert lab_java["room"] == "506"
    assert lab_java["start_time"] == "10:20" and lab_java["end_time"] == "12:20"
    assert lab_java["faculty_name"] == "Prof. Apoorva G R"


def test_cross_timetable_queries_free_faculty_rooms_workload_and_clashes(monkeypatch, tmp_path):
    storage = tmp_path / "store"
    monkeypatch.setattr(database_module, "DATABASE_PATH", storage / "timetable_analyzer.sqlite3")
    monkeypatch.setattr(database_module, "STORAGE_ROOT", storage)
    monkeypatch.setattr(database_module, "_initialized", False)
    monkeypatch.setattr(document_api, "STORAGE_ROOT", storage)

    img_b64 = _make_grid_png()
    with patch("starlette.datastructures.run_in_threadpool", _inline_threadpool):
        doc1 = _run_coro(upload_image(image_base64=img_b64, filename="sec_a.png", semester="3", section="A", room="CV 301"))
        doc2 = _run_coro(upload_image(image_base64=img_b64, filename="sec_b.png", semester="3", section="B", room="CV 302"))
    tt1 = doc1["pages"][0]["timetable_id"]
    tt2 = doc2["pages"][0]["timetable_id"]

    table_a = {
        "row_count": 2,
        "column_count": 3,
        "cells": [
            {"row": 0, "column": 0, "text": "Day"},
            {"row": 0, "column": 1, "text": "08:00 - 09:00 AM"},
            {"row": 0, "column": 2, "text": "09:00 - 10:00 AM"},
            {"row": 1, "column": 0, "text": "Monday"},
            {"row": 1, "column": 1, "text": "DSA"},
            {"row": 1, "column": 2, "text": "OS"},
        ],
    }
    table_b = {
        "row_count": 2,
        "column_count": 3,
        "cells": [
            {"row": 0, "column": 0, "text": "Day"},
            {"row": 0, "column": 1, "text": "08:00 - 09:00 AM"},
            {"row": 0, "column": 2, "text": "09:00 - 10:00 AM"},
            {"row": 1, "column": 0, "text": "Monday"},
            {"row": 1, "column": 1, "text": "DSA"},
            {"row": 1, "column": 2, "text": "OS"},
        ],
    }

    with database_module.database() as conn:
        for tt_id, fac1, fac2 in (
            (tt1, "Dr. Ananya Rao", "Prof. Karthik M"),
            (tt2, "Dr. Ananya Rao", "Prof. Sneha K"),
        ):
            ext = {
                "subjects": [
                    {"name": "DSA", "code": "CS301", "abbreviation": "DSA"},
                    {"name": "OS", "code": "CS302", "abbreviation": "OS"},
                ],
                "faculty": [
                    {"name": "Dr. Ananya Rao", "abbreviation": "AR"},
                    {"name": "Prof. Karthik M", "abbreviation": "KM"},
                    {"name": "Prof. Sneha K", "abbreviation": "SK"},
                ],
                "relationships": [
                    {"subject_name": "DSA", "subject_code": "CS301", "subject_abbreviation": "DSA", "faculty_name": fac1, "faculty_abbreviation": ""},
                    {"subject_name": "OS", "subject_code": "CS302", "subject_abbreviation": "OS", "faculty_name": fac2, "faculty_abbreviation": ""},
                ],
                "page_details": [],
            }
            import json
            conn.execute(
                "INSERT INTO page_extractions(timetable_id, model, prompt_version, ocr_json, extraction_json, confidence, verification_status) VALUES (?, 'm', 'full-page-v2', '{}', ?, 0.9, 'verified')",
                (tt_id, json.dumps(ext)),
            )

    _run_coro(save_timetable_corrections(tt1, table_a))
    _run_coro(approve_timetable(tt1))
    # Force tt2 at 08:30 into CV 301 too so both faculty clash and room clash occur
    _run_coro(approve_timetable(tt2, table_b, {"room": "CV 301", "section": "B", "semester": "3"}))

    free_at_830 = _run_coro(find_free_faculty(day="Mon", start_time="08:30", end_time="08:45"))
    free_names = [f["name"] for f in free_at_830["free_faculty"]]
    assert "Dr. Ananya Rao" not in free_names
    assert "Prof. Karthik M" in free_names
    assert "Prof. Sneha K" in free_names

    rooms_at_915 = _run_coro(find_free_rooms(day="Monday", start_time="09:15"))
    assert "CV 301" not in rooms_at_915["free_rooms"]

    ananya_sched = _run_coro(get_faculty_schedule("Ananya"))
    assert ananya_sched["session_count"] == 2
    assert ananya_sched["total_hours"] == 2.0

    audit = _run_coro(get_weekly_workload_audit(approved_only=True))
    assert audit["faculty_count"] == 3
    assert audit["workload"][0]["faculty_name"] == "Dr. Ananya Rao"

    clashes = _run_coro(detect_schedule_clashes(approved_only=True))
    assert clashes["faculty_clash_count"] == 1
    assert clashes["room_clash_count"] >= 1

    slots_res = _run_coro(query_timetable_slots(day="Monday", subject="DSA"))
    assert slots_res["count"] == 2

    reidx = _run_coro(reindex_schedules())
    assert reidx["timetables_indexed"] == 2
