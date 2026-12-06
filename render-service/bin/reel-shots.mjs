// Stage 2.5 paid test: one multi-shot generation per task, downloaded, split into shots, sheets written.
// Nothing about the product or the shot wording is built in: the prompt comes from --prompt-file, with
// {product} and {seconds} filled in from --product and --seconds.
//
//   node bin/reel-shots.mjs --photo <file> [--photo <file> ...] --product "<text>" --prompt-file <file> --budget <usd> \
//        [--mode reference|first-frame] [--model <id>] [--seconds 10] [--resolution 768P] \
//        [--provider fal] [--usd-per-second <price>] [--extra '<json>'] [--name <task>] \
//        [--run <name>] [--dry-run] [--fresh] [--out <dir>]
//   node bin/reel-shots.mjs --tasks <file.json> --budget <usd> [--run <name>] [--dry-run]
//
// --budget caps the whole run (every task, and every invocation with the same --run name).
// --dry-run sends nothing and spends nothing: it prints each request (photos shortened) and the estimate.
// Several photos are sent in the order given: "Image 1", "Image 2" ... in the prompt (reference mode;
// first-frame mode takes exactly one).
// Each task is one generation (no automatic regeneration). A clip already generated with the same
// photo + prompt + settings is reused from the cache at $0 unless --fresh.
// Tasks file: { "tasks": [ { "name", "photos" (or "photo"), "product", "promptFile", "mode", "model", "seconds",
//   "resolution", "provider", "usdPerSecond", "extra" } ] }; paths are relative to the tasks file,
//   and command-line flags are the defaults for every task.
// Output: <out>/<run>/<task>/ raw.mp4, shots/, sheet.jpg, cuts.jpg, check.mp4, detect.json, task.json, log.txt
//         <out>/<run>/summary.json      (default out: $DATA_DIR/shots-test)
import crypto from "node:crypto";
import fs from "node:fs";
import fsp from "node:fs/promises";
import path from "node:path";
import { parseArgs } from "node:util";
import { config } from "../src/config.js";
import { probe } from "../src/media.js";
import { UserError } from "../src/template.js";
import { hashFile } from "../src/prep.js";
import { inspectPhoto, normalizePhoto, canvas916 } from "../src/photo.js";
import { fillPrompt } from "../src/prompt.js";
import { getProvider, providerNames } from "../src/providers/index.js";
import { runVideoTask } from "../src/generate.js";
import { reelSpend, spendSummary } from "../src/spend.js";
import { splitClip } from "../src/shotfiles.js";

const CACHE_VERSION = 2; // 2: several photos per task
const { values: a } = parseArgs({
  options: {
    photo: { type: "string", multiple: true },
    product: { type: "string" },
    "prompt-file": { type: "string" },
    mode: { type: "string" },
    model: { type: "string" },
    seconds: { type: "string" },
    resolution: { type: "string" },
    provider: { type: "string" },
    "usd-per-second": { type: "string" },
    extra: { type: "string" },
    name: { type: "string" },
    tasks: { type: "string" },
    run: { type: "string" },
    budget: { type: "string" },
    "dry-run": { type: "boolean", default: false },
    fresh: { type: "boolean", default: false },
    out: { type: "string" },
  },
});

const fail = (msg, code = 2) => {
  console.error(`error: ${msg}`);
  process.exit(code);
};
const dry = a["dry-run"];
const budget = a.budget === undefined ? null : Number(a.budget);
if (!dry && !(budget > 0)) fail("--budget <usd> is required for a real run (it caps the whole run); use --dry-run to see the requests first");
const run = a.run ?? new Date().toISOString().replace(/[-:]/g, "").slice(0, 15);
if (!/^[\w.-]{1,64}$/.test(run)) fail("--run: letters, digits, . _ - only");
const runDir = path.resolve(a.out ?? path.join(config.dataDir, "shots-test"), run);
const reelId = `shots-${run}`; // the ledger entry every task of this run is billed under

/** A path given on the command line or in a tasks file: as given, relative to `base`, or inside the inbox. */
function resolveInput(p, base, what) {
  if (!p) throw new UserError(`${what} is missing`);
  for (const c of [path.resolve(base, p), path.resolve(config.inboxDir, p)]) if (fs.existsSync(c) && fs.statSync(c).isFile()) return c;
  throw new UserError(`${what} not found: ${p}`);
}

