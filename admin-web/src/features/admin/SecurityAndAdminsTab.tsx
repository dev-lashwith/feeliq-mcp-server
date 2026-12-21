"use client";

import React, { useState } from "react";
import {
  KeyRound,
  LogOut,
  Plus,
  ShieldCheck,
  Unlock,
  UserCheck,
  UserX,
} from "lucide-react";
import {
  Button,
  Card,
  ConfirmModal,
  DataTable,
  Input,
  Modal,
  Select,
  type DataTableColumn,
} from "@feeliq/ui";
import { StatusDot } from "./StatusDot";
import {
  changeAdminPassword,
  clearAdminLockout,
  createAdminAccount,
  formatAdminDate,
  logoutAllAdminSessions,
  updateAdminAccount,
  type AdminAccountRecord,
  type AdminIdentity,
  type AdminLockoutRecord,
  type AdminSessionRecord,
} from "./adminClient";

export interface SecurityAndAdminsTabProps {
  me: AdminIdentity | null;
  sessions: AdminSessionRecord[];
  lockouts: AdminLockoutRecord[];
  admins: AdminAccountRecord[];
  loading: boolean;
  onMutated: () => Promise<void> | void;
  onSignedOutAll: () => void;
  onNotify: (variant: "success" | "error" | "info", title: string, description?: string) => void;
}

/**
 * Security & Admins tab managing active sessions, brute-force lockouts, operator accounts, and password rotation.
 */
