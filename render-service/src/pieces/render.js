// Drawing the pieces: each one is HTML/CSS/SVG of an exact size, measured with the bundled fonts (fontkit), in the
// shop's brand. drawPiece(layer, brand, ctx) -> { html, w, h, corner? } where html fills a w x h box. A piece never
// positions itself: layout.js does that. Frames and backgrounds cover the whole canvas (page.js).
import { textWidth } from "../edit/text.js";
import { CATALOG, SCALE } from "./catalog.js";
import { fontFile } from "./fonts.js";
import { metalCss, metalSvg, showDigits, showPrice } from "./brand.js";

const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const DIGITS = /[0-9٠-٩۰-۹](?:[0-9٠-٩۰-۹.,٫٬/:\- ]*[0-9٠-٩۰-۹])?/g;
const isolate = (s) => esc(s).replace(DIGITS, (m) => `<bdi dir="ltr">${m}</bdi>`);
const r1 = (v) => Math.round(v * 10) / 10;
/** text width in px with this font */
const tw = (text, family, weight, px) => textWidth(fontFile(family, weight) ?? fontFile("Readex Pro"), text, px);
// metal text: the gradient only paints inside the element's box, so the box reaches past the line (the dots under ي,
// the madda over آ) by padding, and negative margins keep the layout where it was
export const METAL_ROOM = "padding:.2em .06em .34em;margin:-.2em -.06em -.34em";
const metalText = (b, angle = 90) => `background:${metalCss(b, angle)};-webkit-background-clip:text;background-clip:text;color:transparent;${METAL_ROOM};filter:drop-shadow(0 2px 1px rgba(0,0,0,.6))`;
const font = (family, weight, px) => `font-family:'${family}';font-weight:${weight};font-size:${r1(px)}px;line-height:1`;
const navyGrad = (b, id) => `<linearGradient id="${id}" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${b.navyLight}"/><stop offset=".55" stop-color="${b.navy}"/><stop offset="1" stop-color="${b.navyDeep}"/></linearGradient>`;

/** The price as two runs: the number (Latin digits in the Latin font, Arabic-Indic in the Arabic one) and the currency. */
function priceRuns(value, b, px) {
  const { number, currency } = showPrice(value, b);
  const numFamily = /[٠-٩۰-۹]/.test(number) ? b.fonts.arabic : b.fonts.latin;
  const numWeight = numFamily === b.fonts.latin ? b.fonts.latinWeight : b.fonts.arabicWeight;
  const curPx = px * 0.56;
  const gap = px * 0.18;
  const wNum = tw(number, numFamily, numWeight, px);
  const wCur = currency ? tw(currency, b.fonts.arabic, b.fonts.arabicWeight, curPx) : 0;
  const html = `<div dir="rtl" style="display:flex;align-items:baseline;justify-content:center;gap:${r1(gap)}px;white-space:nowrap"><span style="${font(numFamily, numWeight, px)};${metalText(b)}"><bdi dir="ltr">${esc(number)}</bdi></span>${currency ? `<span style="${font(b.fonts.arabic, b.fonts.arabicWeight, curPx)};${metalText(b)}">${esc(currency)}</span>` : ""}</div>`;
  return { html, w: wNum + (currency ? gap + wCur : 0), number, currency };
}

/** a centred text block in a box */
const centred = (inner, x, y, w, h) => `<div style="position:absolute;left:${r1(x)}px;top:${r1(y)}px;width:${r1(w)}px;height:${r1(h)}px;display:flex;flex-direction:column;align-items:center;justify-content:center">${inner}</div>`;

