"use client";

import React, { useMemo } from "react";
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  KeyRound,
  RefreshCw,
  ShieldAlert,
  Users,
} from "lucide-react";
import {
  Badge,
  Button,
  Card,
  DataTable,
  StatCard,
  TelemetryChart,
  type DataTableColumn,
  type TelemetryPoint,
} from "@feeliq/ui";
import {
  formatAdminDate,
  type AdminActivityEvent,
  type AdminMetricsResponse,
} from "./adminClient";

export interface OverviewTabProps {
  metrics: AdminMetricsResponse | null;
  recentActivities: AdminActivityEvent[];
  loading: boolean;
  onRefresh: () => void;
  onViewUsage: () => void;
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
  for (let i = 23; i >= 0; i--) {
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

/**
 * Admin Overview view with 24h KPI cards, request telemetry chart, top keys/tools, and recent audit events.
 */
export function OverviewTab({
  metrics,
  recentActivities,
  loading,
  onRefresh,
  onViewUsage,
}: OverviewTabProps) {
  const calls24h = metrics?.tool_calls_24h ?? 0;
  const failed24h = metrics?.failed_calls_24h ?? 0;
  const okCount = Math.max(0, calls24h - failed24h);
  const okPct = calls24h > 0 ? Math.round((okCount / calls24h) * 100) : 100;

  const chartData = useMemo(() => buildHourlySlots(metrics), [metrics]);
  const topKeys = metrics?.top_keys ?? [];
  const topTools = metrics?.top_tools ?? [];
  const topKeyMax = Math.max(1, ...topKeys.map((k) => k.calls_24h));
  const topToolMax = Math.max(1, ...topTools.map((t) => t.calls_24h));

  const recentColumns: DataTableColumn<AdminActivityEvent>[] = [
    {
      key: "created_at",
      header: "Time",
      render: (row) => (
        <span className="fq-tabular" style={{ fontSize: 12.5, whiteSpace: "nowrap" }}>
          {formatAdminDate(row.created_at)}
        </span>
      ),
    },
    {
      key: "event_kind",
      header: "Type",
      render: (row) => (
        <Badge tone={row.event_kind === "Admin action" ? "warn" : "brand"}>
          {row.event_kind}
        </Badge>
      ),
    },
    {
      key: "actor",
      header: "Actor",
      render: (row) => (
        <div>
          <div style={{ fontWeight: 600 }}>{row.actor || "Unknown"}</div>
          {row.key_prefix ? (
            <div className="fq-mono" style={{ fontSize: 11.5, color: "var(--color-ink-muted)" }}>
              {row.key_prefix}
            </div>
          ) : null}
        </div>
      ),
    },
    {
      key: "action",
      header: "Action",
      render: (row) => (
        <code className="fq-mono" style={{ fontSize: 12.5 }}>
          {row.action}
        </code>
      ),
    },
    {
      key: "success",
      header: "Result",
      render: (row) => (
        <Badge tone={row.success ? "ok" : "err"}>
          {row.success ? "Success" : "Failed"}
        </Badge>
      ),
    },
  ];

  return (
    <div>
      <div className="fq-admin-view-head">
        <div>
          <h1 className="fq-admin-view-title">Overview</h1>
          <p className="fq-admin-view-subtitle">
            Real-time MCP API traffic, authorized credentials, latency, and security telemetry.
          </p>
        </div>
        <Button
          variant="soft"
          size="md"
          loading={loading}
          onClick={onRefresh}
          leftIcon={<RefreshCw size={14} aria-hidden="true" />}
        >
          Refresh data
        </Button>
      </div>

      <div className="fq-admin-kpi-grid">
        <StatCard
          label="Active API Users"
          value={metrics?.active_users ?? 0}
          hint={`${metrics?.total_users ?? 0} total`}
          delta={
            (metrics?.pending_users ?? 0) > 0
              ? `${metrics?.pending_users} pending`
              : "Approved"
          }
          tone={(metrics?.pending_users ?? 0) > 0 ? "warn" : "ok"}
          icon={<Users size={16} aria-hidden="true" />}
        />
        <StatCard
          label="Authorized Keys"
          value={metrics?.active_keys ?? 0}
          hint={`${metrics?.total_keys ?? 0} total keys`}
          delta={`${metrics?.expiring_soon_keys ?? 0} exp soon`}
          tone={(metrics?.expiring_soon_keys ?? 0) > 0 ? "warn" : "brand"}
          icon={<KeyRound size={16} aria-hidden="true" />}
        />
        <StatCard
          label="Tool Calls (24h)"
          value={calls24h.toLocaleString()}
          hint={`${metrics?.avg_duration_ms_24h ?? 0} ms avg`}
          delta={`${okPct}% ok`}
          tone="ok"
          icon={<Activity size={16} aria-hidden="true" />}
        />
        <StatCard
          label="Alerts & Failures"
          value={failed24h}
          hint={`${metrics?.locked_attempts ?? 0} active lockouts`}
          delta={failed24h > 0 || (metrics?.locked_attempts ?? 0) > 0 ? "Attention" : "Clear"}
          tone={failed24h > 0 || (metrics?.locked_attempts ?? 0) > 0 ? "err" : "ok"}
          icon={
            failed24h > 0 ? (
              <AlertTriangle size={16} aria-hidden="true" />
            ) : (
              <ShieldAlert size={16} aria-hidden="true" />
            )
          }
        />
      </div>

      <div className="fq-admin-overview-grid">
        <Card
          title="Request Telemetry"
          subtitle="Last 24 hours hourly MCP volume and failed calls"
          actions={
            <div style={{ display: "inline-flex", gap: 8, alignItems: "center" }}>
              <Badge tone="ok">{okCount.toLocaleString()} ok</Badge>
              <Badge tone="brand">{metrics?.active_sessions ?? 0} admin sessions</Badge>
              <Badge tone="neutral">{metrics?.active_studio_sessions ?? 0} studio sessions</Badge>
            </div>
          }
        >
          <TelemetryChart
            data={chartData}
            mode="bar"
            height={220}
            primaryLabel="Calls"
            secondaryLabel="Failed"
            emptyText="No hourly telemetry recorded yet."
          />
        </Card>

        <div className="fq-admin-stack">
          <Card title="Most Active Keys" subtitle="Ranked by calls in last 24h">
            {topKeys.length === 0 ? (
              <div style={{ fontSize: 13, color: "var(--color-ink-muted)" }}>
                No active key usage recorded yet.
              </div>
            ) : (
              <div className="fq-admin-meter-list">
                {topKeys.map((k) => (
                  <div key={k.id} className="fq-admin-meter-item">
                    <span style={{ fontWeight: 600, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                      {k.name}
                    </span>
                    <strong className="fq-tabular">{k.calls_24h}</strong>
                    <span style={{ fontSize: 11.5, color: "var(--color-ink-muted)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                      {k.user_name} · <code className="fq-mono">{k.key_prefix}</code>
                    </span>
                    <span className="fq-tabular" style={{ fontSize: 11.5, color: "var(--color-ink-muted)" }}>
                      {k.usage_count} total
                    </span>
                    <div className="fq-admin-meter-bar">
                      <span
                        className="fq-admin-meter-fill"
                        style={{ width: `${Math.max(4, (k.calls_24h / topKeyMax) * 100)}%` }}
                      />
                    </div>
                  </div>
                ))}
              </div>
            )}
          </Card>

          <Card title="Top MCP Tools (24h)" subtitle="Call volume and average latency">
            {topTools.length === 0 ? (
              <div style={{ fontSize: 13, color: "var(--color-ink-muted)" }}>
                No tool calls recorded in the last 24 hours.
              </div>
            ) : (
              <div className="fq-admin-meter-list">
                {topTools.map((tool) => (
                  <div key={tool.tool_name} className="fq-admin-meter-item">
                    <code className="fq-mono" style={{ fontWeight: 600, fontSize: 12 }}>
                      {tool.tool_name}
                    </code>
                    <strong className="fq-tabular">{tool.calls_24h}</strong>
                    <span style={{ fontSize: 11.5, color: "var(--color-ink-muted)" }}>
                      Avg {tool.avg_ms} ms
                    </span>
                    <span className="fq-tabular" style={{ fontSize: 11.5, color: "var(--color-ink-muted)" }}>
                      {tool.failed_24h} failed
                    </span>
                    <div className="fq-admin-meter-bar">
                      <span
                        className="fq-admin-meter-fill"
                        style={{ width: `${Math.max(4, (tool.calls_24h / topToolMax) * 100)}%` }}
                      />
                    </div>
                  </div>
                ))}
              </div>
            )}
          </Card>
        </div>
      </div>

      <Card
        title="Recent Activity & Auditlog"
        subtitle="Latest authenticated MCP tool executions and admin control actions"
        padding="none"
        actions={
          <Button
            variant="soft"
            size="sm"
            onClick={onViewUsage}
            rightIcon={<ArrowRight size={13} aria-hidden="true" />}
          >
            View full auditlog
          </Button>
        }
      >
        <DataTable
          columns={recentColumns}
          rows={recentActivities.slice(0, 6)}
          rowKey="event_id"
          compact
          loading={loading}
          emptyTitle="No activity recorded yet"
          emptyDescription="API tool calls and admin actions will appear here once active."
        />
      </Card>
    </div>
  );
}
