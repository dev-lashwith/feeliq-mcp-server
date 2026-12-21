-- FeelIQ AI Core — Centralized Model Management, Routing, Guardrails & Analytics Schema

CREATE SCHEMA IF NOT EXISTS ai;

-- 1. AI Providers (local + cloud endpoints, encrypted credentials, privacy attestations)
CREATE TABLE IF NOT EXISTS ai.providers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL UNIQUE,
    provider_type TEXT NOT NULL CHECK (
        provider_type IN (
            'ollama',
            'lmstudio',
            'vllm',
            'custom_local',
            'openrouter',
            'gemini',
            'sarvam',
            'openai',
            'groq',
            'custom_cloud'
        )
    ),
    category TEXT NOT NULL CHECK (category IN ('local', 'cloud')),
    base_url TEXT NOT NULL DEFAULT '',
    encrypted_api_key TEXT,
    key_hint TEXT NOT NULL DEFAULT '',
    selected_model TEXT NOT NULL DEFAULT '',
    extra_headers_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    settings_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    zdr_attested BOOLEAN NOT NULL DEFAULT FALSE,
    no_training_attested BOOLEAN NOT NULL DEFAULT FALSE,
    privacy_notes TEXT NOT NULL DEFAULT '',
    attested_by TEXT,
    attested_at TIMESTAMPTZ,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    is_default BOOLEAN NOT NULL DEFAULT FALSE,
    priority INTEGER NOT NULL DEFAULT 100,
    status TEXT NOT NULL DEFAULT 'untested' CHECK (status IN ('untested', 'connected', 'error', 'disabled')),
    last_error TEXT,
    last_tested_at TIMESTAMPTZ,
    created_by TEXT NOT NULL DEFAULT 'system',
    updated_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. Discovered & Synced Model Catalogue
CREATE TABLE IF NOT EXISTS ai.models (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_id UUID NOT NULL REFERENCES ai.providers(id) ON DELETE CASCADE,
    model_id TEXT NOT NULL,
    display_name TEXT NOT NULL DEFAULT '',
    capabilities_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    context_length INTEGER,
    pricing_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    zdr_eligible BOOLEAN,
    privacy_checked_at TIMESTAMPTZ,
    is_enabled BOOLEAN NOT NULL DEFAULT TRUE,
    created_by TEXT NOT NULL DEFAULT 'system',
    updated_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (provider_id, model_id)
);

-- 3. Singleton AI Control Plane Settings (synchronized across mcp-api & admin-api via config_version)
CREATE TABLE IF NOT EXISTS ai.settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    config_version BIGINT NOT NULL DEFAULT 1,
    default_routing_mode TEXT NOT NULL DEFAULT 'auto' CHECK (
        default_routing_mode IN ('auto', 'local_only', 'cloud_only', 'local_first', 'cloud_first')
    ),
    default_timeout_seconds INTEGER NOT NULL DEFAULT 120 CHECK (default_timeout_seconds > 0),
    monthly_budget_usd NUMERIC(10,4),
    daily_budget_usd NUMERIC(10,4),
    require_zdr_for_cloud BOOLEAN NOT NULL DEFAULT TRUE,
    deny_training_providers BOOLEAN NOT NULL DEFAULT TRUE,
    enable_pii_protection BOOLEAN NOT NULL DEFAULT TRUE,
    created_by TEXT NOT NULL DEFAULT 'system',
    updated_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO ai.settings (
    id,
    config_version,
    default_routing_mode,
    default_timeout_seconds,
    require_zdr_for_cloud,
    deny_training_providers,
    enable_pii_protection,
    created_by,
    updated_by
)
VALUES (1, 1, 'auto', 120, TRUE, TRUE, TRUE, 'system', 'system')
ON CONFLICT (id) DO NOTHING;

