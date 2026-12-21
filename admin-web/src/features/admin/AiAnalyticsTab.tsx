"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  Activity,
  Coins,
  Cpu,
  Gauge,
  RefreshCw,
  Sparkles,
} from "lucide-react";
import {
  Button,
  Card,
  DataTable,
  Select,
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
import { StatusDot } from "./StatusDot";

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
 * Clean AI Core Analytics workspace with unified 4-cell KPI strip,
 * resolved model breakdown, and sanitized failure log.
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
        <span style={{ fontSize: 12.5, color: "var(--color-ink-muted)" }}>
          {row.provider_type || "unknown"}
        </span>
      ),
    },
    {
      key: "is_free",
      header: "Tier",
      sortable: true,
      render: (row) => (
        <StatusDot
          tone={row.is_free ? "ok" : "warn"}
          label={row.is_free ? "Free" : "Paid"}
        />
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
        <span
          className="fq-tabular"
          style={{
            fontWeight: 600,
            color: row.failures > 0 ? "var(--color-err)" : "var(--color-ink-muted)",
          }}
        >
          {Number(row.failures ?? 0).toLocaleString()}
        </span>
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
      render: (row) => (
        <span className="fq-mono" style={{ fontSize: 12, color: "var(--color-ink-muted)" }}>
          {row.task_type || "—"}
        </span>
      ),
    },
    {
      key: "failure_kind",
      header: "Kind",
      render: (row) => (
        <StatusDot tone="err" label={row.failure_kind || "unknown"} />
      ),
    },
    {
      key: "error_summary",
      header: "Summary",
      render: (row) => (
        <span style={{ fontSize: 12.5, color: "var(--color-ink-muted)" }}>
          {row.error_summary || "No detail recorded"}
        </span>
      ),
    },
  ];

  return (
    <div className="fq-admin-stack">
      <div className="fq-admin-view-head" style={{ marginBottom: 0 }}>
        <h2 className="fq-admin-view-title">Inference Overview</h2>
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

      <section className="fq-adm-kpi-strip" aria-label="AI inference metrics">
        <div className="fq-adm-kpi-cell">
          <div className="fq-adm-kpi-label">
            <Activity size={15} aria-hidden="true" />
            <span>Total Requests</span>
          </div>
          <div className="fq-adm-kpi-bottom">
            <span className="fq-adm-kpi-value">{totalReq.toLocaleString()}</span>
            <span className="fq-adm-kpi-delta ok">
              {localPct}% local ({localReq}/{cloudReq})
            </span>
          </div>
        </div>

        <div className="fq-adm-kpi-cell">
          <div className="fq-adm-kpi-label">
            <Sparkles size={15} aria-hidden="true" />
            <span>Free vs Paid</span>
          </div>
          <div className="fq-adm-kpi-bottom">
            <span className="fq-adm-kpi-value">
              {freeReq.toLocaleString()} / {paidReq.toLocaleString()}
            </span>
            <span className={`fq-adm-kpi-delta ${freePct >= 50 ? "ok" : "warn"}`}>
              {freePct}% free
            </span>
          </div>
        </div>

        <div className="fq-adm-kpi-cell">
          <div className="fq-adm-kpi-label">
            <Cpu size={15} aria-hidden="true" />
            <span>Total Tokens</span>
          </div>
          <div className="fq-adm-kpi-bottom">
            <span className="fq-adm-kpi-value">
              {(analytics?.total_tokens ?? 0).toLocaleString()}
            </span>
            <span className="fq-adm-kpi-delta muted">
              {(analytics?.total_input_tokens ?? 0).toLocaleString()} in
            </span>
          </div>
        </div>

        <div className="fq-adm-kpi-cell">
          <div className="fq-adm-kpi-label">
            <Coins size={15} aria-hidden="true" />
            <span>Est. Cost (USD)</span>
          </div>
          <div className="fq-adm-kpi-bottom">
            <span className="fq-adm-kpi-value">
              {formatUsd(analytics?.total_cost_usd)}
            </span>
            <span className="fq-adm-kpi-delta muted">
              {Math.round(analytics?.avg_latency_ms ?? 0).toLocaleString()} ms avg
            </span>
          </div>
        </div>
      </section>

      <section className="fq-adm-surface" style={{ padding: "14px 22px" }}>
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 16,
            flexWrap: "wrap",
          }}
        >
          <StatusDot
            tone={failedReq > 0 ? "err" : "ok"}
            label={`Failure rate ${failurePct}% (${failedReq.toLocaleString()} failed)`}
          />
          <span
            className="fq-tabular"
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 6,
              fontSize: 12.5,
              color: "var(--color-ink-muted)",
            }}
          >
            <Gauge size={14} aria-hidden="true" />
            {Math.round(analytics?.avg_latency_ms ?? 0).toLocaleString()} ms average latency ({windowVal})
          </span>
        </div>
      </section>

      <Card
        title="Resolved Model Breakdown"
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
          emptyDescription="AI usage logs will appear here once requests are routed."
        />
      </Card>

      <Card
        title="Recent Failures"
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
