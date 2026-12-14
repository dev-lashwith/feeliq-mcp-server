import fs from "node:fs";
import http from "node:http";
import net from "node:net";
import path from "node:path";
import { spawn } from "node:child_process";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { proxyHttpRequest } from "@feeliq/ui/server/proxy";
import { shouldProxyToMcpApi } from "./src/lib/routes.mjs";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const require = createRequire(import.meta.url);

/**
 * Extract the URL pathname without altering or decoding the raw request URL.
 * @param {string | undefined} rawUrl
 * @returns {string}
 */
export function extractPathname(rawUrl) {
  const input = rawUrl || "/";
  try {
    return new URL(input, "http://localhost").pathname;
  } catch {
    return input.split("?")[0] || "/";
  }
}

/**
 * Create the HTTP request handler that routes API/MCP endpoints to FastAPI
 * and all UI/static routes to the internal Next.js server.
 * @param {{ mcpApiInternalUrl: string; nextInternalUrl: string; trustUpstreamProxy: boolean; timeoutMs?: number }} config
 * @returns {(req: http.IncomingMessage, res: http.ServerResponse) => Promise<void>}
 */
export function createWebRequestHandler(config) {
  const {
    mcpApiInternalUrl,
    nextInternalUrl,
    trustUpstreamProxy,
    timeoutMs = 300_000,
  } = config;

  return async (req, res) => {
    const pathname = extractPathname(req.url);
    const targetOrigin = shouldProxyToMcpApi(pathname)
      ? mcpApiInternalUrl
      : nextInternalUrl;

    await proxyHttpRequest(req, res, {
      targetOrigin,
      trustUpstreamProxy,
      timeoutMs,
    });
  };
}

/**
 * Resolve the Next.js child process command and working directory.
 * @param {{ webDir: string; isProd: boolean; internalPort: number }} options
 */
export function resolveNextLaunchConfig({ webDir, isProd, internalPort }) {
  if (isProd) {
    const standaloneCandidates = [
      path.join(webDir, ".next", "standalone", "web", "server.js"),
      path.join(webDir, ".next", "standalone", "server.js"),
    ];
    const standaloneEntry = standaloneCandidates.find((candidate) =>
      fs.existsSync(candidate)
    );
    if (standaloneEntry) {
      return {
        command: process.execPath,
        args: [standaloneEntry],
        cwd: path.dirname(standaloneEntry),
        mode: "standalone",
      };
    }
  }

  const nextBin = require.resolve("next/dist/bin/next");
  return {
    command: process.execPath,
    args: [
      nextBin,
      isProd ? "start" : "dev",
      "-p",
      String(internalPort),
      "-H",
      "127.0.0.1",
    ],
    cwd: webDir,
    mode: isProd ? "next-start" : "next-dev",
  };
}

/**
 * Wait until the internal Next.js child accepts TCP connections.
 * @param {{ host: string; port: number; timeoutMs?: number; child: import("node:child_process").ChildProcess }} options
 * @returns {Promise<void>}
 */
function waitForTcpPort({ host, port, timeoutMs = 30_000, child }) {
  const deadline = Date.now() + timeoutMs;

  return new Promise((resolve, reject) => {
    let settled = false;

    const cleanup = (timer) => {
      if (timer) clearTimeout(timer);
      child.off("exit", onEarlyExit);
      child.off("error", onChildError);
    };

    const fail = (err, timer) => {
      if (settled) return;
      settled = true;
      cleanup(timer);
      reject(err);
    };

    const onEarlyExit = (code, signal) => {
      fail(
        new Error(
          `Internal Next.js process exited before ready (code=${code}, signal=${signal})`
        )
      );
    };

    const onChildError = (err) => {
      fail(err);
    };

    child.once("exit", onEarlyExit);
    child.once("error", onChildError);

    const probe = () => {
      if (settled) return;
      const socket = net.createConnection({ host, port });
      socket.once("connect", () => {
        socket.destroy();
        if (settled) return;
        settled = true;
        cleanup(null);
        resolve();
      });
      socket.once("error", () => {
        socket.destroy();
        if (settled) return;
        if (Date.now() >= deadline) {
          fail(
            new Error(
              `Timed out waiting for Next.js on ${host}:${port} after ${timeoutMs}ms`
            )
          );
          return;
        }
        setTimeout(probe, 100);
      });
    };

    probe();
  });
}

