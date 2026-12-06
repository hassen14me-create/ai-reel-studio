// /auto-reel job: client photos + director JSON -> one fal H3 Max generation -> shots (detector) -> roles by order
// -> the Part B editor -> a finished reel. Steps: photos, generate, split, edit, render, post.
import crypto from "node:crypto";
import fs from "node:fs";
import fsp from "node:fs/promises";
import path from "node:path";
import { config } from "../config.js";
import { UserError } from "../template.js";
import { hashFile } from "../prep.js";
import { fetchInput } from "../inputs.js";
import { inspectPhoto, normalizePhoto, canvas916, uprightPhoto } from "../photo.js";
import { getProvider } from "../providers/index.js";
import { runVideoTask } from "../generate.js";
import { reelSpend } from "../spend.js";
import { splitClip } from "../shotfiles.js";
import { renderReel } from "../edit/render-reel.js";
import { DEFAULT_MUSIC } from "../edit/project.js";
import { jobDir, updateJob, appendLog, saveJob } from "../jobs.js";
import { validateDirector } from "./director.js";

export const AUTO_STEPS = ["photos", "generate", "split", "edit", "render", "post"];
const PIECE = 2.5; // shots longer than 2 x this are cut into pieces of at least this length
const secs = (t0) => +((Date.now() - t0) / 1000).toFixed(1);

/** Usable shots -> editor shots: long shots cut into pieces; roles by order, the longest piece as hero + end. */
export function shotRoles(shots) {
  const pieces = [];
  for (const s of shots) {
    const n = Math.max(1, Math.floor(s.duration / PIECE));
    const len = s.duration / n;
    for (let k = 0; k < n; k++) pieces.push({ id: `${s.name}${n > 1 ? String.fromCharCode(97 + k) : ""}`, path: s.file, range: [+(k * len).toFixed(3), +((k + 1) * len).toFixed(3)], speed: s.speed, len });
  }
  if (!pieces.length) return [];
  if (pieces.length === 1) return [{ ...pieces[0], roles: ["hook", "build", "hero", "end"] }];
  const later = pieces.slice(1);
  const hero = later.reduce((best, p) => (p.len >= best.len ? p : best), later[0]);
  return pieces.map((p, i) => ({ id: p.id, path: p.path, range: p.range, speed: p.speed, roles: p === hero ? ["hero", "end"] : i === 0 ? ["hook", "build"] : ["build"] }));
}

