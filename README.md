# Timetable Analyzer — AI + MCP Server

Timetable Analyzer is a local-first **Model Context Protocol (MCP)** server by **FeelIQ Technologies** for turning academic timetable PDFs and images into structured, queryable, conflict-checked schedules and Excel workbooks.

It stores source PDFs and images locally, detects timetable grids with OpenCV (including tight/pre-cropped screenshots), extracts grid text via a digital-PDF fast path plus concurrent Ollama vision OCR (`minicpm-v4.6:latest`), extracts full header metadata, subjects, faculty legends, and subject-faculty relationships (`full-page-v2`), indexes normalized schedule slots into SQLite for instant free-faculty, free-room, workload, and clash queries, and exposes everything over authenticated **MCP Streamable HTTP** and **REST tool wrappers**.

---

## Architecture & Endpoints

The MCP runtime (`app.mcp_api_main:app`, port `8000`) and the local Admin Dashboard (`app.admin_main:app`, port `8001`) share the same local SQLite database and document storage directory.

| Service / Route | Auth | Purpose |
| --- | --- | --- |
| `GET /` | Public | FeelIQ Technologies Timetable Analyzer landing page (`app/index.html`, assets at `/assets/*`, favicon at `/favicon.ico`). |
| `GET /mcp/docs` | Public | Interactive MCP API Reference with clickable AI client setup guides and macOS Terminal `Try` playground (`app/mcp_docs.html`). |
| `GET /openapi.json` | Public | OpenAPI 3.1 schema generated dynamically from the live FastMCP tool registry (`mcp_openapi.py`). |
| `GET /health` | Public | Server readiness, Ollama reachability, and configured model check. |
| `POST /mcp` | Bearer | Canonical **MCP Streamable HTTP** JSON-RPC endpoint (`tools/list`, `tools/call`, `resources/read`, `prompts/get`). |
| `POST /mcp/tools/{tool_name}` | Bearer | REST wrapper executing any registered MCP tool with JSON arguments. |
| `GET /mcp/auth-check` | Bearer | Validates whether an `Authorization: Bearer <api-key>` token is active. |
| `GET /mcp/whoami` | Bearer | Returns non-secret metadata for the caller's key (scope, owner, rate limit, CIDRs, expiry). |
| `GET /api/pages/{page_id}/image` & `/crop` | Bearer | Returns a stored rendered source page PNG or cropped table PNG. |
| `http://localhost:8001/` | Admin login | Admin Dashboard (`app.admin_main:app`) for API users, scoped/CIDR-restricted/rotatable keys, sessions, metrics, and audit logs. |

> **Note:** `/docs` and `/redoc` are disabled; the interactive API Reference is served at **`/mcp/docs`**. (Operational `System & Health` diagnostic endpoints stay active on the backend and `/openapi.json` while hidden from the `/mcp/docs` sidebar.)

---

## Technology Stack

- **MCP & API Server:** Python, FastAPI, official `mcp` SDK (`FastMCP` Streamable HTTP)
- **Vision & OCR:** Local Ollama (`minicpm-v4.6:latest`) with configurable thread concurrency (`OLLAMA_CONCURRENCY`), PyMuPDF (`pymupdf`) positioned digital PDF word mapping, optional Tesseract OCR fallback
- **Computer Vision:** OpenCV (`opencv-python-headless`) and NumPy for contour/Hough crop detection, perspective rectification, and merged-cell grid reconstruction
- **Schedule Intelligence:** Deterministic timetable & multi-batch lab parser (`schedule_parser.py`) + cross-timetable query/clash engine (`schedule_queries.py`)
- **Persistence:** SQLite (`timetable_analyzer.sqlite3`) in **WAL** mode with automatic numbered migrations (`mcp-server/migrations/0001`–`0005`)
- **Export:** Single-table and consolidated 4-sheet `.xlsx` generation via `openpyxl`

---

## Requirements

- **Python:** 3.10 or newer (Docker uses Python 3.12)
- **Ollama:** Installed and running locally with the vision model pulled:
  ```powershell
  ollama pull minicpm-v4.6:latest
  ```
  If Ollama is not running as a background service, run `ollama serve` in a separate terminal.
- **Tesseract OCR (optional):** Available on `PATH` for OCR cues on scanned PDFs.
- **Docker Desktop (optional):** If running via Docker Compose.

---

## Run Locally (Windows PowerShell)

### 1. Start the MCP API Server (`:8000`)

```powershell
cd mcp-server
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
uvicorn app.mcp_api_main:app --reload --port 8000
```

