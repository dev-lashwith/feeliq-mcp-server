# FeelIQ Timetable Analyzer — Studio & MCP Server Platform

**Timetable Analyzer** is a production-ready **Model Context Protocol (MCP)** server and self-service **Developer Studio** platform by **FeelIQ Technologies** for turning academic timetable PDFs and images into structured, queryable, conflict-checked schedules and Excel workbooks.

It detects timetable grids with OpenCV (including tight or pre-cropped screenshots), transcribes cells via a positioned digital-PDF fast path paired with **FeelIQ AI Core** multi-provider vision & document OCR (local **Ollama** / **LM Studio** / **vLLM** and cloud **OpenRouter**, **Gemini**, **Sarvam**, **OpenAI**, or **Groq** with privacy/ZDR guardrails and health-aware fallback), extracts full header metadata, subjects, faculty legends, and relationships (`full-page-v2`), indexes normalized schedule slots for instant free-faculty, free-room, workload, and clash queries, and runs on **local PostgreSQL 18** with persistent `/data` storage (or optional remote Supabase Storage).

---

## Architecture & Endpoints

The platform pairs two **Next.js 15** frontends (`web` & `admin-web`, built on the shared `@feeliq/ui` package and custom Node proxy servers) with two **FastAPI** backend services sharing the same transactional database and storage backend:

### 1. Public Web & MCP API (`web` + `app.mcp.mcp_api_main:app`, port `8000` in Docker / `:3000` + `:8000` locally)

| Route | Auth | Purpose |
| --- | --- | --- |
| `GET /` | Public | FeelIQ Technologies landing page (`web` Next.js App Router, static assets at `/assets/*`). |
| `GET /studio`, `/studio/login` | Public / Session | **FeelIQ Developer Studio** (`web` Next.js App Router): self-service signup/sign-in, scoped API keys (`create`, `edit`, `rotate`, `revoke`, `delete`), 24h usage/latency charts, interactive Playground, and AI client configs. |
| `/studio/api/*` | Studio Session | Self-service REST endpoints (`/public-config`, `/signup`, `/login`, `/logout`, `/me`, `/account`, `/overview`, `/keys`, `/usage`, `/timetables`, `/playground/run`) proxied to `mcp-api` with CSRF protection and per-user IDOR/quota isolation. |
| `GET /mcp/docs` | Public | Interactive MCP API Reference with clickable AI client setup guides and Terminal `Try` playground (`web` Next.js App Router). |
| `GET /openapi.json` | Public | OpenAPI 3.1 schema generated dynamically from the live FastMCP tool registry (`mcp_openapi.py`), proxied to `mcp-api`. |
| `GET /health` | Public | Server readiness, AI Core category switches (`LOCAL_MODELS` / `CLOUD_MODELS`), active/default provider reachability, and configured model check, proxied to `mcp-api`. |
| `POST /mcp` | Bearer Key | Canonical **MCP Streamable HTTP** JSON-RPC endpoint (`tools/list`, `tools/call`, `resources/read`, `prompts/get`), proxied to `mcp-api`. |
| `POST /mcp/tools/{tool_name}` | Bearer Key | REST wrapper executing any registered MCP tool with JSON arguments, proxied to `mcp-api`. |
| `GET /mcp/auth-check` | Bearer Key | Validates whether an `Authorization: Bearer <api-key>` token is active. |
| `GET /mcp/whoami` | Bearer Key | Returns non-secret metadata for the caller's key (scope, owner, rate limit, CIDRs, expiry). |
| `GET /api/pages/{page_id}/image` & `/crop` | Bearer Key | Streams rendered source page PNGs or timetable crop PNGs from local disk (`TIMETABLE_STORAGE_DIR` / `/data`) or optional Supabase Storage. |

> **Note:** `/docs` and `/redoc` are disabled; the interactive API Reference is served at **`/mcp/docs`**. Operational `System & Health` diagnostic endpoints remain active on the backend and `/openapi.json` while hidden from the `/mcp/docs` sidebar.

