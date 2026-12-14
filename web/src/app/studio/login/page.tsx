import type { Metadata } from "next";
import { StudioApp } from "@/features/studio/StudioApp";

export const metadata: Metadata = {
  title: "Sign In — FeelIQ Developer Studio",
  description:
    "Sign in or register for FeelIQ Developer Studio to manage Timetable MCP API keys and usage.",
};

export default function StudioLoginPage() {
  return <StudioApp mode="login" />;
}
