export declare const DEFAULT_SNAP_FULL_THRESHOLD_PX: number;
export declare const DEFAULT_SIDEBAR_WIDTH_PX: number;
export declare const DEFAULT_SIDEBAR_MIN_PX: number;
export declare const DEFAULT_SIDEBAR_MAX_PX: number;
export declare const DEFAULT_SIDEBAR_COLLAPSE_PX: number;

export declare function clampDrawerWidth(
  widthPx: number,
  viewportWidth: number,
  minWidth?: number,
  snapThreshold?: number,
): number;

export declare function computeDrawerWidthFromPointer(params: {
  side: "left" | "right";
  clientX: number;
  viewportWidth: number;
  minWidth?: number;
  snapThreshold?: number;
}): number;

export declare function computeSidebarResize(params: {
  clientX: number;
  viewportWidth: number;
  minWidth?: number;
  maxWidth?: number;
  collapseThreshold?: number;
}): { collapsed: boolean; widthPx: number };
