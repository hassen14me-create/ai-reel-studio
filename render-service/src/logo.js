// Logo extraction: a logo on a plain-ish background (one colour, possibly with a texture, a gradient or a vignette, and
// maybe a small mark in a corner such as an image tool's ✦) -> the logo alone on transparency, cropped.
//  1. The background colour field: the border ring's median colour first, then, once a rough logo mask exists, the
//     colour of the background pixels around every point (a coarse grid, blurred), so a gradient or vignette goes too.
//  2. Every pixel's distance from the background there; Otsu's threshold on those distances splits background from logo,
//     with a soft ramp around it (anti-aliased edges and glows stay soft).
//  3. inside "remove": the background colour goes everywhere (line art: the navy inside a jacket outline or a letter);
//     "keep": only background connected to the border (white text on a badge stays).
//  4. The background colour out of the soft edge pixels (cleanEdges), then small specks far from the logo are dropped
//     (a ✦ in a corner, dust), and the result is cropped to the logo with a small margin.
// Generic: nothing in here knows any shop.
import { cleanEdges } from "./adjust.js";

const CELL = 16; // px per cell of the background colour field
const NEAR = 0.06; // parts closer than this share of the image's short side belong to the same logo (chained)
const SPECK = 0.1; // a part outside the logo's chain and smaller than this share of the biggest part is a speck

/** Otsu's threshold of a histogram (counts per bin). */
function otsu(hist) {
  let total = 0;
  let sum = 0;
  for (let i = 0; i < hist.length; i++) {
    total += hist[i];
    sum += i * hist[i];
  }
  let wB = 0;
  let sumB = 0;
  let best = 0;
  let at = 0;
  for (let t = 0; t < hist.length; t++) {
    wB += hist[t];
    if (!wB) continue;
    const wF = total - wB;
    if (!wF) break;
    sumB += t * hist[t];
    const between = wB * wF * (sumB / wB - (sum - sumB) / wF) ** 2;
    if (between > best) {
      best = between;
      at = t;
    }
  }
  return at;
}

/** The background colour at every cell: the mean of the pixels marked background around it (normalized, blurred). */
function backgroundField(data, w, h, isBg) {
  const gw = Math.ceil(w / CELL);
  const gh = Math.ceil(h / CELL);
  const sum = new Float64Array(gw * gh * 3);
  const cnt = new Float64Array(gw * gh);
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const q = y * w + x;
      if (!isBg(q)) continue;
      const c = ((y / CELL) | 0) * gw + ((x / CELL) | 0);
      for (let k = 0; k < 3; k++) sum[c * 3 + k] += data[q * 4 + k];
      cnt[c]++;
    }
  }
  // blur sums and counts together (normalized convolution): cells under the logo take their neighbours' colour
  for (let pass = 0; pass < 6; pass++) {
    const s2 = new Float64Array(sum.length);
    const c2 = new Float64Array(cnt.length);
    for (let gy = 0; gy < gh; gy++) {
      for (let gx = 0; gx < gw; gx++) {
        let n = 0;
        for (let dy = -1; dy <= 1; dy++) {
          for (let dx = -1; dx <= 1; dx++) {
            const x = Math.min(gw - 1, Math.max(0, gx + dx));
            const y = Math.min(gh - 1, Math.max(0, gy + dy));
            const c = y * gw + x;
            c2[gy * gw + gx] += cnt[c];
            for (let k = 0; k < 3; k++) s2[(gy * gw + gx) * 3 + k] += sum[c * 3 + k];
            n++;
          }
        }
      }
    }
    sum.set(s2);
    cnt.set(c2);
  }
  const field = new Float32Array(gw * gh * 3);
  for (let c = 0; c < gw * gh; c++) for (let k = 0; k < 3; k++) field[c * 3 + k] = cnt[c] ? sum[c * 3 + k] / cnt[c] : 0;
  // per pixel, bilinear between cell centres
  return (q, k) => {
    const x = (q % w) / CELL - 0.5;
    const y = Math.floor(q / w) / CELL - 0.5;
    const x0 = Math.max(0, Math.min(gw - 1, Math.floor(x)));
    const y0 = Math.max(0, Math.min(gh - 1, Math.floor(y)));
    const x1 = Math.min(gw - 1, x0 + 1);
    const y1 = Math.min(gh - 1, y0 + 1);
    const fx = Math.max(0, Math.min(1, x - x0));
    const fy = Math.max(0, Math.min(1, y - y0));
    const v = (gx, gy) => field[(gy * gw + gx) * 3 + k];
    return (v(x0, y0) * (1 - fx) + v(x1, y0) * fx) * (1 - fy) + (v(x0, y1) * (1 - fx) + v(x1, y1) * fx) * fy;
  };
}

