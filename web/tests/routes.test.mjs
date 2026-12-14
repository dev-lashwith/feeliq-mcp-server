import test from "node:test";
import assert from "node:assert/strict";
import { shouldProxyToMcpApi } from "../src/lib/routes.mjs";

test("shouldProxyToMcpApi matches API/MCP endpoints and leaves UI routes to Next.js", () => {
  for (const p of [
    "/studio/api/login",
    "/studio/api/keys/123",
    "/mcp",
    "/mcp/",
    "/mcp/tools/find_free_faculty",
    "/mcp/auth-check",
    "/mcp/whoami",
    "/openapi.json",
    "/health",
    "/api/pages/123/image",
    "/api/pages/123/crop",
  ]) {
    assert.equal(shouldProxyToMcpApi(p), true, p);
  }
  for (const p of [
    "/",
    "/studio",
    "/studio/",
    "/studio/login",
    "/mcp/docs",
    "/mcp/docs/",
    "/assets/feeliq-logo.png",
    "/_next/static/chunk.js",
  ]) {
    assert.equal(shouldProxyToMcpApi(p), false, p);
  }
});
