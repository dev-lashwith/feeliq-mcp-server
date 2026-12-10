# Timetable Analyzer — MCP Server

Timetable Analyzer is a local-first **Model Context Protocol (MCP)** server by **FeelIQ Technologies** for turning academic timetable PDFs and images into structured, reviewable, and exportable timetable data.

It retains source PDFs and rendered page images locally, detects timetable grids with OpenCV, extracts cell text and faculty legends using a local Ollama vision model (`minicpm-v4.6:latest`), tracks corrected and approved versions in SQLite, and exports Excel workbooks—all exposed over authenticated **MCP Streamable HTTP** and **REST tool wrappers**.

---

## Architecture & Endpoints

The MCP runtime (`app.mcp_api_main:app`, port `8000`) and the local Admin Dashboard (`app.admin_main:app`, port `8001`) share the same local SQLite database and document storage directory.

| Service / Route | Auth | Purpose |
| --- | --- | --- |
| `GET /` | Public | FeelIQ Technologies Timetable Analyzer landing page (`app/index.html`, assets at `/assets/*`). |
| `GET /mcp/docs` | Public | Interactive Swagger UI for exploring and testing the MCP REST tool wrappers. |
| `GET /openapi.json` | Public | OpenAPI 3.1 schema generated dynamically from the live FastMCP tool registry. |
| `GET /health` | Public | Reports MCP server readiness, Ollama connectivity, and configured model status. |
| `POST /mcp` | Bearer | Canonical **MCP Streamable HTTP** JSON-RPC endpoint (`tools/list`, `tools/call`). |
| `POST /mcp/tools/{tool_name}` | Bearer | REST wrapper for invoking any registered MCP tool with JSON arguments. |
| `GET /mcp/auth-check` | Bearer | Validates whether an `Authorization: Bearer <api-key>` token is active. |
| `http://localhost:8001/` | Admin login | Separate Admin Dashboard (`app.admin_main:app`) for managing API users, MCP API keys, and usage metrics. |

> **Note:** `/docs` and `/redoc` are disabled; Swagger UI is served at **`/mcp/docs`**.

---

## Technology Stack

- **MCP & API Server:** Python, FastAPI, official `mcp` SDK (FastMCP Streamable HTTP)
- **Web Frontend:** Zero-build responsive HTML/CSS/JS interfaces (`app/index.html` landing page and `app/admin_dashboard.html` admin control panel with accessible keyboard-navigable dropdowns)
- **Vision & OCR:** Local Ollama (`minicpm-v4.6:latest`), positioned PDF text via PyMuPDF (`pymupdf`), optional Tesseract OCR for scanned pages
- **Computer Vision:** OpenCV (`opencv-python-headless`) and NumPy for crop & grid geometry detection
- **Persistence:** SQLite (`timetable_analyzer.sqlite3`) with automatic numbered SQL migrations (`mcp-server/migrations/`)
- **Export:** Excel (`.xlsx`) generation via `openpyxl`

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
- MCP-API Swagger Docs: `http://localhost:8000/mcp/docs`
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

Or run either service directly from the repository root without activating the virtual environment:

```powershell
.\mcp-server\.venv\Scripts\python.exe -m uvicorn app.mcp_api_main:app --app-dir mcp-server --host 127.0.0.1 --port 8000
.\mcp-server\.venv\Scripts\python.exe -m uvicorn app.admin_main:app --app-dir mcp-server --host 127.0.0.1 --port 8001
```

Open `http://127.0.0.1:8001` (or `http://localhost:8001`) to sign in, create API users, and issue or revoke MCP API keys.

---

## Web Interfaces

