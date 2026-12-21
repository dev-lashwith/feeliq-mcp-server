import assert from "node:assert/strict";
import test from "node:test";
import {
  clampDrawerWidth,
  computeDrawerWidthFromPointer,
} from "../src/components/drawerResize.mjs";

test("clampDrawerWidth clamps between minWidth and full viewport width with snap to full left", () => {
  assert.equal(clampDrawerWidth(200, 1440, 420), 420);
  assert.equal(clampDrawerWidth(900, 1440, 420), 900);
  assert.equal(clampDrawerWidth(1430, 1440, 420), 1440);
  assert.equal(clampDrawerWidth(1600, 1440, 420), 1440);
  assert.equal(clampDrawerWidth(300, 320, 420), 320);
});

test("computeDrawerWidthFromPointer widens right drawer smoothly up to full left edge", () => {
  // Dragging to x=0 slides all the way to full viewport width (1440px)
  assert.equal(
    computeDrawerWidthFromPointer({
      side: "right",
      clientX: 0,
      viewportWidth: 1440,
      minWidth: 420,
    }),
    1440,
  );
  // Dragging near the left edge within snap threshold snaps cleanly to 1440
  assert.equal(
    computeDrawerWidthFromPointer({
      side: "right",
      clientX: 10,
      viewportWidth: 1440,
      minWidth: 420,
    }),
    1440,
  );
  // Dragging mid-screen gives exact custom width
  assert.equal(
    computeDrawerWidthFromPointer({
      side: "right",
      clientX: 440,
      viewportWidth: 1440,
      minWidth: 420,
    }),
    1000,
  );
  // Dragging too far right clamps to minWidth
  assert.equal(
    computeDrawerWidthFromPointer({
      side: "right",
      clientX: 1350,
      viewportWidth: 1440,
      minWidth: 420,
    }),
    420,
  );
});
