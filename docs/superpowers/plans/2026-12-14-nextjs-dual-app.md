# FeelIQ Next.js Dual-App Frontend Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Convert FeelIQ's four standalone HTML/CSS UIs (`index.html`, `studio.html`, `mcp_docs.html`, `admin_dashboard.html`) into two modular, customizable Next.js App Router applications (`web/` and `admin-web/`) sharing a centralized `@feeliq/ui` design system and custom socket-IP Node streaming proxies fronting FastAPI (`mcp-api` `:8000` and `admin-api` `:8001`).

**Architecture:** Root npm workspaces (`packages/ui`, `web`, `admin-web`) build on Next.js 15 App Router + TypeScript + Tailwind CSS v4 with centralized FeelIQ CSS variables. Both `web/` and `admin-web/` boot through thin Node HTTP entrypoints (`server.mjs`) that stream backend endpoints without buffering (`>= 300s` timeout), strip spoofed `X-Forwarded-For` headers using real socket peer IPs (`TRUST_UPSTREAM_PROXY=false` default), and preserve `Set-Cookie`, CSRF, MCP session, and CSV download headers. FastAPI stays untouched in Python (`mcp_api_main.py`, `admin_main.py`) with legacy HTML fallback routes preserved for backend test compatibility.

**Tech Stack:** Next.js 15 (App Router, `output: "standalone"`), React 19, TypeScript 5, Tailwind CSS v4, `lucide-react`, `@lottiefiles/dotlottie-wc` (CDN for landing page), Node `22-alpine` (Docker) / Node `24` (host), built-in `node:test` runner + Python `pytest`.

**Spec:** `docs/superpowers/specs/2026-12-14-nextjs-dual-app-design.md`

## Global Constraints

- npm workspaces at repo root: `["packages/*", "web", "admin-web"]`; Node `24.x` local / `node:22-alpine` in Docker.
- Both Next.js apps set `output: "standalone"`, `images: { unoptimized: true }`, and `transpilePackages: ["@feeliq/ui"]`.
- FeelIQ Design System tokens: `--color-brand: #004aad`, `--color-brand-hover: #003a8c`, `--color-accent: #ffa51f`, `--color-ink: #060606`, `--color-surface: #ffffff`, `--color-subtle: #f6f8fc`, `--color-border: #e2e8f2`, `--color-ok: #047857`, `--color-err: #b91c1c`, `--color-warn: #c2410c`; fonts `Poppins` and `JetBrains Mono` via `next/font/google`.
- Never put Admin Console routes inside `web/`; `admin-web` stays isolated on `:3001` (`127.0.0.1:${ADMIN_PORT:-8001}` in Compose).
- `server.mjs` strips untrusted `X-Forwarded-For` and forwards normalized `req.socket.remoteAddress` unless `TRUST_UPSTREAM_PROXY=true`; Compose sets `TRUST_PROXY_HEADERS=true` on `mcp-api` and `admin-api`.
- Landing page Lottie animations load strictly from CDN (`unpkg.com/@lottiefiles/dotlottie-wc@latest` + `lottie.host`).
- No emojis in `mcp/docs` or `admin-web`; preserve Python FastAPI business logic & legacy HTML routes unchanged.

## Review Focus

1. **Spoofed `X-Forwarded-For` on direct `0.0.0.0:8000` exposure:** Caller supplies `X-Forwarded-For: 127.0.0.1` when `TRUST_UPSTREAM_PROXY=false` -> proxy must replace header with real peer IP (stripping `::ffff:`) -> verified in Task 1 (`packages/ui/tests/proxy.test.mjs`).
2. **Long-running unbuffered SSE / chunked streams & multi-`Set-Cookie` headers:** Proxying `POST /mcp` streams and `/studio/api/login` cookies must pass chunks immediately without truncation and preserve array `Set-Cookie` headers + `300s` socket timeout -> verified in Task 1 (`packages/ui/tests/proxy.test.mjs`).
3. **Slash/colon paths in Admin lockout deletion:** `DELETE /admin/security/lockouts/email%3Auser%40example.com` or `ip%3A10.0.0.1` must preserve raw `req.url` without double-decoding -> verified in Task 6 (`admin-web/tests/routes.test.mjs`).
4. **Studio CSRF cookie forwarding & gated signup states:** Mutations must read `feeliq_studio_csrf` and send `X-CSRF-Token`, while `/studio` respects `allow_public_signup`, `require_signup_approval`, and `maintenance_mode` -> verified in Task 4 (`web/tests/studioClient.test.mjs`).
5. **Malformed or circular OpenAPI `$ref` schemas in MCP Docs:** `resolveSchema()` and `sampleFromSchema()` must guard against missing/cyclic refs without infinite recursion -> verified in Task 5 (`web/tests/openapiDocs.test.mjs`).

