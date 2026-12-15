"use client";

import React, { useState } from "react";
import { Check, Copy, Edit3, Plus, RotateCw, ShieldOff, Trash2 } from "lucide-react";
import {
  Badge,
  Button,
  Card,
  CodeTerminal,
  ConfirmModal,
  DataTable,
  Input,
  Modal,
  Select,
  useToast,
  type DataTableColumn,
} from "@feeliq/ui";
import {
  createStudioKey,
  deleteStudioKey,
  revokeStudioKey,
  rotateStudioKey,
  updateStudioKey,
  type StudioApiKey,
  type StudioKeysQuota,
} from "./studioClient";

export interface ApiKeysTabProps {
  keys: StudioApiKey[];
  quota: StudioKeysQuota;
  loading: boolean;
  createModalOpen: boolean;
  onOpenCreateModal: () => void;
  onCloseCreateModal: () => void;
  onKeysChanged: () => Promise<void>;
}

const SCOPE_OPTIONS = [
  { value: "read", label: "read — Query timetables, free faculty, rooms & clashes" },
  { value: "extract", label: "extract — Upload PDFs, crop & AI extraction" },
  { value: "approve", label: "approve — Full timetable verification & deletion" },
];

/**
 * Full API key lifecycle tab: list, create, edit, rotate with grace window, revoke, and permanent delete.
 */
