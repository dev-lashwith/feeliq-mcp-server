# FeelIQ AI Core — Centralized Model Management & Intelligent Routing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a centralized, PostgreSQL-backed **FeelIQ AI Core** (`app/ai/`) replacing `.env`-hardcoded vision calls with master category switches (`LOCAL_MODELS`, `CLOUD_MODELS`), modular local/cloud `httpx` adapters, OpenRouter free-first `AUTO`/`MANUAL` orchestration, ZDR & hybrid PII guardrails, fallback/cost controls, Admin Console **AI Model Management** & **AI Analytics** UIs, and decoupled document intelligence integration.

**Architecture:** `mcp-server/app/ai/` separates provider adapters (`providers/local/*`, `providers/cloud/*`), DB-backed registry/router (`core/*`), policy/PII/output enforcement (`guardrails/*`), and composite execution/tracking (`services/*`), backed by a dedicated PostgreSQL 18 `ai` schema (`0004_ai_core_management.sql`). `admin-api` exposes `/admin/ai/*` for `admin-web` (`AiManagementTab`, `AiAnalyticsTab`), incrementing `ai.settings.config_version` so the separate `mcp-api` container reloads active configs automatically without restarts.

**Tech Stack:** Python 3.12+ (FastAPI, Pydantic v2, `httpx`, `cryptography` Fernet, `psycopg[binary,pool]`, `opencv-python-headless`, `numpy`), PostgreSQL 18, Next.js 15 App Router / React 19 / TypeScript (`admin-web`, `@feeliq/ui`), Docker Compose.

**Spec:** `docs/superpowers/specs/2026-12-17-feeliq-ai-core-design.md`

## Global Constraints

- Wave 1 only: add `cryptography>=43.0,<46.0` to `mcp-server/requirements.txt`; do **not** add `litellm`, `paddleocr`, or `docling`.
- Only two master AI category switches in env: `LOCAL_MODELS` and `CLOUD_MODELS` (plus `AI_ENCRYPTION_KEY` / fallback `MCP_KEY_PEPPER` for credential encryption). Individual providers live strictly in `ai.providers` (no new per-provider `.env` enable/disable flags).
- No plaintext API keys in DB columns, server logs, or API responses (always encrypt via `ai/services/crypto.py`, expose only `key_hint`).
- Never leak uploaded document text or PII into `ai.usage_logs`, `ai.model_failures`, or Python application logs.
- Never silently cross `local` <-> `cloud`, never bypass ZDR/no-training attestation, and never exceed daily/monthly/per-request budgets during fallback.
- Separate `mcp-api` (`:8000`) and `admin-api` (`:8001`) processes stay synchronized via `ai.settings.config_version`.
- No provider-specific imports in `app/documents/` or `app/vision/` (except backwards-compatible shim re-exports in `ollama_client.py` if needed for existing tests).

## Review Focus

1. **Dual-process cache staleness (`admin-api` mutates DB, `mcp-api` runs tools):** Changing a provider or guardrail in Admin must take effect on `mcp-api` immediately via `config_version` check -> verified in Task 2 (`tests/ai/test_registry_and_seeding.py`).
2. **Non-OpenRouter cloud providers under `require_zdr_for_cloud=true` (including `.env`-seeded Groq):** Legacy seeded Groq starts with `zdr_attested=false` and must be blocked when `require_zdr_for_cloud=true` until attested or toggled off -> verified in Task 2 & Task 5 (`tests/ai/test_guardrails.py`).
3. **`openrouter/free` failing with "no matching ZDR endpoints" vs generic rate limit:** `privacy_rejected` must NOT escalate silently to paid `openrouter/auto`, whereas a transient failure after `free_retries` MAY escalate only if `paid_fallback=true` and `CostGuard` allows -> verified in Task 6 (`tests/ai/test_router_and_fallback.py`).
4. **Hybrid PII masking on images must not wipe instructor/subject names in `table_extraction`:** Emails/phones/IDs are masked on text AND pixel bboxes of temp image copies, while names remain readable -> verified in Task 5 (`tests/ai/test_guardrails.py`).
5. **Composite Sarvam `document_parse` -> structuring LLM budget & rollback safety:** A two-stage request shares one `request_id` in `ai.usage_logs` and respects `CostGuard` before Stage 2; `ai.config_versions` rollback must restore settings/profiles without blanking `encrypted_api_key` -> verified in Task 7 (`tests/ai/test_document_ai.py`) & Task 8 (`tests/ai/test_admin_ai_api.py`).

