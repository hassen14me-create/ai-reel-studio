// Placement, all by code: the pieces in their named spots (stacked when two share one), then the product as big as fits
// without touching any piece. The product is tested by its real shape (a grid of its cut-out's opaque cells), not its
// bounding box, so a badge may sit in the empty corner next to a sleeve. When space runs out the pieces shrink one size
// step at a time, lowest priority first (badge, size, logo, price; a price never below m); if even that fails, an
// Arabic line says which piece can't go where and suggests a spot where it fits. The product sits in the free band
// between the top and bottom pieces and is never cropped: the whole cut-out stays inside the content box on width and
// height, in every size including stories (Hassan, 2026-10-26); the first layout keeps room for each piece to grow one
// size, so later edits rarely have to touch the product. Canvas pixels.
import { UserError } from "../template.js";
import { CATALOG, SPOTS, priorityOf, sizesOf } from "./catalog.js";

export const MARGIN = 48; // from the canvas edges
export const GAP = 24; // between the product and any piece, and between pieces
const STACK = 18; // between two pieces stacked in one spot
export const MIN_PRODUCT = 0.55; // the product keeps at least this share of the largest box it could have
// room to grow costs the product at most this much of its size, else less room is kept (price only, then none)
const ROOM_COST = 0.88;
export const FRAME_INSET = { "frame.thin": 30, "frame.double": 24, "frame.corners": 30 };
export const SPOT_AR = {
  "top-right": "فوك يمين",
  "top-left": "فوك يسار",
  "top-center": "فوك بالنص",
  "middle-right": "بالنص يمين",
  "middle-left": "بالنص يسار",
  "bottom-right": "جوه يمين",
  "bottom-left": "جوه يسار",
  "bottom-center": "جوه بالنص",
};

export const sideOf = (spot) => (spot.endsWith("right") ? "right" : spot.endsWith("left") ? "left" : "center");
const rowOf = (spot) => spot.split("-")[0];
export const overlaps = (a, b, gap = 0) => a.x < b.x + b.w + gap && b.x < a.x + a.w + gap && a.y < b.y + b.h + gap && b.y < a.y + a.h + gap;
const round = (r) => ({ x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.w), h: Math.round(r.h) });

/** The area pieces and the product live in: the canvas minus the margin (more inside a frame). */
export function contentBox(canvas, frame) {
  const m = frame ? Math.max(MARGIN, FRAME_INSET[frame] + 34) : MARGIN;
  return { x: m, y: m, w: canvas.w - 2 * m, h: canvas.h - 2 * m };
}

/** The cut-out's shape as a grid: { cols, rows, cells (1 = opaque), aspect (w / h) }. */
export function maskFromAlpha(rgba, w, h, cols = 64) {
  const rows = Math.max(8, Math.min(160, Math.round((cols * h) / w)));
  const cells = new Uint8Array(cols * rows);
  for (let y = 0; y < h; y++) {
    const cy = Math.min(rows - 1, Math.floor((y * rows) / h));
    for (let x = 0; x < w; x++) if (rgba[(y * w + x) * 4 + 3] > 60) cells[cy * cols + Math.min(cols - 1, Math.floor((x * cols) / w))] = 1;
  }
  return { cols, rows, cells, aspect: w / h };
}

/** Does the product (its mask drawn in box) touch any of these rectangles (with a gap)? */
export function productTouches(box, mask, rects, gap = GAP) {
  const cw = box.w / mask.cols;
  const ch = box.h / mask.rows;
  for (const r of rects) {
    if (!overlaps(box, r, gap)) continue;
    const c0 = Math.max(0, Math.floor((r.x - gap - box.x) / cw));
    const c1 = Math.min(mask.cols - 1, Math.floor((r.x + r.w + gap - box.x) / cw));
    const r0 = Math.max(0, Math.floor((r.y - gap - box.y) / ch));
    const r1 = Math.min(mask.rows - 1, Math.floor((r.y + r.h + gap - box.y) / ch));
    for (let y = r0; y <= r1; y++) for (let x = c0; x <= c1; x++) if (mask.cells[y * mask.cols + x]) return true;
  }
  return false;
}

/** Each piece's rectangle from its spot; pieces in one spot stack (top spots downwards, bottom ones upwards). */
export function placePieces(drawn, C, canvas) {
  const rects = {};
  const bySpot = new Map();
  for (const d of drawn) bySpot.set(d.layer.spot, [...(bySpot.get(d.layer.spot) ?? []), d]);
  for (const [spot, list] of bySpot) {
    const side = sideOf(spot);
    const row = rowOf(spot);
    const stacked = list.filter((d) => !d.corner);
    for (const d of list.filter((x) => x.corner)) rects[d.layer.id] = { x: side === "right" ? canvas.w - d.w : 0, y: 0, w: d.w, h: d.h };
    const total = stacked.reduce((s, d) => s + d.h, 0) + STACK * Math.max(0, stacked.length - 1);
    let y = row === "top" ? C.y : row === "bottom" ? C.y + C.h - total : C.y + (C.h - total) / 2;
    for (const d of stacked) {
      const x = side === "right" ? C.x + C.w - d.w : side === "left" ? C.x : C.x + (C.w - d.w) / 2;
      rects[d.layer.id] = round({ x, y, w: d.w, h: d.h });
      y += d.h + STACK;
    }
  }
  return rects;
}

