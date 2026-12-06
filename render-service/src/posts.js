// Layered posts (the post builder). A post is data: the product photo, a background (a code background or one the shop
// saved), an optional frame and piece layers ({id, piece, spot, size, ...}, one per kind: price, size, badge, logo).
// Code lays it out (src/pieces/layout.js) and renders it (Chrome, like designs); the agent only picks pieces, spots and
// sizes. Every version is kept (vN.json + vN.png in data/posts/<id>/), so «رجعها» goes back. An edit changes one layer:
// the product stays where the first layout put it (locked) unless the edit is the product's own, and an edit that
// would change any other layer is refused with an Arabic line instead.
// Numbers in pieces and in the caption: what Hassan typed for this product (his messages since its photo, as for
// templates), where ٧٥٠٠, 7500 and 7,500 are one number (the brand shows them in its own digits anyway). A custom
// badge's words: from his current message.
// The finished picture reaches Hassan through the chat's outbox (a file, then the caption as a message), which n8n sends
// after the agent's reply. A shop builds posts this way only while its switch is on (profiles.builderOn); «/classic»
// turns it off and the agent designs with design_post as before.
import crypto from "node:crypto";
import fs from "node:fs";
import fsp from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { config } from "./config.js";
import { UserError } from "./template.js";
import { matchCutoutFile, readRgba } from "./adjust.js";
import { cutout } from "./cutout.js";
import { renderDesign, SIZES } from "./design.js";
import { photoOrder, setPhotoFiles } from "./auto/photosets.js";
import { backgroundFile, builderOn, checkCaption, getProfile, isShopId, logoFile, norm, prepareBackground, pushOutbox, setLastPost, typedSince } from "./profiles.js";
import { checkDigitsTyped } from "./slots.js";
import { brandOf, sizeDefaults } from "./pieces/brand.js";
import { CATALOG, checkPieceLayer, sizesOf, SPOTS } from "./pieces/catalog.js";
import { contentBox, layout, maskFromAlpha, productTouches, sideOf, SPOT_AR } from "./pieces/layout.js";
import { postPage } from "./pieces/page.js";
import { drawPiece } from "./pieces/render.js";

export const POST_ID = /^p\d{8}-\d{6}-[0-9a-f]{6}$/;
export const BACKGROUNDS = Object.keys(CATALOG).filter((k) => CATALOG[k].kind === "background");
export const FRAMES = Object.keys(CATALOG).filter((k) => CATALOG[k].kind === "frame");
export const LAYERS = ["price", "size", "badge", "logo", "frame", "background", "product"];
export const ACTIONS = ["bigger", "smaller", "move", "remove", "add", "replace", "value", "style", "caption", "undo", "resize"];
export const CREATE_FIELDS = ["chat", "photoSet", "shop", "photo", "size", "background", "frame", "pieces", "caption", "sourceText"];
export const EDIT_FIELDS = ["chat", "photoSet", "shop", "sourceText", "layer", "action", "spot", "direction", "piece", "size", "value", "label", "text", "style", "background", "caption", "canvas"];
const PIECE_KINDS = ["price", "size", "badge", "logo"];
const NO_PRODUCT = 0.01;
const PRODUCT_STEP = 0.1; // «كبر المنتج» / «صغر المنتج»: 10% at a time
const SIZE_AR = { post: "بوست", square: "مربع", story: "ستوري" };
const VERB_AR = { bigger: "كبرت", smaller: "صغرت", move: "حركت", remove: "شلت", add: "ضفت", replace: "بدلت", value: "غيرت قيمة", style: "غيرت شكل" };
const LAYER_AR = { price: "السعر", size: "المقاس", badge: "البادج", logo: "الشعار", frame: "الإطار", background: "الخلفية", product: "المنتج" };

export function newPostId() {
  const d = new Date().toISOString().replace(/[-:T]/g, "").slice(0, 14);
  return `p${d.slice(0, 8)}-${d.slice(8)}-${crypto.randomBytes(3).toString("hex")}`;
}
export const postDir = (id) => {
  if (!POST_ID.test(String(id))) throw new UserError("post: a post id like p20261024-120000-ab12cd");
  return path.join(config.postsDir, id);
};
const readJson = async (f) => JSON.parse(await fsp.readFile(f, "utf8"));
const writeJson = async (f, v) => {
  await fsp.writeFile(`${f}.tmp`, JSON.stringify(v, null, 2));
  await fsp.rename(`${f}.tmp`, f);
};
export async function getPost(id) {
  const f = path.join(postDir(id), "post.json");
  if (!fs.existsSync(f)) throw new UserError(`post ${id} not found (or cleaned up after ${config.postsTtlDays} days)`, { ar: "⚠️ هذا البوست ما موجود بعد. سوي واحد جديد." });
  return readJson(f);
}
export const imageFile = (id, version) => path.join(postDir(id), `v${version}.png`);
const canvasOf = (size) => ({ w: SIZES[size][0], h: SIZES[size][1] });

