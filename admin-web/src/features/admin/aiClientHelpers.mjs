export const LOCAL_PROVIDER_TYPES = ["ollama", "lmstudio", "vllm", "custom_local"];

export const CLOUD_PROVIDER_TYPES = [
  "openrouter",
  "gemini",
  "sarvam",
  "openai",
  "groq",
  "custom_cloud",
];

export const AI_TASK_TYPES = [
  "text",
  "vision",
  "document",
  "ocr",
  "table_extraction",
  "reasoning",
  "embedding",
  "classification",
];

export const AI_ANALYTICS_WINDOWS = ["24h", "7d", "30d"];

export const PROVIDER_DEFAULT_URLS = {
  ollama: "http://localhost:11434",
  lmstudio: "http://localhost:1234/v1",
  vllm: "http://localhost:8000/v1",
  custom_local: "",
  openrouter: "https://openrouter.ai/api/v1",
  gemini: "https://generativelanguage.googleapis.com/v1beta",
  sarvam: "https://api.sarvam.ai/v1",
  openai: "https://api.openai.com/v1",
  groq: "https://api.groq.com/openai/v1",
  custom_cloud: "",
};

/**
 * @returns {string}
 */
export function buildAiMasterStatusPath() {
  return "/admin/ai/master-status";
}

/**
 * @returns {string}
 */
export function buildAiProvidersPath() {
  return "/admin/ai/providers";
}

/**
 * @param {string} providerId
 * @returns {string}
 */
export function buildAiProviderPath(providerId) {
  return `/admin/ai/providers/${encodeURIComponent(String(providerId))}`;
}

/**
 * @returns {string}
 */
export function buildAiProviderProbePath() {
  return "/admin/ai/providers/probe";
}

/**
 * @param {string} providerId
 * @returns {string}
 */
export function buildAiProviderTestPath(providerId) {
  return `/admin/ai/providers/${encodeURIComponent(String(providerId))}/test`;
}

/**
 * @param {string} providerId
 * @returns {string}
 */
export function buildAiProviderRefreshModelsPath(providerId) {
  return `/admin/ai/providers/${encodeURIComponent(String(providerId))}/refresh-models`;
}

/**
 * @param {string} providerId
 * @param {{ q?: string; capability?: string; zdr_only?: boolean }} [params]
 * @returns {string}
 */
export function buildAiProviderModelsPath(providerId, params = {}) {
  const query = new URLSearchParams();
  const q = typeof params.q === "string" ? params.q.trim() : "";
  const capability =
    typeof params.capability === "string" ? params.capability.trim() : "";
  if (q) query.set("q", q);
  if (capability) query.set("capability", capability);
  if (params.zdr_only === true) query.set("zdr_only", "true");
  const qs = query.toString();
  const base = `/admin/ai/providers/${encodeURIComponent(String(providerId))}/models`;
  return qs ? `${base}?${qs}` : base;
}

/**
 * @param {string} providerId
 * @param {string} modelRowId
 * @returns {string}
 */
export function buildAiProviderModelTogglePath(providerId, modelRowId) {
  return `/admin/ai/providers/${encodeURIComponent(String(providerId))}/models/${encodeURIComponent(String(modelRowId))}`;
}

/**
 * @returns {string}
 */
export function buildAiSettingsPath() {
  return "/admin/ai/settings";
}

/**
 * @returns {string}
 */
export function buildAiRoutingProfilesPath() {
  return "/admin/ai/routing-profiles";
}

/**
 * @param {string} taskType
 * @returns {string}
 */
export function buildAiRoutingProfilePath(taskType) {
  return `/admin/ai/routing-profiles/${encodeURIComponent(String(taskType))}`;
}

/**
 * @returns {string}
 */
export function buildAiGuardrailsPath() {
  return "/admin/ai/guardrails";
}

/**
 * @param {{ limit?: number; include_snapshot?: boolean }} [params]
 * @returns {string}
 */