### 2. Full-Platform Admin Control Plane (`admin-web` + `app.admin.admin_main:app`, port `8001` in Docker / `:3001` + `:8001` locally)

| Route | Auth | Purpose |
| --- | --- | --- |
| `GET /` | Admin UI | Native desktop-style Admin Console (`admin-web` Next.js App Router) built on FeelIQ V10 tokens (`#004aad` / `#ffa51f` / `Poppins`). |
| `GET /admin/health` | Public | Lightweight readiness probe proxied to `admin-api`, returning `{"status": "ok", "service": "admin"}`. |
| `GET /admin/metrics`, `/system-status` | Admin Token | 24h request volume/latency telemetry, top keys/tools, pending signup counts, PostgreSQL health (`postgres`), and storage mode (`local` / `supabase`). |
| `/admin/users`, `/{id}/approve`, `/{id}/reject` | Admin Token | Create, edit, suspend/activate API users, process pending Studio signup approvals, and override per-user `max_keys` / `max_rate_limit_per_min` quotas. |
| `/admin/keys`, `/{id}/rotate`, `/{id}/revoke`, `DELETE /{id}` | Admin Token | Issue, update scope/rate/CIDR policy, expire/rotate with optional grace window, revoke, test, or permanently delete API keys. |
| `/admin/usage`, `/admin/usage/export` | Admin Token | Paginated activity & admin audit log stream with CSV export (formula-injection hardened). |
| `GET/DELETE /admin/documents` | Admin Token | Moderate stored PDF/image datasets and cascade-delete DB records alongside stored objects/files. |
| `GET/PUT /admin/platform/settings` | Admin Token | Live governance toggles: `allow_public_signup`, `require_signup_approval`, `default_user_max_keys`, `default_rate_limit_per_min`, `maintenance_mode` (HTTP `503`), and `platform_announcement`. |
| `/admin/admins`, `/sessions`, `/security/lockouts` | Admin Token | Multi-admin role directory (`superadmin` / `admin`), active session inspection, force logout (`logout-all`), and brute-force lockout clearing. |
| `/admin/ai/*` (`AI Models` & `AI Analytics` tabs) | Admin Token | Centralized **FeelIQ AI Core** control plane: master switches (`master-status`), encrypted provider credentials & privacy attestations (`/providers`, `/probe`, `/test`, `/refresh-models`), global routing/budget/ZDR settings (`/settings`), per-task routing profiles (`/routing-profiles/{task_type}`), guardrail policies (`/guardrails/{policy_key}`), versioned config snapshots & rollback (`/versions`), and token/cost/latency/failure telemetry (`/analytics`). |

---

## Technology Stack

- **Frontend & Proxy Layer:** Next.js 15 (App Router, `output: "standalone"`), React 19, TypeScript, Tailwind CSS v4, shared `@feeliq/ui` design system, and Node 22 HTTP reverse-proxy entrypoints (`web/server.mjs`, `admin-web/server.mjs`)
- **API & MCP Server (`mcp-server/app/`):** Python 3.12+, FastAPI, Starlette, official `mcp` SDK (`FastMCP` Streamable HTTP), organized into domain packages (`admin/`, `api/`, `core/`, `documents/`, `mcp/`, `schedules/`, `security/`, `studio/`, `vision/`)
- **Database:** **PostgreSQL 18** (`postgres:18-alpine` in Docker Compose or external `DATABASE_URL`) via `psycopg[binary,pool]` (`ConnectionPool` tuned with `prepare_threshold=None`)
- **Object Storage:** Persistent local storage (`TIMETABLE_STORAGE_DIR` / Docker `timetable-data` volume), with optional **Supabase Storage** (`timetable-files` bucket over `httpx` REST API)
- **Vision & OCR (FeelIQ AI Core):** Centralized multi-provider AI router controlled by `LOCAL_MODELS` / `CLOUD_MODELS` and the Admin Console (**AI Models** & **AI Analytics** tabs). Supports local providers (**Ollama** `minicpm-v4.6:latest`, **LM Studio**, **vLLM**, custom OpenAI-compatible) and cloud providers (**OpenRouter**, **Gemini**, **Sarvam**, **OpenAI**, **Groq**) with Fernet-encrypted API keys (`AI_ENCRYPTION_KEY`), Zero-Data-Retention (ZDR) & no-training attestations, timetable-aware PII redaction, per-task routing profiles, health-aware cooldown/fallback, and cost/usage tracking — paired with PyMuPDF (`pymupdf`) positioned digital PDF word mapping and optional Tesseract OCR fallback
- **Computer Vision:** OpenCV (`opencv-python-headless`) and NumPy for contour/Hough crop detection, perspective rectification, and merged-cell grid reconstruction
- **Schedule Intelligence:** Deterministic timetable & multi-batch lab parser (`schedule_parser.py`) + cross-timetable query/clash engine (`schedule_queries.py`)
- **Export & UI:** Single-table and consolidated 4-sheet `.xlsx` export via `openpyxl`; FeelIQ V10 Next.js web applications (`web` & `admin-web`)