/** The post builder runs only while the server allows it and the shop's switch is on. */
function assertBuilder(profile) {
  if (!config.postBuilder) throw new UserError("the post builder is switched off on this server", { ar: "⚠️ بوستات القطع مطفية من السيرفر هسه. صمم بالطريقة القديمة." });
  if (!builderOn(profile)) throw new UserError(`the post builder is off for «${profile.name}»: design with design_post`, { ar: "⚠️ بوستات القطع مطفية لهذا المحل. نصمم بالطريقة القديمة، أو اكتب «الطريقة الجديدة» لتشغيلها." });
}

/** Hassan's word «ستوري» in his message makes a story, whatever size was asked. */
export const wantsStory = (text) => /ستوري|ستورى|\bstory\b/i.test(norm(text ?? ""));

/** A shop's own background when it has one (the newest saved), else navy. */
export const defaultBackground = (profile) => {
  const saved = [...(profile.backgrounds ?? [])].sort((a, b) => String(b.addedAt).localeCompare(String(a.addedAt)))[0];
  return saved ? { saved: saved.name } : { id: "bg.navy" };
};

/**
 * What a post's background is: "" -> the shop's own (default), "bg.navy" ..., "saved:<name>", or "photo:<N>" (a photo
 * Hassan sent for this post: copied into the post, with what is printed on it found like a saved one's).
 * { id } | { saved } | { photo, width, height, elements }
 */
async function resolveBackground(v, profile, { dir, files, empty = defaultBackground }) {
  const s = String(v ?? "").trim();
  if (!s && empty) return empty(profile);
  const ph = /^photo:(\d{1,2})$/.exec(s);
  if (!ph) return checkBackground(s, profile);
  const src = files[Number(ph[1]) - 1];
  if (!src) throw new UserError(`background photo:${ph[1]}: a photo number of the set (it has ${files.length})`, { ar: "⚠️ ما لكيت صورة الخلفية. دزها مرة ثانية." });
  const file = `bg-${crypto.createHash("sha256").update(await fsp.readFile(src)).digest("hex").slice(0, 12)}.jpg`;
  const out = path.join(dir, file);
  const prepared = fs.existsSync(`${out}.json`) ? JSON.parse(await fsp.readFile(`${out}.json`, "utf8")) : await prepareBackground(src, out);
  await fsp.writeFile(`${out}.json`, JSON.stringify(prepared));
  return { photo: file, ...prepared };
}

/** "bg.navy" or "saved:<name>" -> { id } | { saved: name } */
function checkBackground(v, profile) {
  const s = String(v ?? "").trim();
  if (BACKGROUNDS.includes(s)) return { id: s };
  const m = /^saved:(.+)$/.exec(s);
  if (m) {
    const name = norm(m[1]);
    if (!(profile.backgrounds ?? []).some((b) => b.name === name)) throw new UserError(`no saved background «${name}» (saved: ${(profile.backgrounds ?? []).map((b) => b.name).join(", ") || "none"})`, { ar: `⚠️ ماكو خلفية محفوظة باسم «${name}».` });
    return { saved: name };
  }
  throw new UserError(`background: ${BACKGROUNDS.join(", ")}, saved:<name> for a background the shop saved, or photo:<N> for a background photo Hassan sent`);
}
const checkFrame = (v) => {
  const s = String(v ?? "").trim();
  if (!s || s === "none") return null;
  if (!FRAMES.includes(s)) throw new UserError(`frame: ${FRAMES.join(", ")} or none`);
  return s;
};

/** A size box that names no label or sizes gets the shop's own (brand.sizeLabel, brand.sizes). */
function withSizeDefaults(p, profile) {
  if (p?.piece !== "size.box") return p;
  const d = sizeDefaults(brandOf(profile));
  return { ...p, label: p.label || d.label || undefined, value: p.value || d.value || undefined };
}

