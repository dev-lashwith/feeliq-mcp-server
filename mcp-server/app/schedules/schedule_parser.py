from __future__ import annotations

import re
from typing import Any

from ..core.database import database, parse_json_field
from ..security.admin_security import current_mcp_actor


_DAYS: dict[str, tuple[str, int]] = {
    "mon": ("Monday", 1),
    "monday": ("Monday", 1),
    "tue": ("Tuesday", 2),
    "tues": ("Tuesday", 2),
    "tuesday": ("Tuesday", 2),
    "wed": ("Wednesday", 3),
    "wednesday": ("Wednesday", 3),
    "thu": ("Thursday", 4),
    "thur": ("Thursday", 4),
    "thurs": ("Thursday", 4),
    "thursday": ("Thursday", 4),
    "fri": ("Friday", 5),
    "friday": ("Friday", 5),
    "sat": ("Saturday", 6),
    "saturday": ("Saturday", 6),
    "sun": ("Sunday", 7),
    "sunday": ("Sunday", 7),
}

_BREAK_KEYWORDS = ("short break", "lunch break", "lunch", "tea break", "recess", "break")
_TIME_RANGE_RE = re.compile(
    r"(\d{1,2})\s*[:.]\s*(\d{2})\s*(am|pm)?\s*[-–—to]+\s*(\d{1,2})\s*[:.]\s*(\d{2})\s*(am|pm)?",
    re.IGNORECASE,
)
_BATCH_ROOM_SEGMENT_RE = re.compile(
    r"([A-Za-z0-9 &.+/\-]{1,30}?)\(\s*([A-Za-z0-9]{1,8})\s*[-–/:]\s*([A-Za-z0-9\-]{2,15})\s*\)"
)


def normalize_day(value: str) -> tuple[str, int] | None:
    cleaned = re.sub(r"[^a-zA-Z]", "", value or "").lower()
    return _DAYS.get(cleaned)


def _to_24h_minutes(hour: int, minute: int, meridiem: str | None) -> int | None:
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    if meridiem:
        tag = meridiem.lower()
        if tag == "pm" and 1 <= hour <= 11:
            hour += 12
        elif tag == "am" and hour == 12:
            hour = 0
    elif 1 <= hour <= 6:
        # Typical academic day timetables write afternoon classes as 01:00-05:00 without PM.
        hour += 12
    return hour * 60 + minute


