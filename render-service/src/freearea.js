// The free area of a template background: the empty rectangle where a product can go without touching the
// template's own elements (logo, shop name, text, price tag, frame). Found once, when a template is saved; Hassan
// confirms it on a preview. Steps, on a small grid (the long side GRID cells):
//   1. elements: pixels that stand out from the smoothed background (a blurred copy absorbs paper texture and
//      vignettes) by colour, or that carry a strong edge; specks are dropped, strokes merged;
//   2. the biggest empty rectangle centred left-right on the canvas (products are centred), unless an off-centre one
//      holds a much bigger product (a template whose free side is left or right);
//   3. "biggest" = the biggest square product it holds (min of width and height), then the biggest area.
// A margin from the canvas edges is kept; the product's own gap from the elements is the design's job (the skill's
// box minus 24 px, 48 px at the bottom for the shadow).
import { ffmpeg, probe } from "./media.js";

export const GRID = 256;
const EDGE_MARGIN = 0.03; // of the long side
const OFF_CENTRE_GAIN = 1.4; // an off-centre area must hold a product this much bigger to win

/** Element mask (1 = template element) from the template's RGB on the grid and its blurred copy. */
export function elementMask(rgb, blur, gw, gh) {
  const n = gw * gh;
  const diff = new Float32Array(n);
  const luma = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    const r = rgb[i * 3], g = rgb[i * 3 + 1], b = rgb[i * 3 + 2];
    luma[i] = 0.299 * r + 0.587 * g + 0.114 * b;
    diff[i] = Math.max(Math.abs(r - blur[i * 3]), Math.abs(g - blur[i * 3 + 1]), Math.abs(b - blur[i * 3 + 2]));
  }
  const edge = new Float32Array(n);
  for (let y = 1; y < gh - 1; y++) {
    for (let x = 1; x < gw - 1; x++) {
      const p = (dx, dy) => luma[(y + dy) * gw + x + dx];
      const sx = p(1, -1) + 2 * p(1, 0) + p(1, 1) - p(-1, -1) - 2 * p(-1, 0) - p(-1, 1);
      const sy = p(-1, 1) + 2 * p(0, 1) + p(1, 1) - p(-1, -1) - 2 * p(0, -1) - p(1, -1);
      edge[y * gw + x] = Math.hypot(sx, sy) / 4;
    }
  }
  // thresholds from the background's own noise: the median is the texture, elements stand far above it
  const median = (a) => Float32Array.from(a).sort()[a.length >> 1];
  const tDiff = Math.max(14, median(diff) * 5);
  const tEdge = Math.max(16, median(edge) * 6);
  let mask = new Uint8Array(n);
  for (let i = 0; i < n; i++) mask[i] = diff[i] > tDiff || edge[i] > tEdge ? 1 : 0;
  // merge strokes (letters into words), then drop specks (texture, JPEG noise)
  const grown = new Uint8Array(n);
  for (let y = 0; y < gh; y++) {
    for (let x = 0; x < gw; x++) {
      if (!mask[y * gw + x]) continue;
      for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
        const xx = x + dx, yy = y + dy;
        if (xx >= 0 && yy >= 0 && xx < gw && yy < gh) grown[yy * gw + xx] = 1;
      }
    }
  }
  mask = grown;
  const seen = new Uint8Array(n);
  const minCells = Math.max(6, Math.round(n * 0.00015));
  for (let s = 0; s < n; s++) {
    if (!mask[s] || seen[s]) continue;
    const comp = [s];
    seen[s] = 1;
    for (let k = 0; k < comp.length; k++) {
      const i = comp[k];
      const x = i % gw, y = (i / gw) | 0;
      for (const j of [x > 0 ? i - 1 : -1, x < gw - 1 ? i + 1 : -1, y > 0 ? i - gw : -1, y < gh - 1 ? i + gw : -1]) {
        if (j >= 0 && mask[j] && !seen[j]) {
          seen[j] = 1;
          comp.push(j);
        }
      }
    }
    if (comp.length < minCells) for (const i of comp) mask[i] = 0;
  }
  return { mask, diff, thresholds: { diff: +tDiff.toFixed(1), edge: +tEdge.toFixed(1) } };
}

const SIDE_TOLERANCE = 0.9; // a rectangle whose square product is at least 90% of the best one may win on area