- **Public Landing Page (`http://127.0.0.1:8000/`, `mcp-server/app/index.html`):** Responsive overview of the Timetable Analyzer MCP server across desktop, tablet, and mobile viewports, with direct navigation to Swagger documentation at `/mcp/docs`.
- **Admin Dashboard (`http://127.0.0.1:8001/`, `mcp-server/app/admin_dashboard.html`):** Responsive single-page control plane with 12-hour session authentication and four workspace views:
  - **Overview:** Active users/keys, 24-hour call and failure counters, hourly usage bar chart, top active keys, and latest activity.
  - **API users:** Search, create, suspend, and reactivate client accounts.
  - **MCP API keys:** Filter by status (`All statuses`, `Active`, `Revoked`) or keyword, generate keys with optional expiration (`30 days`, `90 days`, `1 year`, or never), test any key live against MCP authentication, and revoke keys.
  - **Activity:** Searchable audit trail of MCP tool invocations and admin changes with incremental pagination (`Load older events`) and password management (`Password`).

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

- Compose binds `mcp-api` (`8000`) and `admin-api` (`8001`) to `127.0.0.1` by default. To expose `mcp-api` on your local network, set `MCP_API_BIND_ADDRESS=0.0.0.0` in `.env` (place it behind an HTTPS reverse proxy before exposing on untrusted networks; keep `admin-api` local).
- Persistent data (SQLite DB, API key hashes, usage logs, rendered pages, crops, and PDFs) is stored in the `timetable-data` Docker volume.
- Drop PDFs into the root `mcp-inbox/` directory (mounted to `/inbox` inside `mcp-api`) to ingest them via `upload_pdf_from_inbox`.

---

## Connect an MCP Client

1. Open the Admin Dashboard at `http://localhost:8001`.
2. Create an API user and click **Generate key**. Copy the secret immediately (it is shown only once and stored hashed).
3. Configure your MCP client (Claude Desktop, Cursor, or any Streamable HTTP client) with the endpoint and Bearer header:

```json
{
  "mcpServers": {
    "timetable-analyzer": {
      "type": "streamable-http",
      "url": "http://localhost:8000/mcp",
      "headers": {
        "Authorization": "Bearer YOUR_API_KEY"
      }
    }
  }
}
```

### Calling Tools via REST Wrappers

Every MCP tool is also exposed as `POST /mcp/tools/<tool-name>` and documented interactively at `http://localhost:8000/mcp/docs`:

```powershell
curl.exe -X POST http://localhost:8000/mcp/tools/list_documents `
  -H "Authorization: Bearer YOUR_API_KEY" `
  -H "Content-Type: application/json" `
  -d "{}"
```

Verify an API key at any time:

```powershell
curl.exe http://localhost:8000/mcp/auth-check `
  -H "Authorization: Bearer YOUR_API_KEY"
