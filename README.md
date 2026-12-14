## FeelIQ Timetable Analyzer — Studio & MCP Server Platform

**Timetable Analyzer** is a production-ready **Model Context Protocol (MCP)** server and self-service **Developer Studio** from **FeelIQ Technologies**. It converts academic timetable PDFs and images into structured, queryable schedules, supports conflict checking, and exports results to Excel workbooks.

The platform detects timetable grids with OpenCV, including tightly cropped screenshots. It transcribes cells using a fast path for digital PDFs alongside concurrent Ollama vision OCR (`minicpm-v4.6:latest`). It also extracts header metadata, subjects, faculty legends, and their relationships (`full-page-v2`).

Normalized schedule slots support quick queries for available faculty and rooms, workload, and clashes. The platform runs on **Supabase PostgreSQL 17 and Supabase Storage**, with automatic fallback to local SQLite WAL and disk storage when `DATABASE_URL` or the Supabase keys are not configured.

---

## Architecture & Endpoints

The platform exposes two FastAPI services that share the same transactional database and storage backend.

### 1. MCP API & Developer Studio (`app.mcp_api_main:app`, port `8000`)

| Route | Auth | Purpose |
| --- | --- | --- |
| `GET /` | Public | FeelIQ Technologies landing page (`app/index.html`), with static assets at `/assets/*` and a favicon at `/favicon.ico`. |
| `GET /studio`, `/studio/login` | Public / Session | **FeelIQ Developer Studio** (`app/studio.html`): self-service signup and sign-in, scoped API key management (`create`, `edit`, `rotate`, `revoke`, `delete`), 24-hour usage and latency charts, an interactive Playground, and AI client configurations. |
| `/studio/api/*` | Studio Session | Self-service REST endpoints for public config, signup, login, logout, account details, overview, keys, usage, timetables, and Playground runs. Includes CSRF protection and per-user IDOR and quota isolation. |
| `GET /mcp/docs` | Public | Interactive MCP API Reference with clickable AI client setup guides and a macOS Terminal `Try` playground (`app/mcp_docs.html`). |
| `GET /openapi.json` | Public | OpenAPI 3.1 schema generated dynamically from the live FastMCP tool registry (`mcp_openapi.py`). |
| `GET /health` | Public | Server readiness, Ollama reachability, and configured model check. |
| `POST /mcp` | Bearer Key | Canonical **MCP Streamable HTTP** JSON-RPC endpoint (`tools/list`, `tools/call`, `resources/read`, `prompts/get`). |
| `POST /mcp/tools/{tool_name}` | Bearer Key | REST wrapper for executing any registered MCP tool with JSON arguments. |
| `GET /mcp/auth-check` | Bearer Key | Checks whether an `Authorization: Bearer <api-key>` token is active. |
| `GET /mcp/whoami` | Bearer Key | Returns non-secret metadata for the caller's key, including scope, owner, rate limit, CIDRs, and expiry. |
| `GET /api/pages/{page_id}/image` & `/crop` | Bearer Key | Streams rendered source-page or timetable-crop PNGs from Supabase Storage or local disk. |

> **Note:** `/docs` and `/redoc` are disabled. The interactive API Reference is available at **`/mcp/docs`**. Operational `System & Health` diagnostic endpoints remain active on the backend and at `/openapi.json`, but are hidden from the `/mcp/docs` sidebar.

### 2. Full-Platform Admin Control Plane (`app.admin_main:app`, port `8001`)

