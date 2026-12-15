-- Add created_by / updated_by audit columns to access.api_users

ALTER TABLE access.api_users
    ADD COLUMN IF NOT EXISTS created_by TEXT NOT NULL DEFAULT 'system',
    ADD COLUMN IF NOT EXISTS updated_by TEXT NOT NULL DEFAULT 'system';
