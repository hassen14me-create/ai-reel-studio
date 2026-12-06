// A coded video's input -> a finished video in outDir: project -> hyperframes check -> render -> loudness -> delivery encode
// -> size guard -> key frames (large enough to judge the Arabic shaping) and the safe-zone frames. Writes video.mp4,
// keyframes.jpg, safezone.jpg, timeline.json and summary.json. Same steps as the editor's renderReel, for a different project.
import fsp from "node:fs/promises";
import path from "node:path";
import { config } from "../config.js";
import { ffmpeg, probe } from "../media.js";
import { renderProject, deliveryEncode, sizeGuard } from "../render.js";
import { normalizeFinal } from "../audio.js";
import { hyperframesCheck } from "../edit/project.js";
import { SAFE } from "../edit/text.js";
import { buildCodedProject } from "./project.js";

const secs = (t) => +((Date.now() - t) / 1000).toFixed(1);

/** The moments worth looking at: the hook held, the landing, line 2, the shop name, the end card, the last second. */
export function keyMoments(tl) {
  const { t, length } = tl;
  const at = (s) => +Math.min(length - 0.1, s).toFixed(2);
  return [
    { what: "hook", t: at(t.hookIn + 1.1), boxes: ["hook"] },
    { what: "landing", t: at(t.land + 0.2), boxes: [] },
    { what: "line 2", t: at(t.middleIn + 1.5), boxes: ["middle"] },
    { what: "shop name + sheen", t: at(t.shopIn + 0.8), boxes: ["shop label"] },
    { what: "end card", t: at(t.btnIn + 1.4), boxes: ["end logo", "end name", "end button"] },
    { what: "last second", t: at(length - 0.8), boxes: ["end logo", "end name", "end button"] },
  ];
}

/**
 * input: { lines, shop, whatsapp, length?, accent? }; files: { product, logo?, music? } (absolute paths).
 * Returns the summary. Throws on any failure.
 */
export async function renderCoded(input, files, outDir, { name = "coded-video", log = () => {}, keep = false, onStep = () => {} } = {}) {
  const workDir = path.join(outDir, "work");
  await fsp.mkdir(workDir, { recursive: true });
  const T = Date.now();
  const timings = {};
  let t = Date.now();
  await onStep("build");
  const built = await buildCodedProject(input, files, workDir, { name, log });
  const tl = built.timeline;
  timings.build = secs(t);
  await fsp.writeFile(path.join(outDir, "timeline.json"), JSON.stringify(tl, null, 2));
  log(`coded video "${name}": ${tl.length} s at ${tl.fps} fps, ${tl.bpm} BPM; product ${tl.layout.product.w}x${tl.layout.product.h}; ${tl.textBoxes.length} text boxes, all inside the safe zone`);
  log(`music: ${built.music.mode ?? "normalised"} (${built.music.extended ? "extended" : "trimmed"} to ${tl.length} s)`);

  t = Date.now();
  const check = await hyperframesCheck(built.projectDir);
  timings.check = secs(t);
  log(`hyperframes check: ${check.ok ? "ok" : "FAILED"}\n${check.output}`);
  if (!check.ok) throw new Error("hyperframes check failed (see the log)");

  t = Date.now();
  await onStep("render");
  const raw = path.join(workDir, "render.mp4");
  const r = await renderProject(built.projectDir, raw, { varsFile: built.varsFile, fps: tl.fps, log });
  timings.render = secs(t);
  const frameCount = Math.round(tl.length * tl.fps);
  timings.secondsPerFrame = +(timings.render / frameCount).toFixed(3);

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

  // key frames, 3x2 at 540x960 (a 360x640 contact sheet is too small to judge Arabic letter shapes)
  t = Date.now();
  const moments = keyMoments(tl);
  const select = moments.map((m) => `eq(n\\,${Math.round(m.t * tl.fps)})`).join("+");
  await ffmpeg(["-i", video, "-vf", `select='${select}',scale=540:960,tile=3x2:padding=6:color=black`, "-fps_mode", "passthrough", "-frames:v", "1", "-q:v", "2", path.join(outDir, "keyframes.jpg")]);
  // safe-zone frames: the safe box in green, the text boxes of that moment in red
  const frames = [];
  for (const [i, m] of moments.entries()) {
    const boxes = tl.textBoxes.filter((b) => m.boxes.some((k) => b.what.startsWith(k)));
    const draw = [`drawbox=x=${SAFE.x0}:y=${SAFE.y0}:w=${SAFE.x1 - SAFE.x0}:h=${SAFE.y1 - SAFE.y0}:color=lime@0.9:t=6`, ...boxes.map((b) => `drawbox=x=${b.x0}:y=${b.y0}:w=${b.x1 - b.x0}:h=${b.y1 - b.y0}:color=red@0.9:t=4`)].join(",");
    const f = path.join(workDir, `sz-${i}.png`);
    await ffmpeg(["-ss", String(m.t), "-i", video, "-frames:v", "1", "-vf", `${draw},scale=360:640`, f], { low: false });
    frames.push(f);
  }
  await ffmpeg([...frames.flatMap((f) => ["-i", f]), "-filter_complex", `${frames.map((_, i) => `[${i}:v]`).join("")}hstack=inputs=${frames.length}`, "-q:v", "3", path.join(outDir, "safezone.jpg")]);
  timings.preview = secs(t);
  timings.total = secs(T);

  const p = await probe(video, { count: true });
  p.audio = (await probe(video)).audio;
  const summary = {
    name,
    video: "video.mp4",
    result: { bytes: p.size, mb: +(p.size / 1048576).toFixed(2), duration: +p.video.duration.toFixed(3), frames: p.video.frames, width: p.video.width, height: p.video.height, fps: p.video.fps, audio: Boolean(p.audio) },
    loudness: loud.after,
    delivery: enc,
    sizeGuard: size,
    renderSummary: r.summary,
    keyMoments: moments,
    textBoxes: tl.textBoxes,
    timings,
    warnings: tl.warnings,
    hyperframesCheck: check.output,
  };
  await fsp.writeFile(path.join(outDir, "summary.json"), JSON.stringify(summary, null, 2));
  if (!keep) await fsp.rm(workDir, { recursive: true, force: true });
  log(`done in ${timings.total} s (render ${timings.render} s = ${timings.secondsPerFrame} s/frame over ${frameCount} frames): ${summary.result.mb} MB, ${summary.result.duration} s, ${summary.result.width}x${summary.result.height} @${summary.result.fps}, audio ${summary.result.audio ? "yes" : "no"}`);
  return summary;
}
