"use client";

import React from "react";
import { Button } from "@feeliq/ui";
import { LottiePlayer } from "./LottiePlayer";

export const MCP_FACULTY_LOTTIE =
  "https://lottie.host/79476d55-d454-405e-be44-b6258ddf22fc/nwiu1BNJIK.lottie";
export const MCP_PROXY_LOTTIE =
  "https://lottie.host/2cc9281a-31a2-4836-bb7a-e0b8db8b6fe5/D5KTJxUtC0.lottie";

export interface McpPromptPreset {
  id: string;
  pill: string;
  toolName: string;
  requestSummary: string;
  latency: string;
  outputJson: string;
}

export const MCP_PROMPT_PRESETS: McpPromptPreset[] = [
  {
    id: "free-faculty",
    pill: "Who is free Tue 11:15 AM?",
    toolName: "get_free_faculty",
    requestSummary: '{ "day": "Tuesday", "slot": "11:15-12:10", "dept": "CSE" }',
    latency: "14 ms",
    outputJson: `{
  "day": "Tuesday",
  "slot": "11:15 - 12:10",
  "free_count": 3,
  "faculty": [
    { "name": "Dr. Ananya Rao", "initials": "AR", "free_hours_ahead": 2 },
    { "name": "Prof. Karthik M.", "initials": "KM", "free_hours_ahead": 1 },
    { "name": "Prof. Sneha Nair", "initials": "SN", "free_hours_ahead": 2 }
  ]
}`,
  },
  {
    id: "free-labs",
    pill: "Open 2-hr lab Wed 2 PM",
    toolName: "find_available_rooms",
    requestSummary:
      '{ "day": "Wednesday", "start": "14:00", "duration_min": 120, "type": "LAB" }',
    latency: "19 ms",
    outputJson: `{
  "day": "Wednesday",
  "window": "14:00 - 16:00",
  "available_labs": [
    { "room": "Lab-302", "capacity": 60, "batches_clear": ["B1", "B2"] },
    { "room": "CS-Lab-2", "capacity": 40, "batches_clear": ["B1", "B2"] }
  ],
  "clashes_detected": 0
}`,
  },
  {
    id: "faculty-load",
    pill: "Audit Prof. Karthik's load",
    toolName: "get_faculty_workload",
    requestSummary: '{ "faculty": "Prof. Karthik M.", "include_labs": true }',
    latency: "11 ms",
    outputJson: `{
  "faculty": "Prof. Karthik M.",
  "weekly_hours": 16,
  "semesters": ["3rd Sem ISE", "5th Sem CSE", "7th Sem Project Lab"],
  "back_to_back_block_jumps": 0,
  "aicte_compliant": true
}`,
  },
  {
    id: "proxy-match",
    pill: "Suggest OS proxy for 5B",
    toolName: "suggest_substitute",
    requestSummary:
      '{ "semester": "5B", "subject_code": "21CS52", "day": "Tuesday", "slot": "11:15" }',
    latency: "16 ms",
    outputJson: `{
  "target_class": "5th Sem CSE-B · Room LH-304",
  "recommended_proxy": {
    "name": "Dr. Ananya Rao",
    "match_reason": "Teaches Operating Systems · Free 11:15 - 13:10",
    "next_class": "14:00 · 3rd Sem CSE-A (LH-201)"
  }
}`,
  },
];

export interface McpEngineSectionProps {
  presets?: McpPromptPreset[];
}

/**
 * Band 5: AI + MCP Engine workflow section with interactive prompt pills
 * switching live MCP tool outputs and two workflow Lottie cards.
 */
