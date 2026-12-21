# FeelIQ AI Core — Centralized Model Management & Intelligent Routing Design

**Date:** 2026-12-17  
**Status:** Draft for Review (Wave 1 Design)  
**Target Branch / Codebase:** `mcp-server` (FastAPI + PostgreSQL 18), `admin-web` (Next.js 15), `docker-compose.yml`

---

## 1. Intent & Why

Today, AI inference in FeelIQ is hardcoded inside [mcp-server/app/vision/ollama_client.py](../../../mcp-server/app/vision/ollama_client.py) and driven directly by `.env` flags (`USE_OLLAMA_MODEL`, `USE_GROQ_MODEL`, `USE_OPENROUTER_MODEL`) in [mcp-server/app/core/config.py](../../../mcp-server/app/core/config.py). Changing providers, switching models, inspecting errors, or tuning rate limits requires editing `.env` and recreating Docker containers.

**Goal:** Build an independent, modular **FeelIQ AI Core** (`app/ai/`) backed by PostgreSQL 18 and controlled from `admin-web` so FeelIQ supports multiple local and cloud providers, OpenRouter free-first `AUTO` / `MANUAL` routing, strict ZDR privacy & PII guardrails, spending caps, failure-aware fallback, and centralized cost/usage analytics—without ever putting provider-specific logic inside the document analyzer.

---

## 2. Goals, Non-Goals & Anti-Goals

### Goals (Wave 1)
- Replace per-provider `.env` enable switches with **two master category toggles**: `LOCAL_MODELS=true|false` and `CLOUD_MODELS=true|false`.
- Store all provider configurations, credentials (encrypted at rest), dynamic model catalogues, capabilities, routing profiles, guardrail rules, config versions, usage/cost logs, and failure logs in PostgreSQL 18 (`ai.*` schema).
- Support pluggable provider adapters via `httpx`:
  - **Local:** Ollama (native `/api/chat` & `/api/tags`), LM Studio (OpenAI-compatible `/v1`), vLLM (OpenAI-compatible `/v1`), Custom Local (configurable OpenAI-compatible endpoint).
  - **Cloud:** OpenRouter (OpenAI-compatible + `openrouter/free` → `openrouter/auto` free-first orchestration + `MANUAL` catalogue search + ZDR routing parameters), Google Gemini (native `generateContent` / `models`), Sarvam AI (native chat + specialized Document Parse adapter interface), OpenAI (OpenAI `/v1`), Groq (preserved existing adapter), Custom Cloud (configurable endpoint).
- Implement **Privacy, PII & Output Guardrails**: OpenRouter `provider: { data_collection: "deny", zdr: true }`, cached endpoint ZDR eligibility verification, task-aware PII filtering before external cloud transmission, spending limits, prompt-injection checks, and output JSON/grid validation.
- Expose full CRUD, connection testing, model catalogue refresh, wizard onboarding, config versioning/rollback, guardrail editing, and **AI Analytics** inside `admin-web` via `/admin/ai/*`.
- Refactor [processing.py](../../../mcp-server/app/documents/processing.py), [document_api.py](../../../mcp-server/app/documents/document_api.py), and `/health` / `check_backend_status` to call FeelIQ AI Core exclusively.

### Non-Goals (Deferred to Wave 2)
- Bundling heavy ML/OCR frameworks (`litellm`, `paddleocr`, `docling`) into `mcp-server/Dockerfile`. Wave 1 keeps the existing lightweight **PyMuPDF + OpenCV + optional Tesseract** document pipeline and uses `httpx` native adapters (`cryptography` is the only new Python dependency for AES-GCM/Fernet key encryption).
- Multi-tenant per-Studio-user billing or charging external Studio developers via Stripe (Wave 1 tracks admin/platform AI usage & estimated API costs).

### Anti-Goals (Must Never Happen)
- **No provider logic in `documents/` or `vision/`.** Document workflows request capabilities (e.g. `vision`, `table_extraction`, `document_parse`), never a hardcoded provider URL or payload format.
- **No silent local ↔ cloud boundary crossing.** If `CLOUD_MODELS=false`, local mode is enforced, or a profile specifies `local_only`, fallback must never route to cloud.
- **No privacy or budget bypass.** ZDR, no-training, PII redaction, and paid spending caps cannot be bypassed during retries or fallback.
- **No plaintext API keys in DB, logs, or API responses.**

