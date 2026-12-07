# Timetable Analyzer

Timetable Analyzer is a local-first application for turning timetable PDFs into editable, reviewable timetable data. It keeps the source PDF and page images, detects timetable regions with OpenCV, reads cropped timetable cells with a local Ollama vision model, and lets you correct, approve, export, and inspect the resulting data.

Faculty information is analyzed as a separate step after timetable extraction. That analysis uses the full original page so the faculty legend is not lost when the timetable itself is cropped.

## Features

- Upload and retain the original PDF; render and store its pages individually.
- Automatically find likely timetable regions with OpenCV and flag uncertain crops for review.
- Adjust a crop manually when automatic detection misses part of the timetable or selects the wrong region.
- Extract the timetable from the cropped image with `minicpm-v4.6:latest` running locally in Ollama.
- Review and edit the timetable in a grid that preserves detected rows, columns, and merged cells.
- Keep the original AI extraction separate from corrected and approved timetable versions.
- Analyze the complete original source page for faculty names and abbreviations after extracting a timetable.
- Review faculty entries in a separate table, including source page, confidence, evidence, and verification status.
- See every distinct timetable-cell value and extracted teacher name below the timetable, then classify values with teacher and subject dropdowns.
- View, copy, or download JSON for the current editable timetable and for the latest faculty extraction.
- Export the timetable and its class details to an Excel workbook.
- Store documents, page images, crops, timetable versions, faculty extractions, and verification history locally in SQLite and the document storage folder.

## How extraction works

1. Enter any known class details. Class, stream, and section are supported, along with optional semester, academic session, and room information.
2. Upload a PDF. The app stores the original file and renders each page to an image. OpenCV looks for ruled table geometry and uses available positioned PDF text to help rank timetable crop candidates.
3. Select a page and check its crop. Low-confidence or incomplete detections require review. Adjust the crop coordinates if needed and apply the crop before continuing.
4. Extract the timetable. OpenCV analyzes grid geometry, including merged cells, and the configured local Ollama vision model reads the cropped cell images. The result opens in the editable timetable grid.
5. Correct cells and details. For a saved timetable, use **Save corrections** to create a corrected version or **Approve timetable** to create an approved version. The original AI version remains stored separately.
6. After a timetable is available, choose **Analyze faculty table**. MiniCPM-V analyzes the complete original page, with positioned PDF text or optional Tesseract OCR and line-layout cues as supporting information. Faculty results appear in their own table below the timetable. Re-run the analysis or mark its latest results as verified or needing review.
7. Review the distinct-values table. It combines values found in timetable cells with names extracted from the faculty table. Use the teacher and subject dropdowns to classify values; a value cannot be in both lists at once.
8. Use **View timetable JSON** to inspect, copy, or download the current editor data. Use the faculty section's **View JSON** option to inspect, copy, or download the latest faculty extraction. Excel export is available below the editor.

### What the JSON views contain

- **Timetable JSON** reflects the timetable currently displayed in the editor, along with its record type, timetable ID when available, source document and page when available, and verification status. It follows unsaved cell edits. Saving corrections or approving a timetable creates a stored version; the initial AI extraction is retained separately in the database.
- **Faculty JSON** reflects the latest full-page faculty extraction and includes its source page, model, prompt version, confidence, verification status, OCR source, and extracted faculty data.
- **Copy JSON** copies the formatted JSON to the clipboard. **Download JSON** creates a standalone `.json` file for sharing or inspection. These downloads are exports; the application stores its records in its local database.

The current faculty-only analysis produces faculty names and abbreviations. Teacher options include those extracted names and timetable values; subject options come from timetable values. These teacher/subject classifications are currently held in the open editor session and are not stored as a separate database record. Check values against the source before relying on them.

## Technology

- **Frontend:** Next.js 16, React 19, and TypeScript.
- **MCP API server:** FastAPI on Python with the official MCP SDK, OpenCV, PyMuPDF, and SQLite. The MCP server is the only application API used by the frontend.
- **Frontend MCP client:** Next.js and React connect directly to MCP Streamable HTTP with an API key in the `Authorization` header.
- **Vision model:** Ollama running the local `minicpm-v4.6:latest` model. No Sarvam AI integration is required.
- **OCR:** Embedded positioned text is used for digitally generated PDFs. Tesseract is an optional executable dependency for OCR of scanned pages.
- **Export:** Excel workbooks are generated with `openpyxl`.

## Requirements