/** The piece layers, checked: one per kind; a logo only when the shop has one. */
function checkLayers(pieces, profile) {
  if (!Array.isArray(pieces) || pieces.length > 4) throw new UserError("pieces: a list of at most 4 pieces (one price, size, badge and logo), each {piece, spot, size, value / label / text, style}");
  const layers = pieces.map((p) => checkPieceLayer({ ...withSizeDefaults(p, profile), id: undefined }));
  const kinds = layers.map((l) => l.id);
  const twice = kinds.find((k, i) => kinds.indexOf(k) !== i);
  if (twice) throw new UserError(`one ${twice} per post`, { ar: `⚠️ بالبوست ${LAYER_AR[twice]} واحد بس.` });
  if (kinds.includes("logo") && !profile.logo) throw new UserError(`«${profile.name}» has no logo yet`, { ar: `⚠️ «${profile.name}» ما عنده شعار محفوظ بعد. دزه كملف وكلي «شعار المحل».` });
  return layers;
}

/**
 * Numbers as Hassan typed them for this product (٧٥٠٠ = 7500); a custom badge's words in his current message. The
 * shop's own default sizes (its profile's data, not something to type again) are not checked.
 */
function guard(layers, typed, current, profile) {
  const own = sizeDefaults(brandOf(profile)).value;
  for (const l of layers) {
    for (const f of ["value", "label", "text"]) if (l[f] !== undefined && !(l.piece === "size.box" && f === "value" && l[f] === own)) checkDigitsTyped(l[f], typed, [], `${l.piece} ${f}`, { sameNumber: true });
    if (l.piece === "badge.custom" && !norm(current ?? "").includes(norm(l.text))) {
      throw new UserError(`badge.custom: «${l.text}» is not in Hassan's current message; a custom badge shows his own words`, { ar: "⚠️ اكتب نص البادج برسالتك مثل ما تريده يطلع." });
    }
  }
}
const valuesOf = (layers) => layers.flatMap((l) => [l.value, l.label, l.text].filter(Boolean));

/** A short description of the layers, for the agent's brief. */
export function summaryOf(state) {
  const parts = state.layers.map((l) => `${l.id} ${l.piece} ${l.spot} ${l.size}${l.style ? ` ${l.style}` : ""}${l.value ? ` (${l.value})` : ""}${l.text ? ` («${l.text}»)` : ""}`);
  return [`${state.size}`, ...parts, `background ${bgName(state.background)}`, `frame ${state.frame ?? "none"}`].join("; ");
}
const bgName = (bg) => bg.id ?? (bg.photo ? "photo" : `saved:${bg.saved}`);

/** A saved background's drawn elements on a canvas (the photo cover-fits it). */
export function coverRects(bg, canvas) {
  const s = Math.max(canvas.w / bg.width, canvas.h / bg.height);
  const ox = (bg.width * s - canvas.w) / 2;
  const oy = (bg.height * s - canvas.h) / 2;
  return (bg.elements ?? [])
    .map(({ box }) => {
      const x0 = Math.max(0, box.x * s - ox);
      const y0 = Math.max(0, box.y * s - oy);
      const x1 = Math.min(canvas.w, (box.x + box.w) * s - ox);
      const y1 = Math.min(canvas.h, (box.y + box.h) * s - oy);
      return x1 - x0 > 0 && y1 - y0 > 0 ? { x: Math.round(x0), y: Math.round(y0), w: Math.round(x1 - x0), h: Math.round(y1 - y0) } : null;
    })
    .filter(Boolean);
}

/** The product box scaled about its centre until the whole of it fits inside the content box (never cropped, stories too). */
export function fitInside(box, C) {
  const cx = box.x + box.w / 2;
  const cy = box.y + box.h / 2;
  const k = Math.min(1, (cx - C.x) / (box.w / 2), (C.x + C.w - cx) / (box.w / 2), (cy - C.y) / (box.h / 2), (C.y + C.h - cy) / (box.h / 2));
  if (k >= 1) return box;
  const w = Math.floor(box.w * k);
  const h = Math.floor(box.h * k);
  return { x: Math.round(cx - w / 2), y: Math.round(cy - h / 2), w, h };
}

/** The product's cut-out (made once, kept in the post's folder) and its shape. */
async function productOf(state) {
  const c = await cutout(path.join(postDir(state.id), state.photo.file));
  if (c.coverage < NO_PRODUCT) throw new UserError("no product found in the photo", { ar: "⚠️ ما لكيت منتج بالصورة. دز صورة المنتج على خلفية سادة." });
  const cut = await readRgba(c.file);
  return { file: c.file, mask: maskFromAlpha(cut.data, cut.width, cut.height) };
}

