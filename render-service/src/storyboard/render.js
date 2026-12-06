// A storyboard video: the Python engine (python/render_storyboard.py, skia) draws the frames and synthesizes the soundtrack
// to the storyboard; this side muxes them, sets the loudness, makes the delivery encode, guards the size and writes the
// key frames. Same last steps as the editor's renderReel and the coded video's renderCoded.
import { spawn } from "node:child_process";
import fsp from "node:fs/promises";
import path from "node:path";
import { config, ROOT } from "../config.js";
import { ffmpeg, probe } from "../media.js";
import { deliveryEncode, sizeGuard } from "../render.js";
import { normalizeFinal } from "../audio.js";
import { checkDigitsTyped } from "../slots.js";
import { UserError } from "../template.js";

export const ENGINE_DIR = path.join(ROOT, "python");
export const ENGINE = path.join(ENGINE_DIR, "render_storyboard.py");

/** The Python that has the engine's packages: STORYBOARD_PYTHON (the image sets /opt/storyboard/bin/python), else python3. */
export const enginePython = (env = process.env) => env.STORYBOARD_PYTHON || "python3";

const secs = (t) => +((Date.now() - t) / 1000).toFixed(1);

/**
 * Run the engine with `args`; resolves with its summary (the last stdout line, JSON). A storyboard that breaks a rule
 * exits 2 with {error, problems} on stderr: that becomes a UserError carrying the problems.
 */
export function runEngine(args, { log = () => {}, python = enginePython(), script = ENGINE, env = process.env } = {}) {
  return new Promise((resolve, reject) => {
    const p = spawn(python, [script, ...args], { cwd: path.dirname(script), env: { ...env, PYTHONIOENCODING: "utf-8" } });
    let out = "";
    let err = "";
    let line = "";
    p.stdout.on("data", (d) => {
      out += d;
      line += d;
      const parts = line.split("\n");
      line = parts.pop();
      for (const l of parts) if (l && !l.startsWith("{")) log(`engine: ${l.trim()}`);
    });
    p.stderr.on("data", (d) => (err += d));
    p.on("error", (e) => reject(new Error(`could not start the storyboard engine (${python}): ${e.message}; set STORYBOARD_PYTHON`)));
    p.on("close", (code) => {
      if (code === 2) {
        let j = null;
        try { j = JSON.parse(err.trim().split("\n").pop()); } catch { /* not the engine's own error line */ }
        if (j?.problems) {
          const e = new UserError(`storyboard: ${j.problems.join("; ")}`);
          e.problems = j.problems;
          return reject(e);
        }
      }
      if (code !== 0) return reject(new Error(`storyboard engine exited with ${code}: ${err.trim().slice(-1500)}`));
      const last = out.trim().split("\n").pop();
      try { resolve(JSON.parse(last)); } catch { reject(new Error(`storyboard engine: no summary on stdout (${last?.slice(0, 200)})`)); }
    });
  });
}

/** [where, text] for every text of a storyboard that shows on screen (the end card's name, phone and address are the profile's). */
export function storyboardTexts(sb) {
  const out = [];
  const add = (w, v) => typeof v === "string" && v && out.push([w, v]);
  (sb.scenes ?? []).forEach((s, i) => {
    const w = `scenes[${i}]`;
    (Array.isArray(s.words) ? s.words : []).forEach((x, k) => add(`${w}.words[${k}]`, x));
    for (const k of ["sub", "label", "title", "price", "unit", "summary", "cta"]) add(`${w}.${k}`, s[k]);
    add(`${w}.callout`, s.callout);
    (Array.isArray(s.callouts) ? s.callouts : []).forEach((c, k) => add(`${w}.callouts[${k}].label`, c?.label));
    (Array.isArray(s.lines) ? s.lines : []).forEach((x, k) => add(`${w}.lines[${k}]`, x));
    (Array.isArray(s.info) ? s.info : []).forEach((x, k) => add(`${w}.info[${k}].text`, x?.text));
  });
  (sb.overlays ?? []).forEach((o, j) => add(`overlays[${j}].text`, o?.text));
  return out;
}

/** The service's digit guard on a storyboard: every number on screen is one Hassan typed ("typed"), or the shop's phone. */
export function checkStoryboardDigits(sb, profile) {
  const allowed = [profile?.contact?.phone, profile?.contact?.whatsapp].filter(Boolean);
  for (const [what, v] of storyboardTexts(sb)) checkDigitsTyped(v, sb.typed ?? "", allowed, `storyboard ${what}`);
}