function parseExtra(x) {
  if (x === undefined || x === null || x === "") return {};
  if (typeof x === "object") return x;
  try {
    return JSON.parse(x);
  } catch {
    throw new UserError(`--extra must be a JSON object, e.g. '{"prompt_optimizer": false}'`);
  }
}

// --- the task list (flags are the defaults for every task)
const defaults = {
  photos: a.photo,
  product: a.product,
  promptFile: a["prompt-file"],
  mode: a.mode,
  model: a.model,
  seconds: a.seconds,
  resolution: a.resolution,
  provider: a.provider,
  usdPerSecond: a["usd-per-second"],
  extra: a.extra,
};
let raw;
let base = process.cwd();
if (a.tasks) {
  let file;
  try {
    file = resolveInput(a.tasks, process.cwd(), "tasks file");
  } catch (e) {
    fail(e.message);
  }
  base = path.dirname(file);
  const j = JSON.parse(fs.readFileSync(file, "utf8"));
  raw = (Array.isArray(j) ? j : j.tasks ?? []).map((t) => ({ ...Object.fromEntries(Object.entries(defaults).filter(([, v]) => v !== undefined)), ...t }));
  if (!raw.length) fail("the tasks file has no tasks");
} else raw = [{ ...defaults, name: a.name }];

const tasks = [];
try {
  const names = new Set();
  for (const [i, t] of raw.entries()) {
    const providerName = t.provider ?? config.video.provider;
    if (!providerNames.includes(providerName)) throw new UserError(`task ${i + 1}: unknown provider "${providerName}" (${providerNames.join(", ")})`);
    const pv = getProvider(providerName);
    const modeName = t.mode ?? config.video.mode;
    const mode = config.video.modes[modeName];
    if (!mode) throw new UserError(`task ${i + 1}: unknown mode "${modeName}" (${Object.keys(config.video.modes).join(", ")})`);
    const model = t.model ?? config.video.models[providerName];
    if (!model) throw new UserError(`task ${i + 1}: no model given for ${providerName} (--model)`);
    const seconds = Number(t.seconds ?? config.video.seconds);
    if (!Number.isInteger(seconds) || seconds < 1 || seconds > 60) throw new UserError(`task ${i + 1}: seconds must be a whole number (got ${t.seconds})`);
    const resolution = t.resolution ?? config.video.resolution;
    const usdPerSecond = t.usdPerSecond === undefined || t.usdPerSecond === null || t.usdPerSecond === "" ? undefined : Number(t.usdPerSecond);
    if (usdPerSecond !== undefined && !(usdPerSecond > 0)) throw new UserError(`task ${i + 1}: --usd-per-second must be a positive number`);
    const extra = parseExtra(t.extra);
    const given = t.photos ?? (t.photo ? [t.photo] : []);
    if (!given.length) throw new UserError(`task ${i + 1}: no photo given`);
    if (mode.image === "canvas" && given.length !== 1) throw new UserError(`task ${i + 1}: ${modeName} mode takes exactly one photo (got ${given.length})`);
    const photos = given.map((f, k) => resolveInput(f, base, `task ${i + 1}: photo ${k + 1}`));
    const promptFile = resolveInput(t.promptFile, base, `task ${i + 1}: prompt file`);
    const prompt = fillPrompt(fs.readFileSync(promptFile, "utf8"), { product: t.product, seconds });
    let name = t.name ?? `${providerName}-${modeName}-${model.split("/").pop()}`.replace(/[^\w.-]+/g, "-");
    if (!/^[\w.-]{1,64}$/.test(name)) throw new UserError(`task ${i + 1}: name "${name}": letters, digits, . _ - only`);
    for (let k = 2; names.has(name); k++) name = `${t.name ?? name.replace(/-\d+$/, "")}-${k}`;
    names.add(name);
    tasks.push({ name, providerName, pv, modeName, mode, model, seconds, resolution, ratio: mode.sendRatio ? config.video.ratio : undefined, usdPerSecond, extra, photos, promptFile, product: t.product, prompt });
  }
} catch (e) {
  fail(e.message);
}