/**
 * Forward WebSocket upgrades (e.g. Next.js dev HMR) to the internal Next.js server.
 * @param {http.IncomingMessage} req
 * @param {import("node:stream").Duplex} clientSocket
 * @param {Buffer} head
 * @param {number} internalPort
 */
function forwardUpgradeToNext(req, clientSocket, head, internalPort) {
  const pathname = extractPathname(req.url);
  if (shouldProxyToMcpApi(pathname)) {
    clientSocket.destroy();
    return;
  }

  const upstreamSocket = net.createConnection(
    { host: "127.0.0.1", port: internalPort },
    () => {
      const lines = [`${req.method || "GET"} ${req.url || "/"} HTTP/${req.httpVersion || "1.1"}`];
      for (let i = 0; i < req.rawHeaders.length; i += 2) {
        const name = req.rawHeaders[i];
        const value = req.rawHeaders[i + 1];
        if (name.toLowerCase() === "host") {
          lines.push(`Host: 127.0.0.1:${internalPort}`);
        } else {
          lines.push(`${name}: ${value}`);
        }
      }
      lines.push("", "");
      upstreamSocket.write(lines.join("\r\n"));
      if (head && head.length > 0) {
        upstreamSocket.write(head);
      }
      upstreamSocket.pipe(clientSocket);
      clientSocket.pipe(upstreamSocket);
    }
  );

  upstreamSocket.on("error", () => {
    if (!clientSocket.destroyed) {
      clientSocket.destroy();
    }
  });
  clientSocket.on("error", () => {
    if (!upstreamSocket.destroyed) {
      upstreamSocket.destroy();
    }
  });
}

/**
 * Terminate a child process cleanly with a SIGKILL escalation fallback.
 * @param {import("node:child_process").ChildProcess | null | undefined} child
 * @param {"SIGINT" | "SIGTERM"} [signal="SIGTERM"]
 * @param {number} [graceMs=1000]
 */
export function terminateChildProcess(child, signal = "SIGTERM", graceMs = 1000) {
  if (
    !child ||
    child.killed ||
    child.exitCode !== null ||
    child.signalCode !== null
  ) {
    return null;
  }
  child.kill(signal);
  const timer = setTimeout(() => {
    if (!child.killed && child.exitCode === null && child.signalCode === null) {
      child.kill("SIGKILL");
    }
  }, graceMs);
  timer.unref();
  return timer;
}

/**
 * Wait for the internal Next.js child TCP port and terminate the child if readiness fails.
 * @param {{ host: string; port: number; timeoutMs?: number; child: import("node:child_process").ChildProcess }} options
 * @returns {Promise<void>}
 */
export async function ensureChildTcpReady({ host, port, timeoutMs = 30_000, child }) {
  try {
    await waitForTcpPort({ host, port, timeoutMs, child });
  } catch (err) {
    terminateChildProcess(child, "SIGTERM", 1000);
    throw err;
  }
}

/**
 * Create an idempotent graceful-shutdown handler that closes idle and stalled
 * HTTP connections so keep-alive/SSE sockets cannot hang SIGTERM/SIGINT exit.
 * @param {{
 *   nextChild: import("node:child_process").ChildProcess;
 *   getPublicServer: () => http.Server | null;
 *   exit?: (code: number) => void;
 *   forceCloseDelayMs?: number;
 *   killDelayMs?: number;
 * }} options
 * @returns {(signal: string) => void}
 */
