// Cut-out finishing: clean edges (the old background taken out of the edge pixels, alpha choked) and the gentle colour match.
import { test } from "node:test";
import assert from "node:assert/strict";
import { cleanEdges, fromLab, matchColours, toLab } from "../../src/adjust.js";

/** A w x h RGBA image: fn(x, y) -> [r, g, b, a] */
const image = (w, h, fn) => {
  const b = Buffer.alloc(w * h * 4);
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) b.set(fn(x, y), (y * w + x) * 4);
  return b;
};
const px = (b, w, x, y) => [...b.subarray((y * w + x) * 4, (y * w + x) * 4 + 4)];
const hue = ([L, a, b]) => (Math.atan2(b, a) * 180) / Math.PI;

test("clean edges: an edge pixel gets the product's colour back, without the old background; the alpha is choked", () => {
  const B = [200, 210, 220]; // the photo's background
  const F = [200, 40, 30]; // the product
  const w = 60;
  const mix = (a) => [...F.map((f, k) => Math.round((a / 255) * f + (1 - a / 255) * B[k])), a];
  // product in the middle, a ring of half-transparent edge pixels, background around
  const src = image(w, w, (x, y) => {
    const d = Math.max(Math.abs(x - 30), Math.abs(y - 30));
    return d < 12 ? [...F, 255] : d < 14 ? mix(128) : d < 15 ? mix(10) : [...B, 0];
  });
  const r = cleanEdges(src, w, w);
  assert.deepEqual(r.background, B);
  const edge = px(r.rgba, w, 30 + 12, 30);
  for (let k = 0; k < 3; k++) assert.ok(Math.abs(edge[k] - F[k]) <= 2, `edge colour ${edge} is the product's ${F}, not the mix ${px(src, w, 42, 30)}`);
  assert.equal(edge[3], Math.round(((128 - 18) * 255) / 237), "alpha choked by 18/255");
  assert.deepEqual(px(r.rgba, w, 30, 30), [...F, 255], "the solid product stays exactly as it was");
  assert.equal(px(r.rgba, w, 30 + 14, 30)[3], 0, "the faint outer halo (alpha 10) goes");
  assert.equal(px(r.rgba, w, 2, 2)[3], 0);
});

test("clean edges: with (almost) no background left in the crop, colours stay as they are", () => {
  const src = image(30, 30, (x) => (x === 0 ? [90, 90, 90, 128] : [10, 120, 200, 255]));
  const r = cleanEdges(src, 30, 30);
  assert.equal(r.background, null);
  assert.equal(r.recovered, 0);
  assert.deepEqual(px(r.rgba, 30, 0, 5).slice(0, 3), [90, 90, 90]);
});

test("Lab round trip", () => {
  for (const c of [[0, 0, 0], [255, 255, 255], [214, 62, 56], [18, 30, 90], [128, 128, 128], [250, 200, 20]]) {
    const back = fromLab(...toLab(...c));
    back.forEach((v, k) => assert.ok(Math.abs(v - c[k]) <= 1, `${c} -> ${back}`));
  }
});

test("gentle match: the product moves a little toward the scene and keeps its colour", () => {
  const w = 40;
  // an orange jacket with some shading, a transparent margin
  const jacket = image(w, w, (x, y) => (x < 4 ? [0, 0, 0, 0] : [214 - y, 62 + (x % 7), 56, 255]));
  const scene = (rgb) => Buffer.from(Array.from({ length: 64 * 64 }, (_, i) => rgb.map((c) => c + (i % 9) - 4)).flat());
  const dark = matchColours(jacket, scene([40, 45, 60]));
  const light = matchColours(jacket, scene([235, 232, 225]));
  assert.ok(dark.applied && light.applied);
  assert.ok(dark.lightness < 0 && light.lightness > 0, `darker on a dark scene (${dark.lightness}), lighter on a light one (${light.lightness})`);
  for (const m of [dark, light]) {
    assert.ok(Math.abs(m.lightness) < 12, `a gentle shift (${m.lightness} L)`);
    assert.ok(m.saturation >= 0.92 && m.saturation <= 1.15, `saturation within 0.92-1.15 (${m.saturation})`);
    assert.ok(m.contrast >= 0.8 && m.contrast <= 1.25, `contrast within 0.8-1.25 (${m.contrast})`);
    const before = toLab(...px(jacket, w, 20, 20).slice(0, 3));
    const after = toLab(...px(m.rgba, w, 20, 20).slice(0, 3));
    assert.ok(Math.abs(hue(after) - hue(before)) < 6, `the jacket stays orange (hue ${hue(before).toFixed(1)} -> ${hue(after).toFixed(1)})`);
    assert.deepEqual(px(m.rgba, w, 1, 1), [0, 0, 0, 0], "transparent pixels untouched");
    assert.equal(px(m.rgba, w, 20, 20)[3], 255, "alpha untouched");
  }
  // a grey scene can't wash the colour out: saturation stops at 0.92
  assert.equal(matchColours(jacket, scene([128, 128, 128])).saturation, 0.92);
});

test("gentle match: nothing solid to match -> not applied", () => {
  const ghost = image(20, 20, () => [30, 30, 30, 120]);
  const r = matchColours(ghost, Buffer.alloc(300, 200));
  assert.equal(r.applied, false);
  assert.match(r.reason, /no solid product pixels/);
  assert.equal(r.rgba, ghost);
});
