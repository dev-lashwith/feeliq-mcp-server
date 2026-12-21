"use client";

import React, { useState } from "react";
import { Check, Edit3, Plus, Search, UserCheck, UserX, X } from "lucide-react";
import {
  Button,
  ConfirmModal,
  DataTable,
  Input,
  Modal,
  Select,
  Textarea,
  type DataTableColumn,
} from "@feeliq/ui";
import { StatusDot } from "./StatusDot";
import {
  approveAdminApiUser,
  createAdminApiUser,
  formatAdminDate,
  rejectAdminApiUser,
  updateAdminApiUser,
  type AdminApiUser,
} from "./adminClient";

export interface UsersTabProps {
  users: AdminApiUser[];
  total: number;
  page: number;
  pageSize: number;
  loading: boolean;
  search: string;
  statusFilter: string;
  approvalFilter: string;
  onSearchChange: (value: string) => void;
  onStatusFilterChange: (value: string) => void;
  onApprovalFilterChange: (value: string) => void;
  onPageChange: (page: number) => void;
  onMutated: () => Promise<void> | void;
  onNotify: (variant: "success" | "error" | "info", title: string, description?: string) => void;
}

/**
 * API Users management tab with Studio signup approval/rejection, quotas, and suspension controls.
 */
export function UsersTab({
  users,
  total,
  page,
  pageSize,
  loading,
  search,
  statusFilter,
  approvalFilter,
  onSearchChange,
  onStatusFilterChange,
  onApprovalFilterChange,
  onPageChange,
  onMutated,
  onNotify,
}: UsersTabProps) {
  const [createOpen, setCreateOpen] = useState(false);
  const [createName, setCreateName] = useState("");
  const [createEmail, setCreateEmail] = useState("");
  const [createNotes, setCreateNotes] = useState("");
  const [createMaxKeys, setCreateMaxKeys] = useState("");
  const [createMaxRate, setCreateMaxRate] = useState("");
  const [createError, setCreateError] = useState("");
  const [createSaving, setCreateSaving] = useState(false);

  const [editingUser, setEditingUser] = useState<AdminApiUser | null>(null);
  const [editName, setEditName] = useState("");
  const [editNotes, setEditNotes] = useState("");
  const [editRole, setEditRole] = useState("developer");
  const [editApproval, setEditApproval] = useState("approved");
  const [editMaxKeys, setEditMaxKeys] = useState("");
  const [editMaxRate, setEditMaxRate] = useState("");
  const [editError, setEditError] = useState("");
  const [editSaving, setEditSaving] = useState(false);

  const [confirmAction, setConfirmAction] = useState<{
    kind: "toggle" | "reject";
    user: AdminApiUser;
  } | null>(null);
  const [actionBusy, setActionBusy] = useState(false);

  const openEditModal = (user: AdminApiUser) => {
    setEditingUser(user);
    setEditName(user.name);
    setEditNotes(user.notes || "");
    setEditRole(user.role || "developer");
    setEditApproval(user.approval_status || "approved");
    setEditMaxKeys(user.max_keys != null ? String(user.max_keys) : "");
    setEditMaxRate(
      user.max_rate_limit_per_min != null ? String(user.max_rate_limit_per_min) : ""
    );
    setEditError("");
  };

  const handleCreateSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    setCreateError("");
    setCreateSaving(true);
    try {
      await createAdminApiUser({
        name: createName.trim(),
        email: createEmail.trim(),
        notes: createNotes.trim(),
        max_keys: createMaxKeys.trim() ? Number(createMaxKeys) : null,
        max_rate_limit_per_min: createMaxRate.trim() ? Number(createMaxRate) : null,
      });
      setCreateOpen(false);
      setCreateName("");
      setCreateEmail("");
      setCreateNotes("");
      setCreateMaxKeys("");
      setCreateMaxRate("");
      await onMutated();
      onNotify("success", "API user created");
    } catch (err) {
      setCreateError(err instanceof Error ? err.message : "Failed to create API user.");
    } finally {
      setCreateSaving(false);
    }
  };

  const handleEditSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!editingUser) return;
    setEditError("");
    setEditSaving(true);
    const mk = editMaxKeys.trim();
    const mr = editMaxRate.trim();
    try {
      await updateAdminApiUser(editingUser.id, {
        name: editName.trim(),
        notes: editNotes.trim(),
        role: editRole,
        approval_status: editApproval,
        max_keys: mk ? Number(mk) : null,
        max_rate_limit_per_min: mr ? Number(mr) : null,
        clear_quotas: !mk && !mr,
      });
      setEditingUser(null);
      await onMutated();
      onNotify("success", "API user updated");
    } catch (err) {
      setEditError(err instanceof Error ? err.message : "Failed to update API user.");
    } finally {
      setEditSaving(false);
    }
  };

  const handleApprove = async (user: AdminApiUser) => {
    try {
      await approveAdminApiUser(user.id);
      await onMutated();
      onNotify("success", "Developer approved", `${user.name} can now access Studio.`);
    } catch (err) {
      onNotify("error", "Approval failed", err instanceof Error ? err.message : undefined);
    }
  };

  const handleConfirmAction = async () => {
    if (!confirmAction) return;
    setActionBusy(true);
    try {
      if (confirmAction.kind === "reject") {
        await rejectAdminApiUser(confirmAction.user.id);
        await onMutated();
        onNotify("success", "Developer signup rejected");
      } else {
        const nextActive = !confirmAction.user.is_active;
        await updateAdminApiUser(confirmAction.user.id, { is_active: nextActive });
        await onMutated();
        onNotify(
          "success",
          nextActive ? "API user activated" : "API user suspended"
        );
      }
      setConfirmAction(null);
    } catch (err) {
      onNotify("error", "Action failed", err instanceof Error ? err.message : undefined);
    } finally {
      setActionBusy(false);
    }
  };

  const columns: DataTableColumn<AdminApiUser>[] = [
    {
      key: "name",
      header: "User",
      render: (row) => (
        <div>
          <div style={{ fontWeight: 600 }}>{row.name}</div>
          <div style={{ fontSize: 12, color: "var(--color-ink-muted)" }}>
            {row.email}
            {row.notes ? ` · ${row.notes}` : ""}
          </div>
        </div>
      ),
    },
    {
      key: "status",
      header: "Status & Approval",
      render: (row) => {
        const approval = row.approval_status || "approved";
        const approvalTone =
          approval === "pending" ? "warn" : approval === "rejected" ? "err" : "ok";
        return (
          <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
            <StatusDot
              tone={row.is_active ? "ok" : "err"}
              label={row.is_active ? "Active" : "Suspended"}
            />
            {approval !== "approved" ? (
              <StatusDot tone={approvalTone} label={approval} />
            ) : null}
          </div>
        );
      },
    },
    {
      key: "quotas",
      header: "Quotas",
      render: (row) => (
        <span className="fq-mono" style={{ fontSize: 12 }}>
          {row.max_keys ?? "Default"} keys · {row.max_rate_limit_per_min ?? "Default"}/min
        </span>
      ),
    },
    {
      key: "active_key_count",
      header: "Active keys",
      align: "right",
      render: (row) => <span className="fq-tabular">{row.active_key_count ?? 0}</span>,
    },
    {
      key: "total_calls",
      header: "Total calls",
      align: "right",
      render: (row) => (
        <span className="fq-tabular">{Number(row.total_calls ?? 0).toLocaleString()}</span>
      ),
    },
    {
      key: "created_at",
      header: "Created / Audit",
      render: (row) => (
        <div style={{ fontSize: 12, whiteSpace: "nowrap" }}>
          <div>{formatAdminDate(row.created_at)}</div>
          <div style={{ fontSize: 11, color: "var(--color-ink-muted)" }}>
            by {row.created_by || "system"}
            {row.updated_by && row.updated_by !== row.created_by
              ? ` · upd ${row.updated_by}`
              : ""}
          </div>
        </div>
      ),
    },
    {
      key: "actions",
      header: "",
      align: "right",
      render: (row) => (
        <div className="fq-admin-row-actions">
          {row.approval_status === "pending" ? (
            <>
              <Button
                variant="primary"
                size="sm"
                onClick={() => handleApprove(row)}
                leftIcon={<Check size={13} aria-hidden="true" />}
              >
                Approve
              </Button>
              <Button
                variant="danger"
                size="sm"
                onClick={() => setConfirmAction({ kind: "reject", user: row })}
                leftIcon={<X size={13} aria-hidden="true" />}
              >
                Reject
              </Button>
            </>
          ) : null}
          <Button
            variant="secondary"
            size="sm"
            onClick={() => openEditModal(row)}
            leftIcon={<Edit3 size={13} aria-hidden="true" />}
          >
            Edit
          </Button>
          <Button
            variant={row.is_active ? "danger" : "soft"}
            size="sm"
            onClick={() => setConfirmAction({ kind: "toggle", user: row })}
            leftIcon={
              row.is_active ? (
                <UserX size={13} aria-hidden="true" />
              ) : (
                <UserCheck size={13} aria-hidden="true" />
              )
            }
          >
            {row.is_active ? "Suspend" : "Activate"}
          </Button>
        </div>
      ),
    },
  ];

  return (
    <div>
      <div className="fq-admin-view-head">
        <div>
          <h1 className="fq-admin-view-title">API Users</h1>
          <p className="fq-admin-view-subtitle">
            Create, approve, configure quotas, and suspend client identities that own MCP API keys.
          </p>
        </div>
        <Button
          variant="primary"
          size="md"
          onClick={() => {
            setCreateError("");
            setCreateOpen(true);
          }}
          leftIcon={<Plus size={15} aria-hidden="true" />}
        >
          Add API user
        </Button>
      </div>

      <div className="fq-admin-toolbar">
        <span style={{ fontSize: 12.5, color: "var(--color-ink-muted)" }}>
          {total} account(s) matching filters
        </span>
        <div className="fq-admin-filters">
          <div className="fq-admin-filter-control">
            <Select
              aria-label="Filter by approval status"
              value={approvalFilter}
              onChange={(e) => onApprovalFilterChange(e.target.value)}
              options={[
                { value: "", label: "All approvals" },
                { value: "pending", label: "Pending approval" },
                { value: "approved", label: "Approved" },
                { value: "rejected", label: "Rejected" },
              ]}
            />
          </div>
          <div className="fq-admin-filter-control">
            <Select
              aria-label="Filter by status"
              value={statusFilter}
              onChange={(e) => onStatusFilterChange(e.target.value)}
              options={[
                { value: "", label: "All statuses" },
                { value: "active", label: "Active" },
                { value: "suspended", label: "Suspended" },
              ]}
            />
          </div>
          <div className="fq-admin-filter-search">
            <Input
              aria-label="Search API users"
              type="search"
              placeholder="Search name, email, or notes"
              value={search}
              onChange={(e) => onSearchChange(e.target.value)}
              leftAddon={<Search size={14} aria-hidden="true" />}
            />
          </div>
        </div>
      </div>

      <DataTable
        columns={columns}
        rows={users}
        rowKey="id"
        loading={loading}
        page={page}
        pageSize={pageSize}
        totalCount={total}
        onPageChange={onPageChange}
        emptyTitle="No matching API users"
        emptyDescription="Try clearing filters or add a new API user."
      />

      <Modal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title="Add API user"
        description="Create a client identity before issuing scoped MCP API keys."
        size="md"
        footer={
          <>
            <Button variant="secondary" onClick={() => setCreateOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" form="create-api-user-form" loading={createSaving}>
              Create user
            </Button>
          </>
        }
      >
        <form
          id="create-api-user-form"
          onSubmit={handleCreateSubmit}
          style={{ display: "grid", gap: 14 }}
        >
          <Input
            label="Name"
            required
            maxLength={100}
            value={createName}
            onChange={(e) => setCreateName(e.target.value)}
            placeholder="Research assistant"
          />
          <Input
            label="Email"
            type="email"
            required
            maxLength={254}
            value={createEmail}
            onChange={(e) => setCreateEmail(e.target.value)}
            placeholder="person@example.com"
          />
          <Textarea
            label="Notes (optional)"
            rows={3}
            maxLength={500}
            value={createNotes}
            onChange={(e) => setCreateNotes(e.target.value)}
            placeholder="Team, purpose, or owner details"
          />
          <div className="fq-admin-two-col" style={{ marginBottom: 0 }}>
            <Input
              label="Max active keys (optional)"
              type="number"
              min={1}
              max={100}
              value={createMaxKeys}
              onChange={(e) => setCreateMaxKeys(e.target.value)}
              placeholder="Platform default"
            />
            <Input
              label="Max rate limit req/min (optional)"
              type="number"
              min={1}
              max={10000}
              value={createMaxRate}
              onChange={(e) => setCreateMaxRate(e.target.value)}
              placeholder="Platform default"
            />
          </div>
          {createError ? (
            <div className="fq-admin-alert fq-admin-alert-err" role="alert">
              {createError}
            </div>
          ) : null}
        </form>
      </Modal>

      <Modal
        open={Boolean(editingUser)}
        onClose={() => setEditingUser(null)}
        title="Edit API user"
        description="Update profile details, approval state, role, and per-user Studio quotas."
        size="md"
        footer={
          <>
            <Button variant="secondary" onClick={() => setEditingUser(null)}>
              Cancel
            </Button>
            <Button type="submit" form="edit-api-user-form" loading={editSaving}>
              Save changes
            </Button>
          </>
        }
      >
        <form
          id="edit-api-user-form"
          onSubmit={handleEditSubmit}
          style={{ display: "grid", gap: 14 }}
        >
          <Input
            label="Name"
            required
            maxLength={100}
            value={editName}
            onChange={(e) => setEditName(e.target.value)}
          />
          <Textarea
            label="Notes"
            rows={2}
            maxLength={500}
            value={editNotes}
            onChange={(e) => setEditNotes(e.target.value)}
          />
          <div className="fq-admin-two-col" style={{ marginBottom: 0 }}>
            <Select
              label="Role"
              value={editRole}
              onChange={(e) => setEditRole(e.target.value)}
              options={[
                { value: "developer", label: "developer" },
                { value: "staff", label: "staff" },
                { value: "admin", label: "admin" },
              ]}
            />
            <Select
              label="Approval status"
              value={editApproval}
              onChange={(e) => setEditApproval(e.target.value)}
              options={[
                { value: "approved", label: "approved" },
                { value: "pending", label: "pending" },
                { value: "rejected", label: "rejected" },
              ]}
            />
          </div>
          <div className="fq-admin-two-col" style={{ marginBottom: 0 }}>
            <Input
              label="Max active API keys"
              type="number"
              min={1}
              max={100}
              value={editMaxKeys}
              onChange={(e) => setEditMaxKeys(e.target.value)}
              placeholder="Platform default"
              hint="Leave both quota fields blank to reset to platform defaults."
            />
            <Input
              label="Max per-key rate limit (req/min)"
              type="number"
              min={1}
              max={10000}
              value={editMaxRate}
              onChange={(e) => setEditMaxRate(e.target.value)}
              placeholder="Platform default"
            />
          </div>
          {editError ? (
            <div className="fq-admin-alert fq-admin-alert-err" role="alert">
              {editError}
            </div>
          ) : null}
        </form>
      </Modal>

      <ConfirmModal
        open={Boolean(confirmAction)}
        onClose={() => setConfirmAction(null)}
        onConfirm={handleConfirmAction}
        loading={actionBusy}
        tone={
          confirmAction?.kind === "reject" || confirmAction?.user.is_active
            ? "danger"
            : "primary"
        }
        title={
          confirmAction?.kind === "reject"
            ? "Reject developer signup"
            : confirmAction?.user.is_active
              ? "Suspend API user"
              : "Activate API user"
        }
        description={
          confirmAction?.kind === "reject"
            ? `Reject ${confirmAction.user.name} (${confirmAction.user.email}) and revoke their active keys and Studio sessions?`
            : confirmAction?.user.is_active
              ? `Suspend ${confirmAction.user.name}? Their active MCP keys and Studio sessions will stop working immediately.`
              : `Re-activate ${confirmAction?.user.name} so they can access Studio and use API keys?`
        }
        confirmLabel={
          confirmAction?.kind === "reject"
            ? "Reject user"
            : confirmAction?.user.is_active
              ? "Suspend"
              : "Activate"
        }
      />
    </div>
  );
}
