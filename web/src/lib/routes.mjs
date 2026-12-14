/**
 * Determine whether an incoming request pathname should be proxied directly
 * to the internal FastAPI MCP API (`mcp-api`) rather than handled by Next.js.
 *
 * UI routes (`/`, `/studio`, `/studio/login`, `/mcp/docs`, `/_next/*`, `/assets/*`)
 * return `false` so they are served by Next.js.
 *
 * @param {string} pathname
 * @returns {boolean}
 */
export function shouldProxyToMcpApi(pathname) {
  if (!pathname) return false;
  const cleanPath = String(pathname).split("?")[0];

  if (cleanPath === "/mcp/docs" || cleanPath.startsWith("/mcp/docs/")) {
    return false;
  }

  if (cleanPath === "/studio/api" || cleanPath.startsWith("/studio/api/")) {
    return true;
  }

  if (cleanPath === "/mcp" || cleanPath.startsWith("/mcp/")) {
    return true;
  }

  if (cleanPath === "/openapi.json" || cleanPath === "/health") {
    return true;
  }

  if (cleanPath.startsWith("/api/pages/")) {
    return true;
  }

  return false;
}
