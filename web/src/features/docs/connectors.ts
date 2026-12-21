export type ConnectorLogoId =
  | "claude-code"
  | "claude"
  | "gemini"
  | "opencode"
  | "cursor"
  | "vscode"
  | "codex"
  | "windsurf";

export interface AiConnector {
  id: string;
  logo: ConnectorLogoId;
  name: string;
  shortLabel: string;
  location: string;
  verify: string;
  deeplink?: (url: string, key: string) => string;
  format: (url: string, key: string) => string;
}

export type ScopeFilter = "all" | "read" | "extract" | "approve";

export interface EndpointSpec {
  method: string;
  path: string;
  sampleBody: Record<string, unknown> | null;
}

export interface DocGuideItem {
  id: string;
  kind: "guide";
  group: string;
  title: string;
  methodLabel: string;
  methodClass: string;
  mode: "overview" | "connect" | "resources";
  noTry?: boolean;
  endpoint: EndpointSpec;
}

export interface DocToolItem {
  id: string;
  kind: "tool";
  group: string;
  title: string;
  methodLabel: string;
  methodClass: string;
  method: string;
  path: string;
  toolName: string;
  scope: "read" | "extract" | "approve" | "public" | "bearer";
  op: {
    summary?: string;
    description?: string;
    requestBody?: {
      content?: {
        "application/json"?: {
          schema?: Record<string, unknown>;
        };
      };
    };
  };
  endpoint: EndpointSpec;
}

export type DocNavItem = DocGuideItem | DocToolItem;

export const AI_CONNECTORS: AiConnector[] = [
  {
    id: "claude-code",
    logo: "claude-code",
    name: "Claude Code",
    shortLabel: "Claude Code",
    location: "CLI / ~/.claude.json",
    verify: "claude mcp list",
    format: (url, key) =>
      `claude mcp add --transport http timetable-analyzer "${url}" \\\n  --header "Authorization: Bearer ${key}"`,
  },
  {
    id: "claude-desktop",
    logo: "claude",
    name: "Claude Desktop",
    shortLabel: "Claude Desktop",
    location: "claude_desktop_config.json (or Settings > Connectors)",
    verify: "Restart Claude Desktop and check Tools menu",
    format: (url, key) =>
      JSON.stringify(
        {
          mcpServers: {
            "timetable-analyzer": {
              command: "npx",
              args: [
                "-y",
                "mcp-remote",
                url,
                "--header",
                `Authorization:Bearer ${key}`,
              ],
            },
          },
        },
        null,
        2
      ),
  },
  {
    id: "gemini-cli",
    logo: "gemini",
    name: "Gemini CLI",
    shortLabel: "Gemini CLI",
    location: "~/.gemini/settings.json",
    verify: "Run /mcp inside gemini session",
    format: (url, key) =>
      JSON.stringify(
        {
          mcpServers: {
            "timetable-analyzer": {
              httpUrl: url,
              headers: { Authorization: `Bearer ${key}` },
            },
          },
        },
        null,
        2
      ),
  },
  {
    id: "opencode",
    logo: "opencode",
    name: "OpenCode",
    shortLabel: "OpenCode",
    location: "opencode.json / opencode.jsonc",
    verify: "opencode mcp list",
    format: (url, key) =>
      JSON.stringify(
        {
          $schema: "https://opencode.ai/config.json",
          mcp: {
            servers: {
              "timetable-analyzer": {
                type: "remote",
                url,
                enabled: true,
                headers: { Authorization: `Bearer ${key}` },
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
    logo: "cursor",
    name: "Cursor",
    shortLabel: "Cursor",
    location: "~/.cursor/mcp.json",
    verify: "Cursor Settings > Features > MCP",
    deeplink: (url, key) => {
      const cfg =
        typeof btoa === "function"
          ? btoa(JSON.stringify({ url, headers: { Authorization: `Bearer ${key}` } }))
          : "";
      return `cursor://anysphere.cursor-deeplink/mcp/install?name=timetable-analyzer&config=${encodeURIComponent(cfg)}`;
    },
    format: (url, key) =>
      JSON.stringify(
        {
          mcpServers: {
            "timetable-analyzer": {
              url,
              headers: { Authorization: `Bearer ${key}` },
            },
          },
        },
        null,
        2
      ),
  },
  {
    id: "vscode",
    logo: "vscode",
    name: "VS Code",
    shortLabel: "VS Code",
    location: ".vscode/mcp.json",
    verify: "Command Palette > MCP: List Servers",
    deeplink: (url, key) => {
      const cfg = JSON.stringify({
        name: "timetable-analyzer",
        type: "http",
        url,
        headers: { Authorization: `Bearer ${key}` },
      });
      return `vscode:mcp/install?${encodeURIComponent(cfg)}`;
    },
    format: (url, key) =>
      JSON.stringify(
        {
          servers: {
            "timetable-analyzer": {
              type: "http",
              url,
              headers: { Authorization: `Bearer ${key}` },
            },
          },
        },
        null,
        2
      ),
  },
  {
    id: "codex",
    logo: "codex",
    name: "Codex CLI",
    shortLabel: "Codex CLI",
    location: "~/.codex/config.toml",
    verify: "codex mcp list",
    format: (url, key) =>
      `[mcp_servers.timetable-analyzer]\nurl = "${url}"\nhttp_headers = { "Authorization" = "Bearer ${key}" }`,
  },
  {
    id: "windsurf",
    logo: "windsurf",
    name: "Windsurf / Other MCP Clients",
    shortLabel: "Windsurf",
    location: "~/.codeium/windsurf/mcp_config.json",
    verify: "Open Cascade > MCP Servers > Refresh",
    format: (url, key) =>
      JSON.stringify(
        {
          mcpServers: {
            "timetable-analyzer": {
              serverUrl: url,
              headers: { Authorization: `Bearer ${key}` },
            },
          },
        },
        null,
        2
      ),
  },
];
