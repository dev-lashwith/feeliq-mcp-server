"use client";

import React, { useCallback, useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import {
  Badge,
  Button,
  Card,
  DataTable,
  Input,
  Select,
  type DataTableColumn,
} from "@feeliq/ui";
import {
  listStudioUsage,
  type StudioApiKey,
  type StudioUsageEvent,
} from "./studioClient";

export interface UsageTabProps {
  keys: StudioApiKey[];
}

/**
 * Paginated MCP API activity & latency stream with key, status, and tool filters.
 */
export function UsageTab({ keys }: UsageTabProps) {
  const [keyId, setKeyId] = useState("");
  const [status, setStatus] = useState<"" | "success" | "failed">("");
  const [tool, setTool] = useState("");
  const [debouncedTool, setDebouncedTool] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);

  const [events, setEvents] = useState<StudioUsageEvent[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedTool(tool);
      setPage(1);
    }, 200);
    return () => clearTimeout(timer);
  }, [tool]);

  const fetchUsage = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const res = await listStudioUsage({
        key_id: keyId || undefined,
        status: status || undefined,
        tool: debouncedTool || undefined,
        limit: pageSize,
        offset: (page - 1) * pageSize,
      });
      setEvents(res.events || []);
      setTotal(res.total || 0);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load usage events.");
    } finally {
      setLoading(false);
    }
  }, [keyId, status, debouncedTool, page, pageSize]);

  useEffect(() => {
    void fetchUsage();
  }, [fetchUsage]);

  const keyOptions = [
    { value: "", label: "All My Keys" },
    ...keys.map((k) => ({
      value: k.id,
      label: `${k.name} (${k.key_prefix}…)`,
    })),
  ];

  const columns: DataTableColumn<StudioUsageEvent>[] = [
    {
      key: "created_at",
      header: "Timestamp (UTC)",
      render: (e) => (
        <span className="fq-mono" style={{ fontSize: 12 }}>
          {String(e.created_at || "").replace("T", " ").slice(0, 19)}
        </span>
      ),
    },
    {
      key: "key_name",
      header: "Key",
      render: (e) => (
        <span>
          {e.key_name || "Deleted Key"}{" "}
          {e.key_prefix ? (
            <span className="fq-mono" style={{ color: "var(--color-ink-soft)", fontSize: 12 }}>
              ({e.key_prefix})
            </span>
          ) : null}
        </span>
      ),
    },
    {
      key: "tool_name",
      header: "MCP Tool",
      render: (e) => <code className="fq-mono">{e.tool_name}</code>,
    },
    {
      key: "duration_ms",
      header: "Latency",
      render: (e) => <span className="fq-mono">{e.duration_ms} ms</span>,
    },
    {
      key: "success",
      header: "Outcome",
      render: (e) => (
        <Badge tone={e.success ? "ok" : "err"}>{e.success ? "OK" : "Failed"}</Badge>
      ),
    },
  ];

  return (
    <Card
      title="Key Usage & Latency Stream"
      subtitle="Inspect individual MCP tool invocations across your API keys"
      padding="none"
      actions={
        <Button
          variant="secondary"
          size="sm"
          loading={loading}
          onClick={() => void fetchUsage()}
          leftIcon={<RefreshCw size={13} aria-hidden="true" />}
        >
          Refresh
        </Button>
      }
    >
      <div style={{ padding: "16px 16px 0", display: "flex", gap: 10, flexWrap: "wrap", alignItems: "end" }}>
        <div style={{ minWidth: 200, flex: "1 1 200px", maxWidth: 260 }}>
          <Select
            aria-label="Filter by API key"
            options={keyOptions}
            value={keyId}
            onChange={(e) => {
              setKeyId(e.target.value);
              setPage(1);
            }}
          />
        </div>
        <div style={{ minWidth: 140 }}>
          <Select
            aria-label="Filter by outcome status"
            options={[
              { value: "", label: "All Status" },
              { value: "success", label: "Succeeded" },
              { value: "failed", label: "Failed" },
            ]}
            value={status}
            onChange={(e) => {
              const v = e.target.value;
              setStatus(v === "success" || v === "failed" ? v : "");
              setPage(1);
            }}
          />
        </div>
        <div style={{ minWidth: 180, flex: "1 1 180px", maxWidth: 240 }}>
          <Input
            aria-label="Filter by MCP tool name"
            placeholder="Filter tool name..."
            value={tool}
            onChange={(e) => setTool(e.target.value)}
          />
        </div>
        <div style={{ width: 120 }}>
          <Select
            aria-label="Rows per page"
            options={[
              { value: "25", label: "25 / page" },
              { value: "50", label: "50 / page" },
              { value: "100", label: "100 / page" },
            ]}
            value={String(pageSize)}
            onChange={(e) => {
              setPageSize(Number(e.target.value));
              setPage(1);
            }}
          />
        </div>
      </div>

      {error ? (
        <div style={{ padding: "14px 16px 0" }}>
          <div role="alert" className="fq-studio-alert fq-studio-alert-err">
            {error}
          </div>
        </div>
      ) : null}

      <div style={{ padding: 16 }}>
        <DataTable
          columns={columns}
          rows={events}
          rowKey="id"
          loading={loading}
          page={page}
          pageSize={pageSize}
          totalCount={total}
          onPageChange={setPage}
          emptyTitle="No matching API activity found"
          emptyDescription="Adjust filters or run a tool in Playground to generate activity events."
        />
      </div>
    </Card>
  );
}
