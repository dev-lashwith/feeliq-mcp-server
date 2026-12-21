import { buildStudioHeaders, readCsrfToken } from "./studioHeaders.mjs";

export { buildStudioHeaders, readCsrfToken };

export class StudioApiError extends Error {
  status: number;
  retryAfter?: number;

  constructor(message: string, status: number, retryAfter?: number) {
    super(message);
    this.name = "StudioApiError";
    this.status = status;
    this.retryAfter = retryAfter;
  }
}

export interface StudioPublicConfig {
  allow_public_signup: boolean;
  require_signup_approval: boolean;
  maintenance_mode: boolean;
  platform_announcement: string;
}

export interface StudioUser {
  id: string;
  name: string;
  email: string;
  notes: string;
  role: string;
  approval_status: string;
  is_active: boolean;
  max_keys: number | null;
  effective_max_keys: number;
  max_rate_limit_per_min: number | null;
  effective_max_rate_limit_per_min: number;
  created_at: string | null;
  last_login_at: string | null;
}

export interface StudioSignupPayload {
  name: string;
  email: string;
  password: string;
  notes?: string;
}

export interface StudioSignupResponse {
  created: boolean;
  authenticated: boolean;
  approval_status: string;
  message?: string;
  expires_at?: string;
  user?: StudioUser;
}

export interface StudioLoginPayload {
  email: string;
  password: string;
}

export interface StudioLoginResponse {
  authenticated: boolean;
  expires_at: string;
  user: StudioUser;
}

export interface StudioMeResponse {
  authenticated: boolean;
  user: StudioUser;
}

export interface StudioAccountUpdatePayload {
  name?: string;
  notes?: string;
  current_password?: string;
  new_password?: string;
}

export type StudioKeyScope = "read" | "extract" | "approve";

export interface StudioApiKey {
  id: string;
  name: string;
  key_prefix: string;
  status: string;
  scope: string;
  rate_limit_per_min: number | null;
  allowed_cidrs: string;
  rotated_from_id?: string | null;
  expires_at: string | null;
  last_used_at: string | null;
  usage_count: number;
  created_at: string;
  updated_at?: string | null;
  created_by?: string;
  updated_by?: string;
  revoked_at: string | null;
}

export interface StudioKeysQuota {
  active: number;
  max_keys: number;
  remaining: number;
}

export interface StudioKeysResponse {
  keys: StudioApiKey[];
  quota: StudioKeysQuota;
}

export interface StudioKeyCreatePayload {
  name: string;
  scope: StudioKeyScope | string;
  rate_limit_per_min?: number | null;
  allowed_cidrs?: string;
  expires_in_days?: number | null;
}

export interface StudioCreatedKeyResponse extends StudioApiKey {
  api_key: string;
}

export interface StudioKeyUpdatePayload {
  name?: string;
  scope?: StudioKeyScope | string;
  rate_limit_per_min?: number | null;
  allowed_cidrs?: string;
}

export interface StudioRotatedKeyResponse extends StudioApiKey {
  api_key: string;
  rotated_from_id: string;
  grace_hours: number;
}

export interface StudioHourlyBucket {
  hour: string;
  calls: number;
  failed: number;
}

export interface StudioTopTool {
  tool_name: string;
  calls: number;
  avg_ms: number;
}

export interface StudioOverviewSummary {
  active_keys: number;
  max_keys: number;
  total_all_time_calls: number;
  calls_24h: number;
  failed_24h: number;
  avg_duration_ms_24h: number;
}

export interface StudioOverviewResponse {
  user: StudioUser;
  summary: StudioOverviewSummary;
  hourly: StudioHourlyBucket[];
  top_tools: StudioTopTool[];
  keys: StudioApiKey[];
}

export interface StudioUsageParams {
  key_id?: string;
  status?: "" | "success" | "failed";
  tool?: string;
  limit?: number;
  offset?: number;
}

export interface StudioUsageEvent {
  id: string;
  api_key_id: string | null;
  tool_name: string;
  success: boolean;
  duration_ms: number;
  created_at: string;
  key_name: string | null;
  key_prefix: string | null;
}

export interface StudioUsageResponse {
  total: number;
  limit: number;
  offset: number;
  events: StudioUsageEvent[];
}

export interface StudioTimetable {
  id: string;
  owned_by_me: boolean;
  filename: string;
  page_number: number;
  crop_status: string;
  verification_status: string;
  metadata: Record<string, unknown>;
}

export interface StudioTimetablesResponse {
  timetables: StudioTimetable[];
}

export interface StudioPlaygroundRunPayload {
  tool_name: string;
  arguments?: Record<string, unknown>;
  key_id?: string | null;
}

export interface StudioPlaygroundRunResponse {
  ok: boolean;
  tool_name: string;
  duration_ms: number;
  result: unknown;
}

