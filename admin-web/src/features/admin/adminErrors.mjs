/**
 * Format an error message from a failed Admin API response body.
 * Handles string `detail`, FastAPI Pydantic validation arrays (`[{ loc, msg, type }]`),
 * and structured object/scalar `detail` values cleanly.
 *
 * @param {number} status
 * @param {unknown} body
 * @returns {string}
 */
export function formatAdminApiError(status, body) {
  const fallback = `Request failed (${status})`;
  if (!body || typeof body !== "object" || !("detail" in body)) {
    return fallback;
  }

  const { detail } = /** @type {{ detail?: unknown }} */ (body);
  if (typeof detail === "string") {
    const trimmed = detail.trim();
    return trimmed || fallback;
  }

  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => {
        if (typeof item === "string") {
          return item.trim();
        }
        if (item && typeof item === "object") {
          const entry = /** @type {{ loc?: unknown; msg?: unknown }} */ (item);
          const loc = Array.isArray(entry.loc)
            ? entry.loc
                .filter((part) => part !== undefined && part !== null && part !== "")
                .map((part) => String(part))
                .join(".")
            : "";
          const msg = typeof entry.msg === "string" ? entry.msg.trim() : "";
          if (loc && msg) return `${loc}: ${msg}`;
          if (msg) return msg;
          if (loc) return loc;
          try {
            return JSON.stringify(item);
          } catch {
            return "";
          }
        }
        return item === undefined || item === null ? "" : String(item);
      })
      .filter(Boolean);

    return messages.length > 0 ? messages.join("; ") : fallback;
  }

  if (detail !== null && detail !== undefined) {
    if (typeof detail === "object") {
      const obj = /** @type {{ message?: unknown; error?: unknown }} */ (detail);
      if (typeof obj.message === "string" && obj.message.trim()) {
        return obj.message.trim();
      }
      if (typeof obj.error === "string" && obj.error.trim()) {
        return obj.error.trim();
      }
      try {
        const serialized = JSON.stringify(detail);
        return serialized && serialized !== "{}" ? serialized : fallback;
      } catch {
        return fallback;
      }
    }
    const text = String(detail).trim();
    return text || fallback;
  }

  return fallback;
}
