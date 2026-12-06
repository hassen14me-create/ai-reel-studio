// On-screen text for the editor: font measurement, fit-to-width and the Reels/TikTok safe zone.
// Every text box is computed here, and checkSafeZone() refuses a layout that leaves the safe box.
import { createRequire } from "node:module";
import path from "node:path";
import { UserError } from "../template.js";

const require = createRequire(import.meta.url);
let fontkit = null;
try {
  fontkit = require("fontkit");
} catch {
  /* falls back to a character-count estimate */
}

// 1080x1920: Reels/TikTok cover the top ~14 %, the bottom ~35 % and ~6 % on each side with their UI.
export const SAFE = { x0: 65, x1: 1015, y0: 270, y1: 1250 };
const SAFE_W = SAFE.x1 - SAFE.x0;

// Word hits and offer cards share one band in the lower middle of the safe zone; the end card sits higher.
export const LAYOUT = {
  band: { top: 920, height: 300 },
  word: { font: "assets/fonts/Amiri-Bold.ttf", size: 150, min: 72, lineHeight: 1.45, rule: 10 },
  card: { font: "assets/fonts/Amiri-Bold.ttf", size: 120, min: 64, lineHeight: 1.45, rule: 10, padX: 92, padY: 16 },
  end: {
    top: 400,
    title: { font: "assets/fonts/Amiri-Bold.ttf", size: 176, min: 90, lineHeight: 1.45, gap: 34 },
    rule: 7,
    cta: { font: "assets/fonts/ReadexPro-VF.ttf", size: 56, min: 40, lineHeight: 1.3, margin: 34 },
    contact: { font: "assets/fonts/ReadexPro-VF.ttf", size: 46, min: 34, lineHeight: 1.3, margin: 18 },
  },
};

const fonts = new Map();
/** Advance width of `text` at `size` px with the given font file. */
export function textWidth(fontFile, text, size) {
  if (fontkit) {
    try {
      let f = fonts.get(fontFile);
      if (!f) {
        f = fontkit.openSync(fontFile);
        fonts.set(fontFile, f);
      }
      return (f.layout(text).advanceWidth / f.unitsPerEm) * size;
    } catch {
      /* fall through */
    }
  }
  return [...text].length * size * 0.55;
}

/** The largest size <= spec.size at which `text` is at most maxWidth wide; throws if below spec.min. */
export function fit(dir, spec, text, maxWidth, what) {
  const w = textWidth(path.join(dir, spec.font), text, spec.size);
  if (w <= maxWidth) return { size: spec.size, width: Math.round(w) };
  const size = Math.floor((spec.size * maxWidth) / w);
  if (size < spec.min) throw new UserError(`${what} "${text}" is too long to fit the screen (would need ${size}px, minimum ${spec.min}px); shorten it`);
  return { size, width: Math.round((w * size) / spec.size), fitted: true };
}

/** A word hit (style rise / wipe / slam) or an offer card: size and box inside the band. */
export function layoutText(dir, text, style) {
  const card = style === "card";
  const spec = card ? LAYOUT.card : LAYOUT.word;
  const f = fit(dir, spec, text, SAFE_W - (card ? spec.padX : 0), card ? "offer text" : "word");
  const h = f.size * spec.lineHeight + (card ? spec.padY : 0) + spec.rule;
  const { top, height } = LAYOUT.band;
  const y = top + (height - h) / 2;
  const w = f.width + (card ? spec.padX : 0);
  return { size: f.size, top, height, box: { x0: 540 - w / 2, x1: 540 + w / 2, y0: y, y1: y + h } };
}

/** End card: fitted sizes and the boxes of title, CTA and the optional contact line. */
export function layoutEndcard(dir, { title, cta, contact }) {
  const e = LAYOUT.end;
  const words = String(title).trim().split(/\s+/).filter(Boolean);
  if (words.length < 1 || words.length > 3) throw new UserError("end card title must be 1-3 words");
  const gaps = e.title.gap * (words.length - 1);
  const wTitle = words.reduce((s, w) => s + textWidth(path.join(dir, e.title.font), w, e.title.size), 0);
  let titleSize = e.title.size;
  if (wTitle + gaps > SAFE_W) titleSize = Math.floor((e.title.size * (SAFE_W - gaps)) / wTitle);
  if (titleSize < e.title.min) throw new UserError(`end card title "${title}" is too long to fit the screen; shorten it`);
  const ctaFit = fit(dir, e.cta, cta, SAFE_W, "call to action");
  const contactFit = contact ? fit(dir, e.contact, contact, SAFE_W, "contact line") : null;
  const boxes = [];
  let y = e.top;
  const titleW = (wTitle * titleSize) / e.title.size + gaps;
  boxes.push({ what: "end title", x0: 540 - titleW / 2, x1: 540 + titleW / 2, y0: y, y1: y + titleSize * e.title.lineHeight });
  y += titleSize * e.title.lineHeight + 4 + e.rule;
  y += e.cta.margin;
  boxes.push({ what: "call to action", x0: 540 - ctaFit.width / 2, x1: 540 + ctaFit.width / 2, y0: y, y1: y + ctaFit.size * e.cta.lineHeight });
  y += ctaFit.size * e.cta.lineHeight;
  if (contactFit) {
    y += e.contact.margin;
    boxes.push({ what: "contact line", x0: 540 - contactFit.width / 2, x1: 540 + contactFit.width / 2, y0: y, y1: y + contactFit.size * e.contact.lineHeight });
  }
  return { titleSize, ctaSize: ctaFit.size, contactSize: contactFit?.size ?? e.contact.size, boxes };
}

/** Problems for every box that leaves the safe zone (empty list = all inside). */
export function checkSafeZone(boxes) {
  const r = (n) => Math.round(n);
  return boxes
    .filter((b) => b.x0 < SAFE.x0 - 0.5 || b.x1 > SAFE.x1 + 0.5 || b.y0 < SAFE.y0 - 0.5 || b.y1 > SAFE.y1 + 0.5)
    .map((b) => `${b.what} box x ${r(b.x0)}-${r(b.x1)}, y ${r(b.y0)}-${r(b.y1)} leaves the safe zone (x ${SAFE.x0}-${SAFE.x1}, y ${SAFE.y0}-${SAFE.y1})`);
}
