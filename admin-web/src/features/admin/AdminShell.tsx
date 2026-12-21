"use client";

import React, { useEffect, useState } from "react";
import {
  Bell,
  LogOut,
  Menu,
  PanelLeftOpen,
  RefreshCw,
  Search,
  Settings,
  X,
} from "lucide-react";
import {
  Button,
  Drawer,
  Input,
  computeSidebarResize,
} from "@feeliq/ui";

export interface AdminNavItem {
  id: string;
  label: string;
  icon: React.ReactNode;
  showInTopTabs?: boolean;
}

export interface AdminShellProps {
  items: AdminNavItem[];
  activeId: string;
  onSelect: (id: string) => void;
  title: React.ReactNode;
  subtitle?: React.ReactNode;
  adminName: string;
  adminEmail?: string;
  searchValue: string;
  onSearchChange: (value: string) => void;
  searchInputRef?: React.RefObject<HTMLInputElement | null>;
  refreshing?: boolean;
  onRefresh: () => void;
  hasAlert?: boolean;
  onOpenAlerts: () => void;
  onOpenProfile: () => void;
  onSignOut: () => void;
  children: React.ReactNode;
}

const RAIL_DEFAULT_WIDTH = 82;
const RAIL_MIN_WIDTH = 72;
const RAIL_EXPANDED_THRESHOLD = 148;
const RAIL_MAX_WIDTH = 280;
const RAIL_COLLAPSE_THRESHOLD = 36;
const SIDEBAR_STORAGE_KEY = "feeliq.admin.railState";

function initialsFrom(name: string, email?: string): string {
  const source = (name || email || "A").trim();
  const parts = source.split(/[\s._-]+/).filter(Boolean);
  if (parts.length >= 2) {
    return `${parts[0][0]}${parts[1][0]}`.toUpperCase();
  }
  return source.slice(0, 2).toUpperCase();
}

/**
 * Frosted FeelIQ Admin layout matching the clean icon rail + pill topbar design
 * while keeping the sidebar custom-slidable from compact rail to expanded or hidden full-left.
 */
