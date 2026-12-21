"use client";

import React, { useState } from "react";
import {
  Ban,
  Copy,
  Edit3,
  FlaskConical,
  Plus,
  RefreshCw,
  Search,
  Trash2,
} from "lucide-react";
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
import { StatusDot, type StatusDotTone } from "./StatusDot";
import {
  createAdminKey,
  deleteAdminKey,
  formatAdminDate,
  listAdminUsers,
  revokeAdminKey,
  rotateAdminKey,
  testAdminKey,
  updateAdminKey,
  type AdminApiKey,
  type AdminApiUser,
  type AdminKeyTestResponse,
} from "./adminClient";

export interface KeysTabProps {
  keys: AdminApiKey[];
  total: number;
  page: number;
  pageSize: number;
  loading: boolean;
  search: string;
  statusFilter: string;
  scopeFilter: string;
  onSearchChange: (value: string) => void;
  onStatusFilterChange: (value: string) => void;
  onScopeFilterChange: (value: string) => void;
  onPageChange: (page: number) => void;
  onMutated: () => Promise<void> | void;
  onNotify: (variant: "success" | "error" | "info", title: string, description?: string) => void;
}

function getKeyStatusBadge(key: AdminApiKey): { label: string; tone: StatusDotTone } {
  if (key.status === "revoked") return { label: "Revoked", tone: "err" };
  if (key.status === "expired") return { label: "Expired", tone: "warn" };
  if (key.expires_at && new Date(key.expires_at) <= new Date()) {
    return { label: "Expired", tone: "warn" };
  }
  return { label: "Active", tone: "ok" };
}

/**
 * MCP API Keys management tab supporting create, test, edit policy, rotate with grace window, revoke, and delete.
 */
