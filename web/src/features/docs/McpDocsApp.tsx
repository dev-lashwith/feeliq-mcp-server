"use client";

import React, {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import Link from "next/link";
import "./docs.css";
import {
  type DocGuideItem,
  type DocNavItem,
  type DocToolItem,
  type ScopeFilter,
} from "./connectors";
import { buildToolNavItems } from "./openapiDocs.mjs";
import { DocsSidebar, type NavGroupSection } from "./DocsSidebar";
import { DocsCenter } from "./DocsCenter";
import { DocsTerminalPane } from "./DocsTerminalPane";

const STORAGE_KEY = "feeliq_mcp_bearer_key";

const GUIDES: DocGuideItem[] = [
  {
    id: "guide-overview",
    kind: "guide",
    group: "Getting Started",
    title: "Overview",
    methodLabel: "DOC",
    methodClass: "",
    mode: "overview",
    noTry: true,
    endpoint: {
      method: "POST",
      path: "/mcp",
      sampleBody: { jsonrpc: "2.0", id: 1, method: "tools/list", params: {} },
    },
  },
  {
    id: "guide-connect",
    kind: "guide",
    group: "Getting Started",
    title: "Connect AI Tools",
    methodLabel: "CFG",
    methodClass: "",
    mode: "connect",
    noTry: true,
    endpoint: {
      method: "POST",
      path: "/mcp",
      sampleBody: { jsonrpc: "2.0", id: 1, method: "tools/list", params: {} },
    },
  },
  {
    id: "guide-resources",
    kind: "guide",
    group: "MCP Protocol",
    title: "Resources & Prompts",
    methodLabel: "MCP",
    methodClass: "",
    mode: "resources",
    noTry: false,
    endpoint: {
      method: "POST",
      path: "/mcp",
      sampleBody: {
        jsonrpc: "2.0",
        id: 2,
        method: "resources/read",
        params: { uri: "schedule://clashes" },
      },
    },
  },
];

function defaultPayloadFor(item: DocNavItem): string {
  if (item.endpoint.method === "GET") {
    return "";
  }
  return JSON.stringify(item.endpoint.sampleBody || {}, null, 2);
}

export function McpDocsApp() {
  const searchInputRef = useRef<HTMLInputElement | null>(null);

  const [origin, setOrigin] = useState<string>("http://localhost:3000");
  const [bearerKey, setBearerKey] = useState<string>("");
  const [toolItems, setToolItems] = useState<DocToolItem[]>([]);
  const [schemas, setSchemas] = useState<Record<string, unknown>>({});
  const [loadingOpenApi, setLoadingOpenApi] = useState<boolean>(true);
  const [openApiError, setOpenApiError] = useState<string | null>(null);

  const [activeId, setActiveId] = useState<string>(GUIDES[0].id);
  const [selectedConnectorId, setSelectedConnectorId] =
    useState<string>("claude-code");
  const [tryMode, setTryMode] = useState<boolean>(false);
  const [payloadDrafts, setPayloadDrafts] = useState<Record<string, string>>(
    {}
  );

  const [searchQuery, setSearchQuery] = useState<string>("");
  const [scopeFilter, setScopeFilter] = useState<ScopeFilter>("all");
  const [collapsedGroups, setCollapsedGroups] = useState<
    Record<string, boolean>
  >({});

  const navItems = useMemo<DocNavItem[]>(
    () => [...GUIDES, ...toolItems],
    [toolItems]
  );

  const currentItem = useMemo<DocNavItem>(
    () => navItems.find((item) => item.id === activeId) || GUIDES[0],
    [navItems, activeId]
  );

  const loadOpenApi = useCallback(async (signal?: AbortSignal) => {
    const initialHashId =
      typeof window !== "undefined"
        ? window.location.hash.replace(/^#/, "")
        : "";
    if (initialHashId && GUIDES.some((item) => item.id === initialHashId)) {
      setActiveId(initialHashId);
    }

    setLoadingOpenApi(true);
    setOpenApiError(null);
    try {
      const res = await fetch("/openapi.json", { signal });
      if (!res.ok) {
        throw new Error(`HTTP ${res.status}`);
      }
      const openapi = (await res.json()) as {
        components?: { schemas?: Record<string, unknown> };
        paths?: Record<string, unknown>;
      };
      const builtTools = buildToolNavItems(openapi) as DocToolItem[];
      setToolItems(builtTools);
      setSchemas(openapi?.components?.schemas || {});

      const hashId =
        typeof window !== "undefined"
          ? window.location.hash.replace(/^#/, "")
          : "";
      if (hashId) {
        const all = [...GUIDES, ...builtTools];
        if (all.some((item) => item.id === hashId)) {
          setActiveId(hashId);
        }
      }
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        return;
      }
      setOpenApiError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoadingOpenApi(false);
    }
  }, []);

  useEffect(() => {
    setOrigin(window.location.origin);
    const hashId = window.location.hash.replace(/^#/, "");
    if (hashId && GUIDES.some((item) => item.id === hashId)) {
      setActiveId(hashId);
    }
    try {
      const saved = (localStorage.getItem(STORAGE_KEY) || "").trim();
      setBearerKey(saved);
    } catch {
      // Ignore storage errors in restricted browsing modes
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    loadOpenApi(controller.signal);
    return () => controller.abort();
  }, [loadOpenApi]);

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        searchInputRef.current?.focus();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, []);

  const selectItem = useCallback(
    (id: string) => {
      setActiveId(id);
      const target = navItems.find((item) => item.id === id);
      if (target?.kind === "guide" && target.noTry) {
        setTryMode(false);
      }
      if (typeof window !== "undefined") {
        window.history.replaceState(null, "", `#${id}`);
      }
    },
    [navItems]
  );

  const handleSelectConnector = useCallback(
    (connectorId: string) => {
      setSelectedConnectorId(connectorId);
      setTryMode(false);
      selectItem("guide-connect");
    },
    [selectItem]
  );

  const handleBearerKeyChange = useCallback((nextKey: string) => {
    setBearerKey(nextKey);
    const trimmed = nextKey.trim();
    try {
      if (trimmed) {
        localStorage.setItem(STORAGE_KEY, trimmed);
      } else {
        localStorage.removeItem(STORAGE_KEY);
      }
    } catch {
      // Ignore storage errors
    }
  }, []);

  const filteredItems = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return navItems.filter((item) => {
      if (scopeFilter !== "all") {
        if (item.kind !== "tool" || item.scope !== scopeFilter) {
          return false;
        }
      }
      if (q) {
        const haystack = `${item.title} ${item.group} ${item.endpoint.path}`.toLowerCase();
        if (!haystack.includes(q)) {
          return false;
        }
      }
      return true;
    });
  }, [navItems, scopeFilter, searchQuery]);

  const groups = useMemo<NavGroupSection[]>(() => {
    const map = new Map<string, DocNavItem[]>();
    for (const item of filteredItems) {
      const existing = map.get(item.group);
      if (existing) {
        existing.push(item);
      } else {
        map.set(item.group, [item]);
      }
    }
    return Array.from(map.entries()).map(([name, items]) => ({ name, items }));
  }, [filteredItems]);

  const allCollapsed = useMemo(() => {
    if (groups.length === 0) return false;
    return groups.every((g) => Boolean(collapsedGroups[g.name]));
  }, [groups, collapsedGroups]);

  const handleToggleGroup = useCallback((groupName: string) => {
    setCollapsedGroups((prev) => ({
      ...prev,
      [groupName]: !prev[groupName],
    }));
  }, []);

  const handleToggleAllGroups = useCallback(() => {
    setCollapsedGroups((prev) => {
      const currentlyAllCollapsed =
        groups.length > 0 && groups.every((g) => Boolean(prev[g.name]));
      const next: Record<string, boolean> = {};
      for (const g of groups) {
        next[g.name] = !currentlyAllCollapsed;
      }
      return next;
    });
  }, [groups]);

  const payloadText =
    payloadDrafts[currentItem.id] ?? defaultPayloadFor(currentItem);

  const handlePayloadTextChange = useCallback(
    (nextText: string) => {
      setPayloadDrafts((prev) => ({
        ...prev,
        [currentItem.id]: nextText,
      }));
    },
    [currentItem.id]
  );

  const visibleEndpointCount = useMemo(
    () => filteredItems.filter((item) => item.kind === "tool").length,
    [filteredItems]
  );

  return (
    <div className="fq-docs-root">
      <header className="fq-docs-topbar">
        <div className="fq-docs-topbar-left">
          <Link className="fq-docs-brand" href="/" title="Back to Home">
            <img src="/assets/feeliq-logo.png" alt="FeelIQ Technologies" />
            <span className="fq-docs-brand-sep">/</span>
            <span className="fq-docs-brand-sub">MCP API Reference</span>
          </Link>
        </div>
        <div>
          <Link href="/studio" className="fq-docs-studio-link">
            Developer Studio
          </Link>
        </div>
      </header>

      <div id="referenceView" className="fq-docs-layout">
        <DocsSidebar
          groups={groups}
          activeId={currentItem.id}
          onSelect={selectItem}
          searchQuery={searchQuery}
          onSearchChange={setSearchQuery}
          scopeFilter={scopeFilter}
          onScopeChange={setScopeFilter}
          collapsedGroups={collapsedGroups}
          onToggleGroup={handleToggleGroup}
          onToggleAllGroups={handleToggleAllGroups}
          allCollapsed={allCollapsed}
          totalEndpointCount={toolItems.length}
          visibleEndpointCount={visibleEndpointCount}
          loading={loadingOpenApi}
          searchInputRef={searchInputRef}
        />

        <div className="fq-docs-workspace">
          <DocsCenter
            currentItem={currentItem}
            origin={origin}
            bearerKey={bearerKey}
            schemas={schemas}
            selectedConnectorId={selectedConnectorId}
            onSelectConnector={handleSelectConnector}
            toolCount={toolItems.length}
            openApiError={openApiError}
            onRetryOpenApi={() => loadOpenApi()}
          />

          <DocsTerminalPane
            currentItem={currentItem}
            origin={origin}
            selectedConnectorId={selectedConnectorId}
            bearerKey={bearerKey}
            onBearerKeyChange={handleBearerKeyChange}
            tryMode={tryMode}
            onToggleTryMode={() => setTryMode((prev) => !prev)}
            payloadText={payloadText}
            onPayloadTextChange={handlePayloadTextChange}
          />
        </div>
      </div>
    </div>
  );
}
