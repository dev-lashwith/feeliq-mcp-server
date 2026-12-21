export declare const DEFAULT_SNAP_FULL_THRESHOLD_PX: number;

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