function priceTag(layer, b, ctx) {
  const k = SCALE[layer.size];
  const p = priceRuns(layer.value, b, 56 * k);
  const bh = 118 * k;
  const c = bh * 0.34;
  const rectW = p.w + 2 * 34 * k;
  const bw = rectW + c;
  const str = 78 * k; // the cord, beyond the tag: inside the piece's box, so inside the frame and the canvas
  const top = 26 * k;
  const W = bw + str;
  const H = top + bh + 34 * k;
  const g = ctx.uid("g");
  const n = ctx.uid("n");
  const i = 9 * k;
  const shape = `M${r1(4 * k)},0 H${r1(bw - c)} L${r1(bw)},${r1(c)} V${r1(bh - c)} L${r1(bw - c)},${r1(bh)} H${r1(4 * k)} Q0,${r1(bh)} 0,${r1(bh - 4 * k)} V${r1(4 * k)} Q0,0 ${r1(4 * k)},0 Z`;
  const inset = `M${r1(i)},${r1(i)} H${r1(bw - c - i * 0.42)} L${r1(bw - i)},${r1(c + i * 0.42)} V${r1(bh - c - i * 0.42)} L${r1(bw - c - i * 0.42)},${r1(bh - i)} H${r1(i)} Z`;
  const hx = bw - c * 0.62;
  const hy = top + bh / 2;
  const strand = (d) =>
    `<path d="${d}" fill="none" stroke="#2e2210" stroke-opacity=".7" stroke-width="${r1(5.4 * k)}" stroke-linecap="round"/>` +
    `<path d="${d}" fill="none" stroke="url(#${g})" stroke-width="${r1(4.2 * k)}" stroke-linecap="round"/>` +
    `<path d="${d}" fill="none" stroke="#fff4cf" stroke-opacity=".55" stroke-width="${r1(1.4 * k)}" stroke-dasharray="${r1(3.2 * k)} ${r1(3.6 * k)}" stroke-linecap="round"/>` +
    `<path d="${d}" fill="none" stroke="#3d2c0e" stroke-opacity=".45" stroke-width="${r1(1.2 * k)}" stroke-dasharray="${r1(3.2 * k)} ${r1(3.6 * k)}" stroke-dashoffset="${r1(3.4 * k)}" stroke-linecap="round"/>`;
  const strings = [
    `M${r1(hx)},${r1(hy)} C${r1(hx + 34 * k)},${r1(hy - 6 * k)} ${r1(hx + 58 * k)},${r1(hy - 22 * k)} ${r1(W - 3 * k)},${r1(hy - top + 6 * k)}`,
    `M${r1(hx)},${r1(hy)} C${r1(hx + 36 * k)},${r1(hy + 6 * k)} ${r1(hx + 62 * k)},${r1(hy + 18 * k)} ${r1(W - 10 * k)},${r1(hy + bh / 2 + 22 * k)}`,
    `M${r1(hx - 3 * k)},${r1(hy - 9 * k)} C${r1(hx + 13 * k)},${r1(hy - 15 * k)} ${r1(hx + 18 * k)},${r1(hy + 7 * k)} ${r1(hx + 3 * k)},${r1(hy + 10 * k)}`,
  ];
  const mirror = ctx.side === "left";
  const svg = `<svg width="${r1(W)}" height="${r1(H)}" viewBox="0 0 ${r1(W)} ${r1(H)}" style="position:absolute;left:0;top:0;overflow:visible${mirror ? ";transform:scaleX(-1)" : ""}"><defs>${metalSvg(b, g)}${navyGrad(b, n)}</defs><g transform="translate(0,${r1(top)})"><path d="${shape}" fill="url(#${n})" stroke="#04070d" stroke-opacity=".7" stroke-width="${r1(1.5 * k)}"/><path d="${inset}" fill="none" stroke="url(#${g})" stroke-width="${r1(2.2 * k)}"/><circle cx="${r1(hx)}" cy="${r1(bh / 2)}" r="${r1(8 * k)}" fill="#070b14" stroke="url(#${g})" stroke-width="${r1(2.6 * k)}"/></g>${strings.map(strand).join("")}</svg>`;
  const textX = mirror ? W - rectW : 0;
  return { html: `<div style="position:absolute;inset:0;filter:drop-shadow(0 ${r1(10 * k)}px ${r1(12 * k)}px rgba(0,0,0,.5))">${svg}</div>${centred(p.html, textX, top, rectW, bh)}`, w: W, h: H };
}

