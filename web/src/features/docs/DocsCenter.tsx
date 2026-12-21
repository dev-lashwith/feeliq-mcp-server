"use client";

import React, { useState } from "react";
import {
  AI_CONNECTORS,
  type AiConnector,
  type ConnectorLogoId,
  type DocNavItem,
} from "./connectors";
import { resolveSchema } from "./openapiDocs.mjs";

interface DocsCenterProps {
  currentItem: DocNavItem;
  origin: string;
  bearerKey: string;
  schemas: Record<string, unknown>;
  selectedConnectorId: string;
  onSelectConnector: (connectorId: string) => void;
  toolCount: number;
  openApiError: string | null;
  onRetryOpenApi: () => void;
}

function ConnectorLogoSvg({ logo }: { logo: ConnectorLogoId }) {
  switch (logo) {
    case "claude-code":
      return (
        <img
          src="/assets/integrations/claude-code.png"
          alt=""
          className="h-[26px] w-[26px] object-contain"
          aria-hidden="true"
        />
      );
    case "claude":
      return (
        <img
          src="/assets/integrations/claude.png"
          alt=""
          className="h-[26px] w-[26px] object-contain"
          aria-hidden="true"
        />
      );
    case "gemini":
      return (
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <defs>
            <linearGradient
              id="geminiDocsGrad"
              x1="2"
              y1="2"
              x2="22"
              y2="22"
              gradientUnits="userSpaceOnUse"
            >
              <stop offset="0%" stopColor="#4285F4" />
              <stop offset="55%" stopColor="#9B72CB" />
              <stop offset="100%" stopColor="#D96570" />
            </linearGradient>
          </defs>
          <path
            d="M12 2C12.3 7.4 16.6 11.7 22 12C16.6 12.3 12.3 16.6 12 22C11.7 16.6 7.4 12.3 2 12C7.4 11.7 11.7 7.4 12 2Z"
            fill="url(#geminiDocsGrad)"
          />
        </svg>
      );
    case "opencode":
      return (
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <rect x="3" y="2" width="18" height="20" fill="#18181B" />
          <rect x="6.5" y="5.5" width="11" height="13" fill="#FFFFFF" />
          <rect x="9.5" y="8.5" width="5" height="7" fill="#18181B" />
        </svg>
      );
    case "cursor":
      return (
        <img
          src="/assets/integrations/cursor.png"
          alt=""
          className="h-[26px] w-[26px] rounded-[5px] object-cover"
          aria-hidden="true"
        />
      );
    case "vscode":
      return (
        <img
          src="/assets/integrations/vscode.png"
          alt=""
          className="h-[26px] w-[26px] object-contain"
          aria-hidden="true"
        />
      );
    case "codex":
      return (
        <img
          src="/assets/integrations/codex.png"
          alt=""
          className="h-[26px] w-[26px] rounded-[5px] object-cover"
          aria-hidden="true"
        />
      );
    case "windsurf":
      return (
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <path
            d="M21 5.5C16.2 5.5 13.4 8.2 11.2 11.6L9.1 14.9C7.9 16.7 6.1 17.8 3.6 18.2L3 18.3V15.4C5.1 15 6.4 14.1 7.3 12.6L9.5 9.2C11.9 5.5 15.1 3 21 3V5.5ZM21 12.2C17.1 12.2 14.8 14.4 13 17.2L11.5 19.5C10.9 20.4 10 21 8.8 21H5.8L7.6 18.4C8.4 17.2 9.4 16.4 10.8 14.3L12 12.5C14.1 9.4 16.6 8 21 8V12.2Z"
            fill="#09B6A2"
          />
        </svg>
      );
  }
}

