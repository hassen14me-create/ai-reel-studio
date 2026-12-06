// Photo sets: photos collected per conversation (Telegram sends each album photo as its own message). n8n appends
// each photo, with its caption, to a set (an opaque key, e.g. "tg-<chat id>"). Photos are numbered 1, 2, 3 ... in
// message order. Designs may use any of them (at most MAX_SET); a reel uses photos 1-3 (/auto-reel takes the set).
// A full set makes room by dropping its oldest photo that isn't protected (a shop's saved logo or template), so the
// numbers after it move down by one. Photos of one set are added one at a time (an album arrives as several requests
// at the same moment). Sets expire after PHOTOSET_TTL_HOURS.
import crypto from "node:crypto";
import fs from "node:fs";
import fsp from "node:fs/promises";
import path from "node:path";
import { config } from "../config.js";
import { ffmpeg } from "../media.js";
import { UserError } from "../template.js";
import { download, isUrl, urlFileName } from "../inputs.js";
import { inspectPhoto, uprightPhoto } from "../photo.js";

export const MAX_USED = 3; // the director (Groq qwen3.8-27b) sees at most 3 images; a reel uses photos 1-3
export const MAX_SET = 10; // photos per set; a new one past it drops the oldest unprotected photo
const MAX_CAPTION = 300;

const setDir = (set) => {
  if (!/^[\w-]{1,64}$/.test(String(set))) throw new UserError("photo set: letters, digits, _ and - only (1-64)");
  return path.join(config.photosetsDir, set);
};

const locks = new Map();
/** One add at a time per set (an album's photos arrive together). */
function withSetLock(set, fn) {
  const prev = locks.get(set) ?? Promise.resolve();
  const run = prev.then(fn, fn);
  const tail = run.catch(() => {});
  locks.set(set, tail);
  tail.then(() => locks.get(set) === tail && locks.delete(set));
  return run;
}

/** Delete one photo of a set with its caption, preview and cut-out files. */
async function removePhoto(file) {
  const base = path.basename(file);
  const dir = path.dirname(file);
  for (const name of (await fsp.readdir(dir)).filter((x) => x === base || x.startsWith(`${base}.`))) await fsp.rm(path.join(dir, name), { force: true });
}

/**
 * Add one photo: { base64, name } or { url }, and its caption. order: a number that sorts the set (Telegram message_id).
 * A full set drops its oldest photo for which `protect(file)` is false (a shop's saved logo or template is protected);
 * the result then says which (`dropped`) with a line for Hassan (`notice`).
 */
export function addPhoto(set, { order, base64, url, name, caption }, { protect = async () => false } = {}) {
  setDir(set);
  return withSetLock(set, () => addPhotoNow(set, { order, base64, url, name, caption }, protect));
}