function pricePlaque(layer, b, ctx) {
  const k = SCALE[layer.size];
  const p = priceRuns(layer.value, b, 54 * k);
  const h = 116 * k;
  const w = p.w + 2 * 46 * k;
  const g = ctx.uid("g");
  const n = ctx.uid("n");
  const i = 9 * k;
  const dot = (x, y) => `<rect x="${r1(x - 3.5 * k)}" y="${r1(y - 3.5 * k)}" width="${r1(7 * k)}" height="${r1(7 * k)}" transform="rotate(45 ${r1(x)} ${r1(y)})" fill="url(#${g})"/>`;
  const svg = `<svg width="${r1(w)}" height="${r1(h)}" style="position:absolute;left:0;top:0"><defs>${metalSvg(b, g)}${navyGrad(b, n)}</defs><rect x="0" y="0" width="${r1(w)}" height="${r1(h)}" rx="${r1(3 * k)}" fill="url(#${n})" stroke="#04070d" stroke-opacity=".7" stroke-width="${r1(1.5 * k)}"/><rect x="${r1(i)}" y="${r1(i)}" width="${r1(w - 2 * i)}" height="${r1(h - 2 * i)}" fill="none" stroke="url(#${g})" stroke-width="${r1(2 * k)}"/>${[dot(i, i), dot(w - i, i), dot(i, h - i), dot(w - i, h - i)].join("")}</svg>`;
  return { html: `<div style="position:absolute;inset:0;filter:drop-shadow(0 ${r1(10 * k)}px ${r1(12 * k)}px rgba(0,0,0,.5))">${svg}</div>${centred(p.html, 0, 0, w, h)}`, w, h };
}

function priceSeal(layer, b, ctx) {
  const k = SCALE[layer.size];
  const { number, currency } = showPrice(layer.value, b);
  const numFamily = /[٠-٩۰-۹]/.test(number) ? b.fonts.arabic : b.fonts.latin;
  const numWeight = numFamily === b.fonts.latin ? b.fonts.latinWeight : b.fonts.arabicWeight;
  let px = 50 * k;
  const d = Math.max(196 * k, tw(number, numFamily, numWeight, px) + 76 * k);
  const g = ctx.uid("g");
  const n = ctx.uid("n");
  const rad = `<radialGradient id="${n}" cx=".4" cy=".35" r=".75"><stop offset="0" stop-color="${b.navyLight}"/><stop offset=".6" stop-color="${b.navy}"/><stop offset="1" stop-color="${b.navyDeep}"/></radialGradient>`;
  const svg = `<svg width="${r1(d)}" height="${r1(d)}" style="position:absolute;left:0;top:0"><defs>${metalSvg(b, g)}${rad}</defs><circle cx="${r1(d / 2)}" cy="${r1(d / 2)}" r="${r1(d / 2 - 4 * k)}" fill="url(#${n})" stroke="url(#${g})" stroke-width="${r1(6 * k)}"/><circle cx="${r1(d / 2)}" cy="${r1(d / 2)}" r="${r1(d / 2 - 16 * k)}" fill="none" stroke="url(#${g})" stroke-width="${r1(1.5 * k)}"/></svg>`;
  const inner = `<span style="${font(numFamily, numWeight, px)};${metalText(b)}"><bdi dir="ltr">${esc(number)}</bdi></span>${currency ? `<span style="margin-top:${r1(8 * k)}px;${font(b.fonts.arabic, b.fonts.arabicWeight, 26 * k)};${metalText(b)}">${esc(currency)}</span>` : ""}`;
  return { html: `<div style="position:absolute;inset:0;filter:drop-shadow(0 ${r1(10 * k)}px ${r1(12 * k)}px rgba(0,0,0,.5))">${svg}</div>${centred(inner, 0, 0, d, d)}`, w: d, h: d };
}