export async function runAutoReel(job) {
  const dir = jobDir(job.id);
  const log = (m) => appendLog(job.id, m);
  const save = () => saveJob(job);
  const t0 = Date.now();
  const timings = { queueWait: +((Date.parse(job.startedAt) - Date.parse(job.createdAt)) / 1000).toFixed(2) };
  job.steps = Object.fromEntries(AUTO_STEPS.map((s) => [s, "pending"]));
  job.warnings = [];
  const step = (s) => {
    for (const [k, v] of Object.entries(job.steps)) if (v === "running") job.steps[k] = "done";
    if (s in job.steps) job.steps[s] = "running";
    return updateJob(job, { status: s === "photos" || s === "generate" ? "generating" : s === "split" || s === "edit" ? "preparing" : "rendering", step: s, timings });
  };
  try {
    const req = job.request;
    const d = validateDirector(req.director, req.photos.length);

    // 1. photos, in the director's order (Image 1 = the first in image_order)
    await step("photos");
    const files = [];
    for (const [i, ref] of req.photos.entries()) {
      let f = (await fetchInput(ref, path.join(dir, "inputs"), `photo-${i + 1}`)).file;
      if (path.relative(dir, f).startsWith("..")) {
        // an inbox file: work on a copy, never on the original
        const copy = path.join(dir, "inputs", `photo-${i + 1}${path.extname(f)}`);
        await fsp.mkdir(path.dirname(copy), { recursive: true });
        await fsp.copyFile(f, copy);
        f = copy;
      }
      const u = await uprightPhoto(f); // set photos are upright already; photos given directly may carry EXIF rotation
      if (u.rotated) log(`photo ${i + 1}: turned upright (EXIF orientation ${u.orientation})`);
      files.push(f);
    }
    const ordered = d.imageOrder.map((i) => files[i]);
    const infos = [];
    for (const f of ordered) infos.push(await inspectPhoto(f));
    job.director = { product: d.product, styles: d.styles, mode: d.mode, imageOrder: d.imageOrder.map((i) => i + 1), seconds: d.seconds, reelSeconds: d.reelSeconds, promptHash: d.promptHash };

    // 2. one generation (cached by photos + prompt + settings: a retry of the same request costs $0)
    await step("generate");
    let t = Date.now();
    const pv = getProvider(config.auto.provider);
    const mode = config.video.modes[d.mode];
    const a = config.auto;
    const ratio = mode.sendRatio ? a.ratio : undefined;
    const photoHashes = [];
    for (const f of ordered) photoHashes.push(await hashFile(f));
    const key = crypto.createHash("sha256").update(JSON.stringify({ v: 1, kind: "auto", provider: pv.name, model: a.model, mode: d.mode, seconds: d.seconds, resolution: a.resolution, ratio: ratio ?? null, extra: a.extra, photoHashes, promptHash: d.promptHash })).digest("hex").slice(0, 32);
    const cacheDir = path.join(config.genCacheDir, key);
    const raw = path.join(dir, "raw.mp4");
    if (fs.existsSync(path.join(cacheDir, "meta.json"))) {
      const meta = JSON.parse(await fsp.readFile(path.join(cacheDir, "meta.json"), "utf8"));
      await fsp.copyFile(path.join(cacheDir, "raw.mp4"), raw);
      job.generation = { cached: true, taskId: meta.taskId, originalUsd: meta.usd, usd: 0 };
      log(`generation: reused the clip made ${meta.createdAt} (task ${meta.taskId}); no ${pv.label} call`);
    } else {
      const inDir = path.join(dir, "gen");
      await fsp.mkdir(inDir, { recursive: true });
      const sources = [];
      for (const [k, f] of ordered.entries()) {
        const c = path.join(inDir, `image-${k + 1}${path.extname(f).toLowerCase() || ".jpg"}`);
        await fsp.copyFile(f, c);
        sources.push(c);
      }
      const sent = mode.image === "canvas" ? [await canvas916((await normalizePhoto(sources[0], path.join(inDir, "image-1.norm.jpg"))).file, path.join(inDir, "canvas-9x16.jpg"))] : sources;
      const images = [];
      for (const f of sent) images.push({ url: await pv.imageData(f), role: mode.role });
      const imageInfo = mode.image === "canvas" ? [{ width: 1080, height: 1920 }] : infos.map(({ width, height }) => ({ width, height }));
      const attempt = { n: 1 };
      job.generation = { cached: false, attempt };
      const r = await runVideoTask({
        provider: pv, attempt, save, log, trace: (line) => log(`${pv.label} ${line}`), reelId: job.id, slot: "auto",
        model: a.model, resolution: a.resolution, seconds: d.seconds, prompt: d.filledPrompt, images, imageInfo, ratio, extra: a.extra, dest: raw,
      });
      if (!r.ok) throw new UserError(`generation failed: ${r.reason}; counted at the estimate, not retried`);
      Object.assign(job.generation, { taskId: r.taskId, usd: r.usd, expandedPrompt: r.meta?.expandedPrompt ?? null, seed: r.meta?.seed ?? null });
      const tmp = `${cacheDir}.tmp-${crypto.randomBytes(4).toString("hex")}`;
      await fsp.mkdir(tmp, { recursive: true });
      await fsp.copyFile(raw, path.join(tmp, "raw.mp4"));
      await fsp.writeFile(path.join(tmp, "meta.json"), JSON.stringify({ key, kind: "auto", model: a.model, mode: d.mode, seconds: d.seconds, promptHash: d.promptHash, photoHashes, taskId: r.taskId, usd: r.usd, reel: job.id, createdAt: new Date().toISOString() }, null, 2));
      await fsp.rename(tmp, cacheDir).catch(() => fsp.rm(tmp, { recursive: true, force: true }));
    }
    timings.generate = secs(t);
    await save();

    // 3. split into shots
    await step("split");
    t = Date.now();
    const split = await splitClip(raw, path.join(dir, "split"), { skipSeconds: mode.skipStartSeconds });
    const det = split.det;
    const usable = det.shots.filter((s) => s.usable).map((s) => ({ ...s, name: `s${String(s.index).padStart(2, "0")}`, file: split.files.shots.find((w) => w.index === s.index).file }));
    job.shots = { boundaries: det.boundaries.map((b) => ({ type: b.type === "flash" ? b.kind : b.type, time: b.time })), usable: usable.map((s) => ({ shot: s.name, seconds: s.duration, speed: s.speed })) };
    timings.split = secs(t);
    if (!usable.length) throw new UserError("the generated clip has no usable shot (all shorter than 0.5 s)");
    const shots = shotRoles(usable);
    job.shots.roles = shots.map((s) => ({ id: s.id, range: s.range, roles: s.roles }));
    log(`shots: ${usable.length} usable (${det.boundaries.length} boundaries) -> ${shots.length} editor piece(s): ${shots.map((s) => `${s.id} ${s.roles.join("+")}`).join(", ")}`);
    await save();

    // 4-6. edit + render + post; footage too thin for the length -> try 2 s shorter, down to 12 s
    const base = { name: job.id, music: { path: DEFAULT_MUSIC, bpm: 120 }, accent: d.accent ?? "#c9a35b", shots, photos: [{ id: "photo", path: ordered[0], move: "push" }], words: d.words, offer: d.offer, endcard: d.endcard };
    let summary = null;
    for (let L = d.reelSeconds; L >= 12; L -= 2) {
      try {
        summary = await renderReel({ ...base, length: L }, path.join(dir, "reel"), { log, onStep: step });
        if (L !== d.reelSeconds) job.warnings.push(`reel shortened to ${L} s: not enough footage for ${d.reelSeconds} s`);
        break;
      } catch (e) {
        if (!(e.userError && /not enough footage/.test(e.message)) || L - 2 < 12) throw e;
        log(`${e.message}; trying ${L - 2} s`);
      }
    }
    job.warnings.push(...summary.warnings);
    Object.assign(timings, { edit: summary.timings.build, render: summary.timings.render, post: summary.timings.post, total: secs(t0) });
    for (const k of Object.keys(job.steps)) job.steps[k] = "done";
    await updateJob(job, {
      status: "done",
      step: null,
      finishedAt: new Date().toISOString(),
      timings,
      spend: { reelUsd: reelSpend(job.id) },
      result: { durationSeconds: summary.result.duration, sizeBytes: summary.result.bytes, width: summary.result.width, height: summary.result.height, fps: summary.result.fps, audio: summary.result.audio, loudness: summary.loudness },
    });
    log(`done in ${timings.total} s (${summary.result.mb} MB, ${summary.result.duration} s), spend $${reelSpend(job.id).toFixed(2)}`);
  } catch (e) {
    timings.total = secs(t0);
    const msg = e.userError ? e.message : `internal error: ${e.message}`;
    log(`FAILED: ${e.stack || e.message}`);
    for (const [k, v] of Object.entries(job.steps)) if (v === "running") job.steps[k] = "failed";
    await updateJob(job, { status: "failed", finishedAt: new Date().toISOString(), timings, spend: { reelUsd: reelSpend(job.id) }, error: msg.slice(0, 2000) });
  }
}