/**
 * The largest box of the product's shape in C that touches no rectangle: scale 1 (the whole cut-out as big as C allows
 * on width and height) down to MIN_PRODUCT, near the centre. The box is always inside C: the product is never cropped.
 */
export function fitProduct(C, mask, rects, { minScale = MIN_PRODUCT, band = null } = {}) {
  const ar = mask.aspect;
  const full = ar >= C.w / C.h ? { w: C.w, h: C.w / ar } : { w: C.h * ar, h: C.h };
  // centred in the free band between the pieces along the top and those along the bottom (no big gap under a logo)
  const cy = band ? band.y + band.h / 2 : C.y + C.h / 2;
  const cx = C.x + C.w / 2;
  const dys = [0, -0.04, 0.04, -0.08, 0.08, -0.12, 0.12, -0.16, 0.16];
  const dxs = [0, -0.05, 0.05, -0.1, 0.1];
  const inside = (box) => box.x >= C.x && box.x + box.w <= C.x + C.w && box.y >= C.y && box.y + box.h <= C.y + C.h;
  for (let s = 1; s >= minScale - 1e-9; s -= 0.025) {
    const w = full.w * s;
    const h = full.h * s;
    for (const dy of dys) {
      for (const dx of dxs) {
        // whole pixels before the test: the box returned is exactly the box tested (edits test it again, locked)
        const box = round({ x: cx - w / 2 + dx * C.w, y: Math.min(Math.max(cy - h / 2, C.y), C.y + C.h - h) + dy * C.h, w, h });
        if (!inside(box)) continue;
        if (!productTouches(box, mask, rects)) return { box, scale: +s.toFixed(3) };
      }
    }
  }
  return null;
}

/** The free band between the pieces along the top and those along the bottom (or null when there are none). */
function freeBand(C, layers, rects) {
  const tops = layers.filter((l) => l.spot.startsWith("top")).map((l) => rects[l.id].y + rects[l.id].h);
  const bottoms = layers.filter((l) => l.spot.startsWith("bottom")).map((l) => rects[l.id].y);
  if (!tops.length && !bottoms.length) return null;
  const y0 = tops.length ? Math.max(...tops) + GAP : C.y;
  const y1 = bottoms.length ? Math.min(...bottoms) - GAP : C.y + C.h;
  return y1 - y0 > C.h * 0.4 ? { y: y0, h: y1 - y0 } : null;
}

// one size step down, never below the piece's smallest (a price stays at m or more)
const smaller = (l) => {
  const sizes = sizesOf(l.piece);
  return sizes[Math.max(0, sizes.indexOf(l.size) - 1)];
};
/** the layer one size step bigger (as it is at xl) */
const larger = (l) => {
  const sizes = sizesOf(l.piece);
  return { ...l, size: sizes[Math.min(sizes.length - 1, sizes.indexOf(l.size) + 1)] };
};
const pieceAr = (l) => CATALOG[l.piece]?.ar ?? l.piece;

/**
 * Lay out a post. layers: the piece layers ({id, piece, spot, size, ...}); draw(layer) -> {w, h, corner?}.
 * mask: the product's shape; obstacles: rectangles nothing may cover (e.g. a logo printed on an uploaded background).
 * locked: the product box when only pieces change (edits). Returns { product, placed: {id: rect}, sizes: {id: size},
 * shrunk: [{id, from, to}] } or throws a UserError with an Arabic line (ar).
 */
