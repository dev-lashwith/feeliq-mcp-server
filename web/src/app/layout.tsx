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
  title: "FeelIQ — AI Timetable Intelligence & MCP Platform",
  description:
    "Upload college timetables, detect structured grids, inspect faculty availability, and connect AI assistants over MCP.",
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