---

### Task 1: Root npm Workspaces, Proxy Helper & `@feeliq/ui` Design System

**Files:**
- Create: `package.json`
- Modify: `.gitignore:1-8`
- Create: `packages/ui/package.json`
- Create: `packages/ui/tsconfig.json`
- Create: `packages/ui/src/server/proxy.mjs`
- Test: `packages/ui/tests/proxy.test.mjs`
- Create: `packages/ui/src/styles/tokens.css`
- Create: `packages/ui/src/components/Button.tsx`
- Create: `packages/ui/src/components/Card.tsx`
- Create: `packages/ui/src/components/Input.tsx`
- Create: `packages/ui/src/components/Modal.tsx`
- Create: `packages/ui/src/components/Drawer.tsx`
- Create: `packages/ui/src/components/DataTable.tsx`
- Create: `packages/ui/src/components/Toast.tsx`
- Create: `packages/ui/src/components/CodeTerminal.tsx`
- Create: `packages/ui/src/components/TelemetryChart.tsx`
- Create: `packages/ui/src/components/AppShell.tsx`
- Create: `packages/ui/src/index.ts`

**Interfaces:**
- Produces (`packages/ui/src/server/proxy.mjs`):
  - `normalizePeerIp(remoteAddress: string | undefined): string`
  - `buildForwardedHeaders(incomingHeaders: Record<string, string | string[] | undefined>, remoteAddress: string | undefined, trustUpstreamProxy: boolean): Record<string, string | string[]>`
  - `proxyHttpRequest(req: IncomingMessage, res: ServerResponse, options: { targetOrigin: string; trustUpstreamProxy: boolean; timeoutMs?: number }): Promise<void>`
- Produces (`@feeliq/ui`): CSS tokens (`tokens.css`) and typed React primitives (`Button`, `Card`, `Badge`, `Input`, `Select`, `Textarea`, `Modal`, `Drawer`, `DataTable`, `ToastProvider`, `useToast`, `StatCard`, `CodeTerminal`, `TelemetryChart`, `AppShell`).

- [ ] **Step 1: Initialize root workspace `package.json`, update `.gitignore`, and scaffold `packages/ui/package.json` + `tsconfig.json`**

Add root `"workspaces": ["packages/*", "web", "admin-web"]` with scripts `dev`, `build`, `test`, `typecheck`. Add `node_modules/`, `.next/`, `out/`, and `.env*.local` to `.gitignore`. Give `@feeliq/ui` `exports` for `.`, `./styles/tokens.css`, and `./server/proxy`.

- [ ] **Step 2: Write the failing proxy unit tests in `packages/ui/tests/proxy.test.mjs`**