---

## Requirements

- **Node.js:** 22.0 or newer (for local Next.js `web` & `admin-web` workspaces)
- **Python:** 3.10 or newer (tested on Python 3.12+ / 3.15 in `.venv`)
- **AI Providers (FeelIQ AI Core):** Controlled via two master category switches in `.env` (`LOCAL_MODELS` and `CLOUD_MODELS`):
  - **Local AI (`LOCAL_MODELS=true`):** Uses the Compose `ollama` container (`minicpm-v4.6:latest`) or local Ollama / LM Studio / vLLM endpoints configured in Admin Console -> **AI Models**.
  - **Cloud AI (`CLOUD_MODELS=true`):** Enables cloud providers (**OpenRouter**, **Gemini**, **Sarvam**, **OpenAI**, **Groq**) configured and privacy-attested in Admin Console -> **AI Models** (or seeded once from `.env` on initial boot).
  - **CPU / Cloud-Only vs. NVIDIA GPU:** Default Docker Compose runs everywhere without requiring a GPU (`LOCAL_MODELS=false` skips Ollama model pulls and `mcp-api` starts without waiting for `ollama`); use `docker-compose.gpu.yml` to attach NVIDIA GPUs to `ollama`.
- **PostgreSQL 18:** Included automatically in `docker-compose.yml` (`postgres:18-alpine` on `127.0.0.1:5432`) for Docker Compose and local `uvicorn`/`pytest` runs.
- **Tesseract OCR (optional):** Available on `PATH` for OCR cues on scanned PDFs.
- **Docker Desktop (recommended):** Runs the complete 6-service stack (`postgres`, `ollama`, `mcp-api`, `admin-api`, `web`, `admin-web`).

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
1. Set master AI category switches `LOCAL_MODELS` (`true`/`false`) and `CLOUD_MODELS` (`true`/`false`), plus optional `AI_ENCRYPTION_KEY` (used to Fernet-encrypt provider API keys stored in PostgreSQL). Optional `OLLAMA_*`, `GROQ_*`, and `OPENROUTER_*` variables act as initial DB seed values on first boot; once initialized, manage providers, models, routing profiles, and guardrails in the Admin Console (**AI Models** tab).
2. Set `ADMIN_BOOTSTRAP_EMAIL` and a unique `ADMIN_BOOTSTRAP_PASSWORD` (minimum 12 characters).
3. Ensure `DATABASE_URL` points to your running PostgreSQL 18 instance (default `postgresql://postgres:feeliq_local_pg_2026@127.0.0.1:5432/postgres` matches the Docker Compose `postgres` container).

### 2. Start the MCP API & Developer Studio (`:8000`)

```powershell
cd mcp-server
.\.venv\Scripts\Activate.ps1
uvicorn app.mcp.mcp_api_main:app --reload --port 8000
```

Backend API & MCP endpoints on `:8000`:
- OpenAPI 3.1 JSON: `http://localhost:8000/openapi.json`
- MCP Streamable HTTP endpoint: `http://localhost:8000/mcp`
- Health check: `http://localhost:8000/health`

### 3. Start the Admin Control Plane (`:8001`)

