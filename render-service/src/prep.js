// Clip prep: raw MiniMax shot -> the prepared clips a template slot needs.
//   1. watermark crop (auto-detected; only when the same logo is in the whole clip)
//   2. hidden-cut split (each segment processed separately, then re-joined on the source timeline)
//   3. minterpolate to 48 fps at native size (slow shots only)
//   4+6+7. one pass: lanczos upscale to cover 1080x1920 + unsharp + baked grain + x264 CRF 14
//   5. reversed variant at native size
// Only the source frames the template actually reads are processed.
import crypto from "node:crypto";
import fs from "node:fs";
import fsp from "node:fs/promises";
import path from "node:path";
import { ffmpeg, probe } from "./media.js";
import { detectWatermark, detectCuts, motionProfile, fastestWindow } from "./analyze.js";
import { UserError } from "./template.js";

export const PREP_VERSION = 2; // 2: zoom window avoids shotB ranges shown in the 2 s before it
export const DEFAULT_GRAIN = 0.14;

const MINTERPOLATE = "minterpolate=fps=48:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1:scd=fdiff:scd_threshold=10";
const UNSHARP = "unsharp=5:5:0.45:3:3:0.0";
const X264_FINAL = ["-c:v", "libx264", "-crf", "14", "-preset", "medium", "-g", "24", "-pix_fmt", "yuv420p", "-an", "-movflags", "+faststart"];
// lossless intermediates between interpolation and the final pass
const X264_LOSSLESS = ["-c:v", "libx264", "-preset", "ultrafast", "-qp", "0", "-pix_fmt", "yuv420p", "-an"];

const evenUp = (x) => (x % 2 ? x + 1 : x);

/** Size that covers 1080x1920 (W = 1920 x width / height rounded up to even). */
export function coverSize(w, h) {
  const W = evenUp(Math.ceil((1920 * w) / h));
  if (W >= 1080) return [W, 1920];
  return [1080, evenUp(Math.ceil((1080 * h) / w))];
}

/** Final-pass filter graph from [in] to [out]: upscale + sharpen (+ grain overlay). */
export function finishGraph(inLabel, { w, h, fps, grain }) {
  const [W, H] = coverSize(w, h);
  const base = `[${inLabel}]scale=${W}:${H}:flags=lanczos,${UNSHARP},format=yuv420p`;
  if (!grain) return `${base}[out]`;
  const gw = evenUp(Math.ceil(W / 2));
  const gh = evenUp(Math.ceil(H / 2));
  return (
    `${base}[b];` +
    `color=c=0x808080:s=${gw}x${gh}:r=${fps},format=yuv420p,noise=c0s=60:c0f=t,scale=${W}:${H}:flags=bicubic[g];` +
    `[b][g]blend=all_mode=overlay:all_opacity=${grain}:shortest=1,format=yuv420p[out]`
  );
}

export async function hashFile(file) {
  const h = crypto.createHash("sha256");
  for await (const chunk of fs.createReadStream(file)) h.update(chunk);
  return h.digest("hex");
}

export function prepKey(fileHash, slotSpec, options) {
  const spec = slotSpec.files.map((f) => [f.file, f.mode, f.sourceFrames, f.frames48, f.frames24, f.avoid]);
  return crypto
    .createHash("sha256")
    .update(JSON.stringify({ v: PREP_VERSION, fileHash, spec, grain: options.grain, watermark: options.watermark }))
    .digest("hex")
    .slice(0, 32);
}

const timed = async (timings, key, fn) => {
  const t0 = Date.now();
  try {
    return await fn();
  } finally {
    timings[key] = +((Date.now() - t0) / 1000).toFixed(2);
  }
};

/**
 * Prepare one slot. `spec` comes from loadTemplate().slots[slot].
 * Writes the prepared files into outDir (named by basename) and returns
 * { files: {templatePath: absPath}, meta }.
 */