| Route | Auth | Purpose |
| --- | --- | --- |
| `GET /` | Admin UI | Native desktop-style Admin Console (`app/admin_dashboard.html`) built with FeelIQ V10 design tokens (`#004aad`, `#ffa51f`, and Poppins). |
| `GET /admin/health` | Public | Lightweight readiness probe returning `{"status": "ok", "service": "admin"}`. |
| `GET /admin/metrics`, `/system-status` | Admin Token | 24-hour request volume and latency telemetry, top keys and tools, pending signup counts, database backend (`postgres` / `sqlite`), and storage mode (`supabase` / `local`). |
| `/admin/users`, `/{id}/approve`, `/{id}/reject` | Admin Token | Create, edit, suspend, or activate API users; process pending Studio signup approvals; and override per-user `max_keys` and `max_rate_limit_per_min` quotas. |
| `/admin/keys`, `/{id}/rotate`, `/{id}/revoke`, `DELETE /{id}` | Admin Token | Issue and update keys, manage scope/rate/CIDR policies, rotate keys with an optional grace window, revoke or test keys, and permanently delete them. |
| `/admin/usage`, `/admin/usage/export` | Admin Token | Paginated activity and admin audit logs, with formula-injection-hardened CSV export. |
| `GET/DELETE /admin/documents` | Admin Token | Moderate stored PDF and image datasets, and cascade-delete database records alongside Supabase Storage or disk files. |
| `GET/PUT /admin/platform/settings` | Admin Token | Live governance settings: `allow_public_signup`, `require_signup_approval`, `default_user_max_keys`, `default_rate_limit_per_min`, `maintenance_mode` (HTTP `503`), and `platform_announcement`. |
| `/admin/admins`, `/sessions`, `/security/lockouts` | Admin Token | Multi-admin role directory (`superadmin` / `admin`), active session inspection, force logout (`logout-all`), and brute-force lockout clearing. |

---

## Technology Stack

- **API & MCP Server:** Python 3.12+, FastAPI, Starlette, and the official `mcp` SDK (`FastMCP` Streamable HTTP)
- **Web Frontend:** Zero-build responsive HTML/CSS/JS interfaces, including the landing page and admin control panel with accessible keyboard-navigable dropdowns
- **Database:** **Supabase PostgreSQL 17** via `psycopg[binary,pool]`, using a `ConnectionPool` configured with `prepare_threshold=None` and `sslmode=require` for Supavisor transaction pooling. Automatically falls back to local **SQLite WAL**.
- **Object Storage:** **Supabase Storage** (`timetable-files` private bucket via the `httpx` REST API), with automatic local filesystem fallback under `TIMETABLE_STORAGE_DIR`
- **Vision & OCR:** Local Ollama (`minicpm-v4.6:latest`) with configurable thread concurrency (`OLLAMA_CONCURRENCY`), PyMuPDF (`pymupdf`) for positioned digital PDF word mapping, and optional Tesseract OCR fallback
- **Computer Vision:** OpenCV (`opencv-python-headless`) and NumPy for contour/Hough crop detection, perspective rectification, and merged-cell grid reconstruction
- **Schedule Intelligence:** Deterministic timetable and multi-batch lab parser (`schedule_parser.py`), plus a cross-timetable query and clash engine (`schedule_queries.py`)
- **Export & UI:** Single-table and consolidated four-sheet `.xlsx` export via `openpyxl`; FeelIQ V10 web interfaces (`index.html`, `studio.html`, `mcp_docs.html`, `admin_dashboard.html`)

---

## Requirements

- **Python:** 3.10 or newer (tested on Python 3.12+ / 3.15 in `.venv`)
- **Ollama:** Installed and running locally with the vision model pulled:
  ```powershell
  ollama pull minicpm-v4.6:latest
  ```
  If Ollama is not running as a background service, start it in a separate terminal:
  ```powershell
  ollama serve
  ```
- **Supabase Project (recommended for production):** PostgreSQL 17 database (`DATABASE_URL` Supavisor pooler URI on port `6543`) and a private Storage bucket named `timetable-files` (`SUPABASE_URL` and `SUPABASE_SECRET_KEY`). Leave these variables unset to use local SQLite and disk storage.
- **Tesseract OCR (optional):** Available on `PATH` for OCR cues on scanned PDFs.
- **Docker Desktop (optional):** Required to run the platform with Docker Compose.

---

## Run Locally (Windows PowerShell)

### 1. Configure the Environment and Install Dependencies

```powershell
cd mcp-server
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Edit `mcp-server/.env`:

1. Set `ADMIN_BOOTSTRAP_EMAIL` and a unique `ADMIN_BOOTSTRAP_PASSWORD` of at least 12 characters.
2. *(Optional — production Supabase mode)* Set `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_SECRET_KEY`, and `SUPABASE_STORAGE_BUCKET=timetable-files`. Make sure `mcp-server/migrations/postgres/0001_feeliq_studio_platform.sql` has been applied to your Supabase database and that the private `timetable-files` bucket exists.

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

Or run either service directly from the repository root without activating the virtual environment:

```powershell
.\mcp-server\.venv\Scripts\python.exe -m uvicorn app.mcp_api_main:app --app-dir mcp-server --host 127.0.0.1 --port 8000
.\mcp-server\.venv\Scripts\python.exe -m uvicorn app.admin_main:app --app-dir mcp-server --host 127.0.0.1 --port 8001
```

Open `http://127.0.0.1:8001` (or `http://localhost:8001`) to sign in, create API users, and issue or revoke MCP API keys.

