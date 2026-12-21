"use client";

import React, { useMemo } from "react";
import {
  Activity,
  Cpu,
  KeyRound,
  MoreHorizontal,
  RefreshCw,
  ShieldAlert,
  Users,
} from "lucide-react";
import { TelemetryChart, type TelemetryPoint } from "@feeliq/ui";
import {
  formatAdminDate,
  type AdminActivityEvent,
  type AdminMetricsResponse,
  type AIMasterStatus,
  type AIProviderSummary,
} from "./adminClient";
import { StatusDot } from "./StatusDot";

export interface OverviewTabProps {
  metrics: AdminMetricsResponse | null;
  recentActivities: AdminActivityEvent[];
  aiProviders?: AIProviderSummary[];
  aiMasterStatus?: AIMasterStatus | null;
  loading: boolean;
  onRefresh: () => void;
  onViewUsage: () => void;
  onOpenAiModels: () => void;
  onOpenKeys: () => void;
}

function buildHourlySlots(metrics: AdminMetricsResponse | null): TelemetryPoint[] {
  const bucketMap = new Map<string, { calls: number; failed: number }>();
  for (const item of metrics?.hourly_usage ?? []) {
    const normalized = String(item.hour).replace(" ", "T").slice(0, 13) + ":00";
    bucketMap.set(normalized, {
      calls: Number(item.calls || 0),
      failed: Number(item.failed || 0),
    });
  }

  const now = new Date();
  now.setMinutes(0, 0, 0);
  const points: TelemetryPoint[] = [];
  for (let i = 11; i >= 0; i--) {
    const d = new Date(now.getTime() - i * 3_600_000);
    const key = d.toISOString().slice(0, 13) + ":00";
    const entry = bucketMap.get(key) ?? { calls: 0, failed: 0 };
    points.push({
      label: d.toLocaleTimeString([], { hour: "numeric" }),
      value: entry.calls,
      secondaryValue: entry.failed,
      hint: `${key} UTC`,
    });
  }
  return points;
}

function initialsFromActor(actor: string | null | undefined): string {
  const clean = (actor || "S").trim();
  const parts = clean.split(/[\s._-]+/).filter(Boolean);
  if (parts.length >= 2) return `${parts[0][0]}${parts[1][0]}`.toUpperCase();
  return clean.slice(0, 2).toUpperCase();
}

/**
 * Executive Overview matching the clean 4-cell strip + 2-column Bento layout
 * with active engine spotlight, smooth trend curve, tool breakdown, active keys, and activity feed.
 */
