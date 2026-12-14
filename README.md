# FeelIQ Timetable Analyzer — Studio & MCP Server Platform

**Timetable Analyzer** is a production-ready **Model Context Protocol (MCP)** server and self-service **Developer Studio** platform by **FeelIQ Technologies** for turning academic timetable PDFs and images into structured, queryable, conflict-checked schedules and Excel workbooks.

It detects timetable grids with OpenCV (including tight or pre-cropped screenshots), transcribes cells via a positioned digital-PDF fast path paired with concurrent Ollama vision OCR (`minicpm-v4.6:latest`), extracts full header metadata, subjects, faculty legends, and relationships (`full-page-v2`), indexes normalized schedule slots for instant free-faculty, free-room, workload, and clash queries, and runs across **Supabase PostgreSQL 17 + Supabase Storage** (with automatic local SQLite WAL + disk fallback when `DATABASE_URL` / Supabase keys are unset).

---

## Architecture & Endpoints

The platform pairs two **Next.js 15** frontends (`web` & `admin-web`, built on the shared `@feeliq/ui` package and custom Node proxy servers) with two **FastAPI** backend services sharing the same transactional database and storage backend:

### 1. Public Web & MCP API (`web` + `app.mcp_api_main:app`, port `8000` in Docker / `:3000` + `:8000` locally)

| Route | Auth | Purpose |
| --- | --- | --- |
| `GET /` | Public | FeelIQ Technologies landing page (`web` Next.js App Router, static assets at `/assets/*`). |
| `GET /studio`, `/studio/login` | Public / Session | **FeelIQ Developer Studio** (`web` Next.js App Router): self-service signup/sign-in, scoped API keys (`create`, `edit`, `rotate`, `revoke`, `delete`), 24h usage/latency charts, interactive Playground, and AI client configs. |
| `/studio/api/*` | Studio Session | Self-service REST endpoints (`/public-config`, `/signup`, `/login`, `/logout`, `/me`, `/account`, `/overview`, `/keys`, `/usage`, `/timetables`, `/playground/run`) proxied to `mcp-api` with CSRF protection and per-user IDOR/quota isolation. |
| `GET /mcp/docs` | Public | Interactive MCP API Reference with clickable AI client setup guides and Terminal `Try` playground (`web` Next.js App Router). |
| `GET /openapi.json` | Public | OpenAPI 3.1 schema generated dynamically from the live FastMCP tool registry (`mcp_openapi.py`), proxied to `mcp-api`. |
| `GET /health` | Public | Server readiness, Ollama reachability, and configured model check, proxied to `mcp-api`. |
| `POST /mcp` | Bearer Key | Canonical **MCP Streamable HTTP** JSON-RPC endpoint (`tools/list`, `tools/call`, `resources/read`, `prompts/get`), proxied to `mcp-api`. |
| `POST /mcp/tools/{tool_name}` | Bearer Key | REST wrapper executing any registered MCP tool with JSON arguments, proxied to `mcp-api`. |
| `GET /mcp/auth-check` | Bearer Key | Validates whether an `Authorization: Bearer <api-key>` token is active. |
| `GET /mcp/whoami` | Bearer Key | Returns non-secret metadata for the caller's key (scope, owner, rate limit, CIDRs, expiry). |
| `GET /api/pages/{page_id}/image` & `/crop` | Bearer Key | Streams rendered source page PNGs or timetable crop PNGs from Supabase Storage or local disk. |

> **Note:** `/docs` and `/redoc` are disabled; the interactive API Reference is served at **`/mcp/docs`**. Operational `System & Health` diagnostic endpoints remain active on the backend and `/openapi.json` while hidden from the `/mcp/docs` sidebar.

### 2. Full-Platform Admin Control Plane (`admin-web` + `app.admin_main:app`, port `8001` in Docker / `:3001` + `:8001` locally)

