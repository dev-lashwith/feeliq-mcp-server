import type { Metadata } from "next";
import { StudioApp } from "@/features/studio/StudioApp";

export const metadata: Metadata = {
  title: "FeelIQ Studio — Timetable MCP Developer Platform",
  description:
    "Generate scoped timetable_live_ API keys, inspect live MCP telemetry, test read-only tools, and copy AI client configs.",
};

export default function StudioPage() {
  return <StudioApp mode="studio" />;
}
