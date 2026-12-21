"use client";

import React, { useState } from "react";
import { Download, RefreshCw, Search } from "lucide-react";
import { Button, DataTable, Input, Select, type DataTableColumn } from "@feeliq/ui";
import { StatusDot } from "./StatusDot";
import {
  exportAdminUsageCsv,
  formatAdminDate,
  type AdminActivityEvent,
} from "./adminClient";

export interface UsageTabProps {
  activities: AdminActivityEvent[];
  total: number;
  page: number;
  pageSize: number;
  loading: boolean;
  search: string;
  kindFilter: string;
  successFilter: string;
  onSearchChange: (value: string) => void;
  onKindFilterChange: (value: string) => void;
  onSuccessFilterChange: (value: string) => void;
  onPageChange: (page: number) => void;
  onRefresh: () => void;
  onNotify: (variant: "success" | "error" | "info", title: string, description?: string) => void;
}

/**
 * Auditlog & Usage tab with server-side filters, pagination, and authenticated CSV download.
 */
export function UsageTab({
  activities,
  total,
  page,
  pageSize,
  loading,
  search,
  kindFilter,
  successFilter,
  onSearchChange,
  onKindFilterChange,
  onSuccessFilterChange,
  onPageChange,
  onRefresh,
  onNotify,
}: UsageTabProps) {
  const [exporting, setExporting] = useState(false);

  const handleExportCsv = async () => {
    setExporting(true);
    try {
      const { blob, filename } = await exportAdminUsageCsv({
        q: search.trim(),
        kind: kindFilter,
        success: successFilter,
      });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = filename;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      onNotify("success", "CSV audit exported", filename);
    } catch (err) {
      onNotify("error", "CSV export failed", err instanceof Error ? err.message : undefined);
    } finally {
      setExporting(false);
    }
  };

  const columns: DataTableColumn<AdminActivityEvent>[] = [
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
      key: "event_kind",
      header: "Type",
      render: (row) => (
        <span style={{ fontSize: 12.5, color: "var(--color-ink-muted)" }}>
          {row.event_kind}
        </span>
      ),
    },
    {
      key: "actor",
      header: "Actor",
      render: (row) => <span style={{ fontWeight: 500 }}>{row.actor || "Unknown"}</span>,
    },
    {
      key: "key_prefix",
      header: "Key prefix",
      render: (row) => (
        <span className="fq-mono" style={{ fontSize: 12 }}>
          {row.key_prefix || "—"}
        </span>
      ),
    },
    {
      key: "action",
      header: "Action",
      render: (row) => (
        <code className="fq-mono" style={{ fontSize: 12.5, fontWeight: 600 }}>
          {row.action}
        </code>
      ),
    },
    {
      key: "success",
      header: "Result",
      render: (row) => (
        <StatusDot
          tone={row.success ? "ok" : "err"}
          label={row.success ? "Success" : "Failed"}
        />
      ),
    },
    {
      key: "duration_ms",
      header: "Duration",
      align: "right",
      render: (row) => (
        <span className="fq-tabular" style={{ fontSize: 12.5 }}>
          {row.duration_ms} ms
        </span>
      ),
    },
  ];

  return (
    <div>
      <div className="fq-admin-view-head">
        <div>
          <h1 className="fq-admin-view-title">Usage &amp; Audit</h1>
          <p className="fq-admin-view-subtitle">
            Server-filtered stream across MCP tool executions and admin control-plane changes.
          </p>
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <Button
            variant="dark"
            size="md"
            loading={exporting}
            onClick={handleExportCsv}
            leftIcon={<Download size={14} aria-hidden="true" />}
          >
            Export CSV
          </Button>
          <Button
            variant="soft"
            size="md"
            loading={loading}
            onClick={onRefresh}
            leftIcon={<RefreshCw size={14} aria-hidden="true" />}
          >
            Refresh
          </Button>
        </div>
      </div>

      <div className="fq-admin-toolbar">
        <span style={{ fontSize: 12.5, color: "var(--color-ink-muted)" }}>
          {total} total matching events
        </span>
        <div className="fq-admin-filters">
          <div className="fq-admin-filter-control">
            <Select
              aria-label="Filter by event type"
              value={kindFilter}
              onChange={(e) => onKindFilterChange(e.target.value)}
              options={[
                { value: "", label: "All types" },
                { value: "api", label: "MCP tool" },
                { value: "admin", label: "Admin action" },
              ]}
            />
          </div>
          <div className="fq-admin-filter-control">
            <Select
              aria-label="Filter by result"
              value={successFilter}
              onChange={(e) => onSuccessFilterChange(e.target.value)}
              options={[
                { value: "", label: "All results" },
                { value: "1", label: "Success" },
                { value: "0", label: "Failed" },
              ]}
            />
          </div>
          <div className="fq-admin-filter-search">
            <Input
              aria-label="Search audit events"
              type="search"
              placeholder="Search actor, key, or action"
              value={search}
              onChange={(e) => onSearchChange(e.target.value)}
              leftAddon={<Search size={14} aria-hidden="true" />}
            />
          </div>
        </div>
      </div>

      <DataTable
        columns={columns}
        rows={activities}
        rowKey="event_id"
        loading={loading}
        page={page}
        pageSize={pageSize}
        totalCount={total}
        onPageChange={onPageChange}
        emptyTitle="No matching activity"
        emptyDescription="Adjust your filters or wait for MCP traffic."
      />
    </div>
  );
}
