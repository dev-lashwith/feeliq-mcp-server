"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Cpu,
  Edit3,
  FlaskConical,
  History,
  Layers,
  Plus,
  RefreshCw,
  RotateCcw,
  Save,
  Search,
  Shield,
  ShieldCheck,
  SlidersHorizontal,
  Trash2,
} from "lucide-react";
import {
  Badge,
  Button,
  Card,
  ConfirmModal,
  DataTable,
  Drawer,
  Input,
  Modal,
  Select,
  Textarea,
  type BadgeTone,
  type DataTableColumn,
} from "@feeliq/ui";
import {
  formatAdminDate,
  getAiMasterStatus,
  getAiSettings,
  listAiConfigVersions,
  listAiGuardrails,
  listAiProviderModels,
  listAiProviders,
  listAiRoutingProfiles,
  probeAiProvider,
  createAiProvider,
  updateAiProvider,
  deleteAiProvider,
  testAiProvider,
  refreshAiProviderModels,
  toggleAiProviderModel,
  updateAiSettings,
  updateAiRoutingProfile,
  updateAiGuardrails,
  rollbackAiConfigVersion,
  type AIConfigVersionSummary,
  type AIConnectionTestResult,
  type AIGuardrailPayload,
  type AIGuardrailScope,
  type AIMasterStatus,
  type AIModelCapabilities,
  type AIModelSummary,
  type AIPiiMode,
  type AIPreferredCategory,
  type AIProbedModel,
  type AIProviderCategory,
  type AIProviderStatus,
  type AIProviderSummary,
  type AIProviderType,
  type AIRoutingMode,
  type AIRoutingProfilePayload,
  type AISettingsPayload,
  type AITaskType,
} from "./adminClient";
import {
  AI_TASK_TYPES,
  CLOUD_PROVIDER_TYPES,
  LOCAL_PROVIDER_TYPES,
  PROVIDER_DEFAULT_URLS,
  parseOptionalNumber,
  requiresKeyForHostChange,
} from "./aiClientHelpers.mjs";

export interface AiManagementTabProps {
  refreshSignal?: number;
  onNotify: (
    variant: "success" | "error" | "info",
    title: string,
    description?: string
  ) => void;
}

type ManagementSection =
  | "providers"
  | "routing"
  | "guardrails"
  | "versions";

const CAPABILITY_KEYS: Array<keyof AIModelCapabilities> = [
  "text",
  "vision",
  "pdf",
  "ocr",
  "json_output",
  "function_calling",
  "reasoning",
  "embeddings",
];

const PROVIDER_TYPE_LABELS: Record<AIProviderType, string> = {
  ollama: "Ollama",
  lmstudio: "LM Studio",
  vllm: "vLLM",
  custom_local: "Custom Local (OpenAI-compat)",
  openrouter: "OpenRouter",
  gemini: "Google Gemini",
  sarvam: "Sarvam AI",
  openai: "OpenAI",
  groq: "Groq",
  custom_cloud: "Custom Cloud (OpenAI-compat)",
};

const WIZARD_STEPS = [
  "Category",
  "Provider",
  "Endpoint & Key",
  "Fetch Models",
  "Model & Policy",
  "Test Connection",
  "Review & Save",
] as const;

interface WizardState {
  category: AIProviderCategory;
  providerType: AIProviderType;
  name: string;
  baseUrl: string;
  apiKey: string;
  clearApiKey: boolean;
  extraHeadersText: string;
  selectedModel: string;
  priority: string;
  isActive: boolean;
  isDefault: boolean;
  zdrAttested: boolean;
  noTrainingAttested: boolean;
  privacyNotes: string;
  // OpenRouter settings_json
  openrouterSelectionMode: "auto" | "manual";
  openrouterFreeFirst: boolean;
  openrouterFreeRetries: string;
  openrouterPaidFallback: boolean;
  openrouterMaxPaidCost: string;
  openrouterZdrRequired: boolean;
  openrouterDataCollection: "deny" | "allow";
}

function getProviderStatusBadge(
  status: AIProviderStatus,
  isActive: boolean
): { label: string; tone: BadgeTone } {
  if (!isActive || status === "disabled") {
    return { label: "Disabled", tone: "neutral" };
  }
  if (status === "connected") return { label: "Connected", tone: "ok" };
  if (status === "error") return { label: "Error", tone: "err" };
  return { label: "Untested", tone: "warn" };
}

function formatCapabilitiesList(caps: Partial<AIModelCapabilities> | undefined): string[] {
  if (!caps) return [];
  return CAPABILITY_KEYS.filter((k) => Boolean(caps[k]));
}

function buildInitialWizardState(provider?: AIProviderSummary | null): WizardState {
  if (!provider) {
    return {
      category: "local",
      providerType: "ollama",
      name: "",
      baseUrl: PROVIDER_DEFAULT_URLS.ollama,
      apiKey: "",
      clearApiKey: false,
      extraHeadersText: "{}",
      selectedModel: "",
      priority: "100",
      isActive: true,
      isDefault: false,
      zdrAttested: false,
      noTrainingAttested: false,
      privacyNotes: "",
      openrouterSelectionMode: "auto",
      openrouterFreeFirst: true,
      openrouterFreeRetries: "2",
      openrouterPaidFallback: false,
      openrouterMaxPaidCost: "",
      openrouterZdrRequired: true,
      openrouterDataCollection: "deny",
    };
  }

  const s = (provider.settings_json || {}) as Record<string, unknown>;
  const selectionMode =
    String(s.selection_mode || "").toLowerCase() === "manual" ? "manual" : "auto";
  const zdrReq =
    typeof s.zdr_required === "boolean"
      ? s.zdr_required
      : typeof s.zdr === "boolean"
        ? s.zdr
        : true;
  const dataCollection =
    String(s.data_collection || "").toLowerCase() === "allow" ? "allow" : "deny";

  return {
    category: provider.category,
    providerType: provider.provider_type,
    name: provider.name,
    baseUrl: provider.base_url || "",
    apiKey: "",
    clearApiKey: false,
    extraHeadersText: JSON.stringify(provider.extra_headers_json || {}, null, 2),
    selectedModel: provider.selected_model || "",
    priority: String(provider.priority ?? 100),
    isActive: provider.is_active,
    isDefault: provider.is_default,
    zdrAttested: provider.zdr_attested,
    noTrainingAttested: provider.no_training_attested,
    privacyNotes: provider.privacy_notes || "",
    openrouterSelectionMode: selectionMode,
    openrouterFreeFirst: s.free_first !== false,
    openrouterFreeRetries: String(s.free_retries ?? 2),
    openrouterPaidFallback: Boolean(s.paid_fallback),
    openrouterMaxPaidCost:
      s.max_paid_cost_per_request !== undefined &&
      s.max_paid_cost_per_request !== null
        ? String(s.max_paid_cost_per_request)
        : "",
    openrouterZdrRequired: zdrReq,
    openrouterDataCollection: dataCollection,
  };
}

function buildOpenRouterSettingsJson(w: WizardState): Record<string, unknown> {
  const maxPaid = parseOptionalNumber(w.openrouterMaxPaidCost);
  const retries = parseOptionalNumber(w.openrouterFreeRetries);
  return {
    selection_mode: w.openrouterSelectionMode,
    free_first: w.openrouterFreeFirst,
    free_retries: retries !== null ? Math.max(0, Math.min(10, Math.trunc(retries))) : 2,
    paid_fallback: w.openrouterPaidFallback,
    max_paid_cost_per_request: maxPaid,
    zdr_required: w.openrouterZdrRequired,
    data_collection: w.openrouterDataCollection,
  };
}

function createDefaultProfile(taskType: AITaskType): AIRoutingProfilePayload {
  return {
    task_type: taskType,
    preferred_category: "auto",
    preferred_provider_id: null,
    preferred_model_id: null,
    allow_paid_fallback: false,
    max_retries: 2,
    pii_mode: "redact_sensitive",
    require_output_validation: false,
    is_active: true,
  };
}

/**
 * AI Models, Providers, Routing Profiles, Guardrails, and Config Version History tab.
 */