---

## Web Interfaces

- **Public Landing Page (`http://127.0.0.1:8000/`, `mcp-server/app/index.html`):** Responsive overview of the Timetable Analyzer MCP server across desktop, tablet, and mobile viewports, with direct navigation to Swagger documentation at `/mcp/docs`.
- **Admin Dashboard (`http://127.0.0.1:8001/`, `mcp-server/app/admin_dashboard.html`):** Responsive control plane with overview telemetry, API user and scoped-key management, audit logs, security and admin controls, document moderation, and platform settings. Includes keyboard-accessible dropdowns and mobile-friendly layouts.

---

## Run with Docker Compose

From the project root in PowerShell (runs `ollama`, automatic model pull via `ollama-init`, `mcp-api`, and `admin-api` entirely inside Docker):

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
# Edit .env and set ADMIN_BOOTSTRAP_EMAIL and ADMIN_BOOTSTRAP_PASSWORD (at least 12 characters),
# plus optional DATABASE_URL, SUPABASE_URL, and SUPABASE_SECRET_KEY values.
docker compose up --build -d
```

Useful Compose commands:

```powershell
docker compose logs -f ollama-init   # Monitor the first-boot minicpm-v4.6:latest download
docker compose logs -f mcp-api
docker compose logs -f admin-api
docker compose down
```

- On first startup, `ollama-init` automatically pulls `OLLAMA_MODEL` (`minicpm-v4.6:latest`) into the persistent `ollama-data` volume, so it is available after restarts and rebuilds. No host Ollama installation is required.
- By default, Compose binds `ollama` (`11434`), `mcp-api` (`8000`), and `admin-api` (`8001`) to `127.0.0.1`. Set `MCP_API_BIND_ADDRESS=0.0.0.0` in `.env` to expose `mcp-api` on your local network. For untrusted networks, put it behind an HTTPS reverse proxy and keep `admin-api` local.
- Local fallback files and SQLite data persist in the `timetable-data` Docker volume; Ollama model weights persist in `ollama-data`.

---

## Connect AI Agents & Developer Studio

1. **Self-service via Studio:** Visit **`http://localhost:8000/studio`**, create a developer account (or sign in after approval if `require_signup_approval` is enabled), and create a scoped `timetable_live_...` API key in **API Keys**.
2. **Or use the Admin Console:** Open **`http://localhost:8001`**, create or approve an API user, select a scope (`read`, `extract`, or `approve`), and generate a key.
3. Open **`http://localhost:8000/studio`** (*Playground & Clients*) or **`http://localhost:8000/mcp/docs`**. Select an AI client to get a copyable setup snippet pre-filled with the endpoint URL.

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
- **Windsurf (`~/.codeium/windsurf/mcp_config.json`):** Uses `serverUrl` and `headers`.

### Calling Tools via REST Wrappers

Every MCP tool is also available at `POST /mcp/tools/<tool-name>` and can be tested interactively at `/mcp/docs`:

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
| `upload_image` | `extract` | Upload a base64 PNG/JPEG/WebP timetable image, detect its crop and grid, and store it. |
| `list_documents` | `read` | List stored PDF and image documents. |
| `delete_document` | `approve` | Delete a document, including its pages, timetables, versions, slots, and stored objects or files. |

### Extraction & Verification

