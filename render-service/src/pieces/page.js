// One post as a page, built by code from its layers: the background, the frame, the product (its cut-out with a soft
// shadow) and the pieces where layout.js put them. Returns the HTML plus the assets and fonts renderDesign needs.
import path from "node:path";
import { ROOT } from "../config.js";
import { metalSvg } from "./brand.js";
import { fontFaces } from "./fonts.js";

export const ASSET_DIR = path.join(ROOT, "templates", "pieces-v1", "assets");
const r1 = (v) => Math.round(v * 10) / 10;

/** The full-canvas background of a code background id; spot: where the product's light falls (bg.navy-spot). */
function background(id, b, canvas, spot) {
  const tex = `<div style="position:absolute;inset:0;background:url(a-linen.jpg) center/cover;mix-blend-mode:overlay;opacity:.3"></div>`;
  const vignette = `<div style="position:absolute;inset:0;background:radial-gradient(ellipse 85% 78% at 50% 48%,transparent 52%,rgba(0,0,0,.5) 100%)"></div>`;
  const lit = (base, light, deep) => `<div style="position:absolute;inset:0;background:radial-gradient(ellipse 72% 52% at 74% 30%,${light} 0%,transparent 72%),radial-gradient(ellipse 120% 100% at 50% 45%,${base} 0%,${base} 42%,${deep} 100%)"></div>`;
  if (id === "bg.navy") return lit(b.navy, b.navyLight, b.navyDeep) + tex + vignette;
  if (id === "bg.charcoal") return lit(b.charcoal, b.charcoalLight, b.charcoalDeep) + tex + vignette;
  if (id === "bg.navy-spot") {
    const cx = spot ? ((spot.x + spot.w / 2) / canvas.w) * 100 : 50;
    const cy = spot ? ((spot.y + spot.h / 2) / canvas.h) * 100 : 50;
    return `<div style="position:absolute;inset:0;background:radial-gradient(ellipse 46% 36% at ${r1(cx)}% ${r1(cy)}%,${b.navyLight} 0%,transparent 75%),radial-gradient(ellipse 120% 100% at 50% 45%,${b.navy} 0%,${b.navyDeep} 100%)"></div>${tex}${vignette}`;
  }
  if (id === "bg.charcoal-gold") {
    const { w, h } = canvas;
    const lines = `<svg width="${w}" height="${h}" style="position:absolute;left:0;top:0;opacity:.6"><defs>${metalSvg(b, "bgmetal")}</defs><circle cx="${w + 40}" cy="-40" r="${r1(w * 0.36)}" fill="none" stroke="url(#bgmetal)" stroke-width="1.4"/><circle cx="${w + 40}" cy="-40" r="${r1(w * 0.36 + 16)}" fill="none" stroke="url(#bgmetal)" stroke-width=".8"/><line x1="-20" y1="${r1(h * 0.78)}" x2="${r1(w * 0.3)}" y2="${h + 20}" stroke="url(#bgmetal)" stroke-width="1.4"/><line x1="-20" y1="${r1(h * 0.82)}" x2="${r1(w * 0.26)}" y2="${h + 20}" stroke="url(#bgmetal)" stroke-width=".8"/></svg>`;
    return lit(b.charcoal, b.charcoalLight, b.charcoalDeep) + tex + lines + vignette;
  }
  throw new Error(`no background ${id}`);
}

/**
 * pieces: their rectangles. frame.corners draws its brackets in diagonal pairs (top-left with bottom-right, top-right
 * with bottom-left), never one alone: a pair any piece touches is left out whole (Hassan, 2026-10-24).
 */
