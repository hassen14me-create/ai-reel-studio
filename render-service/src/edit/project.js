// Reel spec -> a renderable HyperFrames project: prepare media (cached), assemble the timeline, lay out the
// text inside the safe zone, check everything, write templates/blocks-v1 + media + index.html + music.
import fs from "node:fs";
import fsp from "node:fs/promises";
import path from "node:path";
import { config } from "../config.js";
import { run } from "../media.js";
import { deriveAccent, UserError } from "../template.js";
import { assemble, checkTimeline } from "./assemble.js";
import { layoutText, layoutEndcard, checkSafeZone } from "./text.js";
import { prepShot, photoClip } from "./shots.js";
import { buildMusic } from "./music.js";
import { buildIndexHtml } from "./blocks.js";

export const BLOCKS_DIR = path.join(config.templatesDir, "blocks-v1");
// the placeholder track (120 BPM, 18 s); licensed tracks are passed as music.src
export const DEFAULT_MUSIC = path.join(config.templatesDir, "blocks-v1", "assets", "audio", "placeholder-music.flac");

async function mapLimit(items, limit, fn) {
  const out = new Array(items.length);
  let next = 0;
  await Promise.all(
    Array.from({ length: Math.min(limit, items.length) }, async () => {
      while (next < items.length) {
        const i = next++;
        out[i] = await fn(items[i], i);
      }
    }),
  );
  return out;
}

const HEX = /^#[0-9a-fA-F]{6}$/;

/** Validate the spec's shape (files are resolved by the caller: shots[].path, photos[].path, music.path). */
export function checkSpec(spec) {
  if (!spec || typeof spec !== "object") throw new UserError("spec must be a JSON object");
  if (!/^[\w.-]{1,64}$/.test(spec.name ?? "")) throw new UserError("spec.name: letters, digits, . _ - only");
  if (!Array.isArray(spec.shots) || !spec.shots.length) throw new UserError("spec.shots must list at least one shot");
  const ids = new Set();
  for (const s of spec.shots) {
    if (!/^[\w-]{1,32}$/.test(s.id ?? "") || ids.has(s.id)) throw new UserError(`shot id "${s.id}" missing, invalid or repeated`);
    ids.add(s.id);
    if (!Array.isArray(s.roles) || !s.roles.length) throw new UserError(`shot ${s.id}: roles must list hook / build / hero / end`);
    for (const r of s.roles) if (!["hook", "build", "hero", "end"].includes(r)) throw new UserError(`shot ${s.id}: unknown role "${r}"`);
    if (s.range && !(Array.isArray(s.range) && s.range.length === 2 && s.range[1] > s.range[0] && s.range[0] >= 0)) throw new UserError(`shot ${s.id}: range must be [start, end] in seconds`);
  }
  if (spec.accent !== undefined && !HEX.test(spec.accent)) throw new UserError("accent must be a #rrggbb colour");
  if (!spec.endcard?.title || !spec.endcard?.cta) throw new UserError("endcard needs a title and a cta");
  for (const w of spec.words ?? []) if (typeof w !== "string" || /[<>{}]/.test(w)) throw new UserError(`word "${w}" is not plain text`);
}

/**
 * Build the project. spec (resolved): { name, length, music: { path, bpm, beatOffset, offset, loop }, accent,
 * shots: [{ id, path, roles, range?, speed? }], photos: [{ id, path, move }], words, offer, endcard }.
 * Returns { projectDir, varsFile, timeline, media facts, timings, warnings }.
 */