async function studioFetch<T>(path: string, options: RequestInit = {}): Promise<T> {
  const method = (options.method || "GET").toUpperCase();
  const cookieString = typeof document !== "undefined" ? document.cookie : "";
  const defaultHeaders = buildStudioHeaders(method, cookieString);
  const headers = new Headers(options.headers);
  for (const [k, v] of Object.entries(defaultHeaders)) {
    if (!headers.has(k)) {
      headers.set(k, v);
    }
  }
  if (options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(path, {
    credentials: "same-origin",
    ...options,
    headers,
  });

  const data = (await res.json().catch(() => ({}))) as Record<string, unknown>;
  if (!res.ok) {
    const detail = data.detail;
    const msg =
      typeof detail === "string"
        ? detail
        : detail !== undefined
          ? JSON.stringify(detail)
          : "Request failed";
    const retryHeader = res.headers.get("Retry-After");
    const retryAfter = retryHeader ? Number(retryHeader) : undefined;
    throw new StudioApiError(
      msg,
      res.status,
      Number.isFinite(retryAfter) ? retryAfter : undefined
    );
  }

  return data as T;
}

export interface ReportOptions {
  semesters: string[];
  sessions: string[];
  owned_timetables: number;
  indexed_slots: number;
  approved_slots: number;
}

export interface ScheduleReport {
  columns: string[];
  rows: string[][];
  count: number;
}

export function getReportOptions(): Promise<ReportOptions> {
  return studioFetch<ReportOptions>("/studio/api/reports/options");
}

export function getScheduleReport(query: string): Promise<ScheduleReport> {
  return studioFetch<ScheduleReport>(`/studio/api/reports?${query}`);
}

export function getPublicConfig(): Promise<StudioPublicConfig> {
  return studioFetch<StudioPublicConfig>("/studio/api/public-config");
}

export function signupStudio(payload: StudioSignupPayload): Promise<StudioSignupResponse> {
  return studioFetch<StudioSignupResponse>("/studio/api/signup", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function loginStudio(payload: StudioLoginPayload): Promise<StudioLoginResponse> {
  return studioFetch<StudioLoginResponse>("/studio/api/login", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function logoutStudio(): Promise<{ logged_out: boolean }> {
  return studioFetch<{ logged_out: boolean }>("/studio/api/logout", {
    method: "POST",
  });
}

export function getStudioMe(): Promise<StudioMeResponse> {
  return studioFetch<StudioMeResponse>("/studio/api/me");
}

export function updateStudioAccount(
  payload: StudioAccountUpdatePayload
): Promise<{ user: StudioUser }> {
  return studioFetch<{ user: StudioUser }>("/studio/api/account", {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function getStudioOverview(): Promise<StudioOverviewResponse> {
  return studioFetch<StudioOverviewResponse>("/studio/api/overview");
}

export function listStudioKeys(): Promise<StudioKeysResponse> {
  return studioFetch<StudioKeysResponse>("/studio/api/keys");
}

export function createStudioKey(
  payload: StudioKeyCreatePayload
): Promise<StudioCreatedKeyResponse> {
  return studioFetch<StudioCreatedKeyResponse>("/studio/api/keys", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateStudioKey(
  keyId: string,
  payload: StudioKeyUpdatePayload
): Promise<StudioApiKey> {
  return studioFetch<StudioApiKey>(`/studio/api/keys/${encodeURIComponent(keyId)}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function rotateStudioKey(
  keyId: string,
  graceHours = 0
): Promise<StudioRotatedKeyResponse> {
  return studioFetch<StudioRotatedKeyResponse>(
    `/studio/api/keys/${encodeURIComponent(keyId)}/rotate`,
    {
      method: "POST",
      body: JSON.stringify({ grace_hours: graceHours }),
    }
  );
}

export function revokeStudioKey(
  keyId: string
): Promise<{ revoked: boolean; id: string }> {
  return studioFetch<{ revoked: boolean; id: string }>(
    `/studio/api/keys/${encodeURIComponent(keyId)}/revoke`,
    {
      method: "POST",
    }
  );
}

export function deleteStudioKey(
  keyId: string
): Promise<{ deleted: boolean; id: string }> {
  return studioFetch<{ deleted: boolean; id: string }>(
    `/studio/api/keys/${encodeURIComponent(keyId)}`,
    {
      method: "DELETE",
    }
  );
}

export function listStudioUsage(
  params: StudioUsageParams = {}
): Promise<StudioUsageResponse> {
  const qs = new URLSearchParams();
  if (params.key_id) qs.set("key_id", params.key_id);
  if (params.status) qs.set("status", params.status);
  if (params.tool && params.tool.trim()) qs.set("tool", params.tool.trim());
  if (typeof params.limit === "number") qs.set("limit", String(params.limit));
  if (typeof params.offset === "number") qs.set("offset", String(params.offset));
  const query = qs.toString();
  return studioFetch<StudioUsageResponse>(
    `/studio/api/usage${query ? `?${query}` : ""}`
  );
}

export function listStudioTimetables(): Promise<StudioTimetablesResponse> {
  return studioFetch<StudioTimetablesResponse>("/studio/api/timetables");
}

export function runPlaygroundTool(
  payload: StudioPlaygroundRunPayload
): Promise<StudioPlaygroundRunResponse> {
  return studioFetch<StudioPlaygroundRunResponse>("/studio/api/playground/run", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}
