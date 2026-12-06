// EXIF orientation: photos sent as files (full quality) keep the camera's rotation in EXIF. They must be stored
// upright, so designs, cut-outs and reels all see them the right way up.
import { test, before } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "orientation-"));
process.env.DATA_DIR = tmp;
const FF = process.env.FFMPEG || "ffmpeg";
let photo;
let ps;
before(async () => {
  photo = await import("../../src/photo.js");
  ps = await import("../../src/auto/photosets.js");
});

/** A 400x300 JPEG: left half red, right half blue. */
function redBlue() {
  const f = path.join(tmp, "rb.jpg");
  execFileSync(FF, ["-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=200x300", "-f", "lavfi", "-i", "color=c=blue:s=200x300", "-filter_complex", "[0:v][1:v]hstack", "-frames:v", "1", "-q:v", "2", f]);
  return fs.readFileSync(f);
}
/** The TIFF block with one orientation entry, little- or big-endian. */
function tiff(o, le) {
  const t = Buffer.alloc(26);
  const w16 = (v, at) => (le ? t.writeUInt16LE(v, at) : t.writeUInt16BE(v, at));
  const w32 = (v, at) => (le ? t.writeUInt32LE(v, at) : t.writeUInt32BE(v, at));
  t.write(le ? "II" : "MM", 0, "latin1");
  w16(42, 2);
  w32(8, 4);
  w16(1, 8);
  w16(0x0112, 10);
  w16(3, 12);
  w32(1, 14);
  w16(o, 18);
  w32(0, 22);
  return t;
}
/** The JPEG with an APP1 Exif segment right after SOI (as cameras write it). */
function withExif(jpeg, o, le = false) {
  const payload = Buffer.concat([Buffer.from("Exif\0\0", "latin1"), tiff(o, le)]);
  const len = Buffer.alloc(2);
  len.writeUInt16BE(payload.length + 2);
  return Buffer.concat([jpeg.subarray(0, 2), Buffer.from([0xff, 0xe1]), len, payload, jpeg.subarray(2)]);
}
/** RGB of a pixel of an image file (decoded without auto-rotation, i.e. the stored pixels). */
function rgbAt(file, x, y) {
  const [w] = execFileSync(process.env.FFPROBE || "ffprobe", ["-v", "error", "-show_entries", "stream=width,height", "-of", "csv=p=0", file], { encoding: "utf8" }).trim().split(",").map(Number);
  const raw = execFileSync(FF, ["-v", "error", "-noautorotate", "-i", file, "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"], { maxBuffer: 64 << 20 });
  return [...raw.subarray((y * w + x) * 3, (y * w + x) * 3 + 3)];
}
const isRed = ([r, g, b]) => r > 180 && g < 80 && b < 80;
const isBlue = ([r, g, b]) => b > 180 && r < 80 && g < 80;

test("the EXIF orientation is read from JPEG (both byte orders), PNG and WEBP", () => {
  const jpg = redBlue();
  assert.equal(photo.exifOrientation(jpg), 1, "no EXIF = upright");
  for (const o of [1, 3, 6, 8]) {
    assert.equal(photo.exifOrientation(withExif(jpg, o)), o, `big-endian ${o}`);
    assert.equal(photo.exifOrientation(withExif(jpg, o, true)), o, `little-endian ${o}`);
  }
  const chunk = (type, data) => {
    const len = Buffer.alloc(4);
    len.writeUInt32BE(data.length);
    return Buffer.concat([len, Buffer.from(type, "latin1"), data, Buffer.alloc(4)]);
  };
  const png = Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), chunk("IHDR", Buffer.alloc(13)), chunk("eXIf", tiff(6, false))]);
  assert.equal(photo.exifOrientation(png), 6, "PNG eXIf");
  const ex = tiff(8, true);
  const size = Buffer.alloc(4);
  size.writeUInt32LE(ex.length);
  const webp = Buffer.concat([Buffer.from("RIFF\0\0\0\0WEBP", "latin1"), Buffer.from("EXIF", "latin1"), size, ex]);
  assert.equal(photo.exifOrientation(webp), 8, "WEBP EXIF chunk");
  assert.equal(photo.exifOrientation(Buffer.from("not an image")), 1);
});

test("a photo sent as a file with EXIF rotation is stored upright, without the tag", async () => {
  const jpg = redBlue();
  // 6: turn 90 degrees clockwise -> the left (red) side ends up on top; 8: counter-clockwise -> red at the bottom;
  // 3: 180 degrees -> red on the right
  const cases = [
    [6, [300, 400], (f) => isRed(rgbAt(f, 150, 20)) && isBlue(rgbAt(f, 150, 380))],
    [8, [300, 400], (f) => isBlue(rgbAt(f, 150, 20)) && isRed(rgbAt(f, 150, 380))],
    [3, [400, 300], (f) => isBlue(rgbAt(f, 20, 150)) && isRed(rgbAt(f, 380, 150))],
    [1, [400, 300], (f) => isRed(rgbAt(f, 20, 150)) && isBlue(rgbAt(f, 380, 150))],
  ];
  for (const [o, [w, h], upright] of cases) {
    const set = `tg-rot-${o}`;
    const r = await ps.addPhoto(set, { order: 1, base64: withExif(jpg, o, o === 8).toString("base64"), name: "IMG_0001.JPG" });
    assert.deepEqual([r.added.width, r.added.height, r.added.rotated], [w, h, o === 1 ? null : o], `orientation ${o}`);
    const [file] = await ps.setPhotoFiles(set);
    assert.ok(upright(file), `orientation ${o}: the colours are where an upright photo has them`);
    assert.equal(photo.exifOrientation(fs.readFileSync(file)), 1, `orientation ${o}: no rotation tag left (nothing turns it twice)`);
  }
});

test("normalizePhoto (reels' first-frame canvas, MiniMax) turns a rotated photo upright too", async () => {
  const src = path.join(tmp, "rot6.jpg");
  fs.writeFileSync(src, withExif(redBlue(), 6));
  const n = await photo.normalizePhoto(src, path.join(tmp, "rot6.norm.jpg"));
  assert.deepEqual([n.width, n.height], [300, 400]);
  assert.ok(isRed(rgbAt(n.file, 150, 20)) && isBlue(rgbAt(n.file, 150, 380)));
});