export function createShutdownHandler({
  nextChild,
  getPublicServer,
  exit = (code) => process.exit(code),
  forceCloseDelayMs = 2500,
  killDelayMs = 3000,
}) {
  let shuttingDown = false;

  return (signal) => {
    if (shuttingDown) return;
    shuttingDown = true;

    const publicServer = getPublicServer();
    const forceCloseTimer = setTimeout(() => {
      publicServer?.closeAllConnections?.();
    }, forceCloseDelayMs);
    forceCloseTimer.unref();

    const killTimer = setTimeout(() => {
      publicServer?.closeAllConnections?.();
      if (
        nextChild &&
        !nextChild.killed &&
        nextChild.exitCode === null &&
        nextChild.signalCode === null
      ) {
        nextChild.kill("SIGKILL");
      }
      exit(0);
    }, killDelayMs);
    killTimer.unref();

    if (
      nextChild &&
      !nextChild.killed &&
      nextChild.exitCode === null &&
      nextChild.signalCode === null
    ) {
      nextChild.kill(signal === "SIGINT" ? "SIGINT" : "SIGTERM");
    }

    if (publicServer) {
      publicServer.close(() => {
        clearTimeout(forceCloseTimer);
        clearTimeout(killTimer);
        exit(0);
      });
      publicServer.closeIdleConnections?.();
    } else {
      clearTimeout(forceCloseTimer);
      clearTimeout(killTimer);
      exit(0);
    }
  };
}

async function main() {
  const port = Number(process.env.PORT || 3000);
  const hostname = process.env.HOSTNAME || "0.0.0.0";
  const internalPort = Number(process.env.NEXT_INTERNAL_PORT || port + 100);
  const mcpApiInternalUrl =
    process.env.MCP_API_INTERNAL_URL || "http://127.0.0.1:8000";
  const trustUpstreamProxy = /^(1|true|yes)$/i.test(
    process.env.TRUST_UPSTREAM_PROXY || ""
  );
  const isProd = process.env.NODE_ENV === "production";

  const launch = resolveNextLaunchConfig({
    webDir: __dirname,
    isProd,
    internalPort,
  });

  const nextChild = spawn(launch.command, launch.args, {
    cwd: launch.cwd,
    env: {
      ...process.env,
      PORT: String(internalPort),
      HOSTNAME: "127.0.0.1",
      NODE_ENV: isProd ? "production" : process.env.NODE_ENV || "development",
    },
    stdio: "inherit",
  });

  let shuttingDown = false;
  let publicServer = null;

  const baseShutdown = createShutdownHandler({
    nextChild,
    getPublicServer: () => publicServer,
  });
  const shutdown = (signal) => {
    shuttingDown = true;
    baseShutdown(signal);
  };

  process.on("SIGINT", () => shutdown("SIGINT"));
  process.on("SIGTERM", () => shutdown("SIGTERM"));

  await ensureChildTcpReady({
    host: "127.0.0.1",
    port: internalPort,
    child: nextChild,
  });

  nextChild.on("exit", (code, signal) => {
    if (shuttingDown) return;
    console.error(
      `[web/server] Internal Next.js process exited unexpectedly (code=${code}, signal=${signal})`
    );
    process.exit(code ?? 1);
  });

  const handler = createWebRequestHandler({
    mcpApiInternalUrl,
    nextInternalUrl: `http://127.0.0.1:${internalPort}`,
    trustUpstreamProxy,
  });

  publicServer = http.createServer((req, res) => {
    handler(req, res).catch((err) => {
      console.error("[web/server] Request error:", err);
      if (!res.headersSent) {
        res.writeHead(500, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ error: "Internal proxy error" }));
      } else if (!res.writableEnded) {
        res.destroy(err);
      }
    });
  });

  publicServer.requestTimeout = 310_000;
  publicServer.on("upgrade", (req, socket, head) => {
    forwardUpgradeToNext(req, socket, head, internalPort);
  });

  await new Promise((resolve) => {
    publicServer.listen(port, hostname, resolve);
  });

  console.log(
    `[web/server] Listening on http://${hostname}:${port} (Next ${launch.mode} on 127.0.0.1:${internalPort} -> MCP API ${mcpApiInternalUrl})`
  );
}

const isMain =
  process.argv[1] && path.resolve(process.argv[1]) === __filename;

if (isMain) {
  main().catch((err) => {
    console.error("[web/server] Fatal startup error:", err);
    process.exit(1);
  });
}