// --- per task: photo checks, price, reuse key
for (const t of tasks) {
  try {
    t.photoInfo = [];
    for (const f of t.photos) t.photoInfo.push(await inspectPhoto(f));
    // what each sent image is, for providers that price reference images by size (fal H3)
    t.imageInfo = t.mode.image === "canvas" ? [{ width: 1080, height: 1920 }] : t.photoInfo.map(({ width, height }) => ({ width, height }));
    t.estUsd = t.pv.cost({ model: t.model, resolution: t.resolution, seconds: t.seconds, images: t.photos.length, imageInfo: t.imageInfo, usdPerSecond: t.usdPerSecond });
  } catch (e) {
    fail(`${t.name}: ${e.message}`);
  }
  t.photoHashes = [];
  for (const f of t.photos) t.photoHashes.push(await hashFile(f));
  t.key = crypto
    .createHash("sha256")
    .update(JSON.stringify({ v: CACHE_VERSION, kind: "reel-shots", provider: t.providerName, model: t.model, mode: t.modeName, seconds: t.seconds, resolution: t.resolution, ratio: t.ratio ?? null, extra: t.extra, photoHashes: t.photoHashes, promptHash: t.prompt.hash }))
    .digest("hex")
    .slice(0, 32);
  t.cacheDir = path.join(config.genCacheDir, t.key);
  t.cached = !a.fresh && fs.existsSync(path.join(t.cacheDir, "meta.json"));
}

const usd = (n) => `$${n.toFixed(2)}`;
const spentBefore = reelSpend(reelId);
const toSpend = tasks.filter((t) => !t.cached).reduce((s, t) => s + t.estUsd, 0);

console.log(`run ${run}${dry ? " (DRY RUN: nothing is sent, nothing is spent)" : ""}; ${tasks.length} task(s); output ${runDir}`);
for (const t of tasks) {
  console.log(`\n[${t.name}] ${t.pv.label} ${t.model}, ${t.modeName} mode, ${t.seconds} s, ${t.resolution}${t.ratio ? `, ratio ${t.ratio}` : ""}`);
  t.photos.forEach((f, k) => console.log(`  Image ${k + 1}: ${path.basename(f)} ${t.photoInfo[k].width}x${t.photoInfo[k].height} (sha256 ${t.photoHashes[k].slice(0, 12)}…)`));
  console.log(`  prompt ${path.basename(t.promptFile)} (hash ${t.prompt.hash}), product "${t.product ?? ""}"`);
  console.log(`  ${t.cached ? `already generated (cache ${t.key.slice(0, 12)}): reused at $0` : `estimate ${usd(t.estUsd)}${t.usdPerSecond !== undefined ? ` (at ${t.usdPerSecond} USD/s given)` : ""}`}${t.mode.skipStartSeconds ? `; the first ${t.mode.skipStartSeconds} s (the photo) is not used` : ""}`);
  if (dry) {
    const images = t.photos.map((f, k) => ({ url: `<Image ${k + 1}: ${t.mode.image === "canvas" ? "9:16 canvas of " : ""}${path.basename(f)}, JPEG data URI>`, role: t.mode.role }));
    const preview = t.pv.requestBody({ model: t.model, prompt: t.prompt.text, images, seconds: t.seconds, resolution: t.resolution, ratio: t.ratio, extra: t.extra });
    console.log(`  request: ${preview.endpoint}\n${JSON.stringify(preview.body, null, 2).replace(/^/gm, "    ")}`);
    if (!t.pv.isConfigured()) console.log(`  note: no ${t.pv.label} key is set here (FAL_KEY)`);
  }
}
console.log(`\nto spend: up to ${usd(toSpend)}${budget ? `; budget ${usd(budget)} for run "${run}" (already spent in this run: ${usd(spentBefore)})` : ""}; today ${usd(spendSummary().todayUsd)} of the daily cap ${usd(config.spend.maxDailyUsd)}`);
if (dry) process.exit(0);

if (spentBefore + toSpend > budget + 1e-9) fail(`the estimates (${usd(toSpend)}) plus what this run already spent (${usd(spentBefore)}) exceed --budget ${usd(budget)}; nothing was sent`);
for (const t of tasks) if (!t.cached && !t.pv.isConfigured()) fail(`${t.name}: FAL_KEY is not set; nothing was sent`);
config.spend.maxJobUsd = budget; // the job cap now means: this whole run