/** Save a state as the next version with its PNG; the chat's last post points at it. */
async function commit(state, { change, png, stack }) {
  const dir = postDir(state.id);
  const version = state.version + 1;
  await fsp.copyFile(png, path.join(dir, `v${version}.png`));
  const at = new Date().toISOString();
  const next = { ...state, version, stack: stack ?? [...(state.stack ?? []), version], history: [...state.history, { version, change, at }], updatedAt: at };
  await writeJson(path.join(dir, `v${version}.json`), next);
  await writeJson(path.join(dir, "post.json"), next);
  await setLastPost(state.chat, state.photoSet, { id: state.id, version, summary: summaryOf(next) });
  return next;
}

/**
 * Lay out and render a state as its next version. product: the product box to keep (edits: the current one, or a
 * new one for the product's own edits); null for a new post, which the layout places (leaving room to grow).
 */
async function renderVersion(state, { change, product, stack }) {
  const profile = await getProfile(state.shop);
  const b = brandOf(profile);
  const dir = postDir(state.id);
  const canvas = canvasOf(state.size);
  const prod = await productOf(state);
  let bgFile = null;
  let obstacles = [];
  if (state.background.photo) {
    bgFile = path.join(dir, state.background.photo);
    obstacles = coverRects(state.background, canvas);
  } else if (state.background.saved) {
    const entry = (profile.backgrounds ?? []).find((x) => x.name === state.background.saved);
    if (!entry) throw new UserError(`the saved background «${state.background.saved}» was removed`, { ar: `⚠️ الخلفية «${state.background.saved}» انمسحت. اختار خلفية ثانية.` });
    bgFile = backgroundFile(state.shop, entry);
    obstacles = coverRects(entry, canvas);
  }
  let n = 0;
  const logo = profile.logo ? { w: profile.logo.width, h: profile.logo.height } : null;
  const draw = (l) => drawPiece(l, b, { uid: (p) => `${p}${++n}`, side: sideOf(l.spot), logo });
  // a frame added later can make the content box smaller than the kept product: then the product shrinks to fit it
  const locked = product ? fitInside(product, contentBox(canvas, state.frame)) : null;
  const lay = layout({ canvas, frame: state.frame, layers: state.layers, draw, mask: prod.mask, obstacles, locked });
  const layers = state.layers.map((l) => ({ ...l, size: lay.sizes[l.id] }));
  const pieces = layers.map((l) => ({ layer: l, drawn: draw(l), rect: lay.placed[l.id] }));
  // on a photo background the cut-out is gently colour-matched to it, as in designs; code backgrounds leave it as it is
  let cutFile = prod.file;
  if (bgFile) {
    const out = path.join(dir, "cutout.matched.png");
    const m = await matchCutoutFile(prod.file, bgFile, out).catch(() => ({ applied: false }));
    if (m.applied) cutFile = out;
  }
  const page = postPage({ canvas, background: state.background.id, backgroundFile: bgFile, frame: state.frame, product: { box: lay.product }, pieces }, b);
  const work = await fsp.mkdtemp(path.join(os.tmpdir(), "post-"));
  try {
    const r = await renderDesign({ html: page.html, size: state.size, files: profile.logo ? { "logo.png": logoFile(state.shop) } : {}, cutouts: { 1: cutFile }, assets: page.assets, fonts: page.fonts }, work);
    const placedProduct = { box: lay.product, scale: lay.scale ?? state.product?.scale ?? null, room: lay.room ?? state.product?.room ?? null };
    const next = await commit({ ...state, layers, product: placedProduct, placed: lay.placed }, { change, png: path.join(work, "design.png"), stack });
    console.log(`post ${state.id} v${next.version}: ${change}; ${r.ms} ms`);
    return { state: next, shrunk: lay.shrunk ?? [], renderMs: r.ms, refit: locked !== null && locked !== product };
  } finally {
    await fsp.rm(work, { recursive: true, force: true });
  }
}

/** What the routes answer. */
export function postView(state, extra = {}) {
  return {
    postId: state.id,
    version: state.version,
    size: state.size,
    imageUrl: `${config.auto.baseUrl}/posts/${state.id}/image?v=${state.version}`,
    background: bgName(state.background),
    frame: state.frame,
    layers: state.layers.map((l) => ({ ...l, rect: state.placed?.[l.id] ?? null })),
    product: state.product,
    caption: state.caption ?? null,
    summary: summaryOf(state),
    history: state.history,
    ...extra,
  };
}

// what the agent is told once a post is made: Hassan gets it from the outbox, after the agent's reply
const DELIVERY = "Hassan gets the picture as a file and then the caption as a message, after your reply: don't describe or repeat them, answer with one short line";

