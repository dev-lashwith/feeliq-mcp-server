/**
 * Pure sizing helpers for custom slidable/resizable drawers.
 */

export const DEFAULT_SNAP_FULL_THRESHOLD_PX = 14;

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