| Route | Auth | Purpose |
| --- | --- | --- |
| `GET /` | Admin UI | Native desktop-style Admin Console (`admin-web` Next.js App Router) built on FeelIQ V10 tokens (`#004aad` / `#ffa51f` / `Poppins`). |
| `GET /admin/health` | Public | Lightweight readiness probe proxied to `admin-api`, returning `{"status": "ok", "service": "admin"}`. |
| `GET /admin/metrics`, `/system-status` | Admin Token | 24h request volume/latency telemetry, top keys/tools, pending signup counts, DB backend (`postgres` / `sqlite`), and storage mode (`supabase` / `local`). |
| `/admin/users`, `/{id}/approve`, `/{id}/reject` | Admin Token | Create, edit, suspend/activate API users, process pending Studio signup approvals, and override per-user `max_keys` / `max_rate_limit_per_min` quotas. |
| `/admin/keys`, `/{id}/rotate`, `/{id}/revoke`, `DELETE /{id}` | Admin Token | Issue, update scope/rate/CIDR policy, rotate with optional grace window, revoke, test, or permanently delete API keys. |
| `/admin/usage`, `/admin/usage/export` | Admin Token | Paginated activity & admin audit log stream with CSV export (formula-injection hardened). |
| `GET/DELETE /admin/documents` | Admin Token | Moderate stored PDF/image datasets and cascade-delete DB records alongside Supabase Storage / disk files. |
| `GET/PUT /admin/platform/settings` | Admin Token | Live governance toggles: `allow_public_signup`, `require_signup_approval`, `default_user_max_keys`, `default_rate_limit_per_min`, `maintenance_mode` (HTTP `503`), and `platform_announcement`. |
| `/admin/admins`, `/sessions`, `/security/lockouts` | Admin Token | Multi-admin role directory (`superadmin` / `admin`), active session inspection, force logout (`logout-all`), and brute-force lockout clearing. |

---

## Technology Stack

- **Frontend & Proxy Layer:** Next.js 15 (App Router, `output: "standalone"`), React 19, TypeScript, Tailwind CSS v4, shared `@feeliq/ui` design system, and Node 22 HTTP reverse-proxy entrypoints (`web/server.mjs`, `admin-web/server.mjs`)
- **API & MCP Server:** Python 3.12+, FastAPI, Starlette, official `mcp` SDK (`FastMCP` Streamable HTTP)
- **Database:** **Supabase PostgreSQL 17** via `psycopg[binary,pool]` (`ConnectionPool` tuned with `prepare_threshold=None` and `sslmode=require` for Supavisor transaction pooling) with automatic local **SQLite WAL** fallback
- **Object Storage:** **Supabase Storage** (`timetable-files` private bucket over `httpx` REST API) with automatic local filesystem fallback under `TIMETABLE_STORAGE_DIR`
- **Vision & OCR:** Local Ollama (`minicpm-v4.6:latest`) with configurable thread concurrency (`OLLAMA_CONCURRENCY`), PyMuPDF (`pymupdf`) positioned digital PDF word mapping, optional Tesseract OCR fallback
- **Computer Vision:** OpenCV (`opencv-python-headless`) and NumPy for contour/Hough crop detection, perspective rectification, and merged-cell grid reconstruction
- **Schedule Intelligence:** Deterministic timetable & multi-batch lab parser (`schedule_parser.py`) + cross-timetable query/clash engine (`schedule_queries.py`)
- **Export & UI:** Single-table and consolidated 4-sheet `.xlsx` export via `openpyxl`; FeelIQ V10 Next.js web applications (`web` & `admin-web`)

---

## Requirements

- **Node.js:** 22.0 or newer (for local Next.js `web` & `admin-web` workspaces)
- **Python:** 3.10 or newer (tested on Python 3.12+ / 3.15 in `.venv`)
- **Ollama:** Installed and running locally with the vision model pulled:
  ```powershell
  ollama pull minicpm-v4.6:latest
  ```
  If Ollama is not running as a background service, run `ollama serve` in a separate terminal.
- **Supabase Project (Recommended for Production):** PostgreSQL 17 database (`DATABASE_URL` Supavisor pooler URI on port `6543`) + private Storage bucket `timetable-files` (`SUPABASE_URL` + `SUPABASE_SECRET_KEY`). Leave unset to run completely offline against local SQLite + disk storage.
- **Tesseract OCR (optional):** Available on `PATH` for OCR cues on scanned PDFs.
- **Docker Desktop (optional):** If running via Docker Compose.

---

## Run Locally (Windows PowerShell)

### 1. Configure Environment & Install Dependencies