---

## 3. Approaches Considered

| Approach | Summary | Trade-offs | Decision |
| --- | --- | --- | --- |
| **A. Two-Wave Lightweight Core (Chosen)** | Build Phases 1–10 using modular `httpx` adapters, `cryptography` (Fernet/AES-GCM), and existing PyMuPDF/OpenCV/Tesseract document extraction; defer `litellm`, `paddleocr`, and `docling` to Wave 2. | Fast Docker builds (~10s), small image footprint, full control over OpenRouter ZDR headers, Groq TPM pacing, and Sarvam specialized endpoints without `litellm` abstraction quirks. Slight extra adapter code per provider. | **Selected** |
| **B. Heavy Full Stack Immediately** | Install `litellm`, `paddleocr`, and `docling` inside `mcp-api` in Phase 1. | Adds several GBs to Docker images, slow cold builds, higher memory pressure alongside Ollama, and blocks progress until Sarvam/Docling production tuning is done. | Deferred to Wave 2 |

---

## 4. Constraints & Codebase Architecture Alignment

1. **Dual Backend Process Model (`mcp-api` vs `admin-api`):**
   - In [docker-compose.yml](../../../docker-compose.yml), `admin-api` (`:8001`) handles Admin Console mutations and `mcp-api` (`:8000`) executes document extraction and MCP tools as a separate container sharing PostgreSQL 18.
   - **Call:** Store an incrementing `config_version` integer in `ai.settings`. Both `mcp-api` and `admin-api` hold an in-memory registry/config cache keyed by `config_version` (checking `SELECT config_version FROM ai.settings` or TTL <= 5s), so edits in Admin Console propagate live to `mcp-api` with zero container restarts.
2. **Encryption Key at Rest (`AI_ENCRYPTION_KEY` / `MCP_KEY_PEPPER`):**
   - Encrypting provider API keys in `ai.providers` requires a deterministic symmetric secret across both `mcp-api` and `admin-api`.
   - **Call:** Derive a 32-byte Fernet key using `AI_ENCRYPTION_KEY` if set, otherwise HKDF-SHA256 from `MCP_KEY_PEPPER` (and if neither is set in local dev, fall back to a persisted secret file inside `TIMETABLE_STORAGE_DIR/.ai_master_key` shared via `/data`, warning clearly in `/admin/system-status`). Production deployments should set `AI_ENCRYPTION_KEY` or `MCP_KEY_PEPPER` in `.env`.
3. **Master Switches & Backward Compatibility:**
   - Master env vars in `config.py`, `.env`, and `docker-compose.yml`:
     - `LOCAL_MODELS=true|false` (defaults to `true` if unset)
     - `CLOUD_MODELS=true|false` (defaults to `false` if unset, or `true` if existing `.env` has cloud keys)
   - Legacy `USE_OLLAMA_MODEL` / `USE_GROQ_MODEL` / `USE_OPENROUTER_MODEL` env vars are deprecated in favor of DB records. **One-time seed on migration/startup:** If `ai.providers` is empty on first boot, seed DB provider records cleanly from existing `.env` configs (`ollama` local always eligible when `LOCAL_MODELS=true`; cloud `groq` / `openrouter` seeded with `zdr_attested = false, no_training_attested = false` so OpenRouter ZDR routing enforces live API ZDR and non-OpenRouter cloud providers display "Privacy Attestation Required" in Admin Console until confirmed or `require_zdr_for_cloud` is disabled).
4. **Docker Compose `LOCAL_MODELS=false` Behavior (Builder Call):**
   - Remove the hard `depends_on: ollama` from `mcp-api` in `docker-compose.yml` (keep `depends_on: postgres`).
   - Update `ollama-init` to read `LOCAL_MODELS` and exit `0` immediately when `LOCAL_MODELS=false`.
   - Move the NVIDIA GPU reservation block (`deploy.resources.reservations.devices`) to an optional `docker-compose.gpu.yml` override file so CPU-only and cloud-only VPS hosts start cleanly via `docker compose up -d`.

