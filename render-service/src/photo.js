// Product photo handling: validation, normalisation, the 9:16 first-frame canvas, data URIs.
import fs from "node:fs";
import fsp from "node:fs/promises";
import { ffmpeg, probe } from "./media.js";
import { UserError } from "./template.js";

const OK_CODECS = new Set(["mjpeg", "png", "webp"]);

/**
 * Validate a product photo. JPG/PNG/WEBP only (ffmpeg 5.1 in the container can't decode HEIC). The size and shape
 * limits are MiniMax's (a reel's photos); `loose` is for photo sets, which also hold logos and banners for designs
 * (a reel checks its own photos again when it starts).
 */
export async function inspectPhoto(file, { loose = false } = {}) {
  const head = Buffer.alloc(16);
  const fd = await fsp.open(file, "r");
  try {
    await fd.read(head, 0, 16, 0);
  } finally {
    await fd.close();
  }
  if (/ftyp(heic|heix|hevc|mif1|msf1|avif)/.test(head.toString("latin1"))) {
    throw new UserError("photo is HEIC/HEIF/AVIF; send it as JPG, PNG or WEBP (e.g. Telegram 'send as photo')", { ar: "⚠️ الصورة نوعها ما ينقرا. دزها كصورة عادية مو كملف." });
  }
  const p = await probe(file).catch(() => null);
  const v = p?.video;
  if (!v || !OK_CODECS.has(v.codec)) throw new UserError(`photo is not a readable JPG/PNG/WEBP image${v ? ` (${v.codec})` : ""}`, { ar: "⚠️ هذا الملف مو صورة تنقرا. دز صورة عادية." });
  const [minSide, minAr, maxAr] = loose ? [64, 0.2, 5] : [256, 0.4, 2.5];
  if (Math.min(v.width, v.height) < minSide) throw new UserError(`photo is too small (${v.width}x${v.height}); at least ${minSide} px on each side`, { ar: "⚠️ الصورة صغيرة كلش. دز صورة أكبر وأوضح." });
  const ar = v.width / v.height;
  if (ar < minAr || ar > maxAr) throw new UserError(`photo aspect ratio ${ar.toFixed(2)} is outside ${loose ? "the 0.2-5 range" : "MiniMax's 0.4-2.5 range"}`, { ar: "⚠️ الصورة طويلة أو عريضة زيادة عن اللزوم. دز صورة أقرب للمربع." });
  return { width: v.width, height: v.height, codec: v.codec, bytes: fs.statSync(file).size };
}

/** The TIFF (EXIF) block's orientation tag (0x0112), 1-8; 1 when there is none. */
function tiffOrientation(t) {
  if (t.length < 8) return 1;
  const le = t.toString("latin1", 0, 2) === "II";
  if (!le && t.toString("latin1", 0, 2) !== "MM") return 1;
  const u16 = (o) => (le ? t.readUInt16LE(o) : t.readUInt16BE(o));
  const u32 = (o) => (le ? t.readUInt32LE(o) : t.readUInt32BE(o));
  const ifd = u32(4);
  if (ifd + 2 > t.length) return 1;
  for (let i = 0, n = u16(ifd); i < n; i++) {
    const e = ifd + 2 + i * 12;
    if (e + 12 > t.length) break;
    if (u16(e) === 0x0112) {
      const v = u16(e + 8);
      return v >= 1 && v <= 8 ? v : 1;
    }
  }
  return 1;
}

/** The EXIF orientation of a JPEG (APP1), PNG (eXIf) or WEBP (EXIF chunk); 1 = upright or unknown. */
export function exifOrientation(b) {
  const exif = (d) => tiffOrientation(d.toString("latin1", 0, 6) === "Exif\0\0" ? d.subarray(6) : d);
  if (b[0] === 0xff && b[1] === 0xd8) {
    for (let o = 2; o + 4 <= b.length && b[o] === 0xff; ) {
      const marker = b[o + 1];
      if (marker === 0xda || marker === 0xd9) break; // image data: no EXIF after this
      const len = b.readUInt16BE(o + 2);
      if (marker === 0xe1 && b.toString("latin1", o + 4, o + 10) === "Exif\0\0") return exif(b.subarray(o + 4, o + 2 + len));
      o += 2 + len;
    }
  } else if (b.toString("latin1", 1, 4) === "PNG") {
    for (let o = 8; o + 8 <= b.length; ) {
      const len = b.readUInt32BE(o);
      if (b.toString("latin1", o + 4, o + 8) === "eXIf") return exif(b.subarray(o + 8, o + 8 + len));
      o += 12 + len;
    }
  } else if (b.toString("latin1", 0, 4) === "RIFF" && b.toString("latin1", 8, 12) === "WEBP") {
    for (let o = 12; o + 8 <= b.length; ) {
      const len = b.readUInt32LE(o + 4);
      if (b.toString("latin1", o, o + 4) === "EXIF") return exif(b.subarray(o + 8, o + 8 + len));
      o += 8 + len + (len % 2);
    }
  }
  return 1;
}

// ffmpeg filters that turn each EXIF orientation upright (run with -noautorotate, so ffmpeg versions that would rotate
// by EXIF themselves don't do it twice)
const UPRIGHT = { 2: "hflip", 3: "hflip,vflip", 4: "vflip", 5: "transpose=0", 6: "transpose=1", 7: "transpose=3", 8: "transpose=2" };

/**
 * Photos sent as files keep their camera orientation in EXIF. Rotate the pixels upright, in place, and drop the tag
 * (the result is a JPEG without EXIF), so every later step (previews, designs, cut-outs, reels) sees the photo as
 * Hassan does. Returns { orientation, rotated }.
 */
export async function uprightPhoto(file) {
  const orientation = exifOrientation(await fsp.readFile(file));
  if (!UPRIGHT[orientation]) return { orientation, rotated: false };
  const tmp = `${file}.upright.jpg`;
  await ffmpeg(["-noautorotate", "-i", file, "-vf", `${UPRIGHT[orientation]},format=yuvj420p`, "-frames:v", "1", "-q:v", "2", tmp], { low: false });
  await fsp.rename(tmp, file);
  return { orientation, rotated: true };
}

/** JPEG, upright, long side at most 2048 px (keeps the base64 request small; MiniMax limit is 30 MB). */
export async function normalizePhoto(file, out) {
  const turn = UPRIGHT[exifOrientation(await fsp.readFile(file))];
  await ffmpeg(["-noautorotate", "-i", file, "-vf", `${turn ? `${turn},` : ""}scale='min(2048,iw)':'min(2048,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2,format=yuvj420p`, "-frames:v", "1", "-q:v", "2", out], { low: false });
  const p = await probe(out);
  return { file: out, width: p.video.width, height: p.video.height };
}

/**
 * Option (a): the photo fitted into a 1080x1920 canvas over a blurred, darkened copy of itself.
 * Image-to-video copies the input's aspect ratio, so this is what makes the output vertical.
 */
export async function canvas916(file, out) {
  const graph =
    "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=40:3,eq=brightness=-0.28:saturation=0.75[bg];" +
    "[0:v]scale=1080:1920:force_original_aspect_ratio=decrease[fg];" +
    "[bg][fg]overlay=(W-w)/2:(H-h)/2,format=yuvj420p";
  await ffmpeg(["-i", file, "-filter_complex", graph, "-frames:v", "1", "-q:v", "2", out], { low: false });
  return out;
}