async function addPhotoNow(set, { order, base64, url, name, caption }, protect) {
  const dir = setDir(set);
  if (caption !== undefined && caption !== null && typeof caption !== "string") throw new UserError("caption must be text");
  const ord = Number.isFinite(Number(order)) ? Math.max(0, Math.floor(Number(order))) : Date.now();
  await fsp.mkdir(dir, { recursive: true });
  const stem = `${String(ord).padStart(16, "0")}-${crypto.randomBytes(3).toString("hex")}`;
  const tmp = path.join(dir, `${stem}.part`);
  if (typeof base64 === "string" && base64.length) {
    const b = Buffer.from(base64.replace(/^data:[^,]*,/, ""), "base64");
    if (!b.length) throw new UserError("photo: base64 is empty", { ar: "⚠️ الصورة وصلت فارغة. دزها مرة ثانية." });
    if (b.length > config.maxPhotoBytes) throw new UserError(`photo is larger than ${config.maxPhotoBytes / 1048576} MB`, { ar: `⚠️ الصورة حجمها أكبر من ${config.maxPhotoBytes / 1048576} ميگا. دز نسخة أصغر.` });
    await fsp.writeFile(tmp, b);
  } else if (typeof url === "string" && isUrl(url)) {
    await download(url, tmp, { maxBytes: config.maxPhotoBytes });
    name ??= urlFileName(url);
  } else throw new UserError("photo: give base64 (with an optional name) or an http(s) url");
  let info;
  let upright;
  try {
    info = await inspectPhoto(tmp, { loose: true });
    upright = await uprightPhoto(tmp); // photos sent as files carry their rotation in EXIF
    if (upright.rotated) info = await inspectPhoto(tmp, { loose: true });
  } catch (e) {
    await fsp.rm(tmp, { force: true });
    throw e;
  }
  // full: make room by dropping the oldest photo that isn't a saved logo or template
  let dropped = null;
  const before = await files(set);
  if (before.length >= MAX_SET) {
    let victim = null;
    for (const f of before) {
      if (!(await protect(f))) {
        victim = f;
        break;
      }
    }
    if (!victim) {
      await fsp.rm(tmp, { force: true });
      throw new UserError(`photo set is full (${MAX_SET} photos), all of them saved logos or templates: nothing can be dropped`, { ar: `⚠️ عندك ${MAX_SET} صور وكلها قوالب أو شعارات محفوظة، فما شلت شي والصورة ما انحفظت. اكتب «ابدأ من جديد» إذا تريد تبدي.` });
    }
    dropped = { number: before.indexOf(victim) + 1, caption: await captionOf(victim) };
    await removePhoto(victim);
  }
  const ext = { mjpeg: ".jpg", png: ".png", webp: ".webp" }[info.codec] ?? ".jpg";
  const file = path.join(dir, `${stem}${ext}`);
  const text = (caption ?? "").replace(/[\u0000-\u0008\u000b-\u001f\u007f]/g, "").trim().slice(0, MAX_CAPTION);
  await fsp.writeFile(`${file}.json`, JSON.stringify({ caption: text || null, addedAt: new Date().toISOString() }));
  await fsp.rename(tmp, file);
  const now = new Date();
  await fsp.utimes(dir, now, now).catch(() => {});
  const all = await files(set);
  return {
    set,
    count: all.length,
    number: all.indexOf(file) + 1,
    added: { width: info.width, height: info.height, bytes: info.bytes, rotated: upright.rotated ? upright.orientation : null, caption: text || null, name: name ? String(name).replace(/[^\w.-]/g, "_").slice(-80) : null },
    ...(dropped ? { dropped, notice: `📸 الصور وصلت ${MAX_SET}، فشلت أقدم صورة منتج (صورة ${dropped.number}) وحفظت الجديدة.` } : {}),
  };
}

async function files(set) {
  const dir = setDir(set);
  if (!fs.existsSync(dir)) return [];
  return (await fsp.readdir(dir)).filter((f) => /^\d{16}-[0-9a-f]{6}\.(jpg|png|webp)$/.test(f)).sort().map((f) => path.join(dir, f));
}

/** The photo files in number order (photo N = index N-1). */
export async function setPhotoFiles(set) {
  return (await files(set)).slice(0, MAX_SET);
}

const captionOf = async (file) => {
  try {
    return JSON.parse(await fsp.readFile(`${file}.json`, "utf8")).caption ?? null;
  } catch {
    return null;
  }
};

/** A JPEG preview (long side <= 1024 px) as a data URI, for the director. */
async function preview(file) {
  const out = `${file}.preview.jpg`;
  if (!fs.existsSync(out)) {
    await ffmpeg(["-i", file, "-vf", "scale='min(1024,iw)':'min(1024,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2,format=yuvj420p", "-frames:v", "1", "-q:v", "4", out], { low: false });
  }
  return `data:image/jpeg;base64,${(await fsp.readFile(out)).toString("base64")}`;
}

/**
 * Every photo of the set (number, size, caption) and how many a reel would use (photos 1-3) or ignore.
 * previews (JPEG data URIs, long side <= 1024 px) for: "first3" (a reel's photos), "newest3" (what the agent looks
 * at: usually what Hassan is talking about), or false.
 */