/**
 * The best empty rectangle in the mask, in grid cells: { x, y, w, h, centred }.
 * Centred: symmetric around the canvas's middle column. Off-centre: any position (largest rectangle in a histogram).
 * Best: the biggest area among the rectangles that hold a square product at least 90% of the biggest possible (so a
 * wide band beats a slightly taller narrow box: shoes and bags are wide).
 */
export function bestRectangle(mask, gw, gh, { band = null } = {}) {
  const m = Math.round(Math.max(gw, gh) * EDGE_MARGIN);
  const free = (x, y) => x >= m && y >= m && x < gw - m && y < gh - m && !mask[y * gw + x];
  // centred: for each row, the half-width that stays free around the middle; every run of rows is a candidate. With a
  // band, only the rows between the top elements and the bottom row count (the product sits between them, not beside
  // the logo up to the top edge).
  const cx = gw / 2;
  const half = new Int32Array(gh);
  for (let y = 0; y < gh; y++) {
    if (band && (y < band.y0 || y >= band.y1)) continue;
    let k = 0;
    while (free(Math.floor(cx - 1 - k), y) && free(Math.ceil(cx + k), y)) k++;
    half[y] = k;
  }
  const centredRects = (visit) => {
    for (let y0 = 0; y0 < gh; y0++) {
      let hw = Infinity;
      for (let y1 = y0; y1 < gh; y1++) {
        hw = Math.min(hw, half[y1]);
        if (!hw) break;
        visit(Math.floor(cx - hw), y0, 2 * hw, y1 - y0 + 1);
      }
    }
  };
  // off-centre: maximal rectangles via column heights
  const anyRects = (visit) => {
    const height = new Int32Array(gw);
    for (let y = 0; y < gh; y++) {
      const inBand = !band || (y >= band.y0 && y < band.y1);
      for (let x = 0; x < gw; x++) height[x] = inBand && free(x, y) ? height[x] + 1 : 0;
      for (let x0 = 0; x0 < gw; x0++) {
        let hmin = Infinity;
        for (let x1 = x0; x1 < gw && height[x1]; x1++) {
          hmin = Math.min(hmin, height[x1]);
          visit(x0, y - hmin + 1, x1 - x0 + 1, hmin);
        }
      }
    }
  };
  const best = (rects) => {
    let side = 0;
    rects((x, y, w, h) => (side = Math.max(side, Math.min(w, h))));
    let r = null;
    rects((x, y, w, h) => {
      if (Math.min(w, h) >= side * SIDE_TOLERANCE && (!r || w * h > r.w * r.h)) r = { x, y, w, h };
    });
    return r && { ...r, side };
  };
  const centred = best(centredRects);
  const any = best(anyRects);
  if (!centred && !any) return null;
  const pick = centred && centred.side * OFF_CENTRE_GAIN >= (any?.side ?? 0) ? { ...centred, centred: true } : { ...any, centred: false };
  delete pick.side;
  return pick;
}

/** The biggest empty rectangle (by area, no margin) of the mask inside a box of grid cells, or null. */
export function largestEmptyIn(mask, gw, box) {
  let best = null;
  const height = new Int32Array(box.w);
  for (let y = box.y; y < box.y + box.h; y++) {
    for (let i = 0; i < box.w; i++) height[i] = mask[y * gw + box.x + i] ? 0 : height[i] + 1;
    for (let x0 = 0; x0 < box.w; x0++) {
      let hmin = Infinity;
      for (let x1 = x0; x1 < box.w && height[x1]; x1++) {
        hmin = Math.min(hmin, height[x1]);
        const w = x1 - x0 + 1;
        if (!best || w * hmin > best.w * best.h) best = { x: box.x + x0, y: y - hmin + 1, w, h: hmin };
      }
    }
  }
  return best;
}

const GROUP = 4; // cells: strokes within this distance belong to one element (letters into words, words into a logo)

/**
 * The template's elements, grouped (a logo with its text is one element; a price tag with its string is one), in grid
 * cells: [{ box, kind: "frame" (an outline that is empty inside: a tag, a badge) | "element", inside (a frame's empty
 * inside), color }], sorted top to bottom.
 */