```powershell
cd mcp-server
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Edit `mcp-server/.env`:
1. Set `ADMIN_BOOTSTRAP_EMAIL` and a unique `ADMIN_BOOTSTRAP_PASSWORD` (minimum 12 characters).
2. *(Optional — Production Supabase mode)* Set `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_SECRET_KEY`, and `SUPABASE_STORAGE_BUCKET=timetable-files`. Ensure `mcp-server/migrations/postgres/0001_feeliq_studio_platform.sql` has been applied to your Supabase database and the private `timetable-files` bucket exists.

### 2. Start the MCP API & Developer Studio (`:8000`)

```powershell
cd mcp-server
.\.venv\Scripts\Activate.ps1
uvicorn app.mcp_api_main:app --reload --port 8000
```

Available URLs:
- Landing page: `http://localhost:8000/`
- Developer Studio: `http://localhost:8000/studio`
- MCP API Reference & Terminal Playground: `http://localhost:8000/mcp/docs`
- OpenAPI 3.1 JSON: `http://localhost:8000/openapi.json`
- MCP Streamable HTTP endpoint: `http://localhost:8000/mcp`
- Health check: `http://localhost:8000/health`

### 3. Start the Admin Control Plane (`:8001`)

In a second terminal:

```powershell
cd mcp-server
.\.venv\Scripts\Activate.ps1
uvicorn app.admin_main:app --reload --host 127.0.0.1 --port 8001
```

Open `http://localhost:8001` to sign in, approve pending developer signups, configure platform policies, moderate documents, and manage API users/keys/audit logs.

### 4. Start the Next.js Web & Admin Frontends (`:3000` and `:3001`)

From the repository root in two additional terminals:

```powershell
npm ci
npm --workspace=web run dev
```

```powershell
npm --workspace=admin-web run dev
```

- `web/server.mjs` listens on `http://localhost:3000` (proxying `/mcp*`, `/studio/api/*`, `/openapi.json`, `/health`, and `/api/pages/*` to `MCP_API_INTERNAL_URL`, defaulting to `http://127.0.0.1:8000`) and serves `/`, `/studio`, `/studio/login`, and `/mcp/docs`.
- `admin-web/server.mjs` listens on `http://localhost:3001` (proxying `/admin` and `/admin/*` to `ADMIN_API_INTERNAL_URL`, defaulting to `http://127.0.0.1:8001`) and serves the Admin Console UI at `/`.

---

## Run with Docker Compose

From the project root in PowerShell (runs `ollama`, automatic model pull via `ollama-init`, internal `mcp-api` & `admin-api`, and public-facing `web` & `admin-web` containers completely inside Docker):

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
# Edit .env and set ADMIN_BOOTSTRAP_EMAIL, ADMIN_BOOTSTRAP_PASSWORD (>= 12 chars),
# and optional DATABASE_URL / SUPABASE_URL / SUPABASE_SECRET_KEY
docker compose up --build -d
```

Useful Compose commands:

```powershell
docker compose logs -f ollama-init   # monitor first-boot minicpm-v4.6:latest download
docker compose logs -f web admin-web
docker compose logs -f mcp-api admin-api
docker compose down
```

- On first startup, `ollama-init` automatically pulls `OLLAMA_MODEL` (`minicpm-v4.6:latest`) into the persistent `ollama-data` volume so it persists across restarts and rebuilds (no host Ollama install required).
- `mcp-api` (`:8000`) and `admin-api` (`:8001`) are exposed only on the internal Compose network (`expose`, with `TRUST_PROXY_HEADERS=true`).
- `web` binds `${MCP_API_BIND_ADDRESS:-127.0.0.1}:${MCP_API_PORT:-8000}:3000` (`http://localhost:8000`) and `admin-web` binds `127.0.0.1:${ADMIN_PORT:-8001}:3001` (`http://localhost:8001`). Set `MCP_API_BIND_ADDRESS=0.0.0.0` in `.env` to expose `web` on your local network (place behind an HTTPS reverse proxy on untrusted networks, set `TRUST_UPSTREAM_PROXY=true` only when behind that trusted proxy, and keep `admin-web` local).
- Local fallback files and SQLite data persist inside the `timetable-data` Docker volume, and Ollama weights persist inside `ollama-data`.

---

## Connect AI Agents & Developer Studio

1. **Self-Service via Studio:** Visit **`http://localhost:8000/studio`**, create a developer account (or sign in once approved if `require_signup_approval` is enabled), and mint your own scoped `timetable_live_...` API key in **API Keys**.
2. **Or via Admin Console:** Open **`http://localhost:8001`**, create/approve an API user, choose a scope (`read`, `extract`, or `approve`), and generate a key.
3. Open **`http://localhost:8000/studio`** (*Playground & Clients*) or **`http://localhost:8000/mcp/docs`** and select any AI client for a copyable setup snippet pre-filled with the endpoint URL:

- **Claude Code (`CLI / ~/.claude.json`):**
  ```powershell
  claude mcp add --transport http timetable-analyzer "http://localhost:8000/mcp" --header "Authorization: Bearer YOUR_API_KEY"
  ```
- **Claude Desktop (`claude_desktop_config.json`):**
  ```json
  {
    "mcpServers": {
      "timetable-analyzer": {
        "command": "npx",
        "args": ["-y", "mcp-remote", "http://localhost:8000/mcp", "--header", "Authorization:Bearer YOUR_API_KEY"]
      }
    }
  }
  ```
- **Gemini CLI (`~/.gemini/settings.json`):**
  ```json
  {
    "mcpServers": {
      "timetable-analyzer": {
        "httpUrl": "http://localhost:8000/mcp",
        "headers": { "Authorization": "Bearer YOUR_API_KEY" }
      }
    }
  }
  ```
- **OpenCode (`opencode.json`):**
  ```json
  {
    "$schema": "https://opencode.ai/config.json",
    "mcp": {
      "servers": {
        "timetable-analyzer": {
          "type": "remote",
          "url": "http://localhost:8000/mcp",
          "enabled": true,
          "headers": { "Authorization": "Bearer YOUR_API_KEY" }
        }
      }
    }
  }
  ```
- **Cursor (`~/.cursor/mcp.json`):**
  ```json
  {
    "mcpServers": {
      "timetable-analyzer": {
        "url": "http://localhost:8000/mcp",
        "headers": { "Authorization": "Bearer YOUR_API_KEY" }
      }
    }
  }
  ```
- **VS Code (`.vscode/mcp.json`):**
  ```json
  {
    "servers": {
      "timetable-analyzer": {
        "type": "http",
        "url": "http://localhost:8000/mcp",
        "headers": { "Authorization": "Bearer YOUR_API_KEY" }
      }
    }
  }
  ```
- **Codex CLI (`~/.codex/config.toml`):**
  ```toml
  [mcp_servers.timetable-analyzer]
  url = "http://localhost:8000/mcp"
  http_headers = { "Authorization" = "Bearer YOUR_API_KEY" }
  ```
- **Windsurf (`~/.codeium/windsurf/mcp_config.json`):** uses `"serverUrl"` and `"headers"`.

### Calling Tools via REST Wrappers

Every MCP tool is also exposed at `POST /mcp/tools/<tool-name>` and testable interactively on `/mcp/docs`:

```powershell
curl.exe -X POST http://localhost:8000/mcp/tools/find_free_faculty `
  -H "Authorization: Bearer YOUR_API_KEY" `
  -H "Content-Type: application/json" `
  -d "{\"day\": \"Monday\", \"start_time\": \"09:00\"}"
