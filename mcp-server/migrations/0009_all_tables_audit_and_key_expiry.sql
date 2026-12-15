-- Offline SQLite parity: add created_by / updated_by across all tables and api_keys.updated_at

ALTER TABLE admin_users ADD COLUMN created_by TEXT NOT NULL DEFAULT 'system';
ALTER TABLE admin_users ADD COLUMN updated_by TEXT NOT NULL DEFAULT 'system';
ALTER TABLE admin_sessions ADD COLUMN created_by TEXT NOT NULL DEFAULT 'system';
ALTER TABLE admin_sessions ADD COLUMN updated_by TEXT NOT NULL DEFAULT 'system';
ALTER TABLE admin_login_attempts ADD COLUMN created_by TEXT NOT NULL DEFAULT 'system';
ALTER TABLE admin_login_attempts ADD COLUMN updated_by TEXT NOT NULL DEFAULT 'system';
ALTER TABLE user_sessions ADD COLUMN created_by TEXT NOT NULL DEFAULT 'system';
ALTER TABLE user_sessions ADD COLUMN updated_by TEXT NOT NULL DEFAULT 'system';

ALTER TABLE api_keys ADD COLUMN created_by TEXT NOT NULL DEFAULT 'system';
ALTER TABLE api_keys ADD COLUMN updated_by TEXT NOT NULL DEFAULT 'system';
ALTER TABLE api_keys ADD COLUMN updated_at TEXT NOT NULL DEFAULT '';

ALTER TABLE documents ADD COLUMN created_by TEXT NOT NULL DEFAULT 'system';
ALTER TABLE documents ADD COLUMN updated_by TEXT NOT NULL DEFAULT 'system';
ALTER TABLE pages ADD COLUMN created_by TEXT NOT NULL DEFAULT 'system';
ALTER TABLE pages ADD COLUMN updated_by TEXT NOT NULL DEFAULT 'system';
ALTER TABLE timetables ADD COLUMN created_by TEXT NOT NULL DEFAULT 'system';
ALTER TABLE timetables ADD COLUMN updated_by TEXT NOT NULL DEFAULT 'system';
ALTER TABLE timetable_versions ADD COLUMN created_by TEXT NOT NULL DEFAULT 'system';
ALTER TABLE timetable_versions ADD COLUMN updated_by TEXT NOT NULL DEFAULT 'system';
ALTER TABLE page_extractions ADD COLUMN created_by TEXT NOT NULL DEFAULT 'system';
ALTER TABLE page_extractions ADD COLUMN updated_by TEXT NOT NULL DEFAULT 'system';
ALTER TABLE verification_log ADD COLUMN created_by TEXT NOT NULL DEFAULT 'system';
ALTER TABLE verification_log ADD COLUMN updated_by TEXT NOT NULL DEFAULT 'system';

ALTER TABLE subjects ADD COLUMN created_by TEXT NOT NULL DEFAULT 'system';
ALTER TABLE subjects ADD COLUMN updated_by TEXT NOT NULL DEFAULT 'system';
ALTER TABLE faculty ADD COLUMN created_by TEXT NOT NULL DEFAULT 'system';
ALTER TABLE faculty ADD COLUMN updated_by TEXT NOT NULL DEFAULT 'system';
ALTER TABLE schedule_slots ADD COLUMN created_by TEXT NOT NULL DEFAULT 'system';
ALTER TABLE schedule_slots ADD COLUMN updated_by TEXT NOT NULL DEFAULT 'system';

ALTER TABLE api_activity ADD COLUMN created_by TEXT NOT NULL DEFAULT 'system';
ALTER TABLE api_activity ADD COLUMN updated_by TEXT NOT NULL DEFAULT 'system';
ALTER TABLE admin_audit ADD COLUMN created_by TEXT NOT NULL DEFAULT 'system';
ALTER TABLE admin_audit ADD COLUMN updated_by TEXT NOT NULL DEFAULT 'system';
ALTER TABLE rate_limit_windows ADD COLUMN created_by TEXT NOT NULL DEFAULT 'system';
ALTER TABLE rate_limit_windows ADD COLUMN updated_by TEXT NOT NULL DEFAULT 'system';

ALTER TABLE platform_settings ADD COLUMN created_by TEXT NOT NULL DEFAULT 'system';

UPDATE api_keys
SET expires_at = strftime('%Y-%m-%dT%H:%M:%f+00:00', COALESCE(created_at, CURRENT_TIMESTAMP), '+90 days'),
    updated_at = COALESCE(created_at, CURRENT_TIMESTAMP)
WHERE status = 'active' AND expires_at IS NULL;
