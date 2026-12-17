from __future__ import annotations

import re
from typing import Any

from ..core.database import database, parse_json_field
from .schedule_parser import format_minutes, normalize_day, parse_time_point, sync_timetable_schedule


def _canonical_room(room: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (room or "").lower())


def _canonical_faculty_key(name: str, abbr: str) -> str:
    base = name.strip() or abbr.strip()
    return re.sub(r"\s+", " ", base.lower())


def _time_window(start_time: str, end_time: str | None) -> tuple[int, int]:
    start_min = parse_time_point(start_time)
    if end_time:
        end_min = parse_time_point(end_time)
        if end_min <= start_min:
            raise ValueError("end_time must be after start_time.")
    else:
        end_min = start_min + 1
    return start_min, end_min


def reindex_all_schedules() -> dict[str, Any]:
    """Rebuild normalized schedule_slots for all timetables that have an extracted version."""
    with database() as connection:
        rows = connection.execute(
            "SELECT DISTINCT timetable_id FROM core.timetable_versions"
        ).fetchall()
    indexed: dict[str, int] = {}
    for row in rows:
        tt_id = row["timetable_id"]
        indexed[tt_id] = sync_timetable_schedule(tt_id)
    return {
        "timetables_indexed": len(indexed),
        "total_slots": sum(indexed.values()),
        "slots_per_timetable": indexed,
    }


def query_schedule_slots(
    *,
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
) -> dict[str, Any]:
    clauses: list[str] = []
    params: list[Any] = []

    if not include_breaks:
        clauses.append("is_break = FALSE")
    if approved_only:
        clauses.append("verification_status = 'approved'")
    if day:
        norm_day = normalize_day(day)
        if not norm_day:
            raise ValueError(f"Unrecognized day of week: {day!r}")
        clauses.append("day_of_week = %s")
        params.append(norm_day[0])
    if start_time:
        win_start, win_end = _time_window(start_time, end_time)
        clauses.append("start_minutes < %s AND end_minutes > %s")
        params.extend([win_end, win_start])
    for col, val in (
        ("semester", semester),
        ("section", section),
        ("stream", stream),
        ("room", room),
    ):
        if val:
            clauses.append(f"LOWER({col}) LIKE %s")
            params.append(f"%{val.strip().lower()}%")
    if subject:
        pat = f"%{subject.strip().lower()}%"
        clauses.append("(LOWER(subject_text) LIKE %s OR LOWER(subject_code) LIKE %s OR LOWER(raw_text) LIKE %s)")
        params.extend([pat, pat, pat])
    if faculty:
        pat = f"%{faculty.strip().lower()}%"
        clauses.append("(LOWER(faculty_name) LIKE %s OR LOWER(faculty_abbr) LIKE %s)")
        params.extend([pat, pat])

    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    with database() as connection:
        rows = connection.execute(
            f"""SELECT timetable_id, verification_status, day_of_week, slot_label,
                       start_time, end_time, start_minutes, end_minutes, is_break,
                       subject_text, subject_code, faculty_name, faculty_abbr,
                       room, batch, class_name, stream, section, semester, academic_session
                FROM schedule.schedule_slots {where}
                ORDER BY day_order, start_minutes, section, batch""",
            params,
        ).fetchall()
    return {"count": len(rows), "slots": [dict(row) for row in rows]}


