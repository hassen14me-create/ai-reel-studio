// Template slots: named places for text on a saved template ("السعر" inside the tag, "العمر" above it), set once by
// Hassan in chat and filled by name in every design. The agent never writes coordinates or HTML for a template:
// placements are words ("inside 2", "above 2", "corner bottom-left") that become exact boxes here, the text is sized
// to fit its box (measured with the bundled fonts), and the page is built here. All boxes are canvas pixels.
import path from "node:path";
import { ROOT } from "./config.js";
import { UserError } from "./template.js";
import { textWidth } from "./edit/text.js";

export const MAX_SLOTS = 6;
const GAP = 24; // between a slot and any template element or other slot
const MARGIN = 40; // from the canvas edges
const PAD = 0.08; // a slot inside a frame keeps this share of the frame's inside free on each side
const FONT_DIR = path.join(ROOT, "templates", "blocks-v1", "assets", "fonts");
const FONT_FILE = { "Readex Pro": "ReadexPro-VF.ttf", Amiri: { 400: "Amiri-Regular.ttf", 700: "Amiri-Bold.ttf" } };
const CORNERS = ["top-left", "top-right", "bottom-left", "bottom-right"];

const overlaps = (a, b, gap = 0) => a.x < b.x + b.w + gap && b.x < a.x + a.w + gap && a.y < b.y + b.h + gap && b.y < a.y + a.h + gap;
const round = (r) => ({ x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.w), h: Math.round(r.h) });

/** "inside 2", "above 2", "below 2", "left of 2", "right of 2", "corner bottom-left"; optional "small" / "large". */
export function parsePlace(s) {
  const t = String(s ?? "").trim().toLowerCase().replace(/\s+/g, " ");
  const size = /\b(small|large)\b/.exec(t)?.[1] ?? null;
  const core = t.replace(/\b(small|large)\b/, "").trim();
  let m = /^(inside|above|below|left of|right of) (?:element )?(\d+)$/.exec(core);
  if (m) return { kind: m[1].replace(" of", ""), ref: Number(m[2]), size };
  m = /^corner (top-left|top-right|bottom-left|bottom-right)$/.exec(core);
  if (m) return { kind: "corner", corner: m[1], size };
  throw new UserError(`place "${s}": inside N, above N, below N, left of N, right of N (N = an element number from the preview), or corner top-left / top-right / bottom-left / bottom-right; optionally "small" or "large". Left and right are as Hassan sees the picture.`);
}