```

Verify an API key or inspect its assigned scope and metadata:

```powershell
curl.exe http://localhost:8000/mcp/auth-check -H "Authorization: Bearer YOUR_API_KEY"
curl.exe http://localhost:8000/mcp/whoami -H "Authorization: Bearer YOUR_API_KEY"
```

---

## Available MCP Tools (26 Tools)

### Ingestion & Documents
| Tool | Scope | Purpose |
| --- | --- | --- |
| `upload_pdf` | `extract` | Upload a base64 PDF, render pages, detect crops, auto-fill header metadata, and detect SHA-256 duplicates. |
| `upload_image` | `extract` | Upload a base64 PNG/JPEG/WebP timetable image, detect crop/grid, and store it. |
| `list_documents` | `read` | List stored PDF and image documents. |
| `delete_document` | `approve` | Delete a document along with its pages, timetables, versions, slots, and stored objects/files. |

### Extraction & Verification
| Tool | Scope | Purpose |
| --- | --- | --- |
| `preview_image` | `read` | Preview detected crop and grid structure on a base64 image or PDF without saving. |
| `extract_image_or_pdf` | `extract` | Run one-shot timetable extraction on a base64 image or PDF without saving. |
| `list_timetables` | `read` | List saved timetable pages along with crop review and verification status. |
| `get_timetable` | `read` | Retrieve a saved timetable, source-page details, version history, and latest legend extraction. |
| `get_page_image` | `read` | Return a saved `source` page or `crop` image as base64 PNG. |
| `set_manual_crop` | `extract` | Save manual crop coordinates (`x`, `y`, `width`, `height`) and optional metadata. |
| `extract_timetable` | `extract` | Run grid reconstruction, digital-PDF fast path, and concurrent Ollama OCR on a saved crop and sync schedule slots. |
| `analyze_faculty_table` | `extract` | Extract header metadata, subjects, faculty legends, and subject-faculty-batch-room relationships (`full-page-v2`). |
| `save_timetable_corrections` | `extract` | Save an edited timetable as a new `corrected` version (preserving `ai_original`) and re-sync slots. |
| `approve_timetable` | `approve` | Approve a reviewed timetable version (optionally supplying edited table/metadata) and re-sync slots. |
| `verify_faculty_extraction` | `approve` | Mark the latest legend extraction as `verified` or `needs_review` and re-link schedule slots. |
| `delete_timetable` | `approve` | Delete a saved timetable, its versions, legend extractions, and normalized slots. |

### Schedule Intelligence & Clash Audit
| Tool | Scope | Purpose |
| --- | --- | --- |
| `reindex_schedules` | `extract` | Rebuild normalized `schedule_slots` across all stored timetable versions. |
| `query_timetable_slots` | `read` | Filter schedule slots by day, time window, semester, section, stream, subject, room, or faculty. |
| `find_free_faculty` | `read` | Find faculty members without a scheduled class during a given day and time window (for proxy duty). |
| `find_free_rooms` | `read` | Find unoccupied classrooms and labs during a given day and time window. |
| `get_faculty_schedule` | `read` | Return a faculty member's weekly or single-day schedule and total scheduled hours. |
| `get_weekly_workload_audit` | `read` | Aggregate weekly sessions and teaching hours per faculty member across stored timetables. |
| `detect_schedule_clashes` | `read` | Detect faculty double-bookings, room/lab collisions, and unmapped subject slots. |

### Workbook Exports & Diagnostics
| Tool | Scope | Purpose |
| --- | --- | --- |
| `export_timetable` | `read` | Export a single validated timetable JSON payload to an Excel (`.xlsx`) workbook (base64). |
| `export_campus_schedule_report` | `read` | Export a consolidated 4-sheet `.xlsx` report (`Timetables Overview`, `Master Schedule`, `Faculty Workload`, `Clash Audit`). |
| `check_backend_status` | `read` | Backend/admin diagnostic checking Ollama reachability and installed vision models. |

### MCP Resources, Prompts & Security Controls
- **Resources (4):** `timetable://list`, `timetable://{timetable_id}`, `schedule://clashes`, `schedule://workload`
- **Prompts (2):** `audit_campus_schedules`, `find_proxy_teacher`
- **Studio Multi-Tenant Isolation & Quotas:** Studio users can only inspect, update, rotate, revoke, or delete API keys they own (`user_id = current_user.id`) and are bounded by per-user `max_keys` and `max_rate_limit_per_min` caps (or global `platform.settings` defaults).
- **API Key Scopes, CIDRs & Rotation:** Keys enforce hierarchical scopes (`read` < `extract` < `approve`), optional comma-separated IP/CIDR allowlists (`allowed_cidrs`, returning HTTP `403` when denied), and zero-downtime key rotation (`grace_minutes` / `grace_hours`) with immediate cache invalidation on update, revoke, or deletion.
- **Cryptographic Hashing & Session Security:** Both Studio developer passwords and Admin passwords use `600,000`-round PBKDF2-SHA256 (with transparent login rehashing), Studio cookie mutations enforce double-submit `X-CSRF-Token` validation, API keys support optional HMAC-SHA256 peppering (`MCP_KEY_PEPPER`, backward-compatible with unpeppered keys), and verified lookups are cached in memory (`AUTH_CACHE_TTL_SECONDS`).
- **Distributed Rate Limiting, Lockout & Maintenance:** Per-key fixed-minute counters (`rate_limit_windows`) persist in PostgreSQL / SQLite WAL across workers and return `X-RateLimit-Limit`, `X-RateLimit-Remaining`, and `X-RateLimit-Reset` headers (`429` + `Retry-After`). Failed Studio/Admin logins trigger brute-force lockouts (`ADMIN_LOGIN_MAX_ATTEMPTS`, `ADMIN_LOGIN_LOCKOUT_MINUTES`), and enabling `maintenance_mode` in `platform.settings` blocks protected `/mcp` & `/mcp/tools/*` traffic with HTTP `503`.