```js
import test from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import { normalizePeerIp, buildForwardedHeaders, proxyHttpRequest } from "../src/server/proxy.mjs";

test("normalizePeerIp strips IPv4-mapped IPv6 prefix", () => {
  assert.equal(normalizePeerIp("::ffff:192.168.1.40"), "192.168.1.40");
  assert.equal(normalizePeerIp("::1"), "::1");
});

test("buildForwardedHeaders strips spoofed X-Forwarded-For when trustUpstreamProxy is false", () => {
  const out = buildForwardedHeaders({ "x-forwarded-for": "127.0.0.1, 10.0.0.1", host: "localhost:8000" }, "::ffff:203.0.113.9", false);
  assert.equal(out["x-forwarded-for"], "203.0.113.9");
  assert.equal(out.host, undefined);
});

test("buildForwardedHeaders preserves upstream X-Forwarded-For when trustUpstreamProxy is true", () => {
  const out = buildForwardedHeaders({ "x-forwarded-for": "198.51.100.7" }, "::ffff:172.18.0.5", true);
  assert.equal(out["x-forwarded-for"], "198.51.100.7, 172.18.0.5");
});

test("proxyHttpRequest streams chunked response and preserves multi Set-Cookie headers", async () => {
  const upstream = http.createServer((req, res) => {
    res.writeHead(201, {
      "Content-Type": "text/event-stream",
      "Set-Cookie": ["a=1; HttpOnly", "b=2; Path=/"],
      "X-Forwarded-Echo": String(req.headers["x-forwarded-for"] || ""),
    });
    res.write("data: one\n\n");
    setTimeout(() => { res.end("data: two\n\n"); }, 20);
  });
  await new Promise(r => upstream.listen(0, "127.0.0.1", r));
  const targetOrigin = `http://127.0.0.1:${upstream.address().port}`;
  const proxy = http.createServer((req, res) => {
    proxyHttpRequest(req, res, { targetOrigin, trustUpstreamProxy: false, timeoutMs: 5000 });
  });
  await new Promise(r => proxy.listen(0, "127.0.0.1", r));
  try {
    const resp = await fetch(`http://127.0.0.1:${proxy.address().port}/mcp`, {
      method: "POST",
      headers: { "X-Forwarded-For": "1.2.3.4" },
      body: "{}",
    });
    assert.equal(resp.status, 201);
    assert.equal(resp.headers.get("x-forwarded-echo"), "127.0.0.1");
    assert.equal(resp.headers.getSetCookie().length, 2);
    assert.equal(await resp.text(), "data: one\n\ndata: two\n\n");
  } finally {
    upstream.close();
    proxy.close();
  }
});
```

- [ ] **Step 3: Run failing proxy tests**

Run: `node --test packages/ui/tests/proxy.test.mjs`
Expected: FAIL with module not found for `../src/server/proxy.mjs`.

- [ ] **Step 4: Implement `packages/ui/src/server/proxy.mjs`**

Implement `normalizePeerIp`, `buildForwardedHeaders`, and `proxyHttpRequest` using Node `http`/`https` `.request()` + pipe streaming (`timeoutMs` defaulting to `300_000`), preserving raw `req.url`, multi-value headers (`set-cookie`), and forwarding upstream errors as HTTP `502` JSON when upstream refuses connection.

- [ ] **Step 5: Run proxy tests to verify pass**

Run: `node --test packages/ui/tests/proxy.test.mjs`
Expected: PASS (`4/4`).

- [ ] **Step 6: Create `packages/ui/src/styles/tokens.css` and shared `@feeliq/ui` components**

Implement tokens (`#004aad`, `#ffa51f`, `#060606`, `#ffffff`, `#f6f8fc`, `#e2e8f2`, `#047857`, `#b91c1c`, `#c2410c`) and accessible typed components (`Button`, `Card`, `Badge`, `Input`, `Select`, `Textarea`, `Modal`, `Drawer`, `DataTable`, `ToastProvider`/`useToast`, `StatCard`, `CodeTerminal`, `TelemetryChart`, `AppShell`) exported from `packages/ui/src/index.ts`.

- [ ] **Step 7: Install React/TS dev dependencies in `@feeliq/ui` and run `tsc --noEmit`**

Run: `npm install && npm --workspace=@feeliq/ui run typecheck`
Expected: exit `0`, zero TypeScript errors.

- [ ] **Step 8: Commit Task 1**

```bash
git add package.json .gitignore packages/ui
git commit -m "feat(ui): scaffold npm workspace, streaming socket-IP proxy, and @feeliq/ui design system"
```

---

### Task 2: `web/` Next.js App Scaffold, `web/server.mjs` Proxy & Assets

**Files:**
- Create: `web/package.json`
- Create: `web/next.config.ts`
- Create: `web/tsconfig.json`
- Create: `web/src/lib/routes.mjs`
- Test: `web/tests/routes.test.mjs`
- Create: `web/server.mjs`
- Create: `web/src/app/globals.css`
- Create: `web/src/app/layout.tsx`
- Copy assets: `mcp-server/app/assets/*` -> `web/public/assets/*` (7 files)

