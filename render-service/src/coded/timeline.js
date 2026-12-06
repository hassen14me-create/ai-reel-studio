// Coded video, first version: ONE product cut-out + a shop name + three Arabic lines + the shop's WhatsApp number ->
// a 15-20 s vertical promo built only from code (HyperFrames / GSAP), no generated footage. This file is the pure
// part: the input checks, the layout of every text inside the Reels/TikTok safe zone, and the timeline, whose events all
// sit on the 120 BPM beat grid of the placeholder music (its drop is at 8.0 s: the "punch" lands there).
//
//   0.0  hook (line 1): wipes in right-to-left with a pop, over a dark gradient with a drifting glow
//   2.0  the product drops in (whoosh), lands at 2.5 with squash-and-stretch, a ray burst and an impact
//   3.0  line 2 pops in under the product, which floats and slowly pushes in
//   8.0  the music drop: the shop name slams in at the top, the product punches in, a sheen crosses it
//   E    (end - 4 s) the product leaves; the end card: logo (optional, wipe + sheen), shop name in gold, and a pulsing
//        button with line 3 (the call to action) and the WhatsApp number exactly as given
import { UserError } from "../template.js";
import { fit, checkSafeZone, SAFE } from "../edit/text.js";

export const CODED = { fps: 24, bpm: 120, beat: 0.5, minLength: 15, maxLength: 20, endSeconds: 4, punchAt: 8 };
// the product's stage: a box inside the safe zone, between the shop label (top) and the middle line (bottom)
export const STAGE = { cx: 540, cy: 770, maxW: 760, maxH: 590 };

const AMIRI = "assets/fonts/Amiri-Bold.ttf";
const READEX = "assets/fonts/ReadexPro-VF.ttf";
const SAFE_W = SAFE.x1 - SAFE.x0;
export const LAYOUT = {
  hook: { font: AMIRI, size: 150, min: 76, lineHeight: 1.45, centerY: 720, maxWidth: 860 },
  middle: { font: AMIRI, size: 92, min: 56, lineHeight: 1.45, top: 1105 },
  shop: { font: AMIRI, size: 84, min: 48, lineHeight: 1.45, top: 330, rule: 14 },
  endName: { font: AMIRI, size: 150, min: 70, lineHeight: 1.45 },
  cta: { font: AMIRI, size: 84, min: 48, lineHeight: 1.4, maxWidth: 740 },
  whatsapp: { font: READEX, size: 50, min: 32, lineHeight: 1.3, maxWidth: 740 },
  button: { padX: 70, padY: 30, gap: 14, pulse: 1.055 },
  logo: { maxW: 420, maxH: 240, top: 330 },
};
export const WHATSAPP_LABEL = "واتساب";

const HEX = /^#[0-9a-fA-F]{6}$/;
const PLAIN = /[<>{}\u0000-\u001f]/;
const clean = (s) => String(s).normalize("NFC").replace(/\s+/g, " ").trim();
const r3 = (x) => +x.toFixed(3);

const text = (v, max, label) => {
  if (typeof v !== "string") throw new UserError(`${label}: text`);
  const t = clean(v);
  if (!t) throw new UserError(`${label}: empty`);
  if (t.length > max) throw new UserError(`${label}: at most ${max} characters`);
  if (PLAIN.test(t)) throw new UserError(`${label}: plain text only (no < > { } or control characters)`);
  return t;
};