In a second terminal:

```powershell
cd mcp-server
.\.venv\Scripts\Activate.ps1
uvicorn app.admin.admin_main:app --reload --host 127.0.0.1 --port 8001
```

Starts the Admin REST backend on `http://127.0.0.1:8001` (used by `admin-web` to sign in, approve pending developer signups, configure platform policies, moderate documents, and manage API users/keys/audit logs).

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

From the project root in PowerShell (runs `postgres`, `ollama`, conditional `ollama-init`, internal `mcp-api` & `admin-api`, and public-facing `web` & `admin-web` containers completely inside Docker):

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
# Edit .env: set ADMIN_BOOTSTRAP_PASSWORD (>= 12 chars), POSTGRES_PASSWORD,
# LOCAL_MODELS / CLOUD_MODELS, and optionally AI_ENCRYPTION_KEY

# Default startup (CPU / cloud-only hosts — no NVIDIA GPU required):
docker compose up --build -d

# NVIDIA GPU hosts (attaches host GPUs to the `ollama` container):
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up --build -d
```

Useful Compose commands:

```powershell
docker compose logs -f ollama-init   # monitor first-boot Ollama download (exits 0 immediately when LOCAL_MODELS=false)
docker compose logs -f web admin-web
docker compose logs -f mcp-api admin-api
docker compose down
```

- When `LOCAL_MODELS=true`, `ollama-init` automatically pulls `OLLAMA_MODEL` (`minicpm-v4.6:latest`) into the persistent `ollama-data` volume; when `LOCAL_MODELS=false`, `ollama-init` exits `0` immediately without downloading weights, and `mcp-api` starts cleanly without waiting on `ollama` (`mcp-api` depends only on `postgres`).
- `LOCAL_MODELS`, `CLOUD_MODELS`, and `AI_ENCRYPTION_KEY` are shared into `mcp-api` and `admin-api` via `x-shared-env` (and `mcp-api` also loads root `.env` via `env_file`), while live provider configs, models, routing profiles, and guardrails are persisted in PostgreSQL (`ai.*` tables) and managed from Admin Console -> **AI Models**.
- `mcp-api` (`:8000`) and `admin-api` (`:8001`) are exposed only on the internal Compose network (`expose`, with `TRUST_PROXY_HEADERS=true`).
- `web` binds `${MCP_API_BIND_ADDRESS:-127.0.0.1}:${MCP_API_PORT:-8000}:3000` (`http://localhost:8000`) and `admin-web` binds `127.0.0.1:${ADMIN_PORT:-8001}:3001` (`http://localhost:8001`). Set `MCP_API_BIND_ADDRESS=0.0.0.0` in `.env` to expose `web` on your local network (place behind an HTTPS reverse proxy on untrusted networks, set `TRUST_UPSTREAM_PROXY=true` only when behind that trusted proxy, and keep `admin-web` local).
- PostgreSQL 18 data persists in `postgres-data` (`/var/lib/postgresql`), uploaded PDFs/images/crops persist in `timetable-data` (`/data`), and Ollama weights persist in `ollama-data`.

### Inspecting the Local PostgreSQL Database

- **`psql` in Docker:**
  ```powershell
  docker exec -it timetable_analyzer-test-1-postgres-1 psql -U postgres -d postgres
  ```
  Run `\dn` for schemas and `\dt access.*` / `\dt core.*` / `\dt schedule.*` / `\dt ai.*` for tables (user accounts, sessions, and API keys live in **`access`**, not `auth`; AI Core providers, models, routing, guardrails, and telemetry live in **`ai`**).
- **Desktop GUI (DBeaver / pgAdmin / VS Code):** Connect to `127.0.0.1:5432`, database `postgres`, user `postgres`, password `POSTGRES_PASSWORD`.
- **Quick Web UI (Adminer):**
  ```powershell
  docker run --rm -d --name local-pg-ui -p 127.0.0.1:8080:8080 -e ADMINER_DESIGN=pepa-linha adminer
  ```
  Open `http://127.0.0.1:8080` using System `PostgreSQL`, Server `host.docker.internal:5432`, User `postgres`, Password `POSTGRES_PASSWORD`, Database `postgres`.

