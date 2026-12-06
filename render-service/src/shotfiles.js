// Files for detected shots: one MP4 per usable shot, two contact sheets and a check video.
//   shots/s01.mp4 ...   frame-exact cuts of the clip (x264 CRF 12, same as Stage 2 trims)
//   sheet.jpg           one row per shot: first / middle / last frame
//   cuts.jpg            one row per boundary: the frames around it, dropped frames in a red frame
//   check.mp4           the usable shots back to back, labelled, 4 black frames between
//   detect.json         the detector's full result
import fsp from "node:fs/promises";
import path from "node:path";
import { ROOT } from "./config.js";
import { ffmpeg, probe } from "./media.js";
import { detectShots } from "./scenes.js";

// drawtext runs with cwd = ROOT so this path needs no drive-letter escaping on Windows
const FONT = "templates/blocks-v1/assets/fonts/ReadexPro-VF.ttf";
const X264 = ["-c:v", "libx264", "-crf", "12", "-preset", "medium", "-pix_fmt", "yuv420p", "-an", "-movflags", "+faststart"];
const at = (dir) => ({ cwd: ROOT, ...dir });

const clean = (s) => String(s).replace(/[:,;=[\]'\\%]/g, " ");
const text = (lines, { x = 12, y0 = 12, size = 22, gap = 30 } = {}) =>
  lines.map((l, i) => `drawtext=fontfile=${FONT}:text='${clean(l)}':x=${x}:y=${y0 + i * gap}:fontsize=${size}:fontcolor=white`).join(",");
const cropOf = (det) => (det.watermark.cropHeight < det.height ? `crop=${det.width}:${det.watermark.cropHeight}:0:0,` : "");
const shotName = (s) => `s${String(s.index).padStart(2, "0")}`;

/** One MP4 per usable shot (frame-exact). Returns [{ index, file, frames, bytes }]. */
export async function writeShots(file, det, outDir) {
  const usable = det.shots.filter((s) => s.usable);
  if (!usable.length) return [];
  await fsp.mkdir(outDir, { recursive: true });
  const labels = usable.map((_, i) => `s${i}`);
  const graph = [`[0:v]${cropOf(det)}split=${usable.length}${labels.map((l) => `[${l}]`).join("")}`];
  const outs = [];
  usable.forEach((s, i) => {
    graph.push(`[${labels[i]}]trim=start_frame=${s.startFrame}:end_frame=${s.endFrame},setpts=PTS-STARTPTS[o${i}]`);
    outs.push("-map", `[o${i}]`, ...X264, path.join(outDir, `${shotName(s)}.mp4`));
  });
  await ffmpeg(["-i", file, "-filter_complex", graph.join(";"), ...outs]);
  const written = [];
  for (const s of usable) {
    const f = path.join(outDir, `${shotName(s)}.mp4`);
    const p = await probe(f, { count: true });
    if (p.video.frames !== s.frames) throw new Error(`${shotName(s)}: wrote ${p.video.frames} frames, expected ${s.frames}`);
    written.push({ index: s.index, name: shotName(s), file: f, frames: p.video.frames, bytes: p.size });
  }
  return written;
}

/** sheet.jpg: per shot, first / middle / last frame next to a label. */
export async function shotSheet(file, det, out) {
  const W = 180;
  const H = Math.round((W * det.watermark.cropHeight) / det.width / 2) * 2;
  const rows = det.shots;
  const graph = [`[0:v]${cropOf(det)}split=${rows.length}${rows.map((_, i) => `[r${i}]`).join("")}`];
  rows.forEach((s, i) => {
    const picks = [s.startFrame, Math.floor((s.startFrame + s.endFrame - 1) / 2), s.endFrame - 1];
    graph.push(`[r${i}]select='${picks.map((f) => `eq(n\\,${f})`).join("+")}',scale=${W}:${H},tile=3x1:padding=2[f${i}]`);
    const lines = [
      `${shotName(s)}${s.usable ? "" : "  NOT USED"}`,
      `${s.start.toFixed(2)} - ${s.end.toFixed(2)} s`,
      `${s.frames} frames  ${s.duration.toFixed(2)} s`,
      `${s.speed} motion ${s.motion}`,
      `before  ${s.before}`,
      `after  ${s.after}`,
      ...(s.usable ? [] : [s.reason]),
    ];
    graph.push(`color=c=${s.usable ? "0x202020" : "0x501818"}:s=320x${H}:d=1,format=yuv420p,${text(lines, { size: 18, gap: 26 })}[l${i}]`);
    graph.push(`[l${i}][f${i}]hstack[row${i}]`);
  });
  graph.push(rows.length > 1 ? `${rows.map((_, i) => `[row${i}]`).join("")}vstack=inputs=${rows.length}[v]` : `[row0]null[v]`);
  await ffmpeg(["-i", file, "-filter_complex", graph.join(";"), "-map", "[v]", "-frames:v", "1", "-fps_mode", "passthrough", "-q:v", "3", out], at());
  return out;
}

/** cuts.jpg: per boundary, the frames around it; dropped frames get a red frame. null when there are none. */
export async function cutsSheet(file, det, out) {
  const bs = det.boundaries;
  if (!bs.length) return null;
  const W = 120;
  const H = Math.round((W * det.watermark.cropHeight) / det.width / 2) * 2;
  const COLS = 16;
  const marks = bs.map((b) => `between(n\\,${b.dropStart}\\,${b.dropEnd - 1})`).join("+");
  const graph = [`[0:v]${cropOf(det)}drawbox=x=0:y=0:w=iw:h=ih:color=red:t=24:enable='${marks}',split=${bs.length}${bs.map((_, i) => `[r${i}]`).join("")}`];
  bs.forEach((b, i) => {
    let from = Math.max(0, b.dropStart - 2);
    let to = Math.min(det.frames - 1, b.dropEnd + 1);
    while (to - from + 1 > COLS) (b.dropEnd - b.dropStart > COLS - 4 ? (to -= 1) : (from += 1));
    const picks = Array.from({ length: to - from + 1 }, (_, k) => from + k);
    graph.push(`[r${i}]select='${picks.map((f) => `eq(n\\,${f})`).join("+")}',scale=${W}:${H},tile=${COLS}x1:padding=2[f${i}]`);
    const what = b.type === "flash" ? b.kind : b.soft ? "cut (2-frame)" : b.type;
    const lines = [
      `${what} at ${b.time} s`,
      `frame ${b.frame}${b.endFrame ? ` - ${b.endFrame - 1}` : ""}`,
      `frames ${from} - ${to} shown`,
      `dropped ${b.dropStart} - ${b.dropEnd - 1}`,
      b.score !== undefined ? `scdet ${b.score}  step ${b.step}` : `change ${b.change}  blend fit ${b.residual}`,
    ];
    graph.push(`color=c=0x202020:s=300x${H}:d=1,format=yuv420p,${text(lines, { size: 16, gap: 24 })}[l${i}]`);
    graph.push(`[l${i}][f${i}]hstack[row${i}]`);
  });
  graph.push(bs.length > 1 ? `${bs.map((_, i) => `[row${i}]`).join("")}vstack=inputs=${bs.length}[v]` : `[row0]null[v]`);
  await ffmpeg(["-i", file, "-filter_complex", graph.join(";"), "-map", "[v]", "-frames:v", "1", "-fps_mode", "passthrough", "-q:v", "3", out], at());
  return out;
}

/** check.mp4: the usable shots back to back at 540 px wide, labelled, 4 black frames between. */
export async function checkVideo(file, det, out) {
  const usable = det.shots.filter((s) => s.usable);
  if (!usable.length) return null;
  const W = 540;
  const H = Math.round((W * det.watermark.cropHeight) / det.width / 2) * 2;
  const fps = det.fps;
  const graph = [`[0:v]${cropOf(det)}split=${usable.length}${usable.map((_, i) => `[r${i}]`).join("")}`];
  const parts = [];
  usable.forEach((s, i) => {
    graph.push(`[r${i}]trim=start_frame=${s.startFrame}:end_frame=${s.endFrame},setpts=PTS-STARTPTS,scale=${W}:${H},setsar=1,format=yuv420p,${text([`${shotName(s)}  ${s.duration.toFixed(2)} s`], { size: 30 })}[c${i}]`);
    parts.push(`[c${i}]`);
    if (i < usable.length - 1) {
      graph.push(`color=c=black:s=${W}x${H}:r=${fps}:d=${(4 / fps).toFixed(4)},setsar=1,format=yuv420p[g${i}]`);
      parts.push(`[g${i}]`);
    }
  });
  graph.push(`${parts.join("")}concat=n=${parts.length}:v=1:a=0[v]`);
  await ffmpeg(["-i", file, "-filter_complex", graph.join(";"), "-map", "[v]", "-r", String(fps), "-c:v", "libx264", "-crf", "20", "-preset", "fast", "-pix_fmt", "yuv420p", "-an", "-movflags", "+faststart", out], at());
  return out;
}

/**
 * Detect and write everything into outDir. options go to detectShots (watermark, skipSeconds, overrides);
 * files: false skips the shot MP4s. Returns { det, files: { shots[], sheet, cuts, check, json }, seconds }.
 */
export async function splitClip(file, outDir, options = {}) {
  const t0 = Date.now();
  await fsp.mkdir(outDir, { recursive: true });
  const det = await detectShots(file, options);
  const tDetect = (Date.now() - t0) / 1000;
  const shots = options.files === false ? [] : await writeShots(file, det, path.join(outDir, "shots"));
  const sheet = await shotSheet(file, det, path.join(outDir, "sheet.jpg"));
  const cuts = await cutsSheet(file, det, path.join(outDir, "cuts.jpg"));
  const check = options.files === false ? null : await checkVideo(file, det, path.join(outDir, "check.mp4"));
  const seconds = { detect: +tDetect.toFixed(2), total: +((Date.now() - t0) / 1000).toFixed(2) };
  const json = path.join(outDir, "detect.json");
  await fsp.writeFile(json, JSON.stringify({ ...det, seconds, files: { shots: shots.map((s) => ({ ...s, file: path.relative(outDir, s.file) })), sheet: "sheet.jpg", cuts: cuts && "cuts.jpg", check: check && "check.mp4" } }, null, 2));
  return { det, files: { shots, sheet, cuts, check, json }, seconds };
}
