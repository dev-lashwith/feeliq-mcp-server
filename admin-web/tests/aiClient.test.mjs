import test from "node:test";
import assert from "node:assert/strict";
import {
  AI_ANALYTICS_WINDOWS,
  AI_TASK_TYPES,
  CLOUD_PROVIDER_TYPES,
  LOCAL_PROVIDER_TYPES,
  PROVIDER_DEFAULT_URLS,
  buildAiAnalyticsPath,
  buildAiGuardrailsPath,
  buildAiMasterStatusPath,
  buildAiProviderModelTogglePath,
  buildAiProviderModelsPath,
  buildAiProviderPath,
  buildAiProviderProbePath,
  buildAiProviderRefreshModelsPath,
  buildAiProviderTestPath,
  buildAiProvidersPath,
  buildAiRoutingProfilePath,
  buildAiRoutingProfilesPath,
  buildAiSettingsPath,
  buildAiVersionRollbackPath,
  buildAiVersionsPath,
  buildProviderCreatePayload,
  buildProviderProbePayload,
  buildProviderUpdatePayload,
  extractUrlOriginKey,
  hasBaseUrlOriginChanged,
  parseOptionalNumber,
  requiresKeyForHostChange,
  sanitizeExtraHeaders,
} from "../src/features/admin/aiClientHelpers.mjs";

test("AI control plane path builders encode parameters and build expected routes", () => {
  assert.equal(buildAiMasterStatusPath(), "/admin/ai/master-status");
  assert.equal(buildAiProvidersPath(), "/admin/ai/providers");
  assert.equal(
    buildAiProviderPath("prov/123"),
    "/admin/ai/providers/prov%2F123"
  );
  assert.equal(buildAiProviderProbePath(), "/admin/ai/providers/probe");
  assert.equal(
    buildAiProviderTestPath("p-1"),
    "/admin/ai/providers/p-1/test"
  );
  assert.equal(
    buildAiProviderRefreshModelsPath("p-1"),
    "/admin/ai/providers/p-1/refresh-models"
  );
  assert.equal(
    buildAiProviderModelTogglePath("p-1", "m-9"),
    "/admin/ai/providers/p-1/models/m-9"
  );
  assert.equal(buildAiSettingsPath(), "/admin/ai/settings");
  assert.equal(buildAiRoutingProfilesPath(), "/admin/ai/routing-profiles");
  assert.equal(
    buildAiRoutingProfilePath("table_extraction"),
    "/admin/ai/routing-profiles/table_extraction"
  );
  assert.equal(buildAiGuardrailsPath(), "/admin/ai/guardrails");
});

test("buildAiProviderModelsPath builds query parameters cleanly", () => {
  assert.equal(
    buildAiProviderModelsPath("prov-1"),
    "/admin/ai/providers/prov-1/models"
  );
  assert.equal(
    buildAiProviderModelsPath("prov-1", {
      q: "  qwen  ",
      capability: "vision",
      zdr_only: true,
    }),
    "/admin/ai/providers/prov-1/models?q=qwen&capability=vision&zdr_only=true"
  );
  assert.equal(
    buildAiProviderModelsPath("prov-1", {
      q: "   ",
      capability: "",
      zdr_only: false,
    }),
    "/admin/ai/providers/prov-1/models"
  );
});

test("buildAiVersionsPath, buildAiVersionRollbackPath, and buildAiAnalyticsPath handle defaults and bounds", () => {
  assert.equal(buildAiVersionsPath(), "/admin/ai/versions");
  assert.equal(
    buildAiVersionsPath({ limit: 500, include_snapshot: true }),
    "/admin/ai/versions?limit=200&include_snapshot=true"
  );
  assert.equal(
    buildAiVersionsPath({ limit: 0, include_snapshot: false }),
    "/admin/ai/versions?limit=1"
  );
  assert.equal(
    buildAiVersionRollbackPath(42),
    "/admin/ai/versions/42/rollback"
  );
  assert.equal(
    buildAiVersionRollbackPath("42/extra"),
    "/admin/ai/versions/42%2Fextra/rollback"
  );

  for (const w of AI_ANALYTICS_WINDOWS) {
    assert.equal(buildAiAnalyticsPath(w), `/admin/ai/analytics?window=${w}`);
  }
  assert.equal(buildAiAnalyticsPath("999d"), "/admin/ai/analytics?window=24h");
});

test("parseOptionalNumber and sanitizeExtraHeaders handle edge cases", () => {
  assert.equal(parseOptionalNumber(null), null);
  assert.equal(parseOptionalNumber(undefined), null);
  assert.equal(parseOptionalNumber("   "), null);
  assert.equal(parseOptionalNumber("NaN"), null);
  assert.equal(parseOptionalNumber(Infinity), null);
  assert.equal(parseOptionalNumber(" 12.5 "), 12.5);
  assert.equal(parseOptionalNumber(0), 0);

  assert.deepEqual(sanitizeExtraHeaders(null), {});
  assert.deepEqual(sanitizeExtraHeaders(["a"]), {});
  assert.deepEqual(
    sanitizeExtraHeaders({
      " X-Title ": " FeelIQ ",
      "  ": "ignored",
      EmptyVal: null,
      Port: 8080,
    }),
    {
      "X-Title": "FeelIQ",
      EmptyVal: "",
      Port: "8080",
    }
  );
});

