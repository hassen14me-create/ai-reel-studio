// Editor media: each shot file prepared once (upscale, sharpen, grain, 48 fps smoothing via prep.js) and the
// client's photo turned into a short clip (sharp photo over a blurred, darkened copy of itself, same grain).
// Both are cached by input hash + settings, so later reels from the same footage skip this step.
import crypto from "node:crypto";
import fs from "node:fs";
import fsp from "node:fs/promises";
import path from "node:path";
import { config } from "../config.js";
import { ffmpeg, probe } from "../media.js";
import { prepareSlot, hashFile, prepKey, finishGraph, DEFAULT_GRAIN } from "../prep.js";

const X264 = ["-c:v", "libx264", "-crf", "14", "-preset", "medium", "-g", "24", "-pix_fmt", "yuv420p", "-an", "-movflags", "+faststart"];

async function cached(dir, build) {
  const meta = path.join(dir, "meta.json");
  if (fs.existsSync(meta)) {
    const now = new Date();
    await fsp.utimes(dir, now, now).catch(() => {});
    return { ...JSON.parse(await fsp.readFile(meta, "utf8")), cached: true };
  }
  const tmp = `${dir}.tmp-${crypto.randomBytes(4).toString("hex")}`;
  await fsp.mkdir(tmp, { recursive: true });
  const m = await build(tmp);
  await fsp.writeFile(path.join(tmp, "meta.json"), JSON.stringify(m, null, 2));
  try {
    await fsp.rename(tmp, dir);
  } catch {
    await fsp.rm(tmp, { recursive: true, force: true }); // a parallel run won the race
  }
  return { ...m, cached: false };
}

/**
 * Prepare one shot file for the editor: the whole shot, motion-smoothed to 48 fps when it is a slow shot,
 * native 24 fps when fast. Returns { hash, file (prepared, absolute), duration, fps, seconds, cached }.
 */
export async function prepShot(input, { speed = "slow", grain = DEFAULT_GRAIN, log = () => {} } = {}) {
  const hash = await hashFile(input);
  const info = await probe(input, { count: true });
  const total = Math.round(info.video.duration * 24);
  const smooth = speed !== "fast";
  const file = smooth
    ? { file: "assets/shots/shot.mp4", name: "shot", mode: "smooth", sourceFrames: total }
    : { file: "assets/shots/shot.mp4", name: "shot", mode: "native", frames24: total, sourceFrames: total };
  const spec = { slot: `shot-${hash.slice(0, 8)}`, files: [file], minSourceFrames: Math.min(total, 12), minSourceSeconds: 0.5 };
  const options = { grain, watermark: "auto", ...(smooth ? {} : { nativeStartFrame: 0 }) };
  const key = `edit-${prepKey(hash, spec, options)}`;
  const dir = path.join(config.cacheDir, key);
  const t0 = Date.now();
  const meta = await cached(dir, async (tmp) => {
    const work = path.join(config.cacheDir, `${key}.work-${crypto.randomBytes(3).toString("hex")}`);
    try {
      const { meta: m } = await prepareSlot({ input, spec, outDir: tmp, workDir: work, options, log });
      return { hash, input: path.basename(input), smooth, duration: m.outputs.shot.duration, fps: m.outputs.shot.fps, frames: m.outputs.shot.frames, timings: m.timings, warnings: m.warnings };
    } finally {
      await fsp.rm(work, { recursive: true, force: true });
    }
  });
  log(`shot ${path.basename(input)}: ${meta.cached ? "prep cache hit" : `prepared in ${((Date.now() - t0) / 1000).toFixed(1)} s`} (${meta.smooth ? "48 fps smooth" : "native 24 fps"}, ${meta.duration} s)`);
  return { ...meta, file: path.join(dir, "shot.mp4"), seconds: +((Date.now() - t0) / 1000).toFixed(1) };
}

/**
 * The client's photo as a 1080x1920 clip of `seconds`: the photo fitted, over a blurred and darkened copy of
 * itself filling the frame, with the same baked grain as the shots. Motion (push/pan) is added in the edit.
 */
export async function photoClip(input, { seconds, grain = DEFAULT_GRAIN, log = () => {} }) {
  const hash = await hashFile(input);
  const key = `edit-photo-${crypto.createHash("sha256").update(JSON.stringify({ v: 1, hash, seconds, grain })).digest("hex").slice(0, 32)}`;
  const dir = path.join(config.cacheDir, key);
  const meta = await cached(dir, async (tmp) => {
    const still = path.join(tmp, "still.png");
    const graph =
      "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=40:3,eq=brightness=-0.28:saturation=0.75[bg];" +
      "[0:v]scale=1080:1920:force_original_aspect_ratio=decrease[fg];" +
      "[bg][fg]overlay=(W-w)/2:(H-h)/2,format=rgb24";
    await ffmpeg(["-i", input, "-filter_complex", graph, "-frames:v", "1", still], { low: false });
    const out = path.join(tmp, "photo.mp4");
    const g = `[0:v]fps=24,format=yuv420p[s];${finishGraph("s", { w: 1080, h: 1920, fps: 24, grain })}`;
    await ffmpeg(["-loop", "1", "-t", String(seconds), "-i", still, "-filter_complex", g, "-map", "[out]", "-r", "24", ...X264, out]);
    await fsp.rm(still, { force: true });
    const p = await probe(out, { count: true });
    return { hash, input: path.basename(input), seconds, duration: p.video.duration, frames: p.video.frames };
  });
  log(`photo ${path.basename(input)}: ${meta.cached ? "cache hit" : "clip made"} (${meta.duration} s)`);
  return { ...meta, file: path.join(dir, "photo.mp4") };
}