def format_minutes(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def parse_time_range(text: str) -> tuple[str, str, int, int] | None:
    """Parse strings like '08:00- 09:00 AM', '11:20 - 12:20 PM', or '12:20- 13:00 PM'."""
    match = _TIME_RANGE_RE.search(text or "")
    if not match:
        return None
    h1, m1, mer1, h2, m2, mer2 = match.groups()
    end_min = _to_24h_minutes(int(h2), int(m2), mer2)
    if end_min is None:
        return None
    if mer1:
        start_min = _to_24h_minutes(int(h1), int(m1), mer1)
    elif mer2 and mer2.lower() == "pm" and int(h2) == 12 and int(h1) < 12:
        start_min = _to_24h_minutes(int(h1), int(m1), "am")
    elif mer2 and int(h1) <= int(h2):
        start_min = _to_24h_minutes(int(h1), int(m1), mer2)
    else:
        start_min = _to_24h_minutes(int(h1), int(m1), None)
    if start_min is None:
        return None
    if end_min <= start_min and end_min + 12 * 60 < 24 * 60 and not mer2:
        end_min += 12 * 60
    if end_min <= start_min:
        return None
    return format_minutes(start_min), format_minutes(end_min), start_min, end_min


def parse_time_point(text: str) -> int:
    cleaned = " ".join((text or "").split())
    match = re.fullmatch(r"(\d{1,2})\s*[:.]\s*(\d{2})\s*(am|pm)?", cleaned, re.IGNORECASE)
    if not match:
        raise ValueError(f"Time must be HH:MM (optional AM/PM), got: {text!r}")
    hour, minute, meridiem = match.groups()
    minutes = _to_24h_minutes(int(hour), int(minute), meridiem)
    if minutes is None:
        raise ValueError(f"Invalid time value: {text!r}")
    return minutes


def _is_break_text(text: str) -> bool:
    normalized = " ".join((text or "").lower().split())
    if not normalized:
        return False
    return any(keyword in normalized for keyword in _BREAK_KEYWORDS)


def parse_cell_segments(raw_text: str, default_room: str = "") -> list[dict[str, str]]:
    """Split parallel lab/batch entries like 'DSA(A3-503)/GIT(A1-505)/JAVA(A2-506)'."""
    cleaned = " ".join((raw_text or "").split())
    if not cleaned:
        return []

    matches = list(_BATCH_ROOM_SEGMENT_RE.finditer(cleaned))
    if matches:
        segments: list[dict[str, str]] = []
        for match in matches:
            subject_part = match.group(1).strip(" /,-")
            batch_part = match.group(2).strip()
            room_part = match.group(3).strip()
            segments.append({
                "subject_text": subject_part,
                "batch": batch_part,
                "room": room_part or default_room,
            })
        return segments

    room_inline = re.search(r"\b(?:Room|Rm|Lab)\s*[:#-]?\s*([A-Za-z0-9\-]{2,15})\b", cleaned, re.IGNORECASE)
    room = room_inline.group(1).strip() if room_inline else default_room
    return [{"subject_text": cleaned, "batch": "", "room": room}]


def _initials(name: str) -> str:
    stop = {"and", "of", "the", "with", "for", "in", "on", "to", "a", "an"}
    tokens = [tok for tok in re.findall(r"[A-Za-z0-9]+", name) if tok.lower() not in stop]
    return "".join(tok[0].upper() for tok in tokens if tok)


def match_subject_and_faculty(
    subject_text: str,
    batch: str,
    extraction_data: dict[str, Any] | None,
) -> tuple[str, str, str]:
    """Resolve (subject_code, faculty_name, faculty_abbr) using extracted legend relationships/subjects."""
    if not extraction_data or not subject_text:
        return "", "", ""

    token = " ".join(subject_text.split())
    token_cf = token.casefold()
    token_alnum = re.sub(r"[^a-z0-9]", "", token_cf)

    subjects = extraction_data.get("subjects") or []
    relationships = extraction_data.get("relationships") or []
    faculty_rows = extraction_data.get("faculty") or []

    matched_subject_code = ""
    matched_subject_names: list[str] = []
    for subj in subjects:
        code = str(subj.get("code") or "").strip()
        name = str(subj.get("name") or "").strip()
        abbr = str(subj.get("abbreviation") or "").strip()
        if (
            (abbr and abbr.casefold() == token_cf)
            or (code and code.casefold() == token_cf)
            or (name and name.casefold() == token_cf)
            or (token_alnum and len(token_alnum) >= 2 and name and _initials(name).casefold() == token_alnum)
            or (token_alnum and len(token_alnum) >= 2 and name and token_cf in name.casefold().split())
        ):
            if code and not matched_subject_code:
                matched_subject_code = code
            if name:
                matched_subject_names.append(name.casefold())

    best_rel: dict[str, Any] | None = None
    for rel in relationships:
        r_abbr = str(rel.get("subject_abbreviation") or "").strip()
        r_code = str(rel.get("subject_code") or "").strip()
        r_name = str(rel.get("subject_name") or "").strip()
        r_batch = str(rel.get("batch") or "").strip()
        subject_match = (
            (r_abbr and r_abbr.casefold() == token_cf)
            or (r_code and r_code.casefold() == token_cf)
            or (r_name and r_name.casefold() == token_cf)
            or (matched_subject_code and r_code and r_code.casefold() == matched_subject_code.casefold())
            or (r_name and r_name.casefold() in matched_subject_names)
            or (token_alnum and len(token_alnum) >= 2 and r_name and _initials(r_name).casefold() == token_alnum)
        )
        if not subject_match:
            continue
        if batch and r_batch and batch.casefold() == r_batch.casefold():
            best_rel = rel
            break
        if best_rel is None:
            best_rel = rel

    if best_rel:
        return (
            str(best_rel.get("subject_code") or matched_subject_code).strip(),
            str(best_rel.get("faculty_name") or "").strip(),
            str(best_rel.get("faculty_abbreviation") or "").strip(),
        )

    # Also check direct faculty abbreviation mention inside parentheses or standalone token in cell.
    for fac in faculty_rows:
        f_name = str(fac.get("name") or "").strip()
        f_abbr = str(fac.get("abbreviation") or "").strip()
        if f_abbr and f_abbr.casefold() == token_cf:
            return matched_subject_code, f_name, f_abbr

    return matched_subject_code, "", ""


def _build_grid_lookup(cells: list[dict[str, Any]]) -> dict[tuple[int, int], dict[str, Any]]:
    lookup: dict[tuple[int, int], dict[str, Any]] = {}
    for cell in cells:
        r0 = int(cell["row"])
        c0 = int(cell["column"])
        rs = int(cell.get("rowspan", 1))
        cs = int(cell.get("colspan", 1))
        for r in range(r0, r0 + rs):
            for c in range(c0, c0 + cs):
                lookup[(r, c)] = cell
    return lookup


def parse_timetable_slots(
    table: dict[str, Any],
    metadata: dict[str, Any] | None = None,
    extraction_data: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Parse an extracted/corrected/approved timetable matrix into normalized slot records."""
    meta = metadata or {}
    row_count = int(table.get("row_count", 0))
    col_count = int(table.get("column_count", 0))
    cells = table.get("cells") or []
    if row_count < 2 or col_count < 2 or not cells:
        return []

    lookup = _build_grid_lookup(cells)

    # Detect layout orientation: standard (days in rows, time ranges in columns) vs transposed.
    col_times: dict[int, tuple[str, str, int, int, str]] = {}
    for c in range(col_count):
        header_cell = lookup.get((0, c))
        if header_cell:
            parsed = parse_time_range(str(header_cell.get("text", "")))
            if parsed:
                col_times[c] = (*parsed, " ".join(str(header_cell.get("text", "")).split()))

    row_days: dict[int, tuple[str, int]] = {}
    for r in range(row_count):
        row_header = lookup.get((r, 0))
        if row_header:
            day = normalize_day(str(row_header.get("text", "")))
            if day:
                row_days[r] = day

    slots: list[dict[str, Any]] = []
    default_room = str(meta.get("room") or "").strip()

    if col_times and row_days:
        for cell in cells:
            r = int(cell["row"])
            c = int(cell["column"])
            rs = int(cell.get("rowspan", 1))
            cs = int(cell.get("colspan", 1))
            raw_text = str(cell.get("text") or "").strip()
            if not raw_text or c not in col_times:
                continue
            start_str, _first_end, start_min, _first_end_min, first_label = col_times[c]
            end_col = c + cs - 1
            if end_col in col_times:
                _, end_str, _, end_min, _last_label = col_times[end_col]
                slot_label = first_label if cs == 1 or end_col == c else f"{start_str}-{end_str}"
            else:
                _, end_str, _, end_min, slot_label = col_times[c]

            is_break = _is_break_text(raw_text)
            for row_idx in range(r, r + rs):
                if row_idx not in row_days:
                    continue
                day_name, day_order = row_days[row_idx]
                if is_break:
                    slots.append({
                        "day_of_week": day_name,
                        "day_order": day_order,
                        "slot_label": slot_label,
                        "start_time": start_str,
                        "end_time": end_str,
                        "start_minutes": start_min,
                        "end_minutes": end_min,
                        "is_break": 1,
                        "raw_text": raw_text,
                        "subject_text": raw_text,
                        "subject_code": "",
                        "faculty_name": "",
                        "faculty_abbr": "",
                        "room": "",
                        "batch": "",
                        "row_index": row_idx,
                        "col_index": c,
                    })
                    continue

                for seg in parse_cell_segments(raw_text, default_room):
                    subj_code, fac_name, fac_abbr = match_subject_and_faculty(
                        seg["subject_text"], seg["batch"], extraction_data
                    )
                    slots.append({
                        "day_of_week": day_name,
                        "day_order": day_order,
                        "slot_label": slot_label,
                        "start_time": start_str,
                        "end_time": end_str,
                        "start_minutes": start_min,
                        "end_minutes": end_min,
                        "is_break": 0,
                        "raw_text": raw_text,
                        "subject_text": seg["subject_text"],
                        "subject_code": subj_code,
                        "faculty_name": fac_name,
                        "faculty_abbr": fac_abbr,
                        "room": seg["room"],
                        "batch": seg["batch"],
                        "row_index": row_idx,
                        "col_index": c,
                    })
        return slots

    # Transposed fallback: days in header row 0, time ranges in column 0.
    col_days: dict[int, tuple[str, int]] = {}
    for c in range(col_count):
        hdr = lookup.get((0, c))
        if hdr:
            day = normalize_day(str(hdr.get("text", "")))
            if day:
                col_days[c] = day

    row_times: dict[int, tuple[str, str, int, int, str]] = {}
    for r in range(row_count):
        hdr = lookup.get((r, 0))
        if hdr:
            parsed = parse_time_range(str(hdr.get("text", "")))
            if parsed:
                row_times[r] = (*parsed, " ".join(str(hdr.get("text", "")).split()))

    if col_days and row_times:
        for cell in cells:
            r = int(cell["row"])
            c = int(cell["column"])
            rs = int(cell.get("rowspan", 1))
            cs = int(cell.get("colspan", 1))
            raw_text = str(cell.get("text") or "").strip()
            if not raw_text or r not in row_times:
                continue
            start_str, _fe, start_min, _fem, first_label = row_times[r]
            end_row = r + rs - 1
            if end_row in row_times:
                _, end_str, _, end_min, _ = row_times[end_row]
                slot_label = first_label if rs == 1 or end_row == r else f"{start_str}-{end_str}"
            else:
                _, end_str, _, end_min, slot_label = row_times[r]

            is_break = _is_break_text(raw_text)
            for col_idx in range(c, c + cs):
                if col_idx not in col_days:
                    continue
                day_name, day_order = col_days[col_idx]
                if is_break:
                    slots.append({
                        "day_of_week": day_name,
                        "day_order": day_order,
                        "slot_label": slot_label,
                        "start_time": start_str,
                        "end_time": end_str,
                        "start_minutes": start_min,
                        "end_minutes": end_min,
                        "is_break": 1,
                        "raw_text": raw_text,
                        "subject_text": raw_text,
                        "subject_code": "",
                        "faculty_name": "",
                        "faculty_abbr": "",
                        "room": "",
                        "batch": "",
                        "row_index": r,
                        "col_index": col_idx,
                    })
                    continue

                for seg in parse_cell_segments(raw_text, default_room):
                    subj_code, fac_name, fac_abbr = match_subject_and_faculty(
                        seg["subject_text"], seg["batch"], extraction_data
                    )
                    slots.append({
                        "day_of_week": day_name,
                        "day_order": day_order,
                        "slot_label": slot_label,
                        "start_time": start_str,
                        "end_time": end_str,
                        "start_minutes": start_min,
                        "end_minutes": end_min,
                        "is_break": 0,
                        "raw_text": raw_text,
                        "subject_text": seg["subject_text"],
                        "subject_code": subj_code,
                        "faculty_name": fac_name,
                        "faculty_abbr": fac_abbr,
                        "room": seg["room"],
                        "batch": seg["batch"],
                        "row_index": r,
                        "col_index": col_idx,
                    })
    return slots


def sync_timetable_schedule(timetable_id: str) -> int:
    """Rebuild normalized schedule_slots rows for one timetable from its latest version + page extraction."""
    with database() as connection:
        tt = connection.execute(
            "SELECT id, metadata_json FROM core.timetables WHERE id = %s", (timetable_id,)
        ).fetchone()
        if not tt:
            return 0
        latest = connection.execute(
            "SELECT version_number, verification_status, table_json FROM core.timetable_versions WHERE timetable_id = %s ORDER BY version_number DESC LIMIT 1",
            (timetable_id,),
        ).fetchone()
        connection.execute("DELETE FROM schedule.schedule_slots WHERE timetable_id = %s", (timetable_id,))
        if not latest:
            return 0
        extraction_row = connection.execute(
            "SELECT extraction_json FROM core.page_extractions WHERE timetable_id = %s ORDER BY id DESC LIMIT 1",
            (timetable_id,),
        ).fetchone()
        metadata = parse_json_field(tt["metadata_json"], {})
        table = parse_json_field(latest["table_json"], {})
        extraction_data = parse_json_field(extraction_row["extraction_json"]) if extraction_row else None

        actor = current_mcp_actor()
        parsed = parse_timetable_slots(table, metadata, extraction_data)
        for slot in parsed:
            connection.execute(
                """INSERT INTO schedule.schedule_slots(
                       timetable_id, version_number, verification_status,
                       day_of_week, day_order, slot_label, start_time, end_time,
                       start_minutes, end_minutes, is_break, raw_text,
                       subject_text, subject_code, faculty_name, faculty_abbr,
                       room, batch, class_name, stream, section, semester, academic_session,
                       row_index, col_index, created_by, updated_by
                   ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (
                    timetable_id,
                    latest["version_number"],
                    latest["verification_status"],
                    slot["day_of_week"],
                    slot["day_order"],
                    slot["slot_label"],
                    slot["start_time"],
                    slot["end_time"],
                    slot["start_minutes"],
                    slot["end_minutes"],
                    bool(slot["is_break"]),
                    slot["raw_text"],
                    slot["subject_text"],
                    slot["subject_code"],
                    slot["faculty_name"],
                    slot["faculty_abbr"],
                    slot["room"],
                    slot["batch"],
                    str(metadata.get("class_name") or ""),
                    str(metadata.get("stream") or ""),
                    str(metadata.get("section") or ""),
                    str(metadata.get("semester") or ""),
                    str(metadata.get("academic_session") or ""),
                    slot["row_index"],
                    slot["col_index"],
                    actor,
                    actor,
                ),
            )
    return len(parsed)
