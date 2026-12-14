import test from "node:test";
import assert from "node:assert/strict";
import { shouldProxyToAdminApi } from "../src/lib/routes.mjs";

test("shouldProxyToAdminApi proxies /admin/* including encoded lockouts and CSV export", () => {
  assert.equal(shouldProxyToAdminApi("/admin/login"), true);
  assert.equal(shouldProxyToAdminApi("/admin/bootstrap-status"), true);
  assert.equal(shouldProxyToAdminApi("/admin/usage/export"), true);
  assert.equal(
    shouldProxyToAdminApi("/admin/security/lockouts/email%3Auser%40example.com"),
    true
  );
  assert.equal(shouldProxyToAdminApi("/admin/users/123/approve?foo=1"), true);
  assert.equal(shouldProxyToAdminApi("/admin"), true);
  assert.equal(shouldProxyToAdminApi("/admin/"), true);
});

test("shouldProxyToAdminApi keeps UI and Next.js asset routes local", () => {
  assert.equal(shouldProxyToAdminApi("/"), false);
  assert.equal(shouldProxyToAdminApi("/_next/static/app.js"), false);
  assert.equal(shouldProxyToAdminApi("/assets/feeliq-logo.png"), false);
  assert.equal(shouldProxyToAdminApi("/admin-panel"), false);
  assert.equal(shouldProxyToAdminApi(""), false);
});