Once running:
- Landing page: `http://localhost:8000/`
- MCP API Reference & Playground: `http://localhost:8000/mcp/docs`
- OpenAPI 3.1 JSON: `http://localhost:8000/openapi.json`
- MCP Streamable HTTP endpoint: `http://localhost:8000/mcp`
- Health check: `http://localhost:8000/health`

### 2. Start the Admin Dashboard (`:8001`)

Before the first start, edit `mcp-server/.env` and set `ADMIN_BOOTSTRAP_EMAIL` and a unique `ADMIN_BOOTSTRAP_PASSWORD` (at least 12 characters). Then in another terminal:

```powershell
cd mcp-server
.\.venv\Scripts\Activate.ps1
uvicorn app.admin_main:app --reload --host 127.0.0.1 --port 8001
```

Open `http://localhost:8001` to sign in, create API users, and issue/revoke scoped MCP API keys.

---

## Run with Docker Compose

From the project root in PowerShell:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
# Edit .env and set ADMIN_BOOTSTRAP_EMAIL and a unique ADMIN_BOOTSTRAP_PASSWORD (>= 12 chars)
ollama pull minicpm-v4.6:latest
docker compose up --build -d
```

Useful Compose commands:

```powershell
docker compose logs -f mcp-api
docker compose logs -f admin-api
docker compose down
```

- Compose binds `mcp-api` (`8000`) and `admin-api` (`8001`) to `127.0.0.1` by default. To expose `mcp-api` on your local network, set `MCP_API_BIND_ADDRESS=0.0.0.0` in `.env` (place behind an HTTPS reverse proxy on untrusted networks; keep `admin-api` local).
- Persistent data (SQLite DB, API key hashes, usage logs, rendered pages, crops, and PDFs) is stored in the `timetable-data` Docker volume.

---

## Connect AI Agents & Editors

1. Open the Admin Dashboard (`http://localhost:8001`), create an API user, choose a scope (`read`, `extract`, or `approve`), and generate an API key (`timetable_live_...`).
2. Open **`http://localhost:8000/mcp/docs`** and click any app logo box (**Claude Code**, **Claude Desktop**, **Gemini CLI**, **OpenCode**, **Cursor**, **VS Code**, **Codex CLI**, **Windsurf**) to get its ready-to-copy command or config pre-filled with your server URL and key.

### Client Quick Snippets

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

Verify an API key at any time:

```powershell
curl.exe http://localhost:8000/mcp/auth-check `
  -H "Authorization: Bearer YOUR_API_KEY"
```

---

## Available MCP Tools (26 Tools)

### Ingestion & Documents
| Tool | Scope | Purpose |
| --- | --- | --- |
| `upload_pdf` | `extract` | Upload a base64 PDF, render pages, detect crops, auto-fill header metadata, and detect SHA-256 duplicates. |
| `upload_image` | `extract` | Upload a base64 PNG/JPEG/WebP timetable image, detect crop/grid, and store it. |
| `list_documents` | `read` | List stored PDF and image documents. |
| `delete_document` | `approve` | Delete a document along with its pages, timetables, versions, slots, and stored files. |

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

### MCP Resources, Prompts & Production Auth Governance
- **Resources:** `timetable://list`, `timetable://{timetable_id}`, `schedule://clashes`, `schedule://workload`
- **Prompts:** `audit_campus_schedules`, `find_proxy_teacher`
- **API Key Scopes, CIDRs & Rotation:** Keys enforce hierarchical scopes (`read` < `extract` < `approve`), optional comma-separated IP/CIDR allowlists (`allowed_cidrs`, returning HTTP `403` when denied), and zero-downtime key rotation (`POST /admin/keys/{key_id}/rotate` or Admin **Rotate** action, with optional `grace_minutes`).
- **Cryptographic Hashing & Auth Cache:** Admin passwords use `600,000`-round PBKDF2-SHA256 (with transparent login upgrade from legacy rounds), MCP API keys support optional HMAC-SHA256 peppering (`MCP_KEY_PEPPER`, backward-compatible with unpeppered keys), and verified lookups are served from an in-memory TTL cache (`AUTH_CACHE_TTL_SECONDS`) immediately invalidated on revoke, rotate, or user suspension.
- **Distributed Rate Limiting & Brute-Force Lockout:** Per-key request quotas (`MCP_RATE_LIMIT_PER_MIN` or per-key override) persist in SQLite WAL (`rate_limit_windows`) across workers and emit `X-RateLimit-Limit`, `X-RateLimit-Remaining`, and `X-RateLimit-Reset` headers (`429` + `Retry-After` when exceeded). Failed admin logins trigger configurable lockout (`ADMIN_LOGIN_MAX_ATTEMPTS`, `ADMIN_LOGIN_LOCKOUT_MINUTES`), and admins can inspect active sessions (`GET /admin/sessions`) or revoke all sessions (`POST /admin/logout-all`).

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
| `MCP_RATE_LIMIT_PER_MIN` | `120` | Default per-minute request limit per API key across workers (`0` disables). |
| `MCP_KEY_PEPPER` | unset | Optional server-side HMAC-SHA256 pepper for newly created API keys (legacy keys still verify). |
| `AUTH_CACHE_TTL_SECONDS` | `15` | In-memory TTL cache (seconds) for verified API keys (`0` disables caching). |
| `TRUST_PROXY_HEADERS` | `false` | Trust `X-Forwarded-For` client IP headers for CIDR checks and login lockouts (enable only behind a reverse proxy). |
| `ADMIN_LOGIN_MAX_ATTEMPTS` | `5` | Failed admin login attempts before temporary HTTP `429` lockout. |
| `ADMIN_LOGIN_LOCKOUT_MINUTES` | `15` | Lockout duration and failure counting window (minutes) for `/admin/login`. |
| `CORS_ALLOWED_ORIGINS` | unset | Comma-separated extra CORS origins (`localhost`/`127.0.0.1` allowed automatically). |
| `PDF_RENDER_DPI` | `200` | DPI used when rendering PDF pages to PNG. |
| `MAX_PDF_PAGES` | `100` | Maximum allowed pages per uploaded PDF. |
| `TIMETABLE_STORAGE_DIR` | `mcp-server/data` | Root directory for SQLite database, PDFs, rendered pages, and crops. |
| `ADMIN_BOOTSTRAP_EMAIL` | unset | Initial administrator email for the Admin Dashboard. |
| `ADMIN_BOOTSTRAP_PASSWORD` | unset | Initial administrator password (minimum 12 characters). |