### Typical Workflow

1. Ingest a PDF or image via `upload_pdf` or `upload_image` -> receive `document_id`, `page_id`, `timetable_id`, auto-parsed `metadata`, and `crop_status`.
2. If `crop_status` is `review_required`, inspect the page with `get_page_image` and adjust via `set_manual_crop`.
3. Run `extract_timetable(timetable_id)` for the grid matrix and `analyze_faculty_table(timetable_id)` for full-page subjects, faculty, and relationships.
4. Review or finalize with `save_timetable_corrections`, `approve_timetable`, and `verify_faculty_extraction` (each automatically updates normalized `schedule_slots`).
5. Query live campus schedules with `find_free_faculty`, `find_free_rooms`, `detect_schedule_clashes`, `get_weekly_workload_audit`, or export everything with `export_campus_schedule_report`.

---

## Configuration

Settings for local runs are loaded from `mcp-server/.env` (see `mcp-server/.env.example`), and Docker Compose overrides from the root `.env` (see `.env.example`):

| Variable | Default | Purpose |
| --- | --- | --- |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Base URL of the local Ollama server. |
| `OLLAMA_MODEL` | `minicpm-v4.6:latest` | Ollama vision model used for timetable and legend extraction. |
| `OLLAMA_TIMEOUT_SECONDS` | `180` | Request timeout (seconds) for Ollama inference calls. |
| `OLLAMA_CONCURRENCY` | `4` | Concurrent worker threads used during cell vision transcription. |
| `MCP_RATE_LIMIT_PER_MIN` | `120` | Fallback per-minute request limit per API key across workers (`0` disables). |
| `MCP_KEY_PEPPER` | unset | Optional server-side HMAC-SHA256 pepper for newly created API keys (legacy keys still verify). |
| `AUTH_CACHE_TTL_SECONDS` | `15` | In-memory TTL cache (seconds) for verified API keys (`0` disables caching). |
| `TRUST_PROXY_HEADERS` | `false` | Trust `X-Forwarded-For` client IP headers in FastAPI for CIDR checks and login lockouts (automatically `true` inside Compose for `mcp-api`/`admin-api`). |
| `TRUST_UPSTREAM_PROXY` | `false` | Trust `X-Forwarded-For` / `X-Real-IP` / `Forwarded` headers arriving at the `web` / `admin-web` Node proxies (enable only behind an upstream reverse proxy). |
| `MCP_API_INTERNAL_URL` | `http://127.0.0.1:8000` | Upstream `mcp-api` origin used by `web/server.mjs` (`http://mcp-api:8000` in Compose). |
| `ADMIN_API_INTERNAL_URL` | `http://127.0.0.1:8001` | Upstream `admin-api` origin used by `admin-web/server.mjs` (`http://admin-api:8001` in Compose). |
| `ADMIN_LOGIN_MAX_ATTEMPTS` | `5` | Failed login attempts before temporary HTTP `429` lockout. |
| `ADMIN_LOGIN_LOCKOUT_MINUTES` | `15` | Lockout duration and failure counting window (minutes) for `/admin/login` and `/studio/api/login`. |
| `USER_SESSION_TTL_HOURS` | `168` | Studio developer sliding session lifetime in hours (default 7 days). |
| `CORS_ALLOWED_ORIGINS` | unset | Comma-separated extra CORS origins (`localhost`/`127.0.0.1` allowed automatically). |
| `PDF_RENDER_DPI` | `200` | DPI used when rendering PDF pages to PNG. |
| `MAX_PDF_PAGES` | `100` | Maximum allowed pages per uploaded PDF. |
| `TIMETABLE_STORAGE_DIR` | `mcp-server/data` | Root directory for local fallback files/SQLite when Supabase is not configured. |
| `DATABASE_URL` | unset | PostgreSQL 17 / Supabase Supavisor transaction pooler URI (`port 6543`, `sslmode=require`). Enables `psycopg_pool.ConnectionPool` with `prepare_threshold=None`. |
| `DB_POOL_MIN` / `DB_POOL_MAX` | `1` / `10` | Minimum and maximum connection pool size when `DATABASE_URL` is set. |
| `SUPABASE_URL` | unset | Supabase Project API URL (e.g. `https://qhmyqoapwnhvxlhvujdw.supabase.co`). |
| `SUPABASE_SECRET_KEY` | unset | Supabase server secret (`sb_secret_...` or legacy `SUPABASE_SERVICE_ROLE_KEY`) used to store/stream objects in private bucket `timetable-files`. |
| `SUPABASE_STORAGE_BUCKET` | `timetable-files` | Target private Supabase Storage bucket name. |
| `ADMIN_BOOTSTRAP_EMAIL` | unset | Initial administrator email for the Admin Console (`:8001`). |
| `ADMIN_BOOTSTRAP_PASSWORD` | unset | Initial administrator password (minimum 12 characters). |

