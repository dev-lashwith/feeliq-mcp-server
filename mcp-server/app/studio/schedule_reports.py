"""Reports built from the signed-in user's approved schedule slots."""
from collections import defaultdict
from itertools import combinations
from textwrap import wrap
from typing import Any

from ..schedules.schedule_parser import format_minutes

DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
REPORTS = ("free_faculty", "free_rooms", "workload", "clashes", "master")


def _gaps(intervals: list[tuple[int, int]], start: int, end: int) -> list[tuple[int, int]]:
    cursor = start
    gaps = []
    for left, right in sorted(intervals):
        if right <= cursor or left >= end:
            continue
        if left > cursor:
            gaps.append((cursor, min(left, end)))
        cursor = max(cursor, right)
        if cursor >= end:
            break
    if cursor < end:
        gaps.append((cursor, end))
    return gaps


def _faculty(row: dict[str, Any]) -> str:
    return (row.get("faculty_name") or row.get("faculty_abbr") or "").strip()


def build_report(slots: list[dict[str, Any]], report: str, day: str,
                 semester: str = "", start: int | None = None,
                 end: int | None = None) -> dict[str, Any]:
    # Availability checks use all owned slots, even when the displayed semester is filtered.
    selected = [s for s in slots if not semester or s["semester"] == semester]
    daily = [s for s in selected if s["day_of_week"] == day]
    busy = [s for s in slots if s["day_of_week"] == day]
    columns: list[str]
    rows: list[list[str]] = []
    if report in ("free_faculty", "free_rooms"):
        identify = _faculty if report == "free_faculty" else lambda s: (s.get("room") or "").strip()
        names = {identify(s).casefold(): identify(s) for s in selected if identify(s)}
        occupied: dict[str, list[tuple[int, int]]] = defaultdict(list)
        for s in busy:
            occupied[identify(s).casefold()].append((s["start_minutes"], s["end_minutes"]))
        columns = ["Faculty" if report == "free_faculty" else "Room", "Free from", "Free until"]
        if daily:
            lo = start if start is not None else min(s["start_minutes"] for s in daily)
            hi = end if end is not None else max(s["end_minutes"] for s in daily)
            if hi > lo:
                for key, name in sorted(names.items()):
                    for a, b in _gaps(occupied[key], lo, hi):
                        rows.append([name, format_minutes(a), format_minutes(b)])
    elif report == "workload":
        columns = ["Faculty", "Sessions", "Hours"]
        totals: dict[str, list[int]] = defaultdict(lambda: [0, 0])
        for s in selected:
            if name := _faculty(s):
                totals[name][0] += 1
                totals[name][1] += s["end_minutes"] - s["start_minutes"]
        rows = [[name, str(n), f"{minutes / 60:.2f}"] for name, (n, minutes) in sorted(totals.items())]
    elif report == "clashes":
        columns = ["Type", "Resource", "Time", "Sections"]
        for a, b in combinations(daily, 2):
            left = max(a["start_minutes"], b["start_minutes"])
            right = min(a["end_minutes"], b["end_minutes"])
            if left >= right:
                continue
            for kind, x, y in (("Faculty", _faculty(a), _faculty(b)),
                               ("Room", a.get("room") or "", b.get("room") or "")):
                if x and x.strip().casefold() == y.strip().casefold():
                    rows.append([kind, x, f"{format_minutes(left)}–{format_minutes(right)}",
                                 f'{a.get("section", "")} / {b.get("section", "")}'])
    else:
        columns = ["Time", "Semester", "Section", "Subject", "Faculty", "Room"]
        rows = [[f'{s["start_time"]}–{s["end_time"]}', s.get("semester") or "",
                 s.get("section") or "", s.get("subject_text") or s.get("subject_code") or "",
                 _faculty(s), s.get("room") or ""] for s in daily]
    return {"columns": columns, "rows": rows, "count": len(rows)}


def report_pdf(title: str, subtitle: str, columns: list[str], rows: list[list[str]]) -> bytes:
    import pymupdf as fitz

    doc = fitz.open()
    width, height = 842, 595
    page = None
    y = 0
    cell_width = (width - 64) / len(columns)
    def new_page():
        p = doc.new_page(width=width, height=height)
        p.insert_text((32, 35), title, fontsize=17, color=(0.06, 0.2, 0.38))
        p.insert_text((32, 54), subtitle, fontsize=9)
        for i, col in enumerate(columns):
            p.insert_text((34 + i * cell_width, 79), col, fontsize=9)
        p.draw_line((32, 85), (width - 32, 85))
        return p
    page = new_page()
    y = 100
    for row in rows:
        # Wrap long values so the PDF retains the table's contents.
        lines = []
        for value in row:
            text = str(value).replace("–", "-").encode("latin-1", "replace").decode("latin-1")
            limit = max(6, int((cell_width - 8) / 5.5))
            lines.append(wrap(text, width=limit, break_long_words=True) or [""])
        row_height = max(map(len, lines), default=1) * 11 + 8
        if y + row_height > height - 20:
            page = new_page()
            y = 100
        for i, cell_lines in enumerate(lines):
            for j, line in enumerate(cell_lines):
                page.insert_text((34 + i * cell_width, y + j * 11), line, fontsize=8)
        page.draw_line((32, y + row_height - 6), (width - 32, y + row_height - 6), color=(0.86, 0.88, 0.9))
        y += row_height
    if not rows:
        page.insert_text((34, y), "No matching results.", fontsize=10)
    data = doc.tobytes()
    doc.close()
    return data
