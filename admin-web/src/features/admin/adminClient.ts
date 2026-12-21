import { formatAdminApiError } from "./adminErrors.mjs";
import {
  buildAiAnalyticsPath,
  buildAiGuardrailsPath,
  buildAiMasterStatusPath,
  buildAiProviderModelTogglePath,
  buildAiProviderModelsPath,
  buildAiProviderPath,
  buildAiProviderProbePath,
  buildAiProviderRefreshModelsPath,
  buildAiProvidersPath,
  buildAiProviderTestPath,
  buildAiRoutingProfilePath,
  buildAiRoutingProfilesPath,
  buildAiSettingsPath,
  buildAiVersionRollbackPath,
  buildAiVersionsPath,
  buildProviderCreatePayload,
  buildProviderProbePayload,
  buildProviderUpdatePayload,
} from "./aiClientHelpers.mjs";

export { formatAdminApiError };

export const ADMIN_TOKEN_STORAGE_KEY = "ta_admin_session";

export interface AdminIdentity {
  id: number;
  email: string;
  display_name: string;
  role: "superadmin" | "admin" | string;
}

export interface AdminLoginResponse {
  access_token: string;
  token_type: string;
  expires_at: string;
  admin: AdminIdentity;
}

export interface AdminBootstrapStatus {
  admin_configured: boolean;
}

export interface AdminTopKey {
  id: string;
  name: string;
  key_prefix: string;
  scope: string;
  usage_count: number;
  user_name: string;
  calls_24h: number;
}

export interface AdminTopTool {
  tool_name: string;
  calls_24h: number;
  failed_24h: number;
  avg_ms: number;
}

export interface AdminHourlyUsage {
  hour: string;
  calls: number;
  failed: number;
}

export interface AdminMetricsResponse {
  active_users: number;
  pending_users: number;
  total_users: number;
  active_keys: number;
  total_keys: number;
  expiring_soon_keys: number;
  active_sessions: number;
  active_studio_sessions: number;
  locked_attempts: number;
  last_api_activity: string | null;
  tool_calls_24h: number;
  failed_calls_24h: number;
  avg_duration_ms_24h: number;
  top_keys: AdminTopKey[];
  top_tools: AdminTopTool[];
  hourly_usage: AdminHourlyUsage[];
}

export interface AdminApiUser {
  id: string;
  name: string;
  email: string;
  notes: string;
  role: string;
  approval_status: "pending" | "approved" | "rejected" | string;
  max_keys: number | null;
  max_rate_limit_per_min: number | null;
  is_active: boolean;
  last_login_at: string | null;
  created_by?: string;
  updated_by?: string;
  created_at: string;
  updated_at: string;
  active_key_count?: number;
  total_calls?: number;
}

export interface AdminUsersListResponse {
  users: AdminApiUser[];
  total: number;
  limit: number;
  offset: number;
}

export interface AdminApiKey {
  id: string;
  user_id: string;
  user_name: string;
  user_email: string;
  name: string;
  key_prefix: string;
  status: "active" | "revoked" | "expired" | string;
  scope: "read" | "extract" | "approve" | string;
  rate_limit_per_min: number | null;
  allowed_cidrs: string;
  rotated_from_id: string | null;
  usage_count: number;
  expires_at: string | null;
  last_used_at: string | null;
  created_at: string;
  updated_at?: string | null;
  created_by?: string;
  updated_by?: string;
  revoked_at: string | null;
}

export interface AdminKeysListResponse {
  keys: AdminApiKey[];
  total: number;
  limit: number;
  offset: number;
}

export interface AdminCreatedKeyResponse {
  id: string;
  rotated_from_id?: string;
  user_id: string;
  name: string;
  key_prefix: string;
  api_key: string;
  scope: string;
  rate_limit_per_min: number | null;
  allowed_cidrs: string;
  expires_at: string | null;
  previous_key_status?: string;
  previous_key_expires_at?: string | null;
  created_at: string;
  message: string;
}

export interface AdminKeyTestResponse {
  valid: boolean;
  message: string;
  key_name?: string;
  key_prefix?: string;
  scope?: string;
  rate_limit_per_min?: number | null;
  expires_at?: string | null;
  user_name?: string;
  user_email?: string;
}

export interface AdminActivityEvent {
  event_id: string;
  event_kind: "MCP tool" | "Admin action" | string;
  actor: string | null;
  key_prefix: string;
  action: string;
  success: boolean;
  duration_ms: number;
  created_at: string;
}