export function KeysTab({
  keys,
  total,
  page,
  pageSize,
  loading,
  search,
  statusFilter,
  scopeFilter,
  onSearchChange,
  onStatusFilterChange,
  onScopeFilterChange,
  onPageChange,
  onMutated,
  onNotify,
}: KeysTabProps) {
  const [activeUsers, setActiveUsers] = useState<AdminApiUser[]>([]);
  const [createOpen, setCreateOpen] = useState(false);
  const [createUserId, setCreateUserId] = useState("");
  const [createName, setCreateName] = useState("");
  const [createScope, setCreateScope] = useState<"approve" | "extract" | "read">("approve");
  const [createRate, setCreateRate] = useState("");
  const [createCidrs, setCreateCidrs] = useState("");
  const [createExpiry, setCreateExpiry] = useState("");
  const [createError, setCreateError] = useState("");
  const [createSaving, setCreateSaving] = useState(false);

  const [revealedSecret, setRevealedSecret] = useState("");
  const [revealedTitle, setRevealedTitle] = useState("Your new API key");

  const [editingKey, setEditingKey] = useState<AdminApiKey | null>(null);
  const [editName, setEditName] = useState("");
  const [editScope, setEditScope] = useState<"approve" | "extract" | "read">("approve");
  const [editRate, setEditRate] = useState("");
  const [editCidrs, setEditCidrs] = useState("");
  const [editError, setEditError] = useState("");
  const [editSaving, setEditSaving] = useState(false);

  const [rotatingKey, setRotatingKey] = useState<AdminApiKey | null>(null);
  const [rotateName, setRotateName] = useState("");
  const [rotateGrace, setRotateGrace] = useState("0");
  const [rotateError, setRotateError] = useState("");
  const [rotateSaving, setRotateSaving] = useState(false);

  const [testOpen, setTestOpen] = useState(false);
  const [testInput, setTestInput] = useState("");
  const [testResult, setTestResult] = useState<AdminKeyTestResponse | null>(null);
  const [testError, setTestError] = useState("");
  const [testBusy, setTestBusy] = useState(false);

  const [confirmAction, setConfirmAction] = useState<{
    kind: "revoke" | "delete";
    keyItem: AdminApiKey;
  } | null>(null);
  const [confirmBusy, setConfirmBusy] = useState(false);

  const handleOpenCreate = async () => {
    setCreateError("");
    try {
      const res = await listAdminUsers({ status: "active", limit: 500, offset: 0 });
      if (!res.users.length) {
        onNotify("info", "Create an active API user first");
        return;
      }
      setActiveUsers(res.users);
      setCreateUserId(res.users[0].id);
      setCreateName("");
      setCreateScope("approve");
      setCreateRate("");
      setCreateCidrs("");
      setCreateExpiry("90");
      setCreateOpen(true);
    } catch (err) {
      onNotify(
        "error",
        "Could not load active users",
        err instanceof Error ? err.message : undefined
      );
    }
  };

  const handleCreateSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    setCreateError("");
    setCreateSaving(true);
    try {
      const created = await createAdminKey({
        user_id: createUserId,
        name: createName.trim(),
        scope: createScope,
        rate_limit_per_min: createRate.trim() ? Number(createRate) : null,
        allowed_cidrs: createCidrs.trim(),
        expires_in_days: createExpiry ? Number(createExpiry) : null,
      });
      setCreateOpen(false);
      setRevealedTitle("Your new API key");
      setRevealedSecret(created.api_key);
      await onMutated();
      onNotify("success", "API key created");
    } catch (err) {
      setCreateError(err instanceof Error ? err.message : "Failed to create API key.");
    } finally {
      setCreateSaving(false);
    }
  };

  const openEditModal = (keyItem: AdminApiKey) => {
    setEditingKey(keyItem);
    setEditName(keyItem.name);
    setEditScope((keyItem.scope as "approve" | "extract" | "read") || "approve");
    setEditRate(
      keyItem.rate_limit_per_min != null ? String(keyItem.rate_limit_per_min) : ""
    );
    setEditCidrs(keyItem.allowed_cidrs || "");
    setEditError("");
  };

  const handleEditSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!editingKey) return;
    setEditError("");
    setEditSaving(true);
    const rawRate = editRate.trim();
    try {
      await updateAdminKey(editingKey.id, {
        name: editName.trim(),
        scope: editScope,
        rate_limit_per_min: rawRate ? Number(rawRate) : null,
        clear_rate_limit: !rawRate,
        allowed_cidrs: editCidrs.trim(),
      });
      setEditingKey(null);
      await onMutated();
      onNotify("success", "API key policy updated");
    } catch (err) {
      setEditError(err instanceof Error ? err.message : "Failed to update API key.");
    } finally {
      setEditSaving(false);
    }
  };

  const openRotateModal = (keyItem: AdminApiKey) => {
    setRotatingKey(keyItem);
    setRotateName("");
    setRotateGrace("0");
    setRotateError("");
  };

  const handleRotateSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!rotatingKey) return;
    setRotateError("");
    setRotateSaving(true);
    const graceMinutes = Number(rotateGrace);
    try {
      const rotated = await rotateAdminKey(rotatingKey.id, {
        name: rotateName.trim() || null,
        grace_minutes: graceMinutes,
      });
      setRotatingKey(null);
      setRevealedTitle("Rotated API key");
      setRevealedSecret(rotated.api_key);
      await onMutated();
      onNotify(
        "success",
        graceMinutes > 0
          ? `Key rotated (${graceMinutes}m grace active)`
          : "Key rotated cleanly"
      );
    } catch (err) {
      setRotateError(err instanceof Error ? err.message : "Failed to rotate API key.");
    } finally {
      setRotateSaving(false);
    }
  };

  const handleTestSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    setTestError("");
    setTestResult(null);
    setTestBusy(true);
    try {
      const res = await testAdminKey(testInput.trim());
      setTestResult(res);
    } catch (err) {
      setTestError(err instanceof Error ? err.message : "Failed to verify key.");
    } finally {
      setTestBusy(false);
    }
  };

  const handleCopySecret = async () => {
    if (!revealedSecret) return;
    try {
      await navigator.clipboard.writeText(revealedSecret);
      onNotify("success", "API key copied to clipboard");
    } catch {
      onNotify("error", "Could not copy automatically. Copy manually from the box.");
    }
  };

  const handleConfirmAction = async () => {
    if (!confirmAction) return;
    setConfirmBusy(true);
    try {
      if (confirmAction.kind === "revoke") {
        await revokeAdminKey(confirmAction.keyItem.id);
        await onMutated();
        onNotify("success", "API key revoked");
      } else {
        await deleteAdminKey(confirmAction.keyItem.id);
        await onMutated();
        onNotify("success", "API key deleted");
      }
      setConfirmAction(null);
    } catch (err) {
      onNotify("error", "Action failed", err instanceof Error ? err.message : undefined);
    } finally {
      setConfirmBusy(false);
    }
  };

  const columns: DataTableColumn<AdminApiKey>[] = [
    {
      key: "name",
      header: "Key",
      render: (row) => (
        <div>
          <div style={{ fontWeight: 600 }}>{row.name}</div>
          <div className="fq-mono" style={{ fontSize: 11.5, color: "var(--color-ink-muted)" }}>
            {row.key_prefix}••••••{row.created_by ? ` · by ${row.created_by}` : ""}
          </div>
        </div>
      ),
    },
    {
      key: "user_name",
      header: "Owner",
      render: (row) => (
        <div>
          <div style={{ fontWeight: 500 }}>{row.user_name}</div>
          <div style={{ fontSize: 11.5, color: "var(--color-ink-muted)" }}>{row.user_email}</div>
        </div>
      ),
    },
    {
      key: "scope",
      header: "Scope",
      render: (row) => (
        <span className="fq-mono" style={{ fontSize: 12, color: "var(--color-ink-muted)" }}>
          {row.scope || "approve"}
        </span>
      ),
    },
    {
      key: "limits",
      header: "Limits",
      render: (row) => (
        <div>
          <div style={{ fontSize: 12.5 }}>
            {row.rate_limit_per_min ? `${row.rate_limit_per_min}/min` : "Default"}
          </div>
          <div className="fq-mono" style={{ fontSize: 11.5, color: "var(--color-ink-muted)" }}>
            {row.allowed_cidrs || "Any IP"}
          </div>
        </div>
      ),
    },
    {
      key: "status",
      header: "Status",
      render: (row) => {
        const badge = getKeyStatusBadge(row);
        return <StatusDot tone={badge.tone} label={badge.label} />;
      },
    },
    {
      key: "usage_count",
      header: "Usage",
      align: "right",
      render: (row) => (
        <span className="fq-tabular">{Number(row.usage_count ?? 0).toLocaleString()}</span>
      ),
    },
    {
      key: "last_used_at",
      header: "Last used",
      render: (row) => (
        <span style={{ fontSize: 12, whiteSpace: "nowrap" }}>
          {formatAdminDate(row.last_used_at)}
        </span>
      ),
    },
    {
      key: "expires_at",
      header: "Expiry",
      render: (row) => (
        <span style={{ fontSize: 12, whiteSpace: "nowrap" }}>
          {formatAdminDate(row.expires_at)}
        </span>
      ),
    },
    {
      key: "actions",
      header: "",
      align: "right",
      render: (row) => (
        <div className="fq-admin-row-actions">
          {getKeyStatusBadge(row).label === "Active" ? (
            <>
              <Button
                variant="secondary"
                size="sm"
                onClick={() => openEditModal(row)}
                leftIcon={<Edit3 size={13} aria-hidden="true" />}
              >
                Edit
              </Button>
              <Button
                variant="soft"
                size="sm"
                onClick={() => openRotateModal(row)}
                leftIcon={<RefreshCw size={13} aria-hidden="true" />}
              >
                Rotate
              </Button>
              <Button
                variant="secondary"
                size="sm"
                onClick={() => setConfirmAction({ kind: "revoke", keyItem: row })}
                leftIcon={<Ban size={13} aria-hidden="true" />}
              >
                Revoke
              </Button>
            </>
          ) : null}
          <Button
            variant="danger"
            size="sm"
            onClick={() => setConfirmAction({ kind: "delete", keyItem: row })}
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
          <h1 className="fq-admin-view-title">MCP API Keys</h1>
          <p className="fq-admin-view-subtitle">
            Create, edit policies, rotate with optional grace windows, test, and revoke credentials.
          </p>
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <Button
            variant="secondary"
            size="md"
            onClick={() => {
              setTestInput("");
              setTestResult(null);
              setTestError("");
              setTestOpen(true);
            }}
            leftIcon={<FlaskConical size={15} aria-hidden="true" />}
          >
            Test key
          </Button>
          <Button
            variant="primary"
            size="md"
            onClick={handleOpenCreate}
            leftIcon={<Plus size={15} aria-hidden="true" />}
          >
            Generate key
          </Button>
        </div>
      </div>

      <div className="fq-admin-toolbar">
        <span style={{ fontSize: 12.5, color: "var(--color-ink-muted)" }}>
          {total} key(s) matching filters
        </span>
        <div className="fq-admin-filters">
          <div className="fq-admin-filter-control">
            <Select
              aria-label="Filter by key status"
              value={statusFilter}
              onChange={(e) => onStatusFilterChange(e.target.value)}
              options={[
                { value: "", label: "All statuses" },
                { value: "active", label: "Active" },
                { value: "expired", label: "Expired" },
                { value: "revoked", label: "Revoked" },
              ]}
            />
          </div>
          <div className="fq-admin-filter-control">
            <Select
              aria-label="Filter by key scope"
              value={scopeFilter}
              onChange={(e) => onScopeFilterChange(e.target.value)}
              options={[
                { value: "", label: "All scopes" },
                { value: "approve", label: "approve" },
                { value: "extract", label: "extract" },
                { value: "read", label: "read" },
              ]}
            />
          </div>
          <div className="fq-admin-filter-search">
            <Input
              aria-label="Search API keys"
              type="search"
              placeholder="Search key, user, or CIDR"
              value={search}
              onChange={(e) => onSearchChange(e.target.value)}
              leftAddon={<Search size={14} aria-hidden="true" />}
            />
          </div>
        </div>
      </div>

      <DataTable
        columns={columns}
        rows={keys}
        rowKey="id"
        loading={loading}
        page={page}
        pageSize={pageSize}
        totalCount={total}
        onPageChange={onPageChange}
        emptyTitle="No matching API keys"
        emptyDescription="Try clearing filters or generate a new MCP API key."
      />

      <Modal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title="Generate MCP key"
        description="Keys inherit the selected user's active or suspended state."
        size="md"
        footer={
          <>
            <Button variant="secondary" onClick={() => setCreateOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" form="create-api-key-form" loading={createSaving}>
              Generate key
            </Button>
          </>
        }
      >
        <form
          id="create-api-key-form"
          onSubmit={handleCreateSubmit}
          style={{ display: "grid", gap: 14 }}
        >
          <Select
            label="API user"
            required
            value={createUserId}
            onChange={(e) => setCreateUserId(e.target.value)}
            options={activeUsers.map((u) => ({
              value: u.id,
              label: `${u.name} · ${u.email}`,
            }))}
          />
          <Input
            label="Key label"
            required
            maxLength={100}
            value={createName}
            onChange={(e) => setCreateName(e.target.value)}
            placeholder="Production MCP client"
          />
          <Select
            label="Scope"
            value={createScope}
            onChange={(e) =>
              setCreateScope(e.target.value as "approve" | "extract" | "read")
            }
            options={[
              { value: "approve", label: "Full access (read, extract & approve)" },
              { value: "extract", label: "Extract & upload (read + extract)" },
              { value: "read", label: "Read only (queries & export)" },
            ]}
          />
          <div className="fq-admin-two-col" style={{ marginBottom: 0 }}>
            <Input
              label="Rate limit / min (optional)"
              type="number"
              min={1}
              max={10000}
              value={createRate}
              onChange={(e) => setCreateRate(e.target.value)}
              placeholder="Server default"
            />
            <Select
              label="Expiration"
              value={createExpiry}
              onChange={(e) => setCreateExpiry(e.target.value)}
              options={[
                { value: "30", label: "30 days" },
                { value: "90", label: "90 days (default)" },
                { value: "365", label: "1 year" },
                { value: "", label: "Server default (90 days)" },
              ]}
            />
          </div>
          <Input
            label="Allowed CIDRs / IPs (optional)"
            maxLength={1000}
            value={createCidrs}
            onChange={(e) => setCreateCidrs(e.target.value)}
            placeholder="e.g. 127.0.0.1/32, 10.0.0.0/8"
          />
          {createError ? (
            <div className="fq-admin-alert fq-admin-alert-err" role="alert">
              {createError}
            </div>
          ) : null}
        </form>
      </Modal>

      <Modal
        open={Boolean(editingKey)}
        onClose={() => setEditingKey(null)}
        title="Edit MCP API key"
        description="Changes invalidate auth caches immediately across workers."
        size="md"
        footer={
          <>
            <Button variant="secondary" onClick={() => setEditingKey(null)}>
              Cancel
            </Button>
            <Button type="submit" form="edit-api-key-form" loading={editSaving}>
              Save key policy
            </Button>
          </>
        }
      >
        <form
          id="edit-api-key-form"
          onSubmit={handleEditSubmit}
          style={{ display: "grid", gap: 14 }}
        >
          <Input
            label="Key label"
            required
            maxLength={100}
            value={editName}
            onChange={(e) => setEditName(e.target.value)}
          />
          <Select
            label="Scope"
            value={editScope}
            onChange={(e) =>
              setEditScope(e.target.value as "approve" | "extract" | "read")
            }
            options={[
              { value: "approve", label: "approve" },
              { value: "extract", label: "extract" },
              { value: "read", label: "read" },
            ]}
          />
          <Input
            label="Rate limit / min (blank = server default)"
            type="number"
            min={1}
            max={10000}
            value={editRate}
            onChange={(e) => setEditRate(e.target.value)}
            placeholder="Server default"
          />
          <Input
            label="Allowed CIDRs / IPs (blank = allow any IP)"
            maxLength={1000}
            value={editCidrs}
            onChange={(e) => setEditCidrs(e.target.value)}
            placeholder="e.g. 127.0.0.1/32, 10.0.0.0/8"
          />
          {editError ? (
            <div className="fq-admin-alert fq-admin-alert-err" role="alert">
              {editError}
            </div>
          ) : null}
        </form>
      </Modal>

      <Modal
        open={Boolean(rotatingKey)}
        onClose={() => setRotatingKey(null)}
        title="Rotate MCP API key"
        description="Issues a replacement secret keeping scope, rate limits, and CIDRs."
        size="sm"
        footer={
          <>
            <Button variant="secondary" onClick={() => setRotatingKey(null)}>
              Cancel
            </Button>
            <Button type="submit" form="rotate-api-key-form" loading={rotateSaving}>
              Rotate key
            </Button>
          </>
        }
      >
        <form
          id="rotate-api-key-form"
          onSubmit={handleRotateSubmit}
          style={{ display: "grid", gap: 14 }}
        >
          <Input
            label="New key label (optional)"
            maxLength={100}
            value={rotateName}
            onChange={(e) => setRotateName(e.target.value)}
            placeholder="Keep existing label"
          />
          <Select
            label="Old key grace window"
            value={rotateGrace}
            onChange={(e) => setRotateGrace(e.target.value)}
            options={[
              { value: "0", label: "Revoke immediately (0 minutes)" },
              { value: "15", label: "15 minutes grace" },
              { value: "60", label: "1 hour grace" },
              { value: "1440", label: "24 hours grace" },
            ]}
          />
          {rotateError ? (
            <div className="fq-admin-alert fq-admin-alert-err" role="alert">
              {rotateError}
            </div>
          ) : null}
        </form>
      </Modal>

      <Modal
        open={Boolean(revealedSecret)}
        onClose={() => setRevealedSecret("")}
        title={revealedTitle}
        description="Copy it now. The secret cannot be viewed again after you close this dialog."
        size="md"
        footer={
          <>
            <Button
              variant="secondary"
              onClick={handleCopySecret}
              leftIcon={<Copy size={14} aria-hidden="true" />}
            >
              Copy key
            </Button>
            <Button variant="dark" onClick={() => setRevealedSecret("")}>
              Done
            </Button>
          </>
        }
      >
        <div style={{ display: "grid", gap: 12 }}>
          <Textarea
            aria-label="New API key"
            readOnly
            mono
            rows={3}
            value={revealedSecret}
          />
          <div className="fq-admin-alert fq-admin-alert-warn">
            Add this key to your MCP client HTTP headers as{" "}
            <code className="fq-mono">Authorization: Bearer &lt;key&gt;</code>.
          </div>
        </div>
      </Modal>

      <Modal
        open={testOpen}
        onClose={() => {
          setTestOpen(false);
          setTestInput("");
          setTestResult(null);
          setTestError("");
        }}
        title="Test an MCP API key"
        description="Check whether MCP currently accepts this key without storing it."
        size="md"
        footer={
          <>
            <Button
              variant="secondary"
              onClick={() => {
                setTestOpen(false);
                setTestInput("");
                setTestResult(null);
                setTestError("");
              }}
            >
              Close
            </Button>
            <Button type="submit" form="test-api-key-form" variant="dark" loading={testBusy}>
              Check key
            </Button>
          </>
        }
      >
        <form
          id="test-api-key-form"
          onSubmit={handleTestSubmit}
          style={{ display: "grid", gap: 14 }}
        >
          <Textarea
            label="API key"
            mono
            rows={3}
            required
            autoComplete="off"
            spellCheck={false}
            value={testInput}
            onChange={(e) => setTestInput(e.target.value)}
            placeholder="Paste a key beginning with timetable_live_"
          />
          {testResult ? (
            <div
              className={`fq-admin-alert ${
                testResult.valid ? "fq-admin-alert-ok" : "fq-admin-alert-err"
              }`}
              role="status"
            >
              {testResult.valid
                ? `${testResult.message} Owner: ${testResult.user_name} (${testResult.user_email}). Key: ${testResult.key_name} · ${testResult.key_prefix}. Scope: ${testResult.scope}. Expires: ${formatAdminDate(testResult.expires_at)}.`
                : testResult.message}
            </div>
          ) : null}
          {testError ? (
            <div className="fq-admin-alert fq-admin-alert-err" role="alert">
              {testError}
            </div>
          ) : null}
        </form>
      </Modal>

      <ConfirmModal
        open={Boolean(confirmAction)}
        onClose={() => setConfirmAction(null)}
        onConfirm={handleConfirmAction}
        loading={confirmBusy}
        tone="danger"
        title={confirmAction?.kind === "revoke" ? "Revoke API key" : "Delete API key"}
        description={
          confirmAction?.kind === "revoke"
            ? `Revoke "${confirmAction.keyItem.name}" now? MCP clients using it will lose access immediately.`
            : `Permanently delete "${confirmAction?.keyItem.name}"? This cannot be undone.`
        }
        confirmLabel={confirmAction?.kind === "revoke" ? "Revoke key" : "Delete key"}
      />
    </div>
  );
}
