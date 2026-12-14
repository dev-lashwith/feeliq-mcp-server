# FeelIQ Next.js Dual-App Frontend & Design System Specification

**Date:** 2026-12-14  
**Status:** Approved (Approach A + Socket-IP Custom Server Proxy + CDN Lottie)  
**Selected Approach:** Approach A — Two Next.js Apps (`web/` + `admin-web/`) via npm Workspaces + Shared `@feeliq/ui` Design System

---

## 1. Intent, Goals & Constraints

### Why & What
Migrate all four existing raw HTML/CSS interfaces (`index.html`, `studio.html`, `mcp_docs.html`, and `admin_dashboard.html`) into a modular, **advanced, and fully designable Next.js App Router** frontend architecture using TypeScript, Tailwind CSS v4, and a shared FeelIQ design-token & component package (`@feeliq/ui`).

### Goals
1. **Fully Designable UI Architecture:** Centralize FeelIQ visual tokens (`#004aad` brand blue, `#ffa51f` warm gold, `#060606` ink, light/slate/dark surfaces, spacing/radii, `Poppins` + `JetBrains Mono`) and reusable UI primitives inside `packages/ui` so themes, layouts, and new screens can be customized cleanly across both apps.
2. **Preserve Strict Network & Security Isolation (Approach A):**
   - **`web/`** serves public-facing routes (`/`, `/studio`, `/studio/login`, `/mcp/docs`) and proxies `/studio/api/*`, `/mcp*`, `/openapi.json`, `/health`, `/api/pages/*` internally to `mcp-api:8000` (keeping Studio `HttpOnly` session cookies and CSRF headers same-origin).
   - **`admin-web/`** serves the Admin Console strictly on its own isolated app/port (`127.0.0.1:${ADMIN_PORT:-8001}` in Docker, `:3001` in local dev) and proxies `/admin/*` internally to `admin-api:8001`.
3. **Zero Breaking Changes for Existing Clients & APIs:**
   - All Python business logic, MCP JSON-RPC endpoints (`POST /mcp`), REST tool wrappers (`POST /mcp/tools/{tool_name}`), Studio REST endpoints (`/studio/api/*`), Admin REST endpoints (`/admin/*`), Supabase PostgreSQL 17, Supabase Storage, and Ollama containers stay untouched.
   - Public URLs (`http://localhost:8000/`, `/studio`, `/mcp/docs`, `/mcp`, and `http://127.0.0.1:8001/`) remain identical in Docker Compose.

### Non-Goals & Anti-Goals
- Do **not** rewrite Python FastAPI, MCP server tools, Supabase database schemas, or auth/rate-limit enforcement in Node.js — Next.js serves UI + same-origin proxy/BFF only.
- Do **not** expose Admin Console routes inside the public `web/` app.
- Do **not** commit secrets (`.env`, Supabase keys, DB passwords) or break existing backend `pytest` checks.

---

## 2. Approaches Considered

| Approach | Summary | Trade-off | Decision |
| --- | --- | --- | --- |
| **A — Dual Next.js Apps (`web/` + `admin-web/`) + Shared `@feeliq/ui`** | Two Next.js App Router workspaces sharing one Tailwind/token component library, deployed in Docker on `:8000` (`web`) and `127.0.0.1:8001` (`admin-web`) fronting internal `mcp-api` & `admin-api`. | Two Next.js build targets, cleanly solved via npm workspaces & multi-stage Dockerfile. Preserves Admin network isolation + same-origin Studio cookies. | **Selected** |
| **B — Single Unified Next.js App** | One Next.js app hosting `/`, `/studio`, `/mcp/docs`, and `/admin`. | Simpler single server, but puts Admin UI routes on the public origin instead of an isolated local port. | Rejected |
| **C — Static Export (`output: "export"`) Inside FastAPI** | Compile Next.js to static files served by FastAPI. | Fewer containers, but loses Next.js SSR, Server Components, and server-side proxy routing. | Rejected |

---

## 3. Workspace & Package Architecture

Root npm workspace (`package.json` at repo root):

