// Photo sets: fixed numbers in message order, captions, the 10-photo limit, what the agent and a reel see.
import { test, before } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "photosets-"));
process.env.DATA_DIR = tmp;
let ps;
const jpg = (n) => {
  const f = path.join(tmp, `in-${n}.jpg`);
  execFileSync(process.env.FFMPEG || "ffmpeg", ["-v", "error", "-y", "-f", "lavfi", "-i", `color=c=0x${(n * 1234567).toString(16).padStart(6, "0").slice(-6)}:s=400x300`, "-frames:v", "1", f]);
  return fs.readFileSync(f).toString("base64");
};
before(async () => {
  ps = await import("../../src/auto/photosets.js");
});

test("photos keep their number (message order) and their caption", async () => {
  const set = "tg-unit-1";
  await ps.addPhoto(set, { order: 30, base64: jpg(3), caption: "  Put the jacket on this bg  " });
  const r = await ps.addPhoto(set, { order: 10, base64: jpg(1) });
  assert.equal(r.number, 1, "an earlier message sorts first");
  await ps.addPhoto(set, { order: 20, base64: jpg(2), caption: "جاكيت\u0007 برتقالي" });
  await ps.addPhoto(set, { order: 40, base64: jpg(4) });
  const all = await ps.listSet(set, { previews: false });
  assert.deepEqual(all.photos.map((p) => [p.number, p.caption]), [[1, null], [2, "جاكيت برتقالي"], [3, "Put the jacket on this bg"], [4, null]]);
  assert.deepEqual([all.count, all.used, all.ignored, all.maxPhotos], [4, 3, 1, 10]);
  assert.ok(all.photos.every((p) => !p.preview));
  // a reel's view: previews of photos 1-3; the agent's view: previews of the newest 3
  assert.deepEqual((await ps.listSet(set)).photos.filter((p) => p.preview).map((p) => p.number), [1, 2, 3]);
  assert.deepEqual((await ps.listSet(set, { previews: "newest3" })).photos.filter((p) => p.preview).map((p) => p.number), [2, 3, 4]);
  assert.equal((await ps.setPhotoFiles(set)).length, 4, "designs can use every photo");
  await assert.rejects(ps.addPhoto(set, { order: 50, base64: jpg(5), caption: 42 }), /caption must be text/);
});

test("a set holds at most 10 photos: the 11th drops the oldest unprotected one; a long caption is cut", async () => {
  const set = "tg-unit-2";
  for (let i = 1; i <= 10; i++) await ps.addPhoto(set, { order: i, base64: jpg(i), caption: i === 1 ? "x".repeat(400) : `p${i}` });
  assert.equal((await ps.listSet(set, { previews: false })).photos[0].caption.length, 300);
  // photo 1 is a saved template (protected): photo 2 goes
  const files = await ps.setPhotoFiles(set);
  const protect = async (f) => f === files[0];
  const r = await ps.addPhoto(set, { order: 11, base64: jpg(11), caption: "new" }, { protect });
  assert.deepEqual([r.count, r.number, r.dropped], [10, 10, { number: 2, caption: "p2" }]);
  assert.equal(r.notice, "📸 الصور وصلت 10، فشلت أقدم صورة منتج (صورة 2) وحفظت الجديدة.");
  const l = await ps.listSet(set, { previews: false });
  assert.deepEqual(l.photos.map((p) => p.caption?.slice(0, 3)), ["xxx", "p3", "p4", "p5", "p6", "p7", "p8", "p9", "p10", "new"]);
  // an album arriving at once into a full set: each photo drops one more, none is lost or refused
  const album = await Promise.all([12, 13, 14].map((o) => ps.addPhoto(set, { order: o, base64: jpg(o), caption: `a${o}` }, { protect })));
  assert.deepEqual(album.map((x) => x.dropped.caption), ["p3", "p4", "p5"]);
  assert.equal((await ps.listSet(set, { previews: false })).count, 10);
  // nothing that may go: refused, with an Arabic line for Hassan
  const err = await ps.addPhoto(set, { order: 20, base64: jpg(20) }, { protect: async () => true }).catch((e) => e);
  assert.match(err.message, /all of them saved logos or templates/);
  assert.match(err.ar, /^⚠️ عندك 10 صور وكلها قوالب أو شعارات محفوظة/);
  assert.equal(await ps.clearSet(set), 10);
  assert.equal((await ps.listSet(set, { previews: false })).count, 0);
});

test("refusals Hassan may see come with an Arabic line", async () => {
  const set = "tg-unit-3";
  const tiny = await ps.addPhoto(set, { order: 1, base64: Buffer.from("not an image").toString("base64") }).catch((e) => e);
  assert.match(tiny.ar, /^⚠️ هذا الملف مو صورة تنقرا/);
  const heic = await ps.addPhoto(set, { order: 2, base64: Buffer.concat([Buffer.from([0, 0, 0, 24]), Buffer.from("ftypheic"), Buffer.alloc(32)]).toString("base64") }).catch((e) => e);
  assert.match(heic.ar, /^⚠️ الصورة نوعها ما ينقرا/);
  for (const e of [tiny, heic]) assert.doesNotMatch(e.ar, /[A-Za-z]/, "Arabic only");
});