export function groupElements(mask, rgb, gw, gh, diff = null) {
  const n = gw * gh;
  const grown = new Uint8Array(n);
  for (let y = 0; y < gh; y++) {
    for (let x = 0; x < gw; x++) {
      if (!mask[y * gw + x]) continue;
      for (let dy = -GROUP; dy <= GROUP; dy++) {
        for (let dx = -GROUP; dx <= GROUP; dx++) {
          const xx = x + dx, yy = y + dy;
          if (xx >= 0 && yy >= 0 && xx < gw && yy < gh) grown[yy * gw + xx] = 1;
        }
      }
    }
  }
  const seen = new Uint8Array(n);
  const out = [];
  for (let s = 0; s < n; s++) {
    if (!grown[s] || seen[s]) continue;
    const q = [s];
    seen[s] = 1;
    let x0 = gw, y0 = gh, x1 = -1, y1 = -1;
    for (let k = 0; k < q.length; k++) {
      const p = q[k];
      const x = p % gw, y = (p / gw) | 0;
      if (mask[p]) [x0, y0, x1, y1] = [Math.min(x0, x), Math.min(y0, y), Math.max(x1, x), Math.max(y1, y)];
      for (const j of [x > 0 ? p - 1 : -1, x < gw - 1 ? p + 1 : -1, y > 0 ? p - gw : -1, y < gh - 1 ? p + gw : -1]) {
        if (j >= 0 && grown[j] && !seen[j]) {
          seen[j] = 1;
          q.push(j);
        }
      }
    }
    if (x1 < 0) continue;
    const box = { x: x0, y: y0, w: x1 - x0 + 1, h: y1 - y0 + 1 };
    const inkPx = [];
    for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) if (mask[y * gw + x]) inkPx.push(y * gw + x);
    if (inkPx.length < Math.max(12, n * 0.0004)) continue; // specks
    // its colour: the pixels that stand out most from the background (the gold of a tag's border, not its dark halo)
    const strong = diff ? inkPx.sort((a, b) => diff[b] - diff[a]).slice(0, Math.max(4, Math.round(inkPx.length * 0.25))) : inkPx;
    const color = `#${[0, 1, 2].map((c) => strong.map((p) => rgb[p * 3 + c]).sort((a, b) => a - b)[strong.length >> 1].toString(16).padStart(2, "0")).join("")}`;
    // a frame: its own outline around a big empty inside
    const inner = largestEmptyIn(mask, gw, box);
    const frame = inner && inner.w >= 6 && inner.h >= 4 && inner.w * inner.h >= box.w * box.h * 0.3 && inner.x > box.x && inner.y > box.y && inner.x + inner.w < box.x + box.w && inner.y + inner.h < box.y + box.h;
    out.push({ box, kind: frame ? "frame" : "element", ...(frame ? { inside: { x: inner.x + 1, y: inner.y + 1, w: inner.w - 2, h: inner.h - 2 } } : {}), color });
  }
  return out.sort((a, b) => a.box.y - b.box.y || a.box.x - b.box.x);
}

/**
 * An element's own colour from the full-size image (the grid blends thin gold lines with the background): the pixels
 * of its box farthest from the box's most common colour, their median.
 */
async function elementColor(file, box) {
  const side = Math.max(box.w, box.h);
  const k = Math.min(1, 480 / side);
  const w = Math.max(2, Math.round(box.w * k));
  const h = Math.max(2, Math.round(box.h * k));
  const px = (await ffmpeg(["-i", file, "-vf", `crop=${box.w}:${box.h}:${box.x}:${box.y},scale=${w}:${h}:flags=neighbor,format=rgb24`, "-frames:v", "1", "-f", "rawvideo", "pipe:1"], { binary: true })).stdout;
  const n = px.length / 3;
  const bg = [0, 1, 2].map((c) => Array.from({ length: n }, (_, i) => px[i * 3 + c]).sort((a, b) => a - b)[n >> 1]);
  const far = Array.from({ length: n }, (_, i) => i).sort((a, b) => dist(px, b, bg) - dist(px, a, bg)).slice(0, Math.max(6, Math.round(n * 0.03)));
  // of those, the more colourful half (a gold border rather than a pale string next to it)
  const sat = (i) => Math.max(px[i * 3], px[i * 3 + 1], px[i * 3 + 2]) - Math.min(px[i * 3], px[i * 3 + 1], px[i * 3 + 2]);
  const vivid = far.sort((a, b) => sat(b) - sat(a)).slice(0, Math.max(3, far.length >> 1));
  return `#${[0, 1, 2].map((c) => vivid.map((i) => px[i * 3 + c]).sort((a, b) => a - b)[vivid.length >> 1].toString(16).padStart(2, "0")).join("")}`;
}
const dist = (px, i, bg) => Math.abs(px[i * 3] - bg[0]) + Math.abs(px[i * 3 + 1] - bg[1]) + Math.abs(px[i * 3 + 2] - bg[2]);