export function McpEngineSection({
  presets = MCP_PROMPT_PRESETS,
}: McpEngineSectionProps) {
  const [selectedId, setSelectedId] = React.useState(presets[0]?.id ?? "");
  const activePreset =
    presets.find((preset) => preset.id === selectedId) ?? presets[0];

  return (
    <div id="mcp-engine" className="fq-band-container">
      <section aria-labelledby="dtw-title">
        <div className="grid grid-cols-1 items-start gap-3.5 lg:grid-cols-2 lg:gap-8">
          <h2
            id="dtw-title"
            className="text-[clamp(30px,3.6vw,46px)] font-bold leading-[1.1] tracking-[-0.025em] text-ink"
          >
            AI parses the PDF,
            <br />
            MCP serves the answers.
          </h2>
          <p className="pt-1.5 text-[clamp(15.5px,1.3vw,17.5px)] leading-[1.6] text-[var(--fq-landing-ink-muted)]">
            Built with FeelIQ Technologies’ AI-Driven Innovation standards. Drop
            your university&apos;s official timetable PDF and our pipeline
            converts complex visual grids into live, queryable MCP tools.
          </p>
        </div>

        {/* Interactive Prompt Pills -> Live MCP Output */}
        {activePreset ? (
          <div className="mt-9 rounded-[24px] border border-border bg-white p-6 shadow-[0_10px_28px_-14px_rgba(0,74,173,0.12)] sm:p-8">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="text-[12.5px] font-semibold uppercase tracking-[0.06em] text-brand">
                Live MCP Query Preview
              </div>
              <span className="rounded-full bg-brand-soft px-3 py-1 font-mono text-[11px] font-semibold text-brand">
                {activePreset.toolName} · {activePreset.latency}
              </span>
            </div>

            <div
              className="mt-4 flex flex-wrap gap-2"
              role="tablist"
              aria-label="Sample MCP timetable prompts"
            >
              {presets.map((preset) => {
                const isActive = preset.id === activePreset.id;
                return (
                  <Button
                    key={preset.id}
                    variant={isActive ? "primary" : "soft"}
                    size="sm"
                    role="tab"
                    aria-selected={isActive}
                    onClick={() => setSelectedId(preset.id)}
                    className="rounded-full"
                  >
                    {preset.pill}
                  </Button>
                );
              })}
            </div>

            <div className="mt-5 grid grid-cols-1 gap-4 lg:grid-cols-[0.9fr_1.1fr]">
              <div className="rounded-2xl border border-border bg-subtle p-4">
                <div className="font-mono text-[11px] font-semibold uppercase tracking-[0.06em] text-ink-muted">
                  MCP Tool Call
                </div>
                <div className="mt-2 font-mono text-[13px] font-semibold text-brand">
                  feeliq_mcp.{activePreset.toolName}
                </div>
                <pre className="mt-2 overflow-x-auto whitespace-pre-wrap break-words font-mono text-[12px] leading-[1.55] text-ink">
                  {activePreset.requestSummary}
                </pre>
              </div>

              <div className="rounded-2xl bg-ink p-4 text-white">
                <div className="flex items-center justify-between font-mono text-[11px] text-white/60">
                  <span>MCP JSON Response</span>
                  <span className="text-accent">200 OK</span>
                </div>
                <pre className="mt-2 overflow-x-auto font-mono text-[11.5px] leading-[1.55] text-[#e6edf3]">
                  {activePreset.outputJson}
                </pre>
              </div>
            </div>
          </div>
        ) : null}

        {/* 3-Card Feature Stack */}
        <div className="mt-8 flex flex-col gap-6">
          {/* Card 1 */}
          <article className="grid grid-cols-1 items-center gap-7 rounded-[24px] border border-border bg-surface px-6 py-8 lg:grid-cols-[0.9fr_1.1fr] lg:gap-10 lg:px-12 lg:py-11">
            <div>
              <h3 className="text-[clamp(24px,2.6vw,34px)] font-bold leading-[1.15] tracking-[-0.02em] text-ink">
                Parses complex merged PDFs.
              </h3>
              <p className="mt-3.5 text-[16px] leading-[1.6] text-[var(--fq-landing-ink-muted)]">
                University timetables use multi-row merged lab cells, diagonal
                split slots, and abbreviated faculty codes. Our vision-assisted
                parser resolves every cell into normalized structured entities
                automatically.
              </p>
            </div>
            <div className="rounded-[18px] border border-border bg-white px-[18px] py-4 shadow-[0_10px_26px_-12px_rgba(6,6,6,0.08)]">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <span className="font-mono text-[11.5px] font-semibold text-[var(--fq-landing-ink-muted)]">
                  PDF TABLE → MCP GRAPH NODE
                </span>
                <span className="inline-flex h-[23px] items-center rounded-full bg-brand px-2.5 text-[11px] font-semibold text-white">
                  99.8% Cell Accuracy
                </span>
              </div>
              <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                <div className="rounded-xl border border-dashed border-brand bg-surface p-3 font-mono text-[11.5px]">
                  <div className="font-bold text-brand">
                    [RAW CELL: 5TH SEM B]
                  </div>
                  <div className="mt-1">TUE 11:15–12:10</div>
                  <div>21CS52 · DBMS (LH-304)</div>
                  <div>Fac: Dr. A. Rao [AR]</div>
                </div>
                <div className="rounded-xl bg-ink p-3 font-mono text-[11px] leading-[1.45] text-white">
                  <div className="text-accent">{"{"}</div>
                  <div className="pl-2.5">
                    &quot;sem&quot;: &quot;5B&quot;, &quot;slot&quot;:
                    &quot;TUE_P3&quot;,
                  </div>
                  <div className="pl-2.5">
                    &quot;faculty&quot;: &quot;Dr. Ananya Rao&quot;,
                  </div>
                  <div className="pl-2.5">
                    &quot;status&quot;:{" "}
                    <span className="text-accent">&quot;OCCUPIED&quot;</span>
                  </div>
                  <div className="text-accent">{"}"}</div>
                </div>
              </div>
            </div>
          </article>

          {/* Card 2 */}
          <article className="grid grid-cols-1 items-center gap-7 rounded-[24px] border border-border bg-surface px-6 py-8 lg:grid-cols-[0.9fr_1.1fr] lg:gap-10 lg:px-12 lg:py-11">
            <div>
              <h3 className="text-[clamp(24px,2.6vw,34px)] font-bold leading-[1.15] tracking-[-0.02em] text-ink">
                Maps every faculty across all semesters.
              </h3>
              <p className="mt-3.5 text-[16px] leading-[1.6] text-[var(--fq-landing-ink-muted)]">
                One professor often teaches 3rd Sem Theory, 5th Sem Elective,
                and 7th Sem Lab Batches. The MCP server stitches their complete
                weekly timeline across every page before declaring any period
                free.
              </p>
            </div>
            <div className="grid place-items-center" aria-hidden="true">
              <LottiePlayer
                src={MCP_FACULTY_LOTTIE}
                style={{ width: 300, maxWidth: "100%", height: 300 }}
              />
            </div>
          </article>

          {/* Card 3 */}
          <article className="grid grid-cols-1 items-center gap-7 rounded-[24px] border border-border bg-surface px-6 py-8 lg:grid-cols-[0.9fr_1.1fr] lg:gap-10 lg:px-12 lg:py-11">
            <div>
              <h3 className="text-[clamp(24px,2.6vw,34px)] font-bold leading-[1.15] tracking-[-0.02em] text-ink">
                Finds and assigns substitutes in seconds.
              </h3>
              <p className="mt-3.5 text-[16px] leading-[1.6] text-[var(--fq-landing-ink-muted)]">
                When a faculty member takes sudden leave, ask MCP who is free
                and qualified for that subject. Review their next scheduled
                class and assign the proxy in one click.
              </p>
            </div>
            <div className="grid place-items-center" aria-hidden="true">
              <LottiePlayer
                src={MCP_PROXY_LOTTIE}
                style={{ width: 300, maxWidth: "100%", height: 300 }}
              />
            </div>
          </article>
        </div>
      </section>
    </div>
  );
}