Upload limits enforced by the server: **20 MB** max upload size and **40 megapixels** max decoded image size.

---

## Persistence, Supabase PostgreSQL & Migrations

### Production Supabase PostgreSQL 17 (`mcp-server/migrations/postgres/0001_feeliq_studio_platform.sql`)
When `DATABASE_URL` is set, the backend connects over `psycopg_pool` to five isolated schemas (with Row Level Security enforced for server DB roles and extensions `pgcrypto`, `citext`, `pg_trgm`, `btree_gist`):
- **`core`:** `documents`, `pages`, `timetables`, `timetable_versions`, `page_extractions`, `verification_log`
- **`schedule`:** `subjects`, `faculty`, `schedule_slots` (with generated `INT4RANGE` `time_window` and `GiST` index)
- **`access`:** `admin_users`, `admin_sessions`, `admin_login_attempts`, `api_users`, `user_sessions`, `api_keys`
- **`telemetry`:** `api_activity`, `admin_audit`, `rate_limit_windows`
- **`platform`:** `settings`

### Offline SQLite Fallback Migrations (`mcp-server/migrations/`)
When `DATABASE_URL` is unset, `initialize_database()` configures SQLite WAL mode under `TIMETABLE_STORAGE_DIR` and applies numbered migrations `0001`–`0007`:
1. `0001_document_timetable_store.sql` — `documents`, `pages`, `timetables`, `timetable_versions`, `page_extractions`, `verification_log`
2. `0002_admin_and_api_access.sql` — `admin_users`, `admin_sessions`, `api_users`, `api_keys`, `api_activity`, `admin_audit`
3. `0003_schedule_slots.sql` — `schedule_slots` (normalized schedule index with `ON DELETE CASCADE`)
4. `0004_key_scopes_and_limits.sql` — `api_keys.scope` (`read`/`extract`/`approve`) and `api_keys.rate_limit_per_min`
5. `0005_production_auth.sql` — `api_keys.allowed_cidrs`, `api_keys.rotated_from_id`, `admin_sessions` client tracking, `admin_login_attempts`, `rate_limit_windows`
6. `0006_admin_scalability.sql` — `admin_users.role` (`superadmin`/`admin`/`viewer`)
7. `0007_studio_and_platform_controls.sql` — `user_sessions`, `platform_settings`, `api_users` approval/quotas, `owner_user_id` ownership, `subjects`, `faculty`, `admin_audit` extended columns

---

## Development Checks

From the repository root (Node.js workspaces):

```powershell
npm test
npm run typecheck
npm run build
```

From `mcp-server/` (Python backend):

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest
```

---

## Troubleshooting & Known Limitations

- **Ollama unavailable / model missing:** Ensure Ollama is running (`ollama serve`), `OLLAMA_BASE_URL` is reachable, and `ollama list` includes `minicpm-v4.6:latest` (check `http://localhost:8000/health`).
- **401 Unauthorized / 429 Rate Limit / 503 Maintenance on `/mcp` or `/mcp/tools/*`:** Verify the `Authorization: Bearer <api-key>` header and key scope using `GET /mcp/auth-check`, check `/studio` for key status/quotas, or inspect **Platform Controls** (`maintenance_mode`) in the Admin Console (`http://localhost:8001`).
- **Crop detection on borderless vs pre-cropped images:** OpenCV detection works best on ruled tables and supports full-image fallback on tight pre-cropped tables (`_full_image_crop_if_valid_grid`); use `set_manual_crop` if a layout is skewed or borderless, keeping separate faculty legends outside the crop.
- **Scanned PDFs:** Install Tesseract OCR and ensure `tesseract` is on `PATH` for OCR cues; digital PDFs automatically use positioned PyMuPDF words to skip Ollama on matched grid cells.
- **Excel export:** Preserves cell text, dimensions, merge geometry (`rowspan`/`colspan`), and consolidated campus audit sheets, not the visual colors/fonts of the original PDF.