### Migrating Application Data Between Machines

To move **only application data** (PostgreSQL + `/data` files, excluding Ollama weights) to another Docker host without creating blank tables:

1. **Export on the old machine:**
   ```powershell
   .\scripts\migrate-data.ps1 export
   ```
   *(Creates `backups/migration-<timestamp>/` containing `postgres.dump`, `timetable-data.tar.gz`, and `manifest.json` with SHA-256 checksums. On Linux/macOS use `./scripts/migrate-data.sh export`.)*
2. **Copy that backup folder and `.env` securely** to the cloned repo on the new machine (never push them to GitHub; `backups/`, `*.dump`, and `*.tar.gz` are gitignored).
3. **Import on the new machine:**
   ```powershell
   .\scripts\migrate-data.ps1 import -BackupDir .\backups\migration-<timestamp>
   ```
   The script verifies SHA-256 checksums, restores `postgres.dump` (including `public.schema_migrations`) and `/data` **before** starting `mcp-api` / `admin-api` so existing rows are preserved cleanly, and then starts the stack. Pass `-Force` (`--force` in `.sh`) only if intentionally overwriting an already populated database.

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
| `extract_timetable` | `extract` | Run grid reconstruction, digital-PDF fast path, and FeelIQ AI Core vision routing on a saved crop and sync schedule slots. |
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
| `check_backend_status` | `read` | Backend/admin diagnostic checking active AI Core switches (`LOCAL_MODELS` / `CLOUD_MODELS`), provider reachability, and configured models. |

### MCP Resources, Prompts & Security Controls
- **Resources (4):** `timetable://list`, `timetable://{timetable_id}`, `schedule://clashes`, `schedule://workload`
- **Prompts (2):** `audit_campus_schedules`, `find_proxy_teacher`
- **Studio Multi-Tenant Isolation & Quotas:** Studio users can only inspect, update, rotate, revoke, or delete API keys they own (`user_id = current_user.id`) and are bounded by per-user `max_keys` and `max_rate_limit_per_min` caps (or global `platform.settings` defaults).
- **API Key Scopes, CIDRs & Rotation:** Keys enforce hierarchical scopes (`read` < `extract` < `approve`), optional comma-separated IP/CIDR allowlists (`allowed_cidrs`, returning HTTP `403` when denied), and zero-downtime key rotation (`grace_minutes` / `grace_hours`) with immediate cache invalidation on update, revoke, or deletion.
- **Cryptographic Hashing & Session Security:** Both Studio developer passwords and Admin passwords use `600,000`-round PBKDF2-SHA256 (with transparent login rehashing), Studio cookie mutations enforce double-submit `X-CSRF-Token` validation, API keys support optional HMAC-SHA256 peppering (`MCP_KEY_PEPPER`, backward-compatible with unpeppered keys), and verified lookups are cached in memory (`AUTH_CACHE_TTL_SECONDS`).
- **Distributed Rate Limiting, Lockout & Maintenance:** Per-key fixed-minute counters (`rate_limit_windows`) persist in PostgreSQL across workers and return `X-RateLimit-Limit`, `X-RateLimit-Remaining`, and `X-RateLimit-Reset` headers (`429` + `Retry-After`). Failed Studio/Admin logins trigger brute-force lockouts (`ADMIN_LOGIN_MAX_ATTEMPTS`, `ADMIN_LOGIN_LOCKOUT_MINUTES`), and enabling `maintenance_mode` in `platform.settings` blocks protected `/mcp` & `/mcp/tools/*` traffic with HTTP `503`. Keys also track `status` (`active` / `revoked` / `expired`) and automatic `expires_at` (`MCP_DEFAULT_KEY_EXPIRY_DAYS`).

### Typical Workflow

