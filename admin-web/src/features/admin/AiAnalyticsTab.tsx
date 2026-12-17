"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Coins,
  Cpu,
  Gauge,
  RefreshCw,
  Sparkles,
} from "lucide-react";
import {
  Badge,
  Button,
  Card,
  DataTable,
  Select,
  StatCard,
  type DataTableColumn,
} from "@feeliq/ui";
import {
  formatAdminDate,
  getAiAnalytics,
  type AIAnalyticsFailureRow,
  type AIAnalyticsModelRow,
  type AIAnalyticsResponse,
  type AIAnalyticsWindow,
} from "./adminClient";

export interface AiAnalyticsTabProps {
  refreshSignal?: number;
  onNotify: (
    variant: "success" | "error" | "info",
    title: string,
    description?: string
  ) => void;
}

function formatUsd(value: number | undefined | null): string {
  const num = Number(value ?? 0);
  if (!Number.isFinite(num)) return "$0.0000";
  if (num > 0 && num < 0.0001) return `$${num.toFixed(6)}`;
  return `$${num.toFixed(4)}`;
}

/**
 * AI Core Analytics tab displaying request distribution (local/cloud, free/paid),
 * token usage, cost breakdown, per-model telemetry, and sanitized recent failures.
 */
export function AiAnalyticsTab({
  refreshSignal = 0,
  onNotify,
}: AiAnalyticsTabProps) {
  const [windowVal, setWindowVal] = useState<AIAnalyticsWindow>("24h");
  const [analytics, setAnalytics] = useState<AIAnalyticsResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const analyticsReqCounterRef = useRef(0);

  const loadAnalytics = useCallback(
    async (selectedWindow: AIAnalyticsWindow) => {
      const reqId = ++analyticsReqCounterRef.current;
      setLoading(true);
      setError("");
      try {
        const data = await getAiAnalytics(selectedWindow);
        if (reqId !== analyticsReqCounterRef.current) return;
        setAnalytics(data);
      } catch (err) {
        if (reqId !== analyticsReqCounterRef.current) return;
        const msg =
          err instanceof Error ? err.message : "Failed to load AI analytics.";
        setError(msg);
        onNotify("error", "Failed to load AI analytics", msg);
      } finally {
        if (reqId === analyticsReqCounterRef.current) {
          setLoading(false);
        }
      }
    },
    [onNotify]
  );

  useEffect(() => {
    void loadAnalytics(windowVal);
  }, [loadAnalytics, windowVal, refreshSignal]);

  const totalReq = analytics?.total_requests ?? 0;
  const localReq = analytics?.local_requests ?? 0;
  const cloudReq = analytics?.cloud_requests ?? 0;
  const freeReq = analytics?.free_requests ?? 0;
  const paidReq = analytics?.paid_requests ?? 0;
  const failedReq = analytics?.failed_requests ?? 0;
  const failurePct = ((analytics?.failure_rate ?? 0) * 100).toFixed(1);
  const freePct = totalReq > 0 ? Math.round((freeReq / totalReq) * 100) : 100;
  const localPct = totalReq > 0 ? Math.round((localReq / totalReq) * 100) : 0;

  const modelColumns: DataTableColumn<AIAnalyticsModelRow>[] = [
    {
      key: "resolved_model",
      header: "Resolved Model",
      sortable: true,
      render: (row) => (
        <code className="fq-mono" style={{ fontSize: 12.5, fontWeight: 600 }}>
          {row.resolved_model || "—"}
        </code>
      ),
    },
    {
      key: "provider_type",
      header: "Provider",
      sortable: true,
      render: (row) => (
        <Badge tone="brand">{row.provider_type || "unknown"}</Badge>
      ),
    },
    {
      key: "is_free",
      header: "Tier",
      sortable: true,
      render: (row) => (
        <Badge tone={row.is_free ? "ok" : "accent"}>
          {row.is_free ? "Free" : "Paid"}
        </Badge>
      ),
    },
    {
      key: "requests",
      header: "Requests",
      align: "right",
      sortable: true,
      render: (row) => (
        <span className="fq-tabular">{Number(row.requests ?? 0).toLocaleString()}</span>
      ),
    },
    {
      key: "tokens",
      header: "Tokens (In / Out)",
      align: "right",
      sortable: true,
      render: (row) => (
        <div className="fq-tabular">
          <div style={{ fontWeight: 600 }}>
            {Number(row.tokens ?? 0).toLocaleString()}
          </div>
          <div style={{ fontSize: 11, color: "var(--color-ink-muted)" }}>
            {Number(row.input_tokens ?? 0).toLocaleString()} /{" "}
            {Number(row.output_tokens ?? 0).toLocaleString()}
          </div>
        </div>
      ),
    },
    {
      key: "cost_usd",
      header: "Cost (USD)",
      align: "right",
      sortable: true,
      render: (row) => (
        <span className="fq-tabular">{formatUsd(row.cost_usd)}</span>
      ),
    },
    {
      key: "avg_latency_ms",
      header: "Avg Latency",
      align: "right",
      sortable: true,
      render: (row) => (
        <span className="fq-tabular">
          {Math.round(Number(row.avg_latency_ms ?? 0)).toLocaleString()} ms
        </span>
      ),
    },
    {
      key: "failures",
      header: "Failures",
      align: "right",
      sortable: true,
      render: (row) => (
        <Badge tone={row.failures > 0 ? "err" : "ok"}>
          {Number(row.failures ?? 0).toLocaleString()}
        </Badge>
      ),
    },
  ];

  const failureColumns: DataTableColumn<AIAnalyticsFailureRow>[] = [
    {
      key: "created_at",
      header: "Time",
      render: (row) => (
        <span className="fq-tabular" style={{ fontSize: 12, whiteSpace: "nowrap" }}>
          {formatAdminDate(row.created_at)}
        </span>
      ),
    },
    {
      key: "provider_name",
      header: "Provider",
      render: (row) => (
        <div>
          <div style={{ fontWeight: 600 }}>{row.provider_name || "Unknown"}</div>
          <div style={{ fontSize: 11.5, color: "var(--color-ink-muted)" }}>
            {row.provider_type || "—"}
          </div>
        </div>
      ),
    },
    {
      key: "model_id",
      header: "Model",
      render: (row) => (
        <code className="fq-mono" style={{ fontSize: 12 }}>
          {row.model_id || "—"}
        </code>
      ),
    },
    {
      key: "task_type",
      header: "Task",
      render: (row) => <Badge tone="neutral">{row.task_type || "—"}</Badge>,
    },
    {
      key: "failure_kind",
      header: "Kind",
      render: (row) => <Badge tone="err">{row.failure_kind || "unknown"}</Badge>,
    },
    {
      key: "error_summary",
      header: "Sanitized Summary",
      render: (row) => (
        <span style={{ fontSize: 12.5, color: "var(--color-ink-muted)" }}>
          {row.error_summary || "No detail recorded"}
        </span>
      ),
    },
  ];

  return (
    <div className="fq-admin-stack">
      <div className="fq-admin-view-head" style={{ marginBottom: 2 }}>
        <div>
          <h1 className="fq-admin-view-title">AI Analytics</h1>
          <p className="fq-admin-view-subtitle">
            Local vs. cloud inference mix, free-first routing savings, token throughput, USD
            spending, and sanitized provider failures.
          </p>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <div style={{ width: 150 }}>
            <Select
              aria-label="Analytics time window"
              value={windowVal}
              onChange={(e) => setWindowVal(e.target.value as AIAnalyticsWindow)}
              options={[
                { value: "24h", label: "Last 24 hours" },
                { value: "7d", label: "Last 7 days" },
                { value: "30d", label: "Last 30 days" },
              ]}
            />
          </div>
          <Button
            variant="soft"
            size="md"
            loading={loading}
            onClick={() => void loadAnalytics(windowVal)}
            leftIcon={<RefreshCw size={14} aria-hidden="true" />}
          >
            Refresh
          </Button>
        </div>
      </div>

      {error ? (
        <div className="fq-admin-alert fq-admin-alert-err" role="alert">
          {error}
        </div>
      ) : null}

      <div className="fq-admin-kpi-grid" style={{ marginBottom: 0 }}>
        <StatCard
          label="Total AI Requests"
          value={totalReq.toLocaleString()}
          hint={`${localReq.toLocaleString()} local · ${cloudReq.toLocaleString()} cloud`}
          delta={`${localPct}% local`}
          tone={localReq > 0 ? "ok" : "brand"}
          icon={<Activity size={16} aria-hidden="true" />}
        />
        <StatCard
          label="Free vs. Paid"
          value={`${freeReq.toLocaleString()} / ${paidReq.toLocaleString()}`}
          hint="Free-tier vs. paid requests"
          delta={`${freePct}% free`}
          tone={freePct >= 50 ? "ok" : "accent"}
          icon={<Sparkles size={16} aria-hidden="true" />}
        />
        <StatCard
          label="Total Tokens"
          value={(analytics?.total_tokens ?? 0).toLocaleString()}
          hint={`${(analytics?.total_input_tokens ?? 0).toLocaleString()} in · ${(analytics?.total_output_tokens ?? 0).toLocaleString()} out`}
          icon={<Cpu size={16} aria-hidden="true" />}
        />
        <StatCard
          label="Cost (USD)"
          value={formatUsd(analytics?.total_cost_usd)}
          hint={`Est ${formatUsd(analytics?.estimated_cost_usd)} · Rep ${formatUsd(analytics?.reported_cost_usd)}`}
          tone={(analytics?.total_cost_usd ?? 0) > 0 ? "accent" : "ok"}
          icon={<Coins size={16} aria-hidden="true" />}
        />
      </div>

      <div className="fq-admin-two-col" style={{ marginBottom: 0 }}>
        <StatCard
          label="Failure Rate"
          value={`${failurePct}%`}
          hint={`${failedReq.toLocaleString()} failed out of ${totalReq.toLocaleString()}`}
          delta={failedReq > 0 ? "Attention" : "Healthy"}
          tone={failedReq > 0 ? "err" : "ok"}
          icon={
            failedReq > 0 ? (
              <AlertTriangle size={16} aria-hidden="true" />
            ) : (
              <CheckCircle2 size={16} aria-hidden="true" />
            )
          }
        />
        <StatCard
          label="Average Latency"
          value={`${Math.round(analytics?.avg_latency_ms ?? 0).toLocaleString()} ms`}
          hint={`Aggregated across ${windowVal} window`}
          icon={<Gauge size={16} aria-hidden="true" />}
        />
      </div>

      <Card
        title="Resolved Model Breakdown"
        subtitle={`Per-model requests, tokens, cost, and latency (${windowVal})`}
        padding="none"
      >
        <DataTable
          columns={modelColumns}
          rows={analytics?.by_model ?? []}
          rowKey={(row, idx) =>
            `${row.provider_type}:${row.resolved_model}:${row.is_free ? "free" : "paid"}:${idx}`
          }
          loading={loading}
          emptyTitle="No AI model telemetry in this window"
          emptyDescription="AI usage logs will appear here once requests are routed through FeelIQ AI Core."
        />
      </Card>

      <Card
        title="Recent Failures"
        subtitle="Sanitized provider and model failure events (secrets and document contents redacted)"
        padding="none"
      >
        <DataTable
          columns={failureColumns}
          rows={analytics?.recent_failures ?? []}
          rowKey={(row, idx) => row.id || idx}
          loading={loading}
          compact
          emptyTitle="No recent AI failures"
          emptyDescription="All recent AI provider calls in this window succeeded."
        />
      </Card>
    </div>
  );
}
