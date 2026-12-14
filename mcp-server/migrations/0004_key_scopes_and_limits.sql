ALTER TABLE api_keys ADD COLUMN scope TEXT NOT NULL DEFAULT 'approve' CHECK (scope IN ('read', 'extract', 'approve'));
ALTER TABLE api_keys ADD COLUMN rate_limit_per_min INTEGER;
