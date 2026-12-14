import test from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import { normalizePeerIp, buildForwardedHeaders, proxyHttpRequest } from "../src/server/proxy.mjs";

test("normalizePeerIp strips IPv4-mapped IPv6 prefix", () => {
  assert.equal(normalizePeerIp("::ffff:192.168.1.40"), "192.168.1.40");
  assert.equal(normalizePeerIp("::1"), "::1");
  assert.equal(normalizePeerIp(undefined), "");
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

test("proxyHttpRequest preserves raw req.url encoding and returns 502 JSON on connection refused", async () => {
  let receivedRawUrl = "";
  const upstream = http.createServer((req, res) => {
    receivedRawUrl = req.url || "";
    res.writeHead(200, { "Content-Type": "application/json" });
    res.end(JSON.stringify({ ok: true }));
  });
  await new Promise(r => upstream.listen(0, "127.0.0.1", r));
  const targetPort = upstream.address().port;
  const targetOrigin = `http://127.0.0.1:${targetPort}`;
  const proxy = http.createServer((req, res) => {
    proxyHttpRequest(req, res, { targetOrigin, trustUpstreamProxy: false, timeoutMs: 5000 });
  });
  await new Promise(r => proxy.listen(0, "127.0.0.1", r));
  try {
    const okResp = await fetch(`http://127.0.0.1:${proxy.address().port}/admin/security/lockouts/email%3Auser%40example.com?raw=1`);
    assert.equal(okResp.status, 200);
    assert.equal(receivedRawUrl, "/admin/security/lockouts/email%3Auser%40example.com?raw=1");

    // Close upstream to trigger connection refused -> 502 JSON
    await new Promise(r => upstream.close(r));
    const errResp = await fetch(`http://127.0.0.1:${proxy.address().port}/health`);
    assert.equal(errResp.status, 502);
    assert.match(errResp.headers.get("content-type") || "", /application\/json/);
    const body = await errResp.json();
    assert.equal(typeof body.error, "string");
  } finally {
    upstream.close();
    proxy.close();
  }
});
