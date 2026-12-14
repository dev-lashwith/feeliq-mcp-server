"use client";

import React, { useState } from "react";
import { RefreshCw, Search, Trash2 } from "lucide-react";
import {
  Button,
  ConfirmModal,
  DataTable,
  Input,
  type DataTableColumn,
} from "@feeliq/ui";
import {
  deleteAdminDocument,
  formatAdminDate,
  type AdminDocumentRecord,
} from "./adminClient";

export interface DocumentsTabProps {
  documents: AdminDocumentRecord[];
  total: number;
  page: number;
  pageSize: number;
  loading: boolean;
  search: string;
  onSearchChange: (value: string) => void;
  onPageChange: (page: number) => void;
  onRefresh: () => void;
  onMutated: () => Promise<void> | void;
  onNotify: (variant: "success" | "error" | "info", title: string, description?: string) => void;
}

/**
 * Documents & Timetables moderation tab for inspecting and deleting stored uploads across DB & storage.
 */
export function DocumentsTab({
  documents,
  total,
  page,
  pageSize,
  loading,
  search,
  onSearchChange,
  onPageChange,
  onRefresh,
  onMutated,
  onNotify,
}: DocumentsTabProps) {
  const [deletingDoc, setDeletingDoc] = useState<AdminDocumentRecord | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);

  const handleConfirmDelete = async () => {
    if (!deletingDoc) return;
    setDeleteBusy(true);
    try {
      await deleteAdminDocument(deletingDoc.id);
      setDeletingDoc(null);
      await onMutated();
      onNotify("success", "Document removed", deletingDoc.filename);
    } catch (err) {
      onNotify(
        "error",
        "Failed to delete document",
        err instanceof Error ? err.message : undefined
      );
    } finally {
      setDeleteBusy(false);
    }
  };

  const columns: DataTableColumn<AdminDocumentRecord>[] = [
    {
      key: "filename",
      header: "Filename",
      render: (row) => (
        <div>
          <div style={{ fontWeight: 600 }}>{row.filename}</div>
          <div className="fq-mono" style={{ fontSize: 11.5, color: "var(--color-ink-muted)" }}>
            {row.id}
          </div>
        </div>
      ),
    },
    {
      key: "owner",
      header: "Owner",
      render: (row) => (
        <span>{row.owner_email || row.owner_name || "System / Unassigned"}</span>
      ),
    },
    {
      key: "page_count",
      header: "Pages",
      align: "right",
      render: (row) => <span className="fq-tabular">{row.page_count}</span>,
    },
    {
      key: "timetable_count",
      header: "Timetables",
      align: "right",
      render: (row) => <span className="fq-tabular">{row.timetable_count ?? 0}</span>,
    },
    {
      key: "uploaded_at",
      header: "Uploaded",
      render: (row) => (
        <span style={{ fontSize: 12, whiteSpace: "nowrap" }}>
          {formatAdminDate(row.uploaded_at)}
        </span>
      ),
    },
    {
      key: "actions",
      header: "",
      align: "right",
      render: (row) => (
        <div className="fq-admin-row-actions">
          <Button
            variant="danger"
            size="sm"
            onClick={() => setDeletingDoc(row)}
            leftIcon={<Trash2 size={13} aria-hidden="true" />}
          >
            Delete
          </Button>
        </div>
      ),
    },
  ];

  return (
    <div>
      <div className="fq-admin-view-head">
        <div>
          <h1 className="fq-admin-view-title">Documents &amp; Timetables</h1>
          <p className="fq-admin-view-subtitle">
            Moderate uploaded PDFs, inspect page counts, and remove stored datasets across database
            and object storage.
          </p>
        </div>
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

      <div className="fq-admin-toolbar">
        <span style={{ fontSize: 12.5, color: "var(--color-ink-muted)" }}>
          {total} document(s) stored
        </span>
        <div className="fq-admin-filters">
          <div className="fq-admin-filter-search">
            <Input
              aria-label="Search documents"
              type="search"
              placeholder="Search filename or owner email"
              value={search}
              onChange={(e) => onSearchChange(e.target.value)}
              leftAddon={<Search size={14} aria-hidden="true" />}
            />
          </div>
        </div>
      </div>

      <DataTable
        columns={columns}
        rows={documents}
        rowKey="id"
        loading={loading}
        page={page}
        pageSize={pageSize}
        totalCount={total}
        onPageChange={onPageChange}
        emptyTitle="No stored documents"
        emptyDescription="Uploaded timetable PDFs and images will appear here."
      />

      <ConfirmModal
        open={Boolean(deletingDoc)}
        onClose={() => setDeletingDoc(null)}
        onConfirm={handleConfirmDelete}
        loading={deleteBusy}
        tone="danger"
        title="Delete stored document"
        description={
          deletingDoc
            ? `Permanently delete "${deletingDoc.filename}", all extracted pages/timetables, and storage objects?`
            : undefined
        }
        confirmLabel="Delete permanently"
      />
    </div>
  );
}