function sizeBox(layer, b, ctx) {
  const k = SCALE[layer.size];
  const lpx = 25 * k;
  const vpx = 42 * k;
  const wl = tw(layer.label, b.fonts.body, 500, lpx);
  const shown = showDigits(layer.value, b);
  const wv = tw(shown, b.fonts.arabic, b.fonts.arabicWeight, vpx);
  const w = Math.max(wl, wv) + 2 * 42 * k;
  const h = 138 * k;
  const g = ctx.uid("g");
  const n = ctx.uid("n");
  const i = 9 * k;
  const svg = `<svg width="${r1(w)}" height="${r1(h)}" style="position:absolute;left:0;top:0"><defs>${metalSvg(b, g)}${navyGrad(b, n)}</defs><rect x="0" y="0" width="${r1(w)}" height="${r1(h)}" rx="${r1(3 * k)}" fill="url(#${n})" stroke="#04070d" stroke-opacity=".7" stroke-width="${r1(1.5 * k)}"/><rect x="${r1(i)}" y="${r1(i)}" width="${r1(w - 2 * i)}" height="${r1(h - 2 * i)}" fill="none" stroke="url(#${g})" stroke-width="${r1(1.6 * k)}"/><line x1="${r1(w * 0.32)}" y1="${r1(h * 0.47)}" x2="${r1(w * 0.68)}" y2="${r1(h * 0.47)}" stroke="url(#${g})" stroke-width="${r1(1.2 * k)}"/></svg>`;
  const label = `<div dir="rtl" style="position:absolute;left:0;top:${r1(h * 0.13)}px;width:${r1(w)}px;height:${r1(h * 0.3)}px;display:flex;align-items:center;justify-content:center;${font(b.fonts.body, 500, lpx)};color:${b.cream};opacity:.9">${esc(layer.label)}</div>`;
  const value = `<div dir="rtl" style="position:absolute;left:0;top:${r1(h * 0.5)}px;width:${r1(w)}px;height:${r1(h * 0.38)}px;display:flex;align-items:center;justify-content:center;white-space:nowrap"><span style="${font(b.fonts.arabic, b.fonts.arabicWeight, vpx)};${metalText(b)}">${isolate(shown)}</span></div>`;
  return { html: `<div style="position:absolute;inset:0;filter:drop-shadow(0 ${r1(10 * k)}px ${r1(12 * k)}px rgba(0,0,0,.5))">${svg}</div>${label}${value}`, w, h };
}

const badgeText = (layer, b) => (layer.piece === "badge.discount" ? `خصم ${showDigits(layer.value, b)}٪` : layer.piece === "badge.custom" ? showDigits(layer.text, b) : CATALOG[layer.piece].text);