---

### Task 1: Master Config, `cryptography`, PostgreSQL `ai` Schema & Secret Encryption

**Files:**
- Modify: `mcp-server/requirements.txt:1-11`
- Modify: `mcp-server/app/core/config.py:17-62`
- Create: `mcp-server/migrations/postgres/0004_ai_core_management.sql`
- Create: `mcp-server/app/ai/__init__.py`
- Create: `mcp-server/app/ai/schemas/__init__.py`
- Create: `mcp-server/app/ai/schemas/provider.py`
- Create: `mcp-server/app/ai/schemas/model.py`
- Create: `mcp-server/app/ai/schemas/routing.py`
- Create: `mcp-server/app/ai/services/__init__.py`
- Create: `mcp-server/app/ai/services/crypto.py`
- Test: `mcp-server/tests/ai/test_schema_and_crypto.py`

**Interfaces:**
- Produces (`app/core/config.py`): `LOCAL_MODELS: bool`, `CLOUD_MODELS: bool`, `AI_ENCRYPTION_KEY: str` (retaining legacy `USE_OLLAMA_MODEL` / `USE_GROQ_MODEL` / `USE_OPENROUTER_MODEL` values only as legacy seed inputs).
- Produces (`app/ai/services/crypto.py`):
  - `encrypt_secret(plaintext: str) -> str`
  - `decrypt_secret(ciphertext: str) -> str`
  - `mask_secret_hint(secret: str) -> str` (e.g. `"...8580"` or `""` when empty)
- Produces (`app/ai/schemas/`): Pydantic v2 models (`ProviderCreate`, `ProviderUpdate`, `ProviderProbeRequest`, `ProviderSummary`, `ModelSummary`, `AISettingsPayload`, `RoutingProfilePayload`, `GuardrailPayload`, `AIAnalyticsResponse`).

- [ ] **Step 1: Add `cryptography>=43.0,<46.0` to `mcp-server/requirements.txt` and install in `.venv`**

Run: `mcp-server\.venv\Scripts\python.exe -m pip install "cryptography>=43.0,<46.0"`
Expected: `cryptography` installs cleanly.

- [ ] **Step 2: Write the failing tests in `mcp-server/tests/ai/test_schema_and_crypto.py`**

Assert:
- `0004_ai_core_management.sql` creates `ai` schema and all 10 tables (`providers`, `models`, `settings`, `routing_profiles`, `guardrails`, `usage_logs`, `cost_logs`, `model_failures`, `audit_logs`, `config_versions`), singleton `ai.settings` row (`id=1`, `config_version=1`), default `ai.guardrails` (`system`, `ai`, `output`), default `ai.routing_profiles`, and forces RLS (`relforcerowsecurity = true`).
- `encrypt_secret("sk-or-v1-secret1234")` produces non-plaintext ciphertext != input; `decrypt_secret(...)` returns `"sk-or-v1-secret1234"`; works with explicit `AI_ENCRYPTION_KEY`, with derived `MCP_KEY_PEPPER`, and with persisted `STORAGE_ROOT/.ai_master_key`; `mask_secret_hint("sk-or-v1-secret1234") == "...1234"`.

- [ ] **Step 3: Run test to verify it fails**

Run: `Set-Location mcp-server; .\.venv\Scripts\python.exe -m pytest tests/ai/test_schema_and_crypto.py -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'app.ai'`).

- [ ] **Step 4: Implement `0004_ai_core_management.sql`, `config.py` switches, `ai/schemas/*`, and `ai/services/crypto.py`**

Write SQL idempotently with `created_by`/`updated_by` and `server_role_access` RLS matching `0001_feeliq_studio_platform.sql`. Write `crypto.py` using HKDF-SHA256 -> URL-safe base64 Fernet key (`AI_ENCRYPTION_KEY` -> `MCP_KEY_PEPPER` -> `STORAGE_ROOT/.ai_master_key`).

