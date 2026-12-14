-- Offline SQLite parity migration for FeelIQ Studio & Full-Platform Admin Controls

ALTER TABLE api_users ADD COLUMN password_hash TEXT;
ALTER TABLE api_users ADD COLUMN role TEXT NOT NULL DEFAULT 'developer';
ALTER TABLE api_users ADD COLUMN approval_status TEXT NOT NULL DEFAULT 'approved';
ALTER TABLE api_users ADD COLUMN max_keys INTEGER;
ALTER TABLE api_users ADD COLUMN max_rate_limit_per_min INTEGER;
ALTER TABLE api_users ADD COLUMN email_verified INTEGER NOT NULL DEFAULT 0;
ALTER TABLE api_users ADD COLUMN last_login_at TEXT;

CREATE TABLE IF NOT EXISTS user_sessions (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES api_users(id) ON DELETE CASCADE,
    ip_address TEXT NOT NULL DEFAULT '',
    user_agent TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_user_sessions_user ON user_sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_user_sessions_expires ON user_sessions(expires_at);

ALTER TABLE documents ADD COLUMN owner_user_id TEXT REFERENCES api_users(id) ON DELETE SET NULL;
ALTER TABLE timetables ADD COLUMN owner_user_id TEXT REFERENCES api_users(id) ON DELETE SET NULL;
ALTER TABLE admin_audit ADD COLUMN admin_email TEXT NOT NULL DEFAULT '';
ALTER TABLE admin_audit ADD COLUMN details_json TEXT;

CREATE TABLE IF NOT EXISTS platform_settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_by TEXT NOT NULL DEFAULT 'system',
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

INSERT OR IGNORE INTO platform_settings(key, value_json, updated_by) VALUES
    ('allow_public_signup', 'true', 'system'),
    ('require_signup_approval', 'false', 'system'),
    ('default_user_max_keys', '5', 'system'),
    ('default_rate_limit_per_min', '120', 'system'),
    ('maintenance_mode', 'false', 'system'),
    ('platform_announcement', '""', 'system');

CREATE TABLE IF NOT EXISTS subjects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL DEFAULT '',
    abbr TEXT NOT NULL DEFAULT '',
    UNIQUE(code, name)
);

CREATE TABLE IF NOT EXISTS faculty (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    canonical_name TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    abbr TEXT NOT NULL DEFAULT ''
);
