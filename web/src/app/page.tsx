import type { Metadata } from "next";
import "../features/landing/landing.css";
import { LandingNav } from "@/features/landing/LandingNav";
import { HeroSection } from "@/features/landing/HeroSection";
import { CapabilitiesSection } from "@/features/landing/CapabilitiesSection";
import { McpEngineSection } from "@/features/landing/McpEngineSection";
import { IntegrationsSection } from "@/features/landing/IntegrationsSection";
import { SecurityAndCta } from "@/features/landing/SecurityAndCta";

export const metadata: Metadata = {
  title:
    "Timetable Analyzer — AI + MCP College Schedule Intelligence | FeelIQ Technologies",
  description:
    "Upload your entire master college timetable PDF once. FeelIQ Technologies' AI-powered MCP server parses all semesters, classes, subjects, and faculty slots so you can instantly see who is free.",
};

export default function HomePage() {
  return (
    <div className="fq-landing min-h-screen">
      <LandingNav />
      <main>
        <HeroSection />
        <CapabilitiesSection />
        <McpEngineSection />
        <IntegrationsSection />
        <SecurityAndCta />
      </main>
    </div>
  );
}
