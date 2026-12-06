// Client profiles: one folder per shop, config.profilesDir/<id>/ (id s1, s2 ...):
//   profile.json   name (exactly as Hassan wrote it), aliases, type, contact, colours, default reel length, notes,
//                  hashtags, logo and templates (with their free area); history/ keeps the previous versions
//   logo.png       transparent when the logo had its own transparency or a plain background (keyed out)
//   templates/N.*  template backgrounds; N.preview.png shows the free area for Hassan to confirm
// Sessions (config.sessionsDir/<chat>.json): the chat's active shop ("none" = بدون محل) and an outbox of messages for
// Hassan (profile cards, previews) that n8n sends after the agent's turn. A shop's photos and the agent's memory are
// kept per shop (<chat>-<id>), so switching shops never mixes photos, prices or details.
// Names, phone numbers, handles and addresses are saved only when they appear word for word in Hassan's message
// (sourceText, which n8n takes from Telegram, not from the model): nothing invented, spelling as he wrote it.
import crypto from "node:crypto";
import fs from "node:fs";
import fsp from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { config } from "./config.js";
import { UserError } from "./template.js";
import { ffmpeg, probe } from "./media.js";
import { readRgba, writeRgbaPng } from "./adjust.js";
import { extractLogo } from "./logo.js";
import { analyseTemplate } from "./freearea.js";
import { renderDesign, SIZES } from "./design.js";
import { movePhotos, setPhotoFiles } from "./auto/photosets.js";
import { checkDigitsTyped, parseSlotValues, placeSlots, slotHtml, templatePage } from "./slots.js";
import { brandOf } from "./pieces/brand.js";

export const MAX_TEMPLATES = 8;
export const GAP = 24; // px between the product and any template element
export const SHADOW_GAP = 48; // at the bottom: the product's shadow hangs below it
const CONTACT = ["phone", "whatsapp", "instagram", "address"];
const FIELDS = ["name", "aliases", "type", "contact", "colors", "reelSeconds", "notes", "hashtags"];

let chain = Promise.resolve();
/** Profile and session writes one at a time (read-modify-write). */
const serialized = (fn) => {
  const r = chain.then(fn, fn);
  chain = r.catch(() => {});
  return r;
};