function badge(layer, b, ctx) {
  const k = SCALE[layer.size];
  const text = badgeText(layer, b);
  const px = 32 * k;
  const w0 = tw(text, b.fonts.arabic, b.fonts.arabicWeight, px);
  if (layer.style === "ribbon") {
    // a sash across the corner: the box is the corner square it covers
    const S = Math.max(232 * k, (w0 + 120 * k) / Math.SQRT2 + 40 * k);
    const band = 62 * k;
    const len = S * 2;
    const right = ctx.side === "right";
    const cx = right ? S - (S * 0.42) : S * 0.42;
    const cy = S * 0.42;
    const rot = right ? 45 : -45;
    return {
      html: `<div style="position:absolute;inset:0;overflow:hidden"><div dir="rtl" style="position:absolute;left:${r1(cx - len / 2)}px;top:${r1(cy - band / 2)}px;width:${r1(len)}px;height:${r1(band)}px;transform:rotate(${rot}deg);background:${metalCss(b, 90)};box-shadow:0 ${r1(6 * k)}px ${r1(14 * k)}px rgba(0,0,0,.5),inset 0 ${r1(1.5 * k)}px 0 rgba(255,255,255,.35);display:flex;align-items:center;justify-content:center;white-space:nowrap"><span style="${font(b.fonts.arabic, b.fonts.arabicWeight, px)};color:${b.navyDeep}">${isolate(text)}</span></div></div>`,
      w: S,
      h: S,
      corner: true,
    };
  }
  const h = 66 * k;
  const w = w0 + 2 * 34 * k;
  const gold = layer.style !== "navy";
  const plate = gold
    ? `background:${metalCss(b, 110)};box-shadow:0 ${r1(8 * k)}px ${r1(14 * k)}px rgba(0,0,0,.45),inset 0 ${r1(1.5 * k)}px 0 rgba(255,255,255,.4)`
    : `background:linear-gradient(${b.navy},${b.navyDeep}) padding-box,${metalCss(b, 110)} border-box;border:${r1(2.2 * k)}px solid transparent;box-shadow:0 ${r1(8 * k)}px ${r1(14 * k)}px rgba(0,0,0,.45)`;
  const label = gold ? `color:${b.navyDeep}` : metalText(b);
  return { html: `<div dir="rtl" style="position:absolute;inset:0;border-radius:${r1(h / 2)}px;${plate};display:flex;align-items:center;justify-content:center;white-space:nowrap"><span style="${font(b.fonts.arabic, b.fonts.arabicWeight, px)};${label}">${isolate(text)}</span></div>`, w, h };
}

function logo(layer, b, ctx) {
  const k = SCALE[layer.size];
  if (!ctx.logo) throw new Error("the shop has no logo");
  const ar = ctx.logo.w / ctx.logo.h;
  if (layer.style === "disc") {
    const d = 238 * k;
    const g = ctx.uid("g");
    const n = ctx.uid("n");
    const inner = d * 0.7;
    const lw = ar >= 1 ? inner : inner * ar;
    const lh = ar >= 1 ? inner / ar : inner;
    const rad = `<radialGradient id="${n}" cx=".4" cy=".35" r=".75"><stop offset="0" stop-color="${b.navyLight}"/><stop offset=".6" stop-color="${b.navy}"/><stop offset="1" stop-color="${b.navyDeep}"/></radialGradient>`;
    return {
      html: `<svg width="${r1(d)}" height="${r1(d)}" style="position:absolute;left:0;top:0;filter:drop-shadow(0 ${r1(8 * k)}px ${r1(12 * k)}px rgba(0,0,0,.5))"><defs>${metalSvg(b, g)}${rad}</defs><circle cx="${r1(d / 2)}" cy="${r1(d / 2)}" r="${r1(d / 2 - 3 * k)}" fill="url(#${n})" stroke="url(#${g})" stroke-width="${r1(3 * k)}"/></svg><img src="logo.png" style="position:absolute;left:${r1((d - lw) / 2)}px;top:${r1((d - lh) / 2)}px;width:${r1(lw)}px;height:${r1(lh)}px">`,
      w: d,
      h: d,
    };
  }
  const h = 196 * k;
  const w = h * ar;
  return { html: `<img src="logo.png" style="position:absolute;left:0;top:0;width:${r1(w)}px;height:${r1(h)}px;filter:drop-shadow(0 ${r1(4 * k)}px ${r1(6 * k)}px rgba(0,0,0,.45))">`, w, h };
}

const DRAW = { "price.tag": priceTag, "price.plaque": pricePlaque, "price.seal": priceSeal, "size.box": sizeBox, logo };

/** One piece layer -> { html, w, h, corner? }. ctx: { uid(prefix), side: left | right | center, logo: {w, h} }. */
export function drawPiece(layer, b, ctx) {
  const kind = CATALOG[layer.piece]?.kind;
  const fn = DRAW[layer.piece] ?? (kind === "badge" ? badge : null);
  if (!fn) throw new Error(`no drawing for ${layer.piece}`);
  const out = fn(layer, b, ctx);
  return { ...out, w: Math.ceil(out.w), h: Math.ceil(out.h) };
}
