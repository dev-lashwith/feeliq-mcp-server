import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { spawn } from "node:child_process";
import {
  createShutdownHandler,
  createWebRequestHandler,
  ensureChildTcpReady,
  extractPathname,
  resolveNextLaunchConfig,
} from "../server.mjs";

test("extractPathname extracts clean pathname without mutating query strings", () => {
  assert.equal(extractPathname("/mcp/docs?tab=tools"), "/mcp/docs");
  assert.equal(extractPathname("/studio/api/keys/123?raw=1"), "/studio/api/keys/123");
  assert.equal(extractPathname(undefined), "/");
});

test("createWebRequestHandler proxies API/MCP routes to MCP API and UI routes to Next.js", async () => {
  const mcpRequests = [];
  const nextRequests = [];

  const mockMcpApi = http.createServer((req, res) => {
    mcpRequests.push({
      method: req.method,
      url: req.url,
      xff: req.headers["x-forwarded-for"],
      xRealIp: req.headers["x-real-ip"],
    });
    res.writeHead(200, {
      "Content-Type": "application/json",
      "Set-Cookie": ["feeliq_studio_session=abc; HttpOnly", "feeliq_studio_csrf=xyz; Path=/"],
    });
    res.end(JSON.stringify({ target: "mcp-api", url: req.url }));
  });

  const mockNext = http.createServer((req, res) => {
    nextRequests.push({
      method: req.method,
      url: req.url,
    });
    res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
    res.end(`next:${req.url}`);
  });

  await new Promise((resolve) => mockMcpApi.listen(0, "127.0.0.1", resolve));
  await new Promise((resolve) => mockNext.listen(0, "127.0.0.1", resolve));

  const handler = createWebRequestHandler({
    mcpApiInternalUrl: `http://127.0.0.1:${mockMcpApi.address().port}`,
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
    // 1. Studio API route goes to MCP API, strips spoofed X-Forwarded-For, preserves Set-Cookie array
    const apiResp = await fetch(`${baseUrl}/studio/api/login?next=%2Fstudio`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Forwarded-For": "203.0.113.99, 10.0.0.1",
      },
      body: JSON.stringify({ email: "dev@example.com" }),
    });
    assert.equal(apiResp.status, 200);
    assert.equal(apiResp.headers.getSetCookie().length, 2);
    const apiBody = await apiResp.json();
    assert.equal(apiBody.target, "mcp-api");
    assert.equal(apiBody.url, "/studio/api/login?next=%2Fstudio");
    assert.equal(mcpRequests[0].xff, "127.0.0.1");
    assert.equal(mcpRequests[0].xRealIp, "127.0.0.1");

    // 2. /mcp/docs UI route goes to Next.js, NOT MCP API
    const docsResp = await fetch(`${baseUrl}/mcp/docs?tool=find_free_faculty`);
    assert.equal(docsResp.status, 200);
    assert.equal(await docsResp.text(), "next:/mcp/docs?tool=find_free_faculty");

    // 3. /mcp tool/stream endpoint goes to MCP API
    const mcpResp = await fetch(`${baseUrl}/mcp`, {
      method: "POST",
      body: "{}",
    });
    assert.equal(mcpResp.status, 200);
    assert.equal((await mcpResp.json()).target, "mcp-api");

    // 4. /studio UI route goes to Next.js
    const studioResp = await fetch(`${baseUrl}/studio`);
    assert.equal(studioResp.status, 200);
    assert.equal(await studioResp.text(), "next:/studio");

    assert.equal(mcpRequests.length, 2);
    assert.equal(nextRequests.length, 2);
  } finally {
    proxyServer.close();
    mockMcpApi.close();
    mockNext.close();
  }
});

test("resolveNextLaunchConfig prefers workspace standalone server.js in production", () => {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "feeliq-web-test-"));
  try {
    const standaloneWebDir = path.join(tmpDir, ".next", "standalone", "web");
    fs.mkdirSync(standaloneWebDir, { recursive: true });
    const standaloneFile = path.join(standaloneWebDir, "server.js");
    fs.writeFileSync(standaloneFile, "// stub", "utf8");

    const prodLaunch = resolveNextLaunchConfig({
      webDir: tmpDir,
      isProd: true,
      internalPort: 3100,
    });
    assert.equal(prodLaunch.mode, "standalone");
    assert.equal(prodLaunch.args[0], standaloneFile);
    assert.equal(prodLaunch.cwd, standaloneWebDir);

    const devLaunch = resolveNextLaunchConfig({
      webDir: tmpDir,
      isProd: false,
      internalPort: 3100,
    });
    assert.equal(devLaunch.mode, "next-dev");
    assert.ok(devLaunch.args.includes("dev"));
    assert.ok(devLaunch.args.includes("3100"));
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
