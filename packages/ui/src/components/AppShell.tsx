"use client";

import React, { useState } from "react";
import { Menu } from "lucide-react";
import { Button } from "./Button";
import { Drawer } from "./Drawer";

export interface AppShellNavItem {
  id: string;
  label: string;
  icon?: React.ReactNode;
  badge?: string | number;
  disabled?: boolean;
}

export interface AppShellNavGroup {
  label?: string;
  items: AppShellNavItem[];
}

export interface AppShellProps {
  brand: React.ReactNode;
  navGroups: AppShellNavGroup[];
  activeNavId: string;
  onSelectNav: (id: string) => void;
  sidebarFooter?: React.ReactNode;
  topbarTitle?: React.ReactNode;
  topbarSearch?: React.ReactNode;
  topbarActions?: React.ReactNode;
  announcementBanner?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
}

function SidebarNav({
  navGroups,
  activeNavId,
  onSelect,
}: {
  navGroups: AppShellNavGroup[];
  activeNavId: string;
  onSelect: (id: string) => void;
}) {
  return (
    <nav aria-label="Primary navigation" style={{ display: "grid", gap: 14 }}>
      {navGroups.map((group, groupIndex) => (
        <div key={group.label ?? groupIndex}>
          {group.label ? <div className="fq-shell-nav-group-label">{group.label}</div> : null}
          <div className="fq-shell-nav-list">
            {group.items.map((item) => {
              const isActive = item.id === activeNavId;
              return (
                <button
                  key={item.id}
                  type="button"
                  disabled={item.disabled}
                  aria-current={isActive ? "page" : undefined}
                  onClick={() => onSelect(item.id)}
                  className={`fq-shell-nav-item ${isActive ? "fq-shell-nav-item-active" : ""}`.trim()}
                >
                  {item.icon}
                  <span>{item.label}</span>
                  {item.badge !== undefined && item.badge !== "" ? (
                    <span className="fq-shell-nav-badge">{item.badge}</span>
                  ) : null}
                </button>
              );
            })}
          </div>
        </div>
      ))}
    </nav>
  );
}

/**
 * Fixed-viewport workspace shell with desktop sidebar, responsive mobile drawer, and sticky topbar.
 */
export function AppShell({
  brand,
  navGroups,
  activeNavId,
  onSelectNav,
  sidebarFooter,
  topbarTitle,
  topbarSearch,
  topbarActions,
  announcementBanner,
  children,
  className = "",
}: AppShellProps) {
  const [mobileNavOpen, setMobileNavOpen] = useState(false);

  const handleSelect = (id: string) => {
    onSelectNav(id);
    setMobileNavOpen(false);
  };

  return (
    <div className={`fq-shell ${className}`.trim()}>
      <aside className="fq-shell-sidebar">
        <div className="fq-shell-brand">{brand}</div>
        <SidebarNav navGroups={navGroups} activeNavId={activeNavId} onSelect={handleSelect} />
        {sidebarFooter ? <div className="fq-shell-sidebar-foot">{sidebarFooter}</div> : null}
      </aside>

      <div className="fq-shell-main">
        {announcementBanner}
        <header className="fq-shell-topbar">
          <div className="fq-shell-topbar-left">
            <Button
              variant="ghost"
              size="sm"
              className="fq-shell-mobile-trigger"
              onClick={() => setMobileNavOpen(true)}
              aria-label="Open navigation menu"
            >
              <Menu size={18} aria-hidden="true" />
            </Button>
            {topbarTitle ? <div style={{ fontWeight: 600, fontSize: 13.5 }}>{topbarTitle}</div> : null}
            {topbarSearch ? <div style={{ flex: 1, maxWidth: 380 }}>{topbarSearch}</div> : null}
          </div>
          {topbarActions ? (
            <div style={{ display: "inline-flex", alignItems: "center", gap: 10 }}>{topbarActions}</div>
          ) : null}
        </header>

        <main className="fq-shell-content">{children}</main>
      </div>

      <Drawer
        open={mobileNavOpen}
        onClose={() => setMobileNavOpen(false)}
        side="left"
        width={280}
        title={brand}
        footer={sidebarFooter}
      >
        <SidebarNav navGroups={navGroups} activeNavId={activeNavId} onSelect={handleSelect} />
      </Drawer>
    </div>
  );
}