function renderInlineCodeText(text: string): React.ReactNode[] {
  const parts = text.split(/(`[^`]+`)/g);
  return parts.map((part, index) => {
    if (part.startsWith("`") && part.endsWith("`") && part.length >= 2) {
      return <code key={index}>{part.slice(1, -1)}</code>;
    }
    return <React.Fragment key={index}>{part}</React.Fragment>;
  });
}

function ConnectorsBlock({
  origin,
  bearerKey,
  selectedConnectorId,
  onSelectConnector,
  showInlineReveal,
}: {
  origin: string;
  bearerKey: string;
  selectedConnectorId: string;
  onSelectConnector: (connectorId: string) => void;
  showInlineReveal: boolean;
}) {
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const mcpUrl = `${origin}/mcp`;
  const effectiveKey = bearerKey.trim() || "YOUR_API_KEY";
  const activeClient: AiConnector =
    AI_CONNECTORS.find((c) => c.id === selectedConnectorId) || AI_CONNECTORS[0];
  const snippet = activeClient.format(mcpUrl, effectiveKey);
  const deeplinkUrl = activeClient.deeplink
    ? activeClient.deeplink(mcpUrl, effectiveKey)
    : null;

  async function handleCopyInline() {
    try {
      await navigator.clipboard.writeText(snippet);
      setCopiedId(activeClient.id);
      setTimeout(() => {
        setCopiedId((prev) => (prev === activeClient.id ? null : prev));
      }, 1500);
    } catch {
      // Clipboard may be unavailable in restricted contexts
    }
  }

  return (
    <div className="fq-docs-section">
      <h2 className="fq-docs-section-title">Connect AI Agents &amp; Tools</h2>
      <p className="fq-docs-prose" style={{ marginBottom: "8px" }}>
        Click any app below to view its MCP configuration for{" "}
        <code>{mcpUrl}</code> in the terminal.
      </p>

      <div className="fq-docs-app-grid">
        {AI_CONNECTORS.map((connector) => {
          const isActive = showInlineReveal && selectedConnectorId === connector.id;
          return (
            <button
              key={connector.id}
              type="button"
              data-connect-id={connector.id}
              className={`fq-docs-app-box ${isActive ? "active" : ""}`}
              title={`${connector.name} (${connector.location})`}
              onClick={() => onSelectConnector(connector.id)}
            >
              <span className="fq-docs-app-logo">
                <ConnectorLogoSvg logo={connector.logo} />
              </span>
              <span className="fq-docs-app-name">{connector.shortLabel}</span>
            </button>
          );
        })}
      </div>

      {showInlineReveal ? (
        <>
          <div className="fq-docs-app-meta">
            {activeClient.name} &middot; {activeClient.location} &middot; Verify:{" "}
            {activeClient.verify}
          </div>

          <div className="fq-docs-inline-reveal">
            <div className="fq-docs-inline-reveal-bar">
              <span className="fq-docs-inline-reveal-loc">
                {activeClient.location}
              </span>
              <div className="fq-docs-inline-reveal-actions">
                {deeplinkUrl ? (
                  <a href={deeplinkUrl} className="fq-docs-deeplink">
                    Install in {activeClient.shortLabel}
                  </a>
                ) : null}
                <button
                  type="button"
                  className="fq-docs-code-btn"
                  onClick={handleCopyInline}
                >
                  {copiedId === activeClient.id ? "Copied" : "Copy"}
                </button>
              </div>
            </div>
            <pre className="fq-docs-inline-reveal-pre">{snippet}</pre>
          </div>
        </>
      ) : null}
    </div>
  );
}

export function DocsCenter({
  currentItem,
  origin,
  bearerKey,
  schemas,
  selectedConnectorId,
  onSelectConnector,
  toolCount,
  openApiError,
  onRetryOpenApi,
}: DocsCenterProps) {
  const activeClient =
    AI_CONNECTORS.find((c) => c.id === selectedConnectorId) || AI_CONNECTORS[0];

  const errorBanner = openApiError ? (
    <div className="fq-docs-error-banner" role="alert">
      <span>Could not load /openapi.json: {openApiError}</span>
      <button
        type="button"
        className="fq-docs-retry-btn"
        onClick={onRetryOpenApi}
      >
        Retry
      </button>
    </div>
  ) : null;

  if (currentItem.kind === "guide") {
    if (currentItem.mode === "overview") {
      return (
        <article id="centerContent" className="fq-docs-center">
          {errorBanner}
          <div className="fq-docs-breadcrumb">Getting Started / Overview</div>
          <h1 className="fq-docs-title">Timetable Analyzer MCP API</h1>
          <p className="fq-docs-prose">
            Local-first Model Context Protocol (MCP) server for converting college
            timetable PDFs and images into structured schedules. Connect via
            Streamable HTTP at <code>POST /mcp</code> or call any tool directly at{" "}
            <code>POST /mcp/tools/{"{tool_name}"}</code>.
          </p>

          <div className="fq-docs-overview-list">
            <div className="fq-docs-overview-row">
              <h3>{toolCount > 0 ? `${toolCount} MCP Tools` : "26 MCP Tools"}</h3>
              <p>
                PDF/image upload, crop &amp; concurrent OCR, full-legend
                extraction, free-faculty/room queries, clash audits, and Excel
                export.
              </p>
            </div>
            <div className="fq-docs-overview-row">
              <h3>4 MCP Resources</h3>
              <p>
                <code>timetable://list</code>,{" "}
                <code>timetable://{"{timetable_id}"}</code>,{" "}
                <code>schedule://clashes</code>,{" "}
                <code>schedule://workload</code>.
              </p>
            </div>
            <div className="fq-docs-overview-row">
              <h3>2 MCP Prompts</h3>
              <p>
                <code>audit_campus_schedules</code> and{" "}
                <code>find_proxy_teacher</code>.
              </p>
            </div>
            <div className="fq-docs-overview-row">
              <h3>Authentication &amp; Scopes</h3>
              <p>
                Pass <code>Authorization: Bearer &lt;key&gt;</code>. Keys support{" "}
                <code>read</code>, <code>extract</code>, and <code>approve</code>{" "}
                scopes plus per-key rate limits.
              </p>
            </div>
          </div>

          <ConnectorsBlock
            origin={origin}
            bearerKey={bearerKey}
            selectedConnectorId={selectedConnectorId}
            onSelectConnector={onSelectConnector}
            showInlineReveal={false}
          />
        </article>
      );
    }

    if (currentItem.mode === "connect") {
      return (
        <article id="centerContent" className="fq-docs-center">
          {errorBanner}
          <div className="fq-docs-breadcrumb">
            Getting Started / Connect AI Tools
          </div>
          <h1 className="fq-docs-title">Connect AI Agents &amp; Editors</h1>
          <p className="fq-docs-prose">
            Generate a Bearer key (recommended scope: <code>read</code> for
            read-only assistants or <code>approve</code> for full management),
            then click any app below to load its setup snippet. Verify after
            setup: <code>{activeClient.verify}</code>.
          </p>

          <ConnectorsBlock
            origin={origin}
            bearerKey={bearerKey}
            selectedConnectorId={selectedConnectorId}
            onSelectConnector={onSelectConnector}
            showInlineReveal={true}
          />
        </article>
      );
    }

    return (
      <article id="centerContent" className="fq-docs-center">
        {errorBanner}
        <div className="fq-docs-breadcrumb">MCP Protocol / Resources &amp; Prompts</div>
        <h1 className="fq-docs-title">Resources &amp; Prompts</h1>
        <p className="fq-docs-prose">
          Read resource URIs via JSON-RPC <code>resources/read</code> or load
          workflow prompts via <code>prompts/get</code> on <code>POST /mcp</code>.
        </p>

        <div className="fq-docs-section">
          <h2 className="fq-docs-section-title">4 MCP Resources</h2>
          <div className="fq-docs-param-row">
            <div className="fq-docs-param-head">
              <span className="fq-docs-param-name">timetable://list</span>
            </div>
            <div className="fq-docs-param-desc">
              Saved timetables with crop and verification status.
            </div>
          </div>
          <div className="fq-docs-param-row">
            <div className="fq-docs-param-head">
              <span className="fq-docs-param-name">
                timetable://{"{timetable_id}"}
              </span>
            </div>
            <div className="fq-docs-param-desc">
              Full timetable snapshot, versions, and legend extraction.
            </div>
          </div>
          <div className="fq-docs-param-row">
            <div className="fq-docs-param-head">
              <span className="fq-docs-param-name">schedule://clashes</span>
            </div>
            <div className="fq-docs-param-desc">
              Live faculty clash, room collision, and unmapped slot audit.
            </div>
          </div>
          <div className="fq-docs-param-row">
            <div className="fq-docs-param-head">
              <span className="fq-docs-param-name">schedule://workload</span>
            </div>
            <div className="fq-docs-param-desc">
              Weekly session count and hours per faculty member.
            </div>
          </div>
        </div>

        <div className="fq-docs-section">
          <h2 className="fq-docs-section-title">2 Guided Prompts</h2>
          <div className="fq-docs-param-row">
            <div className="fq-docs-param-head">
              <span className="fq-docs-param-name">audit_campus_schedules</span>
            </div>
            <div className="fq-docs-param-desc">
              Reindexes schedule slots, runs clash audit, and summarizes faculty
              workload.
            </div>
          </div>
          <div className="fq-docs-param-row">
            <div className="fq-docs-param-head">
              <span className="fq-docs-param-name">
                find_proxy_teacher(day, start_time, end_time)
              </span>
            </div>
            <div className="fq-docs-param-desc">
              Looks up free verified faculty and open classrooms for a slot.
            </div>
          </div>
        </div>
      </article>
    );
  }

  const op = currentItem.op;
  const rawSchema = op.requestBody?.content?.["application/json"]?.schema;
  const resolvedSchema = resolveSchema(rawSchema, schemas);
  const props = (resolvedSchema.properties || {}) as Record<string, unknown>;
  const reqSet = new Set(
    Array.isArray(resolvedSchema.required) ? resolvedSchema.required : []
  );
  const paragraphs = (op.description || "")
    .split(/\n\n+/)
    .map((p) => p.trim())
    .filter(Boolean);

  return (
    <article id="centerContent" className="fq-docs-center">
      {errorBanner}
      <div className="fq-docs-breadcrumb">
        {currentItem.group} / {currentItem.title}
      </div>
      <h1 className="fq-docs-title">{op.summary || currentItem.title}</h1>

      <div className="fq-docs-endpoint-line">
        <span
          className={`fq-docs-endpoint-method ${currentItem.method.toLowerCase()}`}
        >
          {currentItem.method}
        </span>
        <span className="fq-docs-endpoint-path">
          {origin}
          {currentItem.path}
        </span>
        <span className="fq-docs-endpoint-scope">
          {currentItem.scope === "public" ? "public" : `scope: ${currentItem.scope}`}
        </span>
      </div>

      {paragraphs.map((para, idx) => (
        <p key={idx} className="fq-docs-prose">
          {renderInlineCodeText(para)}
        </p>
      ))}

      <div className="fq-docs-section">
        <h2 className="fq-docs-section-title">Headers</h2>
        {currentItem.path === "/health" ? (
          <div className="fq-docs-param-row">
            <div className="fq-docs-param-desc">None required.</div>
          </div>
        ) : (
          <div className="fq-docs-param-row">
            <div className="fq-docs-param-head">
              <span className="fq-docs-param-name">Authorization</span>
              <span className="fq-docs-param-meta">string</span>
              <span className="fq-docs-param-req">required</span>
            </div>
            <div className="fq-docs-param-desc">
              <code>Authorization: Bearer timetable_live_...</code>
            </div>
          </div>
        )}
      </div>

      <div className="fq-docs-section">
        <h2 className="fq-docs-section-title">
          {currentItem.method === "GET" ? "Query Parameters" : "Request Body"}
        </h2>

        {Object.keys(props).length === 0 ? (
          <div className="fq-docs-param-row">
            <div className="fq-docs-param-desc">No arguments required.</div>
          </div>
        ) : (
          Object.entries(props).map(([name, rawProp]) => {
            const p = resolveSchema(rawProp, schemas);
            const typeText =
              typeof p.type === "string"
                ? p.type
                : Array.isArray(p.anyOf)
                  ? p.anyOf
                      .map((a) => resolveSchema(a, schemas).type)
                      .filter(Boolean)
                      .join(" | ") || "any"
                  : "any";
            const desc =
              typeof p.description === "string" && p.description
                ? p.description
                : typeof p.title === "string" && p.title
                  ? `${p.title} field.`
                  : "JSON field passed to the tool.";

            return (
              <div key={name} className="fq-docs-param-row">
                <div className="fq-docs-param-head">
                  <span className="fq-docs-param-name">{name}</span>
                  <span className="fq-docs-param-meta">{typeText}</span>
                  {reqSet.has(name) ? (
                    <span className="fq-docs-param-req">required</span>
                  ) : (
                    <span className="fq-docs-param-meta">optional</span>
                  )}
                  {p.default !== undefined ? (
                    <span className="fq-docs-param-meta">
                      default={JSON.stringify(p.default)}
                    </span>
                  ) : null}
                </div>
                <div className="fq-docs-param-desc">{desc}</div>
              </div>
            );
          })
        )}
      </div>
    </article>
  );
}