export function OverviewTab({
  metrics,
  recentActivities,
  aiProviders = [],
  aiMasterStatus = null,
  loading,
  onRefresh,
  onViewUsage,
  onOpenAiModels,
  onOpenKeys,
}: OverviewTabProps) {
  const calls24h = metrics?.tool_calls_24h ?? 0;
  const failed24h = metrics?.failed_calls_24h ?? 0;
  const okCount = Math.max(0, calls24h - failed24h);
  const okPct = calls24h > 0 ? Math.round((okCount / calls24h) * 100) : 100;

  const chartData = useMemo(() => buildHourlySlots(metrics), [metrics]);
  const topKeys = metrics?.top_keys ?? [];
  const topTools = metrics?.top_tools ?? [];
  const totalToolCalls = Math.max(
    1,
    topTools.reduce((sum, item) => sum + Number(item.calls_24h || 0), 0)
  );

  const defaultProvider =
    aiProviders.find((p) => p.is_default && p.is_active) ||
    aiProviders.find((p) => p.is_active) ||
    aiProviders[0];
  const activeProvidersCount = aiProviders.filter((p) => p.is_active).length;

  return (
    <div className="fq-adm-overview-wrap">
      {/* Row 1: Unified 4-Cell Metric Strip */}
      <section className="fq-adm-kpi-strip" aria-label="Key metrics">
        <div className="fq-adm-kpi-cell">
          <div className="fq-adm-kpi-label">
            <Users size={15} aria-hidden="true" />
            <span>Total Users</span>
          </div>
          <div className="fq-adm-kpi-bottom">
            <span className="fq-adm-kpi-value">{metrics?.total_users ?? 0}</span>
            <span
              className={`fq-adm-kpi-delta ${
                (metrics?.pending_users ?? 0) > 0 ? "warn" : "ok"
              }`}
            >
              {(metrics?.pending_users ?? 0) > 0
                ? `${metrics?.pending_users} pending`
                : `${metrics?.active_users ?? 0} active`}
            </span>
          </div>
        </div>

        <div className="fq-adm-kpi-cell">
          <div className="fq-adm-kpi-label">
            <KeyRound size={15} aria-hidden="true" />
            <span>Active Keys</span>
          </div>
          <div className="fq-adm-kpi-bottom">
            <span className="fq-adm-kpi-value">{metrics?.active_keys ?? 0}</span>
            <span
              className={`fq-adm-kpi-delta ${
                (metrics?.expiring_soon_keys ?? 0) > 0 ? "warn" : "ok"
              }`}
            >
              {(metrics?.expiring_soon_keys ?? 0) > 0
                ? `${metrics?.expiring_soon_keys} exp soon`
                : `${metrics?.total_keys ?? 0} total`}
            </span>
          </div>
        </div>

        <div className="fq-adm-kpi-cell">
          <div className="fq-adm-kpi-label">
            <Activity size={15} aria-hidden="true" />
            <span>Tool Calls (24h)</span>
          </div>
          <div className="fq-adm-kpi-bottom">
            <span className="fq-adm-kpi-value">{calls24h.toLocaleString()}</span>
            <span className="fq-adm-kpi-delta ok">{okPct}% success</span>
          </div>
        </div>

        <div className="fq-adm-kpi-cell">
          <div className="fq-adm-kpi-label">
            <ShieldAlert size={15} aria-hidden="true" />
            <span>Alerts &amp; Failures</span>
          </div>
          <div className="fq-adm-kpi-bottom">
            <span className="fq-adm-kpi-value">{failed24h}</span>
            <span
              className={`fq-adm-kpi-delta ${
                failed24h > 0 || (metrics?.locked_attempts ?? 0) > 0 ? "err" : "ok"
              }`}
            >
              {(metrics?.locked_attempts ?? 0) > 0
                ? `${metrics?.locked_attempts} locked`
                : "Clear"}
            </span>
          </div>
        </div>
      </section>

      {/* Row 2+: 2-Column Bento Workspace */}
      <div className="fq-adm-bento">
        <div className="fq-adm-bento-main">
          {/* Active Engine Spotlight */}
          <section className="fq-adm-surface">
            <div className="fq-adm-surface-head">
              <h2 className="fq-adm-surface-title">Active AI Engine</h2>
              <button
                type="button"
                className="fq-adm-more-btn"
                onClick={onOpenAiModels}
                aria-label="Open AI Models"
              >
                <MoreHorizontal size={16} aria-hidden="true" />
              </button>
            </div>

            <div className="fq-adm-spotlight-row">
              <div className="fq-adm-spotlight-identity">
                <span className="fq-adm-spotlight-avatar">
                  <Cpu size={18} aria-hidden="true" />
                </span>
                <div style={{ minWidth: 0 }}>
                  <div className="fq-adm-spotlight-kicker">
                    {defaultProvider ? defaultProvider.name : "MCP & Vision Engine"}
                  </div>
                  <div className="fq-adm-spotlight-val">
                    {defaultProvider?.selected_model || "Configured in AI Models"}
                  </div>
                </div>
              </div>

              <div>
                <div className="fq-adm-spotlight-kicker">Avg Latency</div>
                <div className="fq-adm-spotlight-val fq-tabular">
                  {metrics?.avg_duration_ms_24h ?? 0} ms
                </div>
              </div>

              <div>
                <div className="fq-adm-spotlight-kicker">Routing</div>
                <div className="fq-adm-spotlight-val">
                  {aiProviders.length > 0
                    ? `${activeProvidersCount} active · ${aiMasterStatus?.default_routing_mode ?? "auto"}`
                    : `${metrics?.active_sessions ?? 0} active sessions`}
                </div>
              </div>

              <div className="fq-adm-spotlight-actions">
                <button
                  type="button"
                  className="fq-adm-pill-outline"
                  onClick={onOpenAiModels}
                >
                  View details
                </button>
                <button
                  type="button"
                  className="fq-adm-pulse-circle"
                  onClick={onRefresh}
                  aria-label="Refresh telemetry"
                  title="Refresh"
                >
                  <RefreshCw
                    size={15}
                    className={loading ? "fq-spin" : ""}
                    aria-hidden="true"
                  />
                </button>
              </div>
            </div>
          </section>

          {/* Smooth Request Trends Chart */}
          <section className="fq-adm-surface">
            <div className="fq-adm-surface-head">
              <h2 className="fq-adm-surface-title">Request Trends</h2>
              <div className="fq-adm-chart-legend">
                <span className="fq-adm-chart-dot-item">
                  <span
                    className="fq-adm-chart-dot"
                    style={{ background: "var(--color-brand)" }}
                  />
                  <span>calls</span>
                </span>
                <span className="fq-adm-chart-dot-item">
                  <span
                    className="fq-adm-chart-dot"
                    style={{ background: "var(--color-err)" }}
                  />
                  <span>failed</span>
                </span>
              </div>
            </div>

            <TelemetryChart
              data={chartData}
              mode="smooth"
              height={220}
              primaryLabel="Calls"
              secondaryLabel="Failed"
              color="var(--color-brand)"
              secondaryColor="var(--color-err)"
              hideLegendHeader
              emptyText="No hourly telemetry recorded yet."
            />
          </section>

          {/* Minimal Recent Activity Table */}
          <section className="fq-adm-surface">
            <div className="fq-adm-surface-head">
              <h2 className="fq-adm-surface-title">Recent Activity</h2>
              <button type="button" className="fq-adm-text-link" onClick={onViewUsage}>
                View all
              </button>
            </div>

            {recentActivities.length === 0 ? (
              <div style={{ fontSize: 13, color: "var(--color-ink-muted)", padding: "8px 0" }}>
                No activity recorded yet.
              </div>
            ) : (
              <div className="fq-adm-clean-table-wrap">
                <table className="fq-adm-clean-table">
                  <thead>
                    <tr>
                      <th>Actor</th>
                      <th>Credential</th>
                      <th>Action</th>
                      <th>Time</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {recentActivities.slice(0, 5).map((row) => (
                      <tr key={row.event_id}>
                        <td>
                          <div className="fq-adm-actor-cell">
                            <span className="fq-adm-actor-avatar">
                              {initialsFromActor(row.actor)}
                            </span>
                            <span>{row.actor || "System"}</span>
                          </div>
                        </td>
                        <td className="fq-mono" style={{ fontSize: 12, color: "var(--color-ink-muted)" }}>
                          {row.key_prefix || row.event_kind}
                        </td>
                        <td className="fq-mono" style={{ fontSize: 12.5 }}>
                          {row.action}
                        </td>
                        <td className="fq-tabular" style={{ fontSize: 12, color: "var(--color-ink-muted)" }}>
                          {formatAdminDate(row.created_at)}
                        </td>
                        <td>
                          <StatusDot
                            tone={row.success ? "ok" : "err"}
                            label={row.success ? "Success" : "Failed"}
                          />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </div>

        <div className="fq-adm-bento-side">
          {/* Top Tools Progress Insight */}
          <section className="fq-adm-surface">
            <div className="fq-adm-surface-head">
              <h2 className="fq-adm-surface-title">Usage Insight</h2>
              <button
                type="button"
                className="fq-adm-more-btn"
                onClick={onViewUsage}
                aria-label="Open Usage & Audit"
              >
                <MoreHorizontal size={16} aria-hidden="true" />
              </button>
            </div>

            {topTools.length === 0 ? (
              <div style={{ fontSize: 13, color: "var(--color-ink-muted)" }}>
                No tool calls recorded in the last 24 hours.
              </div>
            ) : (
              <div className="fq-adm-insight-list">
                {topTools.slice(0, 5).map((tool) => {
                  const pct = Math.max(
                    1,
                    Math.round((Number(tool.calls_24h || 0) / totalToolCalls) * 100)
                  );
                  return (
                    <div key={tool.tool_name} className="fq-adm-insight-item">
                      <span className="fq-adm-insight-badge">
                        {tool.tool_name.slice(0, 2).toUpperCase()}
                      </span>
                      <div style={{ minWidth: 0 }}>
                        <div className="fq-adm-insight-top">
                          <span
                            style={{
                              overflow: "hidden",
                              textOverflow: "ellipsis",
                              whiteSpace: "nowrap",
                            }}
                          >
                            {tool.tool_name}
                          </span>
                          <span className="fq-adm-insight-pct">{pct}%</span>
                        </div>
                        <div className="fq-adm-insight-track">
                          <span
                            className="fq-adm-insight-fill"
                            style={{ width: `${pct}%` }}
                          />
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </section>

          {/* Compact Active Keys List */}
          <section className="fq-adm-surface">
            <div className="fq-adm-surface-head">
              <h2 className="fq-adm-surface-title">Active API Keys</h2>
              <button
                type="button"
                className="fq-adm-more-btn"
                onClick={onOpenKeys}
                aria-label="Open API Keys"
              >
                <MoreHorizontal size={16} aria-hidden="true" />
              </button>
            </div>

            {topKeys.length === 0 ? (
              <div style={{ fontSize: 13, color: "var(--color-ink-muted)" }}>
                No active key usage recorded yet.
              </div>
            ) : (
              <div className="fq-adm-compact-list">
                {topKeys.slice(0, 4).map((k) => (
                  <div key={k.id} className="fq-adm-compact-item">
                    <span className="fq-adm-compact-icon">
                      <KeyRound size={16} aria-hidden="true" />
                    </span>
                    <div style={{ minWidth: 0 }}>
                      <div className="fq-adm-compact-title">{k.name}</div>
                      <button
                        type="button"
                        className="fq-adm-text-link"
                        onClick={onOpenKeys}
                      >
                        View Details
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