```text
timetable_analyzer-test-1/
├── package.json                 # npm workspaces: ["packages/*", "web", "admin-web"]
├── packages/
│   └── ui/                      # @feeliq/ui — shared tokens, Tailwind theme, UI primitives
│       ├── package.json
│       ├── src/
│       │   ├── styles/tokens.css
│       │   ├── components/      # Button, Card, Badge, Input, Select, Modal, Drawer, DataTable, Toast, StatCard, CodeTerminal, TelemetryChart, AppShell
│       │   └── index.ts
├── web/                         # Public + Studio + MCP Docs Next.js 15 App Router
│   ├── Dockerfile
│   ├── server.mjs               # Custom Node HTTP proxy + Next standalone wrapper (tamper-proof client IP & unbuffered SSE)
│   ├── next.config.ts           # output: "standalone", images: { unoptimized: true }
│   ├── public/assets/           # 7 FeelIQ assets copied from mcp-server/app/assets/
│   └── src/
│       ├── app/
│       │   ├── layout.tsx       # Poppins + JetBrains Mono (next/font/google), emblem favicon
│       │   ├── page.tsx         # Landing Page (/) with CDN Lottie client wrapper
│       │   ├── studio/
│       │   │   ├── page.tsx     # Developer Studio (/studio)
│       │   │   └── login/page.tsx # Studio Auth entry (/studio/login)
│       │   └── mcp/
│       │       └── docs/page.tsx # Interactive MCP API Reference (/mcp/docs)
│       └── features/
│           ├── landing/         # Hero, Feature Bento, MCP Engine demo, AI Client strip, Security band
│           ├── studio/          # Overview, API Keys (CRUD/rotate/revoke/delete), Usage & Monitor, Playground & Clients, Account & Quotas
│           └── docs/            # Sticky 3-part filterable sidebar, scope tabs, parameter docs, AI client cards, macOS Try terminal
└── admin-web/                   # Local Admin Console Next.js 15 App Router
    ├── Dockerfile
    ├── server.mjs               # Custom Node HTTP proxy + Next standalone wrapper forwarding /admin/*
    ├── next.config.ts           # output: "standalone"
    ├── public/assets/           # FeelIQ logo & emblem
    └── src/
        ├── app/
        │   ├── layout.tsx
        │   └── page.tsx         # Native fixed-viewport Admin Console (Login + Sidebar Shell)
        └── features/
            └── admin/           # Overview + Telemetry Chart, Users & Pending Approvals, API Keys, Usage & Audit CSV, Documents Moderation, Platform Controls, Admins Directory, Sessions & Lockouts, System Status
```

---

## 4. Proxy, Streaming, Client-IP Security & Auth Contracts

1. **Custom Node HTTP Proxy Server (`web/server.mjs` & `admin-web/server.mjs`):**
   - Each Next.js app runs behind a lightweight Node `http.createServer` entrypoint wrapping Next.js (both in `next dev` / local preview and in production `standalone` Docker containers).
   - **Tamper-Proof Client IP Forwarding (`TRUST_UPSTREAM_PROXY` toggle):**
     - By default (`TRUST_UPSTREAM_PROXY=false`), `server.mjs` extracts `req.socket.remoteAddress` (normalizing `::ffff:x.x.x.x` to `x.x.x.x`), strips any spoofed incoming `X-Forwarded-For` header from the caller, and sets `X-Forwarded-For` exclusively to the real socket peer IP before proxying upstream.
     - When `TRUST_UPSTREAM_PROXY=true` (behind Nginx / Caddy / Cloudflare), `server.mjs` preserves/appends the upstream proxy's `X-Forwarded-For` header.
   - **Zero-Buffering Pass-Through Streaming:**
     - `web/server.mjs` streams `/studio/api/*`, `/mcp`, `/mcp/*` (except UI route `/mcp/docs`), `/openapi.json`, `/health`, and `/api/pages/*` directly to `MCP_API_INTERNAL_URL` (`http://mcp-api:8000` in Compose, `http://127.0.0.1:8000` locally) with long socket timeouts (`>= 300s`), preserving `Set-Cookie`, `X-CSRF-Token`, `X-RateLimit-*`, `Retry-After`, `Mcp-Session-Id`, and SSE streams (`POST /mcp`) without buffering.
     - `admin-web/server.mjs` streams `/admin/*` directly to `ADMIN_API_INTERNAL_URL` (`http://admin-api:8001` in Compose, `http://127.0.0.1:8001` locally), preserving CSV downloads and encoded lockout paths.
2. **Backend Proxy Trust in Docker:**
   - Enable `TRUST_PROXY_HEADERS=true` inside `docker-compose.yml` for `mcp-api` and `admin-api` so forwarded client IPs from `web` and `admin-web` enforce API key CIDR allowlists and per-IP login lockouts accurately (`mcp-api` and `admin-api` are internal-only on the Docker network and only reachable via `web` / `admin-web`).
3. **CORS & CSRF:**
   - Because browser requests from `web` (`localhost:8000` / `localhost:3000`) hit `/studio/api/*` on the same Next.js origin and `admin-web` (`127.0.0.1:8001` / `127.0.0.1:3001`) hits `/admin/*` on the same origin, `feeliq_studio_session` cookies, `feeliq_studio_csrf` double-submit tokens, and `sessionStorage` Admin bearer tokens work without cross-origin cookie issues.

---

## 5. Design System & Feature Parity + Upgrades

### Shared `@feeliq/ui` Design System
- **Tokens (`tokens.css` + Tailwind v4 `@theme`):**
  - Core brand palette: `--color-brand: #004aad`, `--color-brand-hover: #003a8c`, `--color-accent: #ffa51f`, `--color-ink: #060606`, `--color-surface: #ffffff`, `--color-subtle: #f6f8fc`, `--color-border: #e2e8f2`.
  - Semantic tones: `--color-ok: #047857`, `--color-err: #b91c1c`, `--color-warn: #c2410c`.
  - Editable CSS variables make rebranding, spacing density, or adding dark/light variants localized to `packages/ui`.
