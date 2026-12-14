"use client";

import React, { useState } from "react";
import Link from "next/link";
import { Badge, Button, Card, Input } from "@feeliq/ui";
import {
  loginStudio,
  signupStudio,
  StudioApiError,
  type StudioPublicConfig,
  type StudioUser,
} from "./studioClient";

export interface StudioAuthViewProps {
  publicConfig: StudioPublicConfig;
  onAuthenticated: (user: StudioUser) => void;
}

type AuthMode = "login" | "signup";

interface NoticeState {
  kind: "err" | "warn" | "ok";
  text: string;
}

/**
 * Unauthenticated Developer Studio sign-in and account registration portal.
 */
export function StudioAuthView({ publicConfig, onAuthenticated }: StudioAuthViewProps) {
  const [mode, setMode] = useState<AuthMode>("login");
  const [notice, setNotice] = useState<NoticeState | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const [loginEmail, setLoginEmail] = useState("");
  const [loginPassword, setLoginPassword] = useState("");

  const [signupName, setSignupName] = useState("");
  const [signupEmail, setSignupEmail] = useState("");
  const [signupPassword, setSignupPassword] = useState("");
  const [signupNotes, setSignupNotes] = useState("");

  const signupDisabled = publicConfig.allow_public_signup === false;

  const handleModeSwitch = (nextMode: AuthMode) => {
    if (nextMode === "signup" && signupDisabled) {
      setNotice({
        kind: "warn",
        text: "Public signup is currently disabled by an administrator.",
      });
      return;
    }
    setNotice(null);
    setMode(nextMode);
  };

  const handleLoginSubmit = async (ev: React.FormEvent) => {
    ev.preventDefault();
    setNotice(null);
    setSubmitting(true);
    try {
      const res = await loginStudio({
        email: loginEmail,
        password: loginPassword,
      });
      onAuthenticated(res.user);
    } catch (err) {
      const status = err instanceof StudioApiError ? err.status : 500;
      const message = err instanceof Error ? err.message : "Sign in failed.";
      setNotice({
        kind: status === 403 ? "warn" : "err",
        text: message,
      });
    } finally {
      setSubmitting(false);
    }
  };

  const handleSignupSubmit = async (ev: React.FormEvent) => {
    ev.preventDefault();
    if (signupDisabled) {
      setNotice({
        kind: "warn",
        text: "Public signup is currently disabled by an administrator.",
      });
      return;
    }
    setNotice(null);
    setSubmitting(true);
    try {
      const res = await signupStudio({
        name: signupName,
        email: signupEmail,
        password: signupPassword,
        notes: signupNotes,
      });
      if (!res.authenticated || !res.user) {
        setNotice({
          kind: "warn",
          text:
            res.message ||
            "Account created and awaiting administrator approval before signing in.",
        });
        setSignupPassword("");
        setMode("login");
        return;
      }
      onAuthenticated(res.user);
    } catch (err) {
      const message = err instanceof Error ? err.message : "Account creation failed.";
      setNotice({ kind: "err", text: message });
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <section className="fq-studio-auth-page">
      <header className="fq-studio-auth-header">
        <Link href="/" className="fq-studio-brand-link">
          <img
            src="/assets/feeliq-logo.png"
            alt="FeelIQ Technologies"
            className="fq-studio-brand-logo"
          />
          <Badge tone="brand">Developer Studio</Badge>
        </Link>
        <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
          <a
            href="/mcp/docs"
            target="_blank"
            rel="noopener noreferrer"
            className="fq-btn fq-btn-secondary fq-btn-sm"
            style={{ textDecoration: "none" }}
          >
            MCP Docs
          </a>
          <Link
            href="/"
            className="fq-btn fq-btn-secondary fq-btn-sm"
            style={{ textDecoration: "none" }}
          >
            Home
          </Link>
        </div>
      </header>

      <div className="fq-studio-auth-main">
        <div className="fq-studio-auth-grid">
          <Card padding="lg" className="fq-studio-auth-promo">
            <div className="fq-studio-auth-promo" style={{ height: "100%" }}>
              <div>
                <Badge tone="accent">FeelIQ MCP Platform</Badge>
                <h1 className="fq-studio-auth-title">
                  Build campus agents on <span>Timetable Studio</span>
                </h1>
                <p style={{ margin: 0, color: "var(--color-ink-muted)", fontSize: 14 }}>
                  Generate your own scoped <code className="fq-mono">timetable_live_</code> API
                  keys, inspect live usage telemetry, and connect Claude Code, Gemini CLI, or
                  Cursor in seconds.
                </p>

                {publicConfig.maintenance_mode ? (
                  <div
                    role="status"
                    className="fq-studio-alert fq-studio-alert-warn"
                    style={{ marginTop: 14 }}
                  >
                    Maintenance Mode Active — Some platform actions may be temporarily restricted.
                  </div>
                ) : null}

                {publicConfig.platform_announcement ? (
                  <div
                    role="status"
                    className="fq-studio-alert fq-studio-alert-warn"
                    style={{ marginTop: 12 }}
                  >
                    {publicConfig.platform_announcement}
                  </div>
                ) : null}
              </div>

              <ul className="fq-studio-feature-list">
                <li className="fq-studio-feature-item">
                  <span className="fq-studio-feature-dot" aria-hidden="true" />
                  <div>
                    <strong style={{ fontSize: 13.5 }}>Self-Service API Key Control</strong>
                    <div style={{ fontSize: 12.5, color: "var(--color-ink-muted)", marginTop: 2 }}>
                      Create <code className="fq-mono">read</code>,{" "}
                      <code className="fq-mono">extract</code>, or{" "}
                      <code className="fq-mono">approve</code> keys with per-key rate limits and
                      CIDR allowlists.
                    </div>
                  </div>
                </li>
                <li className="fq-studio-feature-item">
                  <span className="fq-studio-feature-dot" aria-hidden="true" />
                  <div>
                    <strong style={{ fontSize: 13.5 }}>24h Usage &amp; Latency Monitor</strong>
                    <div style={{ fontSize: 12.5, color: "var(--color-ink-muted)", marginTop: 2 }}>
                      Track hourly throughput, error counts, and tool latency across every key on
                      your account.
                    </div>
                  </div>
                </li>
                <li className="fq-studio-feature-item">
                  <span className="fq-studio-feature-dot" aria-hidden="true" />
                  <div>
                    <strong style={{ fontSize: 13.5 }}>
                      Instant Playground &amp; Client Snippets
                    </strong>
                    <div style={{ fontSize: 12.5, color: "var(--color-ink-muted)", marginTop: 2 }}>
                      Test schedule queries live in browser and copy ready-to-paste configs for your
                      AI tools.
                    </div>
                  </div>
                </li>
              </ul>
            </div>
          </Card>

          <Card padding="lg">
            <div className="fq-studio-auth-tabs" role="tablist" aria-label="Authentication mode">
              <button
                type="button"
                role="tab"
                aria-selected={mode === "login"}
                className={`fq-studio-auth-tab ${mode === "login" ? "fq-studio-auth-tab-active" : ""}`}
                onClick={() => handleModeSwitch("login")}
              >
                Sign In
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={mode === "signup"}
                disabled={signupDisabled}
                title={signupDisabled ? "Public signup is disabled by admin" : undefined}
                className={`fq-studio-auth-tab ${mode === "signup" ? "fq-studio-auth-tab-active" : ""}`}
                onClick={() => handleModeSwitch("signup")}
              >
                Create Account
              </button>
            </div>

            {signupDisabled && mode === "login" ? (
              <div
                className="fq-studio-alert fq-studio-alert-warn"
                style={{ marginBottom: 14 }}
              >
                New developer signups are currently disabled by an administrator.
              </div>
            ) : null}

            {notice ? (
              <div
                role="alert"
                className={`fq-studio-alert ${
                  notice.kind === "ok"
                    ? "fq-studio-alert-ok"
                    : notice.kind === "warn"
                      ? "fq-studio-alert-warn"
                      : "fq-studio-alert-err"
                }`}
                style={{ marginBottom: 14 }}
              >
                {notice.text}
              </div>
            ) : null}

            {mode === "login" ? (
              <form onSubmit={handleLoginSubmit} style={{ display: "grid", gap: 14 }}>
                <Input
                  label="Work or College Email"
                  type="email"
                  required
                  autoComplete="email"
                  placeholder="you@college.edu"
                  value={loginEmail}
                  onChange={(e) => setLoginEmail(e.target.value)}
                />
                <Input
                  label="Password"
                  type="password"
                  required
                  autoComplete="current-password"
                  placeholder="At least 10 characters"
                  value={loginPassword}
                  onChange={(e) => setLoginPassword(e.target.value)}
                />
                <Button type="submit" fullWidth loading={submitting} style={{ marginTop: 4 }}>
                  Sign In to Studio
                </Button>
              </form>
            ) : (
              <form onSubmit={handleSignupSubmit} style={{ display: "grid", gap: 14 }}>
                {publicConfig.require_signup_approval ? (
                  <div className="fq-studio-alert fq-studio-alert-warn">
                    Administrator approval is required before new accounts can sign in.
                  </div>
                ) : null}
                <Input
                  label="Full Name"
                  type="text"
                  required
                  minLength={2}
                  autoComplete="name"
                  placeholder="Dr. Ananya Rao"
                  value={signupName}
                  onChange={(e) => setSignupName(e.target.value)}
                />
                <Input
                  label="Email"
                  type="email"
                  required
                  autoComplete="email"
                  placeholder="ananya@college.edu"
                  value={signupEmail}
                  onChange={(e) => setSignupEmail(e.target.value)}
                />
                <Input
                  label="Password"
                  type="password"
                  required
                  minLength={10}
                  autoComplete="new-password"
                  placeholder="Letters & numbers (10+ chars)"
                  value={signupPassword}
                  onChange={(e) => setSignupPassword(e.target.value)}
                />
                <Input
                  label="Department / Purpose (Optional)"
                  type="text"
                  placeholder="CSE Dept · Automation Agent"
                  value={signupNotes}
                  onChange={(e) => setSignupNotes(e.target.value)}
                />
                <Button type="submit" fullWidth loading={submitting} style={{ marginTop: 4 }}>
                  Create Developer Account
                </Button>
              </form>
            )}
          </Card>
        </div>
      </div>
    </section>
  );
}