export async function listSet(set, { previews = "first3" } = {}) {
  const all = (await files(set)).slice(0, MAX_SET);
  const want = previews === true || previews === "first3" ? all.slice(0, MAX_USED) : previews === "newest3" ? all.slice(-MAX_USED) : [];
  const photos = [];
  for (const [i, f] of all.entries()) {
    const info = await inspectPhoto(f, { loose: true });
    photos.push({ number: i + 1, width: info.width, height: info.height, bytes: info.bytes, caption: await captionOf(f), ...(want.includes(f) ? { preview: await preview(f) } : {}) });
  }
  const used = Math.min(all.length, MAX_USED);
  return { set, count: all.length, used, ignored: all.length - used, maxPhotos: MAX_SET, photos };
}

/** Move the first 3 photos into `destDir` (photo-1.jpg ...) and delete the set. Returns the file paths in order. */
export async function takeSet(set, destDir) {
  const all = await files(set);
  if (!all.length) throw new UserError(`photo set "${set}" is empty (no photos received, or it expired)`);
  await fsp.mkdir(destDir, { recursive: true });
  const out = [];
  for (const [i, f] of all.slice(0, MAX_USED).entries()) {
    const dest = path.join(destDir, `photo-${i + 1}${path.extname(f)}`);
    await fsp.copyFile(f, dest);
    out.push(dest);
  }
  await fsp.rm(setDir(set), { recursive: true, force: true });
  return { files: out, ignored: Math.max(0, all.length - MAX_USED) };
}

/** The Telegram message number a photo file was sent in (its order, the first part of its name). */
export const photoOrder = (file) => Number(/^(\d{16})-/.exec(path.basename(file))?.[1] ?? NaN);

/**
 * Move the photos added to `from` in the last sinceMs into `to` (with their caption, preview and cut-out files): a
 * photo sent just before Hassan said which shop it is for. They keep their message order; `to` keeps its limit.
 * Returns the message numbers of the photos that moved.
 */
export async function movePhotos(from, to, { sinceMs }) {
  const src = await files(from);
  if (!src.length) return [];
  const now = Date.now();
  const recent = [];
  for (const f of src) {
    let added = 0;
    try {
      added = Date.parse(JSON.parse(await fsp.readFile(`${f}.json`, "utf8")).addedAt) || 0;
    } catch {
      added = (await fsp.stat(f)).mtimeMs;
    }
    if (now - added <= sinceMs) recent.push(f);
  }
  const room = MAX_SET - (await files(to)).length;
  const take = recent.slice(0, Math.max(0, room));
  if (!take.length) return [];
  const dir = setDir(to);
  await fsp.mkdir(dir, { recursive: true });
  for (const f of take) {
    const base = path.basename(f);
    for (const name of (await fsp.readdir(path.dirname(f))).filter((x) => x === base || x.startsWith(`${base}.`))) {
      await fsp.rename(path.join(path.dirname(f), name), path.join(dir, name));
    }
  }
  const t = new Date();
  await fsp.utimes(dir, t, t).catch(() => {});
  return take.map(photoOrder);
}

/** Empty a set (start over). Returns how many photos were removed. */
export async function clearSet(set) {
  const n = (await files(set)).length;
  await fsp.rm(setDir(set), { recursive: true, force: true });
  return n;
}

/** Delete sets not touched for PHOTOSET_TTL_HOURS. */
export async function cleanupSets() {
  if (!fs.existsSync(config.photosetsDir)) return 0;
  let n = 0;
  for (const name of await fsp.readdir(config.photosetsDir)) {
    const p = path.join(config.photosetsDir, name);
    const st = await fsp.stat(p).catch(() => null);
    if (st && Date.now() - st.mtimeMs > config.photosetTtlHours * 3600 * 1000) {
      await fsp.rm(p, { recursive: true, force: true });
      n++;
    }
  }
  return n;
}