-- 4. Per-Task Routing Profiles
CREATE TABLE IF NOT EXISTS ai.routing_profiles (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    task_type TEXT NOT NULL UNIQUE CHECK (
        task_type IN (
            'text',
            'vision',
            'document',
            'ocr',
            'table_extraction',
            'reasoning',
            'embedding',
            'classification'
        )
    ),
    preferred_category TEXT NOT NULL DEFAULT 'auto' CHECK (
        preferred_category IN ('auto', 'local', 'cloud', 'local_only', 'cloud_only')
    ),
    preferred_provider_id UUID REFERENCES ai.providers(id) ON DELETE SET NULL,
    preferred_model_id UUID REFERENCES ai.models(id) ON DELETE SET NULL,
    allow_paid_fallback BOOLEAN NOT NULL DEFAULT FALSE,
    max_retries INTEGER NOT NULL DEFAULT 2 CHECK (max_retries >= 0),
    pii_mode TEXT NOT NULL DEFAULT 'redact_sensitive' CHECK (
        pii_mode IN ('none', 'redact_sensitive', 'block_external')
    ),
    require_output_validation BOOLEAN NOT NULL DEFAULT FALSE,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_by TEXT NOT NULL DEFAULT 'system',
    updated_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO ai.routing_profiles (
    task_type,
    preferred_category,
    allow_paid_fallback,
    max_retries,
    pii_mode,
    require_output_validation,
    is_active,
    created_by,
    updated_by
)
VALUES
    ('text', 'auto', FALSE, 2, 'redact_sensitive', FALSE, TRUE, 'system', 'system'),
    ('vision', 'auto', FALSE, 2, 'redact_sensitive', FALSE, TRUE, 'system', 'system'),
    ('document', 'auto', FALSE, 2, 'redact_sensitive', TRUE, TRUE, 'system', 'system'),
    ('ocr', 'auto', FALSE, 2, 'redact_sensitive', FALSE, TRUE, 'system', 'system'),
    ('table_extraction', 'auto', FALSE, 2, 'redact_sensitive', TRUE, TRUE, 'system', 'system'),
    ('reasoning', 'auto', FALSE, 2, 'redact_sensitive', FALSE, TRUE, 'system', 'system'),
    ('embedding', 'auto', FALSE, 2, 'none', FALSE, TRUE, 'system', 'system'),
    ('classification', 'auto', FALSE, 2, 'redact_sensitive', FALSE, TRUE, 'system', 'system')
ON CONFLICT (task_type) DO NOTHING;

-- 5. Named Guardrail Policies (system, ai, output scopes)
CREATE TABLE IF NOT EXISTS ai.guardrails (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    policy_key TEXT NOT NULL UNIQUE,
    scope TEXT NOT NULL CHECK (scope IN ('system', 'ai', 'output')),
    config_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    is_enabled BOOLEAN NOT NULL DEFAULT TRUE,
    created_by TEXT NOT NULL DEFAULT 'system',
    updated_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO ai.guardrails (
    policy_key,
    scope,
    config_json,
    is_enabled,
    created_by,
    updated_by
)
VALUES
    (
        'system_limits',
        'system',
        '{"max_prompt_chars": 64000, "max_images": 16, "max_image_bytes": 10485760, "block_prompt_injection": true}'::jsonb,
        TRUE,
        'system',
        'system'
    ),
    (
        'ai_privacy_and_cost',
        'ai',
        '{"require_zdr_for_cloud": true, "deny_training_providers": true, "enable_pii_protection": true, "preserve_timetable_names": true, "max_paid_cost_per_request_usd": 0.25}'::jsonb,
        TRUE,
        'system',
        'system'
    ),
    (
        'output_validation',
        'output',
        '{"require_valid_json_for_structured": true, "reject_empty_table_cells": false, "require_expected_batch_ids": true, "require_page_entity_keys": ["faculty", "subjects", "relationships"]}'::jsonb,
        TRUE,
        'system',
        'system'
    )
ON CONFLICT (policy_key) DO NOTHING;

-- 6. AI Inference Usage Telemetry
CREATE TABLE IF NOT EXISTS ai.usage_logs (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    request_id UUID NOT NULL,
    task_type TEXT NOT NULL,
    category_requested TEXT NOT NULL DEFAULT 'auto',
    provider_id UUID REFERENCES ai.providers(id) ON DELETE SET NULL,
    provider_type TEXT NOT NULL,
    requested_model TEXT NOT NULL DEFAULT '',
    resolved_model TEXT NOT NULL DEFAULT '',
    resolved_upstream_provider TEXT NOT NULL DEFAULT '',
    is_free BOOLEAN NOT NULL DEFAULT FALSE,
    fallback_used BOOLEAN NOT NULL DEFAULT FALSE,
    attempts INTEGER NOT NULL DEFAULT 1,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    success BOOLEAN NOT NULL DEFAULT TRUE,
    error_code TEXT,
    error_message TEXT,
    privacy_verified BOOLEAN NOT NULL DEFAULT FALSE,
    pii_redacted_count INTEGER NOT NULL DEFAULT 0,
    document_id UUID,
    user_id UUID,
    created_by TEXT NOT NULL DEFAULT 'system',
    updated_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 7. Estimated & Reported Cost Telemetry
CREATE TABLE IF NOT EXISTS ai.cost_logs (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    usage_log_id BIGINT REFERENCES ai.usage_logs(id) ON DELETE CASCADE,
    provider_id UUID REFERENCES ai.providers(id) ON DELETE SET NULL,
    model_id TEXT NOT NULL DEFAULT '',
    estimated_cost_usd NUMERIC(12,6) NOT NULL DEFAULT 0,
    reported_cost_usd NUMERIC(12,6),
    billing_period TEXT NOT NULL,
    created_by TEXT NOT NULL DEFAULT 'system',
    updated_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 8. Rolling Model Failure Telemetry (for health-aware routing cooldowns)
CREATE TABLE IF NOT EXISTS ai.model_failures (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    provider_id UUID REFERENCES ai.providers(id) ON DELETE CASCADE,
    model_id TEXT NOT NULL DEFAULT '',
    task_type TEXT NOT NULL DEFAULT '',
    failure_kind TEXT NOT NULL CHECK (
        failure_kind IN (
            'unavailable',
            'timeout',
            'rate_limit',
            'invalid_response',
            'context_exceeded',
            'unsupported_vision',
            'privacy_rejected',
            'budget_exceeded',
            'auth_error',
            'unknown'
        )
    ),
    error_summary TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT 'system',
    updated_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 9. AI Control Plane Audit Log
CREATE TABLE IF NOT EXISTS ai.audit_logs (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    actor TEXT NOT NULL DEFAULT 'system',
    action TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target_id TEXT,
    details_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by TEXT NOT NULL DEFAULT 'system',
    updated_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 10. Configuration Snapshots for Versioned Rollback
CREATE TABLE IF NOT EXISTS ai.config_versions (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    version_number BIGINT NOT NULL UNIQUE,
    snapshot_json JSONB NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT 'system',
    updated_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Indexes for FKs, routing lookups, cooldown checks, and analytics aggregations
CREATE INDEX IF NOT EXISTS idx_ai_providers_category_active
    ON ai.providers(category, is_active, priority);
CREATE INDEX IF NOT EXISTS idx_ai_models_provider
    ON ai.models(provider_id, is_enabled);
CREATE INDEX IF NOT EXISTS idx_ai_routing_profiles_provider
    ON ai.routing_profiles(preferred_provider_id);
CREATE INDEX IF NOT EXISTS idx_ai_routing_profiles_model
    ON ai.routing_profiles(preferred_model_id);
CREATE INDEX IF NOT EXISTS idx_ai_usage_logs_created
    ON ai.usage_logs(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_ai_usage_logs_request_id
    ON ai.usage_logs(request_id);
CREATE INDEX IF NOT EXISTS idx_ai_usage_logs_provider
    ON ai.usage_logs(provider_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_ai_cost_logs_usage
    ON ai.cost_logs(usage_log_id);
CREATE INDEX IF NOT EXISTS idx_ai_cost_logs_created
    ON ai.cost_logs(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_ai_cost_logs_billing_period
    ON ai.cost_logs(billing_period);
CREATE INDEX IF NOT EXISTS idx_ai_model_failures_lookup
    ON ai.model_failures(provider_id, model_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_ai_audit_logs_created
    ON ai.audit_logs(created_at DESC);

-- Defense-in-Depth Row Level Security (matching 0001_feeliq_studio_platform.sql)
DO $$
DECLARE
    tbl RECORD;
BEGIN
    FOR tbl IN
        SELECT schemaname, tablename
        FROM pg_tables
        WHERE schemaname = 'ai'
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