| Tool | Scope | Purpose |
| --- | --- | --- |
| `preview_image` | `read` | Preview the detected crop and grid structure on a base64 image or PDF without saving it. |
| `extract_image_or_pdf` | `extract` | Extract a timetable in one step from a base64 image or PDF without saving it. |
| `list_timetables` | `read` | List saved timetable pages, including crop review and verification status. |
| `get_timetable` | `read` | Retrieve a saved timetable, source-page details, version history, and the latest legend extraction. |
| `get_page_image` | `read` | Return a saved `source` page or `crop` image as base64 PNG. |
| `set_manual_crop` | `extract` | Save manual crop coordinates (`x`, `y`, `width`, `height`) and optional metadata. |
| `extract_timetable` | `extract` | Reconstruct the grid, use the digital-PDF fast path, run concurrent Ollama OCR on a saved crop, and sync schedule slots. |
| `analyze_faculty_table` | `extract` | Extract header metadata, subjects, faculty legends, and subject-faculty-batch-room relationships (`full-page-v2`). |
| `save_timetable_corrections` | `extract` | Save an edited timetable as a new `corrected` version, preserve `ai_original`, and re-sync slots. |
| `approve_timetable` | `approve` | Approve a reviewed timetable version (optionally supplying an edited table or metadata) and re-sync slots. |
| `verify_faculty_extraction` | `approve` | Mark the latest legend extraction as `verified` or `needs_review`, and re-link schedule slots. |
| `delete_timetable` | `approve` | Delete a saved timetable, its versions, legend extractions, and normalized slots. |

### Schedule Intelligence & Clash Audit

| Tool | Scope | Purpose |
| --- | --- | --- |
| `reindex_schedules` | `extract` | Rebuild normalized `schedule_slots` across all stored timetable versions. |
| `query_timetable_slots` | `read` | Filter schedule slots by day, time window, semester, section, stream, subject, room, or faculty. |
| `find_free_faculty` | `read` | Find faculty members without a scheduled class during a given day and time window, such as for proxy duty. |
| `find_free_rooms` | `read` | Find unoccupied classrooms and labs during a given day and time window. |
| `get_faculty_schedule` | `read` | Return a faculty member's weekly or single-day schedule and total scheduled hours. |
| `get_weekly_workload_audit` | `read` | Aggregate weekly sessions and teaching hours per faculty member across stored timetables. |
| `detect_schedule_clashes` | `read` | Detect faculty double-bookings, room or lab collisions, and unmapped subject slots. |

### Workbook Exports & Diagnostics

| Tool | Scope | Purpose |
| --- | --- | --- |
| `export_timetable` | `read` | Export a single validated timetable JSON payload to an Excel (`.xlsx`) workbook (base64). |
| `export_campus_schedule_report` | `read` | Export a consolidated four-sheet `.xlsx` report (`Timetables Overview`, `Master Schedule`, `Faculty Workload`, `Clash Audit`). |
| `check_backend_status` | `read` | Check Ollama reachability and installed vision models for backend/admin diagnostics. |

### MCP Resources, Prompts & Security Controls

- **Resources (4):** `timetable://list`, `timetable://{timetable_id}`, `schedule://clashes`, `schedule://workload`
- **Prompts (2):** `audit_campus_schedules`, `find_proxy_teacher`
- **Studio multi-tenant isolation & quotas:** Studio users can only inspect, update, rotate, revoke, or delete API keys they own (`user_id = current_user.id`). Per-user `max_keys` and `max_rate_limit_per_min` caps apply, with global `platform.settings` defaults.
- **API key scopes, CIDRs & rotation:** Keys enforce hierarchical scopes (`read` < `extract` < `approve`) and optional comma-separated IP/CIDR allowlists (`allowed_cidrs`). Requests from disallowed addresses return HTTP `403`. Keys can be rotated with a grace period (`grace_minutes` / `grace_hours`); updates, revocations, and deletions invalidate the cache immediately.
- **Password hashing & session security:** Studio and Admin passwords use 600,000-round PBKDF2-SHA256, with transparent rehashing at login. Studio cookie mutations use double-submit `X-CSRF-Token` validation. API keys support optional HMAC-SHA256 peppering (`MCP_KEY_PEPPER`) and remain backward-compatible with unpeppered keys. Verified key lookups are cached in memory (`AUTH_CACHE_TTL_SECONDS`).
- **Rate limiting, lockouts & maintenance:** Per-key, per-minute counters (`rate_limit_windows`) persist in PostgreSQL or SQLite WAL across workers. Responses include `X-RateLimit-Limit`, `X-RateLimit-Remaining`, and `X-RateLimit-Reset` headers; rate-limited requests return `429` and `Retry-After`. Failed Studio and Admin logins trigger brute-force lockouts (`ADMIN_LOGIN_MAX_ATTEMPTS`, `ADMIN_LOGIN_LOCKOUT_MINUTES`). When `maintenance_mode` is enabled in `platform.settings`, protected `/mcp` and `/mcp/tools/*` traffic returns HTTP `503`.