export function buildAiVersionsPath(params = {}) {
  const query = new URLSearchParams();
  if (typeof params.limit === "number" && Number.isFinite(params.limit)) {
    query.set("limit", String(Math.max(1, Math.min(200, Math.trunc(params.limit)))));
  }
  if (params.include_snapshot === true) {
    query.set("include_snapshot", "true");
  }
  const qs = query.toString();
  return qs ? `/admin/ai/versions?${qs}` : "/admin/ai/versions";
}

/**
 * @param {number | string} versionNumber
 * @returns {string}
 */
export function buildAiVersionRollbackPath(versionNumber) {
  return `/admin/ai/versions/${encodeURIComponent(String(versionNumber))}/rollback`;
}

/**
 * @param {string} [window]
 * @returns {string}
 */
export function buildAiAnalyticsPath(window = "24h") {
  const normalized = AI_ANALYTICS_WINDOWS.includes(window) ? window : "24h";
  const query = new URLSearchParams({ window: normalized });
  return `/admin/ai/analytics?${query.toString()}`;
}

/**
 * Parse an optional numeric form value into a finite number or null.
 *
 * @param {unknown} value
 * @returns {number | null}
 */
export function parseOptionalNumber(value) {
  if (value === null || value === undefined) return null;
  if (typeof value === "number") {
    return Number.isFinite(value) ? value : null;
  }
  const text = String(value).trim();
  if (!text) return null;
  const parsed = Number(text);
  return Number.isFinite(parsed) ? parsed : null;
}

/**
 * Extract normalized `scheme://host:port` origin for comparing provider `base_url` edits.
 *
 * @param {string | null | undefined} url
 * @returns {string}
 */
export function extractUrlOriginKey(url) {
  const cleaned = String(url ?? "").trim();
  if (!cleaned) return "";
  try {
    const parsed = new URL(cleaned);
    return `${parsed.protocol.toLowerCase()}//${parsed.host.toLowerCase()}`;
  } catch {
    return cleaned.toLowerCase().replace(/\/+$/, "");
  }
}

/**
 * Return true when `newUrl` changes the scheme or host/port compared to `oldUrl`.
 *
 * @param {string | null | undefined} oldUrl
 * @param {string | null | undefined} newUrl
 * @returns {boolean}
 */
export function hasBaseUrlOriginChanged(oldUrl, newUrl) {
  const oldKey = extractUrlOriginKey(oldUrl);
  const newKey = extractUrlOriginKey(newUrl);
  if (!oldKey && !newKey) return false;
  return oldKey !== newKey;
}

/**
 * Return true when editing a provider with a stored API key and changing `base_url`
 * host/scheme without supplying a new `api_key` or setting `clear_api_key`.
 *
 * @param {{ base_url?: string; api_key?: string | null; clear_api_key?: boolean }} input
 * @param {{ has_api_key?: boolean; base_url?: string } | null | undefined} existing
 * @returns {boolean}
 */
export function requiresKeyForHostChange(input, existing) {
  if (!existing || !existing.has_api_key) return false;
  if (input.base_url === undefined || input.base_url === null) return false;
  const replacingKey = typeof input.api_key === "string" && input.api_key.trim().length > 0;
  const clearingKey = input.clear_api_key === true;
  if (replacingKey || clearingKey) return false;
  return hasBaseUrlOriginChanged(existing.base_url, input.base_url);
}

/**
 * Normalize extra header entries into a clean string->string map.
 *
 * @param {Record<string, unknown> | null | undefined} headers
 * @returns {Record<string, string>}
 */
export function sanitizeExtraHeaders(headers) {
  if (!headers || typeof headers !== "object" || Array.isArray(headers)) {
    return {};
  }
  /** @type {Record<string, string>} */
  const cleaned = {};
  for (const [rawKey, rawValue] of Object.entries(headers)) {
    const key = String(rawKey).trim();
    if (!key) continue;
    cleaned[key] = rawValue === null || rawValue === undefined ? "" : String(rawValue).trim();
  }
  return cleaned;
}

/**
 * Build a sanitized `POST /admin/ai/providers` payload.
 * Omits `api_key` when blank so local or unauthenticated providers stay clean.
 *
 * @param {Record<string, any>} input
 * @returns {Record<string, any>}
 */