def _collect_known_faculty(verified_only: bool) -> dict[str, dict[str, Any]]:
    roster: dict[str, dict[str, Any]] = {}
    with database() as connection:
        pe_rows = connection.execute(
            """SELECT p.timetable_id, p.extraction_json, p.verification_status
               FROM core.page_extractions p
               WHERE p.id = (SELECT MAX(p2.id) FROM core.page_extractions p2 WHERE p2.timetable_id = p.timetable_id)"""
        ).fetchall()
        for row in pe_rows:
            if verified_only and row["verification_status"] != "verified":
                continue
            data = parse_json_field(row["extraction_json"], {})
            for fac in data.get("faculty") or []:
                name = str(fac.get("name") or "").strip()
                abbr = str(fac.get("abbreviation") or "").strip()
                if not name and not abbr:
                    continue
                key = _canonical_faculty_key(name, abbr)
                if key not in roster:
                    roster[key] = {
                        "name": name or abbr,
                        "abbreviation": abbr,
                        "verification_status": row["verification_status"],
                    }

        slot_rows = connection.execute(
            "SELECT DISTINCT faculty_name, faculty_abbr, verification_status FROM schedule.schedule_slots WHERE is_break = FALSE AND (faculty_name != '' OR faculty_abbr != '')"
        ).fetchall()
        for row in slot_rows:
            if verified_only and row["verification_status"] != "approved":
                continue
            name = row["faculty_name"].strip()
            abbr = row["faculty_abbr"].strip()
            key = _canonical_faculty_key(name, abbr)
            if key not in roster:
                roster[key] = {
                    "name": name or abbr,
                    "abbreviation": abbr,
                    "verification_status": row["verification_status"],
                }
    return roster


def find_free_faculty(
    day: str,
    start_time: str,
    end_time: str | None = None,
    *,
    verified_only: bool = False,
) -> dict[str, Any]:
    norm_day = normalize_day(day)
    if not norm_day:
        raise ValueError(f"Unrecognized day of week: {day!r}")
    win_start, win_end = _time_window(start_time, end_time)
    roster = _collect_known_faculty(verified_only)

    with database() as connection:
        busy_rows = connection.execute(
            """SELECT timetable_id, start_time, end_time, subject_text, subject_code,
                      faculty_name, faculty_abbr, room, batch, semester, section
               FROM schedule.schedule_slots
               WHERE is_break = FALSE AND day_of_week = %s AND start_minutes < %s AND end_minutes > %s""",
            (norm_day[0], win_end, win_start),
        ).fetchall()

    busy_by_key: dict[str, list[dict[str, Any]]] = {}
    for row in busy_rows:
        f_name = row["faculty_name"].strip()
        f_abbr = row["faculty_abbr"].strip()
        if not f_name and not f_abbr:
            continue
        key = _canonical_faculty_key(f_name, f_abbr)
        busy_by_key.setdefault(key, []).append(dict(row))

    free: list[dict[str, Any]] = []
    busy: list[dict[str, Any]] = []
    for key, info in sorted(roster.items(), key=lambda item: item[1]["name"].lower()):
        if key in busy_by_key:
            busy.append({**info, "assignments": busy_by_key[key]})
        else:
            free.append(info)

    return {
        "day": norm_day[0],
        "window": {"start_time": format_minutes(win_start), "end_time": format_minutes(win_end)},
        "free_count": len(free),
        "busy_count": len(busy),
        "free_faculty": free,
        "busy_faculty": busy,
    }


def find_free_rooms(
    day: str,
    start_time: str,
    end_time: str | None = None,
) -> dict[str, Any]:
    norm_day = normalize_day(day)
    if not norm_day:
        raise ValueError(f"Unrecognized day of week: {day!r}")
    win_start, win_end = _time_window(start_time, end_time)

    known_rooms: dict[str, str] = {}
    with database() as connection:
        for row in connection.execute("SELECT DISTINCT room FROM schedule.schedule_slots WHERE room != ''").fetchall():
            canon = _canonical_room(row["room"])
            if canon and canon not in known_rooms:
                known_rooms[canon] = row["room"].strip()
        for row in connection.execute("SELECT metadata_json FROM core.timetables").fetchall():
            meta = parse_json_field(row["metadata_json"], {})
            room = str(meta.get("room") or "").strip()
            canon = _canonical_room(room)
            if canon and canon not in known_rooms:
                known_rooms[canon] = room

        occupied_rows = connection.execute(
            """SELECT timetable_id, room, start_time, end_time, subject_text, subject_code,
                      faculty_name, batch, semester, section
               FROM schedule.schedule_slots
               WHERE is_break = FALSE AND room != '' AND day_of_week = %s AND start_minutes < %s AND end_minutes > %s""",
            (norm_day[0], win_end, win_start),
        ).fetchall()

    occupied_by_canon: dict[str, list[dict[str, Any]]] = {}
    for row in occupied_rows:
        canon = _canonical_room(row["room"])
        if canon:
            occupied_by_canon.setdefault(canon, []).append(dict(row))

    free_rooms = [name for canon, name in sorted(known_rooms.items(), key=lambda x: x[1].lower()) if canon not in occupied_by_canon]
    occupied_rooms = [
        {"room": known_rooms.get(canon, assignments[0]["room"]), "bookings": assignments}
        for canon, assignments in sorted(occupied_by_canon.items())
    ]
    return {
        "day": norm_day[0],
        "window": {"start_time": format_minutes(win_start), "end_time": format_minutes(win_end)},
        "free_count": len(free_rooms),
        "occupied_count": len(occupied_rooms),
        "free_rooms": free_rooms,
        "occupied_rooms": occupied_rooms,
    }