1. Ingest a PDF or image via `upload_pdf` or `upload_image` -> receive `document_id`, `page_id`, `timetable_id`, auto-parsed `metadata`, and `crop_status`.
2. If `crop_status` is `review_required`, inspect the page with `get_page_image` and adjust via `set_manual_crop`.
3. Run `extract_timetable(timetable_id)` for the grid matrix and `analyze_faculty_table(timetable_id)` for full-page subjects, faculty, and relationships.
4. Review or finalize with `save_timetable_corrections`, `approve_timetable`, and `verify_faculty_extraction` (each automatically updates normalized `schedule_slots`).
5. Query live campus schedules with `find_free_faculty`, `find_free_rooms`, `detect_schedule_clashes`, `get_weekly_workload_audit`, or export everything with `export_campus_schedule_report`.

---

## Configuration

Settings for Docker Compose are loaded from the root `.env` (see [.env.example](.env.example)), and local Python runs outside Docker load `mcp-server/.env` (see [mcp-server/.env.example](mcp-server/.env.example)):

| Variable | Default | Purpose |
| --- | --- | --- |
| `LOCAL_MODELS` | `true` | Master switch enabling local AI providers (Ollama, LM Studio, vLLM, custom local) and Compose `ollama-init` model pull. |
| `CLOUD_MODELS` | `false` | Master switch enabling cloud AI providers (OpenRouter, Gemini, Sarvam, OpenAI, Groq). |
| `AI_ENCRYPTION_KEY` | unset | Optional secret used to Fernet-encrypt stored AI provider API keys at rest (fallback order: `AI_ENCRYPTION_KEY` -> `MCP_KEY_PEPPER` -> `TIMETABLE_STORAGE_DIR/.ai_master_key`). |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Optional initial DB seed & Ollama base URL (`http://ollama:11434` inside Compose). Managed in Admin Console -> **AI Models** once initialized. |
| `OLLAMA_MODEL` | `minicpm-v4.6:latest` | Initial Ollama vision model pulled by `ollama-init` and seeded into `ai.providers`. |
| `OLLAMA_TIMEOUT_SECONDS` | `180` | Initial request timeout (seconds) seeded for Ollama calls. |
| `OLLAMA_CONCURRENCY` | `4` | Initial concurrent worker threads seeded for Ollama cell vision transcription. |
| `GROQ_API_KEY` | unset | Optional initial Groq API key seeded into `ai.providers` on first boot (encrypted at rest; requires `CLOUD_MODELS=true`). |
| `GROQ_BASE_URL` | `https://api.groq.com/openai/v1` | Optional initial Groq OpenAI-compatible base URL seed. |
| `GROQ_MODEL` | `qwen/qwen3.8-27b` | Optional initial Groq vision model ID seed. |
| `GROQ_TIMEOUT_SECONDS` | `60` | Optional initial request timeout (seconds) seed for Groq calls. |
| `GROQ_CONCURRENCY` | `1` | Optional initial concurrent threads seed for Groq batch requests (`1` recommended on free TPM tiers). |
| `OPENROUTER_API_KEY` | unset | Optional initial OpenRouter API key seeded into `ai.providers` on first boot (encrypted at rest; requires `CLOUD_MODELS=true`). |
| `OPENROUTER_BASE_URL` | `https://openrouter.ai/api/v1` | Optional initial OpenRouter base URL seed. |
| `OPENROUTER_MODEL` | `qwen/qwen2.5-vl-72b-instruct` | Optional initial vision-capable OpenRouter model ID seed (managed via Admin Console once initialized). |
| `OPENROUTER_TIMEOUT_SECONDS` | `90` | Optional initial request timeout (seconds) seed for OpenRouter calls. |
| `OPENROUTER_CONCURRENCY` | `2` | Optional initial concurrent threads seed for OpenRouter batch requests. |
| `OPENROUTER_APP_NAME` / `OPENROUTER_SITE_URL` | `FeelIQ Timetable Analyzer` / `http://localhost:8000` | Optional initial `X-Title` / `HTTP-Referer` headers seeded for OpenRouter. |
| `MCP_RATE_LIMIT_PER_MIN` | `120` | Fallback per-minute request limit per API key across workers (`0` disables). |
| `MCP_DEFAULT_KEY_EXPIRY_DAYS` | `90` | Default expiration window (days) applied to newly created API keys. |
| `MCP_KEY_PEPPER` | unset | Optional server-side HMAC-SHA256 pepper for newly created API keys (legacy keys still verify). |
| `AUTH_CACHE_TTL_SECONDS` | `15` | In-memory TTL cache (seconds) for verified API keys (`0` disables caching). |
| `TRUST_PROXY_HEADERS` | `false` | Trust `X-Forwarded-For` client IP headers in FastAPI for CIDR checks and login lockouts (automatically `true` inside Compose for `mcp-api`/`admin-api`). |
| `TRUST_UPSTREAM_PROXY` | `false` | Trust `X-Forwarded-For` / `X-Real-IP` / `Forwarded` headers arriving at the `web` / `admin-web` Node proxies (enable only behind an upstream reverse proxy). |
| `MCP_ALLOWED_HOSTS` | unset | Comma-separated extra `Host` header entries accepted by `mcp-api` (Compose service hostnames `mcp-api:8000` & `localhost` allowed automatically). |
| `MCP_API_INTERNAL_URL` | `http://127.0.0.1:8000` | Upstream `mcp-api` origin used by `web/server.mjs` (`http://mcp-api:8000` in Compose). |
| `ADMIN_API_INTERNAL_URL` | `http://127.0.0.1:8001` | Upstream `admin-api` origin used by `admin-web/server.mjs` (`http://admin-api:8001` in Compose). |
| `ADMIN_LOGIN_MAX_ATTEMPTS` | `5` | Failed login attempts before temporary HTTP `429` lockout. |
| `ADMIN_LOGIN_LOCKOUT_MINUTES` | `15` | Lockout duration and failure counting window (minutes) for `/admin/login` and `/studio/api/login`. |
| `USER_SESSION_TTL_HOURS` | `168` | Studio developer sliding session lifetime in hours (default 7 days). |
| `CORS_ALLOWED_ORIGINS` | unset | Comma-separated extra CORS origins (`localhost`/`127.0.0.1` allowed automatically). |
| `PDF_RENDER_DPI` | `200` | DPI used when rendering PDF pages to PNG. |
| `MAX_PDF_PAGES` | `100` | Maximum allowed pages per uploaded PDF. |
| `TIMETABLE_STORAGE_DIR` | `mcp-server/data` (`/data` in Docker) | Root directory for stored PDFs, rendered page PNGs, and timetable crops when using local storage. |
| `POSTGRES_DB` / `POSTGRES_PORT` / `POSTGRES_PASSWORD` | `postgres` / `5432` / `feeliq_local_pg_2026` | Local Docker PostgreSQL 18 container settings. |
| `DATABASE_URL` | Required (`postgresql://...`) | PostgreSQL 18 connection string (`@postgres:5432/postgres` in Docker; `@127.0.0.1:5432/postgres` locally). Enables `psycopg_pool.ConnectionPool`. |
| `DB_POOL_MIN` / `DB_POOL_MAX` | `1` / `10` | Minimum and maximum PostgreSQL connection pool size. |
| `SUPABASE_URL` / `SUPABASE_SECRET_KEY` / `SUPABASE_STORAGE_BUCKET` | unset / `timetable-files` | Optional remote Supabase Storage bucket instead of local disk storage. |
| `ADMIN_BOOTSTRAP_EMAIL` | unset | Initial administrator email for the Admin Console (`:8001`). |
| `ADMIN_BOOTSTRAP_PASSWORD` | unset | Initial administrator password (minimum 12 characters). |

