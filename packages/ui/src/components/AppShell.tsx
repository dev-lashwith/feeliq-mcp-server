"use client";

import React, { useEffect, useState } from "react";
import { Menu, PanelLeftClose, PanelLeftOpen } from "lucide-react";
import { Button } from "./Button";
import { Drawer } from "./Drawer";
import {
  DEFAULT_SIDEBAR_MAX_PX,
  DEFAULT_SIDEBAR_MIN_PX,
  DEFAULT_SIDEBAR_WIDTH_PX,
  computeSidebarResize,
} from "./drawerResize.mjs";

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
  /** localStorage key used to persist custom sidebar width/collapse state. */
  sidebarStorageKey?: string;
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
 * Fixed-viewport workspace shell with custom-slidable/collapsible desktop sidebar,
 * responsive mobile drawer, and sticky topbar.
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
  sidebarStorageKey = "feeliq.shell.sidebarState",
  children,
  className = "",
}: AppShellProps) {
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [sidebarWidthPx, setSidebarWidthPx] = useState(DEFAULT_SIDEBAR_WIDTH_PX);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [isResizingSidebar, setIsResizingSidebar] = useState(false);

  // Hydrate saved sidebar width/collapse state without SSR mismatch.
  useEffect(() => {
    if (!sidebarStorageKey || typeof window === "undefined") return;
    try {
      const raw = window.localStorage.getItem(sidebarStorageKey);
      if (!raw) return;
      const parsed = JSON.parse(raw) as { collapsed?: unknown; widthPx?: unknown };
      if (typeof parsed.collapsed === "boolean") {
        setSidebarCollapsed(parsed.collapsed);
      }
      if (typeof parsed.widthPx === "number" && Number.isFinite(parsed.widthPx)) {
        const clamped = computeSidebarResize({
          clientX: Math.max(DEFAULT_SIDEBAR_MIN_PX, parsed.widthPx),
          viewportWidth: window.innerWidth,
        });
        setSidebarWidthPx(clamped.widthPx);
      }
    } catch {
      // Ignore invalid or inaccessible storage.
    }
  }, [sidebarStorageKey]);

  const persistSidebarState = React.useCallback(
    (nextCollapsed: boolean, nextWidthPx: number) => {
      if (!sidebarStorageKey || typeof window === "undefined") return;
      try {
        window.localStorage.setItem(
          sidebarStorageKey,
          JSON.stringify({ collapsed: nextCollapsed, widthPx: nextWidthPx }),
        );
      } catch {
        // Ignore storage errors.
      }
    },
    [sidebarStorageKey],
  );

  // Clamp expanded sidebar width if viewport shrinks.
  useEffect(() => {
    if (sidebarCollapsed || typeof window === "undefined") return;
    const handleViewportResize = () => {
      setSidebarWidthPx((prev) => {
        const clamped = computeSidebarResize({
          clientX: prev,
          viewportWidth: window.innerWidth,
          collapseThreshold: -1,
        });
        return clamped.widthPx;
      });
    };
    window.addEventListener("resize", handleViewportResize);
    return () => window.removeEventListener("resize", handleViewportResize);
  }, [sidebarCollapsed]);

  // Drag-resize tracking for desktop sidebar.
  useEffect(() => {
    if (!isResizingSidebar || typeof window === "undefined") return;
    const prevUserSelect = document.body.style.userSelect;
    const prevCursor = document.body.style.cursor;
    document.body.style.userSelect = "none";
    document.body.style.cursor = "ew-resize";

    const applyPointer = (clientX: number) => {
      const next = computeSidebarResize({
        clientX,
        viewportWidth: window.innerWidth,
      });
      setSidebarCollapsed(next.collapsed);
      if (!next.collapsed) {
        setSidebarWidthPx(next.widthPx);
      }
      return next;
    };

    const handlePointerMove = (event: PointerEvent) => {
      applyPointer(event.clientX);
    };

    const finishDrag = (event?: PointerEvent) => {
      setIsResizingSidebar(false);
      if (event) {
        const finalState = applyPointer(event.clientX);
        persistSidebarState(
          finalState.collapsed,
          finalState.collapsed ? sidebarWidthPx : finalState.widthPx,
        );
      }
    };

    window.addEventListener("pointermove", handlePointerMove);
    window.addEventListener("pointerup", finishDrag);
    window.addEventListener("pointercancel", finishDrag);

    return () => {
      document.body.style.userSelect = prevUserSelect;
      document.body.style.cursor = prevCursor;
      window.removeEventListener("pointermove", handlePointerMove);
      window.removeEventListener("pointerup", finishDrag);
      window.removeEventListener("pointercancel", finishDrag);
    };
  }, [isResizingSidebar, persistSidebarState, sidebarWidthPx]);

  const handleSelect = (id: string) => {
    onSelectNav(id);
    setMobileNavOpen(false);
  };

  const toggleSidebarCollapsed = () => {
    setSidebarCollapsed((prev) => {
      const next = !prev;
      const restoredWidth =
        !next && sidebarWidthPx < DEFAULT_SIDEBAR_MIN_PX
          ? DEFAULT_SIDEBAR_WIDTH_PX
          : sidebarWidthPx;
      if (!next) {
        setSidebarWidthPx(restoredWidth);
      }
      persistSidebarState(next, restoredWidth);
      return next;
    });
  };

  const handleSidebarKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
    if (typeof window === "undefined") return;
    const step = event.shiftKey ? 64 : 24;
    if (event.key === "ArrowRight") {
      event.preventDefault();
      const base = sidebarCollapsed ? DEFAULT_SIDEBAR_MIN_PX : sidebarWidthPx + step;
      const next = computeSidebarResize({
        clientX: base,
        viewportWidth: window.innerWidth,
        collapseThreshold: -1,
      });
      setSidebarCollapsed(false);
      setSidebarWidthPx(next.widthPx);
      persistSidebarState(false, next.widthPx);
    } else if (event.key === "ArrowLeft") {
      event.preventDefault();
      if (sidebarCollapsed) return;
      const next = computeSidebarResize({
        clientX: sidebarWidthPx - step,
        viewportWidth: window.innerWidth,
      });
      setSidebarCollapsed(next.collapsed);
      if (!next.collapsed) {
        setSidebarWidthPx(next.widthPx);
      }
      persistSidebarState(next.collapsed, next.collapsed ? sidebarWidthPx : next.widthPx);
    } else if (event.key === "Home") {
      event.preventDefault();
      setSidebarCollapsed(true);
      persistSidebarState(true, sidebarWidthPx);
    } else if (event.key === "End") {
      event.preventDefault();
      setSidebarCollapsed(false);
      setSidebarWidthPx(DEFAULT_SIDEBAR_WIDTH_PX);
      persistSidebarState(false, DEFAULT_SIDEBAR_WIDTH_PX);
    }
  };

  const effectiveSidebarWidth = sidebarCollapsed ? "0px" : `${sidebarWidthPx}px`;

  return (
    <div
      style={{ "--fq-sidebar-width": effectiveSidebarWidth } as React.CSSProperties}
      className={`fq-shell ${sidebarCollapsed ? "fq-shell-collapsed" : ""} ${
        isResizingSidebar ? "fq-shell-resizing" : ""
      } ${className}`.trim()}
    >
      <aside className="fq-shell-sidebar" aria-hidden={sidebarCollapsed || undefined}>
        <div className="fq-shell-brand">
          <div className="fq-shell-brand-inner">{brand}</div>
          <Button
            variant="ghost"
            size="sm"
            className="fq-shell-collapse-btn"
            onClick={toggleSidebarCollapsed}
            aria-label="Slide sidebar full left"
            title="Slide sidebar full left"
          >
            <PanelLeftClose size={15} aria-hidden="true" />
          </Button>
        </div>
        <SidebarNav navGroups={navGroups} activeNavId={activeNavId} onSelect={handleSelect} />
        {sidebarFooter ? <div className="fq-shell-sidebar-foot">{sidebarFooter}</div> : null}
        <div
          role="separator"
          tabIndex={0}
          aria-orientation="vertical"
          aria-label="Slide edge to resize or collapse sidebar"
          aria-valuemin={0}
          aria-valuemax={DEFAULT_SIDEBAR_MAX_PX}
          aria-valuenow={sidebarCollapsed ? 0 : sidebarWidthPx}
          title="Drag left or right to resize sidebar (drag to left edge or double-click to hide)"
          className={`fq-shell-sidebar-resizer ${isResizingSidebar ? "is-active" : ""}`.trim()}
          onPointerDown={(event) => {
            event.preventDefault();
            event.stopPropagation();
            setIsResizingSidebar(true);
          }}
          onDoubleClick={(event) => {
            event.preventDefault();
            toggleSidebarCollapsed();
          }}
          onKeyDown={handleSidebarKeyDown}
        >
          <span className="fq-shell-sidebar-grip" aria-hidden="true" />
        </div>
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
            {sidebarCollapsed ? (
              <Button
                variant="ghost"
                size="sm"
                className="fq-shell-desktop-expand"
                onClick={toggleSidebarCollapsed}
                aria-label="Expand sidebar"
                title="Show sidebar"
              >
                <PanelLeftOpen size={17} aria-hidden="true" />
              </Button>
            ) : null}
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
        resizable
        minWidth={220}
        storageKey="feeliq.shell.mobileSidebarWidth"
        title={brand}
        footer={sidebarFooter}
      >
        <SidebarNav navGroups={navGroups} activeNavId={activeNavId} onSelect={handleSelect} />
      </Drawer>
    </div>
  );
}