test("requiresKeyForHostChange enforces re-supplying or clearing key on host/scheme change", () => {
  assert.equal(
    extractUrlOriginKey("HTTPS://API.OpenAI.com/v1"),
    "https://api.openai.com"
  );
  assert.equal(
    hasBaseUrlOriginChanged(
      "https://api.openai.com/v1",
      "https://api.openai.com/v2"
    ),
    false
  );
  assert.equal(
    hasBaseUrlOriginChanged(
      "https://api.openai.com/v1",
      "https://proxy.example.com/v1"
    ),
    true
  );

  const existingWithKey = {
    has_api_key: true,
    base_url: "https://api.openai.com/v1",
  };
  assert.equal(
    requiresKeyForHostChange(
      { base_url: "https://evil.example.com/v1", api_key: "" },
      existingWithKey
    ),
    true
  );
  assert.equal(
    requiresKeyForHostChange(
      { base_url: "https://evil.example.com/v1", api_key: "sk-new" },
      existingWithKey
    ),
    false
  );
  assert.equal(
    requiresKeyForHostChange(
      { base_url: "https://evil.example.com/v1", clear_api_key: true },
      existingWithKey
    ),
    false
  );
  assert.equal(
    requiresKeyForHostChange(
      { base_url: "https://api.openai.com/v2", api_key: "" },
      existingWithKey
    ),
    false
  );
  assert.equal(
    requiresKeyForHostChange(
      { base_url: "https://other.local:11434", api_key: "" },
      { has_api_key: false, base_url: "http://localhost:11434" }
    ),
    false
  );
});

test("buildProviderCreatePayload omits blank api_key and cleans headers", () => {
  const localPayload = buildProviderCreatePayload({
    name: "  Local Ollama  ",
    provider_type: "ollama",
    category: "local",
    base_url: " http://localhost:11434 ",
    api_key: "   ",
    selected_model: " qwen2.5:7b ",
    extra_headers_json: { " X-Custom ": " 1 ", "": "drop" },
    priority: 10,
  });

  assert.equal("api_key" in localPayload, false);
  assert.equal(localPayload.name, "Local Ollama");
  assert.equal(localPayload.base_url, "http://localhost:11434");
  assert.equal(localPayload.selected_model, "qwen2.5:7b");
  assert.deepEqual(localPayload.extra_headers_json, { "X-Custom": "1" });
  assert.equal("discovered_models" in localPayload, false);

  const cloudPayload = buildProviderCreatePayload({
    name: "OpenRouter",
    provider_type: "openrouter",
    category: "cloud",
    base_url: PROVIDER_DEFAULT_URLS.openrouter,
    api_key: "  sk-or-secret  ",
    settings_json: { selection_mode: "auto", zdr_required: true },
    discovered_models: [{ model_id: "openrouter/free" }],
  });

  assert.equal(cloudPayload.api_key, "sk-or-secret");
  assert.equal(cloudPayload.discovered_models.length, 1);
  assert.deepEqual(cloudPayload.settings_json, {
    selection_mode: "auto",
    zdr_required: true,
  });
});

test("buildProviderUpdatePayload preserves stored encrypted key unless replaced or cleared", () => {
  const keepSecretPatch = buildProviderUpdatePayload({
    name: "  Updated Name ",
    api_key: "   ",
    clear_api_key: false,
    is_active: false,
  });
  assert.equal("api_key" in keepSecretPatch, false);
  assert.equal("clear_api_key" in keepSecretPatch, false);
  assert.equal(keepSecretPatch.name, "Updated Name");
  assert.equal(keepSecretPatch.is_active, false);

  const clearSecretPatch = buildProviderUpdatePayload({
    api_key: "sk-ignored-when-clearing",
    clear_api_key: true,
  });
  assert.equal(clearSecretPatch.clear_api_key, true);
  assert.equal("api_key" in clearSecretPatch, false);

  const rotateSecretPatch = buildProviderUpdatePayload({
    api_key: "  sk-rotated-123  ",
    clear_api_key: false,
  });
  assert.equal(rotateSecretPatch.api_key, "sk-rotated-123");
  assert.equal("clear_api_key" in rotateSecretPatch, false);
});

test("buildProviderProbePayload includes optional fields only when non-empty", () => {
  const minimal = buildProviderProbePayload({
    provider_type: "ollama",
    category: "local",
    base_url: "http://localhost:11434",
    api_key: "",
    provider_id: "  ",
  });
  assert.equal("api_key" in minimal, false);
  assert.equal("provider_id" in minimal, false);

  const withSavedId = buildProviderProbePayload({
    provider_type: "openrouter",
    category: "cloud",
    base_url: "https://openrouter.ai/api/v1",
    provider_id: " prov-uuid ",
    api_key: " sk-test ",
  });
  assert.equal(withSavedId.provider_id, "prov-uuid");
  assert.equal(withSavedId.api_key, "sk-test");
});

test("taxonomy constants match backend AI Core enums", () => {
  assert.deepEqual(LOCAL_PROVIDER_TYPES, [
    "ollama",
    "lmstudio",
    "vllm",
    "custom_local",
  ]);
  assert.deepEqual(CLOUD_PROVIDER_TYPES, [
    "openrouter",
    "gemini",
    "sarvam",
    "openai",
    "groq",
    "custom_cloud",
  ]);
  assert.deepEqual(AI_TASK_TYPES, [
    "text",
    "vision",
    "document",
    "ocr",
    "table_extraction",
    "reasoning",
    "embedding",
    "classification",
  ]);
});
