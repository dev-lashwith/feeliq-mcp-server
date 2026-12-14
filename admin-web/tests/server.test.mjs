import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { spawn } from "node:child_process";
import {
  createAdminRequestHandler,
  createShutdownHandler,
  ensureChildTcpReady,
  extractPathname,
  resolveNextLaunchConfig,
} from "../server.mjs";

test("extractPathname preserves encoded path segments and ignores query strings", () => {
  assert.equal(
    extractPathname("/admin/security/lockouts/email%3Auser%40example.com"),
    "/admin/security/lockouts/email%3Auser%40example.com"
  );
  assert.equal(
    extractPathname("/admin/usage/export?kind=api&success=1"),
    "/admin/usage/export"
  );
  assert.equal(extractPathname(undefined), "/");
});

test("createAdminRequestHandler proxies /admin/* preserving raw URL & CSV headers and routes UI to Next.js", async () => {
  const adminRequests = [];
  const nextRequests = [];

  const mockAdminApi = http.createServer((req, res) => {
    adminRequests.push({
      method: req.method,
      url: req.url,
      auth: req.headers.authorization || "",
      xff: req.headers["x-forwarded-for"],
      xRealIp: req.headers["x-real-ip"],
    });

    if (req.url?.startsWith("/admin/usage/export")) {
      res.writeHead(200, {
        "Content-Type": "text/csv; charset=utf-8",
        "Content-Disposition": 'attachment; filename="admin_activity_audit.csv"',
      });
      res.end("created_at,event_id,action\n2026-12-14T00:00:00Z,api-1,find_free_faculty\n");
      return;
    }

    res.writeHead(200, { "Content-Type": "application/json" });
    res.end(JSON.stringify({ target: "admin-api", method: req.method, url: req.url }));
  });

  const mockNext = http.createServer((req, res) => {
    nextRequests.push({
      method: req.method,
      url: req.url,
    });
    res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
    res.end(`next:${req.url}`);
  });

  await new Promise((resolve) => mockAdminApi.listen(0, "127.0.0.1", resolve));
  await new Promise((resolve) => mockNext.listen(0, "127.0.0.1", resolve));

  const handler = createAdminRequestHandler({
    adminApiInternalUrl: `http://127.0.0.1:${mockAdminApi.address().port}`,
    nextInternalUrl: `http://127.0.0.1:${mockNext.address().port}`,
    trustUpstreamProxy: false,
    timeoutMs: 5000,
  });

  const proxyServer = http.createServer((req, res) => {
    handler(req, res);
  });
  await new Promise((resolve) => proxyServer.listen(0, "127.0.0.1", resolve));

  const baseUrl = `http://127.0.0.1:${proxyServer.address().port}`;

  try {
    // 1. URL-encoded lockout DELETE keeps %3A and %40 verbatim and strips spoofed XFF
    const lockoutResp = await fetch(
      `${baseUrl}/admin/security/lockouts/email%3Auser%40example.com`,
      {
        method: "DELETE",
        headers: {
          Authorization: "Bearer test-admin-token",
          "X-Forwarded-For": "203.0.113.42, 10.0.0.1",
        },
      }
    );
    assert.equal(lockoutResp.status, 200);
    const lockoutBody = await lockoutResp.json();
    assert.equal(lockoutBody.target, "admin-api");
    assert.equal(
      lockoutBody.url,
      "/admin/security/lockouts/email%3Auser%40example.com"
    );
    assert.equal(adminRequests[0].auth, "Bearer test-admin-token");
    assert.equal(adminRequests[0].xff, "127.0.0.1");
    assert.equal(adminRequests[0].xRealIp, "127.0.0.1");

    // 2. CSV export preserves Content-Type, Content-Disposition, query string, and body
    const csvResp = await fetch(
      `${baseUrl}/admin/usage/export?q=faculty&kind=api&success=1`,
      {
        headers: { Authorization: "Bearer test-admin-token" },
      }
    );
    assert.equal(csvResp.status, 200);
    assert.equal(
      csvResp.headers.get("content-disposition"),
      'attachment; filename="admin_activity_audit.csv"'
    );
    assert.match(csvResp.headers.get("content-type") || "", /text\/csv/);
    const csvText = await csvResp.text();
    assert.match(csvText, /find_free_faculty/);
    assert.equal(adminRequests[1].url, "/admin/usage/export?q=faculty&kind=api&success=1");

    // 3. UI root and Next.js static assets stay on Next.js
    const rootResp = await fetch(`${baseUrl}/`);
    assert.equal(rootResp.status, 200);
    assert.equal(await rootResp.text(), "next:/");

    const assetResp = await fetch(`${baseUrl}/_next/static/chunks/main.js`);
    assert.equal(assetResp.status, 200);
    assert.equal(await assetResp.text(), "next:/_next/static/chunks/main.js");

    assert.equal(adminRequests.length, 2);
    assert.equal(nextRequests.length, 2);
  } finally {
    proxyServer.close();
    mockAdminApi.close();
    mockNext.close();
  }
});

