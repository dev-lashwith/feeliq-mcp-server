"use client";

import React, { useEffect, useState } from "react";
import { Save } from "lucide-react";
import { Button, Card, Input } from "@feeliq/ui";
import {
  formatAdminDate,
  updatePlatformSettings,
  type AdminPlatformSettings,
} from "./adminClient";

export interface SettingsTabProps {
  settings: AdminPlatformSettings | null;
  onSaved: (updated: AdminPlatformSettings) => void;
  onNotify: (variant: "success" | "error" | "info", title: string, description?: string) => void;
}

/**
 * Platform Controls tab managing Studio signup policy, quotas, maintenance mode, and global banner.
 */
export function SettingsTab({ settings, onSaved, onNotify }: SettingsTabProps) {
  const [allowPublicSignup, setAllowPublicSignup] = useState(true);
  const [requireSignupApproval, setRequireSignupApproval] = useState(false);
  const [maintenanceMode, setMaintenanceMode] = useState(false);
  const [defaultMaxKeys, setDefaultMaxKeys] = useState("5");
  const [defaultRateLimit, setDefaultRateLimit] = useState("120");
  const [announcement, setAnnouncement] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!settings) return;
    setAllowPublicSignup(settings.allow_public_signup !== false);
    setRequireSignupApproval(Boolean(settings.require_signup_approval));
    setMaintenanceMode(Boolean(settings.maintenance_mode));
    setDefaultMaxKeys(String(settings.default_user_max_keys ?? 5));
    setDefaultRateLimit(String(settings.default_rate_limit_per_min ?? 120));
    setAnnouncement(settings.platform_announcement || "");
  }, [settings]);

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    setError("");
    setSaving(true);
    try {
      const response = await updatePlatformSettings({
        allow_public_signup: allowPublicSignup,
        require_signup_approval: requireSignupApproval,
        maintenance_mode: maintenanceMode,
        default_user_max_keys: Number(defaultMaxKeys),
        default_rate_limit_per_min: Number(defaultRateLimit),
        platform_announcement: announcement.trim(),
      });
      onSaved(response.settings);
      onNotify("success", "Platform controls saved");
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to save platform settings."
      );
    } finally {
      setSaving(false);
    }
  };

  return (
    <div>
      <div className="fq-admin-view-head">
        <div>
          <h1 className="fq-admin-view-title">Platform Controls</h1>
          <p className="fq-admin-view-subtitle">
            Configure Developer Studio registration policy, default quotas, global rate limits,
            maintenance mode, and announcements.
          </p>
        </div>
      </div>

      <div style={{ maxWidth: 740 }}>
        <Card
          title="Global Studio & MCP Policy"
          subtitle={
            settings?.updated_at
              ? `Last updated ${formatAdminDate(settings.updated_at)}${settings.updated_by ? ` by ${settings.updated_by}` : ""}`
              : "Applied immediately across Developer Studio and MCP gateway"
          }
        >
          <form onSubmit={handleSubmit} style={{ display: "grid", gap: 16 }}>
            <div className="fq-admin-pref-group" style={{ marginBottom: 0 }}>
              <label className="fq-admin-pref-row">
                <div>
                  <span className="fq-admin-pref-title">Public Developer Signup</span>
                  <span className="fq-admin-pref-desc">
                    Allow new developers to register accounts in Developer Studio
                  </span>
                </div>
                <span className="fq-admin-switch">
                  <input
                    type="checkbox"
                    checked={allowPublicSignup}
                    onChange={(e) => setAllowPublicSignup(e.target.checked)}
                  />
                  <span className="fq-admin-switch-slider" />
                </span>
              </label>

              <label className="fq-admin-pref-row">
                <div>
                  <span className="fq-admin-pref-title">Require Signup Approval</span>
                  <span className="fq-admin-pref-desc">
                    Hold newly registered developer accounts in Pending until approved by an admin
                  </span>
                </div>
                <span className="fq-admin-switch">
                  <input
                    type="checkbox"
                    checked={requireSignupApproval}
                    onChange={(e) => setRequireSignupApproval(e.target.checked)}
                  />
                  <span className="fq-admin-switch-slider" />
                </span>
              </label>

              <label className="fq-admin-pref-row">
                <div>
                  <span className="fq-admin-pref-title">MCP API Maintenance Mode</span>
                  <span className="fq-admin-pref-desc">
                    Return HTTP 503 on protected MCP tool requests while keeping Studio and docs
                    online
                  </span>
                </div>
                <span className="fq-admin-switch">
                  <input
                    type="checkbox"
                    checked={maintenanceMode}
                    onChange={(e) => setMaintenanceMode(e.target.checked)}
                  />
                  <span className="fq-admin-switch-slider" />
                </span>
              </label>
            </div>

            <div className="fq-admin-two-col" style={{ marginBottom: 0 }}>
              <Input
                label="Default Max Keys per Studio User"
                type="number"
                min={1}
                max={100}
                required
                value={defaultMaxKeys}
                onChange={(e) => setDefaultMaxKeys(e.target.value)}
              />
              <Input
                label="Default Key Rate Limit (req/min, 0 = off)"
                type="number"
                min={0}
                max={10000}
                required
                value={defaultRateLimit}
                onChange={(e) => setDefaultRateLimit(e.target.value)}
              />
            </div>

            <Input
              label="Global Studio Announcement Banner (blank to hide)"
              maxLength={500}
              value={announcement}
              onChange={(e) => setAnnouncement(e.target.value)}
              placeholder="e.g. Semester 5 timetable index updated cleanly."
            />

            {error ? (
              <div className="fq-admin-alert fq-admin-alert-err" role="alert">
                {error}
              </div>
            ) : null}

            <div style={{ display: "flex", justifyContent: "flex-end" }}>
              <Button
                type="submit"
                variant="primary"
                size="md"
                loading={saving}
                leftIcon={<Save size={14} aria-hidden="true" />}
              >
                Save platform controls
              </Button>
            </div>
          </form>
        </Card>
      </div>
    </div>
  );
}