- [ ] **Step 5: Run tests to verify pass**

Run: `Set-Location mcp-server; .\.venv\Scripts\python.exe -m pytest tests/ai/test_schema_and_crypto.py -v`
Expected: PASS.

---

### Task 2: Provider Base Protocol, Registry, Versioning & Legacy `.env` Seeding

**Files:**
- Create: `mcp-server/app/ai/providers/__init__.py`
- Create: `mcp-server/app/ai/providers/base.py`
- Create: `mcp-server/app/ai/providers/openai_compat.py`
- Create: `mcp-server/app/ai/core/__init__.py`
- Create: `mcp-server/app/ai/core/registry.py`
- Test: `mcp-server/tests/ai/test_registry_and_seeding.py`

**Interfaces:**
- Produces (`app/ai/providers/base.py`):
  - `TaskType = Literal["text", "vision", "document", "ocr", "table_extraction", "reasoning", "embedding", "classification"]`
  - `FailureKind = Literal["unavailable", "timeout", "rate_limit", "invalid_response", "context_exceeded", "unsupported_vision", "privacy_rejected", "budget_exceeded", "auth_error", "unknown"]`
  - `ProviderError(RuntimeError)` with `.failure_kind`, `.provider_type`, `.status_code`, `.retry_after_seconds`
  - `StandardizedRequest`, `StandardizedResponse`, `ProviderUsage`, `ModelDescriptor`, `ConnectionTestResult`
  - `AIProvider` ABC (`provider_type`, `category`, `supports_task`, `test_connection`, `list_models`, `get_capabilities`, `infer`, `parse_document`)
- Produces (`app/ai/core/registry.py`):
  - `AIRegistry.get_snapshot(force_refresh: bool = False) -> RegistrySnapshot` (checks `SELECT config_version FROM ai.settings WHERE id = 1` when TTL > 2s or refreshes automatically on version mismatch)
  - `seed_legacy_providers_from_env() -> None`
  - `bump_config_version(connection, actor: str, summary: str) -> int`
  - `rollback_to_version(version_number: int, actor: str) -> int`

- [ ] **Step 1: Write failing tests in `mcp-server/tests/ai/test_registry_and_seeding.py`**

Assert:
- Dual-process version reload: incrementing `ai.settings.config_version` directly in SQL causes `AIRegistry().get_snapshot()` to reload fresh providers without `force_refresh=True`.
- Legacy `.env` seeding creates `ollama` (`local`) and `groq`/`openrouter` (`cloud`, `zdr_attested=False`, `no_training_attested=False`) only when `ai.providers` is empty; re-running is a no-op.
- `rollback_to_version` restores provider settings, `is_active`, `selected_model`, `ai.settings`, and `ai.routing_profiles` while keeping existing `encrypted_api_key` intact.

- [ ] **Step 2: Run test to verify it fails**

