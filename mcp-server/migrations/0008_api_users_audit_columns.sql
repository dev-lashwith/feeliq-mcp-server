-- Add created_by / updated_by audit columns to api_users (SQLite parity)

ALTER TABLE api_users ADD COLUMN created_by TEXT NOT NULL DEFAULT 'system';
ALTER TABLE api_users ADD COLUMN updated_by TEXT NOT NULL DEFAULT 'system';
