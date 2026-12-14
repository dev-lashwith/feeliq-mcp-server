/**
 * Determine whether an incoming request pathname should be proxied directly
 * to the internal FastAPI Admin API (`admin-api`) rather than handled by Next.js.
 *
 * UI routes (`/`, `/_next/*`, `/assets/*`) return `false` so they are served by Next.js.
 * All `/admin` and `/admin/*` endpoints proxy directly to `ADMIN_API_INTERNAL_URL`.
 *
 * @param {string} pathname
 * @returns {boolean}
 */
export function shouldProxyToAdminApi(pathname) {
  if (!pathname) return false;
  const cleanPath = String(pathname).split("?")[0];
  return cleanPath === "/admin" || cleanPath.startsWith("/admin/");
}