- Windows PowerShell (commands below), or equivalent Python and Node.js environments.
- Python 3.10 or newer and `pip`.
- Node.js 20.9 or newer and npm.
- Docker Desktop with Docker Compose, if using the container setup below.
- Ollama installed and running locally, with the `minicpm-v4.6:latest` vision model available.
- Tesseract OCR on `PATH` for OCR support on scanned PDFs. The app can still send the page image and geometric layout cues to the model without Tesseract.

Download the model once:

```powershell
ollama pull minicpm-v4.6:latest
```

If Ollama does not start automatically with Windows, run `ollama serve` in a separate terminal. Keep it running while using the application.

## Run locally

### MCP API server

```powershell
cd mcp-server
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
uvicorn app.mcp_api_main:app --reload --port 8000
```

The authenticated MCP endpoint is `http://localhost:8000/mcp`. Its connection guide is `http://localhost:8000/mcp/docs`, the OpenAPI document is `http://localhost:8000/openapi.json` (Swagger UI at `http://localhost:8000/docs`), and the health endpoint is `http://localhost:8000/health`.

### Admin dashboard

For a direct local run, create `mcp-server/.env` from `mcp-server/.env.example` if it does not exist, then set `ADMIN_BOOTSTRAP_EMAIL` and a unique `ADMIN_BOOTSTRAP_PASSWORD` of at least 12 characters. In another terminal, start the admin service:

```powershell
cd mcp-server
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
# Edit .env and set ADMIN_BOOTSTRAP_PASSWORD before the first start.
.\.venv\Scripts\Activate.ps1
uvicorn app.admin_main:app --reload --host 127.0.0.1 --port 8001
```

Open `http://localhost:8001`. The admin page and its management API use this separate port. Here, “API users” are identities created for MCP clients; the existing timetable frontend has no sign-in accounts.

### Frontend

Open another terminal from the project root:

```powershell
cd frontend
npm ci
if (-not (Test-Path .env.local)) { Copy-Item .env.local.example .env.local }
npm run dev
```

Open `http://localhost:3000`. Paste an API key from the admin dashboard when prompted. The frontend sends it directly to the MCP API server and keeps it in the current browser session. To use another MCP URL, set `NEXT_PUBLIC_MCP_URL` in `frontend/.env.local` and restart Next.js.

## Run the application in Docker

Docker Desktop runs the MCP API server, frontend, and admin dashboard locally. The MCP API container connects to Ollama on Windows through Docker Desktop's `host.docker.internal` address. Start Ollama and make sure the configured model is installed before extracting timetables.

From the project root in PowerShell:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
# Edit .env and set a unique ADMIN_BOOTSTRAP_PASSWORD (at least 12 characters).
ollama pull minicpm-v4.6:latest
docker compose up --build -d
```

Open the frontend at `http://localhost:3000`, the MCP API at `http://localhost:8000/mcp`, its tool guide at `http://localhost:8000/mcp/docs`, and the separate admin dashboard at `http://localhost:8001`. The admin API and dashboard share port 8001. Without a configured bootstrap password, the dashboard shows setup instructions and sign-in remains disabled.

```powershell
docker compose logs -f mcp-api
docker compose logs -f admin-api
docker compose down
```

Compose publishes the MCP API on `127.0.0.1` by default, so it is reachable only from this Windows device. To allow MCP clients on your local network, set `MCP_API_BIND_ADDRESS=0.0.0.0` in the project `.env` and restart Compose; the admin dashboard and frontend remain on `127.0.0.1`. The named `timetable-data` volume keeps users, key hashes, usage logs, the SQLite database, and saved PDFs across restarts. Put PDFs in the project-root `mcp-inbox` folder to make them available to the MCP `upload_pdf_from_inbox` tool. Alternatively, call `upload_pdf` and pass the PDF as base64.

To change the local ports, set `MCP_API_PORT`, `ADMIN_PORT`, or `FRONTEND_PORT` before starting Compose, for example `$env:MCP_API_PORT = "8100"`. If Ollama uses a different address or model, set `OLLAMA_BASE_URL` or `OLLAMA_MODEL` in the same PowerShell session before running Compose.

## Connect an MCP client

The server uses MCP Streamable HTTP. The MCP tool guide is available at `http://localhost:8000/mcp/docs`. In an MCP client that supports this transport, add the endpoint `http://localhost:8000/mcp` and the header `Authorization: Bearer <your-api-key>` as separate settings; do not put the key in the URL. Generate a key in the admin dashboard at `http://localhost:8001`: create an API user, then choose **Generate key**. The full secret is displayed once. The dashboard's **Test key** option checks whether a key is currently accepted. If you lose a key, revoke it and create a replacement.