**Interfaces:**
- Consumes: `packages/ui/src/server/proxy.mjs` (`proxyHttpRequest`), `@feeliq/ui` (`ToastProvider`, `tokens.css`).
- Produces (`web/src/lib/routes.mjs`): `shouldProxyToMcpApi(pathname: string): boolean`.
- Produces (`web/server.mjs`): Custom Node server listening on `PORT` (`3000`) & `HOSTNAME` (`0.0.0.0`), proxying backend paths cleanly to `MCP_API_INTERNAL_URL` (`http://127.0.0.1:8000` default) and handing UI routes (`/`, `/studio`, `/studio/login`, `/mcp/docs`, `/_next/*`, `/assets/*`) to Next.js.

- [ ] **Step 1: Write failing route matcher test in `web/tests/routes.test.mjs`**

```js
import test from "node:test";
import assert from "node:assert/strict";
import { shouldProxyToMcpApi } from "../src/lib/routes.mjs";

test("shouldProxyToMcpApi matches API/MCP endpoints and leaves UI routes to Next.js", () => {
  for (const p of ["/studio/api/login", "/mcp", "/mcp/", "/mcp/tools/find_free_faculty", "/mcp/auth-check", "/mcp/whoami", "/openapi.json", "/health", "/api/pages/123/image"]) {
    assert.equal(shouldProxyToMcpApi(p), true, p);
  }
  for (const p of ["/", "/studio", "/studio/login", "/mcp/docs", "/assets/feeliq-logo.png", "/_next/static/chunk.js"]) {
    assert.equal(shouldProxyToMcpApi(p), false, p);
  }
});
```

- [ ] **Step 2: Run failing route test**

Run: `node --test web/tests/routes.test.mjs`
Expected: FAIL with module not found.

- [ ] **Step 3: Implement `web/src/lib/routes.mjs` and scaffold `web/` config (`package.json`, `next.config.ts`, `tsconfig.json`, `server.mjs`, `globals.css`, `layout.tsx`) and copy assets**

`layout.tsx` configures `Poppins` (`400`, `500`, `600`, `700`) and `JetBrains_Mono` (`400`, `500`, `600`) via `next/font/google`, emblem icon `/assets/feeliq-emblem.png`, and wraps children in `ToastProvider`. `web/package.json` uses `"dev": "node server.mjs"` and `"start": "node server.mjs"` (loading standalone handler when `NODE_ENV=production` or `next()` in dev).

- [ ] **Step 4: Run route tests and install packages**

Run: `npm install && node --test web/tests/routes.test.mjs`
Expected: PASS.

- [ ] **Step 5: Commit Task 2**

```bash
git add web package-lock.json
git commit -m "feat(web): scaffold Next.js 15 app, socket-IP proxy server, and FeelIQ assets"
```

---

### Task 3: Landing Page (`web` `/`) with Modular Sections & CDN Lottie

**Files:**
- Create: `web/src/features/landing/LottiePlayer.tsx`
- Create: `web/src/features/landing/LandingNav.tsx`
- Create: `web/src/features/landing/HeroSection.tsx`
- Create: `web/src/features/landing/CapabilitiesSection.tsx`
- Create: `web/src/features/landing/McpEngineSection.tsx`
- Create: `web/src/features/landing/IntegrationsSection.tsx`
- Create: `web/src/features/landing/SecurityAndCta.tsx`
- Create: `web/src/app/page.tsx`

**Interfaces:**
- Consumes: `@feeliq/ui` (`Button`, `Drawer`), `public/assets/*`, CDN Lottie URLs (`@lottiefiles/dotlottie-wc@latest` + all 5 `lottie.host` sources from `mcp-server/app/index.html`).

- [ ] **Step 1: Create `LottiePlayer.tsx` (`"use client"`)**

Loads `https://unpkg.com/@lottiefiles/dotlottie-wc@latest/dist/dotlottie-wc.js` cleanly once via Next.js `<Script strategy="afterInteractive" type="module">` (or module effect) and renders `<dotlottie-wc src={src} autoplay loop ... />` with `tsconfig` JSX intrinsic support so TypeScript passes strictly.