Run: `Set-Location mcp-server; .\.venv\Scripts\python.exe -m pytest tests/ai/test_registry_and_seeding.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement `providers/base.py`, `providers/openai_compat.py`, and `core/registry.py`**

Shared `openai_compat.py` encapsulates header construction, `httpx.Client` pooling/timeouts, error status normalization (`401/403 -> auth_error`, `402 -> budget_exceeded`, `429 -> rate_limit`, timeout -> `timeout`), OpenAI vision `image_url` payloads, and `/models` parsing.

- [ ] **Step 4: Run tests to verify pass**

Run: `Set-Location mcp-server; .\.venv\Scripts\python.exe -m pytest tests/ai/test_registry_and_seeding.py -v`
Expected: PASS.

---

### Task 3: Local Provider Adapters (`ollama`, `lmstudio`, `vllm`, `custom`)

**Files:**
- Create: `mcp-server/app/ai/providers/local/__init__.py`
- Create: `mcp-server/app/ai/providers/local/ollama.py`
- Create: `mcp-server/app/ai/providers/local/lmstudio.py`
- Create: `mcp-server/app/ai/providers/local/vllm.py`
- Create: `mcp-server/app/ai/providers/local/custom.py`
- Test: `mcp-server/tests/ai/test_local_providers.py`

**Interfaces:**
- Produces (`app/ai/providers/local/*.py`): `OllamaProvider`, `LMStudioProvider`, `VLLMProvider`, `CustomLocalProvider` implementing `AIProvider`.

- [ ] **Step 1: Write failing tests in `mcp-server/tests/ai/test_local_providers.py`**

Using `httpx.MockTransport`, test each local adapter for:
- `test_connection()` success and unreachable `ProviderError(failure_kind="unavailable")`.
- `list_models()` capability detection (Ollama `/api/tags` + `/api/show` vision capability check; LM Studio/vLLM/Custom `/v1/models`).
- `infer()` for text + vision image inputs returning `StandardizedResponse` with stripped `<think>...</think>` blocks and token usage (`prompt_eval_count`/`eval_count` for Ollama; `usage` for OpenAI-compatible).

- [ ] **Step 2: Run test to verify it fails**

Run: `Set-Location mcp-server; .\.venv\Scripts\python.exe -m pytest tests/ai/test_local_providers.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement local provider adapters**

Keep LM Studio, vLLM, and Custom Local thin subclasses over `OpenAICompatibleAdapter` with provider-specific default URLs and error hints; implement native `/api/tags`, `/api/show`, `/api/chat`, and `/api/embeddings` in `OllamaProvider`.

- [ ] **Step 4: Run tests to verify pass**

Run: `Set-Location mcp-server; .\.venv\Scripts\python.exe -m pytest tests/ai/test_local_providers.py -v`
Expected: PASS.

---

### Task 4: Cloud Provider Adapters (`openrouter`, `gemini`, `sarvam`, `openai`, `groq`, `custom`)

**Files:**
- Create: `mcp-server/app/ai/providers/cloud/__init__.py`
- Create: `mcp-server/app/ai/providers/cloud/openrouter.py`
- Create: `mcp-server/app/ai/providers/cloud/gemini.py`
- Create: `mcp-server/app/ai/providers/cloud/sarvam.py`
- Create: `mcp-server/app/ai/providers/cloud/openai.py`
- Create: `mcp-server/app/ai/providers/cloud/groq.py`
- Create: `mcp-server/app/ai/providers/cloud/custom.py`
- Create: `mcp-server/app/ai/providers/factory.py`
- Test: `mcp-server/tests/ai/test_cloud_providers.py`

**Interfaces:**
- Produces (`app/ai/providers/factory.py`): `build_provider(record: ProviderRecord, decrypted_key: str) -> AIProvider`
- Produces (`app/ai/providers/cloud/openrouter.py`): `OpenRouterProvider` (`list_models()` parses `/models` pricing, input modalities, supported parameters, and endpoint ZDR check; `infer()` attaches `provider: {"data_collection": "deny", "zdr": True}` when ZDR enforced, `max_price` when configured, `reasoning: {"enabled": False}`, `finish_reason=length` retry, and captures `resolved_model` + `reported_cost_usd`).
- Produces (`app/ai/providers/cloud/sarvam.py`): `SarvamProvider` implementing both `infer()` (`/v1/chat/completions`) and `parse_document()` (Sarvam Document Intelligence job upload/poll/output).

- [ ] **Step 1: Write failing tests in `mcp-server/tests/ai/test_cloud_providers.py`**

Using `httpx.MockTransport`, assert:
- `OpenRouterProvider`: `/models` extracts `is_free`, pricing, `vision` & `json_output` capabilities; `infer()` includes `provider: {"data_collection": "deny", "zdr": True}` and `HTTP-Referer`/`X-Title`; "no matching endpoints" maps to `FailureKind="privacy_rejected"`; captures `response.json()["model"]` as `resolved_model`.
- `GeminiProvider`: `/v1beta/models` + `:generateContent` with `inlineData` image and `responseMimeType: "application/json"`.
- `SarvamProvider`: `/v1/chat/completions` and `parse_document()` Document Intelligence job flow returning normalized markdown/text blocks.
- `GroqProvider`: preserves per-process `_groq_call_lock`, TPM pacing (`x-ratelimit-remaining-tokens` / `x-ratelimit-reset-tokens`), and `429` retry floor.
- `OpenAIProvider` & `CustomCloudProvider`: `/v1/models` and `/v1/chat/completions`.

- [ ] **Step 2: Run test to verify it fails**

Run: `Set-Location mcp-server; .\.venv\Scripts\python.exe -m pytest tests/ai/test_cloud_providers.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement all cloud provider adapters and `providers/factory.py`**

- [ ] **Step 4: Run tests to verify pass**

Run: `Set-Location mcp-server; .\.venv\Scripts\python.exe -m pytest tests/ai/test_cloud_providers.py -v`
Expected: PASS.

---

### Task 5: Guardrails Suite (`input`, `privacy` ZDR + Hybrid PII, `cost`, `model`, `output`)

**Files:**
- Create: `mcp-server/app/ai/guardrails/__init__.py`
- Create: `mcp-server/app/ai/guardrails/input_guard.py`
- Create: `mcp-server/app/ai/guardrails/privacy_guard.py`
- Create: `mcp-server/app/ai/guardrails/cost_guard.py`
- Create: `mcp-server/app/ai/guardrails/model_guard.py`
- Create: `mcp-server/app/ai/guardrails/output_guard.py`
- Test: `mcp-server/tests/ai/test_guardrails.py`

**Interfaces:**
- Produces:
  - `InputGuard.validate(request: StandardizedRequest, settings: SnapshotGuardrails) -> None`
  - `ModelGuard.assert_eligible(provider: ProviderRecord, model: ModelRecord | None, task_type: TaskType, snapshot: RegistrySnapshot, category_lock: Literal["any", "local_only", "cloud_only"] = "any") -> None`
  - `PrivacyGuard.assert_provider_privacy(provider: ProviderRecord, model: ModelRecord | None, settings: AISettingsRecord) -> None`
  - `PrivacyGuard.sanitize_for_provider(request: StandardizedRequest, provider: ProviderRecord, pii_mode: str) -> tuple[StandardizedRequest, int]` (redacts emails/phones/IDs in prompt + `ocr_layout` AND paints opaque masks over matching `ocr_layout` word bboxes on temporary in-memory `images`, preserving instructor/subject names in `table_extraction` / `document`)
  - `CostGuard.assert_within_budget(provider: ProviderRecord, model: ModelRecord | None, snapshot: RegistrySnapshot, connection) -> None`
  - `OutputGuard.validate(response: StandardizedResponse, task_type: TaskType, expected_ids: set[int] | None = None) -> tuple[bool, str]`

- [ ] **Step 1: Write failing tests in `mcp-server/tests/ai/test_guardrails.py`**

Assert:
- `PrivacyGuard.assert_provider_privacy`: allows OpenRouter when `zdr_required=true` & `data_collection="deny"`; blocks OpenRouter model when cached `zdr_eligible=False`; blocks Groq/Gemini/Sarvam when `require_zdr_for_cloud=True` and `zdr_attested=False`; allows them once `zdr_attested=True, no_training_attested=True`.
- `PrivacyGuard.sanitize_for_provider`: redacts `alice@college.edu`, `+91-9876543210`, `STU-2026-001` from prompt text AND paints black pixel boxes (`mean pixel == 0`) at matching `ocr_layout` word bbox regions on an OpenCV image copy without mutating the caller's input `np.ndarray` or stripping instructor `"Prof. Rao"`.
- `CostGuard`: blocks paid model execution once daily/monthly `ai.cost_logs` total reaches `daily_budget_usd` / `monthly_budget_usd`; permits free models (`is_free=True`).
- `OutputGuard`: detects invalid JSON, missing expected batch IDs, empty cell dict, or missing `faculty` key in `document` output.

- [ ] **Step 2: Run test to verify it fails**

Run: `Set-Location mcp-server; .\.venv\Scripts\python.exe -m pytest tests/ai/test_guardrails.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement all 5 guardrail modules**

- [ ] **Step 4: Run tests to verify pass**

Run: `Set-Location mcp-server; .\.venv\Scripts\python.exe -m pytest tests/ai/test_guardrails.py -v`
Expected: PASS.

---

### Task 6: Intelligent Router, Model Manager, Fallback Engine & Usage/Cost Tracker

**Files:**
- Create: `mcp-server/app/ai/core/capability_manager.py`
- Create: `mcp-server/app/ai/core/routing_policy.py`
- Create: `mcp-server/app/ai/core/model_manager.py`
- Create: `mcp-server/app/ai/core/router.py`
- Create: `mcp-server/app/ai/services/usage_tracker.py`
- Create: `mcp-server/app/ai/services/fallback_manager.py`
- Create: `mcp-server/app/ai/services/model_selection.py`
- Test: `mcp-server/tests/ai/test_router_and_fallback.py`

**Interfaces:**
- Produces (`app/ai/core/router.py`): `AIRouter.plan_candidates(request: StandardizedRequest, category_lock: str = "any") -> list[RouteCandidate]`
- Produces (`app/ai/services/model_selection.py`): `AIExecutionService.execute(request: StandardizedRequest, *, category_lock: str = "any", document_id: str | None = None, user_id: str | None = None, expected_ids: set[int] | None = None, request_id: str | None = None) -> StandardizedResponse`
- Produces (`app/ai/core/model_manager.py`): `probe_provider(...)`, `test_provider_connection(provider_id)`, `refresh_provider_models(provider_id, actor)`

- [ ] **Step 1: Write failing tests in `mcp-server/tests/ai/test_router_and_fallback.py`**

Assert:
- `LOCAL_MODELS=true, CLOUD_MODELS=false`: selects Ollama/local only; when local is unavailable, raises without ever attempting cloud.
- `CLOUD_MODELS=true, LOCAL_MODELS=false`: skips local even if active in DB; selects eligible cloud providers.
- Global free-first escalation (`AUTO`): tries Ollama (if `LOCAL_MODELS=true`) -> Groq free (if attested) -> `openrouter/free` (`free_retries=2`) -> ONLY THEN paid `openrouter/auto` if `paid_fallback=true` and `CostGuard` passes.
- ZDR rejection on `openrouter/free` returns `privacy_rejected` and **never** escalates to paid `openrouter/auto`.
- Budget exhaustion stops paid fallback immediately (`budget_exceeded`).
- Failed attempts log to `ai.model_failures` (without document/key content) and deprioritize the failing model on the next call; successful calls insert `ai.usage_logs` (with `resolved_model`) and `ai.cost_logs`.

- [ ] **Step 2: Run test to verify it fails**

Run: `Set-Location mcp-server; .\.venv\Scripts\python.exe -m pytest tests/ai/test_router_and_fallback.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement `capability_manager`, `routing_policy`, `model_manager`, `router`, `usage_tracker`, `fallback_manager`, and `model_selection`**

- [ ] **Step 4: Run tests to verify pass**

Run: `Set-Location mcp-server; .\.venv\Scripts\python.exe -m pytest tests/ai/test_router_and_fallback.py -v`
Expected: PASS.

---

### Task 7: Document Intelligence Integration (`document_ai.py`) & Pipeline Refactor

**Files:**
- Create: `mcp-server/app/ai/services/document_ai.py`
- Modify: `mcp-server/app/documents/processing.py:1-61`
- Modify: `mcp-server/app/documents/document_api.py:1-40, 815-845`
- Modify: `mcp-server/app/api/main.py:15-30, 160-175`
- Modify: `mcp-server/app/mcp/mcp_api_main.py:15-35, 80-90`
- Modify: `mcp-server/app/mcp/mcp_server.py:195-210`
- Modify: `mcp-server/app/vision/ollama_client.py` (delegate `extract_cell_texts`, `extract_page_entities`, `ollama_status`, `active_ai_model` to AI Core or preserve test helpers cleanly)
- Test: `mcp-server/tests/ai/test_document_ai.py`

**Interfaces:**
- Produces (`app/ai/services/document_ai.py`):
  - `async def extract_cell_texts(image: np.ndarray, cells: list[GridCell], prefilled_texts: dict[int, str] | None = None, *, document_id: str | None = None) -> str`
  - `async def extract_page_entities(image: np.ndarray, ocr_layout: dict, *, document_id: str | None = None) -> dict`
  - `async def ai_backend_status() -> dict[str, Any]`
  - `def active_extraction_model_label() -> str`

- [ ] **Step 1: Write failing tests in `mcp-server/tests/ai/test_document_ai.py`**

Assert:
- `extract_cell_texts` builds compressed cell sheets for cloud candidates, preserves digital-PDF prefilled texts, falls back per missed cell ID via `AIExecutionService`, and returns valid `{"texts": [...], "visible_ids": [...]}` JSON.
- Composite two-stage Sarvam `document_parse` -> structuring LLM (`text` + `json_output`) in `extract_page_entities` produces valid `{faculty, subjects, relationships, page_details}` JSON and logs two linked `ai.usage_logs` rows sharing the same `request_id`.
- `extract_table_from_crop` works end-to-end across digital PDF, merged cells, and empty cells using `document_ai` with zero provider imports in `documents/processing.py`.
- `ai_backend_status()` reports `local_models_enabled`, `cloud_models_enabled`, active DB providers, configured default model, and preserves backward-compatible `ai_provider`, `provider_reachable`, `configured_model` keys for `/health` and `temp-mcp-frontend`.

- [ ] **Step 2: Run test to verify it fails**

Run: `Set-Location mcp-server; .\.venv\Scripts\python.exe -m pytest tests/ai/test_document_ai.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement `document_ai.py` and rewire callers (`processing.py`, `document_api.py`, `main.py`, `mcp_api_main.py`, `mcp_server.py`)**

Keep `ollama_client.py` helpers intact only where existing unit tests import pure parsers/crop helpers, and run full existing document tests too!

- [ ] **Step 4: Run tests to verify pass**

Run: `Set-Location mcp-server; .\.venv\Scripts\python.exe -m pytest tests/ai/test_document_ai.py tests/test_document_workflow.py tests/test_stage2_extraction.py tests/test_mcp_server.py -v`
Expected: PASS.

---

### Task 8: Admin AI Control Plane API (`/admin/ai/*`)

**Files:**
- Create: `mcp-server/app/ai/admin/__init__.py`
- Create: `mcp-server/app/ai/admin/routes.py`
- Modify: `mcp-server/app/admin/admin_main.py` (include `ai_admin_router`)
- Test: `mcp-server/tests/ai/test_admin_ai_api.py`

**Interfaces:**
- Produces (`/admin/ai/*` endpoints requiring `require_admin` Bearer session):
  - `GET /admin/ai/master-status`
  - `GET /admin/ai/providers`, `POST /admin/ai/providers`, `PATCH /admin/ai/providers/{id}`, `DELETE /admin/ai/providers/{id}`
  - `POST /admin/ai/providers/probe`, `POST /admin/ai/providers/{id}/test`, `POST /admin/ai/providers/{id}/refresh-models`, `GET /admin/ai/providers/{id}/models`
  - `GET /admin/ai/settings`, `PUT /admin/ai/settings`
  - `GET /admin/ai/routing-profiles`, `PUT /admin/ai/routing-profiles/{task_type}`
  - `GET /admin/ai/guardrails`, `PUT /admin/ai/guardrails`
  - `GET /admin/ai/versions`, `POST /admin/ai/versions/{version_number}/rollback`
  - `GET /admin/ai/analytics`

- [ ] **Step 1: Write failing tests in `mcp-server/tests/ai/test_admin_ai_api.py`**

Assert:
- Unauthenticated `/admin/ai/*` calls return `401`.
- Creating/editing/probing/refreshing providers stores encrypted keys, never exposes `encrypted_api_key` or raw secrets in responses (only `key_hint`), increments `ai.settings.config_version`, and creates entries in `ai.audit_logs` & `ai.config_versions`.
- Toggling `zdr_attested` / `no_training_attested`, OpenRouter `AUTO` / `MANUAL` settings, guardrails, and rolling back to an earlier config version restores previous state cleanly.
- `/admin/ai/analytics` aggregates total/local/cloud/free/paid requests, tokens, estimated/reported USD cost, latency, failure rate, and `resolved_model` breakdown.

- [ ] **Step 2: Run test to verify it fails**

Run: `Set-Location mcp-server; .\.venv\Scripts\python.exe -m pytest tests/ai/test_admin_ai_api.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement `app/ai/admin/routes.py` and mount in `app/admin/admin_main.py`**

- [ ] **Step 4: Run tests to verify pass**

Run: `Set-Location mcp-server; .\.venv\Scripts\python.exe -m pytest tests/ai/test_admin_ai_api.py -v`
Expected: PASS.

---

### Task 9: Admin Console UI (`AiManagementTab.tsx` & `AiAnalyticsTab.tsx`)

**Files:**
- Modify: `admin-web/src/features/admin/adminClient.ts`
- Modify: `admin-web/src/features/admin/AdminConsoleApp.tsx`
- Create: `admin-web/src/features/admin/AiManagementTab.tsx`
- Create: `admin-web/src/features/admin/AiAnalyticsTab.tsx`
- Create: `admin-web/tests/aiClient.test.mjs`

**Interfaces:**
- Produces (`adminClient.ts`): Typed API helpers & interfaces for `/admin/ai/master-status`, `/admin/ai/providers*`, `/admin/ai/settings`, `/admin/ai/routing-profiles`, `/admin/ai/guardrails`, `/admin/ai/versions*`, `/admin/ai/analytics`.
- Produces (`AdminConsoleApp.tsx`): Sidebar navigation items **AI Models** (`ai-models`) and **AI Analytics** (`ai-analytics`) integrated with `@feeliq/ui` `AppShell`, `Toast`, `Modal`, `DataTable`, and `StatCard`.

- [ ] **Step 1: Write unit tests in `admin-web/tests/aiClient.test.mjs`**

Test URL construction, request headers/JSON bodies for provider probe/save/test/refresh, rollback endpoint encoding, and analytics window query params.

- [ ] **Step 2: Run test to verify it fails**

Run: `npm --workspace=admin-web test`
Expected: FAIL on missing AI client helpers.

- [ ] **Step 3: Implement `adminClient.ts` helpers, `AiManagementTab.tsx` (7-step Add Provider Wizard, Local/Cloud cards, OpenRouter Auto/Manual controls, Privacy attestation toggles, Guardrails, Rollback), `AiAnalyticsTab.tsx`, and wire into `AdminConsoleApp.tsx`**

- [ ] **Step 4: Run Node tests, typecheck & Next.js production build**

Run: `npm --workspace=admin-web test; npm --workspace=admin-web run typecheck; npm --workspace=admin-web run build`
Expected: PASS, 0 TypeScript errors, standalone build succeeds.

---

### Task 10: Docker Compose (`LOCAL_MODELS` / `CLOUD_MODELS` / GPU Override), `.env.example`, Docs & Full Verification

**Files:**
- Modify: `docker-compose.yml`
- Create: `docker-compose.gpu.yml`
- Modify: `.env.example`, `.env`, `mcp-server/.env.example`, `mcp-server/.env`
- Modify: `README.md`

- [ ] **Step 1: Update `docker-compose.yml`, create `docker-compose.gpu.yml`, and update env templates**

Set `LOCAL_MODELS`, `CLOUD_MODELS`, and `AI_ENCRYPTION_KEY` in `x-shared-env` (shared across both `mcp-api` and `admin-api`); remove `depends_on: ollama` from `mcp-api`; update `ollama-init` to check `LOCAL_MODELS`; move NVIDIA GPU reservation to `docker-compose.gpu.yml`. Preserve user's active keys cleanly in `.env` (`LOCAL_MODELS=true`, `CLOUD_MODELS=true`).

- [ ] **Step 2: Update `README.md` AI management, master env switches, and GPU override documentation**

- [ ] **Step 3: Run full verification suite across Python, TypeScript, Next.js & Docker Compose**

Run:
- `Set-Location mcp-server; .\.venv\Scripts\python.exe -m pytest`
- `Set-Location mcp-server; npx --yes pyright`
- `npm test; npm run typecheck; npm run build`
- `docker compose -p timetable_analyzer-test-1 config --quiet`
Expected: All unit/integration suites pass, 0 Pyright/TypeScript errors, clean Next.js build, valid Compose config.
