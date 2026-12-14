import type { Metadata } from "next";
import { AdminConsoleApp } from "@/features/admin/AdminConsoleApp";

export const metadata: Metadata = {
  title: "FeelIQ Admin — Timetable Control Plane",
  description:
    "Manage FeelIQ API users, scoped MCP API keys, audit logs, uploaded documents, platform controls, and security posture.",
};

export default function AdminPage() {
  return <AdminConsoleApp />;
}
