"use client";

import React, { useState } from "react";
import { Lock, Mail, ShieldCheck } from "lucide-react";
import { Button, Card, Input } from "@feeliq/ui";
import { loginAdmin, type AdminLoginResponse } from "./adminClient";

export interface AdminLoginProps {
  adminConfigured: boolean;
  initialError?: string;
  onSuccess: (response: AdminLoginResponse) => Promise<void> | void;
}

/**
 * Admin Console sign-in screen with bootstrap setup detection and lockout-aware error reporting.
 */
export function AdminLogin({
  adminConfigured,
  initialError = "",
  onSuccess,
}: AdminLoginProps) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState(initialError);

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    setError("");
    setSubmitting(true);
    try {
      const response = await loginAdmin({
        email: email.trim(),
        password,
      });
      await onSuccess(response);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to sign in.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fq-admin-login-page">
      <div className="fq-admin-login-card">
        <Card padding="lg" elevated>
          <div className="fq-admin-brand-row">
            <img
              src="/assets/feeliq-logo.png"
              alt="FeelIQ"
              className="fq-admin-brand-logo"
            />
          </div>

          <div className="fq-admin-eyebrow">Production control plane</div>
          <h1 className="fq-admin-login-title">Admin sign in</h1>
          <p className="fq-admin-login-subtitle">
            Manage API users, scoped and CIDR-restricted MCP keys, active sessions,
            lockouts, and audit logs.
          </p>

          {!adminConfigured ? (
            <div
              className="fq-admin-alert fq-admin-alert-warn"
              role="status"
              style={{ marginBottom: 16 }}
            >
              No admin account is configured yet. Set{" "}
              <code className="fq-mono">ADMIN_BOOTSTRAP_EMAIL</code> and a unique{" "}
              <code className="fq-mono">ADMIN_BOOTSTRAP_PASSWORD</code> (12+
              characters) in the admin service environment, then restart the admin
              service.
            </div>
          ) : null}

          <form onSubmit={handleSubmit} style={{ display: "grid", gap: 14 }}>
            <Input
              label="Admin email"
              type="email"
              autoComplete="username"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="admin@feeliq.app"
              leftAddon={<Mail size={15} aria-hidden="true" />}
            />

            <Input
              label="Password"
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Enter admin password"
              leftAddon={<Lock size={15} aria-hidden="true" />}
            />

            {error ? (
              <div className="fq-admin-alert fq-admin-alert-err" role="alert">
                {error}
              </div>
            ) : null}

            <Button
              type="submit"
              variant="dark"
              size="lg"
              fullWidth
              loading={submitting}
              leftIcon={<ShieldCheck size={16} aria-hidden="true" />}
            >
              Sign in
            </Button>
          </form>

          <p
            style={{
              margin: "16px 0 0",
              fontSize: 11.5,
              color: "var(--color-ink-muted)",
              lineHeight: 1.5,
            }}
          >
            PBKDF2-SHA256 600k iterations, brute-force lockout protection, and 12h
            sliding admin sessions.
          </p>
        </Card>
      </div>
    </div>
  );
}
