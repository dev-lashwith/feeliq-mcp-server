-- FeelIQ Timetable Studio & Platform — PostgreSQL 17 Production Schema (Supabase)

-- 1. Extensions inside Supabase's dedicated extensions schema
CREATE SCHEMA IF NOT EXISTS extensions;
CREATE EXTENSION IF NOT EXISTS pgcrypto WITH SCHEMA extensions;
CREATE EXTENSION IF NOT EXISTS citext WITH SCHEMA extensions;
CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA extensions;
CREATE EXTENSION IF NOT EXISTS btree_gist WITH SCHEMA extensions;

-- 2. Application Schemas (isolated from Supabase's reserved auth/storage/realtime/vault)
CREATE SCHEMA IF NOT EXISTS core;
CREATE SCHEMA IF NOT EXISTS schedule;
CREATE SCHEMA IF NOT EXISTS access;
CREATE SCHEMA IF NOT EXISTS telemetry;
CREATE SCHEMA IF NOT EXISTS platform;

-- 3. Access & Multi-Tenant Identity Tables
CREATE TABLE IF NOT EXISTS access.admin_users (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    email extensions.citext NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'admin' CHECK (role IN ('superadmin', 'admin', 'viewer')),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_by TEXT NOT NULL DEFAULT 'system',
    updated_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_login_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS access.admin_sessions (
    token_hash TEXT PRIMARY KEY,
    admin_user_id BIGINT NOT NULL REFERENCES access.admin_users(id) ON DELETE CASCADE,
    ip_address TEXT NOT NULL DEFAULT '',
    user_agent TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT 'system',
    updated_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS access.admin_login_attempts (
    attempt_key TEXT PRIMARY KEY,
    failures INTEGER NOT NULL DEFAULT 0,
    created_by TEXT NOT NULL DEFAULT 'system',
    updated_by TEXT NOT NULL DEFAULT 'system',
    first_failed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_failed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    locked_until TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS access.api_users (
    id UUID PRIMARY KEY,
    name TEXT NOT NULL,
    email extensions.citext UNIQUE,
    password_hash TEXT,
    notes TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL DEFAULT 'developer' CHECK (role IN ('developer', 'staff', 'admin')),
    approval_status TEXT NOT NULL DEFAULT 'approved' CHECK (approval_status IN ('pending', 'approved', 'rejected')),
    max_keys INTEGER,
    max_rate_limit_per_min INTEGER,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    email_verified BOOLEAN NOT NULL DEFAULT FALSE,
    last_login_at TIMESTAMPTZ,
    created_by TEXT NOT NULL DEFAULT 'system',
    updated_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS access.user_sessions (
    token_hash TEXT PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES access.api_users(id) ON DELETE CASCADE,
    ip_address TEXT NOT NULL DEFAULT '',
    user_agent TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT 'system',
    updated_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS access.api_keys (
    id UUID PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES access.api_users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    key_prefix TEXT NOT NULL,
    key_hash TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'revoked', 'expired')),
    scope TEXT NOT NULL DEFAULT 'approve' CHECK (scope IN ('read', 'extract', 'approve')),
    rate_limit_per_min INTEGER,
    allowed_cidrs TEXT NOT NULL DEFAULT '',
    rotated_from_id UUID REFERENCES access.api_keys(id) ON DELETE SET NULL,
    expires_at TIMESTAMPTZ,
    last_used_at TIMESTAMPTZ,
    usage_count INTEGER NOT NULL DEFAULT 0,
    revoked_at TIMESTAMPTZ,
    created_by TEXT NOT NULL DEFAULT 'system',
    updated_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 4. Core Documents & Extraction Lineage
CREATE TABLE IF NOT EXISTS core.documents (
    id UUID PRIMARY KEY,
    owner_user_id UUID REFERENCES access.api_users(id) ON DELETE SET NULL,
    filename TEXT NOT NULL,
    storage_dir TEXT NOT NULL,
    sha256 CHAR(64) NOT NULL,
    page_count INTEGER NOT NULL CHECK (page_count > 0),
    created_by TEXT NOT NULL DEFAULT 'system',
    updated_by TEXT NOT NULL DEFAULT 'system',
    uploaded_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS core.pages (
    id UUID PRIMARY KEY,
    document_id UUID NOT NULL REFERENCES core.documents(id) ON DELETE CASCADE,
    page_number INTEGER NOT NULL CHECK (page_number > 0),
    image_path TEXT NOT NULL,
    width INTEGER NOT NULL CHECK (width > 0),
    height INTEGER NOT NULL CHECK (height > 0),
    crop_path TEXT,
    crop_json JSONB,
    crop_confidence DOUBLE PRECISION,
    crop_status TEXT NOT NULL DEFAULT 'not_found'
        CHECK (crop_status IN ('not_found', 'detected', 'review_required', 'manually_reviewed', 'verified')),
    ocr_json JSONB,
    created_by TEXT NOT NULL DEFAULT 'system',
    updated_by TEXT NOT NULL DEFAULT 'system',
    UNIQUE(document_id, page_number)
);

CREATE TABLE IF NOT EXISTS core.timetables (
    id UUID PRIMARY KEY,
    page_id UUID NOT NULL UNIQUE REFERENCES core.pages(id) ON DELETE CASCADE,
    owner_user_id UUID REFERENCES access.api_users(id) ON DELETE SET NULL,
    metadata_json JSONB NOT NULL,
    created_by TEXT NOT NULL DEFAULT 'system',
    updated_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS core.timetable_versions (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    timetable_id UUID NOT NULL REFERENCES core.timetables(id) ON DELETE CASCADE,
    version_number INTEGER NOT NULL CHECK (version_number > 0),
    source TEXT NOT NULL CHECK (source IN ('ai_original', 'corrected', 'approved', 'verified')),
    verification_status TEXT NOT NULL DEFAULT 'unverified'
        CHECK (verification_status IN ('unverified', 'reviewed', 'corrected', 'approved', 'verified')),
    confidence DOUBLE PRECISION,
    table_json JSONB NOT NULL,
    created_by TEXT NOT NULL DEFAULT 'system',
    updated_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(timetable_id, version_number)
);

CREATE TABLE IF NOT EXISTS core.page_extractions (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    timetable_id UUID NOT NULL REFERENCES core.timetables(id) ON DELETE CASCADE,
    model TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    ocr_json JSONB NOT NULL,
    extraction_json JSONB NOT NULL,
    confidence DOUBLE PRECISION,
    verification_status TEXT NOT NULL DEFAULT 'unverified',
    created_by TEXT NOT NULL DEFAULT 'system',
    updated_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS core.verification_log (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    timetable_id UUID NOT NULL REFERENCES core.timetables(id) ON DELETE CASCADE,
    item_type TEXT NOT NULL,
    status TEXT NOT NULL,
    details_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by TEXT NOT NULL DEFAULT 'system',
    updated_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 5. Schedule Query & Conflict Analytics Tables
CREATE TABLE IF NOT EXISTS schedule.subjects (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL DEFAULT '',
    abbr TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT 'system',
    updated_by TEXT NOT NULL DEFAULT 'system',
    UNIQUE(code, name)
);

CREATE TABLE IF NOT EXISTS schedule.faculty (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    canonical_name extensions.citext NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    abbr TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT 'system',
    updated_by TEXT NOT NULL DEFAULT 'system'
);

CREATE TABLE IF NOT EXISTS schedule.schedule_slots (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    timetable_id UUID NOT NULL REFERENCES core.timetables(id) ON DELETE CASCADE,
    subject_id BIGINT REFERENCES schedule.subjects(id) ON DELETE SET NULL,
    faculty_id BIGINT REFERENCES schedule.faculty(id) ON DELETE SET NULL,
    version_number INTEGER NOT NULL,
    verification_status TEXT NOT NULL DEFAULT 'unverified',
    day_of_week TEXT NOT NULL,
    day_order INTEGER NOT NULL,
    slot_label TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    start_minutes INTEGER NOT NULL,
    end_minutes INTEGER NOT NULL,
    time_window INT4RANGE GENERATED ALWAYS AS (int4range(start_minutes, end_minutes, '[)')) STORED,
    is_break BOOLEAN NOT NULL DEFAULT FALSE,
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
    col_index INTEGER NOT NULL,
    created_by TEXT NOT NULL DEFAULT 'system',
    updated_by TEXT NOT NULL DEFAULT 'system'
);

-- 6. Telemetry & Rate Limiting Tables
CREATE TABLE IF NOT EXISTS telemetry.api_activity (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    api_key_id UUID REFERENCES access.api_keys(id) ON DELETE SET NULL,
    user_id UUID REFERENCES access.api_users(id) ON DELETE SET NULL,
    tool_name TEXT NOT NULL,
    success BOOLEAN NOT NULL DEFAULT TRUE,
    duration_ms INTEGER NOT NULL DEFAULT 0,
    created_by TEXT NOT NULL DEFAULT 'system',
    updated_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS telemetry.admin_audit (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    admin_user_id BIGINT REFERENCES access.admin_users(id) ON DELETE SET NULL,
    admin_email TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target_id TEXT,
    details_json JSONB,
    created_by TEXT NOT NULL DEFAULT 'system',
    updated_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS telemetry.rate_limit_windows (
    key_id UUID NOT NULL REFERENCES access.api_keys(id) ON DELETE CASCADE,
    window_epoch BIGINT NOT NULL,
    hit_count INTEGER NOT NULL DEFAULT 1,
    created_by TEXT NOT NULL DEFAULT 'system',
    updated_by TEXT NOT NULL DEFAULT 'system',
    PRIMARY KEY (key_id, window_epoch)
);

-- 7. Platform Controls & Governance Settings
CREATE TABLE IF NOT EXISTS platform.settings (
    key TEXT PRIMARY KEY,
    value_json JSONB NOT NULL,
    created_by TEXT NOT NULL DEFAULT 'system',
    updated_by TEXT NOT NULL DEFAULT 'system',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO platform.settings(key, value_json, updated_by) VALUES
    ('allow_public_signup', 'true'::jsonb, 'system'),
    ('require_signup_approval', 'false'::jsonb, 'system'),
    ('default_user_max_keys', '5'::jsonb, 'system'),
    ('default_rate_limit_per_min', '120'::jsonb, 'system'),
    ('maintenance_mode', 'false'::jsonb, 'system'),
    ('platform_announcement', '""'::jsonb, 'system')
ON CONFLICT (key) DO NOTHING;

-- 8. Performance Indexes (mandatory FK + composite query + GiST/GIN indexes)
CREATE INDEX IF NOT EXISTS idx_admin_sessions_user ON access.admin_sessions(admin_user_id);
CREATE INDEX IF NOT EXISTS idx_admin_sessions_expires ON access.admin_sessions(expires_at);
CREATE INDEX IF NOT EXISTS idx_user_sessions_user ON access.user_sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_user_sessions_expires ON access.user_sessions(expires_at);
CREATE INDEX IF NOT EXISTS idx_api_users_approval ON access.api_users(approval_status, is_active);
CREATE INDEX IF NOT EXISTS idx_api_keys_user_status ON access.api_keys(user_id, status);
CREATE INDEX IF NOT EXISTS idx_api_keys_rotated_from ON access.api_keys(rotated_from_id);
CREATE INDEX IF NOT EXISTS idx_api_keys_active_expiry
    ON access.api_keys(expires_at)
    WHERE status = 'active' AND expires_at IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_documents_sha256 ON core.documents(sha256);
CREATE INDEX IF NOT EXISTS idx_documents_owner ON core.documents(owner_user_id);
CREATE INDEX IF NOT EXISTS idx_pages_document ON core.pages(document_id);
CREATE INDEX IF NOT EXISTS idx_timetables_owner ON core.timetables(owner_user_id);
CREATE INDEX IF NOT EXISTS idx_timetable_versions_lookup ON core.timetable_versions(timetable_id, version_number DESC);
CREATE INDEX IF NOT EXISTS idx_page_extractions_lookup ON core.page_extractions(timetable_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_verification_log_timetable ON core.verification_log(timetable_id);

CREATE INDEX IF NOT EXISTS idx_schedule_slots_timetable ON schedule.schedule_slots(timetable_id);
CREATE INDEX IF NOT EXISTS idx_schedule_slots_subject ON schedule.schedule_slots(subject_id);
CREATE INDEX IF NOT EXISTS idx_schedule_slots_faculty_fk ON schedule.schedule_slots(faculty_id);
CREATE INDEX IF NOT EXISTS idx_schedule_slots_day_time ON schedule.schedule_slots(day_of_week, start_minutes, end_minutes);
CREATE INDEX IF NOT EXISTS idx_schedule_slots_gist_window ON schedule.schedule_slots USING GIST (day_order, time_window);
CREATE INDEX IF NOT EXISTS idx_schedule_slots_faculty_trgm ON schedule.schedule_slots USING GIN (faculty_name extensions.gin_trgm_ops);
CREATE INDEX IF NOT EXISTS idx_schedule_slots_room ON schedule.schedule_slots(room);

CREATE INDEX IF NOT EXISTS idx_api_activity_created ON telemetry.api_activity(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_api_activity_key_created ON telemetry.api_activity(api_key_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_api_activity_user_created ON telemetry.api_activity(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_admin_audit_created ON telemetry.admin_audit(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_admin_audit_admin_user ON telemetry.admin_audit(admin_user_id);

-- 9. Defense-in-Depth Row Level Security (only server DB roles may read/write)
DO $$
DECLARE
    tbl RECORD;
BEGIN
    FOR tbl IN
        SELECT schemaname, tablename
        FROM pg_tables
        WHERE schemaname IN ('core', 'schedule', 'access', 'telemetry', 'platform')
    LOOP
        EXECUTE format('ALTER TABLE %I.%I ENABLE ROW LEVEL SECURITY;', tbl.schemaname, tbl.tablename);
        EXECUTE format('ALTER TABLE %I.%I FORCE ROW LEVEL SECURITY;', tbl.schemaname, tbl.tablename);
        EXECUTE format('DROP POLICY IF EXISTS server_role_access ON %I.%I;', tbl.schemaname, tbl.tablename);
        EXECUTE format(
            'CREATE POLICY server_role_access ON %I.%I FOR ALL USING (current_user IN (''postgres'', ''supabase_admin'', ''service_role'')) WITH CHECK (current_user IN (''postgres'', ''supabase_admin'', ''service_role''));',
            tbl.schemaname,
            tbl.tablename
        );
    END LOOP;
END $$;