export async function buildReelProject(spec, workDir, { log = () => {} } = {}) {
  checkSpec(spec);
  const timings = {};
  let t0 = Date.now();
  const projectDir = path.join(workDir, "project");
  await fsp.rm(projectDir, { recursive: true, force: true });
  await fsp.mkdir(path.join(projectDir, "assets", "shots"), { recursive: true });
  await fsp.mkdir(path.join(projectDir, "assets", "photos"), { recursive: true });
  await fsp.mkdir(path.join(projectDir, "assets", "audio"), { recursive: true });

  // 1. prepare every distinct shot file once (several shot entries may be ranges of one file)
  const files = [...new Map(spec.shots.map((s) => [s.path, s])).values()];
  const prepared = await mapLimit(files, config.prepConcurrency, (s) => prepShot(s.path, { speed: s.speed, log }));
  const byPath = new Map(files.map((s, i) => [s.path, prepared[i]]));
  timings.prep = { wall: +((Date.now() - t0) / 1000).toFixed(1), shots: Object.fromEntries(files.map((s, i) => [path.basename(path.dirname(path.dirname(s.path))) + "/" + path.basename(s.path), prepared[i].cached ? "cached" : prepared[i].seconds])) };
  const avail = Object.fromEntries(spec.shots.map((s) => [s.id, byPath.get(s.path).duration - 0.05]));
  const shots = spec.shots.map((s) => ({ ...s, range: s.range ?? [0, avail[s.id]] }));

  // 2. assemble
  const tl = assemble({ ...spec, shots }, avail);
  tl.accent = (spec.accent ?? "#c9a35b").toLowerCase();
  const tc = checkTimeline(tl);
  tl.warnings.push(...tc.warnings);
  const problems = [...tc.problems];

  // 3. footage ranges inside the prepared files (media-start + on-screen duration x rate)
  const whipIn = new Set(tl.transitions.filter((x) => x.kind === "whip").map((x) => x.in));
  const whipOut = new Set(tl.transitions.filter((x) => x.kind === "whip").map((x) => x.out));
  for (const c of tl.cuts.filter((x) => x.kind === "shot")) {
    const visible = c.dur + (whipIn.has(c.id) ? 0.15 : 0) + (whipOut.has(c.id) ? 0.15 : 0);
    const reads = c.srcStart + visible * c.speed;
    const have = byPath.get(spec.shots.find((s) => s.id === c.shot).path).duration;
    if (reads > have + 1e-6) problems.push(`${c.id} (${c.t} s) reads shot ${c.shot} to ${reads.toFixed(3)} s but it is ${have.toFixed(3)} s long`);
  }

  // 4. text layout + safe zone
  const boxes = [];
  for (const x of tl.texts) {
    const lay = layoutText(BLOCKS_DIR, x.text, x.style);
    Object.assign(x, { size: lay.size, top: lay.top, height: lay.height });
    boxes.push({ what: `"${x.text}" at ${x.t} s`, ...lay.box });
  }
  const end = layoutEndcard(BLOCKS_DIR, tl.endcard);
  boxes.push(...end.boxes);
  problems.push(...checkSafeZone(boxes));
  tl.textBoxes = boxes.map((b) => ({ ...b, x0: Math.round(b.x0), x1: Math.round(b.x1), y0: Math.round(b.y0), y1: Math.round(b.y1) }));
  if (problems.length) throw new UserError(`the edit doesn't check out: ${problems.join("; ")}`);

  // 5. photo clips (offer section + the incoming whip)
  t0 = Date.now();
  const media = { shots: {}, photos: {} };
  for (const s of spec.shots) {
    const p = byPath.get(s.path);
    const rel = `assets/shots/${p.hash.slice(0, 12)}.mp4`;
    media.shots[s.id] = rel;
    if (!fs.existsSync(path.join(projectDir, rel))) await linkOrCopy(p.file, path.join(projectDir, rel));
  }
  // one clip per photo, long enough for its longest use (offer, and the end card when it falls back to the photo)
  const photoUse = {};
  for (const c of tl.cuts.filter((x) => x.kind === "photo")) photoUse[c.photo] = Math.max(photoUse[c.photo] ?? 0, c.dur);
  for (const [pid, dur] of Object.entries(photoUse)) {
    const ph = spec.photos.find((p) => p.id === pid);
    const clip = await photoClip(ph.path, { seconds: Math.ceil(dur + 1), log });
    const rel = `assets/photos/${clip.hash.slice(0, 12)}-${Math.ceil(dur + 1)}s.mp4`;
    media.photos[pid] = rel;
    await linkOrCopy(clip.file, path.join(projectDir, rel));
  }
  timings.photos = +((Date.now() - t0) / 1000).toFixed(1);

  // 6. music bed
  t0 = Date.now();
  const m = spec.music ?? {};
  const music = await buildMusic(m.path ?? DEFAULT_MUSIC, path.join(projectDir, "assets", "audio", "music.wav"), { length: tl.length, bpm: tl.bpm, beatOffset: m.beatOffset ?? 0, offset: m.offset ?? 0, loop: m.loop });
  timings.music = +((Date.now() - t0) / 1000).toFixed(1);

  // 7. the project: blocks-v1 (compositions, fonts, GSAP, SFX) + index.html + variables
  await fsp.cp(path.join(BLOCKS_DIR, "compositions"), path.join(projectDir, "compositions"), { recursive: true });
  for (const d of ["fonts", "sfx"]) await fsp.cp(path.join(BLOCKS_DIR, "assets", d), path.join(projectDir, "assets", d), { recursive: true });
  await fsp.copyFile(path.join(BLOCKS_DIR, "assets", "gsap.min.js"), path.join(projectDir, "assets", "gsap.min.js"));
  const shades = deriveAccent(tl.accent);
  await fsp.writeFile(path.join(projectDir, "index.html"), buildIndexHtml(tl, media, { titleSize: end.titleSize, ctaSize: end.ctaSize, contactSize: end.contactSize, shades }));
  await fsp.writeFile(path.join(projectDir, "hyperframes.json"), JSON.stringify({ name: spec.name }, null, 2));
  const varsFile = path.join(workDir, "variables.json");
  await fsp.writeFile(varsFile, JSON.stringify({ accent: tl.accent }, null, 2));
  return { projectDir, varsFile, timeline: tl, music, prepared: Object.fromEntries(files.map((s, i) => [s.id, { duration: prepared[i].duration, smooth: prepared[i].smooth, cached: prepared[i].cached }])), timings };
}

async function linkOrCopy(from, to) {
  await fsp.mkdir(path.dirname(to), { recursive: true });
  try {
    await fsp.link(from, to);
  } catch {
    await fsp.copyFile(from, to);
  }
}

/** HyperFrames' own lint of the generated project. Returns { ok, output }. */
export async function hyperframesCheck(projectDir) {
  try {
    const r = await run(process.execPath, [config.hyperframesBin, "check", projectDir], { low: false, env: { DO_NOT_TRACK: "1", CI: "1", NO_COLOR: "1" } });
    return { ok: true, output: (r.stdout + r.stderr).trim().split("\n").slice(-12).join("\n") };
  } catch (e) {
    return { ok: false, output: String(e.stderr || e.message).trim().split("\n").slice(-20).join("\n") };
  }
}