/** Queue the finished picture (as a file) and, when asked, the caption for Hassan: n8n sends them after the agent's reply. */
async function deliver(state, profile, what, { caption = false, image = true } = {}) {
  if (image) await pushOutbox(state.chat, { type: "document", path: `/posts/${state.id}/image?v=${state.version}`, caption: `🏪 ${profile.name} · ${what}${state.version > 1 ? ` · نسخة ${state.version}` : ""}` });
  if (caption && state.caption) await pushOutbox(state.chat, { type: "text", text: state.caption });
}
/** What an edit did, in Hassan's words. */
const changeAr = (A, L, extra) => (A === "undo" ? "رجعتها للشكل اللي قبله" : A === "caption" ? "غيرت الكابشن" : A === "resize" ? `نسخة ${SIZE_AR[extra]}` : `${VERB_AR[A]} ${LAYER_AR[L]}`);

const sameIds = (body, state) => {
  if (body.chat !== state.chat || body.photoSet !== state.photoSet || body.shop !== state.shop) throw new UserError("this post belongs to another chat, shop or photo set", { ar: "⚠️ هذا البوست مال محل ثاني. اختار المحل أول." });
};

/**
 * post_new: { chat, photoSet, shop, photo, size, background, frame, pieces: [{piece, spot, size, style, value, label,
 * text}], caption, sourceText } -> the first version.
 */
export async function createPost(body) {
  for (const k of Object.keys(body ?? {})) if (!CREATE_FIELDS.includes(k)) throw new UserError(`unknown field "${k}"`);
  if (!isShopId(body.shop)) throw new UserError("posts need an active shop", { ar: "⚠️ أي محل؟ البوست يحتاج محل شغال." });
  if (typeof body.chat !== "string" || !/^[\w-]{1,48}$/.test(body.chat) || body.photoSet !== `${body.chat}-${body.shop}`) throw new UserError("chat and photoSet: the chat key and its photo set for the active shop (<chat>-<shop>)");
  if (typeof body.sourceText !== "string") throw new UserError("sourceText: Hassan's message (filled by n8n)");
  // «ستوري» in his message makes a story, whatever size was asked
  const asked = body.size ?? "post";
  if (!SIZES[asked]) throw new UserError("size: post, square or story");
  const size = wantsStory(body.sourceText) ? "story" : asked;
  const profile = await getProfile(body.shop);
  assertBuilder(profile);
  const files = await setPhotoFiles(body.photoSet);
  const photo = Number(body.photo);
  if (!Number.isInteger(photo) || !files[photo - 1]) throw new UserError(`photo: a photo number of the set (it has ${files.length})`, { ar: "⚠️ ما لكيت هذي الصورة. دز صورة المنتج." });
  const frame = checkFrame(body.frame);
  const layers = checkLayers(body.pieces ?? [], profile);
  const order = photoOrder(files[photo - 1]);
  const typed = await typedSince(body.photoSet, order, body.sourceText);
  guard(layers, typed, body.sourceText, profile);
  const caption = body.caption === undefined || body.caption === "" ? null : checkCaption(body.caption, profile, { sourceText: typed, allowed: valuesOf(layers), sameNumber: true });
  // the photo (and its cut-out, if made) copied into the post: new photos or «ابدأ من جديد» don't change it
  const id = newPostId();
  const dir = postDir(id);
  await fsp.mkdir(dir, { recursive: true });
  const src = files[photo - 1];
  const file = `photo${path.extname(src).toLowerCase() || ".jpg"}`;
  await fsp.copyFile(src, path.join(dir, file));
  for (const ext of [".cutout.png", ".cutout.json"]) if (fs.existsSync(src + ext)) await fsp.copyFile(src + ext, path.join(dir, file + ext));
  try {
    // the background: his photo for this post, a saved one, a code one named, or the shop's own (navy when it has none)
    const background = await resolveBackground(body.background, profile, { dir, files });
    const state = { id, shop: body.shop, chat: body.chat, photoSet: body.photoSet, size, photo: { number: photo, order, file }, background, frame, layers, product: null, caption, version: 0, stack: [], history: [], createdAt: new Date().toISOString() };
    const r = await renderVersion(state, { change: "new post", product: null });
    await deliver(r.state, profile, `بوست جديد (${SIZE_AR[size]})`, { caption: true });
    return postView(r.state, { changed: true, change: "new post", shrunk: r.shrunk, renderMs: r.renderMs, ...(size !== asked ? { note: "Hassan said ستوري: made as a story" } : {}), delivery: DELIVERY });
  } catch (e) {
    await fsp.rm(dir, { recursive: true, force: true });
    throw e;
  }
}

/**
 * One step from a spot: up / down / left / right on the 3 x 3 grid of spots, skipping the ones the piece can't use
 * (there is no middle-center); null past the edge.
 */
