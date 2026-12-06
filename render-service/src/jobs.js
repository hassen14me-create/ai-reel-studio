// Job store (one JSON file per job on the data volume) and a single-worker FIFO queue.
import crypto from "node:crypto";
import fs from "node:fs";
import fsp from "node:fs/promises";
import path from "node:path";
import { config } from "./config.js";

const jobs = new Map();
const queue = [];
let running = null;
let runner = null;
let onFinished = null;

export const jobDir = (id) => path.join(config.jobsDir, id);

function newId() {
  const d = new Date().toISOString().replace(/[-:T]/g, "").slice(0, 14); // yyyymmddhhmmss
  return `${d.slice(0, 8)}-${d.slice(8)}-${crypto.randomBytes(3).toString("hex")}`;
}

// Saves of one job are chained, so parallel slot updates can't interleave their writes.
const saving = new Map();
function save(job) {
  const run = async () => {
    const file = path.join(jobDir(job.id), "job.json");
    const tmp = `${file}.${crypto.randomBytes(4).toString("hex")}.tmp`;
    await fsp.writeFile(tmp, JSON.stringify(job, null, 2));
    await fsp.rename(tmp, file);
  };
  const next = (saving.get(job.id) ?? Promise.resolve()).then(run, run);
  saving.set(job.id, next.catch(() => {}));
  return next;
}

export const saveJob = save;

export async function appendLog(id, msg) {
  const line = `${new Date().toISOString()} ${msg}\n`;
  await fsp.appendFile(path.join(jobDir(id), "log.txt"), line).catch(() => {});
}

export const getJob = (id) => jobs.get(id);
export const listJobs = () => [...jobs.values()].sort((a, b) => (a.createdAt < b.createdAt ? 1 : -1));
export const queueState = () => ({ running: running?.id ?? null, queued: queue.length });
export const queuePosition = (id) => {
  const i = queue.indexOf(id);
  return i < 0 ? null : i + 1;
};
export const forgetJob = (id) => jobs.delete(id);

/**
 * prepare(id) runs before the job is saved or queued (submit-time downloads) and returns the request
 * to store. If it throws, the job never exists and the caller gets the error.
 */
export async function createJob(request, kind = "auto", prepare) {
  const id = newId();
  await fsp.mkdir(jobDir(id), { recursive: true });
  let stored = request;
  if (prepare) {
    try {
      stored = await prepare(id);
    } catch (e) {
      await fsp.rm(jobDir(id), { recursive: true, force: true });
      throw e;
    }
  }
  const job = { id, kind, status: "queued", step: null, attempts: 0, createdAt: new Date().toISOString(), request: stored, timings: {}, warnings: [] };
  await save(job);
  jobs.set(id, job);
  queue.push(id);
  await appendLog(id, `queued (position ${queue.length})`);
  setImmediate(pump);
  return job;
}

export async function updateJob(job, patch) {
  Object.assign(job, patch);
  await save(job);
}

/** Load jobs from disk; unfinished ones go back on the queue (up to maxAttempts). */
export async function initJobs({ run, finished }) {
  runner = run;
  onFinished = finished;
  await fsp.mkdir(config.jobsDir, { recursive: true });
  const restored = [];
  for (const id of fs.readdirSync(config.jobsDir)) {
    const file = path.join(jobDir(id), "job.json");
    if (!fs.existsSync(file)) continue;
    let job;
    try {
      job = JSON.parse(fs.readFileSync(file, "utf8"));
    } catch {
      continue;
    }
    jobs.set(job.id, job);
    if (job.status === "done" || job.status === "failed") continue;
    if (job.attempts >= config.maxAttempts) {
      await updateJob(job, { status: "failed", finishedAt: new Date().toISOString(), error: `interrupted ${job.attempts} times (service restarted during the job)` });
      continue;
    }
    if (job.status !== "queued") await appendLog(job.id, `service restarted during "${job.status}"; re-queued`);
    job.status = "queued";
    job.step = null;
    restored.push(job);
  }
  restored.sort((a, b) => (a.createdAt < b.createdAt ? -1 : 1)).forEach((j) => queue.push(j.id));
  setImmediate(pump);
  return { total: jobs.size, requeued: restored.length };
}

async function pump() {
  if (running || !queue.length || !runner) return;
  const job = jobs.get(queue.shift());
  if (!job) return setImmediate(pump);
  running = job;
  try {
    await updateJob(job, { attempts: job.attempts + 1, startedAt: new Date().toISOString(), error: undefined });
    await runner(job);
  } catch (e) {
    // runner records failures itself; this only guards against bugs in it
    await updateJob(job, { status: "failed", finishedAt: new Date().toISOString(), error: e.message }).catch(() => {});
  } finally {
    running = null;
    if (onFinished) onFinished(job).catch(() => {});
    setImmediate(pump);
  }
}