/** The input of one video, checked: { lines: [hook, middle, cta], shop, whatsapp, length, accent }. */
export function checkCodedInput(input) {
  if (!input || typeof input !== "object") throw new UserError("input must be an object");
  const { lines, shop, whatsapp, length = 15, accent } = input;
  if (!Array.isArray(lines) || lines.length !== 3) throw new UserError("lines: exactly three (1 hook, 2 middle, 3 call to action)");
  const names = ["hook", "middle", "call to action"];
  const cleaned = lines.map((l, i) => text(l, 40, `line ${i + 1} (${names[i]})`));
  const shopName = text(shop, 60, "shop name");
  const wa = text(whatsapp, 24, "WhatsApp number");
  const digits = wa.replace(/[٠-٩]/g, (d) => d.charCodeAt(0) - 0x660).replace(/[۰-۹]/g, (d) => d.charCodeAt(0) - 0x6f0).replace(/\D/g, "");
  if (!/^[\d٠-٩۰-۹+\-() ]+$/.test(wa) || digits.length < 7 || digits.length > 15) throw new UserError("WhatsApp number: 7-15 digits (spaces, + - ( ) allowed), exactly as in the shop's profile");
  if (typeof length !== "number" || !Number.isFinite(length) || length < CODED.minLength || length > CODED.maxLength || Math.abs(length * 2 - Math.round(length * 2)) > 1e-9) {
    throw new UserError(`length: ${CODED.minLength} to ${CODED.maxLength} seconds, in whole beats (0.5 s)`);
  }
  if (accent !== undefined && !HEX.test(accent)) throw new UserError("accent: a #rrggbb colour");
  return { lines: cleaned, shop: shopName, whatsapp: wa, length, accent: (accent ?? "#c9a35b").toLowerCase() };
}

/** Largest scale at which w x h fits in maxW x maxH. */
const contain = (w, h, maxW, maxH) => {
  const s = Math.min(maxW / w, maxH / h);
  return { w: Math.round(w * s), h: Math.round(h * s), scale: s };
};
const centred = (what, width, y0, y1) => ({ what, x0: 540 - width / 2, x1: 540 + width / 2, y0, y1 });

/**
 * Where everything goes. dir: a folder with assets/fonts/ (templates/blocks-v1). product: { width, height } of the cut-out
 * in pixels; logo: { width, height } or null. Returns the sizes, the boxes (for the safe-zone check) and the geometry the
 * page needs. Throws a UserError for a line that cannot fit even at its smallest size.
 */
export function layoutCoded(dir, input, { product, logo = null }) {
  const L = LAYOUT;
  const [hookText, midText, ctaText] = input.lines;
  const boxes = [];
  const warnings = [];

  // the product: as large as the stage allows (a very small cut-out is not blown up beyond 1.6 x)
  const fitted = contain(product.width, product.height, STAGE.maxW, STAGE.maxH);
  if (fitted.scale > 1.6) warnings.push(`the cut-out is small (${product.width}x${product.height}): it is shown ${fitted.scale.toFixed(1)}x larger than its pixels and will look soft`);
  const prod = { w: fitted.w, h: fitted.h, left: Math.round(STAGE.cx - fitted.w / 2), top: Math.round(STAGE.cy - fitted.h / 2) };
  prod.base = prod.top + prod.h;

  const hookFit = fit(dir, L.hook, hookText, L.hook.maxWidth, "hook line");
  const hookH = hookFit.size * L.hook.lineHeight;
  const hook = { size: hookFit.size, top: Math.round(L.hook.centerY - hookH / 2), height: Math.round(hookH) };
  boxes.push(centred(`hook "${hookText}"`, hookFit.width, hook.top, hook.top + hookH));

  const midFit = fit(dir, L.middle, midText, SAFE_W, "middle line");
  const midH = midFit.size * L.middle.lineHeight;
  const middle = { size: midFit.size, top: L.middle.top, height: Math.round(midH) };
  boxes.push(centred(`middle "${midText}"`, midFit.width, middle.top, middle.top + midH));

  const shopFit = fit(dir, L.shop, input.shop, SAFE_W, "shop name");
  const shopH = shopFit.size * L.shop.lineHeight;
  const shopLabel = { size: shopFit.size, top: L.shop.top, height: Math.round(shopH + L.shop.rule) };
  boxes.push(centred(`shop label "${input.shop}"`, shopFit.width, shopLabel.top, shopLabel.top + shopH + L.shop.rule));

  // the end card, top to bottom: logo (optional), shop name, rule, button (line 3 + the WhatsApp number)
  const end = {};
  const ctaFit = fit(dir, L.cta, ctaText, L.cta.maxWidth, "call to action");
  const waRow = `${WHATSAPP_LABEL} ${input.whatsapp}`;
  const waFit = fit(dir, L.whatsapp, waRow, L.whatsapp.maxWidth, "WhatsApp row");
  const nameFit = fit(dir, L.endName, input.shop, SAFE_W, "shop name on the end card");
  const logoBox = logo ? contain(logo.width, logo.height, L.logo.maxW, L.logo.maxH) : null;
  const nameH = nameFit.size * L.endName.lineHeight;
  const ctaH = ctaFit.size * L.cta.lineHeight;
  const waH = waFit.size * L.whatsapp.lineHeight;
  const bw = Math.max(ctaFit.width, waFit.width) + 2 * L.button.padX;
  const bh = L.button.padY * 2 + ctaH + L.button.gap + waH;
  const blockH = (logoBox ? logoBox.h + 24 : 0) + nameH + 11 + 50 + bh;
  let y = logoBox ? L.logo.top : Math.round(330 + (880 - blockH) / 2); // without a logo the block is centred in the safe zone
  if (logoBox) {
    end.logo = { w: logoBox.w, h: logoBox.h, left: Math.round(540 - logoBox.w / 2), top: y };
    boxes.push(centred("end logo", logoBox.w, y, y + logoBox.h));
    y += logoBox.h + 24;
  }
  end.name = { size: nameFit.size, top: Math.round(y), height: Math.round(nameH) };
  boxes.push(centred(`end name "${input.shop}"`, nameFit.width, y, y + nameH));
  y += nameH + 4;
  end.rule = { top: Math.round(y), left: 420, width: 240 };
  y += 7 + 50;
  end.button = { top: Math.round(y), left: Math.round(540 - bw / 2), width: Math.round(bw), height: Math.round(bh), ctaSize: ctaFit.size, waSize: waFit.size };
  // the button pulses: its box is checked at the largest scale
  const p = L.button.pulse;
  boxes.push(centred("end button (pulsing)", bw * p, y - (bh * (p - 1)) / 2, y + bh + (bh * (p - 1)) / 2));
  const problems = checkSafeZone(boxes);
  if (problems.length) throw new UserError(`the layout leaves the safe zone: ${problems.join("; ")}`);
  return { product: prod, hook, middle, shopLabel, end, boxes: boxes.map((b) => ({ ...b, x0: Math.round(b.x0), x1: Math.round(b.x1), y0: Math.round(b.y0), y1: Math.round(b.y1) })), warnings };
}

