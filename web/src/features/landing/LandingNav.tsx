"use client";

import React from "react";
import Link from "next/link";
import { Menu } from "lucide-react";
import { Button, Drawer } from "@feeliq/ui";

export interface NavItem {
  label: string;
  href: string;
}

const DEFAULT_NAV_ITEMS: NavItem[] = [
  { label: "Product", href: "#product" },
  { label: "MCP Server", href: "#mcp-engine" },
  { label: "Security", href: "#security" },
];

export interface LandingNavProps {
  items?: NavItem[];
}

/**
 * Sticky frosted top navigation bar for the FeelIQ landing page,
 * with a responsive `@feeliq/ui` Drawer for mobile viewports.
 */
export function LandingNav({ items = DEFAULT_NAV_ITEMS }: LandingNavProps) {
  const [stuck, setStuck] = React.useState(false);
  const [drawerOpen, setDrawerOpen] = React.useState(false);

  React.useEffect(() => {
    let frame = 0;
    const onScroll = () => {
      if (frame) return;
      frame = window.requestAnimationFrame(() => {
        frame = 0;
        const scrollY = window.scrollY;
        setStuck((wasStuck) => (wasStuck ? scrollY > 12 : scrollY > 36));
      });
    };
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      window.cancelAnimationFrame(frame);
      window.removeEventListener("scroll", onScroll);
    };
  }, []);

  const closeDrawer = () => setDrawerOpen(false);

  return (
    <>
      <header
        className="fixed inset-x-0 top-0 z-50 isolate h-[68px] lg:h-[80px]"
        data-stuck={stuck ? "true" : undefined}
      >
        <div
          aria-hidden="true"
          className={`fq-nav-glass pointer-events-none absolute inset-0 border-b border-[var(--fq-landing-line)] transition-opacity duration-200 ${
            stuck ? "opacity-100" : "opacity-0"
          }`}
        />
        <div className="relative mx-auto flex h-full max-w-[var(--fq-landing-page)] items-center justify-between px-[var(--fq-landing-gutter)] lg:px-8">
          <div className="flex items-center gap-6 lg:gap-8">
            <Link
              href="#top"
              className="inline-flex items-center gap-2.5"
              aria-label="FeelIQ Technologies — Timetable Analyzer"
            >
              <img
                src="/assets/feeliq-logo.png"
                alt="FeelIQ Technologies"
                className="h-9 w-auto lg:h-10"
              />
            </Link>

            <span
              className="hidden h-[22px] w-px bg-[var(--fq-landing-line-strong)] lg:inline-block"
              aria-hidden="true"
            />

            <div className="hidden items-center gap-1.5 text-[13px] font-semibold text-ink lg:inline-flex">
              <span>Timetable Analyzer</span>
              <span className="rounded-full border border-[#004aad]/22 bg-brand-soft px-2 py-0.5 font-mono text-[10.5px] font-semibold text-brand">
                MCP
              </span>
            </div>

            <nav className="hidden items-center gap-6 lg:flex" aria-label="Primary">
              {items.map((item) => (
                <a
                  key={item.href}
                  href={item.href}
                  className="fq-nav-link py-1.5 text-[13.5px] font-medium text-ink transition-colors hover:text-brand"
                >
                  {item.label}
                </a>
              ))}
            </nav>
          </div>

          <div className="flex items-center gap-2.5">
            <Link
              href="/studio"
              className="fq-pill-btn hidden h-[38px] border border-[#004aad]/16 bg-brand-soft px-[18px] text-[13px] text-brand hover:bg-brand hover:text-white sm:inline-flex"
            >
              Open Studio
            </Link>
            <a
              href="/mcp/docs"
              target="_blank"
              rel="noopener noreferrer"
              className="fq-pill-btn hidden h-[38px] bg-brand px-[18px] text-[13px] text-white hover:bg-brand-hover sm:inline-flex"
            >
              MCP-API Docs
            </a>

            <div className="lg:hidden">
              <Button
                variant="secondary"
                size="sm"
                className="fq-icon-btn fq-icon-btn-lg"
                aria-label="Open navigation menu"
                aria-expanded={drawerOpen}
                onClick={() => setDrawerOpen(true)}
              >
                <Menu size={18} aria-hidden="true" />
              </Button>
            </div>
          </div>
        </div>
      </header>

      <Drawer
        open={drawerOpen}
        onClose={closeDrawer}
        side="right"
        width={320}
        title={
          <span className="inline-flex items-center gap-2">
            <img
              src="/assets/feeliq-emblem.png"
              alt=""
              className="h-6 w-6 object-contain"
              aria-hidden="true"
            />
            <span>Timetable Analyzer</span>
            <span className="rounded-full border border-[#004aad]/22 bg-brand-soft px-2 py-0.5 font-mono text-[10px] font-semibold text-brand">
              MCP
            </span>
          </span>
        }
        footer={
          <div className="flex w-full flex-col gap-2.5">
            <Link
              href="/studio"
              onClick={closeDrawer}
              className="fq-pill-btn h-11 w-full border border-[#004aad]/16 bg-brand-soft px-5 text-[14px] text-brand hover:bg-brand hover:text-white"
            >
              Open Studio
            </Link>
            <a
              href="/mcp/docs"
              target="_blank"
              rel="noopener noreferrer"
              onClick={closeDrawer}
              className="fq-pill-btn h-11 w-full bg-brand px-5 text-[14px] text-white hover:bg-brand-hover"
            >
              MCP-API Docs
            </a>
          </div>
        }
      >
        <nav aria-label="Mobile Primary">
          <ul className="flex flex-col gap-1">
            {items.map((item) => (
              <li key={item.href}>
                <a
                  href={item.href}
                  onClick={closeDrawer}
                  className="flex min-h-[46px] items-center rounded-xl px-3 text-[17px] font-semibold text-ink transition-colors hover:bg-brand-soft hover:text-brand"
                >
                  {item.label}
                </a>
              </li>
            ))}
          </ul>
        </nav>
      </Drawer>
    </>
  );
}