### Typical Workflow

1. Ingest a PDF or image with `upload_pdf` or `upload_image`. The response includes `document_id`, `page_id`, `timetable_id`, auto-parsed `metadata`, and `crop_status`.
2. If `crop_status` is `review_required`, inspect the page with `get_page_image` and adjust the crop with `set_manual_crop`.
3. Run `extract_timetable(timetable_id)` for the grid matrix and `analyze_faculty_table(timetable_id)` for subjects, faculty, and relationships across the full page.
4. Review or finalize the results with `save_timetable_corrections`, `approve_timetable`, and `verify_faculty_extraction`. Each action updates normalized `schedule_slots`.
5. Query campus schedules with `find_free_faculty`, `find_free_rooms`, `detect_schedule_clashes`, or `get_weekly_workload_audit`, or export a report with `export_campus_schedule_report`.

---

## Configuration

Local settings are loaded from `mcp-server/.env` (see `mcp-server/.env.example`). Docker Compose settings are loaded from the root `.env` (see `.env.example`).

| Variable | Default | Purpose |
| --- | --- | --- |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Base URL for the local Ollama server. |
| `OLLAMA_MODEL` | `minicpm-v4.6:latest` | Ollama vision model used for timetable and legend extraction. |
| `OLLAMA_TIMEOUT_SECONDS` | `180` | Request timeout, in seconds, for Ollama inference calls. |
| `OLLAMA_CONCURRENCY` | `4` | Number of concurrent worker threads used for cell vision transcription. |
| `MCP_RATE_LIMIT_PER_MIN` | `120` | Fallback per-minute request limit per API key across workers (`0` disables it). |
| `MCP_KEY_PEPPER` | unset | Optional server-side HMAC-SHA256 pepper for new API keys. Existing unpeppered keys remain valid. |
| `AUTH_CACHE_TTL_SECONDS` | `15` | In-memory cache lifetime, in seconds, for verified API keys (`0` disables caching). |
| `TRUST_PROXY_HEADERS` | `false` | Trust `X-Forwarded-For` client IP headers for CIDR checks and login lockouts. Enable only behind a reverse proxy. |
| `ADMIN_LOGIN_MAX_ATTEMPTS` | `5` | Failed login attempts before a temporary HTTP `429` lockout. |
| `ADMIN_LOGIN_LOCKOUT_MINUTES` | `15` | Lockout duration and failure-counting window, in minutes, for `/admin/login` and `/studio/api/login`. |
| `USER_SESSION_TTL_HOURS` | `168` | Studio developer sliding session lifetime in hours (7 days by default). |
| `CORS_ALLOWED_ORIGINS` | unset | Comma-separated additional CORS origins. `localhost` and `127.0.0.1` are allowed automatically. |
| `PDF_RENDER_DPI` | `200` | DPI used to render PDF pages to PNG. |
| `MAX_PDF_PAGES` | `100` | Maximum number of pages allowed per uploaded PDF. |
| `TIMETABLE_STORAGE_DIR` | `mcp-server/data` | Root directory for local fallback files and SQLite data when Supabase is not configured. |
| `DATABASE_URL` | unset | PostgreSQL 17 / Supabase Supavisor transaction pooler URI (port `6543`, `sslmode=require`). Enables `psycopg_pool.ConnectionPool` with `prepare_threshold=None`. |
| `DB_POOL_MIN` / `DB_POOL_MAX` | `1` / `10` | Minimum and maximum connection pool sizes when `DATABASE_URL` is set. |
| `SUPABASE_URL` | unset | Supabase Project API URL (for example, `https://qhmyqoapwnhvxlhvujdw.supabase.co`). |
| `SUPABASE_SECRET_KEY` | unset | Supabase server secret (`sb_secret_...` or legacy `SUPABASE_SERVICE_ROLE_KEY`) used for private `timetable-files` bucket operations. |
| `SUPABASE_STORAGE_BUCKET` | `timetable-files` | Name of the private Supabase Storage bucket to use. |
| `ADMIN_BOOTSTRAP_EMAIL` | unset | Initial administrator email for the Admin Console (`:8001`). |
| `ADMIN_BOOTSTRAP_PASSWORD` | unset | Initial administrator password (at least 12 characters). |

