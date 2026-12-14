"use client";

import React, { useEffect, useState } from "react";
import { Play } from "lucide-react";
import {
  Badge,
  Button,
  Card,
  CodeTerminal,
  Select,
  Textarea,
  useToast,
} from "@feeliq/ui";
import {
  listStudioTimetables,
  runPlaygroundTool,
  type StudioApiKey,
  type StudioTimetable,
} from "./studioClient";

export interface PlaygroundTabProps {
  keys: StudioApiKey[];
}

const PLAYGROUND_TOOLS = [
  "list_timetables",
  "list_documents",
  "check_backend_status",
  "get_timetable",
  "query_timetable_slots",
  "find_free_faculty",
  "find_free_rooms",
  "get_faculty_schedule",
  "get_weekly_workload_audit",
  "detect_schedule_clashes",
] as const;

type PlaygroundToolName = (typeof PLAYGROUND_TOOLS)[number];

const DEFAULT_TOOL_ARGS: Record<PlaygroundToolName, Record<string, unknown>> = {
  list_timetables: {},
  list_documents: {},
  check_backend_status: {},
  get_timetable: { timetable_id: "" },
  query_timetable_slots: { day: "Monday" },
  find_free_faculty: { day: "Tuesday", start_time: "11:00", end_time: "12:00" },
  find_free_rooms: { day: "Tuesday", start_time: "11:00", end_time: "12:00" },
  get_faculty_schedule: { faculty_query: "" },
  get_weekly_workload_audit: { approved_only: false },
  detect_schedule_clashes: { approved_only: false },
};

interface AiClientDefinition {
  id: string;
  label: string;
  location: string;
  language: string;
  verify: string;
  format: (mcpUrl: string, apiKeyPlaceholder: string) => string;
}

const AI_CLIENTS: AiClientDefinition[] = [
  {
    id: "claude-code",
    label: "Claude Code",
    location: "CLI / ~/.claude.json",
    language: "bash",
    verify: "claude mcp list",
    format: (mcpUrl, key) =>
      `claude mcp add --transport http feeliq-timetable "${mcpUrl}" \\\n  --header "Authorization: Bearer ${key}"`,
  },
  {
    id: "claude-desktop",
    label: "Claude Desktop",
    location: "claude_desktop_config.json",
    language: "json",
    verify: "Restart Claude Desktop and check Tools menu",
    format: (mcpUrl, key) =>
      JSON.stringify(
        {
          mcpServers: {
            "feeliq-timetable": {
              command: "npx",
              args: ["-y", "mcp-remote", mcpUrl, "--header", `Authorization:Bearer ${key}`],
            },
          },
        },
        null,
        2
      ),
  },
  {
    id: "gemini-cli",
    label: "Gemini CLI",
    location: "~/.gemini/settings.json",
    language: "json",
    verify: "Run /mcp inside gemini session",
    format: (mcpUrl, key) =>
      JSON.stringify(
        {
          mcpServers: {
            "feeliq-timetable": {
              httpUrl: mcpUrl,
              headers: {
                Authorization: `Bearer ${key}`,
              },
            },
          },
        },
        null,
        2
      ),
  },
  {
    id: "opencode",
    label: "OpenCode",
    location: "opencode.json / opencode.jsonc",
    language: "json",
    verify: "opencode mcp list",
    format: (mcpUrl, key) =>
      JSON.stringify(
        {
          $schema: "https://opencode.ai/config.json",
          mcp: {
            servers: {
              "feeliq-timetable": {
                type: "remote",
                url: mcpUrl,
                enabled: true,
                headers: {
                  Authorization: `Bearer ${key}`,
                },
              },
            },
          },
        },
        null,
        2
      ),
  },
  {
    id: "cursor",
    label: "Cursor",
    location: "~/.cursor/mcp.json",
    language: "json",
    verify: "Cursor Settings > Features > MCP",
    format: (mcpUrl, key) =>
      JSON.stringify(
        {
          mcpServers: {
            "feeliq-timetable": {
              url: mcpUrl,
              headers: {
                Authorization: `Bearer ${key}`,
              },
            },
          },
        },
        null,
        2
      ),
  },
  {
    id: "vscode",
    label: "VS Code",
    location: ".vscode/mcp.json",
    language: "json",
    verify: "Command Palette > MCP: List Servers",
    format: (mcpUrl, key) =>
      JSON.stringify(
        {
          servers: {
            "feeliq-timetable": {
              type: "http",
              url: mcpUrl,
              headers: {
                Authorization: `Bearer ${key}`,
              },
            },
          },
        },
        null,
        2
      ),
  },
  {
    id: "codex",
    label: "Codex CLI",
    location: "~/.codex/config.toml",
    language: "toml",
    verify: "codex mcp list",
    format: (mcpUrl, key) =>
      `[mcp_servers.feeliq-timetable]\nurl = "${mcpUrl}"\nhttp_headers = { "Authorization" = "Bearer ${key}" }`,
  },
  {
    id: "windsurf",
    label: "Windsurf",
    location: "~/.codeium/windsurf/mcp_config.json",
    language: "json",
    verify: "Open Cascade > MCP Servers > Refresh",
    format: (mcpUrl, key) =>
      JSON.stringify(
        {
          mcpServers: {
            "feeliq-timetable": {
              serverUrl: mcpUrl,
              headers: {
                Authorization: `Bearer ${key}`,
              },
            },
          },
        },
        null,
        2
      ),
  },
];

/**
 * Safe read-only MCP tool playground and copyable AI client configuration generator.
 */
