import http from "node:http";
import https from "node:https";

const HOP_BY_HOP_REQUEST_HEADERS = new Set([
  "host",
  "connection",
  "keep-alive",
  "proxy-authenticate",
  "proxy-authorization",
  "proxy-connection",
  "te",
  "trailer",
  "transfer-encoding",
  "upgrade",
]);

const HOP_BY_HOP_RESPONSE_HEADERS = new Set([
  "connection",
  "keep-alive",
  "proxy-authenticate",
  "proxy-authorization",
  "proxy-connection",
  "te",
  "trailer",
  "transfer-encoding",
  "upgrade",
]);

/**
 * Normalize a socket remote address by stripping the IPv4-mapped IPv6 prefix.
 * @param {string | undefined} remoteAddress
 * @returns {string}
 */
export function normalizePeerIp(remoteAddress) {
  if (!remoteAddress) return "";
  const trimmed = String(remoteAddress).trim();
  if (!trimmed) return "";
  return trimmed.replace(/^::ffff:/i, "");
}

/**
 * Build sanitized forwarding headers for an upstream HTTP request.
 * Strips spoofed X-Forwarded-For / X-Real-IP / Forwarded headers unless trustUpstreamProxy is true.
 * @param {Record<string, string | string[] | undefined>} incomingHeaders
 * @param {string | undefined} remoteAddress
 * @param {boolean} trustUpstreamProxy
 * @returns {Record<string, string | string[]>}
 */
export function buildForwardedHeaders(incomingHeaders, remoteAddress, trustUpstreamProxy) {
  /** @type {Record<string, string | string[]>} */
  const out = {};
  let incomingXff = "";

  for (const [rawKey, value] of Object.entries(incomingHeaders || {})) {
    if (value === undefined) continue;
    const key = rawKey.toLowerCase();
    if (HOP_BY_HOP_REQUEST_HEADERS.has(key)) continue;

    if (key === "x-forwarded-for") {
      incomingXff = Array.isArray(value) ? value.join(", ") : String(value);
      continue;
    }

    if (!trustUpstreamProxy && (key === "x-real-ip" || key === "forwarded")) {
      continue;
    }

    out[key] = value;
  }

  const peerIp = normalizePeerIp(remoteAddress);
  if (trustUpstreamProxy) {
    const trimmed = incomingXff.trim();
    if (trimmed && peerIp) {
      out["x-forwarded-for"] = `${trimmed}, ${peerIp}`;
    } else if (trimmed) {
      out["x-forwarded-for"] = trimmed;
    } else if (peerIp) {
      out["x-forwarded-for"] = peerIp;
    }
  } else if (peerIp) {
    out["x-forwarded-for"] = peerIp;
    out["x-real-ip"] = peerIp;
  }

  return out;
}

/**
 * Copy upstream response headers while omitting hop-by-hop framing headers and preserving multi-value headers.
 * @param {http.IncomingHttpHeaders} headers
 * @returns {Record<string, string | string[]>}
 */
function filterResponseHeaders(headers) {
  /** @type {Record<string, string | string[]>} */
  const out = {};
  for (const [key, value] of Object.entries(headers || {})) {
    if (value === undefined) continue;
    const lower = key.toLowerCase();
    if (HOP_BY_HOP_RESPONSE_HEADERS.has(lower)) continue;
    out[key] = value;
  }
  return out;
}

/**
 * Stream an incoming HTTP request to an upstream origin without buffering,
 * preserving raw req.url, multi-value Set-Cookie headers, and socket peer IP.
 * @param {http.IncomingMessage} req
 * @param {http.ServerResponse} res
 * @param {{ targetOrigin: string; trustUpstreamProxy: boolean; timeoutMs?: number }} options
 * @returns {Promise<void>}
 */
export function proxyHttpRequest(req, res, options) {
  const { targetOrigin, trustUpstreamProxy, timeoutMs = 300_000 } = options;
  const targetUrl = new URL(targetOrigin);
  const transport = targetUrl.protocol === "https:" ? https : http;

  const basePath = targetUrl.pathname === "/" ? "" : targetUrl.pathname.replace(/\/+$/, "");
  const rawReqUrl = req.url || "/";
  const reqPath = rawReqUrl.startsWith("/") ? rawReqUrl : `/${rawReqUrl}`;
  const upstreamPath = `${basePath}${reqPath}`;

  const headers = buildForwardedHeaders(req.headers, req.socket?.remoteAddress, trustUpstreamProxy);
  headers.host = targetUrl.host;

  const port = targetUrl.port
    ? Number(targetUrl.port)
    : targetUrl.protocol === "https:"
      ? 443
      : 80;

  return new Promise((resolve) => {
    let settled = false;
    const finish = () => {
      if (!settled) {
        settled = true;
        resolve();
      }
    };

    const upstreamReq = transport.request(
      {
        protocol: targetUrl.protocol,
        hostname: targetUrl.hostname,
        port,
        method: req.method || "GET",
        path: upstreamPath,
        headers,
      },
      (upstreamRes) => {
        const statusCode = upstreamRes.statusCode || 502;
        const responseHeaders = filterResponseHeaders(upstreamRes.headers);

        if (!res.headersSent) {
          res.writeHead(statusCode, upstreamRes.statusMessage, responseHeaders);
          if (typeof res.flushHeaders === "function") {
            res.flushHeaders();
          }
        }

        upstreamRes.on("error", (err) => {
          if (!res.writableEnded) {
            res.destroy(err);
          }
          finish();
        });

        upstreamRes.on("end", finish);
        upstreamRes.pipe(res);
      }
    );

    upstreamReq.setTimeout(timeoutMs, () => {
      upstreamReq.destroy(new Error(`Upstream request timed out after ${timeoutMs}ms`));
    });

    upstreamReq.on("error", (err) => {
      if (!res.headersSent) {
        const payload = JSON.stringify({
          error: "Bad Gateway",
          detail: err?.message || "Upstream connection failed",
        });
        res.writeHead(502, {
          "Content-Type": "application/json; charset=utf-8",
          "Content-Length": String(Buffer.byteLength(payload)),
        });
        res.end(payload, finish);
        return;
      }
      if (!res.writableEnded) {
        res.destroy(err);
      }
      finish();
    });

    req.on("error", (err) => {
      upstreamReq.destroy(err);
      finish();
    });

    res.on("close", () => {
      if (!res.writableEnded) {
        upstreamReq.destroy();
        finish();
      }
    });

    req.pipe(upstreamReq);
  });
}
