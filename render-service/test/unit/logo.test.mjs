// Logo extraction: a gold logo on textured navy with a vignette and a soft grey ✦ in the corner -> the logo alone on
// transparency; the background goes inside the outlines too ("remove") or stays there ("keep"); a plain white
// background still works.
import { test } from "node:test";
import assert from "node:assert/strict";
import { extractLogo, metalStops } from "../../src/logo.js";

const W = 600;
const H = 400;
/** a test logo: navy with grain and a vignette; a gold ring (navy hole inside), two gold bars under it, a grey star */
function synthetic({ white = false } = {}) {
  const d = Buffer.alloc(W * H * 4);
  let seed = 7;
  const rnd = () => ((seed = (seed * 1103515245 + 12345) & 0x7fffffff) / 0x7fffffff - 0.5) * 2;
  for (let y = 0; y < H; y++) {
    for (let x = 0; x < W; x++) {
      const q = (y * W + x) * 4;
      const v = Math.hypot((x - 300) / 300, (y - 200) / 200); // vignette: lighter in the middle
      let c = white ? [250, 250, 248] : [22 - v * 10 + rnd() * 5, 36 - v * 12 + rnd() * 5, 58 - v * 16 + rnd() * 6];
      const r = Math.hypot(x - 300, y - 150);
      const gold = (t) => [150 + 90 * t, 115 + 80 * t, 50 + 50 * t];
      if (r > 70 && r < 100) c = gold((r - 70) / 30); // the ring; its inside (r < 70) stays background
      if (y > 270 && y < 300 && x > 180 && x < 420) c = gold((x - 180) / 240); // a word
      if (y > 315 && y < 330 && x > 240 && x < 360) c = gold(0.5); // a smaller word, close to it
      const sx = Math.abs(x - 560);
      const sy = Math.abs(y - 370);
      if (sx + sy < 14 && (sx < 3 || sy < 3 || sx + sy < 7)) c = [95, 100, 112]; // the ✦, soft grey
      d[q] = Math.max(0, Math.min(255, Math.round(c[0])));
      d[q + 1] = Math.max(0, Math.min(255, Math.round(c[1])));
      d[q + 2] = Math.max(0, Math.min(255, Math.round(c[2])));
      d[q + 3] = 255;
    }
  }
  return d;
}
/** alpha at a source point after the crop */
const alphaAt = (r, x, y) => {
  const cx = x - r.crop.x;
  const cy = y - r.crop.y;
  if (cx < 0 || cy < 0 || cx >= r.width || cy >= r.height) return null; // cropped away
  return r.rgba[(cy * r.width + cx) * 4 + 3];
};

test("navy with a vignette and grain: the logo stays, the background and the corner ✦ go", () => {
  const r = extractLogo(synthetic(), W, H, { inside: "remove" });
  assert.equal(r.method, "field-keyed-all");
  assert.equal(alphaAt(r, 385, 150), 255, "the ring");
  assert.equal(alphaAt(r, 300, 285), 255, "the word");
  assert.equal(alphaAt(r, 300, 322), 255, "the small word, chained to the logo");
  assert.ok(alphaAt(r, 300, 150) < 10, "the background inside the ring goes too");
  assert.equal(alphaAt(r, 560, 370), null, "the ✦ is cropped away");
  assert.equal(r.removed.length, 1, `one speck removed: ${JSON.stringify(r.removed)}`);
  assert.ok(Math.abs(r.removed[0].box.x - 547) < 6 && Math.abs(r.removed[0].box.y - 357) < 6, JSON.stringify(r.removed[0].box));
  assert.ok(r.crop.x >= 165 && r.crop.x <= 181 && r.crop.x + r.crop.w <= 432 && r.crop.y + r.crop.h <= 342, `cropped to the logo (the word starts at x 181), 2% margin: ${JSON.stringify(r.crop)}`);
  // the corners of the crop are clear (no background left at the edges)
  for (const [x, y] of [[r.crop.x + 2, r.crop.y + 2], [r.crop.x + r.crop.w - 3, r.crop.y + r.crop.h - 3]]) assert.ok(alphaAt(r, x, y) < 10, `corner ${x},${y}`);
});

test('"keep": background colour enclosed by the logo stays opaque', () => {
  const r = extractLogo(synthetic(), W, H, { inside: "keep" });
  assert.equal(r.method, "field-keyed");
  assert.equal(alphaAt(r, 300, 150), 255, "the inside of the ring stays");
  assert.ok(alphaAt(r, r.crop.x + 2, r.crop.y + 2) < 10, "outside it goes");
});

test("a plain white background still works, and the metal stops come out dark to light", () => {
  const r = extractLogo(synthetic({ white: true }), W, H, { inside: "remove" });
  assert.equal(alphaAt(r, 385, 150), 255);
  assert.ok(alphaAt(r, 300, 150) < 10);
  const stops = metalStops(r.rgba, r.width, r.height);
  assert.equal(stops.length, 5);
  const lum = (h) => Number.parseInt(h.slice(1, 3), 16) * 0.2126 + Number.parseInt(h.slice(3, 5), 16) * 0.7152 + Number.parseInt(h.slice(5, 7), 16) * 0.0722;
  for (let i = 1; i < 5; i++) assert.ok(lum(stops[i]) >= lum(stops[i - 1]), `stop ${i} is not darker: ${stops}`);
});
