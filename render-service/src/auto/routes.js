// /auto-reel routes (all need the bearer token):
//   POST   /auto-reel/photos            {set, order?, base64 | url, name?, caption?}  -> add one photo to a set
//   GET    /auto-reel/photos/:set       every photo (number, size, caption) + previews of photos 1-3 (a reel's) + counts;
//                                        ?view=agent: previews of the newest 3 instead (what the agent looks at)
//   DELETE /auto-reel/photos/:set       empty a set
//   GET    /auto-reel/director-prompt   the director's system prompt (text)
//   POST   /auto-reel                   {photoSet | photos[], director, callbackUrl?, meta?} -> 202 {autoReelId}
//   GET    /auto-reel                   recent auto reels
//   GET    /auto-reel/:id               status, steps, cost, timings, result (the callback carries the same JSON)
//   GET    /auto-reel/:id/video | /preview | /log
import fs from "node:fs";
import fsp from "node:fs/promises";
import path from "node:path";
import { config, ROOT } from "../config.js";
import { UserError } from "../template.js";
import { checkInputRef, isUrl, materializeInput } from "../inputs.js";
import { inspectPhoto } from "../photo.js";
import { createJob, getJob, listJobs, queuePosition, jobDir, appendLog } from "../jobs.js";
import { reelSpend } from "../spend.js";
import { validateDirector, LIMITS } from "./director.js";
import { addPhoto, listSet, takeSet, clearSet, MAX_USED } from "./photosets.js";
import { clearLastPost, photoProtector } from "../profiles.js";
import { AUTO_STEPS } from "./pipeline.js";

export const DIRECTOR_PROMPT = path.join(ROOT, "director", "director-prompt.md");

/** The status JSON (GET /auto-reel/:id and the callback body). */
export function autoView(job) {
  const base = `${config.auto.baseUrl}/auto-reel/${job.id}`;
  const done = job.status === "done";
  return {
    autoReelId: job.id,
    status: job.status,
    step: job.step ?? null,
    steps: job.steps ?? Object.fromEntries(AUTO_STEPS.map((s) => [s, "pending"])),
    queuePosition: job.status === "queued" ? queuePosition(job.id) : null,
    meta: job.request.meta ?? null,
    director: job.director ?? { product: job.request.director?.product ?? null },
    photos: { used: job.request.photos.length, ignored: job.request.ignoredPhotos ?? 0 },
    generation: job.generation ? { cached: job.generation.cached, taskId: job.generation.taskId ?? null, usd: job.generation.usd ?? null } : null,
    shots: job.shots ?? null,
    cost: { usd: reelSpend(job.id) },
    result: done ? { videoUrl: `${base}/video`, previewUrl: `${base}/preview`, ...job.result } : null,
    error: job.error ?? null,
    warnings: job.warnings ?? [],
    timings: job.timings ?? {},
    createdAt: job.createdAt,
    finishedAt: job.finishedAt ?? null,
  };
}

function checkMeta(meta) {
  if (meta === undefined) return undefined;
  if (!meta || typeof meta !== "object" || Array.isArray(meta) || JSON.stringify(meta).length > 4096) throw new UserError("meta must be a JSON object under 4 KB (it is echoed back in the callback)");
  return meta;
}

/** Validate the request before a job exists; returns what createJob's prepare step needs. */
async function validateAutoReel(body) {
  if (!body || typeof body !== "object" || Array.isArray(body)) throw new UserError("body must be a JSON object");
  for (const k of Object.keys(body)) if (!["photoSet", "photos", "director", "callbackUrl", "meta"].includes(k)) throw new UserError(`unknown field "${k}"`);
  if ((body.photoSet === undefined) === (body.photos === undefined)) throw new UserError("give either photoSet or photos");
  let count;
  if (body.photoSet !== undefined) {
    const s = await listSet(body.photoSet, { previews: false });
    if (!s.count) throw new UserError(`photo set "${body.photoSet}" is empty (no photos received, or it expired)`);
    count = s.used;
  } else {
    if (!Array.isArray(body.photos) || body.photos.length < 1 || body.photos.length > MAX_USED) throw new UserError(`photos: 1-${MAX_USED} items`);
    for (const [i, p] of body.photos.entries()) {
      if (typeof p === "string") checkInputRef(p, `photos[${i}]`);
      else if (!(p && typeof p === "object" && typeof p.base64 === "string" && p.base64.length)) throw new UserError(`photos[${i}]: an http(s) URL, an inbox path, or {base64, name}`);
    }
    count = body.photos.length;
  }
  const director = validateDirector(body.director, count);
  if (body.callbackUrl !== undefined && !/^https?:\/\/\S+$/i.test(String(body.callbackUrl))) throw new UserError("callbackUrl must be an http(s) URL");
  return { director, meta: checkMeta(body.meta) };
}

