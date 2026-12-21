"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import {
  Activity,
  BookOpen,
  KeyRound,
  LayoutDashboard,
  LogOut,
  Plus,
  FileBarChart,
  TerminalSquare,
  UserCog,
} from "lucide-react";
import { AppShell, Badge, Button, useToast, type AppShellNavGroup } from "@feeliq/ui";
import "./studio.css";
import {
  getPublicConfig,
  getStudioMe,
  getStudioOverview,
  listStudioKeys,
  logoutStudio,
  type StudioApiKey,
  type StudioKeysQuota,
  type StudioOverviewResponse,
  type StudioPublicConfig,
  type StudioUser,
} from "./studioClient";
import { StudioAuthView } from "./StudioAuthView";
import { OverviewTab } from "./OverviewTab";
import { ApiKeysTab } from "./ApiKeysTab";
import { UsageTab } from "./UsageTab";
import { PlaygroundTab } from "./PlaygroundTab";
import { AccountTab } from "./AccountTab";
import { ReportsTab } from "./ReportsTab";

export type StudioTabId = "overview" | "keys" | "usage" | "playground" | "account" | "reports";

export interface StudioAppProps {
  mode?: "studio" | "login";
}

const DEFAULT_PUBLIC_CONFIG: StudioPublicConfig = {
  allow_public_signup: true,
  require_signup_approval: false,
  maintenance_mode: false,
  platform_announcement: "",
};

const DEFAULT_QUOTA: StudioKeysQuota = {
  active: 0,
  max_keys: 5,
  remaining: 5,
};

const TAB_TITLES: Record<StudioTabId, string> = {
  overview: "Overview",
  keys: "API Keys",
  usage: "Usage & Monitor",
  playground: "Playground",
  account: "Account & Quotas",
  reports: "Schedule Reports",
};

/**
 * Root Developer Studio application managing authentication bootstrap,
 * workspace shell navigation, and tab data synchronization.
 */