Docker Compose port and bind overrides (root `.env`, see `.env.example`):

| Variable | Default | Purpose |
| --- | --- | --- |
| `MCP_API_BIND_ADDRESS` | `127.0.0.1` | Host interface bound by `mcp-api` (`0.0.0.0` for LAN access). |
| `MCP_API_PORT` | `8000` | Host port mapped to `mcp-api`. |
| `ADMIN_PORT` | `8001` | Host port mapped to `admin-api` on `127.0.0.1`. |

Upload limits enforced by the server: **20 MB** max upload size and **40 megapixels** max decoded image size.

---

## Persistence, Supabase PostgreSQL & Migrations

### Production Supabase PostgreSQL 17 (`mcp-server/migrations/postgres/0001_feeliq_studio_platform.sql`)

When `DATABASE_URL` is set, the backend connects through `psycopg_pool` to five isolated schemas. Row Level Security is enforced for server database roles, and the following extensions are enabled: `pgcrypto`, `citext`, `pg_trgm`, and `btree_gist`.

- **`core`:** `documents`, `pages`, `timetables`, `timetable_versions`, `page_extractions`, `verification_log`
- **`schedule`:** `subjects`, `faculty`, `schedule_slots` (with generated `INT4RANGE` `time_window` and GiST index)
- **`access`:** `admin_users`, `admin_sessions`, `admin_login_attempts`, `api_users`, `user_sessions`, `api_keys`
- **`telemetry`:** `api_activity`, `admin_audit`, `rate_limit_windows`
- **`platform`:** `settings`

### Offline SQLite Fallback Migrations (`mcp-server/migrations/`)

When `DATABASE_URL` is unset, `initialize_database()` configures SQLite WAL mode under `TIMETABLE_STORAGE_DIR` and applies migrations `0001`–`0007`:

1. `0001_document_timetable_store.sql` — `documents`, `pages`, `timetables`, `timetable_versions`, `page_extractions`, `verification_log`
2. `0002_admin_and_api_access.sql` — `admin_users`, `admin_sessions`, `api_users`, `api_keys`, `api_activity`, `admin_audit`
3. `0003_schedule_slots.sql` — `schedule_slots` (normalized schedule index with `ON DELETE CASCADE`)
4. `0004_key_scopes_and_limits.sql` — `api_keys.scope` (`read` / `extract` / `approve`) and `api_keys.rate_limit_per_min`
5. `0005_production_auth.sql` — `api_keys.allowed_cidrs`, `api_keys.rotated_from_id`, `admin_sessions` client tracking, `admin_login_attempts`, `rate_limit_windows`
6. `0006_admin_scalability.sql` — `admin_users.role` (`superadmin` / `admin` / `viewer`)
7. `0007_studio_and_platform_controls.sql` — `user_sessions`, `platform_settings`, API user approval and quotas, `owner_user_id` ownership, `subjects`, `faculty`, and extended `admin_audit` columns

---

## Development Checks

From `mcp-server/`:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest
```

---

## Troubleshooting & Known Limitations

- **Ollama unavailable or model missing:** Make sure Ollama is running (`ollama serve`), `OLLAMA_BASE_URL` is reachable, and `ollama list` includes `minicpm-v4.6:latest`. Check `http://localhost:8000/health`.
- **401 Unauthorized, 429 Rate Limit, or 503 Maintenance on `/mcp` or `/mcp/tools/*`:** Verify the `Authorization: Bearer <api-key>` header and key scope with `GET /mcp/auth-check`. Check key status and quotas in `/studio`, or inspect `maintenance_mode` under **Platform Controls** in the Admin Console (`http://localhost:8001`).
- **Crop detection on borderless or pre-cropped images:** OpenCV works best with ruled tables and supports full-image fallback for tightly cropped tables (`_full_image_crop_if_valid_grid`). Use `set_manual_crop` for skewed or borderless layouts, keeping separate faculty legends outside the crop.
- **Scanned PDFs:** Install Tesseract OCR and ensure `tesseract` is on `PATH` for OCR cues. Digital PDFs automatically use positioned PyMuPDF words to skip Ollama on matched grid cells.
- **Excel export:** Preserves cell text, dimensions, merge geometry (`rowspan` / `colspan`), and consolidated campus audit sheets, but not the source PDF’s colors or fonts.