export function AiManagementTab({
  refreshSignal = 0,
  onNotify,
}: AiManagementTabProps) {
  const [section, setSection] = useState<ManagementSection>("providers");
  const [loading, setLoading] = useState(false);

  const [masterStatus, setMasterStatus] = useState<AIMasterStatus | null>(null);
  const [providers, setProviders] = useState<AIProviderSummary[]>([]);
  const [settings, setSettings] = useState<AISettingsPayload | null>(null);
  const [profilesMap, setProfilesMap] = useState<Record<string, AIRoutingProfilePayload>>({});
  const [guardrails, setGuardrails] = useState<AIGuardrailPayload[]>([]);
  const [versions, setVersions] = useState<AIConfigVersionSummary[]>([]);

  // Provider action busy flags
  const [busyProviderId, setBusyProviderId] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<AIProviderSummary | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);

  // Dynamic Model Catalogue Drawer state
  const [catalogueProvider, setCatalogueProvider] = useState<AIProviderSummary | null>(null);
  const [catalogueModels, setCatalogueModels] = useState<AIModelSummary[]>([]);
  const [catalogueLoading, setCatalogueLoading] = useState(false);
  const [catalogueSearch, setCatalogueSearch] = useState("");
  const [catalogueCapFilter, setCatalogueCapFilter] = useState("");
  const [catalogueZdrOnly, setCatalogueZdrOnly] = useState(false);

  // 7-Step Provider Wizard Modal state
  const [wizardOpen, setWizardOpen] = useState(false);
  const [editingProvider, setEditingProvider] = useState<AIProviderSummary | null>(null);
  const [wizardStep, setWizardStep] = useState(0);
  const [wizard, setWizard] = useState<WizardState>(() => buildInitialWizardState(null));
  const [wizardError, setWizardError] = useState("");
  const [probing, setProbing] = useState(false);
  const [probeResult, setProbeResult] = useState<AIConnectionTestResult | null>(null);
  const [probedModels, setProbedModels] = useState<AIProbedModel[]>([]);
  const [wizardModelSearch, setWizardModelSearch] = useState("");
  const [wizardModelCapFilter, setWizardModelCapFilter] = useState("");
  const [wizardModelZdrOnly, setWizardModelZdrOnly] = useState(false);
  const [wizardSaving, setWizardSaving] = useState(false);

  // Global settings form state
  const [settingsForm, setSettingsForm] = useState<{
    default_routing_mode: AIRoutingMode;
    default_timeout_seconds: string;
    monthly_budget_usd: string;
    daily_budget_usd: string;
    require_zdr_for_cloud: boolean;
    deny_training_providers: boolean;
    enable_pii_protection: boolean;
  }>({
    default_routing_mode: "auto",
    default_timeout_seconds: "120",
    monthly_budget_usd: "",
    daily_budget_usd: "",
    require_zdr_for_cloud: true,
    deny_training_providers: true,
    enable_pii_protection: true,
  });
  const [settingsSaving, setSettingsSaving] = useState(false);

  // Per-task routing profile models cache (by providerId) & saving state
  const [providerModelsCache, setProviderModelsCache] = useState<Record<string, AIModelSummary[]>>({});
  const [savingTaskType, setSavingTaskType] = useState<AITaskType | null>(null);
  const catalogueReqCounterRef = useRef(0);

  // Guardrail editor modal
  const [editingGuardrail, setEditingGuardrail] = useState<{
    isNew: boolean;
    policy_key: string;
    scope: AIGuardrailScope;
    is_enabled: boolean;
    configText: string;
  } | null>(null);
  const [guardrailError, setGuardrailError] = useState("");
  const [guardrailSaving, setGuardrailSaving] = useState(false);

  // Version rollback confirm modal
  const [rollbackTarget, setRollbackTarget] = useState<AIConfigVersionSummary | null>(null);
  const [rollbackBusy, setRollbackBusy] = useState(false);

  const loadAllAiState = useCallback(async () => {
    setLoading(true);
    try {
      const [statusRes, providersRes, settingsRes, profilesRes, guardrailsRes, versionsRes] =
        await Promise.all([
          getAiMasterStatus(),
          listAiProviders(),
          getAiSettings(),
          listAiRoutingProfiles(),
          listAiGuardrails(),
          listAiConfigVersions({ limit: 50, include_snapshot: false }),
        ]);
      setMasterStatus(statusRes);
      setProviders(providersRes);
      setSettings(settingsRes);
      setSettingsForm({
        default_routing_mode: settingsRes.default_routing_mode,
        default_timeout_seconds: String(settingsRes.default_timeout_seconds ?? 120),
        monthly_budget_usd:
          settingsRes.monthly_budget_usd !== null && settingsRes.monthly_budget_usd !== undefined
            ? String(settingsRes.monthly_budget_usd)
            : "",
        daily_budget_usd:
          settingsRes.daily_budget_usd !== null && settingsRes.daily_budget_usd !== undefined
            ? String(settingsRes.daily_budget_usd)
            : "",
        require_zdr_for_cloud: Boolean(settingsRes.require_zdr_for_cloud),
        deny_training_providers: Boolean(settingsRes.deny_training_providers),
        enable_pii_protection: Boolean(settingsRes.enable_pii_protection),
      });

      const nextProfiles: Record<string, AIRoutingProfilePayload> = {};
      for (const task of AI_TASK_TYPES) {
        nextProfiles[task] = createDefaultProfile(task as AITaskType);
      }
      for (const row of profilesRes) {
        nextProfiles[row.task_type] = row;
      }
      setProfilesMap(nextProfiles);
      setGuardrails(guardrailsRes);
      setVersions(versionsRes);
    } catch (err) {
      onNotify(
        "error",
        "Failed to load AI configuration",
        err instanceof Error ? err.message : undefined
      );
    } finally {
      setLoading(false);
    }
  }, [onNotify]);

  useEffect(() => {
    void loadAllAiState();
  }, [loadAllAiState, refreshSignal]);

  // Preload synced models for providers referenced in routing profiles
  useEffect(() => {
    const referencedIds = Array.from(
      new Set(
        Object.values(profilesMap)
          .map((p) => p.preferred_provider_id)
          .filter((id): id is string => Boolean(id))
      )
    );
    for (const pid of referencedIds) {
      if (!providerModelsCache[pid]) {
        listAiProviderModels(pid)
          .then((models) => {
            setProviderModelsCache((prev) => ({ ...prev, [pid]: models }));
          })
          .catch(() => {
            setProviderModelsCache((prev) => ({ ...prev, [pid]: [] }));
          });
      }
    }
  }, [profilesMap, providerModelsCache]);

  const loadCatalogueModels = useCallback(
    async (
      providerId: string,
      opts?: { q?: string; capability?: string; zdr_only?: boolean }
    ) => {
      const reqId = ++catalogueReqCounterRef.current;
      setCatalogueLoading(true);
      try {
        const list = await listAiProviderModels(providerId, {
          q: opts?.q ?? catalogueSearch,
          capability: opts?.capability ?? catalogueCapFilter,
          zdr_only: opts?.zdr_only ?? catalogueZdrOnly,
        });
        if (reqId !== catalogueReqCounterRef.current) return;
        setCatalogueModels(list);
      } catch (err) {
        if (reqId !== catalogueReqCounterRef.current) return;
        onNotify(
          "error",
          "Failed to load model catalogue",
          err instanceof Error ? err.message : undefined
        );
      } finally {
        if (reqId === catalogueReqCounterRef.current) {
          setCatalogueLoading(false);
        }
      }
    },
    [catalogueSearch, catalogueCapFilter, catalogueZdrOnly, onNotify]
  );

  const openCatalogueDrawer = (provider: AIProviderSummary) => {
    setCatalogueProvider(provider);
    setCatalogueSearch("");
    setCatalogueCapFilter("");
    setCatalogueZdrOnly(false);
    void loadCatalogueModels(provider.id, { q: "", capability: "", zdr_only: false });
  };

  // Wizard helpers
  const openCreateWizard = (initialCategory: AIProviderCategory = "local") => {
    setEditingProvider(null);
    const initial = buildInitialWizardState(null);
    if (initialCategory === "cloud") {
      initial.category = "cloud";
      initial.providerType = "openrouter";
      initial.baseUrl = PROVIDER_DEFAULT_URLS.openrouter;
    }
    setWizard(initial);
    setWizardStep(0);
    setWizardError("");
    setProbeResult(null);
    setProbedModels([]);
    setWizardModelSearch("");
    setWizardModelCapFilter("");
    setWizardModelZdrOnly(false);
    setWizardOpen(true);
  };

  const openEditWizard = async (provider: AIProviderSummary) => {
    setEditingProvider(provider);
    setWizard(buildInitialWizardState(provider));
    setWizardStep(2); // Start directly on Endpoint & Key when editing, with all steps accessible
    setWizardError("");
    setProbeResult(null);
    setWizardModelSearch("");
    setWizardModelCapFilter("");
    setWizardModelZdrOnly(false);
    setWizardOpen(true);
    try {
      const existingModels = await listAiProviderModels(provider.id);
      setProbedModels(
        existingModels.map((m) => ({
          model_id: m.model_id,
          display_name: m.display_name,
          capabilities: m.capabilities_json,
          context_length: m.context_length,
          pricing: m.pricing_json,
          zdr_eligible: m.zdr_eligible,
        }))
      );
    } catch {
      setProbedModels([]);
    }
  };

  const parseWizardExtraHeaders = (): {
    ok: boolean;
    headers: Record<string, string>;
    error?: string;
  } => {
    const raw = wizard.extraHeadersText.trim();
    if (!raw) return { ok: true, headers: {} };
    try {
      const parsed = JSON.parse(raw);
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
        return {
          ok: false,
          headers: {},
          error: "Extra headers must be a JSON object (e.g. {\"X-Title\": \"FeelIQ\"}).",
        };
      }
      const out: Record<string, string> = {};
      for (const [k, v] of Object.entries(parsed)) {
        if (k.trim()) out[k.trim()] = v === null || v === undefined ? "" : String(v);
      }
      return { ok: true, headers: out };
    } catch {
      return { ok: false, headers: {}, error: "Extra headers contain invalid JSON." };
    }
  };

  const hostChangeNeedsKey = useMemo(() => {
    if (!editingProvider) return false;
    return requiresKeyForHostChange(
      {
        base_url: wizard.baseUrl,
        api_key: wizard.apiKey,
        clear_api_key: wizard.clearApiKey,
      },
      editingProvider
    );
  }, [editingProvider, wizard.baseUrl, wizard.apiKey, wizard.clearApiKey]);

  const openrouterPrivacyConflict = useMemo(() => {
    if (wizard.providerType !== "openrouter") return "";
    if (wizard.openrouterZdrRequired && wizard.openrouterDataCollection === "allow") {
      return "Conflicting OpenRouter privacy settings: ZDR required cannot be combined with data_collection='allow'.";
    }
    if (!wizard.openrouterZdrRequired && settingsForm.require_zdr_for_cloud) {
      return "Global policy 'Require ZDR for cloud' is active, so OpenRouter ZDR cannot be disabled.";
    }
    if (
      wizard.openrouterDataCollection === "allow" &&
      settingsForm.deny_training_providers
    ) {
      return "Global policy 'Deny training providers' is active, so OpenRouter data_collection cannot be set to 'allow'.";
    }
    return "";
  }, [
    wizard.providerType,
    wizard.openrouterZdrRequired,
    wizard.openrouterDataCollection,
    settingsForm.require_zdr_for_cloud,
    settingsForm.deny_training_providers,
  ]);

  const handleWizardProbe = async () => {
    setWizardError("");
    if (hostChangeNeedsKey) {
      setWizardError(
        "Supply a new API key or check 'Clear stored API key' when changing base_url host or scheme on a provider with a stored key."
      );
      return;
    }
    if (openrouterPrivacyConflict) {
      setWizardError(openrouterPrivacyConflict);
      return;
    }
    const headersCheck = parseWizardExtraHeaders();
    if (!headersCheck.ok) {
      setWizardError(headersCheck.error || "Invalid extra headers JSON.");
      return;
    }

    setProbing(true);
    try {
      const settingsJson =
        wizard.providerType === "openrouter" ? buildOpenRouterSettingsJson(wizard) : {};
      const result = await probeAiProvider({
        provider_type: wizard.providerType,
        category: wizard.category,
        base_url: wizard.baseUrl.trim(),
        api_key: wizard.apiKey.trim() || undefined,
        provider_id: editingProvider?.id,
        selected_model: wizard.selectedModel.trim(),
        extra_headers_json: headersCheck.headers,
        settings_json: settingsJson,
      });
      setProbeResult(result);
      if (result.models && result.models.length > 0) {
        setProbedModels(result.models);
        if (!wizard.selectedModel && wizard.providerType !== "openrouter") {
          setWizard((prev) => ({
            ...prev,
            selectedModel: result.models[0].model_id,
          }));
        }
      }
      if (result.ok) {
        onNotify(
          "success",
          "Provider probe succeeded",
          `${result.discovered_models} model(s) discovered in ${result.latency_ms} ms`
        );
      } else {
        setWizardError(result.message || "Connection probe failed.");
      }
    } catch (err) {
      setWizardError(err instanceof Error ? err.message : "Failed to probe provider.");
    } finally {
      setProbing(false);
    }
  };

  const handleWizardSave = async () => {
    setWizardError("");
    if (!wizard.name.trim()) {
      setWizardError("Provider name is required.");
      setWizardStep(1);
      return;
    }
    if (hostChangeNeedsKey) {
      setWizardError(
        "Supply a new API key or check 'Clear stored API key' before saving a changed base_url host."
      );
      setWizardStep(2);
      return;
    }
    if (openrouterPrivacyConflict) {
      setWizardError(openrouterPrivacyConflict);
      setWizardStep(4);
      return;
    }
    const headersCheck = parseWizardExtraHeaders();
    if (!headersCheck.ok) {
      setWizardError(headersCheck.error || "Invalid extra headers JSON.");
      setWizardStep(2);
      return;
    }

    const parsedPriority = parseOptionalNumber(wizard.priority);
    const settingsJson =
      wizard.providerType === "openrouter"
        ? {
            ...(editingProvider?.settings_json ?? {}),
            ...buildOpenRouterSettingsJson(wizard),
          }
        : editingProvider?.settings_json || {};
    const effectiveSelectedModel =
      wizard.providerType === "openrouter" && wizard.openrouterSelectionMode === "auto"
        ? ""
        : wizard.selectedModel.trim();

    setWizardSaving(true);
    try {
      if (editingProvider) {
        await updateAiProvider(editingProvider.id, {
          name: wizard.name.trim(),
          base_url: wizard.baseUrl.trim(),
          api_key: wizard.apiKey.trim() || undefined,
          clear_api_key: wizard.clearApiKey,
          selected_model: effectiveSelectedModel,
          extra_headers_json: headersCheck.headers,
          settings_json: settingsJson,
          zdr_attested: wizard.zdrAttested,
          no_training_attested: wizard.noTrainingAttested,
          privacy_notes: wizard.privacyNotes.trim(),
          is_active: wizard.isActive,
          is_default: wizard.isDefault,
          priority: parsedPriority ?? 100,
        });
        onNotify("success", "AI provider updated", wizard.name.trim());
      } else {
        await createAiProvider({
          name: wizard.name.trim(),
          provider_type: wizard.providerType,
          category: wizard.category,
          base_url: wizard.baseUrl.trim(),
          api_key: wizard.apiKey.trim() || undefined,
          selected_model: effectiveSelectedModel,
          extra_headers_json: headersCheck.headers,
          settings_json: settingsJson,
          zdr_attested: wizard.zdrAttested,
          no_training_attested: wizard.noTrainingAttested,
          privacy_notes: wizard.privacyNotes.trim(),
          is_active: wizard.isActive,
          is_default: wizard.isDefault,
          priority: parsedPriority ?? 100,
          discovered_models: probedModels,
        });
        onNotify("success", "AI provider created", wizard.name.trim());
      }
      setWizardOpen(false);
      await loadAllAiState();
    } catch (err) {
      setWizardError(err instanceof Error ? err.message : "Failed to save AI provider.");
    } finally {
      setWizardSaving(false);
    }
  };

  const handleToggleProviderActive = async (provider: AIProviderSummary) => {
    setBusyProviderId(provider.id);
    try {
      await updateAiProvider(provider.id, { is_active: !provider.is_active });
      await loadAllAiState();
      onNotify(
        "success",
        provider.is_active ? "Provider disabled" : "Provider enabled",
        provider.name
      );
    } catch (err) {
      onNotify(
        "error",
        "Failed to toggle provider",
        err instanceof Error ? err.message : undefined
      );
    } finally {
      setBusyProviderId(null);
    }
  };

  const handleTestProvider = async (provider: AIProviderSummary) => {
    setBusyProviderId(provider.id);
    try {
      const res = await testAiProvider(provider.id);
      await loadAllAiState();
      if (res.ok) {
        onNotify(
          "success",
          `Connected to ${provider.name}`,
          `${res.latency_ms} ms · ${res.discovered_models} model(s)`
        );
      } else {
        onNotify("error", `Test failed for ${provider.name}`, res.message || res.status);
      }
    } catch (err) {
      onNotify(
        "error",
        "Provider test failed",
        err instanceof Error ? err.message : undefined
      );
    } finally {
      setBusyProviderId(null);
    }
  };

  const handleRefreshProviderModels = async (provider: AIProviderSummary) => {
    setBusyProviderId(provider.id);
    try {
      const models = await refreshAiProviderModels(provider.id);
      setProviderModelsCache((prev) => ({ ...prev, [provider.id]: models }));
      if (catalogueProvider?.id === provider.id) {
        await loadCatalogueModels(provider.id);
      }
      await loadAllAiState();
      onNotify("success", `Synced ${models.length} models`, provider.name);
    } catch (err) {
      onNotify(
        "error",
        "Model sync failed",
        err instanceof Error ? err.message : undefined
      );
    } finally {
      setBusyProviderId(null);
    }
  };

  const handleDeleteProviderConfirm = async () => {
    if (!deleteTarget) return;
    setDeleteBusy(true);
    try {
      await deleteAiProvider(deleteTarget.id);
      if (catalogueProvider?.id === deleteTarget.id) {
        setCatalogueProvider(null);
      }
      setDeleteTarget(null);
      await loadAllAiState();
      onNotify("success", "AI provider deleted", deleteTarget.name);
    } catch (err) {
      onNotify(
        "error",
        "Delete failed",
        err instanceof Error ? err.message : undefined
      );
    } finally {
      setDeleteBusy(false);
    }
  };

  const handleSaveGlobalSettings = async (event: React.FormEvent) => {
    event.preventDefault();
    setSettingsSaving(true);
    try {
      const updated = await updateAiSettings({
        default_routing_mode: settingsForm.default_routing_mode,
        default_timeout_seconds: Math.max(
          5,
          Math.min(600, Number(settingsForm.default_timeout_seconds) || 120)
        ),
        monthly_budget_usd: parseOptionalNumber(settingsForm.monthly_budget_usd),
        daily_budget_usd: parseOptionalNumber(settingsForm.daily_budget_usd),
        require_zdr_for_cloud: settingsForm.require_zdr_for_cloud,
        deny_training_providers: settingsForm.deny_training_providers,
        enable_pii_protection: settingsForm.enable_pii_protection,
      });
      setSettings(updated);
      await loadAllAiState();
      onNotify("success", "Global AI settings saved");
    } catch (err) {
      onNotify(
        "error",
        "Failed to save AI settings",
        err instanceof Error ? err.message : undefined
      );
    } finally {
      setSettingsSaving(false);
    }
  };

  const handleSaveProfile = async (taskType: AITaskType) => {
    const profile = profilesMap[taskType];
    if (!profile) return;
    setSavingTaskType(taskType);
    try {
      const saved = await updateAiRoutingProfile(taskType, {
        preferred_category: profile.preferred_category,
        preferred_provider_id: profile.preferred_provider_id || null,
        preferred_model_id: profile.preferred_model_id || null,
        allow_paid_fallback: profile.allow_paid_fallback,
        max_retries: profile.max_retries,
        pii_mode: profile.pii_mode,
        require_output_validation: profile.require_output_validation,
        is_active: profile.is_active,
      });
      setProfilesMap((prev) => ({ ...prev, [taskType]: saved }));
      await loadAllAiState();
      onNotify("success", `Routing profile saved (${taskType})`);
    } catch (err) {
      onNotify(
        "error",
        `Failed to save routing profile (${taskType})`,
        err instanceof Error ? err.message : undefined
      );
    } finally {
      setSavingTaskType(null);
    }
  };

  const handleSaveGuardrail = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!editingGuardrail) return;
    setGuardrailError("");
    const policyKey = editingGuardrail.policy_key.trim();
    if (!policyKey) {
      setGuardrailError("Policy key cannot be blank.");
      return;
    }
    let parsedConfig: Record<string, unknown> = {};
    try {
      const raw = JSON.parse(editingGuardrail.configText || "{}");
      if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
        setGuardrailError("Config JSON must be a JSON object.");
        return;
      }
      parsedConfig = raw;
    } catch {
      setGuardrailError("Invalid JSON in guardrail configuration.");
      return;
    }

    setGuardrailSaving(true);
    try {
      await updateAiGuardrails({
        policy_key: policyKey,
        scope: editingGuardrail.scope,
        config_json: parsedConfig,
        is_enabled: editingGuardrail.is_enabled,
      });
      setEditingGuardrail(null);
      await loadAllAiState();
      onNotify("success", "Guardrail policy saved", policyKey);
    } catch (err) {
      setGuardrailError(
        err instanceof Error ? err.message : "Failed to save guardrail policy."
      );
    } finally {
      setGuardrailSaving(false);
    }
  };

  const handleToggleGuardrail = async (item: AIGuardrailPayload) => {
    try {
      await updateAiGuardrails({
        policy_key: item.policy_key,
        scope: item.scope,
        config_json: item.config_json,
        is_enabled: !item.is_enabled,
      });
      await loadAllAiState();
      onNotify(
        "success",
        !item.is_enabled ? "Guardrail enabled" : "Guardrail disabled",
        item.policy_key
      );
    } catch (err) {
      onNotify(
        "error",
        "Failed to toggle guardrail",
        err instanceof Error ? err.message : undefined
      );
    }
  };

  const handleRollbackConfirm = async () => {
    if (!rollbackTarget) return;
    setRollbackBusy(true);
    try {
      const res = await rollbackAiConfigVersion(rollbackTarget.version_number);
      setRollbackTarget(null);
      setProviderModelsCache({});
      await loadAllAiState();
      onNotify(
        "success",
        `Rolled back to v${res.rolled_back_to}`,
        `Active config version is now v${res.config_version}`
      );
    } catch (err) {
      onNotify(
        "error",
        "Rollback failed",
        err instanceof Error ? err.message : undefined
      );
    } finally {
      setRollbackBusy(false);
    }
  };

  const localProviders = useMemo(
    () => providers.filter((p) => p.category === "local"),
    [providers]
  );
  const cloudProviders = useMemo(
    () => providers.filter((p) => p.category === "cloud"),
    [providers]
  );

  const filteredProbedModels = useMemo(() => {
    const q = wizardModelSearch.trim().toLowerCase();
    return probedModels.filter((m) => {
      if (
        q &&
        !m.model_id.toLowerCase().includes(q) &&
        !(m.display_name || "").toLowerCase().includes(q)
      ) {
        return false;
      }
      if (wizardModelZdrOnly && m.zdr_eligible !== true) return false;
      if (wizardModelCapFilter) {
        const caps = m.capabilities as Record<string, unknown> | undefined;
        if (!caps || !caps[wizardModelCapFilter]) return false;
      }
      return true;
    });
  }, [probedModels, wizardModelSearch, wizardModelCapFilter, wizardModelZdrOnly]);

  const buildProviderColumns = (): DataTableColumn<AIProviderSummary>[] => [
    {
      key: "name",
      header: "Provider",
      render: (row) => (
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
            <span style={{ fontWeight: 600 }}>{row.name}</span>
            <Badge tone="brand">{PROVIDER_TYPE_LABELS[row.provider_type] || row.provider_type}</Badge>
            <Badge tone="neutral">{row.category}</Badge>
            {row.is_default ? <Badge tone="accent">Default</Badge> : null}
          </div>
          <div
            className="fq-mono"
            style={{ fontSize: 11.5, color: "var(--color-ink-muted)", marginTop: 2 }}
          >
            {row.base_url || "Default endpoint"} ·{" "}
            {row.has_api_key ? `Key ${row.key_hint || "stored"}` : "No API key"} · prio{" "}
            {row.priority}
          </div>
        </div>
      ),
    },
    {
      key: "status",
      header: "Status",
      render: (row) => {
        const b = getProviderStatusBadge(row.status, row.is_active);
        return (
          <div>
            <Badge tone={b.tone}>{b.label}</Badge>
            {row.last_error ? (
              <div
                style={{
                  fontSize: 11,
                  color: "var(--color-err)",
                  marginTop: 3,
                  maxWidth: 220,
                  overflow: "hidden",
                  textOverflow: "ellipsis",
                  whiteSpace: "nowrap",
                }}
                title={row.last_error}
              >
                {row.last_error}
              </div>
            ) : null}
          </div>
        );
      },
    },
    {
      key: "selected_model",
      header: "Model / Mode",
      render: (row) => {
        const s = (row.settings_json || {}) as Record<string, unknown>;
        const isOrAuto =
          row.provider_type === "openrouter" &&
          String(s.selection_mode || "auto").toLowerCase() === "auto";
        return (
          <div>
            <code className="fq-mono" style={{ fontSize: 12.5 }}>
              {row.selected_model || (isOrAuto ? "openrouter/free" : "—")}
            </code>
            {row.provider_type === "openrouter" ? (
              <div style={{ marginTop: 3, display: "flex", gap: 4, flexWrap: "wrap" }}>
                <Badge tone="neutral">{isOrAuto ? "AUTO" : "MANUAL"}</Badge>
                {s.paid_fallback ? <Badge tone="warn">Paid fallback</Badge> : null}
              </div>
            ) : null}
          </div>
        );
      },
    },
    {
      key: "privacy",
      header: "Privacy / ZDR",
      render: (row) => {
        if (row.category === "local") {
          return <Badge tone="ok">Local ZDR</Badge>;
        }
        if (row.provider_type === "openrouter") {
          const s = (row.settings_json || {}) as Record<string, unknown>;
          const zdr = s.zdr_required !== false;
          const dc = String(s.data_collection || "deny");
          return (
            <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
              <Badge tone={zdr ? "ok" : "warn"}>{zdr ? "ZDR required" : "ZDR off"}</Badge>
              <Badge tone={dc === "deny" ? "ok" : "warn"}>data: {dc}</Badge>
            </div>
          );
        }
        return (
          <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
            <Badge tone={row.zdr_attested ? "ok" : "warn"}>
              {row.zdr_attested ? "ZDR attested" : "ZDR unattested"}
            </Badge>
            <Badge tone={row.no_training_attested ? "ok" : "warn"}>
              {row.no_training_attested ? "No-training attested" : "Training unattested"}
            </Badge>
          </div>
        );
      },
    },
    {
      key: "last_tested_at",
      header: "Last Tested",
      render: (row) => (
        <span style={{ fontSize: 12, whiteSpace: "nowrap" }}>
          {formatAdminDate(row.last_tested_at)}
        </span>
      ),
    },
    {
      key: "actions",
      header: "",
      align: "right",
      render: (row) => {
        const busy = busyProviderId === row.id;
        return (
          <div className="fq-admin-row-actions">
            <label
              className="fq-admin-switch"
              title={row.is_active ? "Disable provider" : "Enable provider"}
              aria-label={`Toggle ${row.name}`}
            >
              <input
                type="checkbox"
                checked={row.is_active}
                disabled={busy}
                onChange={() => void handleToggleProviderActive(row)}
              />
              <span className="fq-admin-switch-slider" />
            </label>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => openCatalogueDrawer(row)}
              leftIcon={<Layers size={13} aria-hidden="true" />}
            >
              Models
            </Button>
            <Button
              variant="soft"
              size="sm"
              loading={busy}
              onClick={() => void handleTestProvider(row)}
              leftIcon={<FlaskConical size={13} aria-hidden="true" />}
            >
              Test
            </Button>
            <Button
              variant="secondary"
              size="sm"
              loading={busy}
              onClick={() => void handleRefreshProviderModels(row)}
              leftIcon={<RefreshCw size={13} aria-hidden="true" />}
            >
              Sync
            </Button>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => void openEditWizard(row)}
              leftIcon={<Edit3 size={13} aria-hidden="true" />}
            >
              Edit
            </Button>
            <Button
              variant="danger"
              size="sm"
              onClick={() => setDeleteTarget(row)}
              leftIcon={<Trash2 size={13} aria-hidden="true" />}
            >
              Delete
            </Button>
          </div>
        );
      },
    },
  ];

  const catalogueColumns: DataTableColumn<AIModelSummary>[] = [
    {
      key: "model_id",
      header: "Model",
      render: (row) => (
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
            <code className="fq-mono" style={{ fontSize: 12.5, fontWeight: 600 }}>
              {row.model_id}
            </code>
            {catalogueProvider?.selected_model === row.model_id ? (
              <Badge tone="brand">Selected</Badge>
            ) : null}
          </div>
          {row.display_name && row.display_name !== row.model_id ? (
            <div style={{ fontSize: 11.5, color: "var(--color-ink-muted)" }}>
              {row.display_name}
            </div>
          ) : null}
        </div>
      ),
    },
    {
      key: "capabilities",
      header: "Capabilities",
      render: (row) => {
        const caps = formatCapabilitiesList(row.capabilities_json);
        return (
          <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
            {caps.map((cap) => (
              <Badge key={cap} tone="neutral">
                {cap}
              </Badge>
            ))}
          </div>
        );
      },
    },
    {
      key: "context_length",
      header: "Context",
      align: "right",
      render: (row) => (
        <span className="fq-tabular" style={{ fontSize: 12 }}>
          {row.context_length ? row.context_length.toLocaleString() : "—"}
        </span>
      ),
    },
    {
      key: "zdr_eligible",
      header: "Privacy / Tier",
      render: (row) => {
        const isFree =
          Boolean((row.pricing_json as Record<string, unknown>)?.is_free) ||
          row.model_id === "openrouter/free" ||
          row.model_id.endsWith(":free");
        return (
          <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
            <Badge
              tone={
                row.zdr_eligible === true
                  ? "ok"
                  : row.zdr_eligible === false
                    ? "err"
                    : "neutral"
              }
            >
              {row.zdr_eligible === true
                ? "ZDR"
                : row.zdr_eligible === false
                  ? "Non-ZDR"
                  : "Unverified"}
            </Badge>
            {catalogueProvider?.category === "cloud" ? (
              <Badge tone={isFree ? "ok" : "accent"}>{isFree ? "Free" : "Paid"}</Badge>
            ) : null}
          </div>
        );
      },
    },
    {
      key: "actions",
      header: "",
      align: "right",
      render: (row) => (
        <div className="fq-admin-row-actions">
          <Button
            variant="secondary"
            size="sm"
            disabled={catalogueProvider?.selected_model === row.model_id}
            onClick={async () => {
              if (!catalogueProvider) return;
              try {
                const updated = await updateAiProvider(catalogueProvider.id, {
                  selected_model: row.model_id,
                });
                setCatalogueProvider(updated);
                await loadAllAiState();
                onNotify("success", "Default model updated", row.model_id);
              } catch (err) {
                onNotify(
                  "error",
                  "Failed to update default model",
                  err instanceof Error ? err.message : undefined
                );
              }
            }}
          >
            Set default
          </Button>
          <label
            className="fq-admin-switch"
            title={row.is_enabled ? "Disable model" : "Enable model"}
            aria-label={`Enable ${row.model_id}`}
          >
            <input
              type="checkbox"
              checked={row.is_enabled}
              onChange={async () => {
                if (!catalogueProvider) return;
                try {
                  await toggleAiProviderModel(
                    catalogueProvider.id,
                    row.id,
                    !row.is_enabled
                  );
                  await loadCatalogueModels(catalogueProvider.id);
                  onNotify(
                    "success",
                    !row.is_enabled ? "Model enabled" : "Model disabled",
                    row.model_id
                  );
                } catch (err) {
                  onNotify(
                    "error",
                    "Failed to toggle model",
                    err instanceof Error ? err.message : undefined
                  );
                }
              }}
            />
            <span className="fq-admin-switch-slider" />
          </label>
        </div>
      ),
    },
  ];

  const versionColumns: DataTableColumn<AIConfigVersionSummary>[] = [
    {
      key: "version_number",
      header: "Version",
      render: (row) => (
        <Badge tone={masterStatus?.config_version === row.version_number ? "ok" : "brand"}>
          v{row.version_number}
          {masterStatus?.config_version === row.version_number ? " (Current)" : ""}
        </Badge>
      ),
    },
    {
      key: "summary",
      header: "Change Summary",
      render: (row) => (
        <span style={{ fontWeight: 500 }}>{row.summary || "Configuration snapshot"}</span>
      ),
    },
    {
      key: "created_by",
      header: "Actor",
      render: (row) => <span>{row.created_by || "system"}</span>,
    },
    {
      key: "created_at",
      header: "Timestamp",
      render: (row) => (
        <span className="fq-tabular" style={{ fontSize: 12, whiteSpace: "nowrap" }}>
          {formatAdminDate(row.created_at)}
        </span>
      ),
    },
    {
      key: "actions",
      header: "",
      align: "right",
      render: (row) => (
        <Button
          variant="secondary"
          size="sm"
          disabled={masterStatus?.config_version === row.version_number}
          onClick={() => setRollbackTarget(row)}
          leftIcon={<RotateCcw size={13} aria-hidden="true" />}
        >
          Rollback
        </Button>
      ),
    },
  ];

  const guardrailColumns: DataTableColumn<AIGuardrailPayload>[] = [
    {
      key: "policy_key",
      header: "Policy Key",
      render: (row) => (
        <code className="fq-mono" style={{ fontSize: 12.5, fontWeight: 600 }}>
          {row.policy_key}
        </code>
      ),
    },
    {
      key: "scope",
      header: "Scope",
      render: (row) => (
        <Badge
          tone={
            row.scope === "system"
              ? "brand"
              : row.scope === "ai"
                ? "accent"
                : "neutral"
          }
        >
          {row.scope}
        </Badge>
      ),
    },
    {
      key: "config_json",
      header: "Parameters",
      render: (row) => (
        <code
          className="fq-mono"
          style={{
            fontSize: 11.5,
            color: "var(--color-ink-muted)",
            display: "block",
            maxWidth: 380,
            overflow: "hidden",
            textOverflow: "ellipsis",
            whiteSpace: "nowrap",
          }}
          title={JSON.stringify(row.config_json)}
        >
          {JSON.stringify(row.config_json)}
        </code>
      ),
    },
    {
      key: "updated_at",
      header: "Updated",
      render: (row) => (
        <span style={{ fontSize: 12, whiteSpace: "nowrap" }}>
          {formatAdminDate(row.updated_at)}
        </span>
      ),
    },
    {
      key: "actions",
      header: "",
      align: "right",
      render: (row) => (
        <div className="fq-admin-row-actions">
          <label
            className="fq-admin-switch"
            title={row.is_enabled ? "Disable policy" : "Enable policy"}
            aria-label={`Toggle ${row.policy_key}`}
          >
            <input
              type="checkbox"
              checked={row.is_enabled}
              onChange={() => void handleToggleGuardrail(row)}
            />
            <span className="fq-admin-switch-slider" />
          </label>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => {
              setGuardrailError("");
              setEditingGuardrail({
                isNew: false,
                policy_key: row.policy_key,
                scope: row.scope,
                is_enabled: row.is_enabled,
                configText: JSON.stringify(row.config_json || {}, null, 2),
              });
            }}
            leftIcon={<Edit3 size={13} aria-hidden="true" />}
          >
            Edit
          </Button>
        </div>
      ),
    },
  ];

  const wizardWizardProviderOptions =
    wizard.category === "local" ? LOCAL_PROVIDER_TYPES : CLOUD_PROVIDER_TYPES;

  return (
    <div className="fq-admin-stack">
      <div className="fq-admin-view-head" style={{ marginBottom: 2 }}>
        <div>
          <h1 className="fq-admin-view-title">AI Models &amp; Routing</h1>
          <p className="fq-admin-view-subtitle">
            Manage local &amp; cloud AI providers, dynamic model catalogues, privacy &amp; ZDR
            policies, per-task routing profiles, guardrails, and configuration snapshots.
          </p>
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <Button
            variant="soft"
            size="md"
            loading={loading}
            onClick={() => void loadAllAiState()}
            leftIcon={<RefreshCw size={14} aria-hidden="true" />}
          >
            Refresh
          </Button>
          <Button
            variant="primary"
            size="md"
            onClick={() => openCreateWizard("local")}
            leftIcon={<Plus size={15} aria-hidden="true" />}
          >
            Add Provider
          </Button>
        </div>
      </div>

      {/* Master Category Status Banner (env-controlled, read-only) */}
      <Card
        title="Master Category Status"
        subtitle={
          <>
            Environment-controlled switches (<code>LOCAL_MODELS</code> &amp;{" "}
            <code>CLOUD_MODELS</code> are read-only here)
          </>
        }
        actions={
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
            <Badge tone="brand">
              Config v{masterStatus?.config_version ?? settings?.config_version ?? "—"}
            </Badge>
            <Badge tone={masterStatus?.encryption_configured ? "ok" : "warn"}>
              {masterStatus?.encryption_configured
                ? `Secrets: ${masterStatus.encryption_key_source}`
                : `Encryption: ${masterStatus?.encryption_key_source || "unconfigured"}`}
            </Badge>
          </div>
        }
      >
        <div className="fq-admin-posture-grid">
          <div className="fq-admin-posture-card">
            <span className="fq-admin-posture-label">LOCAL_MODELS (Env)</span>
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <Badge tone={masterStatus?.local_models_enabled ? "ok" : "err"}>
                {masterStatus?.local_models_enabled ? "Enabled" : "Disabled"}
              </Badge>
              <span style={{ fontSize: 12, color: "var(--color-ink-muted)" }}>
                {localProviders.length} configured
              </span>
            </div>
          </div>
          <div className="fq-admin-posture-card">
            <span className="fq-admin-posture-label">CLOUD_MODELS (Env)</span>
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <Badge tone={masterStatus?.cloud_models_enabled ? "ok" : "err"}>
                {masterStatus?.cloud_models_enabled ? "Enabled" : "Disabled"}
              </Badge>
              <span style={{ fontSize: 12, color: "var(--color-ink-muted)" }}>
                {cloudProviders.length} configured
              </span>
            </div>
          </div>
          <div className="fq-admin-posture-card">
            <span className="fq-admin-posture-label">Default Routing Mode</span>
            <span className="fq-admin-posture-value">
              {masterStatus?.default_routing_mode ?? settings?.default_routing_mode ?? "auto"}
            </span>
          </div>
          <div className="fq-admin-posture-card">
            <span className="fq-admin-posture-label">Cloud Privacy Enforcement</span>
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              <Badge tone={masterStatus?.require_zdr_for_cloud ? "ok" : "warn"}>
                {masterStatus?.require_zdr_for_cloud ? "ZDR required" : "ZDR optional"}
              </Badge>
              <Badge tone={masterStatus?.deny_training_providers ? "ok" : "warn"}>
                {masterStatus?.deny_training_providers ? "No-training" : "Training allowed"}
              </Badge>
            </div>
          </div>
        </div>
        {masterStatus && !masterStatus.encryption_configured ? (
          <div className="fq-admin-alert fq-admin-alert-warn" style={{ marginTop: 12 }}>
            Dedicated secret encryption key (<code>AI_ENCRYPTION_KEY</code> /{" "}
            <code>MCP_KEY_PEPPER</code>) is not explicitly configured (
            <code>{masterStatus.encryption_key_source}</code>). Set a stable key in production
            before saving cloud API keys.
          </div>
        ) : null}
      </Card>

      {/* Section switcher */}
      <div className="fq-admin-ai-tabs" role="tablist" aria-label="AI Management sections">
        <Button
          variant={section === "providers" ? "primary" : "secondary"}
          size="sm"
          role="tab"
          aria-selected={section === "providers"}
          onClick={() => setSection("providers")}
          leftIcon={<Cpu size={14} aria-hidden="true" />}
        >
          Providers &amp; Models ({providers.length})
        </Button>
        <Button
          variant={section === "routing" ? "primary" : "secondary"}
          size="sm"
          role="tab"
          aria-selected={section === "routing"}
          onClick={() => setSection("routing")}
          leftIcon={<SlidersHorizontal size={14} aria-hidden="true" />}
        >
          Settings &amp; Routing Profiles
        </Button>
        <Button
          variant={section === "guardrails" ? "primary" : "secondary"}
          size="sm"
          role="tab"
          aria-selected={section === "guardrails"}
          onClick={() => setSection("guardrails")}
          leftIcon={<Shield size={14} aria-hidden="true" />}
        >
          Privacy &amp; Guardrails ({guardrails.length})
        </Button>
        <Button
          variant={section === "versions" ? "primary" : "secondary"}
          size="sm"
          role="tab"
          aria-selected={section === "versions"}
          onClick={() => setSection("versions")}
          leftIcon={<History size={14} aria-hidden="true" />}
        >
          Config Versions ({versions.length})
        </Button>
      </div>

      {/* SECTION: Providers */}
      {section === "providers" ? (
        <div className="fq-admin-stack">
          <Card
            title="Local Models"
            subtitle="Zero-egress local inference runtimes (Ollama, LM Studio, vLLM, Custom Local)"
            padding="none"
            actions={
              <Badge tone={masterStatus?.local_models_enabled ? "ok" : "warn"}>
                {masterStatus?.local_models_enabled ? "Category Active" : "Disabled by Env"}
              </Badge>
            }
          >
            <DataTable
              columns={buildProviderColumns()}
              rows={localProviders}
              rowKey="id"
              loading={loading}
              emptyTitle="No local providers configured"
              emptyDescription="Add Ollama, LM Studio, vLLM, or a custom local OpenAI-compatible runtime."
              emptyAction={
                <Button variant="primary" size="sm" onClick={() => openCreateWizard("local")}>
                  Add Local Provider
                </Button>
              }
            />
          </Card>

          <Card
            title="Cloud Models"
            subtitle="Remote cloud providers with ZDR/no-training enforcement and OpenRouter free-first routing"
            padding="none"
            actions={
              <Badge tone={masterStatus?.cloud_models_enabled ? "ok" : "warn"}>
                {masterStatus?.cloud_models_enabled ? "Category Active" : "Disabled by Env"}
              </Badge>
            }
          >
            <DataTable
              columns={buildProviderColumns()}
              rows={cloudProviders}
              rowKey="id"
              loading={loading}
              emptyTitle="No cloud providers configured"
              emptyDescription="Add OpenRouter, Gemini, Sarvam, OpenAI, Groq, or a custom cloud endpoint."
              emptyAction={
                <Button variant="primary" size="sm" onClick={() => openCreateWizard("cloud")}>
                  Add Cloud Provider
                </Button>
              }
            />
          </Card>
        </div>
      ) : null}

      {/* SECTION: Global Settings & Per-Task Routing Profiles */}
      {section === "routing" ? (
        <div className="fq-admin-stack">
          <Card
            title="Global AI Control Plane Settings"
            subtitle={
              settings?.updated_at
                ? `Last updated ${formatAdminDate(settings.updated_at)}${settings.updated_by ? ` by ${settings.updated_by}` : ""}`
                : "Applied immediately to AI router candidate selection and guardrails"
            }
          >
            <form onSubmit={handleSaveGlobalSettings} style={{ display: "grid", gap: 16 }}>
              <div className="fq-admin-two-col" style={{ marginBottom: 0 }}>
                <Select
                  label="Default Routing Mode"
                  value={settingsForm.default_routing_mode}
                  onChange={(e) =>
                    setSettingsForm((prev) => ({
                      ...prev,
                      default_routing_mode: e.target.value as AIRoutingMode,
                    }))
                  }
                  options={[
                    { value: "auto", label: "auto (Free & local-first smart routing)" },
                    { value: "local_only", label: "local_only (Strict on-host only)" },
                    { value: "cloud_only", label: "cloud_only (Cloud providers only)" },
                    { value: "local_first", label: "local_first (Prefer local, fallback cloud)" },
                    { value: "cloud_first", label: "cloud_first (Prefer cloud, fallback local)" },
                  ]}
                />
                <Input
                  label="Default Request Timeout (seconds, 5–600)"
                  type="number"
                  min={5}
                  max={600}
                  required
                  value={settingsForm.default_timeout_seconds}
                  onChange={(e) =>
                    setSettingsForm((prev) => ({
                      ...prev,
                      default_timeout_seconds: e.target.value,
                    }))
                  }
                />
              </div>

              <div className="fq-admin-two-col" style={{ marginBottom: 0 }}>
                <Input
                  label="Monthly Budget Cap (USD, blank = unlimited)"
                  type="number"
                  step="0.01"
                  min={0}
                  value={settingsForm.monthly_budget_usd}
                  onChange={(e) =>
                    setSettingsForm((prev) => ({
                      ...prev,
                      monthly_budget_usd: e.target.value,
                    }))
                  }
                  placeholder="Unlimited"
                />
                <Input
                  label="Daily Budget Cap (USD, blank = unlimited)"
                  type="number"
                  step="0.01"
                  min={0}
                  value={settingsForm.daily_budget_usd}
                  onChange={(e) =>
                    setSettingsForm((prev) => ({
                      ...prev,
                      daily_budget_usd: e.target.value,
                    }))
                  }
                  placeholder="Unlimited"
                />
              </div>

              <div className="fq-admin-pref-group" style={{ marginBottom: 0 }}>
                <label className="fq-admin-pref-row">
                  <div>
                    <span className="fq-admin-pref-title">Require ZDR for Cloud</span>
                    <span className="fq-admin-pref-desc">
                      Block cloud providers/models without Zero Data Retention eligibility or admin
                      ZDR attestation
                    </span>
                  </div>
                  <span className="fq-admin-switch">
                    <input
                      type="checkbox"
                      checked={settingsForm.require_zdr_for_cloud}
                      onChange={(e) =>
                        setSettingsForm((prev) => ({
                          ...prev,
                          require_zdr_for_cloud: e.target.checked,
                        }))
                      }
                    />
                    <span className="fq-admin-switch-slider" />
                  </span>
                </label>

                <label className="fq-admin-pref-row">
                  <div>
                    <span className="fq-admin-pref-title">Deny Training Providers</span>
                    <span className="fq-admin-pref-desc">
                      Require OpenRouter data_collection=&apos;deny&apos; and explicit no-training
                      attestation on other cloud providers
                    </span>
                  </div>
                  <span className="fq-admin-switch">
                    <input
                      type="checkbox"
                      checked={settingsForm.deny_training_providers}
                      onChange={(e) =>
                        setSettingsForm((prev) => ({
                          ...prev,
                          deny_training_providers: e.target.checked,
                        }))
                      }
                    />
                    <span className="fq-admin-switch-slider" />
                  </span>
                </label>

                <label className="fq-admin-pref-row">
                  <div>
                    <span className="fq-admin-pref-title">Enable PII Protection</span>
                    <span className="fq-admin-pref-desc">
                      Apply per-task PII redaction or external-egress blocking before calling cloud
                      models
                    </span>
                  </div>
                  <span className="fq-admin-switch">
                    <input
                      type="checkbox"
                      checked={settingsForm.enable_pii_protection}
                      onChange={(e) =>
                        setSettingsForm((prev) => ({
                          ...prev,
                          enable_pii_protection: e.target.checked,
                        }))
                      }
                    />
                    <span className="fq-admin-switch-slider" />
                  </span>
                </label>
              </div>

              <div style={{ display: "flex", justifyContent: "flex-end" }}>
                <Button
                  type="submit"
                  variant="primary"
                  loading={settingsSaving}
                  leftIcon={<Save size={14} aria-hidden="true" />}
                >
                  Save Global AI Settings
                </Button>
              </div>
            </form>
          </Card>

          <Card
            title="Per-Task Routing & Fallback Profiles"
            subtitle="Configure category preference, pinned provider/model, paid fallback, retries, and PII policy per task type"
          >
            <div className="fq-admin-stack">
              {AI_TASK_TYPES.map((task) => {
                const taskType = task as AITaskType;
                const profile = profilesMap[taskType] || createDefaultProfile(taskType);
                const selectedPid = profile.preferred_provider_id || "";
                const modelOptions = selectedPid ? providerModelsCache[selectedPid] || [] : [];

                const updateLocalProfile = (patch: Partial<AIRoutingProfilePayload>) => {
                  setProfilesMap((prev) => ({
                    ...prev,
                    [taskType]: {
                      ...(prev[taskType] || createDefaultProfile(taskType)),
                      ...patch,
                    },
                  }));
                };

                return (
                  <div
                    key={taskType}
                    style={{
                      border: "1px solid var(--color-border)",
                      borderRadius: "var(--radius-md)",
                      padding: 14,
                      background: "var(--color-subtle)",
                      display: "grid",
                      gap: 12,
                    }}
                  >
                    <div
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: 12,
                        flexWrap: "wrap",
                      }}
                    >
                      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                        <code className="fq-mono" style={{ fontWeight: 700, fontSize: 13 }}>
                          {taskType}
                        </code>
                        <Badge tone={profile.is_active ? "ok" : "neutral"}>
                          {profile.is_active ? "Active" : "Inactive"}
                        </Badge>
                      </div>
                      <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                        <label
                          style={{
                            display: "inline-flex",
                            alignItems: "center",
                            gap: 6,
                            fontSize: 12,
                            cursor: "pointer",
                          }}
                        >
                          <input
                            type="checkbox"
                            checked={profile.is_active}
                            onChange={(e) =>
                              updateLocalProfile({ is_active: e.target.checked })
                            }
                          />
                          Enabled
                        </label>
                        <Button
                          variant="secondary"
                          size="sm"
                          loading={savingTaskType === taskType}
                          onClick={() => void handleSaveProfile(taskType)}
                          leftIcon={<Save size={13} aria-hidden="true" />}
                        >
                          Save
                        </Button>
                      </div>
                    </div>

                    <div
                      style={{
                        display: "grid",
                        gridTemplateColumns: "repeat(auto-fit, minmax(175px, 1fr))",
                        gap: 10,
                      }}
                    >
                      <Select
                        label="Preferred Category"
                        value={profile.preferred_category}
                        onChange={(e) =>
                          updateLocalProfile({
                            preferred_category: e.target.value as AIPreferredCategory,
                          })
                        }
                        options={[
                          { value: "auto", label: "auto" },
                          { value: "local", label: "local (prefer)" },
                          { value: "cloud", label: "cloud (prefer)" },
                          { value: "local_only", label: "local_only (strict)" },
                          { value: "cloud_only", label: "cloud_only (strict)" },
                        ]}
                      />
                      <Select
                        label="Preferred Provider"
                        value={selectedPid}
                        onChange={(e) => {
                          const nextPid = e.target.value || null;
                          updateLocalProfile({
                            preferred_provider_id: nextPid,
                            preferred_model_id: null,
                          });
                        }}
                        options={[
                          { value: "", label: "Any eligible provider" },
                          ...providers.map((p) => ({
                            value: p.id,
                            label: `${p.name} (${p.provider_type})`,
                          })),
                        ]}
                      />
                      <Select
                        label="Preferred Model"
                        value={profile.preferred_model_id || ""}
                        disabled={!selectedPid}
                        onChange={(e) =>
                          updateLocalProfile({
                            preferred_model_id: e.target.value || null,
                          })
                        }
                        options={[
                          {
                            value: "",
                            label: selectedPid
                              ? "Provider default / auto"
                              : "Select provider first",
                          },
                          ...modelOptions.map((m) => ({
                            value: m.id,
                            label: m.model_id,
                          })),
                        ]}
                      />
                      <Select
                        label="PII Policy"
                        value={profile.pii_mode}
                        onChange={(e) =>
                          updateLocalProfile({
                            pii_mode: e.target.value as AIPiiMode,
                          })
                        }
                        options={[
                          { value: "redact_sensitive", label: "redact_sensitive" },
                          { value: "block_external", label: "block_external" },
                          { value: "none", label: "none" },
                        ]}
                      />
                      <Input
                        label="Max Retries (0–10)"
                        type="number"
                        min={0}
                        max={10}
                        value={String(profile.max_retries ?? 2)}
                        onChange={(e) =>
                          updateLocalProfile({
                            max_retries: Math.max(
                              0,
                              Math.min(10, Math.trunc(Number(e.target.value) || 0))
                            ),
                          })
                        }
                      />
                    </div>

                    <div style={{ display: "flex", gap: 18, flexWrap: "wrap", fontSize: 12.5 }}>
                      <label
                        style={{
                          display: "inline-flex",
                          alignItems: "center",
                          gap: 6,
                          cursor: "pointer",
                        }}
                      >
                        <input
                          type="checkbox"
                          checked={profile.allow_paid_fallback}
                          onChange={(e) =>
                            updateLocalProfile({ allow_paid_fallback: e.target.checked })
                          }
                        />
                        Allow paid fallback
                      </label>
                      <label
                        style={{
                          display: "inline-flex",
                          alignItems: "center",
                          gap: 6,
                          cursor: "pointer",
                        }}
                      >
                        <input
                          type="checkbox"
                          checked={profile.require_output_validation}
                          onChange={(e) =>
                            updateLocalProfile({
                              require_output_validation: e.target.checked,
                            })
                          }
                        />
                        Require strict output validation
                      </label>
                    </div>
                  </div>
                );
              })}
            </div>
          </Card>
        </div>
      ) : null}

      {/* SECTION: Guardrails */}
      {section === "guardrails" ? (
        <Card
          title="Privacy & Guardrail Policies"
          subtitle="System, AI input/privacy, and output validation policies"
          padding="none"
          actions={
            <Button
              variant="secondary"
              size="sm"
              onClick={() => {
                setGuardrailError("");
                setEditingGuardrail({
                  isNew: true,
                  policy_key: "",
                  scope: "ai",
                  is_enabled: true,
                  configText: "{}",
                });
              }}
              leftIcon={<Plus size={13} aria-hidden="true" />}
            >
              Add Guardrail
            </Button>
          }
        >
          <DataTable
            columns={guardrailColumns}
            rows={guardrails}
            rowKey="policy_key"
            loading={loading}
            emptyTitle="No guardrail policies configured"
            emptyDescription="Create or inspect guardrail rules for system, AI, and output scopes."
          />
        </Card>
      ) : null}

      {/* SECTION: Config Versions & Rollback */}
      {section === "versions" ? (
        <Card
          title="Configuration Version History"
          subtitle="Immutable AI configuration snapshots with one-click rollback"
          padding="none"
        >
          <DataTable
            columns={versionColumns}
            rows={versions}
            rowKey="version_number"
            loading={loading}
            emptyTitle="No configuration versions recorded yet"
            emptyDescription="Snapshots are created automatically whenever AI configuration changes."
          />
        </Card>
      ) : null}

      {/* Dynamic Model Catalogue Drawer */}
      <Drawer
        open={Boolean(catalogueProvider)}
        onClose={() => setCatalogueProvider(null)}
        resizable
        minWidth={420}
        storageKey="feeliq.admin.modelCatalogueWidth"
        title={
          catalogueProvider
            ? `Model Catalogue · ${catalogueProvider.name}`
            : "Model Catalogue"
        }
        width="min(780px, 95vw)"
        footer={
          <div style={{ display: "flex", justifyContent: "space-between", width: "100%" }}>
            <Button
              variant="soft"
              size="sm"
              loading={busyProviderId === catalogueProvider?.id}
              onClick={() => {
                if (catalogueProvider) {
                  void handleRefreshProviderModels(catalogueProvider);
                }
              }}
              leftIcon={<RefreshCw size={13} aria-hidden="true" />}
            >
              Sync from Provider
            </Button>
            <Button variant="secondary" onClick={() => setCatalogueProvider(null)}>
              Close
            </Button>
          </div>
        }
      >
        {catalogueProvider ? (
          <div className="fq-admin-stack">
            <div className="fq-admin-toolbar" style={{ marginBottom: 0 }}>
              <div className="fq-admin-filters" style={{ width: "100%" }}>
                <div className="fq-admin-filter-search">
                  <Input
                    aria-label="Search synced models"
                    type="search"
                    placeholder="Search model ID or name"
                    value={catalogueSearch}
                    onChange={(e) => {
                      const val = e.target.value;
                      setCatalogueSearch(val);
                      void loadCatalogueModels(catalogueProvider.id, { q: val });
                    }}
                    leftAddon={<Search size={14} aria-hidden="true" />}
                  />
                </div>
                <div className="fq-admin-filter-control">
                  <Select
                    aria-label="Filter by capability"
                    value={catalogueCapFilter}
                    onChange={(e) => {
                      const cap = e.target.value;
                      setCatalogueCapFilter(cap);
                      void loadCatalogueModels(catalogueProvider.id, { capability: cap });
                    }}
                    options={[
                      { value: "", label: "All capabilities" },
                      ...CAPABILITY_KEYS.map((cap) => ({ value: cap, label: cap })),
                    ]}
                  />
                </div>
                <label
                  style={{
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 6,
                    fontSize: 12.5,
                    cursor: "pointer",
                  }}
                >
                  <input
                    type="checkbox"
                    checked={catalogueZdrOnly}
                    onChange={(e) => {
                      const checked = e.target.checked;
                      setCatalogueZdrOnly(checked);
                      void loadCatalogueModels(catalogueProvider.id, { zdr_only: checked });
                    }}
                  />
                  ZDR eligible only
                </label>
              </div>
            </div>

            <DataTable
              columns={catalogueColumns}
              rows={catalogueModels}
              rowKey="id"
              compact
              loading={catalogueLoading}
              emptyTitle="No matching models"
              emptyDescription="Adjust filters or click Sync from Provider to fetch available models."
            />
          </div>
        ) : null}
      </Drawer>

      {/* 7-Step Add / Edit Provider Wizard Modal */}
      <Modal
        open={wizardOpen}
        onClose={() => setWizardOpen(false)}
        title={
          editingProvider
            ? `Edit Provider · ${editingProvider.name}`
            : "Add AI Provider (7-Step Wizard)"
        }
        description={`Step ${wizardStep + 1} of ${WIZARD_STEPS.length}: ${WIZARD_STEPS[wizardStep]}`}
        size="lg"
        closeOnBackdrop={false}
        footer={
          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              width: "100%",
              gap: 8,
            }}
          >
            <Button variant="secondary" onClick={() => setWizardOpen(false)}>
              Cancel
            </Button>
            <div style={{ display: "flex", gap: 8 }}>
              <Button
                variant="secondary"
                disabled={wizardStep === 0}
                onClick={() => {
                  setWizardError("");
                  setWizardStep((s) => Math.max(0, s - 1));
                }}
              >
                Back
              </Button>
              {wizardStep < WIZARD_STEPS.length - 1 ? (
                <Button
                  variant="primary"
                  onClick={() => {
                    setWizardError("");
                    if (wizardStep === 1 && !wizard.name.trim()) {
                      setWizardError("Provider name cannot be blank.");
                      return;
                    }
                    if (wizardStep === 2) {
                      if (hostChangeNeedsKey) {
                        setWizardError(
                          "Supply a new API key or check 'Clear stored API key' when changing base_url host or scheme."
                        );
                        return;
                      }
                      const hdrs = parseWizardExtraHeaders();
                      if (!hdrs.ok) {
                        setWizardError(hdrs.error || "Invalid extra headers JSON.");
                        return;
                      }
                    }
                    if (wizardStep === 4 && openrouterPrivacyConflict) {
                      setWizardError(openrouterPrivacyConflict);
                      return;
                    }
                    setWizardStep((s) => Math.min(WIZARD_STEPS.length - 1, s + 1));
                  }}
                >
                  Next
                </Button>
              ) : (
                <Button
                  variant="primary"
                  loading={wizardSaving}
                  onClick={() => void handleWizardSave()}
                >
                  {editingProvider ? "Save Changes" : "Create Provider"}
                </Button>
              )}
            </div>
          </div>
        }
      >
        <div style={{ display: "grid", gap: 16 }}>
          {/* Stepper Bar */}
          <div className="fq-admin-wizard-steps" aria-label="Wizard progress">
            {WIZARD_STEPS.map((label, idx) => {
              const active = idx === wizardStep;
              const done = idx < wizardStep;
              return (
                <button
                  key={label}
                  type="button"
                  className={`fq-admin-wizard-step ${
                    active ? "is-active" : done ? "is-done" : ""
                  }`}
                  onClick={() => {
                    setWizardError("");
                    setWizardStep(idx);
                  }}
                >
                  <span className="fq-admin-wizard-num">{idx + 1}</span>
                  <span>{label}</span>
                </button>
              );
            })}
          </div>

          {/* Step 1: Category */}
          {wizardStep === 0 ? (
            <div className="fq-admin-stack">
              {editingProvider ? (
                <div className="fq-admin-alert fq-admin-alert-warn">
                  Category (<code>{editingProvider.category}</code>) cannot be changed on an
                  existing provider.
                </div>
              ) : null}
              <div className="fq-admin-two-col" style={{ marginBottom: 0 }}>
                <button
                  type="button"
                  disabled={Boolean(editingProvider)}
                  onClick={() => {
                    setProbeResult(null);
                    setProbedModels([]);
                    setWizard((prev) => ({
                      ...prev,
                      category: "local",
                      providerType: "ollama",
                      baseUrl: PROVIDER_DEFAULT_URLS.ollama,
                      selectedModel: "",
                    }));
                  }}
                  className={`fq-admin-choice-card ${
                    wizard.category === "local" ? "is-selected" : ""
                  }`}
                >
                  <div style={{ fontWeight: 700, fontSize: 14 }}>Local Models</div>
                  <div style={{ fontSize: 12.5, color: "var(--color-ink-muted)", marginTop: 4 }}>
                    Zero external egress. Connect Ollama, LM Studio, vLLM, or a custom local
                    OpenAI-compatible server.
                  </div>
                </button>
                <button
                  type="button"
                  disabled={Boolean(editingProvider)}
                  onClick={() => {
                    setProbeResult(null);
                    setProbedModels([]);
                    setWizard((prev) => ({
                      ...prev,
                      category: "cloud",
                      providerType: "openrouter",
                      baseUrl: PROVIDER_DEFAULT_URLS.openrouter,
                      selectedModel: "",
                    }));
                  }}
                  className={`fq-admin-choice-card ${
                    wizard.category === "cloud" ? "is-selected" : ""
                  }`}
                >
                  <div style={{ fontWeight: 700, fontSize: 14 }}>Cloud Models</div>
                  <div style={{ fontSize: 12.5, color: "var(--color-ink-muted)", marginTop: 4 }}>
                    Remote inference via OpenRouter (AUTO free-first &amp; ZDR), Gemini, Sarvam,
                    OpenAI, Groq, or custom cloud.
                  </div>
                </button>
              </div>
            </div>
          ) : null}

          {/* Step 2: Provider Type & Metadata */}
          {wizardStep === 1 ? (
            <div style={{ display: "grid", gap: 14 }}>
              <Select
                label="Provider Adapter"
                disabled={Boolean(editingProvider)}
                value={wizard.providerType}
                onChange={(e) => {
                  const nextType = e.target.value as AIProviderType;
                  setProbeResult(null);
                  setProbedModels([]);
                  setWizard((prev) => ({
                    ...prev,
                    providerType: nextType,
                    baseUrl: PROVIDER_DEFAULT_URLS[nextType] ?? "",
                    selectedModel: "",
                  }));
                }}
                options={wizardWizardProviderOptions.map((pt) => ({
                  value: pt,
                  label: PROVIDER_TYPE_LABELS[pt as AIProviderType] || pt,
                }))}
              />
              <Input
                label="Display Name"
                required
                maxLength={100}
                value={wizard.name}
                onChange={(e) =>
                  setWizard((prev) => ({ ...prev, name: e.target.value }))
                }
                placeholder={
                  wizard.category === "local"
                    ? "e.g. Local Ollama (Workstation)"
                    : "e.g. OpenRouter Free-First"
                }
              />
              <div className="fq-admin-two-col" style={{ marginBottom: 0 }}>
                <Input
                  label="Priority (lower = preferred first)"
                  type="number"
                  min={0}
                  max={10000}
                  value={wizard.priority}
                  onChange={(e) =>
                    setWizard((prev) => ({ ...prev, priority: e.target.value }))
                  }
                />
                <div style={{ display: "flex", flexDirection: "column", justifyContent: "center", gap: 8 }}>
                  <label style={{ display: "inline-flex", alignItems: "center", gap: 8, fontSize: 13 }}>
                    <input
                      type="checkbox"
                      checked={wizard.isActive}
                      onChange={(e) =>
                        setWizard((prev) => ({ ...prev, isActive: e.target.checked }))
                      }
                    />
                    Provider is active
                  </label>
                  <label style={{ display: "inline-flex", alignItems: "center", gap: 8, fontSize: 13 }}>
                    <input
                      type="checkbox"
                      checked={wizard.isDefault}
                      onChange={(e) =>
                        setWizard((prev) => ({ ...prev, isDefault: e.target.checked }))
                      }
                    />
                    Default provider for {wizard.category} category
                  </label>
                </div>
              </div>
            </div>
          ) : null}

          {/* Step 3: Endpoint & Credentials */}
          {wizardStep === 2 ? (
            <div style={{ display: "grid", gap: 14 }}>
              <Input
                label="Base URL"
                value={wizard.baseUrl}
                onChange={(e) =>
                  setWizard((prev) => ({ ...prev, baseUrl: e.target.value }))
                }
                placeholder={
                  PROVIDER_DEFAULT_URLS[wizard.providerType] || "https://api.example.com/v1"
                }
                hint={
                  wizard.category === "cloud"
                    ? "Cloud URLs must use https:// or http:// on public hosts (private/loopback IPs are blocked)."
                    : "Local runtime URL (e.g. http://localhost:11434)."
                }
              />

              <div>
                <Input
                  label={
                    editingProvider?.has_api_key
                      ? `API Key (stored: ${editingProvider.key_hint || "configured"})`
                      : "API Key (optional for local runtimes)"
                  }
                  type="password"
                  autoComplete="new-password"
                  value={wizard.apiKey}
                  disabled={wizard.clearApiKey}
                  onChange={(e) =>
                    setWizard((prev) => ({ ...prev, apiKey: e.target.value }))
                  }
                  placeholder={
                    editingProvider?.has_api_key
                      ? "Leave blank to keep stored key"
                      : "Paste secret key (stored encrypted at rest)"
                  }
                />
                {editingProvider?.has_api_key ? (
                  <label
                    style={{
                      display: "inline-flex",
                      alignItems: "center",
                      gap: 8,
                      fontSize: 12.5,
                      marginTop: 8,
                      cursor: "pointer",
                    }}
                  >
                    <input
                      type="checkbox"
                      checked={wizard.clearApiKey}
                      onChange={(e) =>
                        setWizard((prev) => ({
                          ...prev,
                          clearApiKey: e.target.checked,
                          apiKey: e.target.checked ? "" : prev.apiKey,
                        }))
                      }
                    />
                    Clear stored API key (<code>clear_api_key</code>)
                  </label>
                ) : null}
              </div>

              {hostChangeNeedsKey ? (
                <div className="fq-admin-alert fq-admin-alert-warn" role="alert">
                  You changed the <code>base_url</code> host or scheme on a provider with a stored
                  API key. Supply a new <code>api_key</code> or check{" "}
                  <strong>Clear stored API key</strong> before probing or saving (prevents leaking
                  stored credentials to a different host).
                </div>
              ) : null}

              <Textarea
                label="Extra HTTP Headers (JSON object, optional)"
                mono
                rows={3}
                value={wizard.extraHeadersText}
                onChange={(e) =>
                  setWizard((prev) => ({ ...prev, extraHeadersText: e.target.value }))
                }
                placeholder='{"HTTP-Referer": "https://feeliq.local"}'
              />
            </div>
          ) : null}

          {/* Step 4: Fetch Available Models */}
          {wizardStep === 3 ? (
            <div style={{ display: "grid", gap: 14 }}>
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 12,
                  flexWrap: "wrap",
                }}
              >
                <div style={{ fontSize: 13, color: "var(--color-ink-muted)" }}>
                  Probe the endpoint to discover available models, capabilities, and ZDR status.
                </div>
                <Button
                  variant="dark"
                  loading={probing}
                  disabled={hostChangeNeedsKey}
                  onClick={() => void handleWizardProbe()}
                  leftIcon={<FlaskConical size={14} aria-hidden="true" />}
                >
                  Fetch Available Models
                </Button>
              </div>

              {probeResult ? (
                <div
                  className={`fq-admin-alert ${
                    probeResult.ok ? "fq-admin-alert-ok" : "fq-admin-alert-err"
                  }`}
                >
                  <strong>{probeResult.ok ? "Probe succeeded" : "Probe failed"}:</strong>{" "}
                  {probeResult.message || probeResult.status} · {probeResult.latency_ms} ms ·{" "}
                  {probeResult.discovered_models} model(s)
                </div>
              ) : null}

              {probedModels.length > 0 ? (
                <div
                  style={{
                    maxHeight: 240,
                    overflowY: "auto",
                    border: "1px solid var(--color-border)",
                    borderRadius: "var(--radius-md)",
                    padding: 10,
                    display: "grid",
                    gap: 8,
                  }}
                >
                  {probedModels.slice(0, 60).map((m) => (
                    <div
                      key={m.model_id}
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: 8,
                        borderBottom: "1px solid var(--color-border-soft)",
                        paddingBottom: 6,
                      }}
                    >
                      <div>
                        <code className="fq-mono" style={{ fontSize: 12, fontWeight: 600 }}>
                          {m.model_id}
                        </code>
                        <div style={{ display: "flex", gap: 4, flexWrap: "wrap", marginTop: 2 }}>
                          {formatCapabilitiesList(m.capabilities).map((c) => (
                            <Badge key={c} tone="neutral">
                              {c}
                            </Badge>
                          ))}
                        </div>
                      </div>
                      {m.zdr_eligible !== undefined && m.zdr_eligible !== null ? (
                        <Badge tone={m.zdr_eligible ? "ok" : "warn"}>
                          {m.zdr_eligible ? "ZDR" : "Non-ZDR"}
                        </Badge>
                      ) : null}
                    </div>
                  ))}
                  {probedModels.length > 60 ? (
                    <div style={{ fontSize: 12, color: "var(--color-ink-muted)" }}>
                      Showing 60 of {probedModels.length} discovered models. Use Step 5 to search
                      all discovered models.
                    </div>
                  ) : null}
                </div>
              ) : (
                <div style={{ fontSize: 12.5, color: "var(--color-ink-muted)" }}>
                  No models probed yet. Click <strong>Fetch Available Models</strong> or continue
                  to enter a model ID manually.
                </div>
              )}
            </div>
          ) : null}

          {/* Step 5: Select Model & Provider Policy */}
          {wizardStep === 4 ? (
            <div style={{ display: "grid", gap: 14 }}>
              {wizard.providerType === "openrouter" ? (
                <div
                  style={{
                    border: "1px solid var(--color-border)",
                    borderRadius: "var(--radius-md)",
                    padding: 12,
                    background: "var(--color-subtle)",
                    display: "grid",
                    gap: 12,
                  }}
                >
                  <div style={{ fontWeight: 700, fontSize: 13 }}>
                    OpenRouter Smart Routing &amp; Privacy
                  </div>

                  <Select
                    label="Model Selection Mode"
                    value={wizard.openrouterSelectionMode}
                    onChange={(e) => {
                      const nextMode = e.target.value as "auto" | "manual";
                      setWizard((prev) => ({
                        ...prev,
                        openrouterSelectionMode: nextMode,
                        selectedModel: nextMode === "auto" ? "" : prev.selectedModel,
                      }));
                    }}
                    options={[
                      {
                        value: "auto",
                        label: "AUTO (free-first via openrouter/free + optional paid fallback)",
                      },
                      {
                        value: "manual",
                        label: "MANUAL (pin a specific OpenRouter model)",
                      },
                    ]}
                  />

                  {wizard.openrouterSelectionMode === "auto" ? (
                    <div className="fq-admin-two-col" style={{ marginBottom: 0 }}>
                      <Input
                        label="Free Retries Before Fallback"
                        type="number"
                        min={0}
                        max={10}
                        value={wizard.openrouterFreeRetries}
                        onChange={(e) =>
                          setWizard((prev) => ({
                            ...prev,
                            openrouterFreeRetries: e.target.value,
                          }))
                        }
                      />
                      <Input
                        label="Max Paid Cost / Request (USD, optional)"
                        type="number"
                        step="0.001"
                        min={0}
                        value={wizard.openrouterMaxPaidCost}
                        onChange={(e) =>
                          setWizard((prev) => ({
                            ...prev,
                            openrouterMaxPaidCost: e.target.value,
                          }))
                        }
                        placeholder="e.g. 0.02"
                      />
                      <label style={{ display: "inline-flex", alignItems: "center", gap: 8, fontSize: 12.5 }}>
                        <input
                          type="checkbox"
                          checked={wizard.openrouterFreeFirst}
                          onChange={(e) =>
                            setWizard((prev) => ({
                              ...prev,
                              openrouterFreeFirst: e.target.checked,
                            }))
                          }
                        />
                        Free-first (<code>openrouter/free</code>)
                      </label>
                      <label style={{ display: "inline-flex", alignItems: "center", gap: 8, fontSize: 12.5 }}>
                        <input
                          type="checkbox"
                          checked={wizard.openrouterPaidFallback}
                          onChange={(e) =>
                            setWizard((prev) => ({
                              ...prev,
                              openrouterPaidFallback: e.target.checked,
                            }))
                          }
                        />
                        Allow paid fallback (<code>openrouter/auto</code>)
                      </label>
                    </div>
                  ) : null}

                  <div className="fq-admin-two-col" style={{ marginBottom: 0 }}>
                    <label style={{ display: "inline-flex", alignItems: "center", gap: 8, fontSize: 12.5 }}>
                      <input
                        type="checkbox"
                        checked={wizard.openrouterZdrRequired}
                        onChange={(e) =>
                          setWizard((prev) => ({
                            ...prev,
                            openrouterZdrRequired: e.target.checked,
                          }))
                        }
                      />
                      Enforce ZDR (<code>zdr_required: true</code>)
                    </label>
                    <Select
                      label="Data Collection Policy"
                      value={wizard.openrouterDataCollection}
                      onChange={(e) =>
                        setWizard((prev) => ({
                          ...prev,
                          openrouterDataCollection: e.target.value as "deny" | "allow",
                        }))
                      }
                      options={[
                        { value: "deny", label: "deny (Block prompt retention/training)" },
                        { value: "allow", label: "allow (Only if global policy permits)" },
                      ]}
                    />
                  </div>

                  {openrouterPrivacyConflict ? (
                    <div className="fq-admin-alert fq-admin-alert-err" role="alert">
                      {openrouterPrivacyConflict}
                    </div>
                  ) : null}
                </div>
              ) : null}

              {/* Model Picker (shown for non-OpenRouter OR OpenRouter manual mode) */}
              {wizard.providerType !== "openrouter" ||
              wizard.openrouterSelectionMode === "manual" ? (
                <div style={{ display: "grid", gap: 10 }}>
                  {probedModels.length > 0 ? (
                    <>
                      <div className="fq-admin-filters">
                        <div className="fq-admin-filter-search">
                          <Input
                            aria-label="Filter discovered models"
                            type="search"
                            placeholder="Search discovered models"
                            value={wizardModelSearch}
                            onChange={(e) => setWizardModelSearch(e.target.value)}
                            leftAddon={<Search size={14} aria-hidden="true" />}
                          />
                        </div>
                        <div className="fq-admin-filter-control">
                          <Select
                            aria-label="Filter discovered models by capability"
                            value={wizardModelCapFilter}
                            onChange={(e) => setWizardModelCapFilter(e.target.value)}
                            options={[
                              { value: "", label: "All capabilities" },
                              ...CAPABILITY_KEYS.map((c) => ({ value: c, label: c })),
                            ]}
                          />
                        </div>
                        <label
                          style={{
                            display: "inline-flex",
                            alignItems: "center",
                            gap: 6,
                            fontSize: 12.5,
                          }}
                        >
                          <input
                            type="checkbox"
                            checked={wizardModelZdrOnly}
                            onChange={(e) => setWizardModelZdrOnly(e.target.checked)}
                          />
                          ZDR eligible only
                        </label>
                      </div>

                      <Select
                        label={`Choose Discovered Model (${filteredProbedModels.length} matching)`}
                        value={
                          filteredProbedModels.some((m) => m.model_id === wizard.selectedModel)
                            ? wizard.selectedModel
                            : ""
                        }
                        onChange={(e) => {
                          if (e.target.value) {
                            setWizard((prev) => ({ ...prev, selectedModel: e.target.value }));
                          }
                        }}
                        options={[
                          { value: "", label: "— Select from discovered models —" },
                          ...filteredProbedModels.slice(0, 200).map((m) => ({
                            value: m.model_id,
                            label: `${m.model_id}${m.zdr_eligible ? " [ZDR]" : ""}`,
                          })),
                        ]}
                      />
                    </>
                  ) : null}

                  <Input
                    label="Selected Model ID (or enter manually)"
                    value={wizard.selectedModel}
                    onChange={(e) =>
                      setWizard((prev) => ({ ...prev, selectedModel: e.target.value }))
                    }
                    placeholder="e.g. qwen2.5:7b-instruct or gemini-2.5-flash"
                  />
                </div>
              ) : null}

              {/* Explicit Privacy Attestation for non-OpenRouter Cloud Providers */}
              {wizard.category === "cloud" && wizard.providerType !== "openrouter" ? (
                <div
                  style={{
                    border: "1px solid var(--color-border)",
                    borderRadius: "var(--radius-md)",
                    padding: 12,
                    background: "var(--color-subtle)",
                    display: "grid",
                    gap: 10,
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 700, fontSize: 13 }}>
                    <ShieldCheck size={15} aria-hidden="true" />
                    Cloud Privacy Attestation
                  </div>
                  <label style={{ display: "inline-flex", alignItems: "center", gap: 8, fontSize: 12.5 }}>
                    <input
                      type="checkbox"
                      checked={wizard.zdrAttested}
                      onChange={(e) =>
                        setWizard((prev) => ({ ...prev, zdrAttested: e.target.checked }))
                      }
                    />
                    <strong>ZDR Attested:</strong> Provider/tier enforces Zero Data Retention
                  </label>
                  <label style={{ display: "inline-flex", alignItems: "center", gap: 8, fontSize: 12.5 }}>
                    <input
                      type="checkbox"
                      checked={wizard.noTrainingAttested}
                      onChange={(e) =>
                        setWizard((prev) => ({
                          ...prev,
                          noTrainingAttested: e.target.checked,
                        }))
                      }
                    />
                    <strong>No-Training Attested:</strong> Prompts &amp; timetables are excluded
                    from training
                  </label>
                  <Textarea
                    label="Privacy / DPA Notes"
                    rows={2}
                    value={wizard.privacyNotes}
                    onChange={(e) =>
                      setWizard((prev) => ({ ...prev, privacyNotes: e.target.value }))
                    }
                    placeholder="e.g. Paid API tier with ZDR enabled under org DPA"
                  />
                  {(settingsForm.require_zdr_for_cloud && !wizard.zdrAttested) ||
                  (settingsForm.deny_training_providers && !wizard.noTrainingAttested) ? (
                    <div className="fq-admin-alert fq-admin-alert-warn">
                      Global cloud privacy enforcement is active. This provider will be skipped by
                      the router until required attestations are confirmed.
                    </div>
                  ) : null}
                </div>
              ) : null}
            </div>
          ) : null}

          {/* Step 6: Test Connection */}
          {wizardStep === 5 ? (
            <div style={{ display: "grid", gap: 14 }}>
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 12,
                  flexWrap: "wrap",
                }}
              >
                <div style={{ fontSize: 13, color: "var(--color-ink-muted)" }}>
                  Verify end-to-end connectivity and model readiness with your selected settings.
                </div>
                <Button
                  variant="dark"
                  loading={probing}
                  disabled={hostChangeNeedsKey || Boolean(openrouterPrivacyConflict)}
                  onClick={() => void handleWizardProbe()}
                  leftIcon={<FlaskConical size={14} aria-hidden="true" />}
                >
                  Run Connection Test
                </Button>
              </div>

              {probeResult ? (
                <div
                  className={`fq-admin-alert ${
                    probeResult.ok ? "fq-admin-alert-ok" : "fq-admin-alert-err"
                  }`}
                >
                  <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 700 }}>
                    {probeResult.ok ? (
                      <CheckCircle2 size={15} aria-hidden="true" />
                    ) : (
                      <AlertTriangle size={15} aria-hidden="true" />
                    )}
                    {probeResult.ok ? "Connection Test Passed" : "Connection Test Failed"}
                  </div>
                  <div style={{ marginTop: 4 }}>
                    Status: <strong>{probeResult.status}</strong> · Latency:{" "}
                    <strong>{probeResult.latency_ms} ms</strong> · Discovered Models:{" "}
                    <strong>{probeResult.discovered_models}</strong>
                  </div>
                  {probeResult.message ? (
                    <div style={{ marginTop: 4 }}>{probeResult.message}</div>
                  ) : null}
                </div>
              ) : (
                <div className="fq-admin-alert fq-admin-alert-warn">
                  No connection test has been run for these settings yet. You can run a test now or
                  proceed to Review &amp; Save.
                </div>
              )}
            </div>
          ) : null}

          {/* Step 7: Review & Save */}
          {wizardStep === 6 ? (
            <div className="fq-admin-posture-grid">
              <div className="fq-admin-posture-card">
                <span className="fq-admin-posture-label">Name &amp; Type</span>
                <span className="fq-admin-posture-value">
                  {wizard.name || "—"} ({wizard.providerType} · {wizard.category})
                </span>
              </div>
              <div className="fq-admin-posture-card">
                <span className="fq-admin-posture-label">Base URL</span>
                <span className="fq-admin-posture-value fq-mono" style={{ fontSize: 12.5 }}>
                  {wizard.baseUrl || "Default"}
                </span>
              </div>
              <div className="fq-admin-posture-card">
                <span className="fq-admin-posture-label">Credentials</span>
                <span className="fq-admin-posture-value">
                  {wizard.clearApiKey
                    ? "Clear stored key"
                    : wizard.apiKey.trim()
                      ? "New key provided (encrypted on save)"
                      : editingProvider?.has_api_key
                        ? `Keep stored (${editingProvider.key_hint || "configured"})`
                        : "None"}
                </span>
              </div>
              <div className="fq-admin-posture-card">
                <span className="fq-admin-posture-label">Model / Routing</span>
                <span className="fq-admin-posture-value fq-mono" style={{ fontSize: 12.5 }}>
                  {wizard.providerType === "openrouter"
                    ? wizard.openrouterSelectionMode === "auto"
                      ? "AUTO (openrouter/free)"
                      : `MANUAL (${wizard.selectedModel || "openrouter/free"})`
                    : wizard.selectedModel || "Auto from catalogue"}
                </span>
              </div>
              <div className="fq-admin-posture-card">
                <span className="fq-admin-posture-label">Privacy / Attestation</span>
                <span className="fq-admin-posture-value" style={{ fontSize: 12.5 }}>
                  {wizard.category === "local"
                    ? "Local ZDR (no external egress)"
                    : wizard.providerType === "openrouter"
                      ? `ZDR=${String(wizard.openrouterZdrRequired)}, data_collection=${wizard.openrouterDataCollection}`
                      : `ZDR=${String(wizard.zdrAttested)}, NoTraining=${String(wizard.noTrainingAttested)}`}
                </span>
              </div>
              <div className="fq-admin-posture-card">
                <span className="fq-admin-posture-label">Activation &amp; Priority</span>
                <span className="fq-admin-posture-value" style={{ fontSize: 12.5 }}>
                  {wizard.isActive ? "Active" : "Disabled"}
                  {wizard.isDefault ? " · Default" : ""} · Priority {wizard.priority || "100"}
                </span>
              </div>
            </div>
          ) : null}

          {wizardError ? (
            <div className="fq-admin-alert fq-admin-alert-err" role="alert">
              {wizardError}
            </div>
          ) : null}
        </div>
      </Modal>

      {/* Guardrail Editor Modal */}
      <Modal
        open={Boolean(editingGuardrail)}
        onClose={() => setEditingGuardrail(null)}
        title={
          editingGuardrail?.isNew
            ? "Add Guardrail Policy"
            : `Edit Guardrail · ${editingGuardrail?.policy_key || ""}`
        }
        size="md"
        footer={
          <>
            <Button variant="secondary" onClick={() => setEditingGuardrail(null)}>
              Cancel
            </Button>
            <Button type="submit" form="edit-guardrail-form" loading={guardrailSaving}>
              Save Guardrail
            </Button>
          </>
        }
      >
        {editingGuardrail ? (
          <form
            id="edit-guardrail-form"
            onSubmit={handleSaveGuardrail}
            style={{ display: "grid", gap: 14 }}
          >
            <Input
              label="Policy Key"
              required
              disabled={!editingGuardrail.isNew}
              value={editingGuardrail.policy_key}
              onChange={(e) =>
                setEditingGuardrail((prev) =>
                  prev ? { ...prev, policy_key: e.target.value } : prev
                )
              }
              placeholder="e.g. pii_redaction_policy"
            />
            <Select
              label="Scope"
              value={editingGuardrail.scope}
              onChange={(e) =>
                setEditingGuardrail((prev) =>
                  prev
                    ? { ...prev, scope: e.target.value as AIGuardrailScope }
                    : prev
                )
              }
              options={[
                { value: "system", label: "system" },
                { value: "ai", label: "ai" },
                { value: "output", label: "output" },
              ]}
            />
            <label style={{ display: "inline-flex", alignItems: "center", gap: 8, fontSize: 13 }}>
              <input
                type="checkbox"
                checked={editingGuardrail.is_enabled}
                onChange={(e) =>
                  setEditingGuardrail((prev) =>
                    prev ? { ...prev, is_enabled: e.target.checked } : prev
                  )
                }
              />
              Policy enabled
            </label>
            <Textarea
              label="Policy Configuration (JSON)"
              mono
              rows={7}
              value={editingGuardrail.configText}
              onChange={(e) =>
                setEditingGuardrail((prev) =>
                  prev ? { ...prev, configText: e.target.value } : prev
                )
              }
            />
            {guardrailError ? (
              <div className="fq-admin-alert fq-admin-alert-err" role="alert">
                {guardrailError}
              </div>
            ) : null}
          </form>
        ) : null}
      </Modal>

      {/* Delete Provider Confirm Modal */}
      <ConfirmModal
        open={Boolean(deleteTarget)}
        onClose={() => setDeleteTarget(null)}
        onConfirm={() => void handleDeleteProviderConfirm()}
        title="Delete AI provider?"
        description={
          deleteTarget
            ? `Remove "${deleteTarget.name}" (${deleteTarget.provider_type}) and its synced model catalogue? This creates a new config version snapshot.`
            : undefined
        }
        confirmLabel="Delete provider"
        tone="danger"
        loading={deleteBusy}
      />

      {/* Config Version Rollback Confirm Modal */}
      <ConfirmModal
        open={Boolean(rollbackTarget)}
        onClose={() => setRollbackTarget(null)}
        onConfirm={() => void handleRollbackConfirm()}
        title={
          rollbackTarget
            ? `Rollback AI config to v${rollbackTarget.version_number}?`
            : "Rollback AI config?"
        }
        description={
          rollbackTarget
            ? `Restore settings, providers, routing profiles, and guardrails from v${rollbackTarget.version_number} (${rollbackTarget.summary || "snapshot"}). Stored encrypted provider keys are preserved where IDs match.`
            : undefined
        }
        confirmLabel="Rollback config"
        tone="primary"
        loading={rollbackBusy}
      />
    </div>
  );
}