/** Connected parts of a mask (8-neighbours): [{pixels: [q], area, box}], biggest first. */
function parts(mask, w, h) {
  const seen = new Uint8Array(mask.length);
  const out = [];
  for (let s = 0; s < mask.length; s++) {
    if (!mask[s] || seen[s]) continue;
    const stack = [s];
    seen[s] = 1;
    const px = [];
    let x0 = Infinity;
    let y0 = Infinity;
    let x1 = -1;
    let y1 = -1;
    while (stack.length) {
      const q = stack.pop();
      px.push(q);
      const x = q % w;
      const y = (q - x) / w;
      if (x < x0) x0 = x;
      if (x > x1) x1 = x;
      if (y < y0) y0 = y;
      if (y > y1) y1 = y;
      for (let dy = -1; dy <= 1; dy++) {
        for (let dx = -1; dx <= 1; dx++) {
          const nx = x + dx;
          const ny = y + dy;
          if (nx < 0 || ny < 0 || nx >= w || ny >= h) continue;
          const r = ny * w + nx;
          if (mask[r] && !seen[r]) {
            seen[r] = 1;
            stack.push(r);
          }
        }
      }
    }
    out.push({ pixels: px, area: px.length, box: { x: x0, y: y0, w: x1 - x0 + 1, h: y1 - y0 + 1 } });
  }
  return out.sort((a, b) => b.area - a.area);
}

const grow = (b, m) => ({ x: b.x - m, y: b.y - m, w: b.w + 2 * m, h: b.h + 2 * m });
const meets = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

/**
 * data: RGBA pixels (w x h, opaque). Returns { rgba, width, height (cropped), crop: {x, y, w, h} in the source,
 * background: [r, g, b] (the border's median), threshold, removed: [{box, area}] (specks dropped), method }.
 */