- **Upgraded UX Components:**
  - Non-blocking Toast notifications (`useToast`), accessible impact-aware Confirm Modals, sortable/paginated `DataTable`, responsive slide-over mobile drawers, `lucide-react` vector icons (no emojis in docs/console), and SVG telemetry spline/bar charts.

### Screen Parity Checklist (Zero Regressions vs Current HTML UIs)
1. **Landing (`web` `/`):** FeelIQ navbar (`Studio` + `MCP-API Docs` in new tab), hero deck/showcase, product capability grid (`Semester`, `Faculty`, `Files`, `Free Slot Match`, `Rooms & Labs` assets), CDN-backed Lottie animations (`@lottiefiles/dotlottie-wc` / `lottie.host` loaded in a client component), interactive MCP preview pills, AI client integration showcase, security band, CTA + footer.
2. **Developer Studio (`web` `/studio`, `/studio/login`):**
   - Public config gating (`allow_public_signup`, `require_signup_approval`, `maintenance_mode`, `platform_announcement`).
   - Sign in / Sign up, sliding cookie session, CSRF-protected mutations, pending-approval notice.
   - `Overview` (24h metrics & SVG chart), `API Keys` (create, scope, CIDR allowlist, rate limit, expiry, rotate with grace window, revoke, **permanently delete**, one-time secret reveal), `Usage & Monitor` (paginated filterable activity logs), `Playground & Clients` (interactive safe MCP tool runner + copyable configs for Claude Code, Claude Desktop, Gemini CLI, OpenCode, Cursor, VS Code, Codex CLI, Windsurf), `Account & Quotas` (profile & password update).
3. **MCP API Reference (`web` `/mcp/docs`):**
   - Sticky 3-part left navigation rail (`278px`, search + `Ctrl+K`, `all`/`read`/`extract`/`approve` scope tabs, collapsible groups with counts & vertical tree lines, footer endpoint counter & collapse/expand toggle).
   - Dynamic parameter docs loaded live from `/openapi.json`, clickable AI client config boxes, macOS-style `Try` terminal with inline editable JSON payload + API key verification/persistence.
4. **Admin Console (`admin-web` `/`):**
   - Native fixed-viewport `100vh` shell matching FeelIQ V10 light/contrast aesthetic (clean header without extra status pills).
   - Full CRUD & operations across: `Overview` (24h telemetry + pending counts), `Users` (create, edit, quotas, approve/reject pending Studio signups, suspend/activate), `API Keys` (create, policy edit, rotate, revoke, delete, test key), `Usage & Audit` (search/kind/success filters + CSV export), `Documents` (search & cascade delete), `Platform Controls` (`allow_public_signup`, `require_signup_approval`, `default_user_max_keys`, `default_rate_limit_per_min`, `maintenance_mode`, `platform_announcement`), `Admins & Sessions & Lockouts` (multi-admin directory, active sessions, `logout-all`, clear lockouts, change password), `System Status` (DB backend, storage mode, security posture).

---

## 6. Docker Compose, Local Dev & Testing Strategy

- **Docker Compose (`docker-compose.yml`):**
  - `ollama` + `ollama-init` (unchanged)
  - `mcp-api`: internal port `8000` (`expose: ["8000"]`, `TRUST_PROXY_HEADERS=true`)
  - `admin-api`: internal port `8001` (`expose: ["8001"]`, `TRUST_PROXY_HEADERS=true`)
  - `web`: built from `web/Dockerfile` (Next.js standalone Node 22 runtime), ports `${MCP_API_BIND_ADDRESS:-127.0.0.1}:${MCP_API_PORT:-8000}:3000`, `MCP_API_INTERNAL_URL=http://mcp-api:8000`, healthchecked on `http://127.0.0.1:3000/health`
  - `admin-web`: built from `admin-web/Dockerfile` (Next.js standalone Node 22 runtime), ports `127.0.0.1:${ADMIN_PORT:-8001}:3001`, `ADMIN_API_INTERNAL_URL=http://admin-api:8001`
- **Local Development Workflow:**
  - Terminal 1 & 2: `uvicorn app.mcp_api_main:app --reload --port 8000` and `uvicorn app.admin_main:app --reload --host 127.0.0.1 --port 8001` (or `8010`/`8011` if Next.js binds `3000`/`3001`).
  - Terminal 3: `npm run dev` from repo root runs `web` (`:3000`) and `admin-web` (`:3001`) concurrently, proxying to `127.0.0.1:8000` and `127.0.0.1:8001`.
- **Legacy HTML Fallback & Backend Tests:**
  - Retain `mcp_api_main.py` / `admin_main.py` HTML responses as internal fallback routes on the Python backend during transition so existing Python `pytest` checks (`test_mcp_openapi.py`, `test_studio_api.py`, `test_stage6_admin_panel.py`) keep passing cleanly, alongside TypeScript typecheck (`tsc --noEmit`), Next.js production builds (`npm run build`), and `docker compose config --quiet`.
