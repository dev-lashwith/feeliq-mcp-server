import test from "node:test";
import assert from "node:assert/strict";
import { formatAdminApiError } from "../src/features/admin/adminErrors.mjs";

test("formatAdminApiError returns string detail verbatim", () => {
  assert.equal(
    formatAdminApiError(403, { detail: "Invalid admin session" }),
    "Invalid admin session"
  );
  assert.equal(formatAdminApiError(400, { detail: "   " }), "Request failed (400)");
});

test("formatAdminApiError formats FastAPI 422 Pydantic validation arrays", () => {
  const message = formatAdminApiError(422, {
    detail: [
      {
        type: "greater_than_equal",
        loc: ["body", "default_max_keys"],
        msg: "Input should be greater than or equal to 1",
      },
      {
        type: "string_too_short",
        loc: ["body", "email"],
        msg: "String should have at least 3 characters",
      },
    ],
  });

  assert.equal(
    message,
    "body.default_max_keys: Input should be greater than or equal to 1; body.email: String should have at least 3 characters"
  );
});

test("formatAdminApiError handles array items missing loc or msg and non-string detail", () => {
  assert.equal(
    formatAdminApiError(422, {
      detail: [{ msg: "Value error, invalid window" }, "plain item"],
    }),
    "Value error, invalid window; plain item"
  );
  assert.equal(
    formatAdminApiError(409, { detail: { message: "Conflict on key quota" } }),
    "Conflict on key quota"
  );
  assert.equal(
    formatAdminApiError(500, { detail: { code: "E_DB", retryable: false } }),
    '{"code":"E_DB","retryable":false}'
  );
  assert.equal(formatAdminApiError(422, { detail: 42 }), "42");
  assert.equal(formatAdminApiError(502, null), "Request failed (502)");
  assert.equal(formatAdminApiError(500, "Internal Server Error"), "Request failed (500)");
});