test("resolveNextLaunchConfig prefers workspace standalone server.js in production and port 3101 in dev", () => {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "feeliq-admin-web-test-"));
  try {
    const standaloneAdminDir = path.join(tmpDir, ".next", "standalone", "admin-web");
    fs.mkdirSync(standaloneAdminDir, { recursive: true });
    const standaloneFile = path.join(standaloneAdminDir, "server.js");
    fs.writeFileSync(standaloneFile, "// stub", "utf8");

    const prodLaunch = resolveNextLaunchConfig({
      adminWebDir: tmpDir,
      isProd: true,
      internalPort: 3101,
    });
    assert.equal(prodLaunch.mode, "standalone");
    assert.equal(prodLaunch.args[0], standaloneFile);
    assert.equal(prodLaunch.cwd, standaloneAdminDir);

    const devLaunch = resolveNextLaunchConfig({
      adminWebDir: tmpDir,
      isProd: false,
      internalPort: 3101,
    });
    assert.equal(devLaunch.mode, "next-dev");
    assert.ok(devLaunch.args.includes("dev"));
    assert.ok(devLaunch.args.includes("3101"));
    assert.ok(devLaunch.args.includes("127.0.0.1"));
  } finally {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});

test("ensureChildTcpReady terminates child process when readiness times out", async () => {
  const probeServer = net.createServer();
  await new Promise((resolve) => probeServer.listen(0, "127.0.0.1", resolve));
  const unusedPort = probeServer.address().port;
  await new Promise((resolve) => probeServer.close(resolve));

  const child = spawn(process.execPath, ["-e", "setInterval(() => {}, 1000)"], {
    stdio: "ignore",
  });
  const exitPromise = new Promise((resolve) => {
    child.once("exit", (code, signal) => resolve({ code, signal }));
  });

  await assert.rejects(
    () =>
      ensureChildTcpReady({
        host: "127.0.0.1",
        port: unusedPort,
        timeoutMs: 150,
        child,
      }),
    /Timed out waiting for Next\.js/
  );

  const exited = await exitPromise;
  assert.ok(exited.signal !== null || exited.code !== null);
});

test("createShutdownHandler closes idle connections immediately and force-closes active sockets before killTimer", async () => {
  const calls = [];
  let closeCallback = null;
  const mockServer = {
    close(cb) {
      calls.push("close");
      closeCallback = cb;
    },
    closeIdleConnections() {
      calls.push("closeIdleConnections");
    },
    closeAllConnections() {
      calls.push("closeAllConnections");
      closeCallback?.();
    },
  };

  const childSignals = [];
  const mockChild = {
    killed: false,
    exitCode: null,
    signalCode: null,
    kill(sig) {
      childSignals.push(sig);
    },
  };

  const exitCodes = [];
  const shutdown = createShutdownHandler({
    nextChild: mockChild,
    getPublicServer: () => mockServer,
    exit: (code) => exitCodes.push(code),
    forceCloseDelayMs: 40,
    killDelayMs: 200,
  });

  shutdown("SIGTERM");
  assert.deepEqual(childSignals, ["SIGTERM"]);
  assert.deepEqual(calls, ["close", "closeIdleConnections"]);

  await new Promise((resolve) => setTimeout(resolve, 80));
  assert.deepEqual(calls, ["close", "closeIdleConnections", "closeAllConnections"]);
  assert.deepEqual(exitCodes, [0]);
  assert.deepEqual(childSignals, ["SIGTERM"]);
});