export function AdminShell({
  items,
  activeId,
  onSelect,
  title,
  subtitle,
  adminName,
  adminEmail,
  searchValue,
  onSearchChange,
  searchInputRef,
  refreshing = false,
  onRefresh,
  hasAlert = false,
  onOpenAlerts,
  onOpenProfile,
  onSignOut,
  children,
}: AdminShellProps) {
  const [mobileOpen, setMobileOpen] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const [sidebarWidth, setSidebarWidth] = useState(RAIL_DEFAULT_WIDTH);
  const [collapsed, setCollapsed] = useState(false);
  const [resizing, setResizing] = useState(false);

  useEffect(() => {
    if (typeof window === "undefined") return;
    try {
      const raw = window.localStorage.getItem(SIDEBAR_STORAGE_KEY);
      if (!raw) return;
      const parsed = JSON.parse(raw) as { collapsed?: unknown; width?: unknown };
      if (typeof parsed.collapsed === "boolean") setCollapsed(parsed.collapsed);
      if (typeof parsed.width === "number" && Number.isFinite(parsed.width)) {
        const clamped = computeSidebarResize({
          clientX: Math.max(RAIL_MIN_WIDTH, parsed.width),
          viewportWidth: window.innerWidth,
          minWidth: RAIL_MIN_WIDTH,
          maxWidth: RAIL_MAX_WIDTH,
          collapseThreshold: RAIL_COLLAPSE_THRESHOLD,
        });
        if (!clamped.collapsed) setSidebarWidth(clamped.widthPx);
      }
    } catch {
      // Ignore invalid stored layout state.
    }
  }, []);

  const persist = React.useCallback((nextCollapsed: boolean, nextWidth: number) => {
    if (typeof window === "undefined") return;
    try {
      window.localStorage.setItem(
        SIDEBAR_STORAGE_KEY,
        JSON.stringify({ collapsed: nextCollapsed, width: nextWidth })
      );
    } catch {
      // Ignore storage access errors.
    }
  }, []);

  useEffect(() => {
    if (!resizing || typeof window === "undefined") return;
    const prevSelect = document.body.style.userSelect;
    const prevCursor = document.body.style.cursor;
    document.body.style.userSelect = "none";
    document.body.style.cursor = "ew-resize";

    const applyX = (clientX: number) => {
      const next = computeSidebarResize({
        clientX,
        viewportWidth: window.innerWidth,
        minWidth: RAIL_MIN_WIDTH,
        maxWidth: RAIL_MAX_WIDTH,
        collapseThreshold: RAIL_COLLAPSE_THRESHOLD,
      });
      setCollapsed(next.collapsed);
      if (!next.collapsed) setSidebarWidth(next.widthPx);
      return next;
    };

    const onMove = (e: PointerEvent) => applyX(e.clientX);
    const onUp = (e?: PointerEvent) => {
      setResizing(false);
      if (e) {
        const res = applyX(e.clientX);
        persist(res.collapsed, res.collapsed ? sidebarWidth : res.widthPx);
      }
    };

    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
    return () => {
      document.body.style.userSelect = prevSelect;
      document.body.style.cursor = prevCursor;
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
    };
  }, [resizing, persist, sidebarWidth]);

  useEffect(() => {
    if (searchValue.trim().length > 0) setSearchOpen(true);
  }, [searchValue]);

  const showLabels = !collapsed && sidebarWidth >= RAIL_EXPANDED_THRESHOLD;
  const effectiveWidth = collapsed ? "0px" : `${sidebarWidth}px`;
  const mainItems = items.filter((item) => item.id !== "settings");
  const topTabItems = items.filter((item) => item.showInTopTabs);
  const initials = initialsFrom(adminName, adminEmail);

  const toggleCollapseOrDefault = () => {
    if (collapsed) {
      setCollapsed(false);
      persist(false, sidebarWidth);
    } else {
      setCollapsed(true);
      persist(true, sidebarWidth);
    }
  };

  const handleRailKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (typeof window === "undefined") return;
    if (e.key === "ArrowRight") {
      e.preventDefault();
      const target = collapsed ? RAIL_DEFAULT_WIDTH : Math.min(RAIL_MAX_WIDTH, sidebarWidth + 32);
      setCollapsed(false);
      setSidebarWidth(target);
      persist(false, target);
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      const next = computeSidebarResize({
        clientX: sidebarWidth - 32,
        viewportWidth: window.innerWidth,
        minWidth: RAIL_MIN_WIDTH,
        maxWidth: RAIL_MAX_WIDTH,
        collapseThreshold: RAIL_COLLAPSE_THRESHOLD,
      });
      setCollapsed(next.collapsed);
      if (!next.collapsed) setSidebarWidth(next.widthPx);
      persist(next.collapsed, next.collapsed ? sidebarWidth : next.widthPx);
    } else if (e.key === "Home") {
      e.preventDefault();
      setCollapsed(true);
      persist(true, sidebarWidth);
    } else if (e.key === "End") {
      e.preventDefault();
      setCollapsed(false);
      setSidebarWidth(RAIL_DEFAULT_WIDTH);
      persist(false, RAIL_DEFAULT_WIDTH);
    }
  };

  return (
    <div
      style={{ "--fq-adm-rail-width": effectiveWidth } as React.CSSProperties}
      className={`fq-adm-shell ${collapsed ? "is-collapsed" : ""} ${
        resizing ? "is-resizing" : ""
      }`.trim()}
    >
      <aside className="fq-adm-sidebar" aria-hidden={collapsed || undefined}>
        <button
          type="button"
          className="fq-adm-logo-btn"
          onClick={() => onSelect("overview")}
          aria-label="FeelIQ Home"
        >
          <img
            src="/assets/feeliq-logo.png"
            alt="FeelIQ"
            className="fq-adm-logo-img"
          />
        </button>

        <nav className="fq-adm-rail-nav" aria-label="Primary navigation">
          {mainItems.map((item) => {
            const active = item.id === activeId;
            return (
              <button
                key={item.id}
                type="button"
                title={item.label}
                aria-label={item.label}
                aria-current={active ? "page" : undefined}
                onClick={() => onSelect(item.id)}
                className={`fq-adm-rail-btn ${active ? "is-active" : ""} ${
                  showLabels ? "is-expanded" : ""
                }`.trim()}
              >
                <span className="fq-adm-rail-icon">{item.icon}</span>
                {showLabels ? <span className="fq-adm-rail-label">{item.label}</span> : null}
              </button>
            );
          })}
        </nav>

        <div className="fq-adm-rail-bottom">
          <button
            type="button"
            title="Settings"
            aria-label="Settings"
            aria-current={activeId === "settings" ? "page" : undefined}
            onClick={() => onSelect("settings")}
            className={`fq-adm-rail-btn ${activeId === "settings" ? "is-active" : ""} ${
              showLabels ? "is-expanded" : ""
            }`.trim()}
          >
            <span className="fq-adm-rail-icon">
              <Settings size={18} aria-hidden="true" />
            </span>
            {showLabels ? <span className="fq-adm-rail-label">Settings</span> : null}
          </button>

          <button
            type="button"
            title="Sign out"
            aria-label="Sign out"
            onClick={onSignOut}
            className={`fq-adm-rail-btn is-danger ${
              showLabels ? "is-expanded" : ""
            }`.trim()}
          >
            <span className="fq-adm-rail-icon">
              <LogOut size={18} aria-hidden="true" />
            </span>
            {showLabels ? <span className="fq-adm-rail-label">Sign out</span> : null}
          </button>
        </div>

        <div
          role="separator"
          tabIndex={0}
          aria-orientation="vertical"
          aria-label="Slide sidebar width or hide full left"
          title="Drag right to expand labels, drag left edge to hide, or double-click"
          className={`fq-adm-rail-resizer ${resizing ? "is-active" : ""}`.trim()}
          onPointerDown={(e) => {
            e.preventDefault();
            e.stopPropagation();
            setResizing(true);
          }}
          onDoubleClick={(e) => {
            e.preventDefault();
            toggleCollapseOrDefault();
          }}
          onKeyDown={handleRailKeyDown}
        >
          <span className="fq-adm-rail-grip" aria-hidden="true" />
        </div>
      </aside>

      <div className="fq-adm-main">
        <header className="fq-adm-topbar">
          <div className="fq-adm-topbar-left">
            <Button
              variant="ghost"
              size="sm"
              className="fq-adm-mobile-trigger"
              onClick={() => setMobileOpen(true)}
              aria-label="Open navigation"
            >
              <Menu size={18} aria-hidden="true" />
            </Button>
            {collapsed ? (
              <Button
                variant="ghost"
                size="sm"
                className="fq-adm-desktop-expand"
                onClick={toggleCollapseOrDefault}
                aria-label="Show sidebar"
                title="Show sidebar"
              >
                <PanelLeftOpen size={17} aria-hidden="true" />
              </Button>
            ) : null}
            <div>
              <h1 className="fq-adm-greeting">{title}</h1>
              {subtitle ? <div className="fq-adm-subline">{subtitle}</div> : null}
            </div>
          </div>

          <nav className="fq-adm-top-pills" aria-label="Workspace sections">
            {topTabItems.map((item) => {
              const active = item.id === activeId;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => onSelect(item.id)}
                  aria-current={active ? "page" : undefined}
                  className={`fq-adm-top-pill ${active ? "is-active" : ""}`.trim()}
                >
                  {item.label}
                </button>
              );
            })}
          </nav>

          <div className="fq-adm-topbar-right">
            {searchOpen ? (
              <div className="fq-adm-quick-search">
                <Input
                  ref={searchInputRef}
                  aria-label="Search"
                  type="search"
                  value={searchValue}
                  onChange={(e) => onSearchChange(e.target.value)}
                  placeholder="Search..."
                  leftAddon={<Search size={14} aria-hidden="true" />}
                  rightAddon={
                    <button
                      type="button"
                      onClick={() => {
                        onSearchChange("");
                        setSearchOpen(false);
                      }}
                      className="fq-adm-search-clear"
                      aria-label="Close search"
                    >
                      <X size={13} aria-hidden="true" />
                    </button>
                  }
                />
              </div>
            ) : (
              <button
                type="button"
                className="fq-adm-icon-circle"
                onClick={() => {
                  setSearchOpen(true);
                  setTimeout(() => searchInputRef?.current?.focus(), 0);
                }}
                aria-label="Search"
                title="Search (Ctrl+K)"
              >
                <Search size={16} aria-hidden="true" />
              </button>
            )}

            <button
              type="button"
              className="fq-adm-icon-circle"
              onClick={onRefresh}
              aria-label="Refresh data"
              title="Refresh"
            >
              <RefreshCw
                size={16}
                className={refreshing ? "fq-spin" : ""}
                aria-hidden="true"
              />
            </button>

            <button
              type="button"
              className="fq-adm-icon-circle"
              onClick={onOpenAlerts}
              aria-label="System alerts & audit"
              title="System & audit"
            >
              <Bell size={16} aria-hidden="true" />
              {hasAlert ? <span className="fq-adm-bell-dot" aria-hidden="true" /> : null}
            </button>

            <button
              type="button"
              className="fq-adm-avatar-btn"
              onClick={onOpenProfile}
              title={adminEmail || adminName}
              aria-label={`Account: ${adminName}`}
            >
              <span>{initials}</span>
              <span className="fq-adm-avatar-online" aria-hidden="true" />
            </button>
          </div>
        </header>

        <main className="fq-adm-content">{children}</main>
      </div>

      <Drawer
        open={mobileOpen}
        onClose={() => setMobileOpen(false)}
        side="left"
        width={260}
        resizable
        minWidth={210}
        storageKey="feeliq.admin.mobileNavWidth"
        title={
          <img
            src="/assets/feeliq-logo.png"
            alt="FeelIQ"
            style={{ height: 24, width: "auto", display: "block" }}
          />
        }
      >
        <nav style={{ display: "grid", gap: 6 }} aria-label="Mobile navigation">
          {items.map((item) => {
            const active = item.id === activeId;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => {
                  onSelect(item.id);
                  setMobileOpen(false);
                }}
                className={`fq-shell-nav-item ${active ? "fq-shell-nav-item-active" : ""}`.trim()}
              >
                {item.icon}
                <span>{item.label}</span>
              </button>
            );
          })}
          <button
            type="button"
            onClick={onSignOut}
            className="fq-shell-nav-item fq-admin-signout"
          >
            <LogOut size={16} aria-hidden="true" />
            <span>Sign out</span>
          </button>
        </nav>
      </Drawer>
    </div>
  );
}