/** Submit time: photos into the job (jobs/<id>/inputs), stored only as file name + hash (never a URL). */
async function storePhotos(body, id) {
  const dir = path.join(config.jobsDir, id, "inputs");
  let refs = [];
  let ignored = 0;
  if (body.photoSet !== undefined) {
    const t = await takeSet(body.photoSet, dir);
    ignored = t.ignored;
    refs = t.files.map((f) => ({ stored: path.relative(config.jobsDir, f).replace(/\\/g, "/"), name: path.basename(f), bytes: fs.statSync(f).size }));
    await appendLog(id, `photos: ${refs.length} from set ${body.photoSet}${ignored ? ` (${ignored} more ignored: max ${MAX_USED})` : ""}`);
  } else {
    await fsp.mkdir(dir, { recursive: true });
    for (const [i, p] of body.photos.entries()) {
      if (typeof p === "string" && isUrl(p)) refs.push(await materializeInput(p, id, `photo-${i + 1}`));
      else if (typeof p === "string") refs.push(p);
      else {
        const f = path.join(dir, `photo-${i + 1}.img`);
        const b = Buffer.from(p.base64.replace(/^data:[^,]*,/, ""), "base64");
        if (b.length > config.maxPhotoBytes) throw new UserError(`photos[${i}] is larger than ${config.maxPhotoBytes / 1048576} MB`);
        await fsp.writeFile(f, b);
        refs.push({ stored: path.relative(config.jobsDir, f).replace(/\\/g, "/"), name: String(p.name ?? `photo-${i + 1}`).replace(/[^\w.-]/g, "_").slice(-80), bytes: b.length });
      }
    }
    for (const [i, r] of refs.entries()) await inspectPhoto(typeof r === "string" ? checkInputRef(r, "photo").value : path.join(config.jobsDir, r.stored)).catch((e) => {
      throw new UserError(`photo ${i + 1}: ${e.message}`);
    });
    await appendLog(id, `photos: ${refs.length} received`);
  }
  return { refs, ignored };
}

/** Returns true when the request was handled. */
export async function handleAuto(req, res, parts, { send, readJson, sendFile, query }) {
  if (parts[0] !== "auto-reel") return false;
  const m = req.method;
  if (parts[1] === "director-prompt" && parts.length === 2 && m === "GET") {
    const text = await fsp.readFile(DIRECTOR_PROMPT, "utf8");
    res.writeHead(200, { "content-type": "text/markdown; charset=utf-8", "content-length": Buffer.byteLength(text) });
    res.end(text);
    return true;
  }
  if (parts[1] === "photos") {
    if (m === "POST" && parts.length === 2) {
      const b = await readJson(req, Math.ceil(config.maxPhotoBytes * 1.4) + 4096);
      if (!b || typeof b !== "object") throw new UserError("body must be a JSON object");
      for (const k of Object.keys(b)) if (!["set", "order", "base64", "url", "name", "caption"].includes(k)) throw new UserError(`unknown field "${k}"`);
      // a full set drops its oldest photo, never one of the shop's saved logos or templates
      return send(res, 200, await addPhoto(b.set, b, { protect: await photoProtector(b.set) })), true;
    }
    if (parts.length === 3 && m === "GET") return send(res, 200, await listSet(parts[2], { previews: query?.get("view") === "agent" ? "newest3" : "first3" })), true;
    if (parts.length === 3 && m === "DELETE") {
      const removed = await clearSet(parts[2]);
      await clearLastPost(parts[2]); // the chat's last post belonged to the old product
      return send(res, 200, { set: parts[2], count: 0, removed }), true;
    }
    return send(res, 404, { error: "not found" }), true;
  }
  if (parts.length === 1 && m === "POST") {
    const body = await readJson(req, (Math.ceil(config.maxPhotoBytes * 1.4) + 4096) * MAX_USED + 65536);
    const v = await validateAutoReel(body);
    const job = await createJob({ director: body.director, callbackUrl: body.callbackUrl, meta: v.meta }, "auto", async (id) => {
      const { refs, ignored } = await storePhotos(body, id);
      return { director: body.director, callbackUrl: body.callbackUrl, meta: v.meta, photos: refs, ignoredPhotos: ignored };
    });
    return send(res, 202, { autoReelId: job.id, status: job.status, queuePosition: queuePosition(job.id), statusUrl: `${config.auto.baseUrl}/auto-reel/${job.id}`, product: v.director.product, reelSeconds: v.director.reelSeconds }), true;
  }
  if (parts.length === 1 && m === "GET") {
    const list = listJobs().filter((j) => j.kind === "auto").slice(0, 50).map((j) => ({ id: j.id, status: j.status, step: j.step ?? null, createdAt: j.createdAt, finishedAt: j.finishedAt ?? null, error: j.error ?? null }));
    return send(res, 200, { autoReels: list }), true;
  }
  const job = parts[1] && /^[\w-]+$/.test(parts[1]) ? getJob(parts[1]) : null;
  if (!job || job.kind !== "auto") return send(res, 404, { error: "auto reel not found" }), true;
  if (m !== "GET") return send(res, 405, { error: "method not allowed" }), true;
  if (parts.length === 2) return send(res, 200, autoView(job)), true;
  const dir = path.join(jobDir(job.id), "reel");
  if (parts[2] === "video" && parts.length === 3) {
    if (job.status !== "done") return send(res, 409, { error: `auto reel is ${job.status}` }), true;
    return sendFile(res, path.join(dir, "video.mp4"), "video/mp4", `reel-${job.id}.mp4`), true;
  }
  if (parts[2] === "preview" && parts.length === 3) {
    if (job.status !== "done") return send(res, 409, { error: `auto reel is ${job.status}` }), true;
    return sendFile(res, path.join(dir, "preview.jpg"), "image/jpeg"), true;
  }
  if (parts[2] === "log" && parts.length === 3) return sendFile(res, path.join(jobDir(job.id), "log.txt"), "text/plain; charset=utf-8"), true;
  return send(res, 404, { error: "not found" }), true;
}

export { LIMITS };
