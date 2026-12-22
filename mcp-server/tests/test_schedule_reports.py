from app.studio.schedule_reports import _gaps, build_report, report_pdf


def slot(name, start, end, **extra):
    return {"faculty_name": name, "faculty_abbr": "", "room": "R1",
            "day_of_week": "Monday", "semester": "1", "section": "A",
            "start_minutes": start, "end_minutes": end,
            "start_time": f"{start // 60:02}:{start % 60:02}",
            "end_time": f"{end // 60:02}:{end % 60:02}", **extra}


def test_gaps_merge_overlaps_and_clip():
    assert _gaps([(480, 550), (530, 600), (660, 800)], 540, 720) == [(600, 660)]


def test_free_faculty_checks_other_semesters_for_busy_time():
    slots = [slot("Kumar", 540, 600), slot("Kumar", 660, 720, semester="2"),
             slot("Sharma", 600, 660)]
    result = build_report(slots, "free_faculty", "Monday", "1", 540, 720)
    assert ["Kumar", "10:00", "11:00"] in result["rows"]
    assert ["Kumar", "11:00", "12:00"] not in result["rows"]
    assert ["Sharma", "09:00", "10:00"] in result["rows"]


def test_no_day_data_does_not_claim_availability():
    assert build_report([slot("Kumar", 540, 600)], "free_faculty", "Tuesday")["rows"] == []


def test_workload_clashes_and_pdf():
    slots = [slot("Kumar", 540, 600), slot("Kumar", 570, 630, section="B")]
    assert build_report(slots, "workload", "Monday")["rows"] == [["Kumar", "2", "2.00"]]
    assert len(build_report(slots, "clashes", "Monday")["rows"]) == 2
    assert report_pdf("Free faculty", "Monday", ["Faculty"], [["Kumar"]]).startswith(b"%PDF")
