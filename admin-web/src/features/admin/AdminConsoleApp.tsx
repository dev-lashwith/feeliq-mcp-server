"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  Activity,
  BarChart3,
  Cpu,
  FileText,
  KeyRound,
  LayoutDashboard,
  ServerCog,
  Shield,
  SlidersHorizontal,
  Users,
} from "lucide-react";
import { useToast } from "@feeliq/ui";
import "./admin.css";
import {
  getAdminMe,
  getAdminMetrics,
  getAdminSystemStatus,
  getAiMasterStatus,
  getBootstrapStatus,
  getPlatformSettings,
  getStoredAdminToken,
  listAdminAccounts,
  listAdminDocuments,
  listAdminKeys,
  listAdminLockouts,
  listAdminSessions,
  listAdminUsage,
  listAdminUsers,
  listAiProviders,
  logoutAdmin,
  setAdminUnauthorizedHandler,
  setStoredAdminToken,
  type AdminAccountRecord,
  type AdminActivityEvent,
  type AdminApiKey,
  type AdminApiUser,
  type AdminDocumentRecord,
  type AdminIdentity,
  type AdminLockoutRecord,
  type AdminMetricsResponse,
  type AdminPlatformSettings,
  type AdminSessionRecord,
  type AdminSystemStatusResponse,
  type AIMasterStatus,
  type AIProviderSummary,
} from "./adminClient";
import { AdminShell, type AdminNavItem } from "./AdminShell";
import { AdminLogin } from "./AdminLogin";
import { OverviewTab } from "./OverviewTab";
import { UsersTab } from "./UsersTab";
import { KeysTab } from "./KeysTab";
import { UsageTab } from "./UsageTab";
import { DocumentsTab } from "./DocumentsTab";
import { SettingsTab } from "./SettingsTab";
import { SecurityAndAdminsTab } from "./SecurityAndAdminsTab";
import { SystemStatusTab } from "./SystemStatusTab";
import { AiManagementTab } from "./AiManagementTab";
import { AiAnalyticsTab } from "./AiAnalyticsTab";

export type AdminTabId =
  | "overview"
  | "users"
  | "keys"
  | "usage"
  | "documents"
  | "ai-models"
  | "ai-analytics"
  | "settings"
  | "security"
  | "status";

const PAGE_SIZE = 50;

const TAB_TITLES: Record<AdminTabId, string> = {
  overview: "Overview",
  users: "Users",
  keys: "API Keys",
  usage: "Usage & Audit",
  documents: "Documents",
  "ai-models": "AI Models",
  "ai-analytics": "AI Analytics",
  settings: "Platform Controls",
  security: "Admins & Security",
  status: "System Status",
};

/**
 * Root FeelIQ Admin Console orchestrating authentication, AppShell navigation,
 * server-paginated queries, and control-plane mutations.
 */