/** The engine's render arguments; inputs.track (a checked track.json) cuts the video to that track (track mode). */
export function engineArgs(inputs, engineDir, { workers } = {}) {
  const args = ["render", "--storyboard", inputs.storyboard, "--analysis", inputs.analysis, "--photo", inputs.photo, "--profile", inputs.profile, "--out", engineDir];
  if (inputs.track) args.push("--track", inputs.track);
  if (inputs.sources) args.push("--sources", inputs.sources);
  if (workers) args.push("--workers", String(workers));
  return args;
}

/**
 * inputs: { storyboard, analysis, photo, profile, track?, sources? } (paths; sources: the other photos of a version-3 storyboard). Writes <outDir>/video.mp4, keyframes.jpg,
 * timeline.json, events.json, summary.json. Returns the summary. Numbers on screen go through the digit guard first (the
 * engine checks them again, with the rest of its rules). The loudness pass below (-14 LUFS, -1 dBTP) is the last step
 * for the pack's music and for a track alike.
 */
export async function renderStoryboard(inputs, outDir, { name = "storyboard-video", log = () => {}, keep = false, workers } = {}) {
  const workDir = path.join(outDir, "work");
  const engineDir = path.join(workDir, "engine");
  const readJson = async (f) => JSON.parse(await fsp.readFile(f, "utf8"));
  checkStoryboardDigits(await readJson(inputs.storyboard), await readJson(inputs.profile));
  await fsp.mkdir(engineDir, { recursive: true });
  const T = Date.now();
  const timings = {};
  let t = Date.now();
  const engine = await runEngine(engineArgs(inputs, engineDir, { workers }), { log });
  timings.engine = secs(t);
  log(`engine: ${engine.length} s, ${engine.frames} frames at ${engine.fps} fps, ${engine.layout} layout, ${engine.sound_events} sound events; render ${engine.timings.video} s = ${engine.timings.seconds_per_frame} s/frame with ${engine.timings.workers} workers`);
  if (engine.track) log(`track: ${engine.track.track} at ${engine.track.tempo} bpm ${engine.track.meter}, from ${engine.track.start} s, drop at ${engine.track.drop_at} s (hook ends ${engine.track.hook_end} s), end: ${engine.track.end}${engine.track.end === "ending" ? ` at ${engine.track.jump} s, end card moved ${engine.track.card_shift} s` : ""}`);
  for (const f of ["timeline.json", "events.json"]) await fsp.copyFile(path.join(engineDir, f), path.join(outDir, f));

  t = Date.now();
  const raw = path.join(workDir, "raw.mov");
  await ffmpeg(["-i", path.join(engineDir, "video_only.mp4"), "-i", path.join(engineDir, "audio.wav"), "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "pcm_s16le", raw]);
  const norm = path.join(workDir, "normalized.mp4");
  const loud = await normalizeFinal(raw, norm);
  const deliv = path.join(workDir, "delivery.mp4");
  const enc = config.deliveryKbps > 0 ? await deliveryEncode(norm, deliv, { workDir }) : null;
  const video = path.join(outDir, "video.mp4");
  const size = await sizeGuard(enc ? deliv : norm, video);
  if (!size.reencoded) await fsp.rename(enc ? deliv : norm, video);
  timings.post = secs(t);

  // key frames, one row at 360x640 (each scene once it has settled, then the end card)
  t = Date.now();
  const select = engine.key_moments.map((m) => `eq(n\\,${Math.round(m.t * engine.fps)})`).join("+");
  await ffmpeg(["-i", video, "-vf", `select='${select}',scale=360:640,tile=${engine.key_moments.length}x1:padding=6:color=black`, "-fps_mode", "passthrough", "-frames:v", "1", "-q:v", "2", path.join(outDir, "keyframes.jpg")]);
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
    engine,
    keyMoments: engine.key_moments,
    timings: { ...timings, secondsPerFrame: engine.timings.seconds_per_frame, workers: engine.timings.workers },
  };
  await fsp.writeFile(path.join(outDir, "summary.json"), JSON.stringify(summary, null, 2));
  if (!keep) await fsp.rm(workDir, { recursive: true, force: true });
  log(`done in ${timings.total} s: ${summary.result.mb} MB, ${summary.result.duration} s, ${summary.result.width}x${summary.result.height} @${summary.result.fps}, audio ${summary.result.audio ? "yes" : "no"}, ${loud.after?.integratedLufs} LUFS`);
  return summary;
}
