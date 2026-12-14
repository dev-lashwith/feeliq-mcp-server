# FeelIQ Timetable Studio & Supabase PostgreSQL Platform Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Transform the FeelIQ Timetable MCP Server into a scalable, multi-tenant **FeelIQ Timetable Studio** developer platform backed by **Supabase PostgreSQL 17** and a private **Supabase Storage** bucket, featuring self-service user Signup/Login (`/studio`), scoped API key lifecycle + usage monitoring, full-platform Admin Console (`:8001`) controls, and a unified FeelIQ V10 design theme (`#004aad` / `#ffa51f` / `#060606` / `#ffffff`, Poppins + JetBrains Mono).

**Architecture:**
- **Database Layer (`app/database.py`):** Dual-backend transactional interface. When `DATABASE_URL` is configured (production Supabase Postgres 17), uses `psycopg_pool.ConnectionPool` with `prepare_threshold=None` (Supavisor transaction pooler compatibility on port `6543`) and `sslmode=require`, returning dictionary-accessible rows with ISO UTC timestamps and UUID-string normalization. When `DATABASE_URL` is unset (offline sandbox unit tests), falls back cleanly to local `sqlite3` while translating schema prefixes (`core.`, `schedule.`, `access.`, `telemetry.`, `platform.`) and `%s` -> `?` placeholders so all SQL queries run cleanly in both environments.
- **Storage Layer (`app/storage_backend.py`):** Production Supabase Storage REST backend (`SUPABASE_URL` + `SUPABASE_SECRET_KEY` / legacy `SUPABASE_SERVICE_ROLE_KEY`) writing original PDFs, rendered page PNGs, and timetable crop PNGs into the private `timetable-files` bucket, with transparent local disk fallback under `TIMETABLE_STORAGE_DIR` when Supabase Storage env vars are unset.
- **Database Schemas on Supabase (`qhmyqoapwnhvxlhvujdw`):** Five non-colliding schemas (`core`, `schedule`, `access`, `telemetry`, `platform`) with `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY`, mandatory FK indexes, `btree_gist` time-window indexing (`INT4RANGE`), `CITEXT` faculty deduplication, `CIDR[]` allowlists, and `platform.settings` feature flags.
- **Self-Service Studio (`app/studio_api.py` + `app/studio.html`):** Public signup/login (`PBKDF2-SHA256 600k`, `access.user_sessions` sliding sessions, admin approval gate + signup toggle), user-scoped API key CRUD/rotate/revoke with quota & rate caps, real-time usage/latency analytics (`telemetry.api_activity`), interactive MCP playground, and client quickstart snippets.
- **Full-Platform Admin Control Plane (`app/admin_api.py` + `app/admin_dashboard.html`):** Extends the Nodus + Boston dashboard (aligned to FeelIQ V10 tokens) with Pending Signup Approvals, User Quota/Rate Overrides, Platform Settings toggles (`platform.settings`), and Uploaded Document/Timetable Moderation alongside Users, Keys, Auditlog, and Security.

**Tech Stack:** Python 3.12, FastAPI, FastMCP, psycopg[binary,pool] 3.2+, httpx, OpenCV, PyMuPDF, Supabase PostgreSQL 17, Supabase Storage, Pytest.