export interface AdminUsageResponse {
  activities: AdminActivityEvent[];
  total: number;
  limit: number;
  offset: number;
}

export interface AdminPlatformSettings {
  allow_public_signup: boolean;
  require_signup_approval: boolean;
  default_user_max_keys: number;
  default_rate_limit_per_min: number;
  maintenance_mode: boolean;
  platform_announcement: string;
  updated_at?: string;
  updated_by?: string;
}

export interface AdminDocumentRecord {
  id: string;
  filename: string;
  page_count: number;
  uploaded_at: string;
  owner_user_id: string | null;
  owner_name: string | null;
  owner_email: string | null;
  timetable_count: number;
}

export interface AdminDocumentsResponse {
  documents: AdminDocumentRecord[];
  total: number;
  limit: number;
  offset: number;
}

export interface AdminSessionRecord {
  is_current: boolean;
  ip_address: string;
  user_agent: string;
  expires_at: string;
  created_at: string;
  last_seen_at: string | null;
}

export interface AdminAccountRecord {
  id: number;
  email: string;
  display_name: string;
  role: string;
  is_active: boolean;
  created_at: string;
  last_login_at: string | null;
  active_sessions?: number;
}

export interface AdminLockoutRecord {
  attempt_key: string;
  failures: number;
  first_failed_at: string;
  locked_until: string;
}

export interface AdminSystemStatusResponse {
  database: {
    backend: string;
    storage_backend: string;
    journal_mode: string;
    migrations_applied: number;
    documents: number;
    timetables: number;
    schedule_slots: number;
    pending_users: number;
    active_studio_sessions: number;
  };
  security: {
    pepper_enabled: boolean;
    auth_cache_ttl_seconds: number;
    trust_proxy_headers: boolean;
    admin_login_max_attempts: number;
    admin_login_lockout_minutes: number;
    default_rate_limit_per_min: number;
    password_pbkdf2_rounds: number;
  };
  platform: AdminPlatformSettings;
}

export class AdminApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = "AdminApiError";
    this.status = status;
  }
}

let unauthorizedHandler: (() => void) | null = null;

export function setAdminUnauthorizedHandler(handler: (() => void) | null): void {
  unauthorizedHandler = handler;
}

export function getStoredAdminToken(): string {
  if (typeof window === "undefined") return "";
  try {
    return window.sessionStorage.getItem(ADMIN_TOKEN_STORAGE_KEY) || "";
  } catch {
    return "";
  }
}

export function setStoredAdminToken(token: string): void {
  if (typeof window === "undefined") return;
  try {
    if (token) {
      window.sessionStorage.setItem(ADMIN_TOKEN_STORAGE_KEY, token);
    } else {
      window.sessionStorage.removeItem(ADMIN_TOKEN_STORAGE_KEY);
    }
  } catch {
    // Ignore storage errors in restricted browser contexts.
  }
}

export function formatAdminDate(value: string | null | undefined): string {
  if (!value) return "Never";
  const text = String(value).trim();
  if (!text) return "Never";
  const normalized =
    text.includes("Z") || /[+-]\d{2}:\d{2}$/.test(text)
      ? text.replace(" ", "T")
      : `${text.replace(" ", "T")}Z`;
  const date = new Date(normalized);
  if (Number.isNaN(date.getTime())) return text;
  return date.toLocaleString();
}

async function adminRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = getStoredAdminToken();
  const headers = new Headers(init.headers);
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const response = await fetch(path, {
    ...init,
    headers,
    cache: "no-store",
  });

  const contentType = response.headers.get("content-type") || "";
  const isJson = contentType.includes("application/json");
  const body = isJson ? await response.json().catch(() => null) : await response.text().catch(() => "");

  if (response.status === 401 && token) {
    setStoredAdminToken("");
    unauthorizedHandler?.();
  }

  if (!response.ok) {
    throw new AdminApiError(formatAdminApiError(response.status, body), response.status);
  }

  return body as T;
}

export async function getBootstrapStatus(): Promise<AdminBootstrapStatus> {
  return adminRequest<AdminBootstrapStatus>("/admin/bootstrap-status");
}

