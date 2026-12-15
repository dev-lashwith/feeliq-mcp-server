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

/**
 * Safe read-only MCP tool playground.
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

  useEffect(() => {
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

  return (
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
  );
}