```

---

## Available MCP Tools

| Tool | Purpose |
| --- | --- |
| `check_backend_status` | Check whether the server can reach Ollama and list installed models. |
| `upload_pdf` | Upload a base64-encoded PDF, store it, render pages, and detect timetable crop candidates. |
| `upload_pdf_from_inbox` | Store and process a PDF placed in `MCP_INBOX_DIR` (`mcp-inbox/`). |
| `preview_image` | Preview detected crop and grid structure on a base64 image or PDF without saving it. |
| `extract_image_or_pdf` | Run one-shot timetable extraction on a base64 image or PDF without saving the file. |
| `list_documents` | List stored PDF documents. |
| `list_timetables` | List saved timetable pages along with crop review and verification status. |
| `get_timetable` | Retrieve a saved timetable, source-page details, version history, and latest faculty extraction. |
| `get_page_image` | Return a saved `source` page or `crop` image as base64 PNG. |
| `set_manual_crop` | Save manual crop coordinates (`x`, `y`, `width`, `height`) and optional metadata when auto-crop needs adjustment. |
| `extract_timetable` | Run grid analysis and Ollama cell extraction on a saved page crop. |
| `analyze_faculty_table` | Analyze the full original source page for faculty names and abbreviations. |
| `save_timetable_corrections` | Save an edited timetable as a new corrected version (retaining the original AI extraction). |
| `approve_timetable` | Approve a reviewed timetable version (optionally supplying updated table/metadata). |
| `verify_faculty_extraction` | Mark the latest faculty extraction as `verified` or `needs_review`. |
| `export_timetable` | Export a validated timetable JSON payload to an Excel (`.xlsx`) workbook returned as base64. |

### Typical Workflow

1. Call `check_backend_status` to confirm Ollama and `minicpm-v4.6:latest` are ready.
2. Upload a timetable PDF via `upload_pdf` or `upload_pdf_from_inbox` -> receive `document_id`, `page_id`, `timetable_id`, and `crop_status`.
3. If `crop_status` is `review_required`, inspect the image via `get_page_image` and adjust via `set_manual_crop`.
4. Run `extract_timetable(timetable_id)` to extract the timetable matrix, then `analyze_faculty_table(timetable_id)` to extract faculty legends from the full page.
5. Review or edit via `save_timetable_corrections`, finalize with `approve_timetable` / `verify_faculty_extraction`, and export with `export_timetable`.

---

## Configuration

Settings for local runs are loaded from `mcp-server/.env` (see `mcp-server/.env.example`), and Docker Compose overrides from the root `.env` (see `.env.example`):

| Variable | Default | Purpose |
| --- | --- | --- |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Base URL of the local Ollama server. |
| `OLLAMA_MODEL` | `minicpm-v4.6:latest` | Ollama vision model used for timetable and faculty extraction. |
| `OLLAMA_TIMEOUT_SECONDS` | `180` | Request timeout (seconds) for Ollama inference calls. |
| `CORS_ALLOWED_ORIGINS` | unset | Comma-separated extra CORS origins (`localhost`/`127.0.0.1` allowed automatically). |
| `PDF_RENDER_DPI` | `200` | DPI used when rendering PDF pages to PNG. |
| `MAX_PDF_PAGES` | `100` | Maximum allowed pages per uploaded PDF. |
| `TIMETABLE_STORAGE_DIR` | `mcp-server/data` | Root directory for SQLite database, PDFs, rendered pages, and crops. |
| `MCP_INBOX_DIR` | `<storage>/inbox` | Directory read by `upload_pdf_from_inbox` (`/inbox` in Docker Compose). |
| `ADMIN_BOOTSTRAP_EMAIL` | unset | Initial administrator email for the Admin Dashboard. |
| `ADMIN_BOOTSTRAP_PASSWORD` | unset | Initial administrator password (minimum 12 characters). |

Docker Compose port and bind overrides (root `.env`, see `.env.example`):

| Variable | Default | Purpose |
| --- | --- | --- |
| `MCP_API_BIND_ADDRESS` | `127.0.0.1` | Host interface bound by `mcp-api` (`0.0.0.0` for LAN access). |
| `MCP_API_PORT` | `8000` | Host port mapped to `mcp-api`. |
| `ADMIN_PORT` | `8001` | Host port mapped to `admin-api` on `127.0.0.1`. |

Upload limits enforced by the server: **20 MB** max upload size and **40 megapixels** max decoded image size.

---

## Local Storage & Migrations

On startup, `initialize_database()` creates `timetable_analyzer.sqlite3` under `TIMETABLE_STORAGE_DIR` and applies numbered migrations from `mcp-server/migrations/` (`0001_document_timetable_store.sql`, `0002_admin_and_api_access.sql`).

```text
mcp-server/data/
├── timetable_analyzer.sqlite3
└── <document-id>/
    ├── original.pdf
    ├── pages/
    │   ├── page_0001.png
    │   └── page_0002.png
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
- **401 Unauthorized on `/mcp` or `/mcp/tools/*`:** Verify the `Authorization: Bearer <api-key>` header using `GET /mcp/auth-check` or the **Test key** action in the Admin Dashboard (`http://localhost:8001`).
- **Crop detection misses borderless/skewed grids:** OpenCV detection works best on ruled tables; use `set_manual_crop` to supply exact coordinates, keeping separate faculty legends outside the timetable crop.
- **Scanned PDFs:** Install Tesseract OCR and ensure `tesseract` is on `PATH` for OCR cues; without it, extraction relies on full-page vision and geometric cues.
- **Excel export:** Preserves cell text, dimensions, and merge geometry (`rowspan`/`colspan`), not the visual styling of the original PDF.