Upload limits enforced by the server: **20 MB** max upload size and **40 megapixels** max decoded image size.

---

## Local Storage & Migrations

On startup, `initialize_database()` configures SQLite WAL mode, creates `timetable_analyzer.sqlite3` under `TIMETABLE_STORAGE_DIR`, and applies numbered migrations from `mcp-server/migrations/`:

1. `0001_document_timetable_store.sql` — `documents`, `pages`, `timetables`, `timetable_versions`, `page_extractions`, `verification_log`
2. `0002_admin_and_api_access.sql` — `admin_users`, `admin_sessions`, `api_users`, `api_keys`, `api_activity`, `admin_audit`
3. `0003_schedule_slots.sql` — `schedule_slots` (normalized schedule index with `ON DELETE CASCADE`)
4. `0004_key_scopes_and_limits.sql` — `api_keys.scope` (`read`/`extract`/`approve`) and `api_keys.rate_limit_per_min`
5. `0005_production_auth.sql` — `api_keys.allowed_cidrs`, `api_keys.rotated_from_id`, `admin_sessions` client tracking, `admin_login_attempts`, `rate_limit_windows`

```text
mcp-server/data/
├── timetable_analyzer.sqlite3
└── <document-id>/
    ├── original.pdf          # Present for PDF uploads
    ├── pages/
    │   └── page_0001.png
    └── crops/
        └── page_0001.png
```

---

## Development Checks

From `mcp-server/`:

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest
```

---

## Troubleshooting & Known Limitations

- **Ollama unavailable / model missing:** Ensure Ollama is running (`ollama serve`), `OLLAMA_BASE_URL` is reachable, and `ollama list` includes `minicpm-v4.6:latest` (check `http://localhost:8000/health`).
- **401 Unauthorized / 429 Rate Limit on `/mcp` or `/mcp/tools/*`:** Verify the `Authorization: Bearer <api-key>` header and key scope using `GET /mcp/auth-check` or the **Test key** action in the Admin Dashboard (`http://localhost:8001`).
- **Crop detection on borderless vs pre-cropped images:** OpenCV detection works best on ruled tables and supports full-image fallback on tight pre-cropped tables (`_full_image_crop_if_valid_grid`); use `set_manual_crop` if a layout is skewed or borderless, keeping separate faculty legends outside the crop.
- **Scanned PDFs:** Install Tesseract OCR and ensure `tesseract` is on `PATH` for OCR cues; digital PDFs automatically use positioned PyMuPDF words to skip Ollama on matched grid cells.
- **Excel export:** Preserves cell text, dimensions, merge geometry (`rowspan`/`colspan`), and consolidated campus audit sheets, not the visual colors/fonts of the original PDF.