export function buildProviderCreatePayload(input) {
  /** @type {Record<string, any>} */
  const payload = {
    name: String(input.name ?? "").trim(),
    provider_type: input.provider_type,
    category: input.category,
    base_url: String(input.base_url ?? "").trim(),
    selected_model: String(input.selected_model ?? "").trim(),
    extra_headers_json: sanitizeExtraHeaders(input.extra_headers_json),
    settings_json:
      input.settings_json && typeof input.settings_json === "object"
        ? { ...input.settings_json }
        : {},
    zdr_attested: Boolean(input.zdr_attested),
    no_training_attested: Boolean(input.no_training_attested),
    privacy_notes: String(input.privacy_notes ?? "").trim(),
    is_active: input.is_active !== false,
    is_default: Boolean(input.is_default),
    priority:
      typeof input.priority === "number" && Number.isFinite(input.priority)
        ? Math.trunc(input.priority)
        : 100,
  };

  const trimmedKey = typeof input.api_key === "string" ? input.api_key.trim() : "";
  if (trimmedKey) {
    payload.api_key = trimmedKey;
  }

  if (Array.isArray(input.discovered_models) && input.discovered_models.length > 0) {
    payload.discovered_models = input.discovered_models;
  }

  return payload;
}

/**
 * Build a secret-preserving `PATCH /admin/ai/providers/{id}` payload.
 * - Never sends an empty string for `api_key` (omits `api_key` so existing encrypted keys stay intact).
 * - Sends `clear_api_key: true` (and omits `api_key`) when explicitly clearing.
 *
 * @param {Record<string, any>} input
 * @returns {Record<string, any>}
 */
export function buildProviderUpdatePayload(input) {
  /** @type {Record<string, any>} */
  const payload = {};

  if (input.name !== undefined) payload.name = String(input.name).trim();
  if (input.base_url !== undefined) payload.base_url = String(input.base_url).trim();
  if (input.selected_model !== undefined) {
    payload.selected_model = String(input.selected_model).trim();
  }
  if (input.extra_headers_json !== undefined) {
    payload.extra_headers_json = sanitizeExtraHeaders(input.extra_headers_json);
  }
  if (input.settings_json !== undefined && input.settings_json !== null) {
    payload.settings_json = { ...input.settings_json };
  }
  if (input.zdr_attested !== undefined) {
    payload.zdr_attested = Boolean(input.zdr_attested);
  }
  if (input.no_training_attested !== undefined) {
    payload.no_training_attested = Boolean(input.no_training_attested);
  }
  if (input.privacy_notes !== undefined) {
    payload.privacy_notes = String(input.privacy_notes).trim();
  }
  if (input.is_active !== undefined) payload.is_active = Boolean(input.is_active);
  if (input.is_default !== undefined) payload.is_default = Boolean(input.is_default);
  if (input.priority !== undefined && Number.isFinite(Number(input.priority))) {
    payload.priority = Math.trunc(Number(input.priority));
  }

  if (input.clear_api_key === true) {
    payload.clear_api_key = true;
  } else if (typeof input.api_key === "string" && input.api_key.trim()) {
    payload.api_key = input.api_key.trim();
  }

  return payload;
}

/**
 * Build a sanitized `POST /admin/ai/providers/probe` payload.
 *
 * @param {Record<string, any>} input
 * @returns {Record<string, any>}
 */
export function buildProviderProbePayload(input) {
  /** @type {Record<string, any>} */
  const payload = {
    provider_type: input.provider_type,
    category: input.category,
    base_url: String(input.base_url ?? "").trim(),
    selected_model: String(input.selected_model ?? "").trim(),
    extra_headers_json: sanitizeExtraHeaders(input.extra_headers_json),
    settings_json:
      input.settings_json && typeof input.settings_json === "object"
        ? { ...input.settings_json }
        : {},
  };

  const trimmedKey = typeof input.api_key === "string" ? input.api_key.trim() : "";
  if (trimmedKey) {
    payload.api_key = trimmedKey;
  }

  const trimmedProviderId =
    typeof input.provider_id === "string" ? input.provider_id.trim() : "";
  if (trimmedProviderId) {
    payload.provider_id = trimmedProviderId;
  }

  return payload;
}
