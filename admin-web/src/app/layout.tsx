import type { Metadata } from "next";
import { JetBrains_Mono, Poppins } from "next/font/google";
import { ToastProvider } from "@feeliq/ui";
import "./globals.css";

const poppins = Poppins({
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
  variable: "--font-poppins",
  display: "swap",
});

const jetbrainsMono = JetBrains_Mono({
  subsets: ["latin"],
  weight: ["400", "500", "600"],
  variable: "--font-jetbrains-mono",
  display: "swap",
});

export const metadata: Metadata = {
  title: "FeelIQ Admin — Timetable Control Plane",
  description:
    "Manage FeelIQ API users, scoped MCP API keys, audit logs, uploaded documents, platform controls, and security posture.",
  icons: {
    icon: "/assets/feeliq-emblem.png",
    shortcut: "/assets/feeliq-emblem.png",
    apple: "/assets/feeliq-emblem.png",
  },
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className={`${poppins.variable} ${jetbrainsMono.variable}`}>
      <body>
        <ToastProvider>{children}</ToastProvider>
      </body>
    </html>
  );
}
