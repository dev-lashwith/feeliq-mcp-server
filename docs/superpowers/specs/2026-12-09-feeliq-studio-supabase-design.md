# FeelIQ Timetable Studio & Supabase PostgreSQL Platform Design

**Date:** 2026-12-09  
**Status:** Approved (Approach A + Supabase Storage Bucket)  
**Target Supabase Project:** `timetable_mcp` (`qhmyqoapwnhvxlhvujdw`, region `ap-northeast-1`, PostgreSQL `17.12`)

---

## 1. Intent & Goals

Transform the current single-admin MCP server into a production-ready, multi-tenant **FeelIQ Timetable Studio** platform powered by **Supabase PostgreSQL 17**:

1. **Self-Service Developer Studio (`/studio`, Sarvam Studio-style):**
   - Public user **Signup & Sign in** (with email validation, PBKDF2-SHA256 600k hashing, brute-force lockout protection, and sliding sessions).
   - Personal Studio workspace where developers create, configure (scope, CIDR allowlists, custom rate limits, expiry), rotate (with optional grace window), and revoke **their own** `timetable_live_...` API keys.
   - Real-time personal **Key Monitoring & Analytics**: 24h request volume/error charts, per-key call counts, average latency (`ms`), recent tool call history, interactive MCP Playground, and copyable client configs (Claude Code, Gemini CLI, Cursor, VS Code, OpenCode, Codex, Windsurf).
2. **Production Supabase PostgreSQL Backend:**
   - Replace direct `sqlite3` runtime coupling with a pooled PostgreSQL 17 backend via `psycopg[binary,pool]` (`ConnectionPool` tuned for Supabase Supavisor transaction pooling on port `6543`, `sslmode=require`, `prepare_threshold=None`).
   - Apply clean, non-colliding schemas (`core`, `schedule`, `access`, `telemetry`, `platform`) directly to Supabase project `qhmyqoapwnhvxlhvujdw` with **RLS enabled** and proper indexes (`INT4RANGE` + `btree_gist`, `GIN`, `CITEXT`, `CIDR[]`, `BYTEA`, `UNLOGGED` rate limits).
3. **Full-Platform Admin Control Plane (`:8001`):**
   - Full user & signup lifecycle management (approve pending signups, suspend/activate users, set per-user key quotas and max rate-limit caps).
   - **Platform Governance (`platform.settings`):** Global feature flags & defaults (`allow_public_signup`, `require_signup_approval`, `default_user_max_keys`, `default_rate_limit_per_min`, `maintenance_mode`).
   - **Content & Schedule Moderation:** Inspect/delete ingested documents and timetables across the platform, inspect clash & workload counts.
   - Security console: active sessions, login lockouts, multi-admin RBAC, runtime posture, and CSV audit export.
4. **Unified FeelIQ V10 Visual Identity:**
   - Standardize `/`, `/mcp/docs`, `/studio`, and `:8001` Admin Console on the FeelIQ palette (`#004aad` blue, `#ffa51f` orange, `#060606` ink, `#ffffff` surface, `#eaf2ff` / `#fff7eb` tints, `#e2e8f2` borders, **Poppins** + **JetBrains Mono**) while keeping the clean white-sidebar + hatched/spline telemetry layout in Admin and Studio.

### Non-Goals / Anti-Goals
- No hardcoded secrets or bypassing auth checks; never expose `service_role` keys or database passwords in browser assets or git-tracked files.
- Never collide with Supabase's system schemas (`auth`, `storage`, `realtime`, `vault`).

---

## 2. Approaches Considered

### Approach A — Supabase PostgreSQL (`psycopg[binary,pool]` + `DATABASE_URL`) + Platform `access` Schema Auth (Recommended)
- **Database:** FastAPI (`mcp_api_main`, `admin_main`) connects to Supabase PostgreSQL 17 over `DATABASE_URL` (`ConnectionPool`) using dedicated schemas `core`, `schedule`, `access`, `telemetry`, `platform`.
- **Auth & Sessions:** Self-service Studio signup/login, user sessions (`access.user_sessions`), admin sessions (`access.admin_sessions`), API keys (`access.api_keys`), and platform settings live inside Supabase PostgreSQL under one transactional boundary.
- **Storage:** Uses Supabase Storage buckets when `SUPABASE_URL` + `SUPABASE_SERVICE_ROLE_KEY` are configured, or local storage path (`TIMETABLE_STORAGE_DIR`) as clean interface fallback.
- **Trade-offs:** Instant admin controls (approval, quotas, suspension immediately kill active keys and user sessions in one transaction), zero SMTP email confirmation friction blocking initial signups, works identically against local/CI Postgres too.

### Approach B — Supabase Auth (GoTrue JWTs) + Supabase Storage + Postgres
- **Auth:** Studio delegates signup/login to Supabase GoTrue (`/auth/v1/signup`, `/auth/v1/token`), backend verifies Supabase ES256/RS256 JWKS JWTs, while MCP keys & rate limits still live in Postgres.
- **Trade-offs:** Splits user lifecycle across external GoTrue + local Postgres; requires Supabase Dashboard email/SMTP setup before signups work smoothly.

