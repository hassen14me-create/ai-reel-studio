// One background removal, in its own process (the model needs ~1 GB while it runs; the service stays small):
//   node src/cutout-worker.mjs <photo> <out.png> <out.json>
// ISNet "general use" (DIS, Apache-2.0) on the CPU via onnxruntime-node, the same steps as rembg's isnet-general-use:
// the photo resized to 1024x1024 (Lanczos), divided by its brightest value, minus 0.5 -> the model -> min-max to 0-255
// -> the mask resized back to the photo (Lanczos) -> the photo with that mask as its alpha (a transparent PNG), cropped
// to the product -> clean edges and a light sharpen (src/adjust.js). Image steps run in ffmpeg; out.json gets { version,
// width, height (of the PNG), photo: {width, height}, box: {x, y, w, h} (where the product is in the photo), coverage,
// seeThrough (share of the product only partly opaque), edges, ms, peakMb }.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import ort from "onnxruntime-node";
import { config } from "./config.js";
import { ffmpeg, probe } from "./media.js";
import { CUTOUT_VERSION } from "./cutout.js";
import { cleanEdges, EDGE, SHARPEN, writeRgbaPng } from "./adjust.js";

const SIDE = 1024;
const [photo, outPng, outJson] = process.argv.slice(2);
const t0 = Date.now();
const p = await probe(photo);
const w = p.video.width;
const h = p.video.height;

const rgb = (await ffmpeg(["-i", photo, "-vf", `scale=${SIDE}:${SIDE}:flags=lanczos,format=rgb24`, "-frames:v", "1", "-f", "rawvideo", "pipe:1"], { low: false, binary: true })).stdout;
if (rgb.length !== SIDE * SIDE * 3) throw new Error(`decoded ${rgb.length} bytes, expected ${SIDE * SIDE * 3}`);
let max = 1;
for (const v of rgb) if (v > max) max = v;
const input = new Float32Array(3 * SIDE * SIDE);
for (let i = 0; i < SIDE * SIDE; i++) for (let c = 0; c < 3; c++) input[c * SIDE * SIDE + i] = rgb[i * 3 + c] / max - 0.5;

const session = await ort.InferenceSession.create(config.cutoutModel, { intraOpNumThreads: config.cutoutThreads, interOpNumThreads: 1, executionMode: "sequential", graphOptimizationLevel: "all" });
const out = await session.run({ [session.inputNames[0]]: new ort.Tensor("float32", input, [1, 3, SIDE, SIDE]) });
const pred = out[session.outputNames[0]].data;
let lo = Infinity;
let hi = -Infinity;
for (let i = 0; i < SIDE * SIDE; i++) {
  if (pred[i] < lo) lo = pred[i];
  if (pred[i] > hi) hi = pred[i];
}
const mask = Buffer.alloc(SIDE * SIDE);
let x0 = SIDE;
let y0 = SIDE;
let x1 = -1;
let y1 = -1;
let on = 0;
let semi = 0; // product pixels that are neither clearly in nor out (a see-through cut-out: dark product on a dark background)
for (let i = 0; i < SIDE * SIDE; i++) {
  const m = Math.floor(((pred[i] - lo) / (hi - lo || 1)) * 255); // numpy's astype("uint8") truncates
  mask[i] = m;
  if (m > 8) {
    const x = i % SIDE;
    const y = (i / SIDE) | 0;
    if (x < x0) x0 = x;
    if (x > x1) x1 = x;
    if (y < y0) y0 = y;
    if (y > y1) y1 = y;
    on++;
    if (m > 20 && m < 235) semi++;
  }
}
// where the product is in the photo; the PNG is cropped to it (plus a small margin), so a design places and sizes the
// product itself, not the photo's empty frame
const sx = w / SIDE;
const sy = h / SIDE;
const box = x1 < 0 ? null : { x: Math.floor(x0 * sx), y: Math.floor(y0 * sy), w: Math.ceil((x1 - x0 + 1) * sx), h: Math.ceil((y1 - y0 + 1) * sy) };
const pad = Math.round(Math.max(w, h) * 0.02);
const crop = box ? { x: Math.max(0, box.x - pad), y: Math.max(0, box.y - pad) } : { x: 0, y: 0 };
if (box) Object.assign(crop, { w: Math.min(w, box.x + box.w + pad) - crop.x, h: Math.min(h, box.y + box.h + pad) - crop.y });
else Object.assign(crop, { w, h });
const maskFile = path.join(os.tmpdir(), `cutout-mask-${process.pid}.raw`);
fs.writeFileSync(maskFile, mask);
let cut;
try {
  cut = (await ffmpeg(
    ["-i", photo, "-f", "rawvideo", "-pix_fmt", "gray", "-s", `${SIDE}x${SIDE}`, "-i", maskFile,
      "-filter_complex", `[1:v]scale=${w}:${h}:flags=lanczos[m];[0:v]format=rgba[p];[p][m]alphamerge,crop=${crop.w}:${crop.h}:${crop.x}:${crop.y},format=rgba`,
      "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgba", "pipe:1"],
    { low: false, binary: true },
  )).stdout;
} finally {
  fs.rmSync(maskFile, { force: true });
}
if (cut.length !== crop.w * crop.h * 4) throw new Error(`cut-out: ${cut.length} bytes, expected ${crop.w * crop.h * 4}`);
const clean = cleanEdges(cut, crop.w, crop.h);
await writeRgbaPng(clean.rgba, crop.w, crop.h, outPng, { filter: SHARPEN, low: false });
const edges = { background: clean.background, recovered: clean.recovered, choke: EDGE.choke, sharpen: "unsharp 5:5:0.8 on luma" };
fs.writeFileSync(outJson, JSON.stringify({ version: CUTOUT_VERSION, width: crop.w, height: crop.h, photo: { width: w, height: h }, box, coverage: +(on / (SIDE * SIDE)).toFixed(3), seeThrough: on ? +(semi / on).toFixed(3) : 0, edges, model: path.basename(config.cutoutModel), ms: Date.now() - t0, peakMb: Math.round(process.resourceUsage().maxRSS / 1024) }));
