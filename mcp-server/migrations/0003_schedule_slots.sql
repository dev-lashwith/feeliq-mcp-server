CREATE TABLE schedule_slots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timetable_id TEXT NOT NULL REFERENCES timetables(id) ON DELETE CASCADE,
    version_number INTEGER NOT NULL,
    verification_status TEXT NOT NULL DEFAULT 'unverified',
    day_of_week TEXT NOT NULL,
    day_order INTEGER NOT NULL,
    slot_label TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    start_minutes INTEGER NOT NULL,
    end_minutes INTEGER NOT NULL,
    is_break INTEGER NOT NULL DEFAULT 0 CHECK (is_break IN (0, 1)),
    raw_text TEXT NOT NULL,
    subject_text TEXT NOT NULL DEFAULT '',
    subject_code TEXT NOT NULL DEFAULT '',
    faculty_name TEXT NOT NULL DEFAULT '',
    faculty_abbr TEXT NOT NULL DEFAULT '',
    room TEXT NOT NULL DEFAULT '',
    batch TEXT NOT NULL DEFAULT '',
    class_name TEXT NOT NULL DEFAULT '',
    stream TEXT NOT NULL DEFAULT '',
    section TEXT NOT NULL DEFAULT '',
    semester TEXT NOT NULL DEFAULT '',
    academic_session TEXT NOT NULL DEFAULT '',
    row_index INTEGER NOT NULL,
    col_index INTEGER NOT NULL
);

CREATE INDEX schedule_slots_timetable_idx ON schedule_slots(timetable_id);
CREATE INDEX schedule_slots_day_time_idx ON schedule_slots(day_of_week, start_minutes, end_minutes);
CREATE INDEX schedule_slots_faculty_idx ON schedule_slots(faculty_name);
CREATE INDEX schedule_slots_room_idx ON schedule_slots(room);