// --- run every task (in parallel; reservations keep the budget exact)
async function runTask(t) {
  const dir = path.join(runDir, t.name);
  await fsp.rm(dir, { recursive: true, force: true });
  await fsp.mkdir(dir, { recursive: true });
  const logFile = path.join(dir, "log.txt");
  const log = (m) => fs.appendFileSync(logFile, `${new Date().toISOString()} ${m}\n`);
  const trace = (line) => log(`${t.pv.label} ${line}`); // raw responses only; never the key or the request body
  const out = { name: t.name, provider: t.providerName, model: t.model, mode: t.modeName, seconds: t.seconds, resolution: t.resolution, ratio: t.ratio ?? null, extra: t.extra, product: t.product ?? null, prompt: { file: path.basename(t.promptFile), hash: t.prompt.hash, text: t.prompt.text }, photos: t.photos.map((f, k) => ({ image: k + 1, file: path.basename(f), sha256: t.photoHashes[k].slice(0, 16), ...t.photoInfo[k] })), cacheKey: t.key, estUsd: t.estUsd, warnings: [] };
  const saveOut = () => fsp.writeFile(path.join(dir, "task.json"), JSON.stringify(out, null, 2));
  const rawFile = path.join(dir, "raw.mp4");
  const t0 = Date.now();
  try {
    if (t.cached) {
      const meta = JSON.parse(await fsp.readFile(path.join(t.cacheDir, "meta.json"), "utf8"));
      await fsp.copyFile(path.join(t.cacheDir, "raw.mp4"), rawFile);
      Object.assign(out, { status: "cached", usd: 0, originalUsd: meta.usd, taskId: meta.taskId, generatedAt: meta.createdAt, expandedPrompt: meta.expandedPrompt ?? null, seed: meta.seed ?? null });
      log(`reused the clip generated ${meta.createdAt} (task ${meta.taskId}); no ${t.pv.label} call`);
    } else {
      const gdir = path.join(dir, "input");
      await fsp.mkdir(gdir, { recursive: true });
      // each photo is copied into the task first: providers write their derived files next to the copy
      const copies = [];
      for (const [k, f] of t.photos.entries()) {
        const c = path.join(gdir, `image-${k + 1}${path.extname(f).toLowerCase() || ".jpg"}`);
        await fsp.copyFile(f, c);
        copies.push(c);
      }
      const files = t.mode.image === "canvas" ? [await canvas916((await normalizePhoto(copies[0], path.join(gdir, "image-1.norm.jpg"))).file, path.join(gdir, "canvas-9x16.jpg"))] : copies;
      const images = [];
      for (const f of files) images.push({ url: await t.pv.imageData(f), role: t.mode.role });
      const attempt = { n: 1 };
      out.attempt = attempt;
      const r = await runVideoTask({
        provider: t.pv,
        attempt,
        save: saveOut,
        log,
        trace,
        reelId,
        slot: t.name,
        model: t.model,
        resolution: t.resolution,
        seconds: t.seconds,
        prompt: t.prompt.text,
        images,
        imageInfo: t.imageInfo,
        ratio: t.ratio,
        extra: t.extra,
        usdPerSecond: t.usdPerSecond,
        dest: rawFile,
      });
      out.taskId = r.taskId;
      if (!r.ok) throw new UserError(`${t.name}: ${r.reason}; counted at the estimate, not retried`);
      Object.assign(out, { status: "generated", usd: r.usd, billedSeconds: r.billedSeconds });
      // fal returns the prompt it actually used when expansion is on (null when disabled), and the seed
      if (r.meta) Object.assign(out, { expandedPrompt: r.meta.expandedPrompt ?? null, seed: r.meta.seed ?? null });
      // keep it: the same photo + prompt + settings is reused at $0 (gen cache, GEN_CACHE_TTL_DAYS)
      const tmp = `${t.cacheDir}.tmp-${crypto.randomBytes(4).toString("hex")}`;
      await fsp.mkdir(tmp, { recursive: true });
      await fsp.copyFile(rawFile, path.join(tmp, "raw.mp4"));
      await fsp.writeFile(path.join(tmp, "meta.json"), JSON.stringify({ key: t.key, kind: "reel-shots", provider: t.providerName, model: t.model, mode: t.modeName, seconds: t.seconds, resolution: t.resolution, promptHash: t.prompt.hash, photoHashes: t.photoHashes, taskId: r.taskId, usd: r.usd, expandedPrompt: r.meta?.expandedPrompt ?? null, seed: r.meta?.seed ?? null, run, task: t.name, createdAt: new Date().toISOString() }, null, 2));
      await fsp.rename(tmp, t.cacheDir).catch(() => fsp.rm(tmp, { recursive: true, force: true }));
    }
    out.generationSeconds = +((Date.now() - t0) / 1000).toFixed(1);
    // the clip as delivered
    const p = await probe(rawFile, { count: true });
    const v = p.video;
    out.clip = { width: v.width, height: v.height, fps: +v.fps.toFixed(3), frames: v.frames, duration: +v.duration.toFixed(3), bytes: p.size, codec: v.codec };
    if (v.duration < t.seconds - 0.3) out.warnings.push(`clip is ${v.duration.toFixed(2)} s, asked for ${t.seconds} s`);
    if (v.height <= v.width || Math.abs(v.width / v.height - 9 / 16) / (9 / 16) > 0.1) out.warnings.push(`clip is ${v.width}x${v.height}, not 9:16`);
    // split
    const t1 = Date.now();
    const split = await splitClip(rawFile, dir, { skipSeconds: t.mode.skipStartSeconds });
    out.splitSeconds = +((Date.now() - t1) / 1000).toFixed(1);
    out.detection = { version: split.det.version, watermark: split.det.watermark.found, boundaries: split.det.boundaries.map((b) => ({ type: b.type === "flash" ? b.kind : b.type, frame: b.frame, time: b.time, dropped: [b.dropStart, b.dropEnd - 1] })), shots: split.det.shots.map((s) => ({ shot: `s${String(s.index).padStart(2, "0")}`, start: s.start, end: s.end, seconds: s.duration, usable: s.usable, speed: s.speed })), usable: split.det.usable };
    out.status = out.status === "cached" ? "done (cached clip)" : "done";
    log(`done: ${split.det.boundaries.length} boundaries, ${split.det.usable} usable shots`);
  } catch (e) {
    // runVideoTask records what a failed attempt counts as (estimate for failed/timed-out, $0 if never created)
    Object.assign(out, { status: "failed", error: e.message, usd: out.attempt?.usd ?? 0 });
    log(`FAILED: ${e.stack || e.message}`);
  }
  await saveOut();
  return out;
}