export function SecurityAndAdminsTab({
  me,
  sessions,
  lockouts,
  admins,
  loading,
  onMutated,
  onSignedOutAll,
  onNotify,
}: SecurityAndAdminsTabProps) {
  const [addAdminOpen, setAddAdminOpen] = useState(false);
  const [adminEmail, setAdminEmail] = useState("");
  const [adminDisplayName, setAdminDisplayName] = useState("");
  const [adminRole, setAdminRole] = useState<"admin" | "superadmin">("admin");
  const [adminPassword, setAdminPassword] = useState("");
  const [addAdminError, setAddAdminError] = useState("");
  const [addAdminBusy, setAddAdminBusy] = useState(false);

  const [passwordOpen, setPasswordOpen] = useState(false);
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [passwordError, setPasswordError] = useState("");
  const [passwordBusy, setPasswordBusy] = useState(false);

  const [revokeAllOpen, setRevokeAllOpen] = useState(false);
  const [revokeAllBusy, setRevokeAllBusy] = useState(false);

  const [unlockingKey, setUnlockingKey] = useState<string | null>(null);
  const [togglingAdminId, setTogglingAdminId] = useState<number | null>(null);

  const handleCreateAdmin = async (event: React.FormEvent) => {
    event.preventDefault();
    setAddAdminError("");
    setAddAdminBusy(true);
    try {
      await createAdminAccount({
        email: adminEmail.trim(),
        display_name: adminDisplayName.trim(),
        role: adminRole,
        password: adminPassword,
      });
      setAddAdminOpen(false);
      setAdminEmail("");
      setAdminDisplayName("");
      setAdminRole("admin");
      setAdminPassword("");
      await onMutated();
      onNotify("success", "Admin account created");
    } catch (err) {
      setAddAdminError(
        err instanceof Error ? err.message : "Failed to create admin account."
      );
    } finally {
      setAddAdminBusy(false);
    }
  };

  const handlePasswordSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    setPasswordError("");
    setPasswordBusy(true);
    try {
      await changeAdminPassword({
        current_password: currentPassword,
        new_password: newPassword,
      });
      setPasswordOpen(false);
      setCurrentPassword("");
      setNewPassword("");
      await onMutated();
      onNotify(
        "success",
        "Password updated",
        "All other admin sessions were signed out."
      );
    } catch (err) {
      setPasswordError(
        err instanceof Error ? err.message : "Failed to update password."
      );
    } finally {
      setPasswordBusy(false);
    }
  };

  const handleRevokeAll = async () => {
    setRevokeAllBusy(true);
    try {
      await logoutAllAdminSessions();
      setRevokeAllOpen(false);
      onNotify("success", "All admin sessions revoked");
      onSignedOutAll();
    } catch (err) {
      onNotify(
        "error",
        "Failed to revoke sessions",
        err instanceof Error ? err.message : undefined
      );
    } finally {
      setRevokeAllBusy(false);
    }
  };

  const handleUnlock = async (attemptKey: string) => {
    setUnlockingKey(attemptKey);
    try {
      await clearAdminLockout(attemptKey);
      await onMutated();
      onNotify("success", "Lockout cleared", attemptKey);
    } catch (err) {
      onNotify(
        "error",
        "Failed to clear lockout",
        err instanceof Error ? err.message : undefined
      );
    } finally {
      setUnlockingKey(null);
    }
  };

  const handleToggleAdmin = async (admin: AdminAccountRecord) => {
    setTogglingAdminId(admin.id);
    try {
      await updateAdminAccount(admin.id, { is_active: !admin.is_active });
      await onMutated();
      onNotify(
        "success",
        admin.is_active ? "Admin disabled" : "Admin enabled"
      );
    } catch (err) {
      onNotify(
        "error",
        "Failed to update admin",
        err instanceof Error ? err.message : undefined
      );
    } finally {
      setTogglingAdminId(null);
    }
  };

  const sessionColumns: DataTableColumn<AdminSessionRecord>[] = [
    {
      key: "is_current",
      header: "Session",
      render: (row) => (
        <StatusDot
          tone={row.is_current ? "ok" : "neutral"}
          label={row.is_current ? "Current session" : "Active session"}
        />
      ),
    },
    {
      key: "ip_address",
      header: "IP Address",
      render: (row) => (
        <span className="fq-mono" style={{ fontSize: 12 }}>
          {row.ip_address || "localhost"}
        </span>
      ),
    },
    {
      key: "user_agent",
      header: "User-Agent",
      render: (row) => (
        <span style={{ fontSize: 12, color: "var(--color-ink-muted)" }}>
          {(row.user_agent || "—").slice(0, 60)}
        </span>
      ),
    },
    {
      key: "last_seen_at",
      header: "Last seen",
      render: (row) => (
        <span style={{ fontSize: 12, whiteSpace: "nowrap" }}>
          {formatAdminDate(row.last_seen_at || row.created_at)}
        </span>
      ),
    },
    {
      key: "expires_at",
      header: "Expires",
      render: (row) => (
        <span style={{ fontSize: 12, whiteSpace: "nowrap" }}>
          {formatAdminDate(row.expires_at)}
        </span>
      ),
    },
  ];

  const lockoutColumns: DataTableColumn<AdminLockoutRecord>[] = [
    {
      key: "attempt_key",
      header: "Target",
      render: (row) => (
        <code className="fq-mono" style={{ fontSize: 12 }}>
          {row.attempt_key}
        </code>
      ),
    },
    {
      key: "failures",
      header: "Failures",
      align: "right",
      render: (row) => <span className="fq-tabular">{row.failures}</span>,
    },
    {
      key: "locked_until",
      header: "Locked until",
      render: (row) => (
        <span style={{ fontSize: 12, whiteSpace: "nowrap" }}>
          {formatAdminDate(row.locked_until)}
        </span>
      ),
    },
    {
      key: "actions",
      header: "",
      align: "right",
      render: (row) => (
        <Button
          variant="soft"
          size="sm"
          loading={unlockingKey === row.attempt_key}
          onClick={() => handleUnlock(row.attempt_key)}
          leftIcon={<Unlock size={13} aria-hidden="true" />}
        >
          Unlock
        </Button>
      ),
    },
  ];

  const adminColumns: DataTableColumn<AdminAccountRecord>[] = [
    {
      key: "display_name",
      header: "Admin",
      render: (row) => (
        <div>
          <div style={{ fontWeight: 600 }}>{row.display_name || row.email}</div>
          <div style={{ fontSize: 12, color: "var(--color-ink-muted)" }}>{row.email}</div>
        </div>
      ),
    },
    {
      key: "role",
      header: "Role",
      render: (row) => (
        <span style={{ fontSize: 12.5, fontWeight: 500, color: "var(--color-ink-muted)" }}>
          {row.role}
        </span>
      ),
    },
    {
      key: "is_active",
      header: "Status",
      render: (row) => (
        <StatusDot
          tone={row.is_active ? "ok" : "err"}
          label={row.is_active ? "Active" : "Disabled"}
        />
      ),
    },
    {
      key: "active_sessions",
      header: "Active sessions",
      align: "right",
      render: (row) => (
        <span className="fq-tabular">{row.active_sessions ?? 0}</span>
      ),
    },
    {
      key: "last_login_at",
      header: "Last login",
      render: (row) => (
        <span style={{ fontSize: 12, whiteSpace: "nowrap" }}>
          {formatAdminDate(row.last_login_at)}
        </span>
      ),
    },
    {
      key: "actions",
      header: "",
      align: "right",
      render: (row) => {
        const isSelf = me && row.id === me.id;
        if (isSelf) {
          return (
            <span style={{ fontSize: 12, color: "var(--color-ink-muted)" }}>
              Current account
            </span>
          );
        }
        return (
          <Button
            variant={row.is_active ? "danger" : "soft"}
            size="sm"
            loading={togglingAdminId === row.id}
            onClick={() => handleToggleAdmin(row)}
            leftIcon={
              row.is_active ? (
                <UserX size={13} aria-hidden="true" />
              ) : (
                <UserCheck size={13} aria-hidden="true" />
              )
            }
          >
            {row.is_active ? "Disable" : "Enable"}
          </Button>
        );
      },
    },
  ];

  return (
    <div className="fq-admin-stack">
      <div className="fq-admin-view-head" style={{ marginBottom: 2 }}>
        <div>
          <h1 className="fq-admin-view-title">Admins &amp; Security</h1>
          <p className="fq-admin-view-subtitle">
            Manage active admin sessions, brute-force lockouts, operator accounts, and password
            rotation.
          </p>
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <Button
            variant="secondary"
            size="md"
            onClick={() => {
              setPasswordError("");
              setCurrentPassword("");
              setNewPassword("");
              setPasswordOpen(true);
            }}
            leftIcon={<KeyRound size={14} aria-hidden="true" />}
          >
            Change password
          </Button>
          <Button
            variant="danger"
            size="md"
            onClick={() => setRevokeAllOpen(true)}
            leftIcon={<LogOut size={14} aria-hidden="true" />}
          >
            Revoke all sessions
          </Button>
          <Button
            variant="primary"
            size="md"
            onClick={() => {
              setAddAdminError("");
              setAddAdminOpen(true);
            }}
            leftIcon={<Plus size={14} aria-hidden="true" />}
          >
            Add admin
          </Button>
        </div>
      </div>

      <div className="fq-admin-two-col" style={{ marginBottom: 0 }}>
        <Card
          title="Active Admin Sessions"
          subtitle="Signed-in sessions across devices and IPs"
          padding="none"
        >
          <DataTable
            columns={sessionColumns}
            rows={sessions}
            rowKey={(_, idx) => idx}
            compact
            loading={loading}
            emptyTitle="No active sessions"
          />
        </Card>

        <Card
          title="Brute-Force Lockouts"
          subtitle="Locked targets after repeated login failures"
          padding="none"
        >
          <DataTable
            columns={lockoutColumns}
            rows={lockouts}
            rowKey="attempt_key"
            compact
            loading={loading}
            emptyTitle="No active lockouts"
            emptyDescription="Login attempt buckets are clear."
          />
        </Card>
      </div>

      <Card
        title="Administrator Accounts"
        subtitle="Operators permitted to access this control plane"
        padding="none"
      >
        <DataTable
          columns={adminColumns}
          rows={admins}
          rowKey="id"
          loading={loading}
          emptyTitle="No administrator accounts found"
        />
      </Card>

      <Modal
        open={addAdminOpen}
        onClose={() => setAddAdminOpen(false)}
        title="Add administrator"
        description="Create a new operator login for this control plane."
        size="md"
        footer={
          <>
            <Button variant="secondary" onClick={() => setAddAdminOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" form="add-admin-form" loading={addAdminBusy}>
              Create admin
            </Button>
          </>
        }
      >
        <form
          id="add-admin-form"
          onSubmit={handleCreateAdmin}
          style={{ display: "grid", gap: 14 }}
        >
          <Input
            label="Email"
            type="email"
            required
            maxLength={254}
            value={adminEmail}
            onChange={(e) => setAdminEmail(e.target.value)}
            placeholder="ops@feeliq.app"
          />
          <Input
            label="Display name"
            required
            maxLength={100}
            value={adminDisplayName}
            onChange={(e) => setAdminDisplayName(e.target.value)}
            placeholder="Operations Lead"
          />
          <Select
            label="Role"
            value={adminRole}
            onChange={(e) =>
              setAdminRole(e.target.value as "admin" | "superadmin")
            }
            options={[
              { value: "admin", label: "admin" },
              { value: "superadmin", label: "superadmin" },
            ]}
          />
          <Input
            label="Initial password (12+ characters)"
            type="password"
            minLength={12}
            required
            autoComplete="new-password"
            value={adminPassword}
            onChange={(e) => setAdminPassword(e.target.value)}
          />
          {addAdminError ? (
            <div className="fq-admin-alert fq-admin-alert-err" role="alert">
              {addAdminError}
            </div>
          ) : null}
        </form>
      </Modal>

      <Modal
        open={passwordOpen}
        onClose={() => setPasswordOpen(false)}
        title="Change admin password"
        description="Use at least 12 characters. All other admin sessions will be signed out."
        size="sm"
        footer={
          <>
            <Button variant="secondary" onClick={() => setPasswordOpen(false)}>
              Cancel
            </Button>
            <Button
              type="submit"
              form="admin-password-form"
              variant="dark"
              loading={passwordBusy}
              leftIcon={<ShieldCheck size={14} aria-hidden="true" />}
            >
              Change password
            </Button>
          </>
        }
      >
        <form
          id="admin-password-form"
          onSubmit={handlePasswordSubmit}
          style={{ display: "grid", gap: 14 }}
        >
          <Input
            label="Current password"
            type="password"
            required
            autoComplete="current-password"
            value={currentPassword}
            onChange={(e) => setCurrentPassword(e.target.value)}
          />
          <Input
            label="New password (12+ characters)"
            type="password"
            minLength={12}
            required
            autoComplete="new-password"
            value={newPassword}
            onChange={(e) => setNewPassword(e.target.value)}
          />
          {passwordError ? (
            <div className="fq-admin-alert fq-admin-alert-err" role="alert">
              {passwordError}
            </div>
          ) : null}
        </form>
      </Modal>

      <ConfirmModal
        open={revokeAllOpen}
        onClose={() => setRevokeAllOpen(false)}
        onConfirm={handleRevokeAll}
        loading={revokeAllBusy}
        tone="danger"
        title="Revoke all admin sessions"
        description="This will immediately sign out every active admin session for your account, including this one."
        confirmLabel="Revoke all sessions"
      />
    </div>
  );
}
