ALTER TABLE api_keys ADD COLUMN allowed_cidrs TEXT NOT NULL DEFAULT '';
ALTER TABLE api_keys ADD COLUMN rotated_from_id TEXT;

ALTER TABLE admin_sessions ADD COLUMN ip_address TEXT NOT NULL DEFAULT '';
ALTER TABLE admin_sessions ADD COLUMN user_agent TEXT NOT NULL DEFAULT '';
ALTER TABLE admin_sessions ADD COLUMN last_seen_at TEXT NOT NULL DEFAULT '';

CREATE TABLE IF NOT EXISTS admin_login_attempts (
    attempt_key TEXT PRIMARY KEY,
    failures INTEGER NOT NULL DEFAULT 0,
    first_failed_at TEXT NOT NULL,
    locked_until TEXT
);

CREATE TABLE IF NOT EXISTS rate_limit_windows (
    key_id TEXT NOT NULL,
    window_epoch INTEGER NOT NULL,
    request_count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (key_id, window_epoch)
);

CREATE INDEX IF NOT EXISTS rate_limit_windows_epoch_idx ON rate_limit_windows(window_epoch);