/**
 * The timeline. Every time is a multiple of the beat (0.5 s) except the sound effects, which are shifted so that their peak
 * (whoosh 0.165 s into the file, impact 0.076 s) lands on the event. E = end card start = length - 4 s.
 */
export function buildCodedTimeline(input, laid) {
  const { length: len } = input;
  const E = len - CODED.endSeconds;
  const hasLogo = Boolean(laid.end.logo);
  const nameIn = E + (hasLogo ? 0.5 : 0);
  const btnIn = nameIn + 1.0;
  const t = {
    hookIn: 0,
    hookOut: 1.5, // leaves 1.5-1.8
    drop: 2.0,
    land: 2.5,
    middleIn: 3.0,
    middleOut: 7.5, // leaves 7.5-7.8
    punch: CODED.punchAt,
    shopIn: CODED.punchAt,
    shopOut: E - 0.5,
    productOut: E - 0.5, // leaves E-0.5 .. E
    end: E,
    logoIn: E,
    nameIn,
    btnIn,
    pulseIn: btnIn + 0.5,
  };
  const sfx = [
    { file: "whoosh-short.mp3", t: r3(t.drop + 0.035), dur: 0.57, volume: 0.5, why: "the drop (peak mid-fall)" },
    { file: "impact-bass-1.mp3", t: r3(t.land - 0.076), dur: 2.12, volume: 0.38, why: "landing" },
    { file: "whoosh-short.mp3", t: r3(E - 0.015), dur: 0.57, volume: 0.42, why: "end card" },
    { file: "impact-bass-1.mp3", t: r3(btnIn - 0.076), dur: r3(Math.min(2.12, len - (btnIn - 0.076))), volume: 0.26, why: "the button lands" },
  ];
  return {
    length: len,
    fps: CODED.fps,
    bpm: CODED.bpm,
    accent: input.accent,
    t,
    pulses: Math.max(0, Math.floor((len - 0.5 - t.pulseIn) / CODED.beat)), // one pulse = one beat, from pulseIn to 0.5 s before the end
    sfx,
    lines: input.lines,
    shop: input.shop,
    whatsapp: input.whatsapp,
    layout: laid,
    textBoxes: laid.boxes,
    warnings: [...laid.warnings],
  };
}
