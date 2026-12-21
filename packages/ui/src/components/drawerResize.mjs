/**
 * Pure sizing helpers for custom slidable/resizable drawers and AppShell sidebars.
 */

export const DEFAULT_SNAP_FULL_THRESHOLD_PX = 14;
export const DEFAULT_SIDEBAR_WIDTH_PX = 248;
export const DEFAULT_SIDEBAR_MIN_PX = 176;
export const DEFAULT_SIDEBAR_MAX_PX = 480;
export const DEFAULT_SIDEBAR_COLLAPSE_PX = 96;

/**
 * Clamp a proposed drawer pixel width into [effectiveMin, viewportWidth],
 * snapping cleanly to full viewport width when within the snap threshold.
 *
 * @param {number} widthPx
 * @param {number} viewportWidth
 * @param {number} [minWidth=360]
 * @param {number} [snapThreshold=DEFAULT_SNAP_FULL_THRESHOLD_PX]
 * @returns {number}
 */
export function clampDrawerWidth(
  widthPx,
  viewportWidth,
  minWidth = 360,
  snapThreshold = DEFAULT_SNAP_FULL_THRESHOLD_PX,
) {
  if (!Number.isFinite(viewportWidth) || viewportWidth <= 0) {
    return Math.max(1, Math.round(Number.isFinite(widthPx) ? widthPx : minWidth));
  }
  const maxWidth = Math.round(viewportWidth);
  const safeMin = Math.min(Math.max(120, Math.round(minWidth)), maxWidth);
  const numeric = Number.isFinite(widthPx) ? widthPx : safeMin;
  if (numeric >= maxWidth - Math.max(0, snapThreshold)) {
    return maxWidth;
  }
  return Math.max(safeMin, Math.min(maxWidth, Math.round(numeric)));
}

/**
 * Compute new drawer pixel width from a horizontal pointer drag position.
 *
 * @param {object} params
 * @param {"left" | "right"} params.side
 * @param {number} params.clientX
 * @param {number} params.viewportWidth
 * @param {number} [params.minWidth=360]
 * @param {number} [params.snapThreshold=DEFAULT_SNAP_FULL_THRESHOLD_PX]
 * @returns {number}
 */
export function computeDrawerWidthFromPointer({
  side,
  clientX,
  viewportWidth,
  minWidth = 360,
  snapThreshold = DEFAULT_SNAP_FULL_THRESHOLD_PX,
}) {
  const rawWidth = side === "left" ? clientX : viewportWidth - clientX;
  return clampDrawerWidth(rawWidth, viewportWidth, minWidth, snapThreshold);
}

/**
 * Clamp a desktop sidebar width or collapse cleanly to 0px (full left)
 * when dragged past the collapse threshold.
 *
 * @param {object} params
 * @param {number} params.clientX
 * @param {number} params.viewportWidth
 * @param {number} [params.minWidth=DEFAULT_SIDEBAR_MIN_PX]
 * @param {number} [params.maxWidth=DEFAULT_SIDEBAR_MAX_PX]
 * @param {number} [params.collapseThreshold=DEFAULT_SIDEBAR_COLLAPSE_PX]
 * @returns {{ collapsed: boolean, widthPx: number }}
 */
export function computeSidebarResize({
  clientX,
  viewportWidth,
  minWidth = DEFAULT_SIDEBAR_MIN_PX,
  maxWidth = DEFAULT_SIDEBAR_MAX_PX,
  collapseThreshold = DEFAULT_SIDEBAR_COLLAPSE_PX,
}) {
  const safeX = Number.isFinite(clientX) ? clientX : DEFAULT_SIDEBAR_WIDTH_PX;
  if (safeX <= collapseThreshold) {
    return { collapsed: true, widthPx: 0 };
  }
  const safeViewport = Number.isFinite(viewportWidth) && viewportWidth > 0 ? viewportWidth : 1280;
  const ceiling = Math.max(minWidth, Math.min(maxWidth, Math.round(safeViewport) - 280));
  const widthPx = Math.max(minWidth, Math.min(ceiling, Math.round(safeX)));
  return { collapsed: false, widthPx };
}