- [ ] **Step 2: Build modular landing sections matching FeelIQ V10 design tokens & assets**

Create `LandingNav` (responsive mobile `Drawer` + `Open Studio` -> `/studio` + `MCP-API Docs` -> `/mcp/docs` in new tab), `HeroSection` (2 flanking Lottie animations + interactive hero deck), `CapabilitiesSection` (`semester-grids.png`, `faculty-timelines.jpg`, `files-icon.png`, `free-slot-match.png`, `rooms-labs.jpg` + `QsnCoN9UYk.lottie`), `McpEngineSection` (clickable prompt pills switching live MCP output + `nwiu1BNJIK.lottie` & `D5KTJxUtC0.lottie` workflow cards), `IntegrationsSection` (AI client grid), `SecurityAndCta`, and wire into `web/src/app/page.tsx`.

- [ ] **Step 3: Typecheck & build `web`**

Run: `npm --workspace=web run typecheck && npm --workspace=web run build`
Expected: exit `0`, `/` compiles cleanly.

- [ ] **Step 4: Commit Task 3**

```bash
git add web/src
git commit -m "feat(web): implement modular Next.js Landing Page with FeelIQ tokens and CDN Lottie"
```

---

### Task 4: Developer Studio (`web` `/studio` & `/studio/login`)

**Files:**
- Create: `web/src/features/studio/studioClient.ts`
- Test: `web/tests/studioClient.test.mjs`
- Create: `web/src/features/studio/OverviewTab.tsx`
- Create: `web/src/features/studio/ApiKeysTab.tsx`
- Create: `web/src/features/studio/UsageTab.tsx`
- Create: `web/src/features/studio/PlaygroundTab.tsx`
- Create: `web/src/features/studio/AccountTab.tsx`
- Create: `web/src/features/studio/StudioApp.tsx`
- Create: `web/src/app/studio/page.tsx`
- Create: `web/src/app/studio/login/page.tsx`

**Interfaces:**
- Consumes: `@feeliq/ui` (`AppShell`, `Card`, `StatCard`, `DataTable`, `Button`, `Input`, `Select`, `Modal`, `Drawer`, `TelemetryChart`, `CodeTerminal`, `useToast`).
- Produces (`web/src/features/studio/studioClient.ts`):
  - `readCsrfToken(cookieString: string): string`
  - `buildStudioHeaders(method: string, cookieString: string): Record<string, string>`
  - Typed API wrappers calling `/studio/api/*` (`getPublicConfig`, `signup`, `login`, `logout`, `getMe`, `updateAccount`, `getOverview`, `listKeys`, `createKey`, `updateKey`, `rotateKey`, `revokeKey`, `deleteKey`, `listUsage`, `listTimetables`, `runPlayground`).

- [ ] **Step 1: Write failing CSRF & client helper tests in `web/tests/studioClient.test.mjs`**

```js
import test from "node:test";
import assert from "node:assert/strict";
import { readCsrfToken, buildStudioHeaders } from "../src/features/studio/studioHeaders.mjs";

test("readCsrfToken extracts decoded feeliq_studio_csrf value", () => {
  assert.equal(readCsrfToken("foo=1; feeliq_studio_csrf=tok_abc%2B123; other=2"), "tok_abc+123");
  assert.equal(readCsrfToken(""), "");
});

test("buildStudioHeaders attaches X-CSRF-Token only on mutating requests", () => {
  const getHdrs = buildStudioHeaders("GET", "feeliq_studio_csrf=xyz");
  assert.equal(getHdrs["X-CSRF-Token"], undefined);
  const postHdrs = buildStudioHeaders("POST", "feeliq_studio_csrf=xyz");
  assert.equal(postHdrs["X-CSRF-Token"], "xyz");
  assert.equal(postHdrs["Content-Type"], "application/json");
});
```

- [ ] **Step 2: Run failing CSRF test**

Run: `node --test web/tests/studioClient.test.mjs`
Expected: FAIL with module not found.

- [ ] **Step 3: Implement `studioHeaders.mjs` + `studioClient.ts` and all 5 modular Studio views**

