"use client";

import React from "react";
import { RefreshCw } from "lucide-react";
import { Badge, Button, Card } from "@feeliq/ui";
import type { AdminSystemStatusResponse } from "./adminClient";

export interface SystemStatusTabProps {
  systemStatus: AdminSystemStatusResponse | null;
  loading: boolean;
  onRefresh: () => void;
}

/**
 * System Status tab displaying database engine, storage backend, security posture, and active policy summary.
 */
export function SystemStatusTab({
  systemStatus,
  loading,
  onRefresh,
}: SystemStatusTabProps) {
  const db = systemStatus?.database;
  const sec = systemStatus?.security;
  const plat = systemStatus?.platform;

  const databasePosture: Array<{ label: string; value: string }> = [
    {
      label: "Database engine",
      value: `${String(db?.backend || "sqlite").toUpperCase()} (${String(db?.journal_mode || "—").toUpperCase()})`,
    },
    {
      label: "Storage backend",
      value: String(db?.storage_backend || "local").toUpperCase(),
    },
    {
      label: "Applied migrations",
      value: String(db?.migrations_applied ?? "—"),
    },
    {
      label: "Stored documents",
      value: String(db?.documents ?? 0),
    },
    {
      label: "Extracted timetables",
      value: String(db?.timetables ?? 0),
    },
    {
      label: "Schedule slots",
      value: String(db?.schedule_slots ?? 0),
    },
    {
      label: "Pending Studio signups",
      value: String(db?.pending_users ?? 0),
    },
    {
      label: "Active Studio sessions",
      value: String(db?.active_studio_sessions ?? 0),
    },
  ];

  const securityPosture: Array<{ label: string; value: string }> = [
    {
      label: "API key peppering",
      value: sec?.pepper_enabled ? "Enabled (HMAC-SHA256)" : "Unpeppered SHA-256",
    },
    {
      label: "Auth cache TTL",
      value: `${sec?.auth_cache_ttl_seconds ?? 0}s (auto-invalidated)`,
    },
    {
      label: "Trust proxy headers",
      value: sec?.trust_proxy_headers ? "Enabled" : "Disabled",
    },
    {
      label: "Password hash rounds",
      value: `${sec?.password_pbkdf2_rounds ?? 600000} PBKDF2-SHA256`,
    },
    {
      label: "Login lockout policy",
      value: `${sec?.admin_login_max_attempts ?? 5} tries / ${sec?.admin_login_lockout_minutes ?? 15} min`,
    },
    {
      label: "Default MCP rate limit",
      value: `${sec?.default_rate_limit_per_min ?? 120} req/min`,
    },
  ];

  return (
    <div className="fq-admin-stack">
      <div className="fq-admin-view-head" style={{ marginBottom: 2 }}>
        <div>
          <h1 className="fq-admin-view-title">System Status</h1>
          <p className="fq-admin-view-subtitle">
            Inspect database engine health, storage backend, cryptographic posture, and platform
            defaults.
          </p>
        </div>
        <Button
          variant="soft"
          size="md"
          loading={loading}
          onClick={onRefresh}
          leftIcon={<RefreshCw size={14} aria-hidden="true" />}
        >
          Refresh status
        </Button>
      </div>

      <Card
        title="Database & Corpus Health"
        subtitle="Live persistence engine, migrations, and indexed timetable corpus counts"
        actions={
          <Badge tone={db?.backend ? "ok" : "neutral"}>
            {db?.backend ? String(db.backend).toUpperCase() : "Checking"}
          </Badge>
        }
      >
        <div className="fq-admin-posture-grid">
          {databasePosture.map((item) => (
            <div key={item.label} className="fq-admin-posture-card">
              <span className="fq-admin-posture-label">{item.label}</span>
              <span className="fq-admin-posture-value fq-tabular">{item.value}</span>
            </div>
          ))}
        </div>
      </Card>

      <Card
        title="Runtime Security & Cryptographic Posture"
        subtitle="Configured enforcement thresholds for MCP authentication and admin login protection"
      >
        <div className="fq-admin-posture-grid">
          {securityPosture.map((item) => (
            <div key={item.label} className="fq-admin-posture-card">
              <span className="fq-admin-posture-label">{item.label}</span>
              <span className="fq-admin-posture-value">{item.value}</span>
            </div>
          ))}
        </div>
      </Card>

      <Card
        title="Effective Platform Policy"
        subtitle="Snapshot of active Developer Studio & gateway controls"
        actions={
          <Badge tone={plat?.maintenance_mode ? "warn" : "ok"}>
            {plat?.maintenance_mode ? "Maintenance Mode" : "Online"}
          </Badge>
        }
      >
        <div className="fq-admin-posture-grid">
          <div className="fq-admin-posture-card">
            <span className="fq-admin-posture-label">Public Developer Signup</span>
            <span className="fq-admin-posture-value">
              {plat?.allow_public_signup !== false ? "Open" : "Disabled"}
            </span>
          </div>
          <div className="fq-admin-posture-card">
            <span className="fq-admin-posture-label">Signup Approval Gate</span>
            <span className="fq-admin-posture-value">
              {plat?.require_signup_approval ? "Admin approval required" : "Auto-approved"}
            </span>
          </div>
          <div className="fq-admin-posture-card">
            <span className="fq-admin-posture-label">Default Key Quota</span>
            <span className="fq-admin-posture-value fq-tabular">
              {plat?.default_user_max_keys ?? 5} active keys
            </span>
          </div>
          <div className="fq-admin-posture-card">
            <span className="fq-admin-posture-label">Default Key Rate Limit</span>
            <span className="fq-admin-posture-value fq-tabular">
              {plat?.default_rate_limit_per_min ?? 120} req/min
            </span>
          </div>
        </div>
      </Card>
    </div>
  );
}