/** Where a box sits on the canvas, in words: "top-left", "bottom-right", "middle" ... */
const whereOf = (b, w, h) => {
  const cx = (b.x + b.w / 2) / w;
  const cy = (b.y + b.h / 2) / h;
  const v = cy < 1 / 3 ? "top" : cy > 2 / 3 ? "bottom" : "middle";
  const hz = cx < 1 / 3 ? "left" : cx > 2 / 3 ? "right" : "center";
  return v === "middle" && hz === "center" ? "middle" : `${v}-${hz}`;
};

/**
 * Analyse a template image file: { width, height, freeArea (template px), centred, coverage, thresholds, elements:
 * [{ n, box, kind, inside?, color, where }] (template px) }. blocked: extra rectangles (template px, e.g. text slots)
 * the free area for the product must avoid.
 */
export async function analyseTemplate(file, { blocked = [] } = {}) {
  const { video } = await probe(file);
  const k = GRID / Math.max(video.width, video.height);
  const gw = Math.max(8, Math.round(video.width * k));
  const gh = Math.max(8, Math.round(video.height * k));
  const grab = (vf) => ffmpeg(["-i", file, "-vf", `${vf},format=rgb24`, "-frames:v", "1", "-f", "rawvideo", "pipe:1"], { binary: true }).then((r) => r.stdout);
  const rgb = await grab(`scale=${gw}:${gh}:flags=area`);
  const blur = await grab(`scale=${gw}:${gh}:flags=area,gblur=sigma=${(GRID / 24).toFixed(1)}`);
  const { mask, diff, thresholds } = elementMask(rgb, blur, gw, gh);
  const sx = video.width / gw;
  const sy = video.height / gh;
  const toPx = (r, inset = 0) => ({ x: Math.round((r.x + inset) * sx), y: Math.round((r.y + inset) * sy), w: Math.round((r.w - 2 * inset) * sx), h: Math.round((r.h - 2 * inset) * sy) });
  const groups = groupElements(mask, rgb, gw, gh, diff);
  const elements = [];
  for (const [i, e] of groups.entries()) {
    const box = toPx(e.box);
    box.w = Math.min(box.w, video.width - box.x);
    box.h = Math.min(box.h, video.height - box.y);
    const color = await elementColor(file, box).catch(() => e.color);
    elements.push({ n: i + 1, box, kind: e.kind, ...(e.inside ? { inside: toPx(e.inside) } : {}), color, where: whereOf(box, video.width, video.height) });
  }
  const coverage = +(mask.reduce((a, v) => a + v, 0) / mask.length).toFixed(3);
  const blockedCells = blocked.map((b) => ({ x: Math.max(0, Math.floor(b.x / sx)), y: Math.max(0, Math.floor(b.y / sy)), x1: Math.min(gw, Math.ceil((b.x + b.w) / sx)), y1: Math.min(gh, Math.ceil((b.y + b.h) / sy)) }));
  for (const b of blockedCells) for (let y = b.y; y < b.y1; y++) for (let x = b.x; x < b.x1; x++) mask[y * gw + x] = 1;
  // the band between the top elements (logo, name) and the bottom row (price tag, text, text slots down there)
  const boxes = [...groups.map((g) => ({ y: g.box.y, y1: g.box.y + g.box.h })), ...blockedCells];
  const top = boxes.filter((b) => (b.y + b.y1) / 2 < gh * 0.4).reduce((a, b) => Math.max(a, b.y1), 0);
  const bottom = boxes.filter((b) => (b.y + b.y1) / 2 > gh * 0.6).reduce((a, b) => Math.min(a, b.y), gh);
  const r = bestRectangle(mask, gw, gh, { band: bottom - top > gh * 0.25 ? { y0: top, y1: bottom } : null });
  // one cell in from each side, so the grid's rounding never reaches an element
  const freeArea = r && r.w > 2 && r.h > 2 ? toPx(r, 1) : null;
  return { width: video.width, height: video.height, freeArea, centred: r?.centred ?? null, coverage, thresholds, elements, grid: { w: gw, h: gh, mask } };
}

/** The free area of a template image file (see analyseTemplate). */
export const findFreeArea = (file) => analyseTemplate(file);
