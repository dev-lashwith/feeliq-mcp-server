ALTER TABLE admin_users ADD COLUMN role TEXT NOT NULL DEFAULT 'admin';

CREATE INDEX IF NOT EXISTS api_users_active_created_idx ON api_users(is_active, created_at DESC);
CREATE INDEX IF NOT EXISTS api_keys_status_expiry_idx ON api_keys(status, expires_at);
CREATE INDEX IF NOT EXISTS api_activity_user_created_idx ON api_activity(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS api_activity_success_created_idx ON api_activity(success, created_at DESC);