---

## 5. Backend Package Structure (`mcp-server/app/ai/`)

```text
mcp-server/app/ai/
├── __init__.py
├── core/
│   ├── router.py              # Task classification + local/cloud routing + capability/privacy match
│   ├── registry.py            # Cached DB-backed provider/model/config loader (version-aware)
│   ├── model_manager.py       # Dynamic model sync, capability enrichment, test & health actions
│   ├── capability_manager.py  # Required capability inference per TaskType
│   └── routing_policy.py      # Category eligibility, OpenRouter Auto free-first & budget policy
├── providers/
│   ├── base.py                # AIProvider ABC, StandardizedRequest/Response/Usage, ProviderError
│   ├── openai_compat.py       # Shared OpenAI-compatible HTTP client (timeouts, retries, headers)
│   ├── local/
│   │   ├── ollama.py          # Native Ollama (/api/chat, /api/tags, /api/show capabilities)
│   │   ├── lmstudio.py        # LM Studio OpenAI-compatible (/v1/models, /v1/chat/completions)
│   │   ├── vllm.py            # vLLM OpenAI-compatible
│   │   └── custom.py          # Custom Local OpenAI-compatible endpoint
│   └── cloud/
│       ├── openrouter.py      # OpenRouter Auto (free-first) + Manual + ZDR + /models pricing/privacy
│       ├── gemini.py          # Google Gemini REST API
│       ├── sarvam.py          # Sarvam Chat + specialized Document Parse / Vision adapter
│       ├── openai.py          # OpenAI API
│       ├── groq.py            # Groq API (TPM pacing, compressed batching)
│       └── custom.py          # Custom Cloud OpenAI-compatible endpoint
├── guardrails/
│   ├── input_guard.py         # Request bounds, payload validation, prompt-injection heuristics
│   ├── privacy_guard.py       # OpenRouter ZDR/no-training enforcement + ZDR cache + PII filtering
│   ├── cost_guard.py          # Daily/monthly & per-request budget gates before paid execution
│   ├── model_guard.py         # Category master switch, allowlist, and capability verification
│   └── output_guard.py        # JSON syntax, schema, table cell completeness, merged-cell checks
├── services/
│   ├── model_selection.py     # End-to-end execute(task_request) entrypoint for callers
│   ├── fallback_manager.py    # Centralized retry/backoff + capability/privacy-safe fallback loop
│   ├── document_ai.py         # High-level document operations (transcribe_cells, extract_page_legend, parse_document)
│   ├── usage_tracker.py       # Async-safe logging to ai.usage_logs, ai.cost_logs, ai.model_failures
│   └── crypto.py              # AES-Fernet encryption/decryption & masked key formatting (`sk-or-...8580`)
├── schemas/
│   ├── provider.py            # Pydantic models for providers, credentials, connection tests
│   ├── model.py               # Model catalogue & capability flags
│   └── routing.py             # Settings, guardrails, routing profiles, analytics responses
└── admin/
    └── routes.py              # FastAPI APIRouter (`/admin/ai/*`) included in app/admin/admin_main.py
```

---

## 6. Database Schema (`mcp-server/migrations/postgres/0004_ai_core_management.sql`)

All tables live inside a dedicated **`ai`** schema (matching `core`, `schedule`, `access`, `telemetry`, `platform`), with `created_by` / `updated_by` audit columns and server-role RLS policies:

1. **`ai.providers`**
   - `id` (`UUID PK`), `name` (`TEXT UNIQUE`), `provider_type` (`ollama|lmstudio|vllm|custom_local|openrouter|gemini|sarvam|openai|groq|custom_cloud`), `category` (`local|cloud`), `base_url` (`TEXT`), `encrypted_api_key` (`TEXT`, nullable for local), `key_hint` (`TEXT`, e.g., `...8580`), `selected_model` (`TEXT`), `extra_headers_json` (`JSONB`), `settings_json` (`JSONB` — holds OpenRouter `selection_mode: auto|manual`, `free_first`, `free_retries`, `paid_fallback`, `max_paid_cost_per_request`, `allow_training: false`, `zdr_required: true`, `data_collection: deny`), **`zdr_attested` (`BOOLEAN NOT NULL DEFAULT FALSE`), `no_training_attested` (`BOOLEAN NOT NULL DEFAULT FALSE`), `privacy_notes` (`TEXT`), `attested_by` (`TEXT`), `attested_at` (`TIMESTAMPTZ`)**, `is_active` (`BOOLEAN`), `is_default` (`BOOLEAN`), `priority` (`INTEGER`), `status` (`untested|connected|error|disabled`), `last_error` (`TEXT`), `last_tested_at` (`TIMESTAMPTZ`), `created_by`, `updated_by`, `created_at`, `updated_at`.
2. **`ai.models`**
   - `id` (`UUID PK`), `provider_id` (`UUID FK -> ai.providers ON DELETE CASCADE`), `model_id` (`TEXT`), `display_name` (`TEXT`), `capabilities_json` (`JSONB` — `{text, vision, pdf, json_output, function_calling, embeddings, reasoning, ocr}`), `context_length` (`INTEGER`), `pricing_json` (`JSONB` — `{prompt_per_1m, completion_per_1m, is_free}`), `zdr_eligible` (`BOOLEAN`), `privacy_checked_at` (`TIMESTAMPTZ`), `is_enabled` (`BOOLEAN`), `UNIQUE(provider_id, model_id)`.
3. **`ai.settings`** (singleton row `id = 1`)
   - `config_version` (`BIGINT DEFAULT 1`), `default_routing_mode` (`auto|local_only|cloud_only|local_first|cloud_first`), `default_timeout_seconds` (`INTEGER DEFAULT 120`), `monthly_budget_usd` (`NUMERIC(10,4)`), `daily_budget_usd` (`NUMERIC(10,4)`), `require_zdr_for_cloud` (`BOOLEAN DEFAULT TRUE`), `deny_training_providers` (`BOOLEAN DEFAULT TRUE`), `enable_pii_protection` (`BOOLEAN DEFAULT TRUE`), `updated_by`, `updated_at`.
4. **`ai.routing_profiles`**
   - Per-task-type routing overrides (`task_type`, `preferred_category`, `preferred_provider_id`, `preferred_model_id`, `allow_paid_fallback`, `max_retries`, `pii_mode` (`none|redact_sensitive|block_external`), `require_output_validation`, `is_active`).
5. **`ai.guardrails`**
   - Named guardrail policies across `system`, `ai`, and `output` scopes (`policy_key`, `scope`, `config_json`, `is_enabled`).
6. **`ai.usage_logs`**
   - `id` (`BIGINT IDENTITY PK`), `request_id` (`UUID`), `task_type`, `category_requested`, `provider_id` (`FK SET NULL`), `provider_type`, `requested_model`, `resolved_model` (`TEXT` — captures actual OpenRouter model that answered!), `resolved_upstream_provider` (`TEXT`), `is_free` (`BOOLEAN`), `fallback_used` (`BOOLEAN`), `attempts` (`INTEGER`), `input_tokens`, `output_tokens`, `latency_ms`, `success` (`BOOLEAN`), `error_code`, `error_message`, `privacy_verified` (`BOOLEAN`), `pii_redacted_count` (`INTEGER`), `document_id` (`UUID NULL`), `user_id` (`UUID NULL`), `created_at`.
7. **`ai.cost_logs`**
   - `id` (`BIGINT IDENTITY PK`), `usage_log_id` (`BIGINT FK -> ai.usage_logs`), `provider_id`, `model_id`, `estimated_cost_usd` (`NUMERIC(12,6)`), `reported_cost_usd` (`NUMERIC(12,6)`), `billing_period` (`TEXT` e.g. `2026-12`), `created_at`.
8. **`ai.model_failures`**
   - Rolling failure telemetry (`provider_id`, `model_id`, `task_type`, `failure_kind` (`unavailable|timeout|rate_limit|invalid_response|context_exceeded|unsupported_vision|privacy_rejected|budget_exceeded`), `error_summary`, `created_at`). Used by the router to deprioritize unhealthy models temporarily.
9. **`ai.audit_logs`** & **`ai.config_versions`**
   - Tracks every provider/settings/guardrail mutation plus full JSON snapshots (`version_number`, `snapshot_json`, `summary`, `created_by`, `created_at`) enabling one-click rollback in Admin Console (encrypted keys preserved by reference, never written into plain rollback summaries).

---

## 7. OpenRouter Integration (Phase 3)

### Mode A: `AUTO` (FeelIQ Free-First Orchestration)
Never relies blindly on `openrouter/auto` to stay free. Instead:
1. Read provider settings (`free_first: true`, `free_retries: 2`, `paid_fallback: true/false`, `max_paid_cost_per_request`, `timeout_seconds: 120`).
2. Attach OpenRouter privacy routing block on **every** inference payload:
   ```json
   { "provider": { "data_collection": "deny", "zdr": true } }
   ```
   and disable unnecessary thinking tokens where appropriate (`reasoning: { "enabled": false }`).
3. **Free Phase:** Send request to `openrouter/free` (with required capability hints / payload). Run **Output Guard** (JSON parse + schema + cell/table sanity checks).
   - If validation fails or temporary provider/rate-limit error occurs, retry up to `free_retries` (with exponential backoff or eligible cached free vision model).
   - **Strict ZDR rule:** If `openrouter/free` fails because no ZDR-compliant free endpoint exists ("no matching endpoints" / privacy restriction), classify the failure as **`privacy_rejected`** and **never** escalate silently to paid `openrouter/auto` merely to satisfy ZDR.
4. **Paid Fallback Gate:** Triggered **only** after all eligible local/free candidates fail or lack capability AND `paid_fallback == true`:
   - Re-check **Cost Guard** (daily/monthly budgets not exhausted + `max_paid_cost_per_request` respected via OpenRouter `provider.max_price` when supported + remaining balance check).
   - Re-check **Privacy Guard** (ZDR & `data_collection: deny` intact).
   - If any check fails -> return budget/privacy error cleanly; never silently downgrade privacy or ignore spend limits.
   - Otherwise execute `openrouter/auto`, run Output Guard, and log `resolved_model`, actual cost (`usage.cost` if returned by OpenRouter, else calculated from `ai.models.pricing_json`), and `is_free = false`.

### Mode B: `MANUAL`
- Admin searches dynamically synced `ai.models` (fetched from `GET https://openrouter.ai/api/v1/models` + OpenRouter endpoint privacy metadata) filtered by capability (`vision`, `json_output`, `zdr_eligible`) and saves `selected_model`.

---

## 8. Privacy, Guardrails & Router Flows (Phases 4–6)

### Cloud Provider Privacy Enforcement & Admin Attestation (`ai/guardrails/privacy_guard.py`)
- **OpenRouter:** Enforces live request-level `provider: { data_collection: "deny", zdr: true }` plus cached ZDR eligibility checks (`ai.models.zdr_eligible`).
- **Non-OpenRouter Cloud Providers (`groq`, `gemini`, `openai`, `sarvam`, `custom_cloud`):** Because these APIs do not expose dynamic per-endpoint ZDR verification, when `require_zdr_for_cloud` or `deny_training_providers` is enabled in `ai.settings`, `PrivacyGuard` permits routing to them **only** if an admin has explicitly attested `zdr_attested = true` and `no_training_attested = true` on that provider record in Admin Console.

### Task-Aware Hybrid PII Protection (`ai/guardrails/privacy_guard.py`)
- Before calling any `cloud` provider (skipped or configurable on strictly `local` models) when `pii_mode = redact_sensitive`:
  - **Text redaction:** Inspect prompt and `ocr_layout` text payloads for **emails**, **phone numbers**, **student roll/ID patterns**, and **national IDs/government numbers** (`[REDACTED_EMAIL]`, `[REDACTED_PHONE]`, `[REDACTED_ID]`).
  - **Visual bounding-box masking:** Using word bounding boxes from `ocr_layout` (or Tesseract cues when `ocr_layout` is absent), paint opaque redaction rectangles over temporary in-memory image copies wherever sensitive PII tokens appear **before** encoding images for cloud Vision LLMs (source `/data` images remain untouched).
  - **Task-specific minimization rule:** For `table_extraction` / `extract_page_legend`, redact contact numbers/emails/personal IDs while **preserving instructor/subject names** required for timetable extraction; allow admin to set strict `block_external` per routing profile.
  - Ensure uploaded document contents and API keys **never** appear in `ai.usage_logs`, `ai.model_failures`, or Python INFO/ERROR logs.

### Intelligent Router & Fallback (`ai/core/router.py`, `ai/services/fallback_manager.py`)
1. Classify request (`TaskType`: `text`, `vision`, `document`, `ocr`, `table_extraction`, `reasoning`, `embedding`, `classification`).
2. Derive required capabilities (`CapabilityManager`), load active routing profile & `ai.settings`.
3. Enforce master switches (`LOCAL_MODELS`, `CLOUD_MODELS`) and category lock (`local_only` / `cloud_only`).
4. **Global Free/Local-First Candidate Order (in `AUTO`):** Exhaust all eligible **local** providers (`Ollama` -> `LM Studio` -> `vLLM` -> `Custom Local`) and **free cloud** candidates (`openrouter/free` + attested free endpoints) **before** escalating to paid `openrouter/auto` or paid cloud models. Within tiers, score by capability match -> privacy/ZDR eligibility -> healthy failure history (`ai.model_failures`) -> admin priority -> latency.
5. Execute through `FallbackManager`:
   - Handles `unavailable`, `timeout`, `rate_limit`, `invalid_response`, `context_exceeded`, `unsupported_vision`, `privacy_rejected`, `budget_exceeded`.
   - **Invariant:** Every fallback candidate must pass `ModelGuard`, `PrivacyGuard`, and `CostGuard` before execution; `privacy_rejected` and `budget_exceeded` never trigger paid escalation.

---

## 9. Admin Panel Backend & UI (`admin-api` + `admin-web`)

### New Admin Routes (`mcp-server/app/ai/admin/routes.py` under `/admin/ai/*`)
- `GET /admin/ai/master-status` — live `LOCAL_MODELS` & `CLOUD_MODELS` env switches, active `config_version`, encryption status.
- `GET /admin/ai/providers`, `POST /admin/ai/providers`, `PATCH /admin/ai/providers/{id}`, `DELETE /admin/ai/providers/{id}`
- `POST /admin/ai/providers/{id}/test` & `POST /admin/ai/providers/probe` — pre-save connection test + model discovery wizard support.
- `POST /admin/ai/providers/{id}/refresh-models`, `GET /admin/ai/providers/{id}/models`
- `GET /admin/ai/settings`, `PUT /admin/ai/settings`, `GET /admin/ai/routing-profiles`, `PUT /admin/ai/routing-profiles/{task_type}`
- `GET /admin/ai/guardrails`, `PUT /admin/ai/guardrails`
- `GET /admin/ai/versions`, `POST /admin/ai/versions/{version}/rollback`
- `GET /admin/ai/analytics?window=24h|7d|30d` — totals (requests, local, cloud, free, paid, tokens, USD cost, failed, avg latency), breakdown by `resolved_model` & provider, and recent failure events.

### Admin Web UI (`admin-web/src/features/admin/`)
- **`AiManagementTab.tsx`** (sidebar nav: **AI Models** under Settings group):
  - Master category banner showing `LOCAL_MODELS` / `CLOUD_MODELS` active state.
  - **Local Models** & **Cloud Models** provider lists (Provider, Category, Status, Selected Model, Capabilities, Last Tested, Enable/Disable, Test, Refresh Models, Edit, Delete).
  - **Add Provider Wizard Modal:** Step 1 Category (`Local`/`Cloud`) → Step 2 Provider (`Ollama`, `LM Studio`, `vLLM`, `Custom Local`, `OpenRouter`, `Gemini`, `Sarvam AI`, `OpenAI`, `Groq`, `Custom Cloud`) → Step 3 Endpoint & Credentials → Step 4 Fetch Available Models → Step 5 Select Model (plus OpenRouter `AUTO` / `MANUAL` settings & ZDR checkboxes) → Step 6 Test Connection → Step 7 Save.
  - Sub-sections for **Routing & Fallback Profiles**, **Privacy & Guardrails**, and **Config History / Rollback**.
- **`AiAnalyticsTab.tsx`** (sidebar nav: **AI Analytics**):
  - KPI cards (`Total Requests`, `Local vs Cloud`, `Free vs Paid`, `Total Tokens`, `Estimated Cost USD`, `Failure Rate`, `Avg Latency`), resolved-model breakdown table, and failure log table.

---

## 10. Document Analyzer Integration (Phase 9)

- Keep [grid.py](../../../mcp-server/app/vision/grid.py), [crop.py](../../../mcp-server/app/vision/crop.py), [page_analysis.py](../../../mcp-server/app/vision/page_analysis.py), and [validation.py](../../../mcp-server/app/vision/validation.py) untouched for CV/PDF preprocessing and table geometry validation.
- Introduce `app/ai/services/document_ai.py` exposing:
  - `extract_cell_texts(image, cells, prefilled_texts=None)` -> routes batch/single vision OCR through FeelIQ AI Core (`task_type="table_extraction"`).
  - `extract_page_entities(image, ocr_layout)` -> routes whole-page legend extraction through AI Core (`task_type="document"`). When Sarvam Document Parse is selected, runs a **composite two-stage pipeline**: Stage 1 (`document`) extracts Markdown/layout via Sarvam Document Intelligence; Stage 2 (`text` + `json_output`) structures that layout into FeelIQ's `PAGE_EXTRACTION_SCHEMA` (`{faculty, subjects, relationships, page_details}`) and validates via `OutputGuard` (both stages linked under one `request_id` for `UsageTracker` & `CostGuard`). Otherwise uses an active Vision LLM directly.
  - `ai_backend_status()` -> returns active `LOCAL_MODELS`/`CLOUD_MODELS` state, configured default providers/models, and health checks for `/health` and `check_backend_status`.
- Retain [ollama_client.py](../../../mcp-server/app/vision/ollama_client.py) only as a thin deprecated shim (or remove direct provider calls once callers in `documents/processing.py`, `documents/document_api.py`, `api/main.py`, `mcp/mcp_api_main.py`, and `mcp/mcp_server.py` are updated).

---

## 11. Testing & Verification Strategy (Phase 10)

Automated tests under `mcp-server/tests/ai/`:
- **Provider tests:** Ollama, LM Studio, vLLM, OpenRouter, Gemini, Sarvam, OpenAI, Groq mocked `httpx` connection checks, model discovery, capability parsing, and encrypted DB round-trip (`ai.providers` never returns plaintext keys).
- **Routing & Fallback tests:** `LOCAL_MODELS=true, CLOUD_MODELS=false` blocks cloud fallback; `CLOUD_MODELS=true, LOCAL_MODELS=false` blocks local; `openrouter/free` retries (`2`x) -> Output Guard failure -> `openrouter/auto` paid fallback -> hard stop when daily/monthly/per-request budget reached; `ai.model_failures` cooldown switching.
- **Privacy & Guardrails tests:** OpenRouter requests always include `provider: { data_collection: "deny", zdr: true }`; ZDR-ineligible endpoints rejected; PII filter redacts email/phone/student-ID without stripping instructor names in `table_extraction`; logs never contain API keys or uploaded document contents.
- **Document pipeline integration tests:** Digital PDF, scanned PDF, timetable image, merged cells, empty cells, multi-page extraction calling `document_ai` with zero provider imports.
- **Admin UI & Typecheck:** `pytest`, `npx pyright`, `npm test`, `npm run typecheck`, `npm run build` in `admin-web`.

---

## 12. Decisions Left to Builder

- Exact Fernet/AES-GCM payload framing and `key_hint` formatting in `ai/services/crypto.py`.
- Exact SQL indexes and materialized/aggregate queries powering `/admin/ai/analytics`.
- Reusing existing `@feeliq/ui` modal, table, badge, and chart primitives inside `AiManagementTab.tsx` and `AiAnalyticsTab.tsx`.
- Specific Sarvam AI endpoint paths/parameters (`chat/completions` + `document-intelligence` / parse job polling) validated against Sarvam's documented REST API during Phase 1 implementation.