Upload limits enforced by the server: **20 MB** max upload size and **40 megapixels** max decoded image size.

---

## Persistence, PostgreSQL 18 & Migrations

`initialize_database()` connects over `psycopg_pool` to `DATABASE_URL` (PostgreSQL 18) and automatically applies ordered SQL migrations in `mcp-server/migrations/postgres/` (tracked in `public.schema_migrations`):

1. `0001_feeliq_studio_platform.sql` — creates isolated application schemas (`core`, `schedule`, `access`, `telemetry`, `platform`), extensions (`pgcrypto`, `citext`, `pg_trgm`, `btree_gist`), GiST/GIN indexes, and server-role RLS policies:
   - **`core`:** `documents`, `pages`, `timetables`, `timetable_versions`, `page_extractions`, `verification_log`
   - **`schedule`:** `subjects`, `faculty`, `schedule_slots` (with generated `INT4RANGE` `time_window` and `GiST` index)
   - **`access`:** `admin_users`, `admin_sessions`, `admin_login_attempts`, `api_users`, `user_sessions`, `api_keys`
   - **`telemetry`:** `api_activity`, `admin_audit`, `rate_limit_windows`
   - **`platform`:** `settings`
2. `0002_api_users_audit_columns.sql` — adds `created_by` / `updated_by` audit columns to `access.api_users`.
3. `0003_all_tables_audit_and_key_expiry.sql` — enforces `created_by` / `updated_by` across all application tables and adds API key `status` (`active` / `revoked` / `expired`) + `expires_at` expiration tracking.
4. `0004_ai_core_management.sql` — creates the `ai` schema (`providers`, `models`, `settings`, `routing_profiles`, `guardrails`, `usage_logs`, `cost_logs`, `model_failures`, `audit_logs`, `config_versions`) with RLS policies for centralized FeelIQ AI Core management and analytics.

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

