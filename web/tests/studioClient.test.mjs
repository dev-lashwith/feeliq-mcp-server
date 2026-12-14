import test from "node:test";
import assert from "node:assert/strict";
import { readCsrfToken, buildStudioHeaders } from "../src/features/studio/studioHeaders.mjs";

test("readCsrfToken extracts decoded feeliq_studio_csrf value", () => {
  assert.equal(readCsrfToken("foo=1; feeliq_studio_csrf=tok_abc%2B123; other=2"), "tok_abc+123");
  assert.equal(readCsrfToken("feeliq_studio_csrf=simple_tok"), "simple_tok");
  assert.equal(readCsrfToken("foo=1; bar=2"), "");
  assert.equal(readCsrfToken(""), "");
});

test("buildStudioHeaders attaches X-CSRF-Token only on mutating requests", () => {
  const getHdrs = buildStudioHeaders("GET", "feeliq_studio_csrf=xyz");
  assert.equal(getHdrs["X-CSRF-Token"], undefined);

  const headHdrs = buildStudioHeaders("head", "feeliq_studio_csrf=xyz");
  assert.equal(headHdrs["X-CSRF-Token"], undefined);

  for (const method of ["POST", "PUT", "PATCH", "DELETE", "post"]) {
    const hdrs = buildStudioHeaders(method, "feeliq_studio_csrf=xyz");
    assert.equal(hdrs["X-CSRF-Token"], "xyz");
    assert.equal(hdrs["Content-Type"], "application/json");
  }
});

test("buildStudioHeaders omits X-CSRF-Token when cookie is missing", () => {
  const postHdrs = buildStudioHeaders("POST", "");
  assert.equal(postHdrs["X-CSRF-Token"], undefined);
  assert.equal(postHdrs["Content-Type"], "application/json");
});