If `MCP_API_PORT` is changed, use that port for the MCP URL and tool guide. On this Windows device, use `http://localhost:<port>/mcp`; from another device on the same network after enabling LAN binding, use `http://<windows-lan-ip>:<port>/mcp`. Client configuration screens use different formats, but the endpoint URL and `Authorization: Bearer <your-api-key>` header are the same. The API key travels over HTTP, so configure an HTTPS reverse proxy before allowing connections over an untrusted network. The admin dashboard remains local to this Windows device.

The dashboard can create or suspend API users, issue expiring keys, revoke keys immediately, and review hourly usage, per-key totals, failed calls, and recent MCP/admin activity. Suspending a user revokes its active keys; create new keys if you later reactivate that user. Activity records contain the API user, key prefix, tool name, result, duration, and timestamp. Tool arguments, PDFs, and timetable contents are not stored in the activity log.

Available tools cover the saved-document workflow:

| Tool | Purpose |
| --- | --- |
| `check_backend_status` | Check whether Ollama is reachable and list installed models. |
| `upload_pdf` | Send a PDF as base64, store it, render pages, and detect crop candidates. |
| `upload_pdf_from_inbox` | Store and process a PDF placed in the local `mcp-inbox` folder. |
| `extract_image_or_pdf` | Run one-shot image/PDF extraction without saving the source document. |
| `preview_image` | Preview an image or PDF crop without saving the file. |
| `list_documents`, `list_timetables`, `get_timetable` | Inspect stored PDFs, timetable pages, source details, and versions. |
| `get_page_image` | Load a saved source page or crop image for the frontend. |
| `set_manual_crop` | Save a reviewed crop when automatic detection needs help. |
| `extract_timetable` | Run the existing grid and Ollama extraction pipeline on a saved crop. |
| `analyze_faculty_table` | Analyze the full original page for faculty names and abbreviations. |
| `save_timetable_corrections`, `approve_timetable` | Save edited data or approve a reviewed version. |
| `verify_faculty_extraction` | Mark the latest faculty extraction verified or needing review. |
| `export_timetable` | Return an Excel workbook for the current timetable. |

Upload results include page and timetable IDs plus each page's crop status. If a crop needs review, inspect the page in the frontend, adjust it there or call `set_manual_crop`, then run `extract_timetable`. MCP tools reuse the existing extraction and faculty-analysis logic and write to the same local database used by the frontend.

## Configuration

MCP API server settings are read from `mcp-server/.env`:

| Variable | Default | Purpose |
| --- | --- | --- |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Base URL of the local Ollama server. |
| `OLLAMA_MODEL` | `minicpm-v4.6:latest` | Model used for timetable and faculty extraction. |
| `OLLAMA_TIMEOUT_SECONDS` | `180` | Request timeout for model calls. |
| `FRONTEND_ORIGIN` | `http://localhost:3000` | Allowed frontend origin; multiple origins can be comma-separated. |
| `PDF_RENDER_DPI` | `200` | Resolution used to render PDF pages. |
| `MAX_PDF_PAGES` | `100` | Maximum number of pages in an uploaded PDF. |
| `TIMETABLE_STORAGE_DIR` | `mcp-server/data` | Directory for the SQLite database and saved document files. |
| `MCP_INBOX_DIR` | `<storage directory>/inbox` | Directory read by `upload_pdf_from_inbox`. In Docker Compose this is `/inbox`, mounted from the project-root `mcp-inbox` folder. |
| `ADMIN_BOOTSTRAP_EMAIL` | unset | Email for the first local administrator. Set in the project-root `.env` for Docker Compose, or `mcp-server/.env` when running services directly. |
| `ADMIN_BOOTSTRAP_PASSWORD` | unset | Password for the first administrator. Must contain at least 12 characters. It is used only to create the first admin; change it later from the dashboard. |

Frontend settings are read from `frontend/.env.local`:

| Variable | Default | Purpose |
| --- | --- | --- |
| `NEXT_PUBLIC_MCP_URL` | `http://localhost:8000/mcp` | Streamable HTTP endpoint used by the frontend MCP client. |

The MCP API limits uploads to 20 MB and decoded images to 40 megapixels. Increase storage capacity or adjust deployment settings in the MCP server configuration if your documents need more space or have more pages.

## Local storage and data versions

The default storage directory is `mcp-server/data/`. Set `TIMETABLE_STORAGE_DIR` to move it elsewhere. A document folder contains the retained PDF, rendered page images, and timetable crops. SQLite stores document/page provenance, crop coordinates and confidence, timetable metadata, versioned timetable JSON, page-level faculty extractions, and verification history.