export async function loginAdmin(payload: {
  email: string;
  password: string;
}): Promise<AdminLoginResponse> {
  const result = await adminRequest<AdminLoginResponse>("/admin/login", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  setStoredAdminToken(result.access_token);
  return result;
}

export async function getAdminMe(): Promise<AdminIdentity> {
  return adminRequest<AdminIdentity>("/admin/me");
}

export async function logoutAdmin(): Promise<{ signed_out: boolean }> {
  try {
    return await adminRequest<{ signed_out: boolean }>("/admin/logout", {
      method: "POST",
    });
  } finally {
    setStoredAdminToken("");
  }
}

export async function logoutAllAdminSessions(): Promise<{
  signed_out_all: boolean;
  revoked_sessions: number;
}> {
  const result = await adminRequest<{
    signed_out_all: boolean;
    revoked_sessions: number;
  }>("/admin/logout-all", { method: "POST" });
  setStoredAdminToken("");
  return result;
}

export async function changeAdminPassword(payload: {
  current_password: string;
  new_password: string;
}): Promise<{ access_token: string; token_type: string; expires_at: string }> {
  const result = await adminRequest<{
    access_token: string;
    token_type: string;
    expires_at: string;
  }>("/admin/password", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  setStoredAdminToken(result.access_token);
  return result;
}

export async function getAdminMetrics(): Promise<AdminMetricsResponse> {
  return adminRequest<AdminMetricsResponse>("/admin/metrics");
}

export async function listAdminUsers(params: {
  q?: string;
  status?: string;
  approval_status?: string;
  limit?: number;
  offset?: number;
}): Promise<AdminUsersListResponse> {
  const query = new URLSearchParams();
  if (params.q) query.set("q", params.q);
  if (params.status) query.set("status", params.status);
  if (params.approval_status) query.set("approval_status", params.approval_status);
  query.set("limit", String(params.limit ?? 50));
  query.set("offset", String(params.offset ?? 0));
  return adminRequest<AdminUsersListResponse>(`/admin/users?${query.toString()}`);
}

export async function createAdminApiUser(payload: {
  name: string;
  email: string;
  notes?: string;
  max_keys?: number | null;
  max_rate_limit_per_min?: number | null;
}): Promise<AdminApiUser> {
  return adminRequest<AdminApiUser>("/admin/users", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function updateAdminApiUser(
  userId: string,
  payload: {
    is_active?: boolean;
    name?: string;
    notes?: string;
    approval_status?: string;
    role?: string;
    max_keys?: number | null;
    max_rate_limit_per_min?: number | null;
    clear_quotas?: boolean;
  }
): Promise<AdminApiUser> {
  return adminRequest<AdminApiUser>(`/admin/users/${encodeURIComponent(userId)}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function approveAdminApiUser(userId: string): Promise<AdminApiUser> {
  return adminRequest<AdminApiUser>(`/admin/users/${encodeURIComponent(userId)}/approve`, {
    method: "POST",
  });
}

export async function rejectAdminApiUser(userId: string): Promise<AdminApiUser> {
  return adminRequest<AdminApiUser>(`/admin/users/${encodeURIComponent(userId)}/reject`, {
    method: "POST",
  });
}

export async function listAdminKeys(params: {
  user_id?: string;
  status?: string;
  scope?: string;
  q?: string;
  limit?: number;
  offset?: number;
}): Promise<AdminKeysListResponse> {
  const query = new URLSearchParams();
  if (params.user_id) query.set("user_id", params.user_id);
  if (params.status) query.set("status", params.status);
  if (params.scope) query.set("scope", params.scope);
  if (params.q) query.set("q", params.q);
  query.set("limit", String(params.limit ?? 50));
  query.set("offset", String(params.offset ?? 0));
  return adminRequest<AdminKeysListResponse>(`/admin/keys?${query.toString()}`);
}

export async function createAdminKey(payload: {
  user_id: string;
  name: string;
  expires_in_days?: number | null;
  scope: "read" | "extract" | "approve";
  rate_limit_per_min?: number | null;
  allowed_cidrs?: string;
}): Promise<AdminCreatedKeyResponse> {
  return adminRequest<AdminCreatedKeyResponse>("/admin/keys", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function updateAdminKey(
  keyId: string,
  payload: {
    name?: string;
    scope?: string;
    rate_limit_per_min?: number | null;
    clear_rate_limit?: boolean;
    allowed_cidrs?: string;
  }
): Promise<AdminApiKey> {
  return adminRequest<AdminApiKey>(`/admin/keys/${encodeURIComponent(keyId)}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function rotateAdminKey(
  keyId: string,
  payload: { name?: string | null; grace_minutes: number }
): Promise<AdminCreatedKeyResponse> {
  return adminRequest<AdminCreatedKeyResponse>(
    `/admin/keys/${encodeURIComponent(keyId)}/rotate`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    }
  );
}

export async function revokeAdminKey(keyId: string): Promise<{ id: string; status: string }> {
  return adminRequest<{ id: string; status: string }>(
    `/admin/keys/${encodeURIComponent(keyId)}/revoke`,
    { method: "POST" }
  );
}

export async function deleteAdminKey(keyId: string): Promise<{ deleted: boolean; id: string }> {
  return adminRequest<{ deleted: boolean; id: string }>(
    `/admin/keys/${encodeURIComponent(keyId)}`,
    { method: "DELETE" }
  );
}

export async function testAdminKey(apiKey: string): Promise<AdminKeyTestResponse> {
  return adminRequest<AdminKeyTestResponse>("/admin/keys/test", {
    method: "POST",
    body: JSON.stringify({ api_key: apiKey }),
  });
}

export async function listAdminUsage(params: {
  q?: string;
  kind?: string;
  success?: string;
  limit?: number;
  offset?: number;
}): Promise<AdminUsageResponse> {
  const query = new URLSearchParams();
  if (params.q) query.set("q", params.q);
  if (params.kind) query.set("kind", params.kind);
  if (params.success !== undefined && params.success !== "") {
    query.set("success", params.success);
  }
  query.set("limit", String(params.limit ?? 50));
  query.set("offset", String(params.offset ?? 0));
  return adminRequest<AdminUsageResponse>(`/admin/usage?${query.toString()}`);
}

export async function exportAdminUsageCsv(params: {
  q?: string;
  kind?: string;
  success?: string;
}): Promise<{ blob: Blob; filename: string }> {
  const token = getStoredAdminToken();
  const query = new URLSearchParams();
  if (params.q) query.set("q", params.q);
  if (params.kind) query.set("kind", params.kind);
  if (params.success !== undefined && params.success !== "") {
    query.set("success", params.success);
  }

  const response = await fetch(`/admin/usage/export?${query.toString()}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : undefined,
    cache: "no-store",
  });

  if (response.status === 401 && token) {
    setStoredAdminToken("");
    unauthorizedHandler?.();
  }

  if (!response.ok) {
    throw new AdminApiError(`CSV export failed (${response.status})`, response.status);
  }

  const disposition = response.headers.get("content-disposition") || "";
  const match = disposition.match(/filename="?([^"]+)"?/i);
  const filename = match?.[1] || "admin_activity_audit.csv";
  const blob = await response.blob();
  return { blob, filename };
}

export async function getPlatformSettings(): Promise<{ settings: AdminPlatformSettings }> {
  return adminRequest<{ settings: AdminPlatformSettings }>("/admin/platform/settings");
}

export async function updatePlatformSettings(
  payload: Partial<AdminPlatformSettings>
): Promise<{ settings: AdminPlatformSettings }> {
  return adminRequest<{ settings: AdminPlatformSettings }>("/admin/platform/settings", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export async function listAdminDocuments(params: {
  q?: string;
  limit?: number;
  offset?: number;
}): Promise<AdminDocumentsResponse> {
  const query = new URLSearchParams();
  if (params.q) query.set("q", params.q);
  query.set("limit", String(params.limit ?? 50));
  query.set("offset", String(params.offset ?? 0));
  return adminRequest<AdminDocumentsResponse>(`/admin/documents?${query.toString()}`);
}

export async function deleteAdminDocument(
  documentId: string
): Promise<{ deleted: boolean; document_id: string; filename: string }> {
  return adminRequest<{ deleted: boolean; document_id: string; filename: string }>(
    `/admin/documents/${encodeURIComponent(documentId)}`,
    { method: "DELETE" }
  );
}

export async function listAdminSessions(): Promise<{ sessions: AdminSessionRecord[] }> {
  return adminRequest<{ sessions: AdminSessionRecord[] }>("/admin/sessions");
}

export async function listAdminAccounts(): Promise<{ admins: AdminAccountRecord[] }> {
  return adminRequest<{ admins: AdminAccountRecord[] }>("/admin/admins");
}

export async function createAdminAccount(payload: {
  email: string;
  display_name: string;
  password: string;
  role: "admin" | "superadmin";
}): Promise<AdminAccountRecord> {
  return adminRequest<AdminAccountRecord>("/admin/admins", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function updateAdminAccount(
  adminId: number,
  payload: { is_active?: boolean; display_name?: string; role?: string }
): Promise<AdminAccountRecord> {
  return adminRequest<AdminAccountRecord>(`/admin/admins/${adminId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function listAdminLockouts(): Promise<{ lockouts: AdminLockoutRecord[] }> {
  return adminRequest<{ lockouts: AdminLockoutRecord[] }>("/admin/security/lockouts");
}

export async function clearAdminLockout(
  attemptKey: string
): Promise<{ cleared: boolean; attempt_key: string }> {
  return adminRequest<{ cleared: boolean; attempt_key: string }>(
    `/admin/security/lockouts/${encodeURIComponent(attemptKey)}`,
    { method: "DELETE" }
  );
}

export async function getAdminSystemStatus(): Promise<AdminSystemStatusResponse> {
  return adminRequest<AdminSystemStatusResponse>("/admin/system-status");
}

// ---------------------------------------------------------------------------
// FeelIQ AI Core Control Plane & Analytics
// ---------------------------------------------------------------------------

export type AIProviderCategory = "local" | "cloud";

export type AIProviderType =
  | "ollama"
  | "lmstudio"
  | "vllm"
  | "custom_local"
  | "openrouter"
  | "gemini"
  | "sarvam"
  | "openai"
  | "groq"
  | "custom_cloud";

export type AIProviderStatus = "untested" | "connected" | "error" | "disabled";

export type AIRoutingMode =
  | "auto"
  | "local_only"
  | "cloud_only"
  | "local_first"
  | "cloud_first";

export type AITaskType =
  | "text"
  | "vision"
  | "document"
  | "ocr"
  | "table_extraction"
  | "reasoning"
  | "embedding"
  | "classification";

export type AIPreferredCategory =
  | "auto"
  | "local"
  | "cloud"
  | "local_only"
  | "cloud_only";

export type AIPiiMode = "none" | "redact_sensitive" | "block_external";

export type AIGuardrailScope = "system" | "ai" | "output";

export type AIAnalyticsWindow = "24h" | "7d" | "30d";

export interface AIMasterStatus {
  local_models_enabled: boolean;
  cloud_models_enabled: boolean;
  config_version: number;
  encryption_key_source: string;
  encryption_configured: boolean;
  default_routing_mode: AIRoutingMode;
  require_zdr_for_cloud: boolean;
  deny_training_providers: boolean;
  enable_pii_protection: boolean;
  providers_count: number;
  active_providers_count: number;
}

export interface AIModelCapabilities {
  text: boolean;
  vision: boolean;
  pdf: boolean;
  json_output: boolean;
  function_calling: boolean;
  embeddings: boolean;
  reasoning: boolean;
  ocr: boolean;
}

export interface AIModelSummary {
  id: string;
  provider_id: string;
  model_id: string;
  display_name: string;
  capabilities_json: AIModelCapabilities;
  context_length: number | null;
  pricing_json: Record<string, unknown>;
  zdr_eligible: boolean | null;
  privacy_checked_at: string | null;
  is_enabled: boolean;
  created_by: string;
  updated_by: string;
}

export interface AIProbedModel {
  model_id: string;
  display_name?: string;
  capabilities?: Partial<AIModelCapabilities>;
  context_length?: number | null;
  pricing?: Record<string, unknown>;
  zdr_eligible?: boolean | null;
}

export interface AIProviderSummary {
  id: string;
  name: string;
  provider_type: AIProviderType;
  category: AIProviderCategory;
  base_url: string;
  has_api_key: boolean;
  key_hint: string;
  selected_model: string;
  extra_headers_json: Record<string, string>;
  settings_json: Record<string, unknown>;
  zdr_attested: boolean;
  no_training_attested: boolean;
  privacy_notes: string;
  attested_by: string | null;
  attested_at: string | null;
  is_active: boolean;
  is_default: boolean;
  priority: number;
  status: AIProviderStatus;
  last_error: string | null;
  last_tested_at: string | null;
  created_by: string;
  updated_by: string;
  created_at: string | null;
  updated_at: string | null;
}

export interface AIProviderCreatePayload {
  name: string;
  provider_type: AIProviderType;
  category: AIProviderCategory;
  base_url?: string;
  api_key?: string | null;
  selected_model?: string;
  extra_headers_json?: Record<string, string>;
  settings_json?: Record<string, unknown>;
  zdr_attested?: boolean;
  no_training_attested?: boolean;
  privacy_notes?: string;
  is_active?: boolean;
  is_default?: boolean;
  priority?: number;
  discovered_models?: AIProbedModel[];
}

export interface AIProviderUpdatePayload {
  name?: string;
  base_url?: string;
  api_key?: string | null;
  clear_api_key?: boolean;
  selected_model?: string;
  extra_headers_json?: Record<string, string>;
  settings_json?: Record<string, unknown>;
  zdr_attested?: boolean;
  no_training_attested?: boolean;
  privacy_notes?: string;
  is_active?: boolean;
  is_default?: boolean;
  priority?: number;
}

export interface AIProviderProbePayload {
  provider_type: AIProviderType;
  category: AIProviderCategory;
  base_url?: string;
  api_key?: string | null;
  provider_id?: string | null;
  selected_model?: string;
  extra_headers_json?: Record<string, string>;
  settings_json?: Record<string, unknown>;
}

export interface AIConnectionTestResult {
  ok: boolean;
  status: string;
  message: string;
  latency_ms: number;
  discovered_models: number;
  models: AIProbedModel[];
}

export interface AISettingsPayload {
  config_version?: number | null;
  default_routing_mode: AIRoutingMode;
  default_timeout_seconds: number;
  monthly_budget_usd: number | null;
  daily_budget_usd: number | null;
  require_zdr_for_cloud: boolean;
  deny_training_providers: boolean;
  enable_pii_protection: boolean;
  updated_by?: string | null;
  updated_at?: string | null;
}

export interface AIRoutingProfilePayload {
  task_type: AITaskType;
  preferred_category: AIPreferredCategory;
  preferred_provider_id: string | null;
  preferred_model_id: string | null;
  allow_paid_fallback: boolean;
  max_retries: number;
  pii_mode: AIPiiMode;
  require_output_validation: boolean;
  is_active: boolean;
  updated_by?: string | null;
  updated_at?: string | null;
}

export interface AIRoutingProfileUpdatePayload {
  task_type?: AITaskType;
  preferred_category?: AIPreferredCategory;
  preferred_provider_id?: string | null;
  preferred_model_id?: string | null;
  allow_paid_fallback?: boolean;
  max_retries?: number;
  pii_mode?: AIPiiMode;
  require_output_validation?: boolean;
  is_active?: boolean;
}

export interface AIGuardrailPayload {
  policy_key: string;
  scope: AIGuardrailScope;
  config_json: Record<string, unknown>;
  is_enabled: boolean;
  updated_by?: string | null;
  updated_at?: string | null;
}

export interface AIConfigVersionSummary {
  version_number: number;
  summary: string;
  created_by: string;
  created_at: string | null;
  snapshot_json?: Record<string, unknown> | null;
}

export interface AIRollbackResponse {
  rolled_back_to: number;
  config_version: number;
}

export interface AIAnalyticsModelRow {
  resolved_model: string;
  provider_type: string;
  is_free: boolean;
  requests: number;
  input_tokens: number;
  output_tokens: number;
  tokens: number;
  cost_usd: number;
  avg_latency_ms: number;
  failures: number;
}

export interface AIAnalyticsFailureRow {
  id: string;
  provider_id: string | null;
  provider_name: string;
  provider_type: string;
  model_id: string;
  task_type: string;
  failure_kind: string;
  error_summary: string;
  created_at: string | null;
}

export interface AIAnalyticsResponse {
  window: AIAnalyticsWindow | string;
  total_requests: number;
  local_requests: number;
  cloud_requests: number;
  free_requests: number;
  paid_requests: number;
  failed_requests: number;
  failure_rate: number;
  total_input_tokens: number;
  total_output_tokens: number;
  total_tokens: number;
  estimated_cost_usd: number;
  reported_cost_usd: number;
  total_cost_usd: number;
  avg_latency_ms: number;
  by_model: AIAnalyticsModelRow[];
  recent_failures: AIAnalyticsFailureRow[];
}

export async function getAiMasterStatus(): Promise<AIMasterStatus> {
  return adminRequest<AIMasterStatus>(buildAiMasterStatusPath());
}

export async function listAiProviders(): Promise<AIProviderSummary[]> {
  return adminRequest<AIProviderSummary[]>(buildAiProvidersPath());
}

export async function createAiProvider(
  payload: AIProviderCreatePayload
): Promise<AIProviderSummary> {
  return adminRequest<AIProviderSummary>(buildAiProvidersPath(), {
    method: "POST",
    body: JSON.stringify(buildProviderCreatePayload(payload)),
  });
}

export async function updateAiProvider(
  providerId: string,
  payload: AIProviderUpdatePayload
): Promise<AIProviderSummary> {
  return adminRequest<AIProviderSummary>(buildAiProviderPath(providerId), {
    method: "PATCH",
    body: JSON.stringify(buildProviderUpdatePayload(payload)),
  });
}

export async function deleteAiProvider(
  providerId: string
): Promise<{ deleted: boolean; id: string }> {
  return adminRequest<{ deleted: boolean; id: string }>(
    buildAiProviderPath(providerId),
    { method: "DELETE" }
  );
}

export async function probeAiProvider(
  payload: AIProviderProbePayload
): Promise<AIConnectionTestResult> {
  return adminRequest<AIConnectionTestResult>(buildAiProviderProbePath(), {
    method: "POST",
    body: JSON.stringify(buildProviderProbePayload(payload)),
  });
}

export async function testAiProvider(
  providerId: string
): Promise<AIConnectionTestResult> {
  return adminRequest<AIConnectionTestResult>(buildAiProviderTestPath(providerId), {
    method: "POST",
  });
}

export async function refreshAiProviderModels(
  providerId: string
): Promise<AIModelSummary[]> {
  return adminRequest<AIModelSummary[]>(
    buildAiProviderRefreshModelsPath(providerId),
    { method: "POST" }
  );
}

export async function listAiProviderModels(
  providerId: string,
  params?: { q?: string; capability?: string; zdr_only?: boolean }
): Promise<AIModelSummary[]> {
  return adminRequest<AIModelSummary[]>(
    buildAiProviderModelsPath(providerId, params)
  );
}

export async function toggleAiProviderModel(
  providerId: string,
  modelRowId: string,
  isEnabled: boolean
): Promise<AIModelSummary> {
  return adminRequest<AIModelSummary>(
    buildAiProviderModelTogglePath(providerId, modelRowId),
    {
      method: "PATCH",
      body: JSON.stringify({ is_enabled: isEnabled }),
    }
  );
}

export async function getAiSettings(): Promise<AISettingsPayload> {
  return adminRequest<AISettingsPayload>(buildAiSettingsPath());
}

export async function updateAiSettings(
  payload: AISettingsPayload
): Promise<AISettingsPayload> {
  return adminRequest<AISettingsPayload>(buildAiSettingsPath(), {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export async function listAiRoutingProfiles(): Promise<AIRoutingProfilePayload[]> {
  return adminRequest<AIRoutingProfilePayload[]>(buildAiRoutingProfilesPath());
}

export async function updateAiRoutingProfile(
  taskType: AITaskType,
  payload: AIRoutingProfileUpdatePayload
): Promise<AIRoutingProfilePayload> {
  return adminRequest<AIRoutingProfilePayload>(buildAiRoutingProfilePath(taskType), {
    method: "PUT",
    body: JSON.stringify({ ...payload, task_type: taskType }),
  });
}

export async function listAiGuardrails(): Promise<AIGuardrailPayload[]> {
  return adminRequest<AIGuardrailPayload[]>(buildAiGuardrailsPath());
}

export async function updateAiGuardrails(
  payload: AIGuardrailPayload | AIGuardrailPayload[]
): Promise<AIGuardrailPayload | AIGuardrailPayload[]> {
  return adminRequest<AIGuardrailPayload | AIGuardrailPayload[]>(
    buildAiGuardrailsPath(),
    {
      method: "PUT",
      body: JSON.stringify(payload),
    }
  );
}

export async function listAiConfigVersions(params?: {
  limit?: number;
  include_snapshot?: boolean;
}): Promise<AIConfigVersionSummary[]> {
  return adminRequest<AIConfigVersionSummary[]>(buildAiVersionsPath(params));
}

export async function rollbackAiConfigVersion(
  versionNumber: number
): Promise<AIRollbackResponse> {
  return adminRequest<AIRollbackResponse>(
    buildAiVersionRollbackPath(versionNumber),
    { method: "POST" }
  );
}

export async function getAiAnalytics(
  window: AIAnalyticsWindow = "24h"
): Promise<AIAnalyticsResponse> {
  return adminRequest<AIAnalyticsResponse>(buildAiAnalyticsPath(window));
}