Ensure full feature parity with `studio.html`: public config gating (`allow_public_signup`, `require_signup_approval`, `maintenance_mode`, `platform_announcement`), no "Landing Page" sidebar link regression, full key lifecycle (`create`, `edit` policy/CIDR/rate/expiry, `rotate` with grace window, `revoke`, permanent `delete` with `Modal` confirmation, one-time secret reveal box), interactive `PlaygroundTab` + copyable 8-client configs (`Claude Code`, `Claude Desktop`, `Gemini CLI`, `OpenCode`, `Cursor`, `VS Code`, `Codex CLI`, `Windsurf`), `UsageTab` pagination/filter, and `AccountTab`.

- [ ] **Step 4: Run Studio tests, TypeScript check, and production build**

Run: `node --test web/tests/studioClient.test.mjs && npm --workspace=web run typecheck && npm --workspace=web run build`
Expected: all PASS, exit `0`.

- [ ] **Step 5: Commit Task 4**

```bash
git add web/src web/tests
git commit -m "feat(studio): convert Developer Studio UI to modular Next.js App Router views"
```

---

### Task 5: Interactive MCP API Documentation (`web` `/mcp/docs`)

**Files:**
- Create: `web/src/features/docs/openapiDocs.mjs`
- Test: `web/tests/openapiDocs.test.mjs`
- Create: `web/src/features/docs/connectors.ts`
- Create: `web/src/features/docs/DocsSidebar.tsx`
- Create: `web/src/features/docs/DocsCenter.tsx`
- Create: `web/src/features/docs/DocsTerminalPane.tsx`
- Create: `web/src/features/docs/McpDocsApp.tsx`
- Create: `web/src/app/mcp/docs/page.tsx`

**Interfaces:**
- Produces (`openapiDocs.mjs`): `resolveSchema(schema, components, visited?)`, `sampleFromSchema(schema, components)`, `classifyToolGroup(toolName)`.
- Consumes: live `/openapi.json`, `/mcp/auth-check`, `/mcp`, `/mcp/tools/{name}`, `/studio` link.

- [ ] **Step 1: Write failing OpenAPI schema/classifier tests in `web/tests/openapiDocs.test.mjs`**

```js
import test from "node:test";
import assert from "node:assert/strict";
import { resolveSchema, sampleFromSchema, classifyToolGroup } from "../src/features/docs/openapiDocs.mjs";

test("resolveSchema handles cyclic $ref without infinite recursion", () => {
  const schemas = { Node: { type: "object", properties: { next: { $ref: "#/components/schemas/Node" }, day: { type: "string" } }, required: ["day"] } };
  const sample = sampleFromSchema({ $ref: "#/components/schemas/Node" }, schemas);
  assert.equal(sample.day, "Monday");
  assert.equal(resolveSchema({ $ref: "#/components/schemas/Missing" }, schemas).type, undefined);
});

test("classifyToolGroup maps MCP tools cleanly", () => {
  assert.equal(classifyToolGroup("upload_pdf"), "Ingestion & Documents");
  assert.equal(classifyToolGroup("find_free_faculty"), "Schedule Intelligence");
  assert.equal(classifyToolGroup("export_campus_schedule_report"), "Workbook Exports");
});
```

- [ ] **Step 2: Run failing OpenAPI docs test**

Run: `node --test web/tests/openapiDocs.test.mjs`
Expected: FAIL with module not found.

- [ ] **Step 3: Implement `openapiDocs.mjs`, `connectors.ts`, and clean Unix-style `/mcp/docs` components**

Keep zero emojis/badges, preserve the sticky 3-part left rail (`278px`, search + `Ctrl+K` + clear, `all`/`read`/`extract`/`approve` segmented scope filter, collapsible group chevrons with counts & vertical tree lines, bottom count + `Collapse all`/`Expand all`), exclude `check_backend_status`, support clickable AI client logo cards + code reveal, and macOS Terminal `Try` pane with inline editable auto-sizing payload + Bearer key save/verify (`/mcp/auth-check`).

- [ ] **Step 4: Run tests, typecheck, and build `web`**

Run: `node --test web/tests/openapiDocs.test.mjs && npm --workspace=web run typecheck && npm --workspace=web run build`
Expected: PASS, exit `0`.

