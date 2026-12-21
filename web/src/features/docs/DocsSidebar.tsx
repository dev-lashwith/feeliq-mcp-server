"use client";

import React from "react";
import { ChevronRight, Search, X } from "lucide-react";
import type { DocNavItem, ScopeFilter } from "./connectors";

export interface NavGroupSection {
  name: string;
  items: DocNavItem[];
}

interface DocsSidebarProps {
  groups: NavGroupSection[];
  activeId: string;
  onSelect: (id: string) => void;
  searchQuery: string;
  onSearchChange: (value: string) => void;
  scopeFilter: ScopeFilter;
  onScopeChange: (scope: ScopeFilter) => void;
  collapsedGroups: Record<string, boolean>;
  onToggleGroup: (groupName: string) => void;
  onToggleAllGroups: () => void;
  allCollapsed: boolean;
  totalEndpointCount: number;
  visibleEndpointCount: number;
  loading: boolean;
  searchInputRef: React.RefObject<HTMLInputElement | null>;
}

const SCOPE_OPTIONS: ScopeFilter[] = ["all", "read", "extract", "approve"];

export function DocsSidebar({
  groups,
  activeId,
  onSelect,
  searchQuery,
  onSearchChange,
  scopeFilter,
  onScopeChange,
  collapsedGroups,
  onToggleGroup,
  onToggleAllGroups,
  allCollapsed,
  totalEndpointCount,
  visibleEndpointCount,
  loading,
  searchInputRef,
}: DocsSidebarProps) {
  const hasSearch = searchQuery.trim().length > 0;

  return (
    <aside id="sidebarNav" className="fq-docs-sidebar" aria-label="API Navigation">
      <div className="fq-docs-sidebar-top">
        <div className="fq-docs-search-wrap">
          <span className="fq-docs-search-icon" aria-hidden="true">
            <Search size={14} strokeWidth={2} />
          </span>
          <input
            ref={searchInputRef}
            id="searchInput"
            className="fq-docs-search-input"
            type="text"
            value={searchQuery}
            onChange={(e) => onSearchChange(e.target.value)}
            placeholder="Search endpoints"
            autoComplete="off"
            spellCheck={false}
            aria-label="Search endpoints"
            aria-keyshortcuts="Control+K Meta+K"
          />
          {hasSearch ? (
            <button
              type="button"
              className="fq-docs-search-clear"
              onClick={() => onSearchChange("")}
              aria-label="Clear search"
              title="Clear search"
            >
              <X size={13} strokeWidth={2} />
            </button>
          ) : (
            <kbd className="fq-docs-search-kbd" aria-hidden="true">
              Ctrl K
            </kbd>
          )}
        </div>

        <div className="fq-docs-scope-tabs" role="tablist" aria-label="Filter by token scope">
          {SCOPE_OPTIONS.map((scope) => {
            const isActive = scopeFilter === scope;
            return (
              <button
                key={scope}
                type="button"
                role="tab"
                aria-selected={isActive}
                className={`fq-docs-scope-tab ${isActive ? "active" : ""}`}
                onClick={() => onScopeChange(scope)}
              >
                {scope}
              </button>
            );
          })}
        </div>
      </div>

      <div className="fq-docs-sidebar-scroll">
        {groups.length === 0 ? (
          <div className="fq-docs-sidebar-empty">
            {loading ? "Loading OpenAPI endpoints..." : "No matches."}
          </div>
        ) : (
          groups.map((group) => {
            const isExpanded = hasSearch || !collapsedGroups[group.name];
            return (
              <div key={group.name} className="fq-docs-nav-group">
                <button
                  type="button"
                  className="fq-docs-nav-group-btn"
                  aria-expanded={isExpanded}
                  onClick={() => onToggleGroup(group.name)}
                >
                  <ChevronRight
                    size={13}
                    strokeWidth={2}
                    className={`fq-docs-chevron ${isExpanded ? "open" : ""}`}
                    aria-hidden="true"
                  />
                  <span className="fq-docs-nav-group-title">{group.name}</span>
                  <span className="fq-docs-nav-group-count">{group.items.length}</span>
                </button>

                {isExpanded ? (
                  <div className="fq-docs-nav-tree">
                    {group.items.map((item) => {
                      const isSelected = activeId === item.id;
                      return (
                        <button
                          key={item.id}
                          type="button"
                          data-id={item.id}
                          className={`fq-docs-nav-item ${isSelected ? "active" : ""}`}
                          onClick={() => onSelect(item.id)}
                        >
                          <span className="fq-docs-nav-label">{item.title}</span>
                          <span
                            className={`fq-docs-method-text ${item.methodClass}`}
                          >
                            {item.methodLabel}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                ) : null}
              </div>
            );
          })
        )}
      </div>

      <div className="fq-docs-sidebar-foot">
        <span className="fq-docs-foot-count">
          {loading && totalEndpointCount === 0
            ? "Loading tools..."
            : scopeFilter === "all" && !hasSearch
              ? `${totalEndpointCount} endpoints`
              : `${visibleEndpointCount} / ${totalEndpointCount} endpoints`}
        </span>
        <button
          type="button"
          className="fq-docs-foot-toggle"
          onClick={onToggleAllGroups}
        >
          {allCollapsed ? "Expand all" : "Collapse all"}
        </button>
      </div>
    </aside>
  );
}