- **No eligible AI provider / AI routing blocked:** Ensure at least one of `LOCAL_MODELS` or `CLOUD_MODELS` is `true` in `.env`, verify the provider is active and passes **Test Connection** in Admin Console -> **AI Models**, and—when strict ZDR/no-training guardrails are enabled—confirm cloud providers have ZDR and no-training attestations checked (or switch routing mode / guardrails in **AI Models**).
- **Encrypted API key cannot be decrypted after rebuild:** Set a persistent `AI_ENCRYPTION_KEY` (or `MCP_KEY_PEPPER`) in `.env` before adding cloud keys; otherwise keys encrypted with the auto-generated `TIMETABLE_STORAGE_DIR/.ai_master_key` require preserving the `timetable-data` volume (`/data/.ai_master_key`) or re-entering the API key in Admin Console -> **AI Models**.
- **Ollama unavailable / GPU vs. CPU Compose:** When running on a CPU/cloud-only host, start with `docker compose up -d` (without `docker-compose.gpu.yml`); when running with an NVIDIA GPU, include `-f docker-compose.gpu.yml`. If `LOCAL_MODELS=false`, `ollama-init` skips pulling weights and `mcp-api` starts without waiting for `ollama`. Check `http://localhost:8000/health` or Admin Console -> **AI Models** to inspect provider connectivity.
- **Groq / OpenRouter rate limits (`429`) or provider errors:** FeelIQ AI Core automatically records failures in `ai.model_failures` and applies health-aware cooldown/fallback to eligible alternate providers; inspect **AI Analytics** (`http://localhost:8001`) or switch models/concurrency in **AI Models**.
- **401 Unauthorized / 429 Rate Limit / 503 Maintenance on `/mcp` or `/mcp/tools/*`:** Verify the `Authorization: Bearer <api-key>` header and key scope using `GET /mcp/auth-check`, check `/studio` for key status/quotas, or inspect **Platform Controls** (`maintenance_mode`) in the Admin Console (`http://localhost:8001`).
- **Crop detection on borderless vs pre-cropped images:** OpenCV detection works best on ruled tables and supports full-image fallback on tight pre-cropped tables (`_full_image_crop_if_valid_grid`); use `set_manual_crop` if a layout is skewed or borderless, keeping separate faculty legends outside the crop.
- **Scanned PDFs:** Install Tesseract OCR and ensure `tesseract` is on `PATH` for OCR cues; digital PDFs automatically use positioned PyMuPDF words to pre-fill matched grid cells and reduce AI inference calls.
- **Excel export:** Preserves cell text, dimensions, merge geometry (`rowspan`/`colspan`), and consolidated campus audit sheets, not the visual colors/fonts of the original PDF.
