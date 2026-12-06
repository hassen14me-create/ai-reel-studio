// A resolved reel spec -> a finished reel in outDir: project (buildReelProject) -> hyperframes check -> render ->
// loudness -> delivery encode -> size guard -> preview sheet + safe-zone frame. Shared by bin/make-reel.mjs and
// the /auto-reel job. Writes video.mp4, preview.jpg, safezone.jpg, timeline.json, summary.json into outDir.
import fsp from "node:fs/promises";
import path from "node:path";
import { config } from "../config.js";
import { ffmpeg, probe } from "../media.js";
import { renderProject, deliveryEncode, sizeGuard, contactSheet } from "../render.js";
import { normalizeFinal } from "../audio.js";
import { buildReelProject, hyperframesCheck } from "./project.js";
import { SAFE } from "./text.js";

const secs = (t) => +((Date.now() - t) / 1000).toFixed(1);

/** Returns the summary (also written to summary.json). Throws on any failure. */
export async function renderReel(spec, outDir, { log = () => {}, keep = false, onStep = () => {} } = {}) {
  const workDir = path.join(outDir, "work");
  await fsp.mkdir(workDir, { recursive: true });
  const T = Date.now();
  const timings = {};
  log(`reel ${spec.name}: ${spec.length} s at ${spec.music?.bpm ?? 120} BPM, ${spec.shots.length} shot(s), ${spec.photos?.length ?? 0} photo(s)`);
  let t = Date.now();
  await onStep("edit");
  const built = await buildReelProject(spec, workDir, { log });
  Object.assign(timings, built.timings, { build: secs(t) });
  const tl = built.timeline;
  await fsp.writeFile(path.join(outDir, "timeline.json"), JSON.stringify(tl, null, 2));
  log(`timeline: ${Object.entries(tl.sections).map(([k, [x, y]]) => `${k} ${x}-${y}`).join(" | ")}; ${tl.cuts.length} cuts, ${tl.texts.length} text moments`);
  for (const w of tl.warnings) log(`warning: ${w}`);
  log(`music: ${built.music.extended ? `extended (${built.music.extended.repeats} repeat(s) of ${built.music.extended.section.start}-${built.music.extended.section.end} s)` : "trimmed"} to ${tl.length} s`);

  t = Date.now();
  const check = await hyperframesCheck(built.projectDir);
  timings.check = secs(t);
  log(`hyperframes check: ${check.ok ? "ok" : "FAILED"}\n${check.output}`);
  if (!check.ok) throw new Error("hyperframes check failed (see the log)");

  t = Date.now();
  await onStep("render");
  const raw = path.join(workDir, "render.mp4");
  const r = await renderProject(built.projectDir, raw, { varsFile: built.varsFile, fps: 24, log });
  timings.render = secs(t);

  t = Date.now();
  await onStep("post");
  const norm = path.join(workDir, "normalized.mp4");
  const loud = await normalizeFinal(raw, norm);
  const deliv = path.join(workDir, "delivery.mp4");
  const enc = config.deliveryKbps > 0 ? await deliveryEncode(norm, deliv, { workDir }) : null;
  const video = path.join(outDir, "video.mp4");
  const size = await sizeGuard(enc ? deliv : norm, video);
  if (!size.reencoded) await fsp.rename(enc ? deliv : norm, video);
  timings.post = secs(t);

  // preview: one frame per section; safe-zone frame: text moments with the safe box (green) and text boxes (red)
  t = Date.now();
  const mid = ([x, y]) => +((x + y) / 2).toFixed(2);
  const times = Object.values(tl.sections).map(mid).slice(0, 6);
  if (times.length < 6) times.push(+(tl.length - 0.5).toFixed(2));
  await contactSheet(video, path.join(outDir, "preview.jpg"), times, 24);
  const moments = [
    ...tl.texts.map((x) => ({ at: +(x.t + Math.min(0.9, x.dur / 2)).toFixed(2), boxes: tl.textBoxes.filter((b) => b.what.includes(`at ${x.t} s`)) })),
    { at: +(tl.endcard.t + 2.6).toFixed(2), boxes: tl.textBoxes.filter((b) => !b.what.startsWith('"')) },
  ].slice(0, 6);
  const frames = [];
  for (const [i, mo] of moments.entries()) {
    const f = path.join(workDir, `sz-${i}.png`);
    const draw = [`drawbox=x=${SAFE.x0}:y=${SAFE.y0}:w=${SAFE.x1 - SAFE.x0}:h=${SAFE.y1 - SAFE.y0}:color=lime@0.9:t=6`, ...mo.boxes.map((b) => `drawbox=x=${b.x0}:y=${b.y0}:w=${b.x1 - b.x0}:h=${b.y1 - b.y0}:color=red@0.9:t=4`)].join(",");
    await ffmpeg(["-ss", String(mo.at), "-i", video, "-frames:v", "1", "-vf", `${draw},scale=360:640`, f], { low: false });
    frames.push(f);
  }
  if (frames.length) await ffmpeg([...frames.flatMap((f) => ["-i", f]), "-filter_complex", frames.length > 1 ? `${frames.map((_, i) => `[${i}:v]`).join("")}hstack=inputs=${frames.length}` : "null", "-q:v", "3", path.join(outDir, "safezone.jpg")], { low: false });
  timings.preview = secs(t);
  timings.total = secs(T);

  const p = await probe(video, { count: true });
  p.audio = (await probe(video)).audio; // the frame count probe only reads the video stream
  const summary = {
    name: spec.name,
    video: "video.mp4",
    result: { bytes: p.size, mb: +(p.size / 1048576).toFixed(1), duration: +p.video.duration.toFixed(3), frames: p.video.frames, width: p.video.width, height: p.video.height, fps: p.video.fps, audio: Boolean(p.audio) },
    loudness: loud.after,
    music: built.music.extended ? { extended: built.music.extended } : { trimmed: true },
    delivery: enc,
    sizeGuard: size,
    renderSummary: r.summary,
    prepared: built.prepared,
    timings,
    warnings: tl.warnings,
    hyperframesCheck: check.output,
  };
  await fsp.writeFile(path.join(outDir, "summary.json"), JSON.stringify(summary, null, 2));
  if (!keep) await fsp.rm(workDir, { recursive: true, force: true });
  log(`done in ${timings.total} s: ${summary.result.mb} MB, ${summary.result.duration} s, ${summary.result.width}x${summary.result.height} @${summary.result.fps}, audio ${summary.result.audio ? "yes" : "no"}`);
  log(`timings: ${JSON.stringify(timings)}`);
  return summary;
}