export function extractLogo(data, w, h, { inside = "remove" } = {}) {
  const n = w * h;
  const ring = Math.max(2, Math.round(Math.min(w, h) * 0.02));
  const border = [];
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) if (x < ring || y < ring || x >= w - ring || y >= h - ring) border.push(y * w + x);
  const med = [0, 1, 2].map((k) => border.map((q) => data[q * 4 + k]).sort((a, b) => a - b)[border.length >> 1]);
  // pass 1: one colour for the whole background
  const distTo = (bg) => {
    const d = new Float32Array(n);
    for (let q = 0; q < n; q++) d[q] = Math.hypot(data[q * 4] - bg(q, 0), data[q * 4 + 1] - bg(q, 1), data[q * 4 + 2] - bg(q, 2));
    return d;
  };
  const thresholdOf = (d) => {
    const hist = new Uint32Array(443);
    for (let q = 0; q < n; q++) hist[Math.min(442, Math.round(d[q]))]++;
    return Math.max(12, otsu(hist));
  };
  let d = distTo((q, k) => med[k]);
  let t = thresholdOf(d);
  // pass 2: the background colour field around every point (gradients, vignettes), from what pass 1 called background
  const rough = d;
  const roughT = t;
  const field = backgroundField(data, w, h, (q) => rough[q] < roughT * 0.6);
  d = distTo(field);
  // Otsu alone can split a grainy background's own noise when the logo covers little of the image: the threshold
  // never goes below the border's (all background) noise, 2.5 x its 99th percentile distance
  const noise = border.map((q) => d[q]).sort((a, b) => a - b)[Math.floor(border.length * 0.99)];
  t = Math.max(thresholdOf(d), Math.round(noise * 2.5 + 6));
  const ramp = Math.max(6, t * 0.35);
  let alpha = new Uint8Array(n);
  for (let q = 0; q < n; q++) alpha[q] = Math.max(0, Math.min(255, Math.round(((d[q] - (t - ramp)) / (2 * ramp)) * 255)));
  if (inside === "keep") {
    // only background reachable from the border goes; enclosed background colour stays opaque
    const reach = new Uint8Array(n);
    const stack = border.filter((q) => alpha[q] < 128);
    for (const q of stack) reach[q] = 1;
    while (stack.length) {
      const q = stack.pop();
      const x = q % w;
      for (const r of [x > 0 ? q - 1 : -1, x < w - 1 ? q + 1 : -1, q - w, q + w]) {
        if (r >= 0 && r < n && !reach[r] && alpha[r] < 255) {
          reach[r] = 1;
          stack.push(r);
        }
      }
    }
    for (let q = 0; q < n; q++) if (!reach[q]) alpha[q] = 255;
  }
  let rgba = Buffer.from(data);
  for (let q = 0; q < n; q++) rgba[q * 4 + 3] = alpha[q];
  rgba = cleanEdges(rgba, w, h).rgba;
  // specks: the logo is the biggest part plus every part chained to it (each within NEAR of one already in); a small
  // part outside that chain is a speck (a ✦ in a corner, dust)
  // parts are what is visible at all (a soft grey mark may only be 40% opaque), not only what is solid
  const solid = new Uint8Array(n);
  for (let q = 0; q < n; q++) solid[q] = rgba[q * 4 + 3] >= 40 ? 1 : 0;
  const ps = parts(solid, w, h);
  const removed = [];
  if (ps.length) {
    const near = Math.round(Math.min(w, h) * NEAR);
    const chained = new Set([ps[0]]);
    for (let grew = true; grew; ) {
      grew = false;
      for (const p of ps) {
        if (chained.has(p) || ![...chained].some((c) => meets(grow(c.box, near), p.box))) continue;
        chained.add(p);
        grew = true;
      }
    }
    for (const p of ps) {
      if (chained.has(p) || p.area >= ps[0].area * SPECK) continue;
      // the speck and its soft halo
      const halo = grow(p.box, Math.max(4, Math.round(Math.min(w, h) * 0.006)));
      for (let y = Math.max(0, halo.y); y < Math.min(h, halo.y + halo.h); y++) for (let x = Math.max(0, halo.x); x < Math.min(w, halo.x + halo.w); x++) rgba[(y * w + x) * 4 + 3] = 0;
      removed.push({ box: p.box, area: p.area });
    }
  }
  // crop to what is left (alpha > 8) with a 2% margin
  let x0 = w;
  let y0 = h;
  let x1 = -1;
  let y1 = -1;
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      if (rgba[(y * w + x) * 4 + 3] <= 8) continue;
      if (x < x0) x0 = x;
      if (x > x1) x1 = x;
      if (y < y0) y0 = y;
      if (y > y1) y1 = y;
    }
  }
  if (x1 < 0) return { rgba: null, method: "empty", background: med, threshold: t, removed };
  const m = Math.round(Math.min(w, h) * 0.02);
  const crop = { x: Math.max(0, x0 - m), y: Math.max(0, y0 - m) };
  crop.w = Math.min(w, x1 + m + 1) - crop.x;
  crop.h = Math.min(h, y1 + m + 1) - crop.y;
  const out = Buffer.alloc(crop.w * crop.h * 4);
  for (let y = 0; y < crop.h; y++) rgba.copy(out, y * crop.w * 4, ((crop.y + y) * w + crop.x) * 4, ((crop.y + y) * w + crop.x + crop.w) * 4);
  return { rgba: out, width: crop.w, height: crop.h, crop, background: med, threshold: Math.round(t), removed, method: inside === "keep" ? "field-keyed" : "field-keyed-all" };
}

/**
 * Gradient stops for a metallic look, from the logo's own colour: the opaque pixels sorted by brightness, the mean
 * colour at 5 levels (dark to light). Returns ["#rrggbb", ...] or null (too few opaque pixels).
 */
export function metalStops(rgba, w, h) {
  const px = [];
  for (let q = 0; q < w * h; q++) if (rgba[q * 4 + 3] >= 240) px.push([rgba[q * 4], rgba[q * 4 + 1], rgba[q * 4 + 2]]);
  if (px.length < 500) return null;
  const lum = (p) => 0.2126 * p[0] + 0.7152 * p[1] + 0.0722 * p[2];
  px.sort((a, b) => lum(a) - lum(b));
  const hex = (c) => `#${c.map((v) => Math.round(v).toString(16).padStart(2, "0")).join("")}`;
  return [0.08, 0.3, 0.55, 0.8, 0.97].map((p) => {
    const i = Math.floor(p * (px.length - 1));
    const win = px.slice(Math.max(0, i - 200), i + 200);
    return hex([0, 1, 2].map((k) => win.reduce((s, c) => s + c[k], 0) / win.length));
  });
}