def get_faculty_schedule(faculty_query: str, day: str | None = None) -> dict[str, Any]:
    cleaned = faculty_query.strip()
    if not cleaned:
        raise ValueError("faculty_query cannot be empty.")
    result = query_schedule_slots(faculty=cleaned, day=day, include_breaks=False)
    total_minutes = sum(max(0, s["end_minutes"] - s["start_minutes"]) for s in result["slots"])
    return {
        "query": cleaned,
        "day": day,
        "session_count": result["count"],
        "total_hours": round(total_minutes / 60.0, 2),
        "slots": result["slots"],
    }


def weekly_workload_audit(approved_only: bool = False) -> dict[str, Any]:
    where = "WHERE is_break = FALSE" + (" AND verification_status = 'approved'" if approved_only else "")
    with database() as connection:
        rows = connection.execute(
            f"""SELECT faculty_name, faculty_abbr, subject_text, start_minutes, end_minutes, timetable_id
                FROM schedule.schedule_slots {where}"""
        ).fetchall()

    per_faculty: dict[str, dict[str, Any]] = {}
    unassigned_slots = 0
    for row in rows:
        name = row["faculty_name"].strip()
        abbr = row["faculty_abbr"].strip()
        if not name and not abbr:
            unassigned_slots += 1
            continue
        key = _canonical_faculty_key(name, abbr)
        entry = per_faculty.setdefault(
            key,
            {
                "faculty_name": name or abbr,
                "faculty_abbr": abbr,
                "session_count": 0,
                "total_hours": 0.0,
                "_minutes": 0,
                "subjects": set(),
            },
        )
        entry["session_count"] += 1
        entry["_minutes"] += max(0, row["end_minutes"] - row["start_minutes"])
        if row["subject_text"]:
            entry["subjects"].add(row["subject_text"])

    audit: list[dict[str, Any]] = []
    for entry in sorted(per_faculty.values(), key=lambda x: (-x["_minutes"], x["faculty_name"].lower())):
        audit.append({
            "faculty_name": entry["faculty_name"],
            "faculty_abbr": entry["faculty_abbr"],
            "session_count": entry["session_count"],
            "total_hours": round(entry.pop("_minutes") / 60.0, 2),
            "subjects": sorted(entry["subjects"]),
        })

    return {
        "faculty_count": len(audit),
        "unassigned_slots": unassigned_slots,
        "workload": audit,
    }