export function ApiKeysTab({
  keys,
  quota,
  loading,
  createModalOpen,
  onOpenCreateModal,
  onCloseCreateModal,
  onKeysChanged,
}: ApiKeysTabProps) {
  const toast = useToast();

  // Create key modal state
  const [newName, setNewName] = useState("");
  const [newScope, setNewScope] = useState("read");
  const [newRate, setNewRate] = useState("");
  const [newCidrs, setNewCidrs] = useState("");
  const [newExpiryDays, setNewExpiryDays] = useState("");
  const [createErr, setCreateErr] = useState("");
  const [creating, setCreating] = useState(false);

  // Edit key modal state
  const [editTarget, setEditTarget] = useState<StudioApiKey | null>(null);
  const [editName, setEditName] = useState("");
  const [editScope, setEditScope] = useState("read");
  const [editRate, setEditRate] = useState("");
  const [editCidrs, setEditCidrs] = useState("");
  const [editStatus, setEditStatus] = useState<"active" | "revoked">("active");
  const [editErr, setEditErr] = useState("");
  const [editing, setEditing] = useState(false);

  // Rotate key modal state
  const [rotateTarget, setRotateTarget] = useState<StudioApiKey | null>(null);
  const [graceHours, setGraceHours] = useState("0");
  const [rotateErr, setRotateErr] = useState("");
  const [rotating, setRotating] = useState(false);

  // Revoke / Delete confirm modals
  const [revokeTarget, setRevokeTarget] = useState<StudioApiKey | null>(null);
  const [revoking, setRevoking] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<StudioApiKey | null>(null);
  const [deleting, setDeleting] = useState(false);

  // One-time secret reveal modal
  const [revealedSecret, setRevealedSecret] = useState<string | null>(null);
  const [secretCopied, setSecretCopied] = useState(false);

  const resetCreateForm = () => {
    setNewName("");
    setNewScope("read");
    setNewRate("");
    setNewCidrs("");
    setNewExpiryDays("");
    setCreateErr("");
  };

  const handleCloseCreate = () => {
    setCreateErr("");
    onCloseCreateModal();
  };

  const handleCreateSubmit = async (ev: React.FormEvent) => {
    ev.preventDefault();
    setCreateErr("");
    setCreating(true);
    try {
      const created = await createStudioKey({
        name: newName,
        scope: newScope,
        rate_limit_per_min: newRate.trim() ? Number(newRate) : null,
        allowed_cidrs: newCidrs,
        expires_in_days: newExpiryDays.trim() ? Number(newExpiryDays) : null,
      });
      resetCreateForm();
      onCloseCreateModal();
      await onKeysChanged();
      setSecretCopied(false);
      setRevealedSecret(created.api_key);
      toast.success("API key created");
    } catch (err) {
      setCreateErr(err instanceof Error ? err.message : "Failed to create API key.");
    } finally {
      setCreating(false);
    }
  };

  const openEditModal = (key: StudioApiKey) => {
    setEditTarget(key);
    setEditName(key.name);
    setEditScope(key.scope || "read");
    setEditRate(key.rate_limit_per_min != null ? String(key.rate_limit_per_min) : "");
    setEditCidrs(key.allowed_cidrs || "");
    setEditStatus(key.status === "active" ? "active" : "revoked");
    setEditErr("");
  };

  const handleEditSubmit = async (ev: React.FormEvent) => {
    ev.preventDefault();
    if (!editTarget) return;
    setEditErr("");
    setEditing(true);
    try {
      const payload: {
        name: string;
        scope: string;
        rate_limit_per_min?: number;
        allowed_cidrs: string;
      } = {
        name: editName,
        scope: editScope,
        allowed_cidrs: editCidrs,
      };
      if (editRate.trim()) {
        payload.rate_limit_per_min = Number(editRate);
      }
      await updateStudioKey(editTarget.id, payload);
      if (editTarget.status === "active" && editStatus === "revoked") {
        await revokeStudioKey(editTarget.id);
      }
      setEditTarget(null);
      await onKeysChanged();
      toast.success("API key updated");
    } catch (err) {
      setEditErr(err instanceof Error ? err.message : "Failed to update API key.");
    } finally {
      setEditing(false);
    }
  };

  const openRotateModal = (key: StudioApiKey) => {
    setRotateTarget(key);
    setGraceHours("0");
    setRotateErr("");
  };

  const handleRotateSubmit = async (ev: React.FormEvent) => {
    ev.preventDefault();
    if (!rotateTarget) return;
    setRotateErr("");
    const parsedGrace = Number(graceHours || "0");
    if (!Number.isFinite(parsedGrace) || parsedGrace < 0 || parsedGrace > 168) {
      setRotateErr("Grace window must be between 0 and 168 hours.");
      return;
    }
    setRotating(true);
    try {
      const rotated = await rotateStudioKey(rotateTarget.id, Math.round(parsedGrace));
      setRotateTarget(null);
      await onKeysChanged();
      setSecretCopied(false);
      setRevealedSecret(rotated.api_key);
      toast.success(
        parsedGrace > 0
          ? `Key rotated (${Math.round(parsedGrace)}h grace window)`
          : "Key rotated immediately"
      );
    } catch (err) {
      setRotateErr(err instanceof Error ? err.message : "Failed to rotate API key.");
    } finally {
      setRotating(false);
    }
  };

  const handleConfirmRevoke = async () => {
    if (!revokeTarget) return;
    setRevoking(true);
    try {
      await revokeStudioKey(revokeTarget.id);
      setRevokeTarget(null);
      await onKeysChanged();
      toast.success("API key revoked");
    } catch (err) {
      toast.error(
        "Revoke failed",
        err instanceof Error ? err.message : "Could not revoke API key."
      );
    } finally {
      setRevoking(false);
    }
  };

  const handleConfirmDelete = async () => {
    if (!deleteTarget) return;
    setDeleting(true);
    try {
      await deleteStudioKey(deleteTarget.id);
      setDeleteTarget(null);
      await onKeysChanged();
      toast.success("API key permanently deleted");
    } catch (err) {
      toast.error(
        "Delete failed",
        err instanceof Error ? err.message : "Could not delete API key."
      );
    } finally {
      setDeleting(false);
    }
  };

  const handleCopyRevealed = async () => {
    if (!revealedSecret) return;
    try {
      await navigator.clipboard.writeText(revealedSecret);
      setSecretCopied(true);
      toast.success("Secret copied to clipboard");
    } catch {
      toast.error("Copy failed", "Select and copy the key manually from the box above.");
    }
  };

  const columns: DataTableColumn<StudioApiKey>[] = [
    {
      key: "name",
      header: "Label",
      sortable: true,
      render: (k) => (
        <div>
          <div style={{ fontWeight: 600 }}>{k.name}</div>
          {k.expires_at ? (
            <div style={{ fontSize: 11.5, color: "var(--color-ink-soft)" }}>
              Expires {String(k.expires_at).replace("T", " ").slice(0, 16)} UTC
            </div>
          ) : null}
        </div>
      ),
    },
    {
      key: "key_prefix",
      header: "Prefix",
      render: (k) => <code className="fq-mono">{k.key_prefix}…</code>,
    },
    {
      key: "scope",
      header: "Scope",
      sortable: true,
      render: (k) => <Badge tone="brand">{k.scope}</Badge>,
    },
    {
      key: "rate_limit_per_min",
      header: "Rate Limit",
      render: (k) => (
        <span className="fq-mono">
          {k.rate_limit_per_min ? `${k.rate_limit_per_min}/min` : "Default"}
        </span>
      ),
    },
    {
      key: "allowed_cidrs",
      header: "CIDRs",
      render: (k) => (
        <span className="fq-mono" style={{ fontSize: 12, color: "var(--color-ink-muted)" }}>
          {k.allowed_cidrs || "Any IP"}
        </span>
      ),
    },
    {
      key: "usage_count",
      header: "Usage",
      sortable: true,
      render: (k) => <span className="fq-tabular">{k.usage_count ?? 0}</span>,
    },
    {
      key: "status",
      header: "Status",
      sortable: true,
      render: (k) => {
        const isExpired =
          k.status === "expired" ||
          (k.status === "active" && Boolean(k.expires_at) && new Date(String(k.expires_at)) <= new Date());
        if (k.status === "revoked") {
          return <Badge tone="err">revoked</Badge>;
        }
        if (isExpired) {
          return <Badge tone="warn">expired</Badge>;
        }
        return <Badge tone={k.status === "active" ? "ok" : "neutral"}>{k.status}</Badge>;
      },
    },
    {
      key: "actions",
      header: "Actions",
      render: (k) => {
        const isExpired =
          k.status === "expired" ||
          (k.status === "active" && Boolean(k.expires_at) && new Date(String(k.expires_at)) <= new Date());
        const isActive = k.status === "active" && !isExpired;
        return (
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
            {isActive ? (
              <>
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => openEditModal(k)}
                  leftIcon={<Edit3 size={12} aria-hidden="true" />}
                >
                  Edit
                </Button>
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => openRotateModal(k)}
                  leftIcon={<RotateCw size={12} aria-hidden="true" />}
                >
                  Rotate
                </Button>
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => setRevokeTarget(k)}
                  leftIcon={<ShieldOff size={12} aria-hidden="true" />}
                >
                  Revoke
                </Button>
              </>
            ) : null}
            <Button
              variant="danger"
              size="sm"
              onClick={() => setDeleteTarget(k)}
              leftIcon={<Trash2 size={12} aria-hidden="true" />}
            >
              Delete
            </Button>
          </div>
        );
      },
    },
  ];

  return (
    <div style={{ display: "grid", gap: 16 }}>
      <Card
        title="Your Scoped MCP API Keys"
        subtitle={`Active keys: ${quota.active} of ${quota.max_keys} allowed (${quota.remaining} remaining)`}
        actions={
          <Button
            size="sm"
            onClick={onOpenCreateModal}
            leftIcon={<Plus size={14} aria-hidden="true" />}
          >
            Create Key
          </Button>
        }
        padding="none"
      >
        <div style={{ padding: 16 }}>
          <DataTable
            columns={columns}
            rows={keys}
            rowKey="id"
            loading={loading}
            emptyTitle="No API keys created yet"
            emptyDescription='Click "+ Create Key" to mint your first scoped timetable_live_ secret.'
            emptyAction={
              <Button size="sm" onClick={onOpenCreateModal}>
                + Create Key
              </Button>
            }
          />
        </div>
      </Card>

      {/* CREATE KEY MODAL */}
      <Modal
        open={createModalOpen}
        onClose={handleCloseCreate}
        title="Create New MCP API Key"
        description="Generate a scoped timetable_live_ key with optional rate limits, CIDR allowlist, and expiry."
        size="md"
      >
        {createErr ? (
          <div role="alert" className="fq-studio-alert fq-studio-alert-err" style={{ marginBottom: 14 }}>
            {createErr}
          </div>
        ) : null}
        <form id="create-key-form" onSubmit={handleCreateSubmit} style={{ display: "grid", gap: 14 }}>
          <Input
            label="Key Label"
            type="text"
            required
            minLength={2}
            placeholder="e.g. Claude Local Workstation"
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
          />
          <Select
            label="Permission Scope"
            options={SCOPE_OPTIONS}
            value={newScope}
            onChange={(e) => setNewScope(e.target.value)}
          />
          <Input
            label="Rate Limit (req/min, optional)"
            type="number"
            min={1}
            max={10000}
            placeholder="Uses your platform/user default"
            value={newRate}
            onChange={(e) => setNewRate(e.target.value)}
          />
          <Input
            label="Allowed IPv4 / CIDR List (optional, comma-separated)"
            type="text"
            className="fq-mono"
            placeholder="127.0.0.1, 10.0.0.0/16"
            value={newCidrs}
            onChange={(e) => setNewCidrs(e.target.value)}
          />
          <Input
            label="Expires In Days (optional)"
            type="number"
            min={1}
            max={3650}
            placeholder="Default 90 days (1-3650)"
            value={newExpiryDays}
            onChange={(e) => setNewExpiryDays(e.target.value)}
          />
          <div style={{ display: "flex", justifyContent: "flex-end", gap: 10, marginTop: 6 }}>
            <Button variant="secondary" onClick={handleCloseCreate} disabled={creating}>
              Cancel
            </Button>
            <Button type="submit" loading={creating}>
              Generate Key
            </Button>
          </div>
        </form>
      </Modal>

      {/* EDIT KEY MODAL */}
      <Modal
        open={Boolean(editTarget)}
        onClose={() => setEditTarget(null)}
        title="Edit API Key Settings"
        description={editTarget ? `Prefix: ${editTarget.key_prefix}…` : undefined}
        size="md"
      >
        {editErr ? (
          <div role="alert" className="fq-studio-alert fq-studio-alert-err" style={{ marginBottom: 14 }}>
            {editErr}
          </div>
        ) : null}
        <form onSubmit={handleEditSubmit} style={{ display: "grid", gap: 14 }}>
          <Input
            label="Key Label"
            type="text"
            required
            minLength={2}
            value={editName}
            onChange={(e) => setEditName(e.target.value)}
          />
          <Select
            label="Permission Scope"
            options={SCOPE_OPTIONS}
            value={editScope}
            onChange={(e) => setEditScope(e.target.value)}
          />
          <Input
            label="Rate Limit (req/min)"
            type="number"
            min={1}
            max={10000}
            placeholder="Keep existing / default"
            value={editRate}
            onChange={(e) => setEditRate(e.target.value)}
          />
          <Input
            label="Allowed IPv4 / CIDR List (comma-separated)"
            type="text"
            className="fq-mono"
            placeholder="Leave blank to allow any IP"
            value={editCidrs}
            onChange={(e) => setEditCidrs(e.target.value)}
          />
          <Select
            label="Key Status"
            disabled={editTarget?.status !== "active"}
            hint={
              editTarget?.status !== "active"
                ? "Revoked keys cannot be reactivated; create or rotate a key instead."
                : "Set to revoked to immediately disable this key on save."
            }
            options={[
              { value: "active", label: "active" },
              { value: "revoked", label: "revoked" },
            ]}
            value={editStatus}
            onChange={(e) => setEditStatus(e.target.value === "revoked" ? "revoked" : "active")}
          />
          <div style={{ display: "flex", justifyContent: "flex-end", gap: 10, marginTop: 6 }}>
            <Button variant="secondary" onClick={() => setEditTarget(null)} disabled={editing}>
              Cancel
            </Button>
            <Button type="submit" loading={editing}>
              Save Changes
            </Button>
          </div>
        </form>
      </Modal>

      {/* ROTATE KEY MODAL */}
      <Modal
        open={Boolean(rotateTarget)}
        onClose={() => setRotateTarget(null)}
        title="Rotate API Key"
        description={
          rotateTarget
            ? `Mint a replacement secret for "${rotateTarget.name}" (${rotateTarget.key_prefix}…).`
            : undefined
        }
        size="sm"
      >
        {rotateErr ? (
          <div role="alert" className="fq-studio-alert fq-studio-alert-err" style={{ marginBottom: 14 }}>
            {rotateErr}
          </div>
        ) : null}
        <form onSubmit={handleRotateSubmit} style={{ display: "grid", gap: 14 }}>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
            {[
              { hours: "0", label: "Immediate (0h)" },
              { hours: "1", label: "1 hour" },
              { hours: "24", label: "24 hours" },
              { hours: "72", label: "72 hours" },
            ].map((preset) => (
              <Button
                key={preset.hours}
                size="sm"
                variant={graceHours === preset.hours ? "primary" : "secondary"}
                onClick={() => setGraceHours(preset.hours)}
              >
                {preset.label}
              </Button>
            ))}
          </div>
          <Input
            label="Previous Key Grace Window (hours, 0–168)"
            type="number"
            min={0}
            max={168}
            hint="0 revokes the old secret immediately. 1–168 keeps the old key active until the grace window expires."
            value={graceHours}
            onChange={(e) => setGraceHours(e.target.value)}
          />
          <div style={{ display: "flex", justifyContent: "flex-end", gap: 10, marginTop: 4 }}>
            <Button variant="secondary" onClick={() => setRotateTarget(null)} disabled={rotating}>
              Cancel
            </Button>
            <Button type="submit" loading={rotating}>
              Rotate Key
            </Button>
          </div>
        </form>
      </Modal>

      {/* REVOKE CONFIRM MODAL */}
      <ConfirmModal
        open={Boolean(revokeTarget)}
        onClose={() => setRevokeTarget(null)}
        onConfirm={handleConfirmRevoke}
        title="Revoke API Key?"
        description={
          revokeTarget
            ? `Clients authenticating with "${revokeTarget.name}" (${revokeTarget.key_prefix}…) will lose access immediately.`
            : undefined
        }
        confirmLabel="Revoke Key"
        tone="danger"
        loading={revoking}
      />

      {/* DELETE PERMANENTLY CONFIRM MODAL */}
      <ConfirmModal
        open={Boolean(deleteTarget)}
        onClose={() => setDeleteTarget(null)}
        onConfirm={handleConfirmDelete}
        title="Delete API Key Permanently?"
        description={
          deleteTarget
            ? `Permanently delete "${deleteTarget.name}" (${deleteTarget.key_prefix}…)? This action cannot be undone.`
            : undefined
        }
        confirmLabel="Delete Permanently"
        tone="danger"
        loading={deleting}
      />

      {/* ONE-TIME SECRET REVEAL MODAL */}
      <Modal
        open={Boolean(revealedSecret)}
        onClose={() => setRevealedSecret(null)}
        closeOnBackdrop={false}
        title="Copy Your API Key Now"
        description="For security, this secret is stored as a one-way cryptographic digest and will not be shown again."
        size="md"
        footer={
          <>
            <Button
              variant="secondary"
              onClick={handleCopyRevealed}
              leftIcon={secretCopied ? <Check size={14} aria-hidden="true" /> : <Copy size={14} aria-hidden="true" />}
            >
              {secretCopied ? "Copied Secret" : "Copy Secret"}
            </Button>
            <Button onClick={() => setRevealedSecret(null)}>Done</Button>
          </>
        }
      >
        {revealedSecret ? (
          <CodeTerminal
            title="New MCP API Key"
            language="secret"
            code={revealedSecret}
            showTrafficLights={false}
          />
        ) : null}
      </Modal>
    </div>
  );
}