export function layout({ canvas, frame = null, layers, draw, mask, obstacles = [], locked = null }) {
  const C = contentBox(canvas, frame);
  const cur = layers.map((l) => ({ ...l }));
  const shrunk = [];
  const shrink = (l) => {
    const to = smaller(l);
    if (to === l.size) return false;
    shrunk.push({ id: l.id, from: l.size, to });
    l.size = to;
    return true;
  };
  for (let round_ = 0; round_ < 40; round_++) {
    const drawn = cur.map((l) => ({ layer: l, ...draw(l) }));
    const rects = placePieces(drawn, C, canvas);
    // pieces never overlap each other (two spots on one row can collide when a piece is wide)
    let clash = null;
    for (let i = 0; i < drawn.length && !clash; i++) for (let j = i + 1; j < drawn.length && !clash; j++) if (overlaps(rects[drawn[i].layer.id], rects[drawn[j].layer.id], GAP / 2)) clash = [drawn[i].layer, drawn[j].layer];
    if (clash) {
      const [a, b] = clash.sort((x, y) => priorityOf(y.piece) - priorityOf(x.piece));
      if (shrink(a) || shrink(b)) continue;
      throw new UserError(`${a.piece} and ${b.piece} overlap even at the smallest size`, { ar: `⚠️ ${pieceAr(a)} و${pieceAr(b)} ما يكفون بنفس المكان. حط واحد منهم بمكان ثاني.` });
    }
    // a piece never covers what is printed on an uploaded background (a logo, a tag), whether the post is new or edited
    const onPrint = cur.find((l) => obstacles.some((o) => overlaps(o, rects[l.id], GAP / 2)));
    if (onPrint) {
      if (shrink(onPrint)) continue;
      throw refusal(onPrint, cur, draw, C, canvas, mask, locked, obstacles, "print");
    }
    const blocked = [...Object.values(rects), ...obstacles];
    if (locked) {
      // the kept product may not sit on the print of a new background: that edit would have to move it
      if (productTouches(locked, mask, obstacles)) throw new UserError("the product sits on what is printed on this background", { ar: "⚠️ هذي الخلفية بيها شي مرسوم ورا المنتج. سوي بوست جديد عليها." });
      const hit = cur.find((l) => productTouches(locked, mask, [rects[l.id]]));
      if (!hit) return { product: locked, placed: rects, sizes: Object.fromEntries(cur.map((l) => [l.id, l.size])), shrunk };
      if (shrink(hit)) continue;
      throw refusal(hit, cur, draw, C, canvas, mask, locked, obstacles);
    }
    const fit = fitProduct(C, mask, blocked, { band: freeBand(C, cur, rects) });
    if (fit) {
      const sizes = Object.fromEntries(cur.map((l) => [l.id, l.size]));
      // room to grow (Hassan, 2026-10-24): fit the product as if the pieces were one size bigger, so «كبر السعر» usually
      // works later without moving it; all pieces if that costs the product little, else only the price, else none
      for (const [room, grows] of [["all", () => true], ["price", (l) => CATALOG[l.piece].kind === "price"]]) {
        const bigger = cur.map((l) => (grows(l) ? larger(l) : l));
        if (bigger.every((l, i) => l.size === cur[i].size)) continue;
        const roomy = placePieces(bigger.map((l) => ({ layer: l, ...draw(l) })), C, canvas);
        const f = fitProduct(C, mask, [...Object.values(roomy), ...obstacles], { band: freeBand(C, bigger, roomy) });
        if (f && f.scale >= fit.scale * ROOM_COST) return { product: f.box, scale: f.scale, placed: rects, sizes, shrunk, room };
      }
      return { product: fit.box, scale: fit.scale, placed: rects, sizes, shrunk, room: "none" };
    }
    // shrink a piece that sits where the product wants to be, lowest priority first
    const full = fitProduct(C, mask, [], { minScale: 1 }).box;
    const inWay = cur.filter((l) => overlaps(rects[l.id], full, GAP)).sort((x, y) => priorityOf(y.piece) - priorityOf(x.piece));
    if (inWay.some((l) => shrink(l))) continue;
    const worst = inWay[0] ?? cur[0];
    throw refusal(worst, cur, draw, C, canvas, mask, null, obstacles);
  }
  throw new UserError("layout did not settle", { ar: "⚠️ ما كدرت أرتب القطع، قلل منها." });
}

/** The Arabic refusal for a piece that can't go in its spot, with a spot where it would fit (if any). */
function refusal(layer, all, draw, C, canvas, mask, locked, obstacles, covers = "product") {
  const others = all.filter((l) => l !== layer);
  // nearest first: the same side (top or bottom of it), then the same row, then the rest
  const near = (s) => (sideOf(s) === sideOf(layer.spot) ? 0 : rowOf(s) === rowOf(layer.spot) ? 1 : 2) + (rowOf(s) === "bottom" ? 0 : 0.5);
  const order = SPOTS.filter((s) => s !== layer.spot && (CATALOG[layer.piece].spots ?? SPOTS).includes(s)).sort((a, b) => near(a) - near(b));
  const free = order.find((s) => {
    const trial = [...others, { ...layer, spot: s, size: sizesOf(layer.piece)[0] }];
    const rects = placePieces(trial.map((l) => ({ layer: l, ...draw(l) })), C, canvas);
    const r = rects[layer.id];
    if (others.some((o) => overlaps(rects[o.id], r, GAP / 2)) || obstacles.some((o) => overlaps(o, r, GAP / 2))) return false;
    if (locked) return !productTouches(locked, mask, [r]);
    return Boolean(fitProduct(C, mask, [...Object.values(rects), ...obstacles]));
  });
  const what = covers === "print" ? { en: "what is printed on the background", ar: "شي مرسوم بالخلفية" } : { en: "the product", ar: "المنتج" };
  return new UserError(`${layer.piece} at ${layer.spot} covers ${what.en} even at the smallest size${free ? `; ${free} works` : ""}`, {
    ar: `⚠️ ${pieceAr(layer)} ب«${SPOT_AR[layer.spot]}» يغطي ${what.ar} حتى بأصغر حجم.${free ? ` يصير أحطه ب«${SPOT_AR[free]}».` : ""}`,
  });
}