/** The style of a slot from the agent's spec and the template's colours. */
function styleOf(spec, defaultColor) {
  const font = spec.font ?? "Readex Pro";
  if (!FONT_FILE[font]) throw new UserError(`slot "${spec.name}": font is "Readex Pro" or "Amiri"`);
  let weight = spec.weight ?? (font === "Amiri" ? 700 : 600);
  if (font === "Amiri") weight = weight >= 550 ? 700 : 400;
  if (!Number.isInteger(weight) || weight < 200 || weight > 700) throw new UserError(`slot "${spec.name}": weight 200-700`);
  const color = spec.color ?? defaultColor;
  if (!/^#[0-9a-f]{6}$/i.test(color)) throw new UserError(`slot "${spec.name}": color as #rrggbb`);
  const align = spec.align ?? "center";
  if (!["center", "right", "left"].includes(align)) throw new UserError(`slot "${spec.name}": align center, right or left`);
  const lines = spec.lines ?? 1;
  if (![1, 2].includes(lines)) throw new UserError(`slot "${spec.name}": lines 1 or 2`);
  const maxSize = spec.maxSize ?? null;
  if (maxSize !== null && !(Number.isInteger(maxSize) && maxSize >= 16 && maxSize <= 300)) throw new UserError(`slot "${spec.name}": maxSize 16-300 px`);
  return { font, weight, color: color.toLowerCase(), align, lines, maxSize };
}

/**
 * Exact boxes for the slots Hassan named. elements: the template's elements in canvas px ({n, box, kind, inside?,
 * color}); canvas {width, height}. specs: [{name, place, color?, font?, weight?, align?, lines?, maxSize?, sample?}].
 * Returns [{name, place, box, style, sample}]; refuses a slot that overlaps an element or another slot, or doesn't fit.
 */
export function placeSlots(elements, canvas, specs) {
  if (!Array.isArray(specs) || !specs.length) throw new UserError("slots: a list like [{\"name\": \"السعر\", \"place\": \"inside 2\"}]");
  if (specs.length > MAX_SLOTS) throw new UserError(`slots: at most ${MAX_SLOTS}`);
  const out = [];
  const accent = elements[0]?.color ?? "#ffffff";
  for (const spec of specs) {
    if (!spec || typeof spec !== "object") throw new UserError("slots: each slot is {name, place}");
    const name = typeof spec.name === "string" ? spec.name.normalize("NFC").trim() : "";
    if (!/^[\p{L}\p{N} _-]{1,20}$/u.test(name)) throw new UserError(`slot name "${spec.name}": 1-20 letters or digits, e.g. السعر`);
    if (out.some((s) => s.name === name)) throw new UserError(`slot "${name}" is named twice`);
    const place = parsePlace(spec.place);
    const k = place.size === "small" ? 0.75 : place.size === "large" ? 1.35 : 1;
    let box;
    let ref = null;
    if (place.kind === "corner") {
      const w = canvas.width * 0.34 * k;
      const h = canvas.height * 0.1 * k;
      box = { x: place.corner.endsWith("left") ? MARGIN : canvas.width - MARGIN - w, y: place.corner.startsWith("top") ? MARGIN : canvas.height - MARGIN - h, w, h };
    } else {
      ref = elements.find((e) => e.n === place.ref);
      if (!ref) throw new UserError(`slot "${name}": there is no element ${place.ref} (the preview numbers them 1-${elements.length})`);
      const e = ref.box;
      if (place.kind === "inside") {
        if (!ref.inside) throw new UserError(`slot "${name}": element ${ref.n} is not empty inside (only a frame, like an empty tag, can hold text)`);
        const i = ref.inside;
        box = { x: i.x + i.w * PAD, y: i.y + i.h * PAD, w: i.w * (1 - 2 * PAD) * Math.min(1, k), h: i.h * (1 - 2 * PAD) * Math.min(1, k) };
        box.x = i.x + (i.w - box.w) / 2;
        box.y = i.y + (i.h - box.h) / 2;
      } else if (place.kind === "above" || place.kind === "below") {
        const h = Math.min(120, Math.max(48, e.h * 0.4)) * k; // a line of text, not as loud as what's inside the frame
        box = { x: e.x, y: place.kind === "above" ? e.y - GAP - h : e.y + e.h + GAP, w: e.w, h };
      } else {
        const w = Math.min(420, Math.max(120, e.w * 0.8)) * k;
        box = { x: place.kind === "left" ? e.x - GAP - w : e.x + e.w + GAP, y: e.y, w, h: e.h };
      }
    }
    // inside the canvas margins
    const x0 = Math.max(MARGIN, box.x);
    const y0 = Math.max(MARGIN, box.y);
    const x1 = Math.min(canvas.width - MARGIN, box.x + box.w);
    const y1 = Math.min(canvas.height - MARGIN, box.y + box.h);
    box = { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
    // clear of every other element and slot: shrink away from them along the placement, else refuse
    const others = [...elements.filter((x) => x !== ref).map((x) => ({ what: `element ${x.n}`, box: x.box })), ...out.map((s) => ({ what: `slot "${s.name}"`, box: s.box }))];
    for (const o of others) {
      if (!overlaps(box, o.box, GAP)) continue;
      if (place.kind === "above") box = { ...box, y: o.box.y + o.box.h + GAP, h: box.y + box.h - (o.box.y + o.box.h + GAP) };
      else if (place.kind === "below") box = { ...box, h: o.box.y - GAP - box.y };
      else if (place.kind === "left") box = { ...box, x: o.box.x + o.box.w + GAP, w: box.x + box.w - (o.box.x + o.box.w + GAP) };
      else if (place.kind === "right") box = { ...box, w: o.box.x - GAP - box.x };
      if (place.kind === "corner" || place.kind === "inside" || overlaps(box, o.box, GAP - 1) || box.w < 80 || box.h < 40) {
        throw new UserError(`slot "${name}" (${spec.place}) would touch ${o.what}: choose another place (e.g. ${place.kind === "above" ? "below" : "above"} an element, or a corner)`);
      }
    }
    if (box.w < 80 || box.h < 40) throw new UserError(`slot "${name}" (${spec.place}) has no room there (${Math.round(box.w)}x${Math.round(box.h)} px)`);
    const sample = typeof spec.sample === "string" && spec.sample.trim() ? spec.sample.trim().slice(0, 40) : name;
    out.push({ name, place: String(spec.place).trim(), box: round(box), style: styleOf({ ...spec, name }, ref?.color ?? accent), sample });
  }
  return out;
}

const fontFile = (style) => path.join(FONT_DIR, style.font === "Amiri" ? FONT_FILE.Amiri[style.weight] : FONT_FILE[style.font]);

/** The biggest font size (and the line split) at which text fits its slot's box. */
export function fitText(text, box, style) {
  const t = String(text).replace(/\s+/g, " ").trim();
  const lineHeight = 1.25;
  const tryLines = (lines) => {
    const sizeByHeight = box.h / (lines.length * lineHeight);
    const widest = Math.max(...lines.map((l) => textWidth(fontFile(style), l, 100) / 100));
    const sizeByWidth = (box.w * 0.94) / (widest || 1);
    return { size: Math.floor(Math.min(sizeByHeight, sizeByWidth, style.maxSize ?? Infinity)), lines };
  };
  let best = tryLines([t]);
  if (style.lines === 2 && t.includes(" ")) {
    const words = t.split(" ");
    for (let i = 1; i < words.length; i++) {
      const two = tryLines([words.slice(0, i).join(" "), words.slice(i).join(" ")]);
      if (two.size > best.size) best = two;
    }
  }
  if (best.size < 14) throw new UserError(`"${t}" is too long for its slot (it would be ${best.size}px): shorten it`);
  return { ...best, lineHeight };
}

const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
// digit runs (with their separators) keep their reading order inside Arabic text: 1-3, 7,000, 0780 123 4567
const DIGITS = /[0-9٠-٩۰-۹](?:[0-9٠-٩۰-۹.,٫٬/:\- ]*[0-9٠-٩۰-۹])?/g;
const isolateDigits = (s) => esc(s).replace(DIGITS, (m) => `<bdi dir="ltr">${m}</bdi>`);
// for the "as typed" check: one number at a time (spaces split numbers: "7,000 للعمر 1-3" is 7,000 then 1-3)
const DIGIT_RUN = /[0-9٠-٩۰-۹](?:[0-9٠-٩۰-۹.,٫٬/:-]*[0-9٠-٩۰-۹])?/g;

/** One slot's text as an absolutely positioned block (the text sized to fit). */
export function slotHtml(slot, text) {
  const f = fitText(text, slot.box, slot.style);
  const justify = { center: "center", right: "flex-end", left: "flex-start" }[slot.style.align];
  const b = slot.box;
  return `<div style="position:absolute;left:${b.x}px;top:${b.y}px;width:${b.w}px;height:${b.h}px;display:flex;flex-direction:column;align-items:${justify};justify-content:center;text-align:${slot.style.align};font-family:'${slot.style.font}';font-weight:${slot.style.weight};font-size:${f.size}px;line-height:${f.lineHeight};color:${slot.style.color};white-space:nowrap">${f.lines.map((l) => `<div dir="rtl">${isolateDigits(l)}</div>`).join("")}</div>`;
}

/**
 * The page of a design on a saved template: the template, the product in its box, each slot's text. values: {name:
 * text}; a slot without a value stays empty; an unknown name is refused.
 */
export function templatePage({ canvas, box, hasProduct, slots, values }) {
  for (const k of Object.keys(values)) if (!slots.some((s) => s.name === k)) throw new UserError(`slot "${k}" doesn't exist on this template (its slots: ${slots.map((s) => s.name).join(", ") || "none"}); all text on a template goes in its slots`);
  const texts = slots.filter((s) => typeof values[s.name] === "string" && values[s.name].trim()).map((s) => slotHtml(s, values[s.name]));
  const product = hasProduct && box ? `<img src="cutout-1.png" style="position:absolute;left:${box.x}px;top:${box.y}px;width:${box.w}px;height:${box.h}px;object-fit:contain;filter:drop-shadow(0 16px 20px rgba(0,0,0,.4))">` : "";
  return `<!doctype html><html dir="rtl" lang="ar"><head><style>body{width:${canvas.width}px;height:${canvas.height}px;margin:0;position:relative;overflow:hidden}.bg{position:absolute;inset:0;width:${canvas.width}px;height:${canvas.height}px;object-fit:cover}</style></head><body><img class="bg" src="template.jpg">${product}${texts.join("")}</body></html>`;
}

/** A text with its numbers in one form: digits 0-9 (from Arabic-Indic and Persian), no thousands separators. */
export const sameNumberForm = (s) =>
  String(s)
    .normalize("NFC")
    .replace(/[٠-٩]/g, (d) => d.charCodeAt(0) - 0x660)
    .replace(/[۰-۹]/g, (d) => d.charCodeAt(0) - 0x6f0)
    .replace(/٫/g, ".")
    .replace(/(\d)[,٬](?=\d{3}(?!\d))/g, "$1");

/**
 * Digits exactly as Hassan typed them: every digit run of a value must appear, character for character, in what he
 * typed for this product (typedText: his messages since the product photo) or in the allowed extra texts (e.g. the
 * profile's phone). 7000 is not 7,000, nor ٧٠٠٠; a number read off a template or an old product is refused.
 */
export function checkDigitsTyped(value, typedText, allowed = [], what = "value", { sameNumber = false } = {}) {
  // sameNumber (the post builder, where every number shows in 0-9 anyway): ٧٥٠٠, 7500 and 7,500 are one number, and
  // a number must be a whole one he typed (500 is not in 7500), or one end of a range like 1-3
  const form = (s) => (sameNumber ? sameNumberForm(s) : String(s).normalize("NFC"));
  const src = form([typedText ?? "", ...allowed].join("\n"));
  const whole = new Set([...src.matchAll(DIGIT_RUN)].flatMap((m) => [m[0], ...m[0].split(/[-/:]/)]));
  const typed = (d) => (sameNumber ? whole.has(form(d)) : src.includes(form(d)));
  const missing = [...new Set([...String(value).normalize("NFC").matchAll(DIGIT_RUN)].map((m) => m[0]))].filter((d) => !typed(d));
  if (missing.length) {
    throw new UserError(`${what}: ${missing.map((d) => `"${d}"`).join(", ")} is not a number Hassan typed for this product (since he sent its photo), or not in the same digits. Ask him for the missing value in one short line, like «شكد السعر؟» — no explanation, no example numbers — then design.`);
  }
}

/** "السعر=7,000 د.ع" lines (or an object) -> {name: text}. */
export function parseSlotValues(v) {
  if (v === undefined || v === null || v === "") return {};
  if (typeof v === "object" && !Array.isArray(v)) return Object.fromEntries(Object.entries(v).map(([k, x]) => [String(k).normalize("NFC").trim(), String(x ?? "")]));
  if (typeof v !== "string") throw new UserError("slots: the values as name=text lines, e.g. السعر=7,000 د.ع");
  const out = {};
  for (const line of v.split(/\r?\n/)) {
    const i = line.indexOf("=");
    if (i < 1) {
      if (line.trim()) throw new UserError(`slots: "${line.trim()}" is not name=text`);
      continue;
    }
    out[line.slice(0, i).normalize("NFC").trim()] = line.slice(i + 1).trim();
  }
  return out;
}

export { CORNERS, overlaps };
