"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { AI_CONNECTORS, type DocNavItem } from "./connectors";
import { buildCodeSnippet } from "./openapiDocs.mjs";

interface DocsTerminalPaneProps {
  currentItem: DocNavItem;
  origin: string;
  selectedConnectorId: string;
  bearerKey: string;
  onBearerKeyChange: (nextKey: string) => void;
  tryMode: boolean;
  onToggleTryMode: () => void;
  payloadText: string;
  onPayloadTextChange: (nextText: string) => void;
}

export function DocsTerminalPane({
  currentItem,
  origin,
  selectedConnectorId,
  bearerKey,
  onBearerKeyChange,
  tryMode,
  onToggleTryMode,
  payloadText,
  onPayloadTextChange,
}: DocsTerminalPaneProps) {
  const editorRef = useRef<HTMLTextAreaElement | null>(null);

  const [copyLabel, setCopyLabel] = useState<"Copy" | "Copied" | "Failed">("Copy");
  const [sending, setSending] = useState(false);
  const [verifying, setVerifying] = useState(false);

  const [authStatus, setAuthStatus] = useState<{
    tone: "neutral" | "ok" | "err";
    text: string;
  }>({ tone: "neutral", text: "Optional for /health" });

  const [respMeta, setRespMeta] = useState<{
    tone: "neutral" | "ok" | "err";
    text: string;
  }>({ tone: "neutral", text: "application/json" });

  const [responseText, setResponseText] = useState<string>(() =>
    JSON.stringify({ ready: true, endpoint: currentItem.endpoint.path }, null, 2)
  );

  const ep = currentItem.endpoint;
  const allowTry = !(currentItem.kind === "guide" && currentItem.noTry);
  const activeTry = allowTry && tryMode;
  const editingPayload = activeTry && ep.method !== "GET";

  const autoSizeEditor = useCallback(() => {
    const el = editorRef.current;
    if (!el) return;
    el.style.height = "auto";
    if (el.scrollHeight > 0) {
      el.style.height = `${el.scrollHeight}px`;
    }
  }, []);

  useEffect(() => {
    setRespMeta({ tone: "neutral", text: "application/json" });
    setResponseText(
      JSON.stringify({ ready: true, endpoint: currentItem.endpoint.path }, null, 2)
    );
  }, [currentItem.id, currentItem.endpoint.path]);

  useEffect(() => {
    if (editingPayload) {
      autoSizeEditor();
    }
  }, [editingPayload, payloadText, autoSizeEditor]);

  useEffect(() => {
    const onResize = () => {
      if (editingPayload) autoSizeEditor();
    };
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, [editingPayload, autoSizeEditor]);

  let parsedBody: Record<string, unknown> | null = ep.sampleBody ?? null;
  if (ep.method !== "GET") {
    try {
      parsedBody = JSON.parse(payloadText || "{}") as Record<string, unknown>;
    } catch {
      // Keep last valid sampleBody if user is mid-edit with invalid JSON
    }
  }

  const isConnectMode = currentItem.kind === "guide" && currentItem.mode === "connect";
  const activeClient =
    AI_CONNECTORS.find((c) => c.id === selectedConnectorId) || AI_CONNECTORS[0];

  const requestTitle =
    isConnectMode && !editingPayload
      ? `${activeClient.name} — ${activeClient.location}`
      : editingPayload
        ? `request — ${ep.path} (edit)`
        : "request — zsh";

  const requestSubLabel =
    isConnectMode && !editingPayload
      ? activeClient.location
      : editingPayload
        ? "request_body.json (editable)"
        : `${ep.method} ${ep.path}`;

  const displayCode =
    isConnectMode && !editingPayload
      ? activeClient.format(`${origin}/mcp`, bearerKey.trim() || "YOUR_API_KEY")
      : buildCodeSnippet({
          origin,
          method: ep.method,
          path: ep.path,
          bodyObj: parsedBody,
          bearerKey,
        });

  async function handleCopy() {
    const textToCopy = editingPayload ? payloadText : displayCode;
    try {
      await navigator.clipboard.writeText(textToCopy);
      setCopyLabel("Copied");
      setTimeout(() => setCopyLabel("Copy"), 1500);
    } catch {
      setCopyLabel("Failed");
      setTimeout(() => setCopyLabel("Copy"), 1500);
    }
  }

  async function handleSend() {
    const headers: Record<string, string> = {};
    const trimmedKey = bearerKey.trim();
    if (trimmedKey) {
      headers["Authorization"] = `Bearer ${trimmedKey}`;
    }

    let body: string | undefined = undefined;
    if (ep.method !== "GET") {
      headers["Content-Type"] = "application/json";
      if (ep.path === "/mcp") {
        headers["Accept"] = "application/json, text/event-stream";
      }
      body = payloadText || "{}";
    }

    const t0 = performance.now();
    setSending(true);
    setRespMeta({ tone: "neutral", text: "Sending..." });

    try {
      const res = await fetch(ep.path, { method: ep.method, headers, body });
      const ms = Math.round(performance.now() - t0);
      const text = await res.text();
      setRespMeta({
        tone: res.ok ? "ok" : "err",
        text: `${res.status} ${res.statusText} (${ms} ms)`,
      });
      try {
        setResponseText(JSON.stringify(JSON.parse(text), null, 2));
      } catch {
        setResponseText(text);
      }
    } catch (err) {
      setRespMeta({ tone: "err", text: "Request failed" });
      setResponseText(String(err));
    } finally {
      setSending(false);
    }
  }

  async function handleVerifyKey() {
    const val = bearerKey.trim();
    if (!val) return;
    onBearerKeyChange(val);
    setVerifying(true);
    setAuthStatus({ tone: "neutral", text: "Verifying..." });
    try {
      const res = await fetch("/mcp/auth-check", {
        headers: { Authorization: `Bearer ${val}` },
      });
      if (res.ok) {
        setAuthStatus({ tone: "ok", text: "Authenticated" });
      } else {
        const d = (await res.json().catch(() => ({}))) as { detail?: string };
        setAuthStatus({
          tone: "err",
          text: d.detail || `Rejected (${res.status})`,
        });
      }
    } catch {
      setAuthStatus({ tone: "err", text: "Connection error" });
    } finally {
      setVerifying(false);
    }
  }

  function handleClearKey() {
    onBearerKeyChange("");
    setAuthStatus({ tone: "neutral", text: "Cleared." });
  }

  return (
    <aside className="fq-docs-right" aria-label="Mac Terminal API Playground">
      {/* Terminal 1: Request Terminal */}
      <div id="requestTerminal" className="fq-docs-mac-terminal">
        <div className="fq-docs-mac-titlebar">
          <div className="fq-docs-mac-lights" aria-hidden="true">
            <span className="fq-docs-mac-light close" />
            <span className="fq-docs-mac-light min" />
            <span className="fq-docs-mac-light max" />
          </div>
          <div id="requestTerminalTitle" className="fq-docs-mac-title">
            {requestTitle}
          </div>
          <div />
        </div>

        <div className="fq-docs-mac-section">
          <div className="fq-docs-mac-subbar">
            <span id="requestSubLabel" className="fq-docs-mac-sublabel">
              {requestSubLabel}
            </span>
            <div className="fq-docs-code-actions">
              <button
                id="copyCodeBtn"
                className="fq-docs-code-btn"
                type="button"
                onClick={handleCopy}
              >
                {copyLabel}
              </button>
              {allowTry ? (
                <button
                  id="toggleTryBtn"
                  className={`fq-docs-code-btn ${!activeTry ? "send" : ""}`}
                  type="button"
                  onClick={onToggleTryMode}
                >
                  {activeTry ? "Close" : "Try"}
                </button>
              ) : null}
              {activeTry ? (
                <button
                  id="runRequestBtn"
                  className="fq-docs-code-btn send"
                  type="button"
                  disabled={sending}
                  onClick={handleSend}
                >
                  {sending ? "Sending" : "Send"}
                </button>
              ) : null}
            </div>
          </div>

          {editingPayload ? (
            <textarea
              ref={editorRef}
              id="payloadEditor"
              className="fq-docs-payload-editor"
              value={payloadText}
              onChange={(e) => onPayloadTextChange(e.target.value)}
              spellCheck={false}
              aria-label="Request JSON"
            />
          ) : (
            <pre id="codeDisplay" className="fq-docs-code-body">
              {displayCode}
            </pre>
          )}
        </div>
      </div>

      {/* Terminal 2: Authentication (Try mode) */}
      {activeTry ? (
        <div id="authTerminal" className="fq-docs-mac-terminal">
          <div className="fq-docs-mac-titlebar">
            <div className="fq-docs-mac-lights" aria-hidden="true">
              <span className="fq-docs-mac-light close" />
              <span className="fq-docs-mac-light min" />
              <span className="fq-docs-mac-light max" />
            </div>
            <div className="fq-docs-mac-title">auth — zsh</div>
            <div />
          </div>
          <div className="fq-docs-mac-subbar">
            <span className="fq-docs-mac-sublabel">Bearer API Key</span>
            <span
              id="authMsg"
              className={`fq-docs-meta-status ${
                authStatus.tone === "neutral" ? "" : authStatus.tone
              }`}
            >
              {authStatus.text}
            </span>
          </div>
          <div className="fq-docs-auth-row">
            <span className="fq-docs-try-prompt">$</span>
            <input
              id="apiKeyInput"
              className="fq-docs-auth-input"
              type="password"
              value={bearerKey}
              onChange={(e) => onBearerKeyChange(e.target.value)}
              placeholder="timetable_live_..."
              autoComplete="off"
              spellCheck={false}
              aria-label="Bearer API Key"
            />
            <button
              id="verifyKeyBtn"
              className="fq-docs-code-btn send"
              type="button"
              disabled={verifying || !bearerKey.trim()}
              onClick={handleVerifyKey}
            >
              Verify
            </button>
            <button
              id="clearKeyBtn"
              className="fq-docs-code-btn"
              type="button"
              onClick={handleClearKey}
            >
              Clear
            </button>
          </div>
        </div>
      ) : null}

      {/* Terminal 3: Live Response Output (Try mode) */}
      {activeTry ? (
        <div id="responseTerminal" className="fq-docs-mac-terminal">
          <div className="fq-docs-mac-titlebar">
            <div className="fq-docs-mac-lights" aria-hidden="true">
              <span className="fq-docs-mac-light close" />
              <span className="fq-docs-mac-light min" />
              <span className="fq-docs-mac-light max" />
            </div>
            <div className="fq-docs-mac-title">response — json</div>
            <div />
          </div>
          <div className="fq-docs-mac-subbar">
            <span className="fq-docs-mac-sublabel">output</span>
            <span
              id="respMeta"
              className={`fq-docs-meta-status ${
                respMeta.tone === "neutral" ? "" : respMeta.tone
              }`}
            >
              {respMeta.text}
            </span>
          </div>
          <pre id="responseDisplay" className="fq-docs-code-body fq-docs-resp-body">
            {responseText}
          </pre>
        </div>
      ) : null}
    </aside>
  );
}