- [ ] **Step 5: Commit Task 5**

```bash
git add web/src web/tests
git commit -m "feat(docs): convert MCP API Reference and Terminal Playground to Next.js"
```

---

### Task 6: `admin-web/` Next.js App & Full Native Admin Console

**Files:**
- Create: `admin-web/package.json`
- Create: `admin-web/next.config.ts`
- Create: `admin-web/tsconfig.json`
- Create: `admin-web/src/lib/routes.mjs`
- Test: `admin-web/tests/routes.test.mjs`
- Create: `admin-web/server.mjs`
- Create: `admin-web/src/app/globals.css`
- Create: `admin-web/src/app/layout.tsx`
- Copy assets: `mcp-server/app/assets/feeliq-logo.png`, `feeliq-emblem.png` -> `admin-web/public/assets/`
- Create: `admin-web/src/features/admin/adminClient.ts`
- Create: `admin-web/src/features/admin/AdminLogin.tsx`
- Create: `admin-web/src/features/admin/OverviewTab.tsx`
- Create: `admin-web/src/features/admin/UsersTab.tsx`
- Create: `admin-web/src/features/admin/KeysTab.tsx`
- Create: `admin-web/src/features/admin/UsageTab.tsx`
- Create: `admin-web/src/features/admin/DocumentsTab.tsx`
- Create: `admin-web/src/features/admin/SettingsTab.tsx`
- Create: `admin-web/src/features/admin/SecurityAndAdminsTab.tsx`
- Create: `admin-web/src/features/admin/SystemStatusTab.tsx`
- Create: `admin-web/src/features/admin/AdminConsoleApp.tsx`
- Create: `admin-web/src/app/page.tsx`

**Interfaces:**
- Consumes: `packages/ui/src/server/proxy.mjs`, `@feeliq/ui`, `ADMIN_API_INTERNAL_URL` (`http://127.0.0.1:8001` default).
- Produces (`admin-web/src/lib/routes.mjs`): `shouldProxyToAdminApi(pathname: string): boolean`.

- [ ] **Step 1: Write failing route test in `admin-web/tests/routes.test.mjs`**

```js
import test from "node:test";
import assert from "node:assert/strict";
import { shouldProxyToAdminApi } from "../src/lib/routes.mjs";

test("shouldProxyToAdminApi proxies /admin/* including encoded lockouts and CSV export", () => {
  assert.equal(shouldProxyToAdminApi("/admin/login"), true);
  assert.equal(shouldProxyToAdminApi("/admin/usage/export"), true);
  assert.equal(shouldProxyToAdminApi("/admin/security/lockouts/email%3Auser%40example.com"), true);
  assert.equal(shouldProxyToAdminApi("/"), false);
  assert.equal(shouldProxyToAdminApi("/_next/static/app.js"), false);
});
```

- [ ] **Step 2: Run failing Admin route test**

Run: `node --test admin-web/tests/routes.test.mjs`
Expected: FAIL with module not found.

- [ ] **Step 3: Scaffold `admin-web` (`package.json`, `server.mjs`, `next.config.ts`, `layout.tsx`, `routes.mjs`) and copy brand assets**

Configure `server.mjs` to forward raw `req.url` to `ADMIN_API_INTERNAL_URL` using `proxyHttpRequest` (so `%3A`/`%40` in lockout keys and CSV `Content-Disposition` headers remain intact).

- [ ] **Step 4: Implement Admin Console modules in `admin-web/src/features/admin/`**

Maintain clean fixed-viewport `100vh` FeelIQ native desktop shell (`Overview`, `Users`, `API Keys`, `Usage & Audit`, `Documents`, `Platform Controls`, `Admins & Security`, `System Status`) with zero redundant topbar status/email badges, `DataTable` pagination, key `create`/`edit`/`rotate`/`revoke`/`delete`/`test`, Studio pending signup `approve`/`reject`, CSV download, lockout clear, and `sessionStorage` token auth (`ta_admin_session`).

- [ ] **Step 5: Install workspace links, run tests, typecheck, and production build**

Run: `npm install && node --test admin-web/tests/routes.test.mjs && npm --workspace=admin-web run typecheck && npm --workspace=admin-web run build`
Expected: PASS, exit `0`.