The database is initialized when the MCP API server starts, and numbered SQL migrations under `mcp-server/migrations/` are applied automatically. The first migration is `0001_document_timetable_store.sql`.

Typical layout:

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

Each timetable version records whether it came from the original AI extraction, a correction, or approval. Faculty extraction records keep their own model, prompt version, OCR/layout source, confidence, and verification status. The source PDF and page number remain linked to both kinds of extraction.

The normal runtime exposes the authenticated MCP API instead of a browser-facing REST backend. The frontend asks for an API key and sends it with every MCP request; it stores the key only in the current browser session. The admin dashboard uses a separate password and manages MCP keys. Keep the storage directory on a trusted computer and back it up if the extracted records matter.

## MCP API documentation

Open `http://localhost:8000/mcp/docs` for the MCP server dashboard: a light, single-page overview of server status, the live tool catalog, connection instructions, and the API reference. The MCP endpoint is `http://localhost:8000/mcp`; the frontend connects to it using Streamable HTTP and an API key. The dashboard is public, while tool requests require `Authorization: Bearer <api-key>`.

For OpenAPI clients, `http://localhost:8000/openapi.json` returns an OpenAPI 3.1 document generated from the live MCP tool registry, and `http://localhost:8000/docs` opens Swagger UI. Each tool appears as `POST /mcp/tools/<tool-name>`; these are REST wrappers that execute the same tool with the same Bearer key, so the document works in Postman, Insomnia, or other OpenAPI tooling. The canonical MCP interface remains `POST /mcp` with JSON-RPC `tools/list` and `tools/call`.

The dashboard also includes a key check: paste an API key and verify it with `GET /mcp/auth-check`. The key is used only for that request and is not stored by the page. To invoke tools interactively, use Swagger UI at `http://localhost:8000/docs` and authorize with the same Bearer key.

Use the admin dashboard at `http://localhost:8001` to create an API user, generate a key, test a key, or revoke an exposed key. The frontend prompts for a key and does not call the previous REST routes.

The old REST handlers remain in the source package because the MCP tools reuse their processing functions, but they are not started by the Docker or local run instructions. Run `app.mcp_api_main:app` for the MCP-only application runtime.

## Development checks

From `mcp-server/`:

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest
```

From `frontend/`:

```powershell
npm run typecheck
npm run build
```

## Troubleshooting

- **Ollama is unavailable:** Check that Ollama is running, `OLLAMA_BASE_URL` is correct, and `ollama list` shows `minicpm-v4.6:latest`. Check `http://localhost:8000/health` after starting the MCP API server.
- **Model missing or different:** Run `ollama pull minicpm-v4.6:latest`, or set `OLLAMA_MODEL` to the exact installed vision-model tag and restart the MCP API server.
- **Model response cannot be read:** Check the MCP API terminal for the extraction error. Confirm the selected Ollama model supports image input and that the configured model name is correct. A larger or unusually dense source image may require a reviewed crop or another extraction attempt.
- **Crop is wrong or needs review:** Select the source page, adjust the crop to include only the timetable, and apply it before extracting. Do not include a separate faculty legend in the timetable crop; faculty analysis reads the full source page later.
- **Faculty table is empty or incomplete:** Confirm timetable extraction has completed, then run **Analyze faculty table**. For scanned PDFs, install Tesseract and make sure `tesseract` is available on `PATH`. Review the source page and mark uncertain entries as needing review.
- **Frontend cannot reach the API:** Confirm the MCP API server is running on port 8000, the key is active, and `NEXT_PUBLIC_MCP_URL` points to `/mcp`. Restart Next.js after changing `.env.local`.

## Known limitations

- The primary upload flow is designed for PDFs; MCP tools also provide one-shot image/PDF preview and extraction.
- PDFs are limited to 100 pages and uploads to 20 MB by default.
- Automatic crop detection works best with ruled timetable grids. Borderless, faint, skewed, or heavily decorated layouts may need manual crop adjustment.
- Scanned-page OCR depends on the separate Tesseract executable. Without it, full-page vision and geometric cues remain available, but text-based OCR support is not.
- Extraction confidence is a review aid and is not calibrated. Check names, abbreviations, and cell text against the source before relying on them.
- The faculty step extracts faculty names and abbreviations from the page; it does not currently establish faculty-to-subject relationships automatically. Use the teacher and subject classification controls to review extracted values.
- Excel export preserves cell text and merge geometry, not the visual styling of the original PDF.