**Recommendation:** **Approach A** (with optional GoTrue JWT bridging later if needed). Migrations can be pushed directly to your `timetable_mcp` Supabase project via the installed Supabase MCP server.

---

## 3. Database Architecture on Supabase (`qhmyqoapwnhvxlhvujdw`)

Because `auth` and `storage` are reserved Supabase system schemas, application tables use 5 dedicated schemas (all with `ENABLE ROW LEVEL SECURITY` defense-in-depth and restricted to server roles; nothing exposed unauthenticated to `anon`):

- **`core`:** `documents` (`UUID PK`, `sha256 CHAR(64) UQ`), `pages` (`crop_box JSONB`, `ocr_payload JSONB`), `timetables` (`owner_user_id UUID FK`), `timetable_versions` (`table_data JSONB`), `page_extractions` (`extraction_data JSONB`), `verification_log`.
- **`schedule`:** `subjects` (`UQ(code, name)`), `faculty` (`CITEXT`), `schedule_slots` (`day_order SMALLINT`, `time_window INT4RANGE`, `GiST (day_order, time_window)`).
- **`access`:** `admin_users` (`PBKDF2 600k`, `role`), `admin_sessions` (`BYTEA`), `admin_login_attempts`, `api_users` (`password_hash`, `approval_status`, `max_keys`, `max_rate_limit_per_min`), `user_sessions` (`BYTEA token_hash`, `INET`), `api_keys` (`user_id UUID FK`, `BYTEA key_hash`, `CIDR[]`, `scope`, `rotated_from_id`).
- **`telemetry`:** `rate_limit_windows` (`UNLOGGED` or indexed bucket `(key_id, window_epoch)`), `api_activity` (`created_at TIMESTAMPTZ`, composite indexes), `admin_audit`.
- **`platform`:** `settings` (`key TEXT PK`, `value JSONB`, `updated_by BIGINT`, `updated_at TIMESTAMPTZ`) storing signup policy, default quotas, maintenance banner/mode, and global default rate limits.

*(Note: For offline unit tests when `DATABASE_URL` is unset in pytest, a repository/connection adapter or isolated test DB fixture ensures tests stay fast and reliable without requiring external internet inside the test sandbox.)*

---

## 4. Platform Routes & UI Architecture

### Unified FeelIQ V10 Theme Tokens
Shared CSS token layer across `index.html` (`/`), `mcp_docs.html` (`/mcp/docs`), `studio.html` (`/studio`), and `admin_dashboard.html` (`:8001`):
- `--feeliq-blue: #004aad`, `--feeliq-orange: #ffa51f`, `--feeliq-black: #060606`, `--feeliq-white: #ffffff`, `--surface-blue: #eaf2ff`, `--surface-warm: #fff7eb`, `--border-soft: #e2e8f2`, font `Poppins` + `JetBrains Mono`.

### Developer Studio (`/studio` + `/studio/api/*`)
- **Public Auth:** `POST /studio/api/signup`, `POST /studio/api/login`, `POST /studio/api/logout`, `GET /studio/api/me`.
- **Self-Service Keys & Monitoring (User-Scoped):**
  - `GET /studio/api/overview` (24h hourly calls, success rate, avg latency, top tools & keys — strictly filtered `WHERE user_id = current_user.id`).
  - `GET/POST /studio/api/keys`, `PATCH /studio/api/keys/{id}`, `POST /studio/api/keys/{id}/rotate`, `POST /studio/api/keys/{id}/revoke`.
  - `GET /studio/api/usage` (filterable per-key execution log + latency telemetry).
- **UI Views (Sarvam Studio-style):** Clean left FeelIQ white sidebar (`Overview`, `API Keys`, `Usage & Monitor`, `Playground & Quickstart`, `Account`) + top navbar linked directly from landing page (`Open Studio` / `MCP-API Docs`).

### Full-Platform Admin Panel (`:8001`)
Adds full website governance alongside existing Users, Keys, Auditlog, and Security views:
- **Platform Controls View:** Toggle public signup, require admin approval on new signups, set default user key quota & rate limit, toggle read-only/maintenance mode, edit announcements.
- **User Governance:** Pending signup approval queue, per-user key quota & rate-limit overrides, password/session reset, force logout.
- **Content Moderation:** `GET /admin/documents` & `DELETE /admin/documents/{id}` to review and moderate uploaded timetable PDFs & schedules across users.

---

## 5. Verification Strategy
- Apply PostgreSQL 17 DDL directly to Supabase `timetable_mcp` via `supabase_mcp` (`apply_migration` + `get_advisors` security/index check).
- Run connection smoke tests against live Supabase `DATABASE_URL` (`SELECT version()`, schema verification, key creation, rate limit upsert, clash query).
- Full pytest suite covering Studio signup/login, user-scoped key isolation (IDOR checks), quota enforcement, platform controls, admin moderation, and DOM binding integrity.