- [ ] **Step 6: Commit Task 6**

```bash
git add admin-web package-lock.json
git commit -m "feat(admin-web): build Next.js Admin Console and isolated /admin/* proxy"
```

---

### Task 7: Docker Compose Integration, Environment Templates & Full End-to-End Verification

**Files:**
- Create: `web/Dockerfile`
- Create: `admin-web/Dockerfile`
- Create: `.dockerignore` (root build context exclusion for Node/Python artifacts)
- Modify: `docker-compose.yml:1-110`
- Modify: `.env.example`
- Modify: `README.md`

**Interfaces:**
- Docker services: `ollama`, `ollama-init`, `mcp-api` (internal `8000`, `TRUST_PROXY_HEADERS=true`), `admin-api` (internal `8001`, `TRUST_PROXY_HEADERS=true`), `web` (`${MCP_API_BIND_ADDRESS:-127.0.0.1}:${MCP_API_PORT:-8000}:3000`), `admin-web` (`127.0.0.1:${ADMIN_PORT:-8001}:3001`).

- [ ] **Step 1: Create `web/Dockerfile` and `admin-web/Dockerfile` (multi-stage `node:22-alpine`) + root `.dockerignore`**

Build stage runs `npm ci` + `npm --workspace=<app> run build` from root workspace context; runner stage copies `<app>/.next/standalone`, `<app>/.next/static`, `<app>/public`, and `<app>/server.mjs`, running `node <app>/server.mjs`. Set root `.dockerignore` to exclude `node_modules`, `.venv`, `.git`, `mcp-server/data`, `.env`, `**/.next`, `**/tests`.

- [ ] **Step 2: Update `docker-compose.yml`, `.env.example`, and `README.md`**

Expose `mcp-api` (`8000`) & `admin-api` (`8001`) internally (`expose:` rather than host `ports:`, `TRUST_PROXY_HEADERS=true`), mount `web` on host port `${MCP_API_PORT:-8000}:3000` (`MCP_API_BIND_ADDRESS`) with healthcheck on `http://127.0.0.1:3000/health`, and mount `admin-web` on `127.0.0.1:${ADMIN_PORT:-8001}:3001` with healthcheck on `http://127.0.0.1:3001/admin/health`. Document `TRUST_UPSTREAM_PROXY=false` in `.env.example` and Next.js + FastAPI local/Docker dev instructions in `README.md`.

- [ ] **Step 3: Validate Docker Compose config, Node tests, Next builds, and Python backend tests**

Run:
1. `npm test && npm run typecheck && npm run build`
2. `docker compose config --quiet` (requires `BypassSandbox: true` on this Windows host)
3. `Push-Location mcp-server; .\.venv\Scripts\python.exe -m pytest tests\test_database_dual_mode.py tests\test_mcp_openapi.py tests\test_studio_api.py tests\test_stage3_schedules.py -q; Pop-Location`
Expected: all suites PASS cleanly with zero errors.

- [ ] **Step 4: Commit Task 7**

```bash
git add web/Dockerfile admin-web/Dockerfile .dockerignore docker-compose.yml .env.example README.md
git commit -m "feat(docker): wire Next.js web and admin-web apps into Compose and update docs"
```

---

### Self-Review Notes
- **Spec coverage:** Approach A (`web/` + `admin-web/` + `@feeliq/ui`) covered across Tasks 1–6; custom `server.mjs` tamper-proof socket-IP proxy & unbuffered streaming covered in Tasks 1, 2, 6, 7; CDN Lottie on `/` covered in Task 3; Docker Compose & `TRUST_PROXY_HEADERS=true` parity covered in Task 7; Review Focus edge cases #1–#5 pinned to explicit `node:test` suites in Tasks 1, 4, 5, and 6.
- **Type & signature consistency:** `normalizePeerIp`, `buildForwardedHeaders`, `proxyHttpRequest`, `shouldProxyToMcpApi`, `shouldProxyToAdminApi`, `readCsrfToken`, `buildStudioHeaders`, `resolveSchema`, `sampleFromSchema`, and `classifyToolGroup` share identical names and signatures between producers and tests.