def detect_schedule_clashes(approved_only: bool = False) -> dict[str, Any]:
    where = "WHERE is_break = FALSE" + (" AND verification_status = 'approved'" if approved_only else "")
    with database() as connection:
        rows = [
            dict(r)
            for r in connection.execute(
                f"""SELECT id, timetable_id, day_of_week, day_order, start_time, end_time,
                           start_minutes, end_minutes, subject_text, faculty_name, faculty_abbr,
                           room, batch, semester, section
                    FROM schedule.schedule_slots {where}
                    ORDER BY day_order, start_minutes"""
            ).fetchall()
        ]

    faculty_clashes: list[dict[str, Any]] = []
    room_clashes: list[dict[str, Any]] = []
    unmapped_slots: list[dict[str, Any]] = []

    seen_fac_pairs: set[tuple[int, int]] = set()
    seen_room_pairs: set[tuple[int, int]] = set()

    for idx, left in enumerate(rows):
        if not left["faculty_name"].strip() and not left["faculty_abbr"].strip():
            unmapped_slots.append({
                "timetable_id": left["timetable_id"],
                "day_of_week": left["day_of_week"],
                "start_time": left["start_time"],
                "end_time": left["end_time"],
                "subject_text": left["subject_text"],
                "section": left["section"],
            })
        for right in rows[idx + 1 :]:
            if left["day_of_week"] != right["day_of_week"]:
                continue
            if not (left["start_minutes"] < right["end_minutes"] and right["start_minutes"] < left["end_minutes"]):
                continue
            # Same timetable same cell multi-batch labs do not clash with each other by faculty unless same faculty!
            l_fac = _canonical_faculty_key(left["faculty_name"], left["faculty_abbr"])
            r_fac = _canonical_faculty_key(right["faculty_name"], right["faculty_abbr"])
            if l_fac and l_fac == r_fac:
                pair = (left["id"], right["id"])
                if pair not in seen_fac_pairs:
                    seen_fac_pairs.add(pair)
                    faculty_clashes.append({
                        "faculty_name": left["faculty_name"] or left["faculty_abbr"],
                        "day_of_week": left["day_of_week"],
                        "overlap": f"{max(left['start_minutes'], right['start_minutes']) // 60:02d}:{max(left['start_minutes'], right['start_minutes']) % 60:02d}-"
                                   f"{min(left['end_minutes'], right['end_minutes']) // 60:02d}:{min(left['end_minutes'], right['end_minutes']) % 60:02d}",
                        "slots": [left, right],
                    })

            l_room = _canonical_room(left["room"])
            r_room = _canonical_room(right["room"])
            if l_room and l_room == r_room:
                # Two distinct classes/timetables using the exact same room simultaneously.
                if left["timetable_id"] != right["timetable_id"] or left["batch"] == right["batch"]:
                    pair = (left["id"], right["id"])
                    if pair not in seen_room_pairs:
                        seen_room_pairs.add(pair)
                        room_clashes.append({
                            "room": left["room"],
                            "day_of_week": left["day_of_week"],
                            "overlap": f"{max(left['start_minutes'], right['start_minutes']) // 60:02d}:{max(left['start_minutes'], right['start_minutes']) % 60:02d}-"
                                       f"{min(left['end_minutes'], right['end_minutes']) // 60:02d}:{min(left['end_minutes'], right['end_minutes']) % 60:02d}",
                            "slots": [left, right],
                        })

    return {
        "faculty_clash_count": len(faculty_clashes),
        "room_clash_count": len(room_clashes),
        "unmapped_slot_count": len(unmapped_slots),
        "faculty_clashes": faculty_clashes,
        "room_clashes": room_clashes,
        "unmapped_slots": unmapped_slots,
    }


