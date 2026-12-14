const MUTATING_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);

/**
 * Extract and URL-decode the `feeliq_studio_csrf` cookie value from a cookie string.
 * @param {string} [cookieString=""]
 * @returns {string}
 */
export function readCsrfToken(cookieString = "") {
  if (!cookieString) return "";
  const match = String(cookieString).match(/(?:^|;\s*)feeliq_studio_csrf=([^;]*)/);
  if (!match || !match[1]) return "";
  try {
    return decodeURIComponent(match[1]);
  } catch {
    return match[1];
  }
}

/**
 * Build request headers for `/studio/api/*` requests, attaching `Content-Type`
 * and `X-CSRF-Token` on mutating HTTP methods.
 * @param {string} [method="GET"]
 * @param {string} [cookieString=""]
 * @returns {Record<string, string>}
 */
export function buildStudioHeaders(method = "GET", cookieString = "") {
  const normalizedMethod = String(method || "GET").toUpperCase();
  /** @type {Record<string, string>} */
  const headers = {};

  if (MUTATING_METHODS.has(normalizedMethod)) {
    headers["Content-Type"] = "application/json";
    const csrfToken = readCsrfToken(cookieString);
    if (csrfToken) {
      headers["X-CSRF-Token"] = csrfToken;
    }
  }

  return headers;
}