export function AdminConsoleApp() {
  const toast = useToast();
  const toastRef = useRef(toast);
  toastRef.current = toast;

  const notify = useCallback(
    (variant: "success" | "error" | "info", title: string, description?: string) => {
      toastRef.current[variant](title, description);
    },
    []
  );

  const [booted, setBooted] = useState(false);
  const [adminConfigured, setAdminConfigured] = useState(true);
  const [authError, setAuthError] = useState("");
  const [me, setMe] = useState<AdminIdentity | null>(null);
  const [activeTab, setActiveTab] = useState<AdminTabId>("overview");

  const [globalSearch, setGlobalSearch] = useState("");
  const globalSearchInputRef = useRef<HTMLInputElement | null>(null);

  const [metrics, setMetrics] = useState<AdminMetricsResponse | null>(null);
  const [recentActivities, setRecentActivities] = useState<AdminActivityEvent[]>([]);
  const [overviewLoading, setOverviewLoading] = useState(false);

  // Users state
  const [users, setUsers] = useState<AdminApiUser[]>([]);
  const [usersTotal, setUsersTotal] = useState(0);
  const [usersPage, setUsersPage] = useState(1);
  const [usersLoading, setUsersLoading] = useState(false);
  const [userSearch, setUserSearch] = useState("");
  const [userStatusFilter, setUserStatusFilter] = useState("");
  const [userApprovalFilter, setUserApprovalFilter] = useState("");

  // Keys state
  const [keys, setKeys] = useState<AdminApiKey[]>([]);
  const [keysTotal, setKeysTotal] = useState(0);
  const [keysPage, setKeysPage] = useState(1);
  const [keysLoading, setKeysLoading] = useState(false);
  const [keySearch, setKeySearch] = useState("");
  const [keyStatusFilter, setKeyStatusFilter] = useState("");
  const [keyScopeFilter, setKeyScopeFilter] = useState("");

  // Usage / Audit state
  const [activities, setActivities] = useState<AdminActivityEvent[]>([]);
  const [activitiesTotal, setActivitiesTotal] = useState(0);
  const [activitiesPage, setActivitiesPage] = useState(1);
  const [activitiesLoading, setActivitiesLoading] = useState(false);
  const [usageSearch, setUsageSearch] = useState("");
  const [usageKindFilter, setUsageKindFilter] = useState("");
  const [usageSuccessFilter, setUsageSuccessFilter] = useState("");

  // Documents state
  const [documents, setDocuments] = useState<AdminDocumentRecord[]>([]);
  const [docsTotal, setDocsTotal] = useState(0);
  const [docsPage, setDocsPage] = useState(1);
  const [docsLoading, setDocsLoading] = useState(false);
  const [docSearch, setDocSearch] = useState("");

  // Platform settings
  const [platformSettings, setPlatformSettings] = useState<AdminPlatformSettings | null>(
    null
  );

  // AI Overview summary (optional, silent fallback)
  const [aiProvidersSummary, setAiProvidersSummary] = useState<AIProviderSummary[]>([]);
  const [aiMasterStatus, setAiMasterStatus] = useState<AIMasterStatus | null>(null);

  // Security & System Status
  const [sessions, setSessions] = useState<AdminSessionRecord[]>([]);
  const [lockouts, setLockouts] = useState<AdminLockoutRecord[]>([]);
  const [admins, setAdmins] = useState<AdminAccountRecord[]>([]);
  const [securityLoading, setSecurityLoading] = useState(false);
  const [systemStatus, setSystemStatus] = useState<AdminSystemStatusResponse | null>(null);
  const [statusLoading, setStatusLoading] = useState(false);
  const [aiRefreshSignal, setAiRefreshSignal] = useState(0);

  // Keep latest pagination and filter state in a ref so callbacks keep stable identities
  // and never re-trigger initial bootstrap or bypass search debouncing.
  const queryRef = useRef({
    usersPage,
    userSearch,
    userStatusFilter,
    userApprovalFilter,
    keysPage,
    keySearch,
    keyStatusFilter,
    keyScopeFilter,
    activitiesPage,
    usageSearch,
    usageKindFilter,
    usageSuccessFilter,
    docsPage,
    docSearch,
  });
  queryRef.current = {
    usersPage,
    userSearch,
    userStatusFilter,
    userApprovalFilter,
    keysPage,
    keySearch,
    keyStatusFilter,
    keyScopeFilter,
    activitiesPage,
    usageSearch,
    usageKindFilter,
    usageSuccessFilter,
    docsPage,
    docSearch,
  };

  const loadMetrics = useCallback(async () => {
    setOverviewLoading(true);
    try {
      const [metricsData, recentData] = await Promise.all([
        getAdminMetrics(),
        listAdminUsage({ limit: 6, offset: 0 }),
      ]);
      setMetrics(metricsData);
      setRecentActivities(recentData.activities);
    } finally {
      setOverviewLoading(false);
    }
  }, []);

  const loadUsers = useCallback(
    async (opts?: { page?: number; q?: string; status?: string; approval?: string }) => {
      setUsersLoading(true);
      try {
        const current = queryRef.current;
        const targetPage = opts?.page ?? current.usersPage;
        const data = await listAdminUsers({
          q: (opts?.q ?? current.userSearch).trim(),
          status: opts?.status ?? current.userStatusFilter,
          approval_status: opts?.approval ?? current.userApprovalFilter,
          limit: PAGE_SIZE,
          offset: (targetPage - 1) * PAGE_SIZE,
        });
        setUsers(data.users);
        setUsersTotal(data.total);
      } finally {
        setUsersLoading(false);
      }
    },
    []
  );

  const loadKeys = useCallback(
    async (opts?: { page?: number; q?: string; status?: string; scope?: string }) => {
      setKeysLoading(true);
      try {
        const current = queryRef.current;
        const targetPage = opts?.page ?? current.keysPage;
        const data = await listAdminKeys({
          q: (opts?.q ?? current.keySearch).trim(),
          status: opts?.status ?? current.keyStatusFilter,
          scope: opts?.scope ?? current.keyScopeFilter,
          limit: PAGE_SIZE,
          offset: (targetPage - 1) * PAGE_SIZE,
        });
        setKeys(data.keys);
        setKeysTotal(data.total);
      } finally {
        setKeysLoading(false);
      }
    },
    []
  );

  const loadUsage = useCallback(
    async (opts?: { page?: number; q?: string; kind?: string; success?: string }) => {
      setActivitiesLoading(true);
      try {
        const current = queryRef.current;
        const targetPage = opts?.page ?? current.activitiesPage;
        const data = await listAdminUsage({
          q: (opts?.q ?? current.usageSearch).trim(),
          kind: opts?.kind ?? current.usageKindFilter,
          success: opts?.success ?? current.usageSuccessFilter,
          limit: PAGE_SIZE,
          offset: (targetPage - 1) * PAGE_SIZE,
        });
        setActivities(data.activities);
        setActivitiesTotal(data.total);
      } finally {
        setActivitiesLoading(false);
      }
    },
    []
  );

  const loadDocuments = useCallback(
    async (opts?: { page?: number; q?: string }) => {
      setDocsLoading(true);
      try {
        const current = queryRef.current;
        const targetPage = opts?.page ?? current.docsPage;
        const data = await listAdminDocuments({
          q: (opts?.q ?? current.docSearch).trim(),
          limit: PAGE_SIZE,
          offset: (targetPage - 1) * PAGE_SIZE,
        });
        setDocuments(data.documents || []);
        setDocsTotal(data.total || 0);
      } finally {
        setDocsLoading(false);
      }
    },
    []
  );

  const loadSecurityAndStatus = useCallback(async () => {
    setSecurityLoading(true);
    setStatusLoading(true);
    try {
      const [sessRes, lockRes, adminRes, sysRes, aiProvRes, aiMasterRes] = await Promise.all([
        listAdminSessions(),
        listAdminLockouts(),
        listAdminAccounts(),
        getAdminSystemStatus(),
        listAiProviders().catch(() => []),
        getAiMasterStatus().catch(() => null),
      ]);
      setSessions(sessRes.sessions);
      setLockouts(lockRes.lockouts);
      setAdmins(adminRes.admins);
      setSystemStatus(sysRes);
      setAiProvidersSummary(aiProvRes);
      setAiMasterStatus(aiMasterRes);
    } finally {
      setSecurityLoading(false);
      setStatusLoading(false);
    }
  }, []);

  const loadSettings = useCallback(async () => {
    const res = await getPlatformSettings();
    setPlatformSettings(res.settings);
  }, []);

  const loadAll = useCallback(async (opts?: { resetPages?: boolean }) => {
    const pageOverride = opts?.resetPages ? { page: 1 } : undefined;
    if (opts?.resetPages) {
      setUsersPage(1);
      setKeysPage(1);
      setActivitiesPage(1);
      setDocsPage(1);
      queryRef.current = {
        ...queryRef.current,
        usersPage: 1,
        keysPage: 1,
        activitiesPage: 1,
        docsPage: 1,
      };
    }
    const [meRes] = await Promise.all([
      getAdminMe(),
      loadMetrics(),
      loadUsers(pageOverride),
      loadKeys(pageOverride),
      loadUsage(pageOverride),
      loadDocuments(pageOverride),
      loadSecurityAndStatus(),
      loadSettings(),
    ]);
    setMe(meRes);
  }, [
    loadMetrics,
    loadUsers,
    loadKeys,
    loadUsage,
    loadDocuments,
    loadSecurityAndStatus,
    loadSettings,
  ]);

  useEffect(() => {
    setAdminUnauthorizedHandler(() => {
      setMe(null);
      setAuthError("Your admin session expired. Sign in again.");
    });
    return () => setAdminUnauthorizedHandler(null);
  }, []);

  useEffect(() => {
    let active = true;
    async function bootstrap() {
      try {
        const status = await getBootstrapStatus();
        if (!active) return;
        setAdminConfigured(status.admin_configured);
        if (getStoredAdminToken()) {
          await loadAll({ resetPages: true });
        }
      } catch (err) {
        if (!active) return;
        setStoredAdminToken("");
        setMe(null);
        setAuthError(
          err instanceof Error ? err.message : "Failed to connect to Admin API."
        );
      } finally {
        if (active) setBooted(true);
      }
    }
    bootstrap();
    return () => {
      active = false;
    };
  }, [loadAll]);

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        if (me && globalSearchInputRef.current) {
          event.preventDefault();
          globalSearchInputRef.current.focus();
          globalSearchInputRef.current.select();
        }
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [me]);

  // Debounced search effects for Users, Keys, Usage, Documents after sign-in
  const userSearchTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const keySearchTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const usageSearchTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const docSearchTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    return () => {
      if (userSearchTimerRef.current) clearTimeout(userSearchTimerRef.current);
      if (keySearchTimerRef.current) clearTimeout(keySearchTimerRef.current);
      if (usageSearchTimerRef.current) clearTimeout(usageSearchTimerRef.current);
      if (docSearchTimerRef.current) clearTimeout(docSearchTimerRef.current);
    };
  }, []);

  const handleUsersSearchChange = (value: string) => {
    setUserSearch(value);
    setUsersPage(1);
    queryRef.current.userSearch = value;
    queryRef.current.usersPage = 1;
    if (userSearchTimerRef.current) clearTimeout(userSearchTimerRef.current);
    userSearchTimerRef.current = setTimeout(() => {
      loadUsers({ page: 1, q: value }).catch((err) =>
        notify("error", "Failed to search users", err instanceof Error ? err.message : undefined)
      );
    }, 240);
  };

  const handleKeysSearchChange = (value: string) => {
    setKeySearch(value);
    setKeysPage(1);
    queryRef.current.keySearch = value;
    queryRef.current.keysPage = 1;
    if (keySearchTimerRef.current) clearTimeout(keySearchTimerRef.current);
    keySearchTimerRef.current = setTimeout(() => {
      loadKeys({ page: 1, q: value }).catch((err) =>
        notify("error", "Failed to search keys", err instanceof Error ? err.message : undefined)
      );
    }, 240);
  };

  const handleUsageSearchChange = (value: string) => {
    setUsageSearch(value);
    setActivitiesPage(1);
    queryRef.current.usageSearch = value;
    queryRef.current.activitiesPage = 1;
    if (usageSearchTimerRef.current) clearTimeout(usageSearchTimerRef.current);
    usageSearchTimerRef.current = setTimeout(() => {
      loadUsage({ page: 1, q: value }).catch((err) =>
        notify("error", "Failed to search usage", err instanceof Error ? err.message : undefined)
      );
    }, 240);
  };

  const handleDocsSearchChange = (value: string) => {
    setDocSearch(value);
    setDocsPage(1);
    queryRef.current.docSearch = value;
    queryRef.current.docsPage = 1;
    if (docSearchTimerRef.current) clearTimeout(docSearchTimerRef.current);
    docSearchTimerRef.current = setTimeout(() => {
      loadDocuments({ page: 1, q: value }).catch((err) =>
        notify("error", "Failed to search documents", err instanceof Error ? err.message : undefined)
      );
    }, 240);
  };

  const handleGlobalSearchChange = (value: string) => {
    setGlobalSearch(value);
    if (activeTab === "users") {
      handleUsersSearchChange(value);
    } else if (activeTab === "keys") {
      handleKeysSearchChange(value);
    } else if (activeTab === "documents") {
      handleDocsSearchChange(value);
    } else if (activeTab === "overview" || activeTab === "usage") {
      if (value.trim() && activeTab === "overview") {
        setActiveTab("usage");
      }
      handleUsageSearchChange(value);
    }
  };

  const handleSignOut = async () => {
    await logoutAdmin().catch(() => undefined);
    setMe(null);
    setAuthError("");
    notify("info", "Signed out");
  };

  const handleRefreshAll = async () => {
    try {
      setAiRefreshSignal((n) => n + 1);
      await loadAll();
      notify("success", "Dashboard refreshed");
    } catch (err) {
      notify(
        "error",
        "Refresh failed",
        err instanceof Error ? err.message : "Could not refresh data."
      );
    }
  };

  if (!booted) {
    return (
      <div className="fq-admin-loading">
        Connecting to FeelIQ Admin Control Plane...
      </div>
    );
  }

  if (!me) {
    return (
      <AdminLogin
        adminConfigured={adminConfigured}
        initialError={authError}
        onSuccess={async (loginRes) => {
          setAuthError("");
          await loadAll({ resetPages: true });
          setMe(loginRes.admin);
          notify("success", "Signed in", loginRes.admin.email);
        }}
      />
    );
  }

  const navItems: AdminNavItem[] = [
    {
      id: "overview",
      label: "Overview",
      icon: <LayoutDashboard size={18} aria-hidden="true" />,
      showInTopTabs: true,
    },
    {
      id: "users",
      label: "Users",
      icon: <Users size={18} aria-hidden="true" />,
      showInTopTabs: true,
    },
    {
      id: "keys",
      label: "API Keys",
      icon: <KeyRound size={18} aria-hidden="true" />,
      showInTopTabs: true,
    },
    {
      id: "ai-models",
      label: "AI Models",
      icon: <Cpu size={18} aria-hidden="true" />,
      showInTopTabs: true,
    },
    {
      id: "ai-analytics",
      label: "AI Analytics",
      icon: <BarChart3 size={18} aria-hidden="true" />,
      showInTopTabs: true,
    },
    {
      id: "usage",
      label: "Audit",
      icon: <Activity size={18} aria-hidden="true" />,
      showInTopTabs: true,
    },
    {
      id: "documents",
      label: "Documents",
      icon: <FileText size={18} aria-hidden="true" />,
    },
    {
      id: "security",
      label: "Security",
      icon: <Shield size={18} aria-hidden="true" />,
    },
    {
      id: "status",
      label: "System",
      icon: <ServerCog size={18} aria-hidden="true" />,
    },
    {
      id: "settings",
      label: "Settings",
      icon: <SlidersHorizontal size={18} aria-hidden="true" />,
      showInTopTabs: true,
    },
  ];

  const hour = new Date().getHours();
  const timeGreeting =
    hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";
  const adminFirstName =
    (me.display_name || me.email.split("@")[0] || "Admin").split(" ")[0];
  const topbarHeading =
    activeTab === "overview"
      ? `${timeGreeting}, ${adminFirstName}`
      : TAB_TITLES[activeTab];
  const topbarSubline =
    activeTab === "overview"
      ? (metrics?.failed_calls_24h ?? 0) > 0
        ? `${metrics?.failed_calls_24h} alert(s) in last 24h`
        : "All systems operational"
      : undefined;

  return (
    <AdminShell
      items={navItems}
      activeId={activeTab}
      onSelect={(id) => setActiveTab(id as AdminTabId)}
      title={topbarHeading}
      subtitle={topbarSubline}
      adminName={me.display_name || adminFirstName}
      adminEmail={me.email}
      searchValue={globalSearch}
      onSearchChange={handleGlobalSearchChange}
      searchInputRef={globalSearchInputRef}
      refreshing={overviewLoading}
      onRefresh={handleRefreshAll}
      hasAlert={Boolean(
        (metrics?.pending_users ?? 0) > 0 || (metrics?.failed_calls_24h ?? 0) > 0
      )}
      onOpenAlerts={() => setActiveTab("usage")}
      onOpenProfile={() => setActiveTab("security")}
      onSignOut={handleSignOut}
    >
      {activeTab === "overview" ? (
        <OverviewTab
          metrics={metrics}
          recentActivities={recentActivities}
          aiProviders={aiProvidersSummary}
          aiMasterStatus={aiMasterStatus}
          loading={overviewLoading}
          onRefresh={handleRefreshAll}
          onViewUsage={() => setActiveTab("usage")}
          onOpenAiModels={() => setActiveTab("ai-models")}
          onOpenKeys={() => setActiveTab("keys")}
        />
      ) : null}

      {activeTab === "users" ? (
        <UsersTab
          users={users}
          total={usersTotal}
          page={usersPage}
          pageSize={PAGE_SIZE}
          loading={usersLoading}
          search={userSearch}
          statusFilter={userStatusFilter}
          approvalFilter={userApprovalFilter}
          onSearchChange={handleUsersSearchChange}
          onStatusFilterChange={(status) => {
            setUserStatusFilter(status);
            setUsersPage(1);
            queryRef.current.userStatusFilter = status;
            queryRef.current.usersPage = 1;
            loadUsers({ page: 1, status }).catch((err) =>
              notify("error", "Failed to filter users", err instanceof Error ? err.message : undefined)
            );
          }}
          onApprovalFilterChange={(approval) => {
            setUserApprovalFilter(approval);
            setUsersPage(1);
            queryRef.current.userApprovalFilter = approval;
            queryRef.current.usersPage = 1;
            loadUsers({ page: 1, approval }).catch((err) =>
              notify("error", "Failed to filter users", err instanceof Error ? err.message : undefined)
            );
          }}
          onPageChange={(nextPage) => {
            setUsersPage(nextPage);
            queryRef.current.usersPage = nextPage;
            loadUsers({ page: nextPage }).catch((err) =>
              notify("error", "Failed to load page", err instanceof Error ? err.message : undefined)
            );
          }}
          onMutated={async () => {
            await Promise.all([loadMetrics(), loadUsers(), loadKeys(), loadUsage()]);
          }}
          onNotify={notify}
        />
      ) : null}

      {activeTab === "keys" ? (
        <KeysTab
          keys={keys}
          total={keysTotal}
          page={keysPage}
          pageSize={PAGE_SIZE}
          loading={keysLoading}
          search={keySearch}
          statusFilter={keyStatusFilter}
          scopeFilter={keyScopeFilter}
          onSearchChange={handleKeysSearchChange}
          onStatusFilterChange={(status) => {
            setKeyStatusFilter(status);
            setKeysPage(1);
            queryRef.current.keyStatusFilter = status;
            queryRef.current.keysPage = 1;
            loadKeys({ page: 1, status }).catch((err) =>
              notify("error", "Failed to filter keys", err instanceof Error ? err.message : undefined)
            );
          }}
          onScopeFilterChange={(scope) => {
            setKeyScopeFilter(scope);
            setKeysPage(1);
            queryRef.current.keyScopeFilter = scope;
            queryRef.current.keysPage = 1;
            loadKeys({ page: 1, scope }).catch((err) =>
              notify("error", "Failed to filter keys", err instanceof Error ? err.message : undefined)
            );
          }}
          onPageChange={(nextPage) => {
            setKeysPage(nextPage);
            queryRef.current.keysPage = nextPage;
            loadKeys({ page: nextPage }).catch((err) =>
              notify("error", "Failed to load page", err instanceof Error ? err.message : undefined)
            );
          }}
          onMutated={async () => {
            await Promise.all([loadMetrics(), loadKeys(), loadUsers(), loadUsage()]);
          }}
          onNotify={notify}
        />
      ) : null}

      {activeTab === "usage" ? (
        <UsageTab
          activities={activities}
          total={activitiesTotal}
          page={activitiesPage}
          pageSize={PAGE_SIZE}
          loading={activitiesLoading}
          search={usageSearch}
          kindFilter={usageKindFilter}
          successFilter={usageSuccessFilter}
          onSearchChange={handleUsageSearchChange}
          onKindFilterChange={(kind) => {
            setUsageKindFilter(kind);
            setActivitiesPage(1);
            queryRef.current.usageKindFilter = kind;
            queryRef.current.activitiesPage = 1;
            loadUsage({ page: 1, kind }).catch((err) =>
              notify("error", "Failed to filter usage", err instanceof Error ? err.message : undefined)
            );
          }}
          onSuccessFilterChange={(success) => {
            setUsageSuccessFilter(success);
            setActivitiesPage(1);
            queryRef.current.usageSuccessFilter = success;
            queryRef.current.activitiesPage = 1;
            loadUsage({ page: 1, success }).catch((err) =>
              notify("error", "Failed to filter usage", err instanceof Error ? err.message : undefined)
            );
          }}
          onPageChange={(nextPage) => {
            setActivitiesPage(nextPage);
            queryRef.current.activitiesPage = nextPage;
            loadUsage({ page: nextPage }).catch((err) =>
              notify("error", "Failed to load page", err instanceof Error ? err.message : undefined)
            );
          }}
          onRefresh={() => {
            loadUsage().catch((err) =>
              notify("error", "Failed to refresh usage", err instanceof Error ? err.message : undefined)
            );
          }}
          onNotify={notify}
        />
      ) : null}

      {activeTab === "documents" ? (
        <DocumentsTab
          documents={documents}
          total={docsTotal}
          page={docsPage}
          pageSize={PAGE_SIZE}
          loading={docsLoading}
          search={docSearch}
          onSearchChange={handleDocsSearchChange}
          onPageChange={(nextPage) => {
            setDocsPage(nextPage);
            queryRef.current.docsPage = nextPage;
            loadDocuments({ page: nextPage }).catch((err) =>
              notify("error", "Failed to load documents", err instanceof Error ? err.message : undefined)
            );
          }}
          onRefresh={() => {
            loadDocuments().catch((err) =>
              notify("error", "Failed to refresh documents", err instanceof Error ? err.message : undefined)
            );
          }}
          onMutated={async () => {
            await Promise.all([loadMetrics(), loadDocuments(), loadSecurityAndStatus(), loadUsage()]);
          }}
          onNotify={notify}
        />
      ) : null}

      {activeTab === "ai-models" ? (
        <AiManagementTab refreshSignal={aiRefreshSignal} onNotify={notify} />
      ) : null}

      {activeTab === "ai-analytics" ? (
        <AiAnalyticsTab refreshSignal={aiRefreshSignal} onNotify={notify} />
      ) : null}

      {activeTab === "settings" ? (
        <SettingsTab
          settings={platformSettings}
          onSaved={(updated) => {
            setPlatformSettings(updated);
            loadMetrics().catch(() => undefined);
            loadSecurityAndStatus().catch(() => undefined);
          }}
          onNotify={notify}
        />
      ) : null}

      {activeTab === "security" ? (
        <SecurityAndAdminsTab
          me={me}
          sessions={sessions}
          lockouts={lockouts}
          admins={admins}
          loading={securityLoading}
          onMutated={async () => {
            await Promise.all([loadMetrics(), loadSecurityAndStatus(), loadUsage()]);
          }}
          onSignedOutAll={() => setMe(null)}
          onNotify={notify}
        />
      ) : null}

      {activeTab === "status" ? (
        <SystemStatusTab
          systemStatus={systemStatus}
          loading={statusLoading}
          onRefresh={() => {
            loadSecurityAndStatus().catch((err) =>
              notify("error", "Failed to refresh status", err instanceof Error ? err.message : undefined)
            );
          }}
        />
      ) : null}
    </AdminShell>
  );
}