**Spec:** [2026-12-09-feeliq-studio-supabase-design.md](file:///c:/Users/lashw/Desktop/mcp%20server/timetable_analyzer-test-1/docs/superpowers/specs/2026-12-09-feeliq-studio-supabase-design.md)

**Global Constraints:**
- Never hardcode database passwords, `SUPABASE_SECRET_KEY` (`sb_secret_...`), or `MCP_KEY_PEPPER`; always load from environment variables.
- Never bypass Supavisor requirements (`prepare_threshold=None` is mandatory).
- Strictly enforce multi-tenant IDOR isolation in `/studio/api/*` (`WHERE user_id = %s` / document ownership check) and scope/quota/maintenance checks.
- Preserve SQLite offline unit testability because the sandbox has no external network access (only network/Supabase steps bypass sandbox).

**Review Focus:**
- Verify zero SQL syntax mismatches between PostgreSQL 17 and the offline SQLite compatibility translator.
- Verify Supabase Storage uploads, reads, manual crops, and cascading deletes keep database rows and bucket objects in sync.
- Verify Studio user signup approval (`pending` / `approved` / `suspended`), per-user `max_keys` / `max_rate_limit_per_min`, and `platform.settings` (`allow_public_signup`, `require_signup_approval`, `maintenance_mode`) work end-to-end.

---

### Task 1: Apply Production Schemas, Extensions, RLS, and Storage Bucket on Supabase (`qhmyqoapwnhvxlhvujdw`)

**Files:**
- Create: `mcp-server/migrations/postgres/0001_feeliq_studio_platform.sql`
- Create: `mcp-server/migrations/0007_studio_and_platform_controls.sql` (keeps offline SQLite test migration parity with Postgres columns)

- [ ] **Step 1: Author the idempotent PostgreSQL 17 DDL migration**

Write `mcp-server/migrations/postgres/0001_feeliq_studio_platform.sql` creating:
1. Extensions in `extensions` schema: `pgcrypto`, `citext`, `pg_trgm`, `btree_gist`.
2. Schemas: `core`, `schedule`, `access`, `telemetry`, `platform`.
3. `access` tables:
   - `access.admin_users(id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, email CITEXT NOT NULL UNIQUE, display_name TEXT NOT NULL, password_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'admin' CHECK (role IN ('superadmin', 'admin', 'viewer')), is_active BOOLEAN NOT NULL DEFAULT TRUE, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), last_login_at TIMESTAMPTZ)`
   - `access.admin_sessions(token_hash TEXT PRIMARY KEY, admin_user_id BIGINT NOT NULL REFERENCES access.admin_users(id) ON DELETE CASCADE, ip_address TEXT NOT NULL DEFAULT '', user_agent TEXT NOT NULL DEFAULT '', created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), expires_at TIMESTAMPTZ NOT NULL)`
   - `access.admin_login_attempts(attempt_key TEXT PRIMARY KEY, failed_count INTEGER NOT NULL DEFAULT 0, first_failed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), last_failed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), locked_until TIMESTAMPTZ)`
   - `access.api_users(id UUID PRIMARY KEY, name TEXT NOT NULL, email CITEXT UNIQUE, password_hash TEXT, notes TEXT NOT NULL DEFAULT '', role TEXT NOT NULL DEFAULT 'developer' CHECK (role IN ('developer', 'staff', 'admin')), approval_status TEXT NOT NULL DEFAULT 'approved' CHECK (approval_status IN ('pending', 'approved', 'rejected')), max_keys INTEGER, max_rate_limit_per_min INTEGER, is_active BOOLEAN NOT NULL DEFAULT TRUE, email_verified BOOLEAN NOT NULL DEFAULT FALSE, last_login_at TIMESTAMPTZ, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW())`
   - `access.user_sessions(token_hash TEXT PRIMARY KEY, user_id UUID NOT NULL REFERENCES access.api_users(id) ON DELETE CASCADE, ip_address TEXT NOT NULL DEFAULT '', user_agent TEXT NOT NULL DEFAULT '', created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), expires_at TIMESTAMPTZ NOT NULL)`
   - `access.api_keys(id UUID PRIMARY KEY, user_id UUID NOT NULL REFERENCES access.api_users(id) ON DELETE CASCADE, name TEXT NOT NULL, key_prefix TEXT NOT NULL, key_hash TEXT NOT NULL UNIQUE, status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'revoked')), scope TEXT NOT NULL DEFAULT 'approve' CHECK (scope IN ('read', 'extract', 'approve')), rate_limit_per_min INTEGER, allowed_cidrs TEXT NOT NULL DEFAULT '', rotated_from_id UUID REFERENCES access.api_keys(id) ON DELETE SET NULL, expires_at TIMESTAMPTZ, last_used_at TIMESTAMPTZ, usage_count INTEGER NOT NULL DEFAULT 0, revoked_at TIMESTAMPTZ, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW())`
4. `core` tables:
   - `core.documents(id UUID PRIMARY KEY, owner_user_id UUID REFERENCES access.api_users(id) ON DELETE SET NULL, filename TEXT NOT NULL, storage_dir TEXT NOT NULL, sha256 CHAR(64) NOT NULL, page_count INTEGER NOT NULL CHECK (page_count > 0), uploaded_at TIMESTAMPTZ NOT NULL DEFAULT NOW())`
   - `core.pages(id UUID PRIMARY KEY, document_id UUID NOT NULL REFERENCES core.documents(id) ON DELETE CASCADE, page_number INTEGER NOT NULL CHECK (page_number > 0), image_path TEXT NOT NULL, width INTEGER NOT NULL CHECK (width > 0), height INTEGER NOT NULL CHECK (height > 0), crop_path TEXT, crop_json JSONB, crop_confidence DOUBLE PRECISION, crop_status TEXT NOT NULL DEFAULT 'not_found' CHECK (crop_status IN ('not_found', 'detected', 'review_required', 'verified')), ocr_json JSONB, UNIQUE(document_id, page_number))`
   - `core.timetables(id UUID PRIMARY KEY, page_id UUID NOT NULL UNIQUE REFERENCES core.pages(id) ON DELETE CASCADE, owner_user_id UUID REFERENCES access.api_users(id) ON DELETE SET NULL, metadata_json JSONB NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW())`
   - `core.timetable_versions(id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, timetable_id UUID NOT NULL REFERENCES core.timetables(id) ON DELETE CASCADE, version_number INTEGER NOT NULL CHECK (version_number > 0), source TEXT NOT NULL CHECK (source IN ('ai_original', 'corrected', 'verified')), verification_status TEXT NOT NULL CHECK (verification_status IN ('unverified', 'corrected', 'verified')), confidence DOUBLE PRECISION, table_json JSONB NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), UNIQUE(timetable_id, version_number))`
   - `core.page_extractions(id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, timetable_id UUID NOT NULL REFERENCES core.timetables(id) ON DELETE CASCADE, extraction_kind TEXT NOT NULL CHECK (extraction_kind IN ('original_page', 'verified_page')), extraction_json JSONB NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW())`
   - `core.verification_log(id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, timetable_id UUID NOT NULL REFERENCES core.timetables(id) ON DELETE CASCADE, version_id BIGINT NOT NULL REFERENCES core.timetable_versions(id) ON DELETE CASCADE, action TEXT NOT NULL, notes TEXT, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW())`
5. `schedule` tables:
   - `schedule.subjects(id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, code TEXT NOT NULL DEFAULT '', name TEXT NOT NULL DEFAULT '', abbr TEXT NOT NULL DEFAULT '', UNIQUE(code, name))`
   - `schedule.faculty(id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, canonical_name CITEXT NOT NULL UNIQUE, display_name TEXT NOT NULL, abbr TEXT NOT NULL DEFAULT '')`
   - `schedule.schedule_slots(id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, timetable_id UUID NOT NULL REFERENCES core.timetables(id) ON DELETE CASCADE, document_id UUID NOT NULL REFERENCES core.documents(id) ON DELETE CASCADE, page_id UUID NOT NULL REFERENCES core.pages(id) ON DELETE CASCADE, subject_id BIGINT REFERENCES schedule.subjects(id) ON DELETE SET NULL, faculty_id BIGINT REFERENCES schedule.faculty(id) ON DELETE SET NULL, semester TEXT NOT NULL DEFAULT '', class_name TEXT NOT NULL DEFAULT '', stream TEXT NOT NULL DEFAULT '', section TEXT NOT NULL DEFAULT '', room TEXT NOT NULL DEFAULT '', academic_session TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT '', is_verified BOOLEAN NOT NULL DEFAULT FALSE, day_name TEXT NOT NULL, day_order INTEGER NOT NULL, start_time TEXT NOT NULL, end_time TEXT NOT NULL, start_minutes INTEGER NOT NULL, end_minutes INTEGER NOT NULL, time_window INT4RANGE GENERATED ALWAYS AS (int4range(start_minutes, end_minutes, '[)')) STORED, slot_kind TEXT NOT NULL DEFAULT 'class', subject_code TEXT NOT NULL DEFAULT '', subject_name TEXT NOT NULL DEFAULT '', subject_abbr TEXT NOT NULL DEFAULT '', faculty_name TEXT NOT NULL DEFAULT '', faculty_abbr TEXT NOT NULL DEFAULT '', batch TEXT NOT NULL DEFAULT '', room_slot TEXT NOT NULL DEFAULT '', raw_text TEXT NOT NULL DEFAULT '', created_at TIMESTAMPTZ NOT NULL DEFAULT NOW())`
6. `telemetry` tables:
   - `telemetry.api_activity(id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, key_id UUID REFERENCES access.api_keys(id) ON DELETE SET NULL, user_id UUID REFERENCES access.api_users(id) ON DELETE SET NULL, tool_name TEXT NOT NULL, status_code INTEGER NOT NULL, succeeded BOOLEAN NOT NULL DEFAULT TRUE, duration_ms DOUBLE PRECISION NOT NULL DEFAULT 0, message TEXT NOT NULL DEFAULT '', created_at TIMESTAMPTZ NOT NULL DEFAULT NOW())`
   - `telemetry.admin_audit(id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, admin_email TEXT NOT NULL, action TEXT NOT NULL, target_type TEXT NOT NULL, target_id TEXT, details_json JSONB, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW())`
   - `telemetry.rate_limit_windows(key_id UUID NOT NULL REFERENCES access.api_keys(id) ON DELETE CASCADE, window_epoch BIGINT NOT NULL, hit_count INTEGER NOT NULL DEFAULT 1, PRIMARY KEY (key_id, window_epoch))`
7. `platform` table + defaults:
   - `platform.settings(key TEXT PRIMARY KEY, value_json JSONB NOT NULL, updated_by TEXT NOT NULL DEFAULT 'system', updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW())`
   - Seed keys: `allow_public_signup` (`true`), `require_signup_approval` (`false`), `default_user_max_keys` (`5`), `default_rate_limit_per_min` (`120`), `maintenance_mode` (`false`), `platform_announcement` (`""`).
8. **Mandatory Indexes & Defense-in-Depth RLS:**
   - B-tree indexes on every FK (`pages.document_id`, `timetables.owner_user_id`, `api_keys.user_id`, `user_sessions.user_id`, `admin_sessions.admin_user_id`, `api_activity(key_id, created_at DESC)`, `api_activity(user_id, created_at DESC)`), GiST index on `schedule.schedule_slots USING GIST (day_order, time_window)`, trigram indexes on `faculty_name` / `subject_name`.
   - `ALTER TABLE ... ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY` on all tables across `core`, `schedule`, `access`, `telemetry`, `platform` with restrictive server-only / `current_user IN ('postgres', 'service_role')` policies so Supabase PostgREST `anon` / `authenticated` JWTs cannot read/write sensitive tables directly.
9. **Supabase Storage Bucket & Object RLS:**
   - Insert/upsert private bucket `'timetable-files'` (`public = false`, `file_size_limit = 20971520`, `allowed_mime_types = ARRAY['application/pdf','image/png','image/jpeg','image/webp']`) into `storage.buckets`.

- [ ] **Step 2: Author SQLite offline test migration `0007_studio_and_platform_controls.sql`**

Add matching columns/tables to local SQLite migrations (`api_users`: `password_hash`, `role`, `approval_status`, `max_keys`, `max_rate_limit_per_min`, `email_verified`, `last_login_at`; `user_sessions`; `documents.owner_user_id`; `timetables.owner_user_id`; `platform_settings` table & seed rows).

- [ ] **Step 3: Apply the PostgreSQL migration to live Supabase project `qhmyqoapwnhvxlhvujdw`**

Call `supabase_mcp:apply_migration` (`project_id="qhmyqoapwnhvxlhvujdw"`, `name="feeliq_studio_platform"`, `query=...`) and separately create the `timetable-files` bucket via `supabase_mcp:apply_migration` (`name="create_timetable_storage_bucket"`).

- [ ] **Step 4: Verify live Supabase schema & advisors**

Run `supabase_mcp:execute_sql` to verify tables across all 5 schemas and `storage.buckets`, then call `supabase_mcp:get_advisors` (`type="security"` and `type="performance"`) to verify zero critical lints remain.

---

### Task 2: Dual PostgreSQL (`psycopg_pool`) & Offline SQLite Test Adapter (`app/config.py`, `app/database.py`)

**Files:**
- Modify: `mcp-server/requirements.txt`
- Modify: `mcp-server/app/config.py`
- Modify: `mcp-server/app/database.py`
- Create: `mcp-server/tests/test_database_dual_mode.py`

- [ ] **Step 1: Add Python dependencies**

Append `psycopg[binary,pool]>=3.2.0` and `httpx>=0.27.0` to `mcp-server/requirements.txt` (needed for Supabase ConnectionPool and Supabase Storage async/sync HTTP requests).

- [ ] **Step 2: Expand `app/config.py` environment settings**

Add:
- `DATABASE_URL = os.getenv("DATABASE_URL", "").strip()`
- `DB_POOL_MIN = max(1, int(os.getenv("DB_POOL_MIN", "1")))`
- `DB_POOL_MAX = max(DB_POOL_MIN, int(os.getenv("DB_POOL_MAX", "10")))`
- `SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip().rstrip("/")`
- `SUPABASE_SECRET_KEY = (os.getenv("SUPABASE_SECRET_KEY", "") or os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")).strip()`
- `SUPABASE_STORAGE_BUCKET = os.getenv("SUPABASE_STORAGE_BUCKET", "timetable-files").strip() or "timetable-files"`
- `USER_SESSION_TTL_HOURS = max(1, int(os.getenv("USER_SESSION_TTL_HOURS", "168")))`

- [ ] **Step 3: Write failing unit tests in `tests/test_database_dual_mode.py`**

Test:
1. `_translate_sql_for_sqlite(...)` converts `%s` -> `?`, strips `core.`, `schedule.`, `access.`, `telemetry.`, `platform.` prefixes (outside quoted string literals!), and maps `NOW()` -> `CURRENT_TIMESTAMP` and `platform.settings` -> `platform_settings`.
2. `_normalize_pg_value(...)` converts `datetime` -> ISO UTC string ending in `+00:00` (or `Z`-compatible ISO), `uuid.UUID` -> `str`, JSON dicts/lists kept intact, and ensures SQLite mode executes CRUD cleanly.
3. Pool initialization function validates `prepare_threshold=None` is passed to `ConnectionPool` kwargs (checked via monkeypatched `ConnectionPool` spy in offline unit test!).

- [ ] **Step 4: Implement `app/database.py`**

Implement:
- Backend detection helper `is_postgres() -> bool` (`bool(DATABASE_URL or _get_database_url())`).
- PostgreSQL `psycopg_pool.ConnectionPool` singleton (`min_size=DB_POOL_MIN`, `max_size=DB_POOL_MAX`, `kwargs={"prepare_threshold": None, "row_factory": dict_row, "autocommit": False}` and `sslmode=require` normalization when connecting to Supabase hosts).
- Thin `_PgCursorWrapper` / `_PgConnectionWrapper` so `connection.execute(sql, params).fetchone()` / `.fetchall()` matches the exact dict-like `row["col"]` interface and auto-normalizes `datetime` / `UUID` / `JSONB` values.
- Thin `_SqliteCompatConnection` wrapping `sqlite3.Connection` to strip `core.|schedule.|access.|telemetry.|platform.` and `platform_settings` alias, convert `%s` -> `?` safely, and coerce `bool` params cleanly while keeping `DATABASE_PATH`, `STORAGE_ROOT`, and `_initialized` completely intact for existing tests!
- `database_health() -> dict` returning backend type (`postgres` vs `sqlite`), pool stats or DB file status, without exposing secrets.
- `is_valid_uuid(value: str) -> bool` and `parse_json_field(value: Any, default: Any = None)` so `UUID` column lookups validate input before querying Postgres (returning clean `404` on invalid IDs) and `JSONB`/`TEXT` columns decode identically across Postgres and SQLite.

- [ ] **Step 5: Run pytest on `tests/test_database_dual_mode.py` + `tests/test_stage6_admin_panel.py`**

Run `pytest tests/test_database_dual_mode.py tests/test_stage6_admin_panel.py -q` and confirm all pass.

---

### Task 3: Supabase Storage Bucket Backend & Document Workflow Integration

**Files:**
- Create: `mcp-server/app/storage_backend.py`
- Modify: `mcp-server/app/document_api.py`
- Modify: `mcp-server/app/mcp_server.py`
- Create: `mcp-server/tests/test_storage_backend.py`

- [ ] **Step 1: Write failing tests in `tests/test_storage_backend.py`**

Test using mocked `httpx` client:
- Local fallback mode: `save_bytes`, `read_bytes`, `delete_object`, `delete_prefix` write and read inside `STORAGE_ROOT` and prevent path traversal (`..`).
- Supabase Storage mode (`SUPABASE_URL` + `SUPABASE_SECRET_KEY`): `save_bytes("doc1/original.pdf", ...)` sends `POST /storage/v1/object/timetable-files/doc1/original.pdf` with `apikey` + `Authorization: Bearer <secret>` and `x-upsert: true`; `read_bytes(...)` sends `GET /storage/v1/object/timetable-files/...`; `delete_prefix("doc1/")` lists and removes bucket objects cleanly.

- [ ] **Step 2: Implement `app/storage_backend.py`**

Provide uniform storage primitives:
- `storage_mode() -> Literal["supabase", "local"]`
- `object_key(document_id: str, *parts: str) -> str` (e.g. `f"{document_id}/pages/page_0001.png"`)
- `save_bytes(key: str, data: bytes, content_type: str = "application/octet-stream") -> str` (writes to Supabase Storage bucket when configured, or `STORAGE_ROOT / key` locally; returns canonical key or relative path stored in DB).
- `save_cv_image(key: str, image: np.ndarray) -> str` (encodes `.png` via `cv2.imencode(".png", image)` -> `save_bytes`).
- `read_bytes(path_or_key: str) -> bytes | None` (resolves local file first if exists, otherwise fetches from Supabase Storage if configured).
- `read_cv_image(path_or_key: str) -> np.ndarray | None` (`read_bytes` -> `cv2.imdecode`).
- `delete_object(path_or_key: str) -> None`
- `delete_document_assets(document_id: str, storage_dir: str | None = None) -> None`

- [ ] **Step 3: Wire `storage_backend.py` into `app/document_api.py` and `app/mcp_server.py`**

Update:
- `upload_document`, `upload_image_document`, `_save_rendered_page`: store `original.pdf` / `original.*`, page PNGs, and crop PNGs via `save_bytes` / `save_cv_image`, storing object keys cleanly in `documents.storage_dir` and `pages.image_path` / `pages.crop_path`.
- `get_page_image`, `get_page_crop`, and `mcp_server._read_page_image`: read via `read_bytes(...)` and return `Response(content=..., media_type="image/png")` (so Supabase Storage images stream straight to HTTP/MCP callers without requiring local disk copies!).
- `save_manual_crop`, `extract_timetable`, `analyze_original_page`: load page/crop via `read_cv_image(...)` and save manual crops via `save_cv_image(...)`.
- `delete_document`, `delete_timetable`: delete assets via `delete_document_assets(...)` / `delete_object(...)`.

- [ ] **Step 4: Run `tests/test_storage_backend.py` and `tests/test_document_workflow.py` + `tests/test_stage1_lifecycle.py`**

Verify local workflow tests pass unchanged alongside the new Supabase Storage unit tests.

---

### Task 4: Migrate Application Queries to Schema-Qualified Postgres/SQLite SQL + Platform Settings Helpers

**Files:**
- Modify: `mcp-server/app/admin_security.py`
- Modify: `mcp-server/app/document_api.py`
- Modify: `mcp-server/app/schedule_parser.py`
- Modify: `mcp-server/app/schedule_queries.py`
- Modify: `mcp-server/app/mcp_api_main.py`

- [ ] **Step 1: Add Platform Settings & User Session helpers to `app/admin_security.py`**

Add cached (`10s` TTL, explicit invalidation on write) helpers:
- `get_platform_settings(connection=None) -> dict[str, Any]` reading `platform.settings` with safe defaults (`allow_public_signup=True`, `require_signup_approval=False`, `default_user_max_keys=5`, `default_rate_limit_per_min=120`, `maintenance_mode=False`, `platform_announcement=""`).
- `update_platform_settings(updates: dict[str, Any], updated_by: str) -> dict[str, Any]`.
- `authenticate_user_session(raw_token: str, *, client_ip: str = "") -> dict | None` for Studio cookie/bearer sessions against `access.user_sessions` joined with `access.api_users` (`is_active = TRUE` and `approval_status = 'approved'`).
- Enhance `authenticate_mcp_key`: enforce `u.approval_status = 'approved'` as well as `u.is_active = TRUE` and `k.status = 'active'`; resolve effective `rate_limit_per_min` considering per-key limit, per-user `max_rate_limit_per_min` ceiling, and `platform.settings['default_rate_limit_per_min']`.

- [ ] **Step 2: Schema-qualify & SQL-neutralize queries across `admin_security.py`, `document_api.py`, `schedule_parser.py`, `schedule_queries.py`**

- Convert `?` -> `%s` and prefix tables (`core.*`, `schedule.*`, `access.*`, `telemetry.*`, `platform.*`).
- Pass Python `datetime.now(timezone.utc)` ISO strings for timestamp comparisons and `since_24h` cutoffs instead of SQLite-only `datetime('now', ...)`.
- Handle JSON fields seamlessly whether the DB returns parsed `dict`/`list` (`JSONB` in Postgres) or JSON `str` (SQLite) via a small `parse_json_field(value)` helper in `app/database.py`.
- Enforce optional `owner_user_id` attribution on `core.documents` / `core.timetables` when uploaded via Studio or user-scoped MCP keys.
- In `mcp_api_main.py`: block mutating `/mcp` / `/mcp/tools/*` calls with HTTP `503` when `platform.settings["maintenance_mode"]` is enabled (exempting `/health`, `/studio*`, `/assets*`, `/`, `/mcp/docs`).

- [ ] **Step 3: Run existing core test suite**

Run `pytest tests/test_api.py tests/test_stage1_lifecycle.py tests/test_stage2_extraction.py tests/test_stage3_schedules.py tests/test_stage4_platform.py tests/test_stage5_auth.py -q` to confirm zero regressions.

---

### Task 5: Self-Service Developer Studio Backend (`app/studio_api.py`)

**Files:**
- Create: `mcp-server/app/studio_api.py`
- Modify: `mcp-server/app/mcp_api_main.py`
- Create: `mcp-server/tests/test_studio_api.py`

- [ ] **Step 1: Write failing tests in `tests/test_studio_api.py`**

Cover:
1. Signup flow: password policy (`>= 10 chars`, mixed complexity), duplicate email `409`, signup blocked `403` when `allow_public_signup=False`, signup creates `approval_status='pending'` when `require_signup_approval=True` and blocks login until approved.
2. Login / lockout / logout / `/studio/api/me`: sets `HttpOnly` Studio session cookie (`feeliq_studio_session`) + returns session metadata; fails with `401` on wrong password and locks out after `ADMIN_LOGIN_MAX_ATTEMPTS`.
3. Per-user API key CRUD + strict IDOR isolation:
   - User A creates, updates, rotates (`POST /keys/{id}/rotate`), and revokes (`POST /keys/{id}/revoke`) their own key.
   - User A hitting User B's key ID gets `404`.
   - Enforces `max_keys` quota (`403` when active keys >= user's `max_keys` or `default_user_max_keys`) and caps custom `rate_limit_per_min` at user's `max_rate_limit_per_min`.
4. `/studio/api/overview` & `/studio/api/usage`: returns strictly `WHERE user_id = current_user.id` 24h call counts, hourly buckets, avg latency, top tools, and key-level breakdowns.
5. `/studio/api/timetables` & `/studio/api/playground/run`: executes MCP tools scoped with user's key context cleanly and logs activity under user's `user_id`.

- [ ] **Step 2: Implement `app/studio_api.py`**

Expose FastAPI router `/studio/api`:
- `POST /studio/api/signup`
- `POST /studio/api/login`
- `POST /studio/api/logout`
- `GET /studio/api/me`
- `PATCH /studio/api/account` (update display name / rotate password with current password check)
- `GET /studio/api/public-config` (returns safe public flags: `allow_public_signup`, `require_signup_approval`, `maintenance_mode`, `platform_announcement`)
- `GET /studio/api/overview`
- `GET /studio/api/keys`
- `POST /studio/api/keys`
- `PATCH /studio/api/keys/{key_id}`
- `POST /studio/api/keys/{key_id}/rotate`
- `POST /studio/api/keys/{key_id}/revoke`
- `GET /studio/api/usage`
- `GET /studio/api/timetables`
- `POST /studio/api/playground/run` (executes read/user-authorized MCP tools using the Studio user's identity/selected key and records telemetry cleanly)

Mount `/studio`, `/studio/login`, and `studio_api.router` inside `app/mcp_api_main.py`.

- [ ] **Step 3: Run `pytest tests/test_studio_api.py -q`**

Verify every auth, quota, IDOR, and telemetry assertion passes.

---

### Task 6: Sarvam Studio-Style UI (`app/studio.html`) + Unified FeelIQ V10 Navigation (`index.html`, `mcp_docs.html`)

**Files:**
- Create: `mcp-server/app/studio.html`
- Modify: `mcp-server/app/index.html`
- Modify: `mcp-server/app/mcp_docs.html`
- Modify: `mcp-server/tests/test_studio_api.py` (add DOM/script binding checks)

- [ ] **Step 1: Build `app/studio.html` using exact FeelIQ V10 tokens**

- **Theme Tokens:** `--feeliq-blue: #004aad`, `--feeliq-blue-dark: #003782`, `--feeliq-orange: #ffa51f`, `--feeliq-black: #060606`, `--feeliq-white: #ffffff`, `--surface-blue: #eaf2ff`, `--surface-warm: #fff7eb`, `--border-soft: #e2e8f2`, `Poppins` + `JetBrains Mono`.
- **Unauthenticated Auth View (clean split card):**
  - Left column: FeelIQ branding badge, live platform announcement/maintenance notice if active, 3 concise platform highlights (Self-service Keys, Real-time Telemetry, Claude/Gemini/Cursor Connect).
  - Right column: Tabbed Sign In / Create Developer Account form handling `pending approval` and `signup disabled` states gracefully.
- **Authenticated Studio Shell (Sarvam Studio-style white left sidebar + clean white topbar):**
  - Sidebar nav: `Overview`, `API Keys`, `Usage & Monitor`, `Playground & Clients`, `Account`, plus quick links (`Home /`, `MCP Docs`).
  - **Overview:** 4 KPI cards (Active Keys / Quota, 24h Requests, Error Rate, Avg Latency ms), 24h Hourly Call Hatched Bar Chart + Top Tools breakdown (matching our Nodus/Boston SVG chart aesthetic in `#004aad` / `#ffa51f`).
  - **API Keys:** Quota meter (`used / max_keys`), Create Key modal (name, scope `read|extract|approve`, custom rate limit, CIDR allowlist, expiry), one-time plaintext secret reveal modal with copy button, inline Edit/Rotate/Revoke actions.
  - **Usage & Monitor:** Filter by Key, Status, Tool Name; latency & status pills; paginated activity stream.
  - **Playground & Clients:** Interactive tool runner (`check_backend_status`, `list_timetables`, `find_free_faculty`, `find_free_rooms`, `detect_schedule_clashes`, etc.) + copyable MCP configuration snippets with real client tabs (`Claude Code`, `Gemini CLI`, `Cursor`, `VS Code`, `OpenCode`, `Codex`) injecting the user's endpoint/key header format.
  - **Account:** Profile update, password rotation, active quota/rate cap display.

- [ ] **Step 2: Align `index.html` and `mcp_docs.html` navigation & theme**

- Add `Studio` link button (`/studio`) cleanly beside `MCP-API Docs` in `index.html` navbar and Hero/Docs CTA, keeping FeelIQ V10 `#004aad` / `#ffa51f` styling exact.
- Add `Developer Studio` top-right nav link in `mcp_docs.html` pointing to `/studio` so users can immediately generate their API key while reading docs, and verify `mcp_docs.html` CSS custom properties use exact FeelIQ V10 tokens.

- [ ] **Step 3: Verify JS/DOM consistency**

Extend `tests/test_studio_api.py` to assert:
- `/studio` returns `200`, `text/html`, renders all sidebar tabs, `#004aad`, `#ffa51f`, and `Poppins`.
- Every `getElementById("...")` and `onclick="..."` referenced in `studio.html` script corresponds to an existing DOM ID / defined global function.

---

### Task 7: Full-Platform Admin Panel Controls (`app/admin_api.py`, `app/admin_dashboard.html`)

**Files:**
- Modify: `mcp-server/app/admin_api.py`
- Modify: `mcp-server/app/admin_dashboard.html`
- Modify: `mcp-server/tests/test_stage6_admin_panel.py`

- [ ] **Step 1: Expand `app/admin_api.py` for Platform Governance & Moderation**

Add endpoints (requiring Admin session + CSRF; `superadmin`/`admin` RBAC + audit logging):
- Upgrade `UserUpdate` & `list_users`: support updating `approval_status` (`pending|approved|rejected`), `role`, `max_keys`, `max_rate_limit_per_min`, and filtering by `approval_status`.
- `POST /admin/users/{user_id}/approve` & `POST /admin/users/{user_id}/reject` (immediately logs audit entry and allows/blocks Studio login & keys).
- `GET /admin/platform/settings` & `PUT /admin/platform/settings` (manage `allow_public_signup`, `require_signup_approval`, `default_user_max_keys`, `default_rate_limit_per_min`, `maintenance_mode`, `platform_announcement`).
- `GET /admin/documents` & `DELETE /admin/documents/{document_id}` (paginated document/timetable listing with page count, timetable count, owner info, and cascading deletion across DB + Supabase Storage).
- Update `system_status` (`/admin/system`) and `overview` to report DB backend (`postgres` vs `sqlite`), Storage backend (`supabase` vs `local`), pending user count, and active Studio session count.

- [ ] **Step 2: Redesign/update `app/admin_dashboard.html` with FeelIQ V10 Tokens & Platform Tabs**

- Update CSS tokens from Boston green (`#0d9488`) / teal accents to exact FeelIQ V10 tokens (`--feeliq-blue: #004aad`, `--feeliq-orange: #ffa51f`, `--surface-blue: #eaf2ff`, `--surface-warm: #fff7eb`, `Poppins` + `JetBrains Mono`) while keeping the crisp Nodus + Boston dashboard structure cleanly intact.
- Add sidebar items: `Documents & Timetables` (moderation table + delete) and `Platform Controls` (public signup toggle, signup approval queue switch, default key quota, default rate limit, maintenance mode switch, platform announcement banner, pending signup approval badge).
- Enhance `Users` view with `Pending Approvals` quick filter, one-click `Approve` / `Reject` buttons, and inline quota/rate-limit override controls.

- [ ] **Step 3: Expand `tests/test_stage6_admin_panel.py`**

Add tests verifying:
1. Admin approval workflow (`pending` user -> cannot log in -> admin approves -> can log in and create keys).
2. Per-user `max_keys` and `max_rate_limit_per_min` enforcement.
3. `GET/PUT /admin/platform/settings` updates persistence and audit trail.
4. `GET/DELETE /admin/documents` moderation deletes DB rows + storage files cleanly.
5. DOM / JS integrity check verifying every referenced element ID and handler in `admin_dashboard.html` exists.

---

### Task 8: Live Supabase Verification, Full Pytest Verification, and Documentation

**Files:**
- Modify: `mcp-server/.env.example` (or create if absent)
- Modify: `README.md`

- [ ] **Step 1: Verify `.env.example` & `README.md` documentation**

Document all production environment variables (`DATABASE_URL` Supavisor pooler URI port `6543`, `SUPABASE_URL`, `SUPABASE_SECRET_KEY`, `SUPABASE_STORAGE_BUCKET`, `DB_POOL_MIN`, `DB_POOL_MAX`, `MCP_KEY_PEPPER`, `CORS_ALLOWED_ORIGINS`, `TRUST_PROXY_HEADERS`, `ADMIN_BOOTSTRAP_EMAIL`, `ADMIN_BOOTSTRAP_PASSWORD`), Studio routes (`/studio`), and full Admin Console routes.

- [ ] **Step 2: Install new Python deps (`psycopg[binary,pool]`, `httpx`) and run complete test suite**

Run `pip install -r mcp-server/requirements.txt` (`BypassSandbox: true` only for pip install) and then run `pytest` across all test modules inside sandbox (`BypassSandbox: false`). Fix any failure and re-run cleanly.

- [ ] **Step 3: Live Supabase verification check (if `DATABASE_URL` is configured in `.env`, plus `supabase_mcp` SQL checks)**

Inspect live Supabase `qhmyqoapwnhvxlhvujdw` schemas, indexes, RLS status, `platform.settings`, and `storage.buckets` via `supabase_mcp:execute_sql` and confirm `get_advisors` returns clean results.