def build_campus_schedule_workbook(approved_only: bool = False) -> bytes:
    """Export a multi-sheet .xlsx report with timetables overview, master slots, workload, and clash audit."""
    from io import BytesIO
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    bold = Font(name="Aptos", size=11, bold=True)
    regular = Font(name="Aptos", size=11)

    def write_table(sheet, headers: list[str], data_rows: list[list[Any]]) -> None:
        sheet.append(headers)
        for col_idx in range(1, len(headers) + 1):
            sheet.cell(1, col_idx).font = bold
        for row_vals in data_rows:
            sheet.append(row_vals)
        for row_cells in sheet.iter_rows(min_row=2):
            for cell in row_cells:
                cell.font = regular
        for col_idx, header in enumerate(headers, start=1):
            max_len = max([len(str(header)), *(len(str(r[col_idx - 1] or "")) for r in data_rows)], default=10)
            col_letter = sheet.cell(1, col_idx).column_letter
            sheet.column_dimensions[col_letter].width = min(48, max(12, max_len + 3))

    # Sheet 1: Timetables Overview
    ws_overview = wb.active
    if ws_overview is None:
        raise RuntimeError("Workbook has no active worksheet.")
    ws_overview.title = "Timetables Overview"
    with database() as connection:
        tt_rows = connection.execute(
            """SELECT t.id, t.metadata_json, d.filename, p.page_number, p.crop_status,
                      (SELECT verification_status FROM core.timetable_versions v
                       WHERE v.timetable_id = t.id ORDER BY version_number DESC LIMIT 1) AS verification_status,
                      (SELECT COUNT(*) FROM schedule.schedule_slots s
                       WHERE s.timetable_id = t.id AND s.is_break = FALSE) AS slot_count
               FROM core.timetables t
               JOIN core.pages p ON p.id = t.page_id
               JOIN core.documents d ON d.id = p.document_id
               ORDER BY d.uploaded_at DESC, p.page_number"""
        ).fetchall()
    overview_data = []
    for row in tt_rows:
        status = row["verification_status"] or "unverified"
        if approved_only and status != "approved":
            continue
        meta = parse_json_field(row["metadata_json"], {})
        overview_data.append([
            row["id"],
            row["filename"],
            row["page_number"],
            meta.get("semester") or "",
            meta.get("stream") or "",
            meta.get("section") or "",
            meta.get("room") or "",
            row["crop_status"],
            status,
            row["slot_count"],
        ])
    write_table(
        ws_overview,
        ["Timetable ID", "Document", "Page", "Semester", "Stream", "Section", "Room", "Crop Status", "Verification", "Slots"],
        overview_data,
    )

    # Sheet 2: Master Schedule
    ws_slots = wb.create_sheet("Master Schedule")
    slots_res = query_schedule_slots(include_breaks=False, approved_only=approved_only)
    write_table(
        ws_slots,
        ["Day", "Start", "End", "Semester", "Section", "Subject", "Code", "Faculty", "Abbr", "Room", "Batch", "Status"],
        [
            [
                s["day_of_week"], s["start_time"], s["end_time"], s["semester"], s["section"],
                s["subject_text"], s["subject_code"], s["faculty_name"], s["faculty_abbr"],
                s["room"], s["batch"], s["verification_status"],
            ]
            for s in slots_res["slots"]
        ],
    )

    # Sheet 3: Faculty Workload
    ws_work = wb.create_sheet("Faculty Workload")
    work_res = weekly_workload_audit(approved_only=approved_only)
    write_table(
        ws_work,
        ["Faculty Name", "Abbreviation", "Sessions", "Weekly Hours", "Subjects"],
        [
            [w["faculty_name"], w["faculty_abbr"], w["session_count"], w["total_hours"], ", ".join(w["subjects"])]
            for w in work_res["workload"]
        ],
    )

    # Sheet 4: Clash Audit
    ws_clashes = wb.create_sheet("Clash Audit")
    clash_res = detect_schedule_clashes(approved_only=approved_only)
    clash_rows: list[list[Any]] = []
    for c in clash_res["faculty_clashes"]:
        sections = " vs ".join(s.get("section") or s["timetable_id"][:8] for s in c["slots"])
        clash_rows.append(["Faculty Clash", c["day_of_week"], c["overlap"], c["faculty_name"], sections])
    for c in clash_res["room_clashes"]:
        sections = " vs ".join(s.get("section") or s["timetable_id"][:8] for s in c["slots"])
        clash_rows.append(["Room Clash", c["day_of_week"], c["overlap"], c["room"], sections])
    for u in clash_res["unmapped_slots"]:
        clash_rows.append(["Unmapped Slot", u["day_of_week"], f"{u['start_time']}-{u['end_time']}", u["subject_text"], u["section"]])
    write_table(
        ws_clashes,
        ["Issue Type", "Day", "Window", "Entity / Subject", "Details"],
        clash_rows,
    )

    out = BytesIO()
    wb.save(out)
    return out.getvalue()