export function stepSpot(spot, direction, allowed = SPOTS) {
  const rows = ["top", "middle", "bottom"];
  const cols = ["left", "center", "right"];
  const d = { up: [-1, 0], down: [1, 0], left: [0, -1], right: [0, 1] }[direction];
  if (!d) throw new UserError("direction: up, down, left or right");
  let [r, c] = [rows.indexOf(spot.split("-")[0]), cols.indexOf(spot.split("-")[1])];
  for (;;) {
    r += d[0];
    c += d[1];
    if (r < 0 || r > 2 || c < 0 || c > 2) return null;
    const s = `${rows[r]}-${cols[c]}`;
    if (allowed.includes(s)) return s;
  }
}

/**
 * post_edit: { chat, photoSet, shop, sourceText, layer, action, spot?, direction?, piece?, size?, value?, label?,
 * text?, style?, background?, caption? } -> the next version, or { changed: false, ar } when the edit can't be done
 * without touching the product or another layer (the post stays as it was).
 */
export async function editPost(id, body) {
  for (const k of Object.keys(body ?? {})) if (!EDIT_FIELDS.includes(k)) throw new UserError(`unknown field "${k}"`);
  const state = await getPost(id);
  sameIds(body, state);
  const A = body.action;
  const L = body.layer ?? (A === "undo" || A === "caption" || A === "resize" ? null : undefined);
  if (!ACTIONS.includes(A)) throw new UserError(`action: ${ACTIONS.join(", ")}`);
  if (L !== null && !LAYERS.includes(L)) throw new UserError(`layer: ${LAYERS.join(", ")}`);
  if (typeof body.sourceText !== "string") throw new UserError("sourceText: Hassan's message (filled by n8n)");
  const profile = await getProfile(state.shop);
  assertBuilder(profile);
  const typed = await typedSince(state.photoSet, state.photo.order, body.sourceText);
  const next = structuredClone(state);
  delete next.placed;
  const no = (ar, why) => ({ ...postView(state), changed: false, ar, why });
  let change;
  let product = state.product.box;

  if (A === "undo") {
    // back along the edits: the stack holds the versions that led here (an undo replaces the top with its own)
    const stack = state.stack ?? [state.version];
    if (stack.length < 2) return no("⚠️ هذا أول شكل للبوست، ماكو قبله.", "nothing to undo");
    const to = stack[stack.length - 2];
    const prev = await readJson(path.join(postDir(id), `v${to}.json`));
    Object.assign(next, { layers: prev.layers, background: prev.background, frame: prev.frame, caption: prev.caption, product: prev.product, placed: prev.placed });
    const back = await commit(next, { change: `undo: back to version ${to}`, png: imageFile(id, to), stack: [...stack.slice(0, -2), state.version + 1] });
    await deliver(back, profile, changeAr(A, L));
    return postView(back, { changed: true, change: `undo: back to version ${to}`, delivery: DELIVERY });
  }
  if (A === "caption") {
    // the caption isn't drawn: a new version with the same picture
    next.caption = String(body.caption ?? "").trim() ? checkCaption(String(body.caption), profile, { sourceText: typed, allowed: valuesOf(next.layers), sameNumber: true }) : null;
    const saved = await commit({ ...next, placed: state.placed }, { change: "caption changed", png: imageFile(id, state.version) });
    await deliver(saved, profile, changeAr(A, L), { caption: true, image: false });
    return postView(saved, { changed: true, change: "caption changed", delivery: "Hassan gets the new caption as a message after your reply: answer with one short line" });
  }
  if (A === "resize") {
    // another canvas is a new post: the same layers, background and frame laid out again (the old post stays as it is)
    const size = String(body.canvas ?? "");
    if (!SIZES[size]) throw new UserError("canvas: post, square or story (the size of the new post)");
    if (size === state.size) return no(`⚠️ البوست ${SIZE_AR[size]} من قبل.`, "the post is this size already");
    const id2 = newPostId();
    const dir2 = postDir(id2);
    await fsp.cp(postDir(id), dir2, { recursive: true, filter: (f) => !/^(v\d+\.(json|png)|post\.json|cutout\.matched\.png)$/.test(path.basename(f)) });
    const fresh = { ...structuredClone(state), id: id2, size, product: null, version: 0, stack: [], history: [], createdAt: new Date().toISOString() };
    delete fresh.placed;
    try {
      const r = await renderVersion(fresh, { change: `${SIZE_AR[state.size]} -> ${SIZE_AR[size]}`, product: null });
      await deliver(r.state, profile, changeAr(A, L, size));
      return postView(r.state, { changed: true, change: `new post ${id2}: ${state.size} -> ${size}`, newPost: true, shrunk: r.shrunk, renderMs: r.renderMs, delivery: DELIVERY });
    } catch (e) {
      await fsp.rm(dir2, { recursive: true, force: true });
      if (e.userError && e.ar) return no(e.ar, e.message);
      throw e;
    }
  }

  if (L === "background") {
    if (A !== "replace") throw new UserError("background: replace it (action replace with background); it can't be removed or resized", { ar: "⚠️ الخلفية تتغير بس. أي خلفية تريد؟" });
    next.background = await resolveBackground(body.background, profile, { dir: postDir(id), files: /^photo:/.test(String(body.background ?? "")) ? await setPhotoFiles(state.photoSet) : [], empty: null });
    change = `background ${bgName(state.background)} -> ${bgName(next.background)}`;
  } else if (L === "frame") {
    if (A === "remove") next.frame = null;
    else if (A === "replace" || A === "add") next.frame = checkFrame(body.piece);
    else throw new UserError("frame: add, replace (piece frame.thin / frame.double / frame.corners) or remove");
    change = `frame ${state.frame ?? "none"} -> ${next.frame ?? "none"}`;
  } else if (L === "product") {
    if (!["bigger", "smaller"].includes(A)) throw new UserError("product: bigger or smaller (the code places it)", { ar: "⚠️ المنتج يكبر أو يصغر بس، مكانه يحدده التصميم." });
    const p = state.product.box;
    const k = A === "bigger" ? 1 + PRODUCT_STEP : 1 - PRODUCT_STEP;
    const box = { x: Math.round(p.x + (p.w * (1 - k)) / 2), y: Math.round(p.y + (p.h * (1 - k)) / 2), w: Math.round(p.w * k), h: Math.round(p.h * k) };
    const canvas = canvasOf(state.size);
    if (fitInside(box, contentBox(canvas, state.frame)) !== box) return no("⚠️ المنتج ما يكدر يكبر أكثر بدون ما يطلع برا التصميم.", "the product would leave the content box");
    const { mask } = await productOf(state);
    const hit = Object.entries(state.placed ?? {}).find(([, r]) => productTouches(box, mask, [r]));
    if (hit) return no(`⚠️ إذا كبر المنتج يغطي ${LAYER_AR[hit[0]]}. صغّر ${LAYER_AR[hit[0]]} أو حركه أول.`, `the product would touch the ${hit[0]}`);
    product = box;
    change = `product ${A} (${Math.round(k * 100)}%)`;
  } else {
    // a piece layer: price, size, badge, logo
    const cur = next.layers.find((l) => l.id === L);
    const swap = (l) => (next.layers = next.layers.map((x) => (x.id === L ? l : x)));
    if (A === "add") {
      if (cur) return no(`⚠️ بالبوست ${LAYER_AR[L]} من قبل. أغيره؟`, `there is a ${L} already`);
      const [l] = checkLayers([{ piece: body.piece, spot: body.spot, size: body.size, style: body.style, value: body.value, label: body.label, text: body.text }], profile);
      if (l.id !== L) throw new UserError(`piece ${body.piece} is not a ${L}`);
      guard([l], typed, body.sourceText, profile);
      next.layers.push(l);
      change = `${L} added: ${l.piece} at ${l.spot}`;
    } else if (!cur) {
      return no(`⚠️ ماكو ${LAYER_AR[L]} بالبوست. أضيفه؟`, `there is no ${L}`);
    } else if (A === "remove") {
      next.layers = next.layers.filter((l) => l.id !== L);
      change = `${L} removed`;
    } else if (A === "bigger" || A === "smaller") {
      const sizes = sizesOf(cur.piece);
      const i = sizes.indexOf(cur.size) + (A === "bigger" ? 1 : -1);
      if (i < 0 || i >= sizes.length) return no(A === "bigger" ? `⚠️ ${LAYER_AR[L]} بأكبر حجم.` : `⚠️ ${LAYER_AR[L]} بأصغر حجم${L === "price" ? " يصير للسعر" : ""}.`, `the ${L} is at its ${A === "bigger" ? "largest" : "smallest"} size`);
      change = `${L} ${A} (${cur.size} -> ${sizes[i]})`;
      cur.size = sizes[i];
    } else if (A === "move") {
      const allowed = cur.style === "ribbon" ? ["top-right", "top-left"] : (CATALOG[cur.piece].spots ?? SPOTS);
      const to = body.spot ? String(body.spot) : stepSpot(cur.spot, body.direction, allowed);
      if (!to || to === cur.spot) return no(`⚠️ ${LAYER_AR[L]} ما يكدر يروح أبعد بهذا الاتجاه.`, "no spot that way");
      swap(checkPieceLayer({ ...cur, spot: to }));
      change = `${L} moved ${cur.spot} -> ${to}`;
    } else if (A === "replace") {
      if (CATALOG[body.piece]?.kind !== L) throw new UserError(`piece: a ${L} piece (${Object.keys(CATALOG).filter((k) => CATALOG[k].kind === L).join(", ")})`);
      const c = CATALOG[body.piece];
      const style = body.style ?? (c.styles?.includes(cur.style) ? cur.style : undefined);
      const spot = style === "ribbon" && !["top-right", "top-left"].includes(cur.spot) ? undefined : cur.spot;
      const l = checkPieceLayer({ piece: body.piece, spot, style, size: sizesOf(body.piece).includes(cur.size) ? cur.size : sizesOf(body.piece)[0], value: body.value ?? cur.value, label: body.label ?? cur.label, text: body.text ?? cur.text });
      guard([l], typed, body.sourceText, profile);
      swap(l);
      change = `${L} ${cur.piece} -> ${l.piece}`;
    } else if (A === "value") {
      const l = checkPieceLayer({ ...cur, value: body.value ?? cur.value, label: body.label ?? cur.label, text: body.text ?? cur.text });
      guard([l], typed, body.sourceText, profile);
      swap(l);
      change = `${L} value -> ${valuesOf([l]).join(" / ")}`;
    } else if (A === "style") {
      swap(checkPieceLayer({ ...cur, style: body.style }));
      change = `${L} style ${cur.style ?? "-"} -> ${body.style}`;
    } else throw new UserError(`${L}: bigger, smaller, move, remove, replace, value or style`);
  }

  let r;
  try {
    r = await renderVersion(next, { change, product });
  } catch (e) {
    // the layout refused (the piece would cover the product even at its smallest): nothing changes
    if (e.userError && e.ar) return no(e.ar, e.message);
    throw e;
  }
  // one layer per edit: if the layout had to shrink another piece (or shrank this one back), the edit isn't done
  const was = Object.fromEntries(state.layers.map((l) => [l.id, l.size]));
  const other = r.state.layers.find((l) => l.id !== L && was[l.id] && was[l.id] !== l.size);
  const wanted = next.layers.find((l) => l.id === L)?.size;
  const undone = PIECE_KINDS.includes(L) && wanted && r.state.layers.find((l) => l.id === L)?.size !== wanted;
  if (other || undone) {
    await rollback(id, state);
    if (other) return no(`⚠️ إذا تغير ${LAYER_AR[L]} يتغير ${LAYER_AR[other.id]} وياه. حرك ${LAYER_AR[other.id]} لمكان ثاني أول.`, `the ${other.id} would change too`);
    return no(A === "bigger" ? `⚠️ ${LAYER_AR[L]} ما يكدر يكبر أكثر بدون ما يغطي المنتج.` : `⚠️ ${LAYER_AR[L]} ما يكفي بهذا المكان بهذا الحجم.`, `no room for the ${L} at ${wanted}`);
  }
  await deliver(r.state, profile, changeAr(A, L));
  return postView(r.state, { changed: true, change, shrunk: r.shrunk, renderMs: r.renderMs, delivery: DELIVERY, ...(r.refit ? { note: "the product got a little smaller to fit inside the frame" } : {}) });
}

/** Take back a version just written (an edit that turned out to change another layer). */
async function rollback(id, state) {
  const dir = postDir(id);
  const v = state.version + 1;
  await fsp.rm(path.join(dir, `v${v}.json`), { force: true });
  await fsp.rm(path.join(dir, `v${v}.png`), { force: true });
  await writeJson(path.join(dir, "post.json"), state);
  await setLastPost(state.chat, state.photoSet, { id, version: state.version, summary: summaryOf(state) });
}

/** The catalogue for the agent's skill and n8n: pieces, spots (with Hassan's words), sizes, backgrounds, frames. */
export function catalogView() {
  return {
    pieces: Object.fromEntries(
      Object.entries(CATALOG).map(([id, c]) => [id, { kind: c.kind, ar: c.ar, ...(c.fields ? { fields: c.fields } : {}), ...(c.styles ? { styles: c.styles } : {}), ...(c.spots ? { spots: c.spots, sizes: sizesOf(id) } : {}) }]),
    ),
    spots: SPOT_AR,
    layers: LAYERS,
    actions: ACTIONS,
  };
}

