import type { Metadata } from "next";
import { McpDocsApp } from "@/features/docs/McpDocsApp";

export const metadata: Metadata = {
  title: "Timetable Analyzer MCP API - OpenAPI",
  description:
    "Interactive OpenAPI documentation, AI client setup snippets, and macOS terminal playground for the FeelIQ Timetable Analyzer MCP server.",
};

export default function McpDocsPage() {
  return <McpDocsApp />;
}