export function frameSvg(id, b, canvas, pieces = []) {
  const { w, h } = canvas;
  const g = "framemetal";
  const defs = `<defs>${metalSvg(b, g)}</defs>`;
  let body;
  if (id === "frame.thin") body = `<rect x="30" y="30" width="${w - 60}" height="${h - 60}" fill="none" stroke="url(#${g})" stroke-width="2.2"/>`;
  else if (id === "frame.double") body = `<rect x="24" y="24" width="${w - 48}" height="${h - 48}" fill="none" stroke="url(#${g})" stroke-width="2.2"/><rect x="36" y="36" width="${w - 72}" height="${h - 72}" fill="none" stroke="url(#${g})" stroke-width="1"/>`;
  else if (id === "frame.corners") {
    const L = 120;
    const i = 30;
    const corner = (x, y, sx, sy) => `<path d="M${x + sx * L},${y} H${x} V${y + sy * L}" fill="none" stroke="url(#${g})" stroke-width="3"/><rect x="${x + sx * 14 - 5}" y="${y + sy * 14 - 5}" width="10" height="10" transform="rotate(45 ${x + sx * 14} ${y + sy * 14})" fill="url(#${g})"/>`;
    const bracket = (x, y, sx, sy) => ({ x: Math.min(x, x + sx * L) - 4, y: Math.min(y, y + sy * L) - 4, w: L + 8, h: L + 8 });
    const touches = (a, r) => a.x < r.x + r.w && r.x < a.x + a.w && a.y < r.y + r.h && r.y < a.y + a.h;
    const pairs = [
      [[i, i, 1, 1], [w - i, h - i, -1, -1]],
      [[w - i, i, -1, 1], [i, h - i, 1, -1]],
    ];
    body = pairs
      .filter((pair) => !pair.some((c) => pieces.some((r) => touches(bracket(...c), r))))
      .flat()
      .map((c) => corner(...c))
      .join("");
  } else throw new Error(`no frame ${id}`);
  return `<svg width="${w}" height="${h}" style="position:absolute;left:0;top:0;filter:drop-shadow(0 1px 1px rgba(0,0,0,.5))">${defs}${body}</svg>`;
}

/**
 * The page of a post. post: { canvas: {w, h}, background (a code background id), backgroundFile? (an uploaded
 * background instead), frame?, product?: {box, file}, pieces: [{layer, drawn, rect}] } (drawn: from drawPiece).
 */
export function postPage(post, b) {
  const { canvas } = post;
  const assets = { "a-linen.jpg": path.join(ASSET_DIR, "linen.jpg") };
  let html = "";
  if (post.backgroundFile) {
    assets["a-bg.jpg"] = post.backgroundFile;
    html += `<img src="a-bg.jpg" style="position:absolute;left:0;top:0;width:${canvas.w}px;height:${canvas.h}px;object-fit:cover">`;
  } else html += background(post.background, b, canvas, post.product?.box);
  if (post.frame) html += frameSvg(post.frame, b, canvas, post.pieces.map((p) => p.rect));
  if (post.product) {
    const p = post.product.box;
    // a soft contact shadow under the product, then the cut-out with its own drop shadow
    html += `<div style="position:absolute;left:${r1(p.x + p.w * 0.14)}px;top:${r1(p.y + p.h - p.h * 0.035)}px;width:${r1(p.w * 0.72)}px;height:${r1(Math.max(18, p.h * 0.06))}px;border-radius:50%;background:radial-gradient(closest-side,rgba(0,0,0,.55),rgba(0,0,0,0));filter:blur(6px)"></div>`;
    html += `<img src="cutout-1.png" style="position:absolute;left:${p.x}px;top:${p.y}px;width:${p.w}px;height:${p.h}px;object-fit:contain;filter:drop-shadow(0 18px 22px rgba(0,0,0,.45))">`;
  }
  for (const { drawn, rect } of post.pieces) html += `<div style="position:absolute;left:${rect.x}px;top:${rect.y}px;width:${drawn.w}px;height:${drawn.h}px">${drawn.html}</div>`;
  const families = [b.fonts.arabic, b.fonts.latin, b.fonts.body];
  return {
    html: `<html dir="rtl" lang="ar"><head><style>body{position:relative;background:${b.navyDeep}}</style></head><body>${html}</body></html>`,
    assets,
    fonts: fontFaces(families),
  };
}
