"use client";

import React, { useEffect, useState } from "react";
import { Badge, Button, Card, Input, useToast } from "@feeliq/ui";
import { updateStudioAccount, type StudioUser } from "./studioClient";

export interface AccountTabProps {
  user: StudioUser;
  onUserUpdated: (user: StudioUser) => void;
}

/**
 * Account profile, password update, and effective quota limits tab.
 */
export function AccountTab({ user, onUserUpdated }: AccountTabProps) {
  const toast = useToast();
  const [name, setName] = useState(user.name || "");
  const [notes, setNotes] = useState(user.notes || "");
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  useEffect(() => {
    setName(user.name || "");
    setNotes(user.notes || "");
  }, [user.name, user.notes]);

  const handleSubmit = async (ev: React.FormEvent) => {
    ev.preventDefault();
    setNotice(null);
    setSaving(true);
    try {
      const payload: {
        name: string;
        notes: string;
        current_password?: string;
        new_password?: string;
      } = { name, notes };
      if (newPassword) {
        payload.current_password = currentPassword;
        payload.new_password = newPassword;
      }
      const res = await updateStudioAccount(payload);
      onUserUpdated(res.user);
      setCurrentPassword("");
      setNewPassword("");
      setNotice({ kind: "ok", text: "Account updated." });
      toast.success("Account updated");
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to update account.";
      setNotice({ kind: "err", text: msg });
      toast.error("Account update failed", msg);
    } finally {
      setSaving(false);
    }
  };

  const statusTone =
    user.approval_status === "approved"
      ? "ok"
      : user.approval_status === "pending"
        ? "warn"
        : "err";

  return (
    <div className="fq-studio-two-col">
      <Card title="Developer Profile & Password">
        {notice ? (
          <div
            role="alert"
            className={`fq-studio-alert ${
              notice.kind === "ok" ? "fq-studio-alert-ok" : "fq-studio-alert-err"
            }`}
            style={{ marginBottom: 14 }}
          >
            {notice.text}
          </div>
        ) : null}

        <form onSubmit={handleSubmit} style={{ display: "grid", gap: 14 }}>
          <Input
            label="Display Name"
            type="text"
            required
            minLength={2}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          <Input
            label="Notes / Team"
            type="text"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
          />
          <Input
            label="Current Password (only to change password)"
            type="password"
            autoComplete="current-password"
            value={currentPassword}
            onChange={(e) => setCurrentPassword(e.target.value)}
          />
          <Input
            label="New Password"
            type="password"
            minLength={10}
            autoComplete="new-password"
            placeholder="Leave blank to keep current password"
            hint="At least 10 characters with both letters and numbers."
            value={newPassword}
            onChange={(e) => setNewPassword(e.target.value)}
          />
          <div>
            <Button type="submit" loading={saving}>
              Save Account Changes
            </Button>
          </div>
        </form>
      </Card>

      <Card title="Quotas & Limits">
        <div style={{ display: "grid", gap: 16 }}>
          <div>
            <div style={{ fontSize: 12, fontWeight: 600, color: "var(--color-ink-muted)" }}>
              Registered Email
            </div>
            <div style={{ fontWeight: 600, marginTop: 4 }}>{user.email}</div>
          </div>

          <div style={{ display: "flex", gap: 24, flexWrap: "wrap" }}>
            <div>
              <div style={{ fontSize: 12, fontWeight: 600, color: "var(--color-ink-muted)" }}>
                Account Approval Status
              </div>
              <div style={{ marginTop: 6 }}>
                <Badge tone={statusTone}>{user.approval_status || "approved"}</Badge>
              </div>
            </div>
            <div>
              <div style={{ fontSize: 12, fontWeight: 600, color: "var(--color-ink-muted)" }}>
                Role
              </div>
              <div style={{ marginTop: 6 }}>
                <Badge tone="brand">{user.role || "developer"}</Badge>
              </div>
            </div>
          </div>

          <div>
            <div style={{ fontSize: 12, fontWeight: 600, color: "var(--color-ink-muted)" }}>
              Max Active API Keys
            </div>
            <div className="fq-tabular" style={{ fontWeight: 700, fontSize: 20, marginTop: 4 }}>
              {user.effective_max_keys} keys
            </div>
          </div>

          <div>
            <div style={{ fontSize: 12, fontWeight: 600, color: "var(--color-ink-muted)" }}>
              Max Per-Key Rate Limit
            </div>
            <div className="fq-tabular" style={{ fontWeight: 700, fontSize: 20, marginTop: 4 }}>
              {user.effective_max_rate_limit_per_min} req/min
            </div>
          </div>

          {user.last_login_at ? (
            <div>
              <div style={{ fontSize: 12, fontWeight: 600, color: "var(--color-ink-muted)" }}>
                Last Sign-In (UTC)
              </div>
              <div className="fq-mono" style={{ fontSize: 12.5, marginTop: 4 }}>
                {String(user.last_login_at).replace("T", " ").slice(0, 19)}
              </div>
            </div>
          ) : null}
        </div>
      </Card>
    </div>
  );
}