export async function prepareSlot({ input, spec, outDir, workDir, options = {}, log = () => {} }) {
  const grain = options.grain ?? DEFAULT_GRAIN;
  const wmMode = options.watermark ?? "auto";
  const timings = {};
  const warnings = [];
  const t0 = Date.now();
  await fsp.mkdir(outDir, { recursive: true });
  await fsp.mkdir(workDir, { recursive: true });

  // --- 0. inspect, normalise to 24 fps if needed
  let src = input;
  let info = await probe(src, { count: true });
  if (!info.video) throw new UserError(`${spec.slot}: input has no video stream`);
  if (Math.abs(info.video.fps - 24) > 0.01) {
    warnings.push(`${spec.slot}: input is ${info.video.fps.toFixed(3)} fps, converted to 24 fps`);
    const norm = path.join(workDir, "src24.mp4");
    await timed(timings, "fps24", () => ffmpeg(["-i", src, "-an", "-vf", "fps=24", ...X264_LOSSLESS, norm]));
    src = norm;
    info = await probe(src, { count: true });
  }
  const { width: w0, height: h0, frames: total } = info.video;
  if (total < spec.minSourceFrames) {
    throw new UserError(
      `${spec.slot} is too short: ${(total / 24).toFixed(2)} s (${total} frames); template ${spec.slot} needs at least ${spec.minSourceSeconds} s`,
    );
  }

  // --- 1. watermark
  let wm = { found: false, cropHeight: h0, stats: null };
  if (wmMode === "auto") wm = await timed(timings, "watermark", () => detectWatermark(src, info));
  else if (wmMode === "crop") wm = { found: true, forced: true, cropHeight: Math.floor((h0 * 1184) / 1344 / 2) * 2 };
  const ch = wm.cropHeight;
  log(`${spec.slot}: watermark ${wm.found ? `cropped ${w0}x${h0} -> ${w0}x${ch}${wm.forced ? " (forced)" : ""}` : wmMode === "none" ? "check skipped" : "not found"} ${wm.stats ? JSON.stringify(wm.stats) : ""}`);
  const crop = ch < h0 ? `crop=${w0}:${ch}:0:0` : "null";

  // --- 2. hidden cuts
  const cuts = await timed(timings, "cuts", () => detectCuts(src, info, { cropHeight: ch }));
  if (cuts.length) warnings.push(`${spec.slot}: hidden cuts at ${cuts.map((c) => c.time + " s").join(", ")}`);

  // --- 3. interpolate the frames the smooth/reverse outputs read, segment by segment
  const smoothFiles = spec.files.filter((f) => f.mode === "smooth" || f.mode === "reverse");
  let smooth48 = null;
  let smoothFrames = 0;
  if (smoothFiles.length) {
    const n = Math.min(total, Math.max(...smoothFiles.map((f) => f.sourceFrames)) + 2);
    const bounds = [0, ...cuts.map((c) => c.frame).filter((f) => f > 0 && f < n), n];
    const segs = [];
    for (let k = 0; k < bounds.length - 1; k++) {
      const [f0, f1] = [bounds[k], bounds[k + 1]];
      const last = k === bounds.length - 2;
      const out = path.join(workDir, `seg${k}_48.mp4`);
      // Inner segments are padded back to exactly 2x their source frames so later
      // segments keep their source-timeline offsets; the last one keeps its real length.
      const pad = last ? "" : `,tpad=stop_mode=clone:stop=4,trim=end_frame=${2 * (f1 - f0)}`;
      const vf = `trim=start_frame=${f0}:end_frame=${f1},setpts=PTS-STARTPTS,${crop},${MINTERPOLATE}${pad}`;
      await timed(timings, `interpolate_seg${k}`, () => ffmpeg(["-i", src, "-an", "-vf", vf, "-fps_mode", "passthrough", ...X264_LOSSLESS, out]));
      segs.push(out);
    }
    if (segs.length === 1) smooth48 = segs[0];
    else {
      smooth48 = path.join(workDir, "smooth48.mp4");
      const ins = segs.flatMap((s) => ["-i", s]);
      const graph = segs.map((_, i) => `[${i}:v]`).join("") + `concat=n=${segs.length}:v=1:a=0[c]`;
      await timed(timings, "join", () => ffmpeg([...ins, "-filter_complex", graph, "-map", "[c]", ...X264_LOSSLESS, smooth48]));
    }
    smoothFrames = (await probe(smooth48, { count: true })).video.frames;
    log(`${spec.slot}: interpolated ${n} source frames in ${segs.length} segment(s) -> ${smoothFrames} frames @48`);
  }

  // --- 4-7. final passes
  const files = {};
  const outputs = {};
  const dims = { w: w0, h: ch };
  for (const f of spec.files) {
    const out = path.join(outDir, path.basename(f.file));
    let inputArgs;
    let pre;
    let fps;
    if (f.mode === "smooth") {
      inputArgs = ["-i", smooth48];
      pre = "[0:v]null[s]";
      fps = 48;
    } else if (f.mode === "reverse") {
      if (smoothFrames < f.frames48) throw new UserError(`${spec.slot}: too short for the reversed window (${smoothFrames} < ${f.frames48} frames @48)`);
      inputArgs = ["-i", smooth48];
      // reverse at native size (before the upscale) to keep memory low
      pre = `[0:v]trim=end_frame=${f.frames48},setpts=PTS-STARTPTS,reverse[s]`;
      fps = 48;
    } else {
      // native 24 fps (no interpolation: it smears fast motion): the fastest window
      const prof = await timed(timings, "motion", () => motionProfile(src, info, { cropHeight: ch }));
      const win = Number.isInteger(options.nativeStartFrame)
        ? { start: options.nativeStartFrame, score: null }
        : fastestWindow(prof, f.frames24, cuts, { avoid: f.avoid ?? [] });
      outputs[f.name] = { window: { startFrame: win.start, startTime: +(win.start / 24).toFixed(3), frames: f.frames24, score: win.score, avoided: (f.avoid ?? []).map(([a, b, id]) => `${id} ${a}-${b}s`) } };
      if (win.relaxed) warnings.push(`${spec.slot}: no ${f.frames24}-frame window clear of the shots shown just before the zoom; reused footage`);
      log(`${spec.slot}: fastest ${f.frames24}-frame window starts at ${(win.start / 24).toFixed(3)} s (avoiding ${outputs[f.name].window.avoided.join(", ") || "nothing"})`);
      inputArgs = ["-i", src];
      pre = `[0:v]trim=start_frame=${win.start}:end_frame=${win.start + f.frames24},setpts=PTS-STARTPTS,${crop}[s]`;
      fps = 24;
    }
    const graph = `${pre};${finishGraph("s", { ...dims, fps, grain })}`;
    await timed(timings, `finish_${f.name}`, () => ffmpeg([...inputArgs, "-filter_complex", graph, "-map", "[out]", "-r", String(fps), ...X264_FINAL, out]));
    const p = await probe(out, { count: true });
    outputs[f.name] = { ...outputs[f.name], width: p.video.width, height: p.video.height, fps: p.video.fps, frames: p.video.frames, duration: +p.video.duration.toFixed(4), bytes: p.size };
    files[f.file] = out;
  }

  timings.total = +((Date.now() - t0) / 1000).toFixed(2);
  const meta = {
    slot: spec.slot,
    prepVersion: PREP_VERSION,
    input: { width: w0, height: h0, fps: info.video.fps, frames: total, duration: +(total / 24).toFixed(3) },
    watermark: { mode: wmMode, found: wm.found, cropHeight: ch, stats: wm.stats },
    hiddenCuts: cuts,
    grain,
    outputs,
    warnings,
    timings,
  };
  return { files, meta };
}