await fsp.mkdir(runDir, { recursive: true });
const results = await Promise.all(tasks.map(runTask));
const summary = { run, budgetUsd: budget, spentUsd: reelSpend(reelId), today: spendSummary(), tasks: results.map(({ prompt, ...r }) => ({ ...r, prompt: { file: prompt.file, hash: prompt.hash } })) };
await fsp.writeFile(path.join(runDir, "summary.json"), JSON.stringify(summary, null, 2));
console.log("");
console.table(results.map((r) => ({ task: r.name, status: r.status, usd: r.usd ?? 0, "gen s": r.generationSeconds ?? "-", clip: r.clip ? `${r.clip.width}x${r.clip.height} ${r.clip.duration}s` : "-", boundaries: r.detection ? r.detection.boundaries.map((b) => `${b.type}@${b.time}`).join(" ") || "none" : "-", "usable shots": r.detection?.usable ?? "-" })));
for (const r of results) {
  if (r.error) console.log(`${r.name}: ${r.error}`);
  for (const w of r.warnings ?? []) console.log(`${r.name}: warning: ${w}`);
}
console.log(`run "${run}" spent ${usd(summary.spentUsd)} of ${usd(budget)}; today ${usd(summary.today.todayUsd)}`);
console.log(`results: ${runDir} (per task: sheet.jpg, cuts.jpg, check.mp4, shots/, task.json, log.txt)`);
process.exitCode = results.every((r) => r.status !== "failed") ? 0 : 1;
