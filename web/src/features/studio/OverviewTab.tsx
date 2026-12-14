"use client";

import React from "react";
import { Activity, AlertTriangle, Gauge, KeyRound, RefreshCw } from "lucide-react";
import { Badge, Button, Card, StatCard, TelemetryChart, type TelemetryPoint } from "@feeliq/ui";
import type { StudioOverviewResponse } from "./studioClient";

export interface OverviewTabProps {
  overview: StudioOverviewResponse | null;
  loading: boolean;
  onRefresh: () => void;
}

/**
 * Developer Studio Overview tab showing 24h KPIs, hourly request telemetry chart, and top tools.
 */
export function OverviewTab({ overview, loading, onRefresh }: OverviewTabProps) {
  const summary = overview?.summary ?? {
    active_keys: 0,
    max_keys: 5,
    total_all_time_calls: 0,
    calls_24h: 0,
    failed_24h: 0,
    avg_duration_ms_24h: 0,
  };

  const successRate = summary.calls_24h
    ? Math.round(((summary.calls_24h - summary.failed_24h) / summary.calls_24h) * 1000) / 10
    : 100;

  const chartData: TelemetryPoint[] = (overview?.hourly ?? []).map((bucket) => ({
    label: bucket.hour.slice(11, 16),
    value: bucket.calls || 0,
    secondaryValue: bucket.failed || 0,
    hint: bucket.hour,
  }));

  const topTools = overview?.top_tools ?? [];

  return (
    <div>
      <div className="fq-studio-kpi-grid">
        <StatCard
          label="Active API Keys"
          value={summary.active_keys}
          hint={`Quota: ${summary.active_keys} / ${summary.max_keys}`}
          icon={<KeyRound size={16} aria-hidden="true" />}
        />
        <StatCard
          label="Calls (Last 24h)"
          value={summary.calls_24h}
          hint={`${summary.total_all_time_calls} all-time calls`}
          icon={<Activity size={16} aria-hidden="true" />}
        />
        <StatCard
          label="Failed Calls (24h)"
          value={summary.failed_24h}
          hint={`${successRate}% success rate`}
          tone={summary.failed_24h > 0 ? "warn" : "ok"}
          delta={summary.failed_24h > 0 ? `${summary.failed_24h} err` : "Healthy"}
          icon={<AlertTriangle size={16} aria-hidden="true" />}
        />
        <StatCard
          label="Avg Latency (24h)"
          value={`${summary.avg_duration_ms_24h} ms`}
          hint="Mean tool execution"
          icon={<Gauge size={16} aria-hidden="true" />}
        />
      </div>

      <div className="fq-studio-panel-grid">
        <Card
          title="24-Hour Request Volume"
          subtitle="Hourly MCP invocations and failures (UTC)"
          actions={
            <Button
              variant="secondary"
              size="sm"
              loading={loading}
              onClick={onRefresh}
              leftIcon={<RefreshCw size={13} aria-hidden="true" />}
            >
              Refresh
            </Button>
          }
        >
          <TelemetryChart
            data={chartData}
            mode="bar"
            height={210}
            primaryLabel="Calls"
            secondaryLabel="Failed"
            emptyText="No hourly telemetry available yet."
          />
        </Card>

        <Card title="Top Tools (24h)" subtitle="Most frequently invoked MCP tools">
          {topTools.length === 0 ? (
            <div style={{ color: "var(--color-ink-muted)", fontSize: 13, lineHeight: 1.55 }}>
              No tool invocations recorded in the last 24 hours. Use Playground or connect an AI
              agent.
            </div>
          ) : (
            <div style={{ display: "grid" }}>
              {topTools.map((tool, index) => (
                <div
                  key={tool.tool_name}
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    gap: 12,
                    padding: "10px 0",
                    borderBottom:
                      index < topTools.length - 1 ? "1px solid var(--color-border-soft)" : "none",
                  }}
                >
                  <code className="fq-mono" style={{ fontSize: 12.5, wordBreak: "break-word" }}>
                    {tool.tool_name}
                  </code>
                  <Badge tone="brand">
                    {tool.calls} calls · {tool.avg_ms} ms
                  </Badge>
                </div>
              ))}
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}