export function StudioApp({ mode = "studio" }: StudioAppProps) {
  const router = useRouter();
  const toast = useToast();
  const toastRef = useRef(toast);
  toastRef.current = toast;

  const [booted, setBooted] = useState(false);
  const [publicConfig, setPublicConfig] = useState<StudioPublicConfig>(DEFAULT_PUBLIC_CONFIG);
  const [user, setUser] = useState<StudioUser | null>(null);
  const [activeTab, setActiveTab] = useState<StudioTabId>("overview");

  const [overview, setOverview] = useState<StudioOverviewResponse | null>(null);
  const [overviewLoading, setOverviewLoading] = useState(false);

  const [keys, setKeys] = useState<StudioApiKey[]>([]);
  const [quota, setQuota] = useState<StudioKeysQuota>(DEFAULT_QUOTA);
  const [keysLoading, setKeysLoading] = useState(false);
  const [createKeyModalOpen, setCreateKeyModalOpen] = useState(false);

  const refreshOverview = useCallback(async () => {
    setOverviewLoading(true);
    try {
      const data = await getStudioOverview();
      setOverview(data);
      setUser(data.user);
    } catch (err) {
      toastRef.current.error(
        "Failed to load overview",
        err instanceof Error ? err.message : "Could not load Studio overview."
      );
    } finally {
      setOverviewLoading(false);
    }
  }, []);

  const refreshKeys = useCallback(async () => {
    setKeysLoading(true);
    try {
      const data = await listStudioKeys();
      setKeys(data.keys || []);
      setQuota(data.quota || DEFAULT_QUOTA);
    } catch (err) {
      toastRef.current.error(
        "Failed to load API keys",
        err instanceof Error ? err.message : "Could not load API keys."
      );
    } finally {
      setKeysLoading(false);
    }
  }, []);

  const hydrateWorkspace = useCallback(async () => {
    await Promise.all([refreshOverview(), refreshKeys()]);
  }, [refreshOverview, refreshKeys]);

  useEffect(() => {
    let active = true;
    async function boot() {
      const cfgPromise = getPublicConfig().catch(() => DEFAULT_PUBLIC_CONFIG);
      const mePromise = getStudioMe().catch(() => null);
      const [cfg, me] = await Promise.all([cfgPromise, mePromise]);
      if (!active) return;
      setPublicConfig(cfg);
      if (me?.authenticated && me.user) {
        if (mode === "login") {
          router.replace("/studio");
          return;
        }
        setUser(me.user);
        setBooted(true);
        void hydrateWorkspace();
      } else {
        setUser(null);
        setBooted(true);
      }
    }
    void boot();
    return () => {
      active = false;
    };
  }, [hydrateWorkspace, mode, router]);

  const handleAuthenticated = (authenticatedUser: StudioUser) => {
    if (mode === "login") {
      router.replace("/studio");
      return;
    }
    setUser(authenticatedUser);
    setActiveTab("overview");
    void hydrateWorkspace();
  };

  const handleSelectNav = (id: string) => {
    const nextTab = id as StudioTabId;
    setActiveTab(nextTab);
    if (nextTab === "overview") {
      void refreshOverview();
    } else if (nextTab === "keys") {
      void refreshKeys();
    }
  };

  const handleKeysChanged = async () => {
    await Promise.all([refreshKeys(), refreshOverview()]);
  };

  const handleNewKeyFromTopbar = () => {
    setActiveTab("keys");
    setCreateKeyModalOpen(true);
  };

  const handleLogout = async () => {
    await logoutStudio().catch(() => undefined);
    setUser(null);
    setOverview(null);
    setKeys([]);
    setQuota(DEFAULT_QUOTA);
    setActiveTab("overview");
    setCreateKeyModalOpen(false);
  };

  if (!booted) {
    return <div className="fq-studio-loading">Loading FeelIQ Developer Studio…</div>;
  }

  if (!user) {
    return (
      <StudioAuthView publicConfig={publicConfig} onAuthenticated={handleAuthenticated} />
    );
  }

  const navGroups: AppShellNavGroup[] = [
    {
      label: "Workspace",
      items: [
        {
          id: "overview",
          label: "Overview",
          icon: <LayoutDashboard size={16} aria-hidden="true" />,
        },
        {
          id: "keys",
          label: "API Keys",
          icon: <KeyRound size={16} aria-hidden="true" />,
          badge: quota.active,
        },
        {
          id: "usage",
          label: "Usage & Monitor",
          icon: <Activity size={16} aria-hidden="true" />,
        },
        {
          id: "reports",
          label: "Schedule Reports",
          icon: <FileBarChart size={16} aria-hidden="true" />,
        },
        {
          id: "playground",
          label: "Playground",
          icon: <TerminalSquare size={16} aria-hidden="true" />,
        },
        {
          id: "account",
          label: "Account & Quotas",
          icon: <UserCog size={16} aria-hidden="true" />,
        },
      ],
    },
  ];

  return (
    <AppShell
      brand={
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <img
            src="/assets/feeliq-logo.png"
            alt="FeelIQ"
            style={{ height: 28, width: "auto" }}
          />
          <Badge tone="accent">Studio</Badge>
        </div>
      }
      navGroups={navGroups}
      activeNavId={activeTab}
      onSelectNav={handleSelectNav}
      sidebarFooter={
        <div style={{ display: "grid", gap: 4 }}>
          <a
            href="/mcp/docs"
            target="_blank"
            rel="noopener noreferrer"
            className="fq-shell-nav-item fq-studio-nav-link"
          >
            <BookOpen size={15} aria-hidden="true" />
            <span>MCP-API Docs ↗</span>
          </a>
          <button
            type="button"
            className="fq-shell-nav-item fq-studio-signout"
            onClick={handleLogout}
          >
            <LogOut size={15} aria-hidden="true" />
            <span>Sign Out</span>
          </button>
        </div>
      }
      topbarTitle={TAB_TITLES[activeTab]}
      topbarActions={
        <>
          {publicConfig.maintenance_mode ? (
            <Badge tone="accent">Maintenance Mode Active</Badge>
          ) : null}
          <Badge tone="brand">{user.email || user.name}</Badge>
          <Button
            size="sm"
            onClick={handleNewKeyFromTopbar}
            leftIcon={<Plus size={14} aria-hidden="true" />}
          >
            New API Key
          </Button>
        </>
      }
      announcementBanner={
        publicConfig.platform_announcement ? (
          <div role="status" className="fq-studio-announcement">
            {publicConfig.platform_announcement}
          </div>
        ) : undefined
      }
    >
      {activeTab === "overview" ? (
        <OverviewTab
          overview={overview}
          loading={overviewLoading}
          onRefresh={() => void refreshOverview()}
        />
      ) : null}

      {activeTab === "keys" ? (
        <ApiKeysTab
          keys={keys}
          quota={quota}
          loading={keysLoading}
          createModalOpen={createKeyModalOpen}
          onOpenCreateModal={() => setCreateKeyModalOpen(true)}
          onCloseCreateModal={() => setCreateKeyModalOpen(false)}
          onKeysChanged={handleKeysChanged}
        />
      ) : null}

      {activeTab === "usage" ? <UsageTab keys={keys} /> : null}

      {activeTab === "playground" ? <PlaygroundTab keys={keys} /> : null}
      {activeTab === "reports" ? <ReportsTab /> : null}

      {activeTab === "account" ? (
        <AccountTab user={user} onUserUpdated={(updated) => setUser(updated)} />
      ) : null}
    </AppShell>
  );
}