// ---------------------------------------------------------------- text helpers
const INVISIBLE = /[​-‏‪-‮⁦-⁩﻿]/g;
export const norm = (s) => String(s).normalize("NFC").replace(INVISIBLE, "").replace(/\s+/g, " ").trim();
const asciiDigits = (s) => s.replace(/[٠-٩]/g, (d) => String(d.charCodeAt(0) - 0x660)).replace(/[۰-۹]/g, (d) => String(d.charCodeAt(0) - 0x6f0));
export const digitsOf = (s) => asciiDigits(norm(s)).replace(/\D/g, "");
/** Phone-like digit runs in a text ("0780 123 4567", "+964 780...", Arabic digits too): their digits. */
export function phoneRuns(text, { strict = false } = {}) {
  return [...asciiDigits(norm(text)).matchAll(/\+?\d[\d\s\-().]{5,}\d/g)]
    .map((m) => ({ raw: m[0], d: m[0].replace(/\D/g, "") }))
    .filter(({ raw, d }) => (strict ? d.length >= 8 && (raw.startsWith("+") || d.startsWith("0") || d.startsWith("964")) : d.length >= 7))
    .map(({ d }) => d);
}
export const handleOf = (s) =>
  norm(s)
    .replace(/^https?:\/\/(www\.)?instagram\.com\//i, "")
    .replace(/^@/, "")
    .replace(/[/?#].*$/, "")
    .toLowerCase();

// ---------------------------------------------------------------- storage
export const isShopId = (id) => /^s\d{1,4}$/.test(String(id));
const dirOf = (id) => {
  if (!isShopId(id)) throw new UserError(`shop: an id like s1 from the shops list (got ${JSON.stringify(id)})`);
  return path.join(config.profilesDir, id);
};
export const templateFile = (id, t) => path.join(dirOf(id), "templates", t.file);
export const logoFile = (id) => path.join(dirOf(id), "logo.png");

export async function getProfile(id) {
  const f = path.join(dirOf(id), "profile.json");
  if (!fs.existsSync(f)) throw new UserError(`shop ${id} has no profile (the shops are listed in every message)`);
  return JSON.parse(await fsp.readFile(f, "utf8"));
}

export async function listProfiles() {
  if (!fs.existsSync(config.profilesDir)) return [];
  const out = [];
  for (const id of await fsp.readdir(config.profilesDir)) {
    if (!isShopId(id) || !fs.existsSync(path.join(config.profilesDir, id, "profile.json"))) continue;
    const p = await getProfile(id);
    out.push({ id: p.id, name: p.name, type: p.type, aliases: p.aliases });
  }
  return out.sort((a, b) => Number(a.id.slice(1)) - Number(b.id.slice(1)));
}

async function writeProfile(p) {
  const dir = dirOf(p.id);
  const f = path.join(dir, "profile.json");
  await fsp.mkdir(path.join(dir, "history"), { recursive: true });
  if (fs.existsSync(f)) {
    await fsp.copyFile(f, path.join(dir, "history", `profile-${new Date().toISOString().replace(/[:.]/g, "-")}.json`));
    const old = (await fsp.readdir(path.join(dir, "history"))).sort();
    for (const h of old.slice(0, Math.max(0, old.length - 30))) await fsp.rm(path.join(dir, "history", h), { force: true });
  }
  p.updatedAt = new Date().toISOString();
  await fsp.writeFile(`${f}.tmp`, JSON.stringify(p, null, 2));
  await fsp.rename(`${f}.tmp`, f);
  return p;
}

// ---------------------------------------------------------------- fields
const text = (v, max, label, { empty = false } = {}) => {
  if (typeof v !== "string") throw new UserError(`${label}: text`);
  const t = norm(v);
  if (!t && !empty) throw new UserError(`${label}: empty`);
  if (t.length > max) throw new UserError(`${label}: at most ${max} characters`);
  return t;
};
const list = (v, max, label, item) => {
  if (!Array.isArray(v)) throw new UserError(`${label}: a list (the whole list: it replaces the old one)`);
  if (v.length > max) throw new UserError(`${label}: at most ${max}`);
  return v.map((x, i) => item(x, `${label}[${i}]`));
};

/** Check the fields of a save: { name, aliases, type, contact: {phone, whatsapp, instagram, address}, colors, reelSeconds, notes, hashtags }. */
export function validateFields(f, { create = false } = {}) {
  if (!f || typeof f !== "object" || Array.isArray(f)) throw new UserError("fields: an object, e.g. {\"name\": \"...\", \"contact\": {\"phone\": \"...\"}}");
  for (const k of Object.keys(f)) if (!FIELDS.includes(k)) throw new UserError(`fields: unknown "${k}" (known: ${FIELDS.join(", ")})`);
  const out = {};
  if (create && f.name === undefined) throw new UserError("fields.name: a new shop needs its name, exactly as Hassan wrote it");
  if (f.name !== undefined) out.name = text(f.name, 60, "fields.name");
  if (f.aliases !== undefined) out.aliases = list(f.aliases, 6, "fields.aliases", (x, l) => text(x, 40, l));
  if (f.type !== undefined) out.type = f.type === null ? null : text(f.type, 30, "fields.type");
  if (f.contact !== undefined) {
    if (!f.contact || typeof f.contact !== "object" || Array.isArray(f.contact)) throw new UserError("fields.contact: an object with phone, whatsapp, instagram, address");
    out.contact = {};
    for (const [k, v] of Object.entries(f.contact)) {
      if (!CONTACT.includes(k)) throw new UserError(`fields.contact: unknown "${k}" (known: ${CONTACT.join(", ")})`);
      // null: not known yet (ask once); "": none (not shown, not asked)
      out.contact[k] = v === null ? null : text(v, 120, `fields.contact.${k}`, { empty: true });
    }
  }
  if (f.colors !== undefined) out.colors = list(f.colors, 4, "fields.colors", (x, l) => {
    if (typeof x !== "string" || !/^#[0-9a-f]{6}$/i.test(x)) throw new UserError(`${l}: a colour as #rrggbb`);
    return x.toLowerCase();
  });
  if (f.reelSeconds !== undefined) {
    if (f.reelSeconds !== null && ![12, 16, 20].includes(f.reelSeconds)) throw new UserError("fields.reelSeconds: 12, 16 or 20 (or null)");
    out.reelSeconds = f.reelSeconds;
  }
  if (f.notes !== undefined) out.notes = list(f.notes, 10, "fields.notes", (x, l) => text(x, 200, l));
  if (f.hashtags !== undefined) out.hashtags = list(f.hashtags, 10, "fields.hashtags", (x, l) => {
    const t = text(x, 40, l);
    if (!/^#[\p{L}\p{N}_]+$/u.test(t)) throw new UserError(`${l}: one hashtag like #البصرة (letters, digits, _)`);
    return t;
  });
  return out;
}

/** Names, aliases, phones, WhatsApp, Instagram and the address must appear in Hassan's message as written. */
export function checkAgainstSource(f, sourceText) {
  const src = norm(sourceText ?? "");
  const bad = [];
  const literal = (label, v) => {
    if (v && !src.includes(norm(v))) bad.push(`${label} «${v}»`);
  };
  literal("name", f.name);
  for (const a of f.aliases ?? []) literal("alias", a);
  const c = f.contact ?? {};
  literal("address", c.address);
  for (const k of ["phone", "whatsapp"]) {
    if (!c[k]) continue;
    const d = digitsOf(c[k]);
    if (d.length < 7 || !phoneRuns(src).some((r) => r.includes(d))) bad.push(`${k} «${c[k]}»`);
  }
  if (c.instagram && (!handleOf(c.instagram) || !src.toLowerCase().includes(handleOf(c.instagram)))) bad.push(`instagram «${c.instagram}»`);
  if (bad.length) {
    throw new UserError(
      `not written like that in Hassan's current message: ${bad.join(", ")}. Nothing was saved. Copy names, phone numbers, handles and addresses letter by letter from his message, or ask him to write them.`,
    );
  }
}

const blank = (id, name) => ({
  id,
  name,
  aliases: [],
  type: null,
  contact: { phone: null, whatsapp: null, instagram: null, address: null },
  colors: [],
  reelSeconds: null,
  notes: [],
  hashtags: [],
  logo: null,
  templates: [],
  createdAt: new Date().toISOString(),
});

/** What Hassan sees after a save, built from the stored profile (not from the agent's words). */
export function profileCard(p, { created = false } = {}) {
  const v = (x) => (x === null || x === undefined ? "؟" : x === "" ? "ماكو" : x);
  return [
    `${created ? "✅ سويت ملف جديد" : "✅ حدثت الملف"}: «${p.name}» (${p.id})`,
    `النوع: ${v(p.type)}`,
    `الهاتف: ${v(p.contact.phone)} · واتساب: ${v(p.contact.whatsapp)}`,
    `انستغرام: ${v(p.contact.instagram)} · العنوان: ${v(p.contact.address)}`,
    `الألوان: ${p.colors.join(" ") || "-"} · طول الريل: ${p.reelSeconds ? `${p.reelSeconds} ث` : "-"}`,
    `ملاحظات: ${p.notes.join(" | ") || "-"}`,
    `هاشتاكات: ${p.hashtags.join(" ") || "-"}`,
    `الشعار: ${p.logo ? "موجود" : "ماكو"} · القوالب: ${p.templates.length}`,
    "(؟ = بعد ما معروف، ماكو = ما ينعرض)",
  ].join("\n");
}

/** Create (shop "new") or update a profile. Returns { profile, created, changed }. */
export function saveProfile({ shop, fields, sourceText, chat }) {
  return serialized(async () => {
    const create = shop === "new";
    const f = validateFields(fields, { create });
    if (!Object.keys(f).length) throw new UserError("fields: nothing to save");
    checkAgainstSource(f, sourceText);
    let p;
    if (create) {
      const ids = (await listProfiles()).map((x) => Number(x.id.slice(1)));
      const id = `s${(ids.length ? Math.max(...ids) : 0) + 1}`;
      p = { ...blank(id, f.name), ...f, contact: { ...blank(id).contact, ...(f.contact ?? {}) } };
    } else {
      p = await getProfile(shop);
      for (const [k, v] of Object.entries(f)) p[k] = k === "contact" ? { ...p.contact, ...v } : v;
    }
    await writeProfile(p);
    if (chat) await pushOutboxNow(chat, { type: "text", text: profileCard(p, { created: create }) });
    return { profile: p, created: create, changed: Object.keys(f) };
  });
}

// ---------------------------------------------------------------- templates on the canvas
/**
 * Where a template lands on the design canvas of its shape (object-fit: cover), and its free area and product box
 * there: { size, exact, scale, offset, freeArea, box } (canvas px). box = the free area minus GAP (SHADOW_GAP at the bottom).
 */
function canvasMap(t) {
  const r = t.width / t.height;
  const shapes = [["square", 1], ["post", 0.8], ["story", 0.5625]];
  const [size, ideal] = shapes.reduce((best, cur) => (Math.abs(cur[1] - r) < Math.abs(best[1] - r) ? cur : best));
  const [cw, ch] = SIZES[size];
  const s = Math.max(cw / t.width, ch / t.height);
  return { size, exact: Math.abs(ideal - r) / ideal < 0.04, cw, ch, s, ox: (t.width * s - cw) / 2, oy: (t.height * s - ch) / 2 };
}
/** A template-pixel rectangle on the canvas (clipped to it), or null. */
export function toCanvas(t, a) {
  if (!a) return null;
  const m = canvasMap(t);
  const x0 = Math.max(0, Math.round(a.x * m.s - m.ox));
  const y0 = Math.max(0, Math.round(a.y * m.s - m.oy));
  const x1 = Math.min(m.cw, Math.round((a.x + a.w) * m.s - m.ox));
  const y1 = Math.min(m.ch, Math.round((a.y + a.h) * m.s - m.oy));
  return x1 - x0 > 0 && y1 - y0 > 0 ? { x: x0, y: y0, w: x1 - x0, h: y1 - y0 } : null;
}
const toTemplate = (t, a) => {
  const m = canvasMap(t);
  return { x: Math.round((a.x + m.ox) / m.s), y: Math.round((a.y + m.oy) / m.s), w: Math.round(a.w / m.s), h: Math.round(a.h / m.s) };
};

export function templateCanvas(t) {
  const m = canvasMap(t);
  const free = toCanvas(t, t.freeArea);
  const box = free && free.w > 2 * GAP + 60 && free.h > GAP + SHADOW_GAP + 60 ? { x: free.x + GAP, y: free.y + GAP, w: free.w - 2 * GAP, h: free.h - GAP - SHADOW_GAP } : null;
  return { size: m.size, exact: m.exact, width: m.cw, height: m.ch, scale: +m.s.toFixed(4), offset: { x: Math.round(m.ox), y: Math.round(m.oy) }, freeArea: free, box };
}

/** The template's elements on the canvas (for slots and previews). */
const canvasElements = (t) => (t.elements ?? []).map((e) => ({ ...e, box: toCanvas(t, e.box), ...(e.inside ? { inside: toCanvas(t, e.inside) } : {}) })).filter((e) => e.box);

/** The canvas free area Hassan or the agent gives -> template pixels. */
function canvasToTemplate(t, a) {
  const c = templateCanvas({ ...t, freeArea: null });
  for (const k of ["x", "y", "w", "h"]) if (!Number.isFinite(a?.[k])) throw new UserError("freeArea: {x, y, w, h} in canvas pixels");
  if (a.x < 0 || a.y < 0 || a.x + a.w > c.width || a.y + a.h > c.height) throw new UserError(`freeArea: inside the ${c.width}x${c.height} canvas`);
  if (a.w < 160 || a.h < 160) throw new UserError("freeArea: at least 160 x 160 px");
  return toTemplate(t, a);
}

/**
 * The template's preview for Hassan: the product's place (free area and box), and either the elements found, numbered
 * (before slots are named), or the slots, outlined, labelled and filled with sample text in their real style.
 * Also a small JPEG of it for the agent (it sees what it is working on).
 */
async function renderTemplatePreview(p, t) {
  const c = templateCanvas(t);
  const F = c.freeArea;
  const B = c.box;
  const marks = t.slots?.length
    ? t.slots
        .map((s) => `<div class="slot" style="left:${s.box.x}px;top:${s.box.y}px;width:${s.box.w}px;height:${s.box.h}px"></div><div class="lbl" style="left:${s.box.x}px;top:${Math.max(0, s.box.y - 40)}px">${escHtml(s.name)}</div>${slotHtml(s, s.sample)}`)
        .join("")
    : canvasElements(t)
        .map((e) => `<div class="el" style="left:${e.box.x}px;top:${e.box.y}px;width:${e.box.w}px;height:${e.box.h}px"></div><div class="num" style="left:${e.box.x + e.box.w / 2 - 28}px;top:${e.box.y + e.box.h / 2 - 28}px">${e.n}</div>${e.inside ? `<div class="in" style="left:${e.inside.x}px;top:${e.inside.y}px;width:${e.inside.w}px;height:${e.inside.h}px"></div>` : ""}`)
        .join("");
  const html = `<!doctype html><html dir="rtl" lang="ar"><head><style>
body{width:${c.width}px;height:${c.height}px;margin:0;position:relative;overflow:hidden;font-family:"Readex Pro"}
.bg{position:absolute;inset:0;width:${c.width}px;height:${c.height}px;object-fit:cover}
.free{position:absolute;background:rgba(57,231,95,.08);outline:4px dashed #39e75f}
.box{position:absolute;border:2px solid rgba(57,231,95,.75)}
.t{position:absolute;text-align:center;color:#39e75f;font-weight:600}
.el{position:absolute;outline:4px solid #ffb020}
.in{position:absolute;outline:3px dashed #ffb020}
.num{position:absolute;width:56px;height:56px;border-radius:50%;background:#ffb020;color:#111;font-size:36px;font-weight:700;display:flex;align-items:center;justify-content:center}
.slot{position:absolute;outline:3px solid #3fa9ff}
.lbl{position:absolute;background:#3fa9ff;color:#fff;font-size:26px;font-weight:600;padding:2px 12px;white-space:nowrap}
</style></head><body><img class="bg" src="photo-1.jpg">
${F ? `<div class="free" style="left:${F.x}px;top:${F.y}px;width:${F.w}px;height:${F.h}px"></div>${B ? `<div class="box" style="left:${B.x}px;top:${B.y}px;width:${B.w}px;height:${B.h}px"></div>` : ""}<div class="t" style="left:${F.x}px;top:${F.y + 14}px;width:${F.w}px;font-size:36px">مكان المنتج</div>` : `<div class="t" style="left:0;top:${c.height / 2 - 40}px;width:${c.width}px;font-size:44px;background:rgba(0,0,0,.6)">ما لكيت مساحة فارغة واضحة</div>`}
${marks}
</body></html>`;
  const dir = path.join(dirOf(p.id), "templates");
  const tmp = await fsp.mkdtemp(path.join(os.tmpdir(), "template-preview-"));
  try {
    await renderDesign({ html, size: c.size, photos: { 1: templateFile(p.id, t) } }, tmp);
    await fsp.copyFile(path.join(tmp, "design.png"), path.join(dir, `${t.n}.preview.png`));
    await ffmpeg(["-i", path.join(dir, `${t.n}.preview.png`), "-vf", "scale='min(1024,iw)':-2,format=yuvj420p", "-frames:v", "1", "-q:v", "4", path.join(dir, `${t.n}.agent.jpg`)], { low: false });
  } finally {
    await fsp.rm(tmp, { recursive: true, force: true });
  }
}
export const templatePreviewFile = (id, n) => path.join(dirOf(id), "templates", `${Number(n)}.preview.png`);
const escHtml = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

const previewItem = (p, t) => {
  const els = canvasElements(t);
  const frames = els.filter((e) => e.kind === "frame").map((e) => e.n);
  let caption;
  if (!t.freeArea) caption = `قالب ${t.n} لـ«${p.name}»: ما لكيت مساحة فارغة واضحة للمنتج. كول وين تريده.`;
  else if (t.slots?.length) caption = `قالب ${t.n} لـ«${p.name}»: هذي أماكن النصوص (${t.slots.map((s) => s.name).join("، ")}) بخطها ولونها، والمربع الأخضر مكان المنتج. أكدها، أو كول شنو أغير (المكان، اللون، الحجم).`;
  else caption = `قالب ${t.n} لـ«${p.name}»: الأرقام هي العناصر اللي لكيتها${frames.length ? ` (${frames.join("، ")} إطار فارغ من جوه)` : ""}، والمربع الأخضر مكان المنتج. كلي وين تريد النصوص، مثلاً «${frames[0] ?? 1} مكان السعر» أو «العمر فوك ${frames[0] ?? 1}». إذا ما تريد نصوص، كول «أكد».`;
  return { type: "image", path: `/profiles/${p.id}/templates/${t.n}/preview`, caption };
};

/** Templates saved before elements existed get them now (the free area and confirmation stay as they were). */
async function ensureElements(p, t) {
  if (t.elements) return false;
  t.elements = (await analyseTemplate(templateFile(p.id, t))).elements;
  return true;
}

/**
 * For a full photo set: which of its photos must not be dropped, the ones that are a shop's saved logo or template
 * (byte-identical to the saved copy, so templates saved before this check existed count too).
 */
export async function photoProtector(photoSet) {
  const shop = /-(s\d{1,4})$/.exec(String(photoSet ?? ""))?.[1];
  const p = shop ? await getProfile(shop).catch(() => null) : null;
  if (!p) return async () => false;
  const dir = dirOf(shop);
  const saved = [...p.templates.map((t) => templateFile(shop, t)), ...(fs.existsSync(dir) ? (await fsp.readdir(dir)).filter((f) => /^logo-source\./.test(f)).map((f) => path.join(dir, f)) : [])];
  const sha = async (f) => crypto.createHash("sha256").update(await fsp.readFile(f)).digest("hex");
  const keep = new Set();
  for (const f of saved) if (fs.existsSync(f)) keep.add(await sha(f));
  return async (file) => keep.size > 0 && keep.has(await sha(file));
}

/** A design on a template was made: that template is the one the chat works on (photoSet is <chat>-<shop>). */
export const noteTemplateUsed = (shop, n, photoSet) =>
  serialized(async () => {
    if (!isShopId(shop) || typeof photoSet !== "string" || !photoSet.endsWith(`-${shop}`)) return;
    await setCurrentTemplate(photoSet.slice(0, -(shop.length + 1)), shop, n);
  });

/** Remember which template the chat is working on (its preview goes to the agent with every message). */
async function setCurrentTemplate(chat, id, n) {
  if (!chat) return;
  const s = await readSession(chat);
  if (s.shop !== id) return;
  s.template = n;
  await writeSession(chat, s);
}

async function photoFromSet(photoSet, photo) {
  if (typeof photoSet !== "string" || !/^[\w-]{1,64}$/.test(photoSet)) throw new UserError("photoSet: the chat's photo set");
  if (!Number.isInteger(photo) || photo < 1) throw new UserError("photo: the number of the saved photo");
  const files = await setPhotoFiles(photoSet);
  if (!files[photo - 1]) throw new UserError(`photo ${photo} is not in the photo set (it has ${files.length})`);
  return files[photo - 1];
}

/** Save a photo of the set as one of the shop's templates; finds its free area and queues the preview. */
export function addTemplate(id, { photoSet, photo, caption, chat }) {
  return serialized(async () => {
    const p = await getProfile(id);
    if (p.templates.length >= MAX_TEMPLATES) throw new UserError(`${p.name} already has ${MAX_TEMPLATES} templates: remove one first`);
    const src = await photoFromSet(photoSet, photo);
    const n = Math.max(0, ...p.templates.map((t) => t.n)) + 1;
    await fsp.mkdir(path.join(dirOf(id), "templates"), { recursive: true });
    const file = `${n}${path.extname(src).toLowerCase()}`;
    await fsp.copyFile(src, path.join(dirOf(id), "templates", file));
    const a = await analyseTemplate(path.join(dirOf(id), "templates", file));
    const t = { n, file, caption: caption ? text(caption, 100, "caption") : null, width: a.width, height: a.height, freeArea: a.freeArea, elements: a.elements, slots: [], confirmed: false, addedAt: new Date().toISOString() };
    p.templates.push(t);
    await writeProfile(p);
    await renderTemplatePreview(p, t);
    if (chat) {
      await pushOutboxNow(chat, previewItem(p, t));
      await setCurrentTemplate(chat, id, n);
    }
    return { shop: { id: p.id, name: p.name }, template: describeTemplate(t), canvas: templateCanvas(t) };
  });
}

/** A template for the agent: its elements and slots in canvas px and words, its product box, its status. */
function describeTemplate(t) {
  const c = templateCanvas(t);
  return {
    n: t.n,
    caption: t.caption,
    size: c.size,
    confirmed: t.confirmed,
    productBox: c.box,
    elements: canvasElements(t).map((e) => ({ n: e.n, kind: e.kind, where: e.where, box: e.box, ...(e.inside ? { emptyInside: e.inside } : {}) })),
    slots: (t.slots ?? []).map((s) => ({ name: s.name, place: s.place, box: s.box, style: s.style })),
  };
}

/**
 * Name the template's text slots (the whole list: it replaces the old one): [{name, place, color?, font?, weight?,
 * align?, lines?, maxSize?, sample?}]. The product's place is found again around them; Hassan gets the slots preview
 * and confirms again.
 */
export function setSlots(id, n, { slots, chat }) {
  return serialized(async () => {
    const p = await getProfile(id);
    const t = p.templates.find((x) => x.n === Number(n));
    if (!t) throw new UserError(`${p.name} has no template ${n} (it has ${p.templates.map((x) => x.n).join(", ") || "none"})`);
    await ensureElements(p, t);
    const c = templateCanvas(t);
    t.slots = placeSlots(canvasElements(t), { width: c.width, height: c.height }, slots);
    t.freeArea = (await analyseTemplate(templateFile(id, t), { blocked: t.slots.map((s) => toTemplate(t, s.box)) })).freeArea;
    t.confirmed = false;
    await writeProfile(p);
    await renderTemplatePreview(p, t);
    if (chat) {
      await pushOutboxNow(chat, previewItem(p, t));
      await setCurrentTemplate(chat, id, t.n);
    }
    return { shop: { id: p.id, name: p.name }, template: describeTemplate(t), note: "Hassan gets the slots preview; the template is usable after he confirms it" };
  });
}

/** Move the free area (canvas px; a new preview), confirm the template, clear its slots, or remove it. */
export function changeTemplate(id, n, { freeArea, confirmed, remove, clearSlots, chat }) {
  return serialized(async () => {
    const p = await getProfile(id);
    const t = p.templates.find((x) => x.n === Number(n));
    if (!t) throw new UserError(`${p.name} has no template ${n} (it has ${p.templates.map((x) => x.n).join(", ") || "none"})`);
    if (remove === true) {
      p.templates = p.templates.filter((x) => x !== t);
      await writeProfile(p);
      for (const f of [t.file, `${t.n}.preview.png`, `${t.n}.agent.jpg`]) await fsp.rm(path.join(dirOf(id), "templates", f), { force: true });
      if (chat) await pushOutboxNow(chat, { type: "text", text: `🗑️ شلت قالب ${t.n} من ملف «${p.name}».` });
      return { shop: { id: p.id, name: p.name }, removed: t.n };
    }
    if (freeArea !== undefined || clearSlots === true) {
      if (clearSlots === true) {
        await ensureElements(p, t);
        t.slots = [];
        t.freeArea = (await analyseTemplate(templateFile(id, t))).freeArea;
      }
      if (freeArea !== undefined) t.freeArea = canvasToTemplate(t, freeArea);
      t.confirmed = false;
      await ensureElements(p, t);
      await writeProfile(p);
      await renderTemplatePreview(p, t);
      if (chat) await pushOutboxNow(chat, previewItem(p, t));
    } else if (confirmed === true) {
      if (!t.freeArea) throw new UserError(`template ${t.n} has no free area yet: set one (freeArea) first`);
      t.confirmed = true;
      if (await ensureElements(p, t)) await renderTemplatePreview(p, t);
      await writeProfile(p);
      if (chat) await pushOutboxNow(chat, { type: "text", text: `✅ ثبتت قالب ${t.n} («${p.name}»)${t.slots?.length ? ` بأماكن النصوص: ${t.slots.map((s) => s.name).join("، ")}` : " بدون نصوص"}. صار جاهز للتصاميم.` });
    } else throw new UserError("give freeArea (to move it), confirmed: true, clearSlots: true or remove: true");
    if (chat) await setCurrentTemplate(chat, id, t.n);
    return { shop: { id: p.id, name: p.name }, template: describeTemplate(t), canvas: templateCanvas(t) };
  });
}

/**
 * A design on a saved template: the files and the page. values {slot name: text}; every number in them as Hassan typed
 * it in sourceText. Returns { html, size, files, template file (the colour-match background) }.
 */
export async function templateDesign({ shop, template, values, sourceText }) {
  if (!isShopId(shop)) throw new UserError("a design on a saved template needs the active shop");
  const p = await getProfile(shop);
  const t = p.templates.find((x) => x.n === Number(template));
  if (!t) throw new UserError(`«${p.name}» has no template ${template} (it has ${p.templates.map((x) => x.n).join(", ") || "none"})`);
  if (!t.confirmed) throw new UserError(`template ${t.n} is not confirmed yet: ask Hassan to confirm its preview first`);
  const vals = parseSlotValues(values);
  for (const [name, v] of Object.entries(vals)) checkDigitsTyped(v, sourceText, [], `slot "${name}"`);
  const c = templateCanvas(t);
  return { profile: p, template: t, size: c.size, canvas: c, file: templateFile(shop, t), values: vals, html: (hasProduct) => templatePage({ canvas: { width: c.width, height: c.height }, box: c.box, hasProduct, slots: t.slots ?? [], values: vals }) };
}

// ---------------------------------------------------------------- logo
/**
 * Save a photo of the set as the shop's logo: transparent if it already was, or if its background is one colour (with a
 * texture, gradient or vignette: src/logo.js).
 * inside "keep" (default): only the background around the logo goes (white text on a badge stays white);
 * "remove": that colour goes inside the logo too (the holes in dark letters).
 */
export function setLogo(id, { photoSet, photo, chat, inside = "keep" }) {
  return serialized(async () => {
    if (!["keep", "remove"].includes(inside)) throw new UserError('inside: "keep" (the background colour stays inside the logo) or "remove"');
    const p = await getProfile(id);
    const src = await photoFromSet(photoSet, photo);
    const dir = dirOf(id);
    const { data, width: w, height: h } = await readRgba(src);
    const n = w * h;
    let clear = 0;
    for (let i = 0; i < n; i++) if (data[i * 4 + 3] < 250) clear++;
    let rgba = data;
    let method = "own";
    let out = { rgba: data, w, h };
    if (clear / n < 0.05) {
      // one background colour around it (a texture, a gradient or a vignette are fine): src/logo.js takes it out, the
      // inside too with "remove", and drops small specks far from the logo (a ✦ in a corner); a busy background stays
      const ring = Math.max(2, Math.round(Math.min(w, h) * 0.02));
      const border = [];
      for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) if (x < ring || y < ring || x >= w - ring || y >= h - ring) border.push(i4(x, y, w));
      const med = [0, 1, 2].map((k) => border.map((i) => data[i + k]).sort((a, b) => a - b)[border.length >> 1]);
      const dist = (i) => Math.max(Math.abs(data[i] - med[0]), Math.abs(data[i + 1] - med[1]), Math.abs(data[i + 2] - med[2]));
      const spread = border.map(dist).sort((a, b) => a - b)[Math.floor(border.length * 0.9)];
      if (spread <= 40) {
        const r = extractLogo(data, w, h, { inside });
        if (!r.rgba) throw new UserError("the logo came out empty: send it as a PNG file");
        out = { rgba: r.rgba, w: r.width, h: r.height, cropped: true };
        method = inside === "remove" ? "keyed-all" : "keyed";
      } else method = "none";
    }
    // crop to the logo itself (plus a small margin); the extraction has cropped already
    let crop = { x: 0, y: 0, w: out.w, h: out.h };
    if (!out.cropped) {
      let x0 = w, y0 = h, x1 = -1, y1 = -1;
      for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) if (rgba[i4(x, y, w) + 3] > 8) [x0, y0, x1, y1] = [Math.min(x0, x), Math.min(y0, y), Math.max(x1, x), Math.max(y1, y)];
      if (x1 < 0) throw new UserError("the logo came out empty: send it as a PNG file");
      const pad = Math.round(Math.max(w, h) * 0.02);
      crop = { x: Math.max(0, x0 - pad), y: Math.max(0, y0 - pad) };
      Object.assign(crop, { w: Math.min(w, x1 + pad + 1) - crop.x, h: Math.min(h, y1 + pad + 1) - crop.y });
    }
    await writeRgbaPng(out.rgba, out.w, out.h, `${logoFile(id)}.tmp.png`, { filter: `crop=${crop.w}:${crop.h}:${crop.x}:${crop.y},format=rgba` });
    await fsp.rename(`${logoFile(id)}.tmp.png`, logoFile(id));
    await fsp.copyFile(src, path.join(dir, `logo-source${path.extname(src).toLowerCase()}`));
    p.logo = { file: "logo.png", width: crop.w, height: crop.h, transparent: method !== "none", method, addedAt: new Date().toISOString() };
    await writeProfile(p);
    // the logo on a dark and a light background, so Hassan sees the transparency
    const html = `<html dir="rtl"><head><style>body{width:1080px;height:1080px;margin:0;display:flex}
.half{width:540px;height:1080px;display:flex;align-items:center;justify-content:center}
.half img{width:440px;height:440px;object-fit:contain}</style></head><body>
<div class="half" style="background:#1d1612"><img src="logo.png"></div><div class="half" style="background:#f4efe6"><img src="logo.png"></div></body></html>`;
    const tmp = await fsp.mkdtemp(path.join(os.tmpdir(), "logo-preview-"));
    try {
      await renderDesign({ html, size: "square", files: { "logo.png": logoFile(id) } }, tmp);
      await fsp.copyFile(path.join(tmp, "design.png"), path.join(dir, "logo.preview.png"));
    } finally {
      await fsp.rm(tmp, { recursive: true, force: true });
    }
    if (chat) {
      await pushOutboxNow(chat, {
        type: "image",
        path: `/profiles/${id}/logo/preview`,
        caption:
          method === "none"
            ? `شعار «${p.name}» انحفظ، بس خلفيته مو لون وحد فما كدرت أخليها شفافة. إذا عندك نسخة PNG شفافة دزها كملف.`
            : method === "keyed"
              ? `شعار «${p.name}» انحفظ بخلفية شفافة: هذا شكله على الغامق والفاتح. إذا بقى أبيض داخل الحروف وتريده يروح، كلي «شيل الأبيض من جوه».`
              : `شعار «${p.name}» انحفظ بخلفية شفافة، وشلت لون الخلفية من جوه الشعار هم.`,
      });
    }
    return { shop: { id: p.id, name: p.name }, logo: p.logo };
  });
}
const i4 = (x, y, w) => (y * w + x) * 4;

// ---------------------------------------------------------------- sessions and the outbox
const sessionFile = (chat) => {
  if (typeof chat !== "string" || !/^[\w-]{1,48}$/.test(chat)) throw new UserError("chat: the chat key, e.g. tg-123");
  return path.join(config.sessionsDir, `${chat}.json`);
};
async function readSession(chat) {
  try {
    return { shop: null, noShop: false, outbox: [], ...JSON.parse(await fsp.readFile(sessionFile(chat), "utf8")) };
  } catch {
    return { shop: null, noShop: false, outbox: [] };
  }
}
async function writeSession(chat, s) {
  await fsp.mkdir(config.sessionsDir, { recursive: true });
  s.updatedAt = new Date().toISOString();
  const f = sessionFile(chat);
  await fsp.writeFile(`${f}.tmp`, JSON.stringify(s, null, 2));
  await fsp.rename(`${f}.tmp`, f);
}
async function pushOutboxNow(chat, item) {
  const s = await readSession(chat);
  s.outbox = [...s.outbox, item].slice(-10);
  await writeSession(chat, s);
}
export const pushOutbox = (chat, item) => serialized(() => pushOutboxNow(chat, item));
/** The outbox's messages, emptied (n8n sends them after the agent's turn). */
export const takeOutbox = (chat) =>
  serialized(async () => {
    const s = await readSession(chat);
    const items = s.outbox;
    if (items.length) {
      s.outbox = [];
      await writeSession(chat, s);
    }
    return items;
  });

export const SWITCH_MOVE_MS = 2 * 60 * 1000; // photos sent this shortly before a shop switch belong to the new shop
const setOf = (chat, shop) => (shop ? `${chat}-${shop}` : chat);

/**
 * Make a shop active ("none" = بدون محل, null = no choice). Photos sent in the last 2 minutes without a shop (before
 * Hassan said which shop they are for) move along; another shop's photos never move.
 */
export const setShop = (chat, shop) =>
  serialized(async () => {
    const s = await readSession(chat);
    const before = setOf(chat, s.shop);
    const fromNoShop = !s.shop;
    if (shop === "none") Object.assign(s, { shop: null, noShop: true });
    else if (shop === null) Object.assign(s, { shop: null, noShop: false });
    else {
      await getProfile(shop);
      Object.assign(s, { shop, noShop: false });
    }
    if (setOf(chat, s.shop) !== before) s.template = null;
    const moved = fromNoShop && s.shop ? await movePhotos(before, setOf(chat, s.shop), { sinceMs: SWITCH_MOVE_MS }) : [];
    if (moved.length) {
      // what Hassan wrote with and after those photos belongs to the shop now too
      const since = Math.min(...moved);
      const log = s.messages?.[before] ?? [];
      s.messages = { ...s.messages, [setOf(chat, s.shop)]: [...(s.messages?.[setOf(chat, s.shop)] ?? []), ...log.filter((m) => m.id >= since)].sort((a, b) => a.id - b.id), [before]: log.filter((m) => m.id < since) };
    }
    await writeSession(chat, s);
    return { ...(await sessionView(chat)), movedPhotos: moved.length };
  });

const LOG_KEEP = 60; // messages per photo set
const LOG_MS = 24 * 3600 * 1000; // as long as a photo set lives

/**
 * Note one of Hassan's messages (its Telegram number and text, or a photo's caption) in the active shop's log, then
 * return the session. The log is what "every number exactly as Hassan typed it" is checked against.
 */
export const logMessage = (chat, { id, text }) =>
  serialized(async () => {
    const t = typeof text === "string" ? text.normalize("NFC").trim() : "";
    if (t && Number.isFinite(id)) {
      const s = await readSession(chat);
      const key = setOf(chat, s.shop);
      const now = Date.now();
      const log = (s.messages?.[key] ?? []).filter((m) => now - Date.parse(m.at) < LOG_MS && m.id !== id);
      log.push({ id, text: t.slice(0, 2000), at: new Date(now).toISOString() });
      s.messages = { ...s.messages, [key]: log.sort((a, b) => a.id - b.id).slice(-LOG_KEEP) };
      await writeSession(chat, s);
    }
    return sessionView(chat);
  });

/**
 * Everything Hassan typed in this photo set's conversation from message `sinceId` on (the product photo's own
 * message, its caption, and every message after it), plus `current` (the message being answered).
 */
export async function typedSince(photoSet, sinceId, current = "") {
  const shop = /-(s\d{1,4})$/.exec(photoSet ?? "")?.[1];
  const chat = shop ? photoSet.slice(0, -(shop.length + 1)) : photoSet;
  if (!chat || !/^[\w-]{1,48}$/.test(chat) || !Number.isFinite(sinceId)) return current;
  const s = await readSession(chat);
  return [...(s.messages?.[photoSet] ?? []).filter((m) => m.id >= sinceId).map((m) => m.text), current].join("\n");
}

const show = (v) => (v === null || v === undefined ? "? (not given yet: ask once, then save it)" : v === "" ? "none (don't show it, don't ask)" : v);

/** What the agent reads about shops in every message. last: the chat's last built post here ({id, version, summary}). */
export function brief(profile, noShop, shops, last = null) {
  const others = shops.filter((s) => s.id !== profile?.id).map((s) => `${s.id} «${s.name}»${s.type ? ` (${s.type})` : ""}`);
  if (!profile) {
    if (noShop) return `[Working without a shop («بدون محل»): no profile, so ask for contact details as before. Shops: ${others.join(", ") || "none yet"}.]`;
    if (!shops.length) return "[No shop profiles yet. Hassan can create one by telling you the shop's name and details (save_profile). Designs need a shop, or Hassan says «بدون محل».]";
    return `[No shop is active. Shops: ${others.join(", ")}. Before any design ask Hassan which shop (then use_shop), or he says «بدون محل».]`;
  }
  const c = profile.contact;
  const templates = profile.templates.map((t) => {
    const cv = templateCanvas(t);
    const slots = t.slots?.length ? `slots ${t.slots.map((s) => `«${s.name}» (${s.place})`).join(", ")}` : "no text slots";
    const els = canvasElements(t).map((e) => `${e.n} ${e.kind === "frame" ? "frame, empty inside" : "element"} ${e.where}`).join("; ");
    const status = t.confirmed
      ? `confirmed: design on it with design_template (template ${t.n}), filling the slots by name`
      : `NOT confirmed yet: elements ${els || "none"}; Hassan names the text places (set_slots) or confirms it as it is`;
    return `template ${t.n}${t.caption ? ` «${t.caption}»` : ""} ${t.width}x${t.height} (${cv.size}${cv.exact ? "" : ", not an exact shape: tell Hassan what gets cropped"}): ${slots}; ${status}`;
  });
  return [
    `[Active shop: «${profile.name}» (${profile.id}${profile.type ? `, ${profile.type}` : ""}).`,
    `Contact: phone ${show(c.phone)} · WhatsApp ${show(c.whatsapp)} · Instagram ${show(c.instagram)} · address ${show(c.address)}.`,
    `Colours: ${profile.colors.join(", ") || "none saved"}. Default reel: ${profile.reelSeconds ? `${profile.reelSeconds} s` : "not saved"}.`,
    `Notes (always follow them): ${profile.notes.join(" | ") || "none"}.`,
    `Hashtags: ${profile.hashtags.join(" ") || "none saved"}.`,
    `Logo: ${profile.logo ? `logo.png${profile.logo.transparent ? " (transparent)" : " (not transparent)"}` : "none"}.`,
    `Templates: ${templates.join(" · ") || "none"}.`,
    ...(builderOn(profile)
      ? [
          `Post builder: ON. Build a product post with post_new and change it with post_edit (read the post-builder skill first; never HTML, and not design_post for a product post).`,
          `Brand: ${profile.brand ? "saved" : "default look"}${profile.brand?.sizeLabel || profile.brand?.sizes?.length ? `; size box default: label ${profile.brand.sizeLabel ?? "none"}, sizes ${profile.brand.sizes?.join("/") || "none"} (used when Hassan names none)` : ""}.`,
          `Saved backgrounds: ${(profile.backgrounds ?? []).map((b) => `«${b.name}»`).join(" · ") || "none"}.`,
          ...(last ? [`Last post ${last.id} (version ${last.version}): ${last.summary}. «كبر السعر», «نزل البادج», «رجعها» and the like change it with post_edit.`] : []),
        ]
      : [`Post builder: off. Design with design_post and design_template as before.`]),
    `Other shops: ${others.join(", ") || "none"}.]`,
  ].join("\n");
}

/** The chat's session for n8n: the active shop, its photo set and memory key, the shops list, the agent's brief. */
export async function sessionView(chat) {
  const s = await readSession(chat);
  let profile = null;
  if (s.shop) profile = await getProfile(s.shop).catch(() => null);
  const shops = await listProfiles();
  const photoSet = setOf(chat, profile?.id);
  // the template the chat is working on (or the shop's only one): its preview goes to the agent as an image
  const tpl = profile ? (profile.templates.find((t) => t.n === s.template) ?? (profile.templates.length === 1 ? profile.templates[0] : null)) : null;
  const agentJpg = tpl && path.join(dirOf(profile.id), "templates", `${tpl.n}.agent.jpg`);
  const templateImage = agentJpg && fs.existsSync(agentJpg) ? `data:image/jpeg;base64,${(await fsp.readFile(agentJpg)).toString("base64")}` : null;
  return {
    chat,
    shop: profile ? { id: profile.id, name: profile.name, type: profile.type } : null,
    noShop: !profile && s.noShop,
    // what a design request carries: the shop id, "none" (بدون محل) or "" (no shop chosen: designs are refused)
    designShop: profile ? profile.id : s.noShop ? "none" : "",
    photoSet,
    memoryKey: photoSet,
    shops,
    profile,
    template: tpl && templateImage ? { n: tpl.n, confirmed: tpl.confirmed, slots: (tpl.slots ?? []).map((x) => x.name), image: templateImage } : null,
    pending: s.outbox.length,
    postBuilder: builderOn(profile),
    lastPost: profile ? (s.posts?.[photoSet] ?? null) : null,
    brief: brief(profile, s.noShop, shops, profile ? (s.posts?.[photoSet] ?? null) : null),
  };
}

// ---------------------------------------------------------------- the post builder: brand, saved backgrounds, last post
/** A shop's brand for post pieces (checked by src/pieces/brand.js); null removes it (the default look). */
export function setBrand(id, brand) {
  return serialized(async () => {
    const p = await getProfile(id);
    if (brand === null) delete p.brand;
    else {
      if (!brand || typeof brand !== "object" || Array.isArray(brand)) throw new UserError("brand: an object of colours, fonts and price settings");
      brandOf({ brand });
      p.brand = brand;
    }
    await writeProfile(p);
    return p;
  });
}

export const MAX_BACKGROUNDS = 12;
export const backgroundFile = (id, b) => path.join(dirOf(id), "backgrounds", b.file);

/**
 * Save one of the set's photos as a named background of the shop («احفظها خلفية باسم …»): the name as Hassan wrote it
 * (it must appear in his message), the photo as a JPEG (long side at most 2160 px), and what is drawn on it (a logo, a
 * tag: found the way a template's elements are) so pieces keep clear of it. Saving under a used name replaces it.
 */
export function addBackground(id, { photoSet, photo, name, sourceText, chat }) {
  return serialized(async () => {
    const p = await getProfile(id);
    const nm = norm(String(name ?? ""));
    if (!nm || nm.length > 30) throw new UserError("name: the background's name in Hassan's words, 1-30 characters", { ar: "⚠️ شنو اسم الخلفية؟" });
    if (!norm(String(sourceText ?? "")).includes(nm)) throw new UserError(`name «${nm}» is not written like that in Hassan's message: copy his words`, { ar: "⚠️ اكتب اسم الخلفية برسالتك مثل ما تريده ينحفظ." });
    const src = await photoFromSet(photoSet, photo);
    const list = p.backgrounds ?? [];
    const old = list.find((b) => b.name === nm);
    if (!old && list.length >= MAX_BACKGROUNDS) throw new UserError(`at most ${MAX_BACKGROUNDS} saved backgrounds`, { ar: `⚠️ عندك ${MAX_BACKGROUNDS} خلفيات محفوظة. امسح وحدة أول.` });
    const n = old?.n ?? Math.max(0, ...list.map((b) => b.n)) + 1;
    const dir = path.join(dirOf(id), "backgrounds");
    await fsp.mkdir(dir, { recursive: true });
    const file = `${n}.jpg`;
    const prepared = await prepareBackground(src, path.join(dir, file));
    const entry = { n, name: nm, file, ...prepared, addedAt: new Date().toISOString() };
    p.backgrounds = [...list.filter((b) => b.name !== nm), entry].sort((a, b) => a.n - b.n);
    await writeProfile(p);
    if (chat) await pushOutboxNow(chat, { type: "text", text: `✅ حفظت الخلفية «${nm}»${entry.elements.length ? `، وبيها ${entry.elements.length} أشياء مرسومة، القطع تبقى بعيدة عنها` : ""}.` });
    return entry;
  });
}

/**
 * A photo as a background file (JPEG, long side at most 2160 px) at dest, and what is printed on it (a logo, a tag:
 * found the way a template's elements are) so pieces keep clear of it: { width, height, elements: [{n, box}] }.
 */
export async function prepareBackground(src, dest) {
  await ffmpeg(["-i", src, "-vf", "scale='min(2160,iw)':'min(2160,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2,format=yuvj420p", "-q:v", "3", "-frames:v", "1", `${dest}.tmp.jpg`], { low: false });
  await fsp.rename(`${dest}.tmp.jpg`, dest);
  const { video } = await probe(dest);
  const { elements } = await analyseTemplate(dest);
  return { width: video.width, height: video.height, elements: elements.map((e) => ({ n: e.n, box: e.box })) };
}

/** Remove a saved background by name. */
export function removeBackground(id, name) {
  return serialized(async () => {
    const p = await getProfile(id);
    const nm = norm(String(name ?? ""));
    const b = (p.backgrounds ?? []).find((x) => x.name === nm);
    if (!b) throw new UserError(`«${p.name}» has no background «${nm}»`, { ar: `⚠️ ماكو خلفية محفوظة باسم «${nm}».` });
    p.backgrounds = p.backgrounds.filter((x) => x !== b);
    await writeProfile(p);
    await fsp.rm(backgroundFile(id, b), { force: true });
    return { removed: nm };
  });
}

/**
 * The post builder's switch for a shop (profile.postBuilder; off unless set): on = the agent builds product posts from
 * pieces (post_new / post_edit), off = the classic design tools as before. The shop's brand and saved backgrounds stay.
 */
export const builderOn = (profile) => Boolean(config.postBuilder && profile?.postBuilder === true);
export function setPostBuilder(id, on) {
  return serialized(async () => {
    if (!config.postBuilder) throw new UserError("the post builder is switched off on this server (POST_BUILDER=off)", { ar: "⚠️ بوستات القطع مطفية من السيرفر هسه." });
    const p = await getProfile(id);
    p.postBuilder = Boolean(on);
    await writeProfile(p);
    return p;
  });
}
/** The chat's active shop's switch («/classic» and «/builder»): { shop, on, ar } with the Arabic line for Hassan. */
export async function setChatPostBuilder(chat, on) {
  const s = await readSession(chat);
  if (!s.shop) throw new UserError("no shop is active", { ar: "⚠️ اختار المحل أول (شغلي على ...)، وبعدها غير الطريقة." });
  const p = await setPostBuilder(s.shop, on);
  return { shop: { id: p.id, name: p.name }, on: Boolean(on), ar: on ? `✅ «${p.name}» هسه يشتغل بالطريقة الجديدة: بوستات من قطع جاهزة.` : `✅ رجعت «${p.name}» للطريقة القديمة بالتصميم.` };
}

/** The chat's last post for this photo set: { id, version, summary } (summary: its layers, for the agent), or null. */
export const lastPost = async (chat, photoSet) => (await readSession(chat)).posts?.[photoSet] ?? null;
/** «ابدأ من جديد» (photos cleared): the next edit must not reach a post of the old product. */
export const clearLastPost = async (photoSet) => {
  const shop = /-(s\d{1,4})$/.exec(photoSet ?? "")?.[1];
  const chat = shop ? photoSet.slice(0, -(shop.length + 1)) : photoSet;
  if (!/^[\w-]{1,48}$/.test(chat ?? "") || !(await readSession(chat)).posts?.[photoSet]) return;
  await setLastPost(chat, photoSet, null);
};
export const setLastPost = (chat, photoSet, post) =>
  serialized(async () => {
    const s = await readSession(chat);
    s.posts = { ...(s.posts ?? {}), [photoSet]: post };
    await writeSession(chat, s);
  });

// ---------------------------------------------------------------- designs: the shop's files and the caption check
/**
 * The shop files a design's HTML uses (logo.png, template-N.jpg): { files: {name: path}, templates: [paths], profile }.
 * shop: undefined (an API call without a shop: no shop files), "" (no shop chosen: refused), "none" or an id.
 */
export async function designShopFiles(shop, html) {
  if (shop === "") throw new UserError("no shop is active: ask Hassan which shop this design is for (use_shop), or he says «بدون محل»");
  const usesLogo = /logo\.png/.test(html);
  const tpl = [...new Set([...html.matchAll(/template-(\d+)\.jpg/g)].map((m) => Number(m[1])))];
  if (shop === undefined || shop === "none") {
    if (usesLogo || tpl.length) throw new UserError(`the html uses ${usesLogo ? "logo.png" : `template-${tpl[0]}.jpg`}, which needs an active shop`);
    return { files: {}, templates: [], profile: null };
  }
  const p = await getProfile(shop);
  const files = {};
  if (usesLogo) {
    if (!p.logo || !fs.existsSync(logoFile(shop))) throw new UserError(`«${p.name}» has no logo yet: Hassan can send it as a file with a caption`);
    files["logo.png"] = logoFile(shop);
  }
  // on a saved template all text goes in its slots: no free-form page on it
  if (tpl.length) throw new UserError(`template ${tpl[0]} is a saved template: design on it with design_template, filling its slots by name (all text on a template goes in its slots; for new text Hassan adds a slot)`);
  return { files, templates: [], profile: p };
}

/**
 * An Instagram caption: length, hashtags, every phone number and @handle exactly as in the shop's profile, and (when
 * Hassan's message is given) every other number exactly as he typed it there or in the design's slot values
 * (sameNumber, the post builder: ٧٥٠٠, 7500 and 7,500 count as one number).
 */
export function checkCaption(caption, profile, { sourceText, allowed = [], sameNumber = false } = {}) {
  if (typeof caption !== "string" || !caption.trim()) throw new UserError("caption: the Instagram caption text");
  const c = caption.trim();
  if (c.length > 2200) throw new UserError("caption: at most 2200 characters (Instagram's limit)");
  const tags = c.match(/#[\p{L}\p{N}_]+/gu) || [];
  if (tags.length > 10) throw new UserError(`caption: at most 10 hashtags (it has ${tags.length})`);
  const phones = profile ? [profile.contact.phone, profile.contact.whatsapp].filter(Boolean).map(digitsOf) : [];
  const handle = profile?.contact.instagram ? handleOf(profile.contact.instagram) : null;
  const bad = [
    ...phoneRuns(c, { strict: true }).filter((d) => !phones.includes(d)).map((d) => `phone ${d}`),
    ...[...c.matchAll(/(?<![\w.@])@([A-Za-z0-9._]{2,30})/g)].map((m) => m[1].toLowerCase()).filter((h) => h !== handle).map((h) => `@${h}`),
  ];
  if (bad.length) {
    throw new UserError(
      profile
        ? `caption: ${bad.join(", ")} not in «${profile.name}»'s profile (phone ${profile.contact.phone || "none"}, WhatsApp ${profile.contact.whatsapp || "none"}, Instagram ${profile.contact.instagram || "none"}). Use the profile's contact exactly, or leave it out.`
        : `caption: ${bad.join(", ")}: without a shop profile a caption carries no phone number or handle`,
    );
  }
  if (sourceText !== undefined) {
    const contact = profile ? [profile.contact.phone, profile.contact.whatsapp].filter(Boolean) : [];
    checkDigitsTyped(c.replace(/#[\p{L}\p{N}_]+/gu, ""), sourceText, [...contact, ...allowed], "caption", { sameNumber });
  }
  return c;
}