export function PlaygroundTab({ keys }: PlaygroundTabProps) {
  const toast = useToast();

  const [toolName, setToolName] = useState<PlaygroundToolName>("list_timetables");
  const [keyId, setKeyId] = useState("");
  const [argsText, setArgsText] = useState("{}");
  const [running, setRunning] = useState(false);
  const [resultMeta, setResultMeta] = useState("Result output will appear below.");
  const [resultJson, setResultJson] = useState("{}");

  const [timetables, setTimetables] = useState<StudioTimetable[]>([]);
  const [selectedClientId, setSelectedClientId] = useState<string>("claude-code");
  const [origin, setOrigin] = useState("https://studio.feeliq.local");

  useEffect(() => {
    if (typeof window !== "undefined") {
      setOrigin(window.location.origin);
    }
    listStudioTimetables()
      .then((res) => setTimetables(res.timetables || []))
      .catch(() => {
        setTimetables([]);
      });
  }, []);

  const activeKeys = keys.filter((k) => k.status === "active");

  const handleToolChange = (nextTool: PlaygroundToolName) => {
    setToolName(nextTool);
    const defaults = { ...DEFAULT_TOOL_ARGS[nextTool] };
    if (nextTool === "get_timetable" && timetables.length > 0) {
      defaults.timetable_id = timetables[0].id;
    }
    setArgsText(JSON.stringify(defaults, null, 2));
  };

  const handleRun = async () => {
    let parsedArgs: Record<string, unknown> = {};
    try {
      const parsed = JSON.parse(argsText || "{}");
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
        parsedArgs = parsed as Record<string, unknown>;
      } else {
        setResultMeta("Arguments JSON must be a JSON object.");
        toast.warn("Invalid arguments", "Arguments JSON must be an object.");
        return;
      }
    } catch {
      setResultMeta("Invalid JSON in Arguments box.");
      toast.warn("Invalid JSON", "Fix JSON syntax in the Arguments box.");
      return;
    }

    setRunning(true);
    setResultMeta(`Running ${toolName}...`);
    try {
      const res = await runPlaygroundTool({
        tool_name: toolName,
        arguments: parsedArgs,
        key_id: keyId || null,
      });
      setResultMeta(`Completed in ${res.duration_ms} ms`);
      setResultJson(JSON.stringify(res.result, null, 2));
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Tool execution failed.";
      setResultMeta(`Error: ${msg}`);
      setResultJson(JSON.stringify({ error: msg }, null, 2));
    } finally {
      setRunning(false);
    }
  };

  const selectedClient =
    AI_CLIENTS.find((c) => c.id === selectedClientId) ?? AI_CLIENTS[0];
  const mcpUrl = `${origin}/mcp`;
  const clientCode = selectedClient.format(mcpUrl, "YOUR_TIMETABLE_LIVE_KEY");

  return (
    <div className="fq-studio-panel-grid">
      <Card
        title="Live MCP Tool Playground"
        actions={<Badge tone="brand">Read Tools</Badge>}
      >
        <div style={{ display: "grid", gap: 14 }}>
          <Select
            label="MCP Tool"
            options={PLAYGROUND_TOOLS.map((t) => ({ value: t, label: t }))}
            value={toolName}
            onChange={(e) => handleToolChange(e.target.value as PlaygroundToolName)}
          />

          {toolName === "get_timetable" && timetables.length > 0 ? (
            <Select
              label="Quick-Fill Saved Timetable"
              options={timetables.map((tt) => ({
                value: tt.id,
                label: `${tt.filename} (p.${tt.page_number} · ${tt.verification_status})`,
              }))}
              onChange={(e) =>
                setArgsText(JSON.stringify({ timetable_id: e.target.value }, null, 2))
              }
            />
          ) : null}

          <Select
            label="Attribute Usage to Key (Optional)"
            options={[
              { value: "", label: "Studio Session (no key debit)" },
              ...activeKeys.map((k) => ({
                value: k.id,
                label: `${k.name} [${k.scope}]`,
              })),
            ]}
            value={keyId}
            onChange={(e) => setKeyId(e.target.value)}
          />

          <Textarea
            label="Arguments JSON"
            mono
            rows={5}
            value={argsText}
            onChange={(e) => setArgsText(e.target.value)}
          />

          <div>
            <Button
              loading={running}
              onClick={handleRun}
              leftIcon={<Play size={14} aria-hidden="true" />}
            >
              Execute Tool
            </Button>
          </div>

          <CodeTerminal
            title={resultMeta}
            language="json"
            code={resultJson}
            maxHeight={340}
          />
        </div>
      </Card>

      <Card title="Connect AI Clients">
        <p style={{ fontSize: 12.5, color: "var(--color-ink-muted)", marginTop: 0, marginBottom: 14 }}>
          Replace <code className="fq-mono">YOUR_TIMETABLE_LIVE_KEY</code> with a key created in
          the API Keys tab.
        </p>

        <div className="fq-studio-client-tabs" role="tablist" aria-label="AI client integrations">
          {AI_CLIENTS.map((client) => {
            const active = client.id === selectedClient.id;
            return (
              <button
                key={client.id}
                type="button"
                role="tab"
                aria-selected={active}
                className={`fq-studio-client-tab ${
                  active ? "fq-studio-client-tab-active" : ""
                }`}
                onClick={() => setSelectedClientId(client.id)}
              >
                {client.label}
              </button>
            );
          })}
        </div>

        <CodeTerminal
          title={selectedClient.location}
          language={selectedClient.language}
          code={clientCode}
          maxHeight={360}
          footer={
            <div style={{ fontSize: 12, color: "#9fb0c7" }}>
              <span style={{ color: "#e6edf3", fontWeight: 600 }}>Verify:</span>{" "}
              <code className="fq-mono">{selectedClient.verify}</code>
            </div>
          }
        />
      </Card>
    </div>
  );
}
