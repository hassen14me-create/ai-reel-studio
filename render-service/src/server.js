// Render service HTTP API (internal only: reached from n8n at http://render-v2:8080).
//   GET  /spend             today's reel spend and the caps
//   /auto-reel/...          photos -> director JSON -> generated, split, edited reel (see src/auto/routes.js)
//   POST /cutout            a set photo with its background removed (ISNet, see src/cutout.js)
//   POST /design            the agent's HTML design -> PNG (post / story / square), sandboxed (see src/design.js)
//   GET  /design/:id/image  the PNG
//   GET  /pieces, /posts/...  the post builder: layered posts from coded pieces (see src/post-routes.js)
//   GET  /skills, /skills/:name   the agent's skill guides (agent-skills/*.md)
//   GET  /health            no auth
// Every route except /health needs "Authorization: Bearer $RENDER_TOKEN".
import crypto from "node:crypto";
import fs from "node:fs";
import fsp from "node:fs/promises";
import http from "node:http";
import path from "node:path";
import { config, ROOT } from "./config.js";
import { toolVersions } from "./media.js";
import { UserError } from "./template.js";
import { initJobs, queueState, appendLog, updateJob } from "./jobs.js";
import { runAutoReel } from "./auto/pipeline.js";
import { cleanup } from "./cleanup.js";
import { spendSummary } from "./spend.js";
import { handleAuto, autoView } from "./auto/routes.js";
import { cleanupSets } from "./auto/photosets.js";
import { handleDesign } from "./design-routes.js";
import { handleProfiles } from "./profile-routes.js";
import { handlePosts } from "./post-routes.js";
import { handleSkills, listSkills } from "./skills.js";
import { modelReady } from "./cutout.js";

const VERSION = JSON.parse(fs.readFileSync(path.join(ROOT, "package.json"), "utf8")).version;
const HF_VERSION = JSON.parse(fs.readFileSync(path.join(ROOT, "node_modules", "hyperframes", "package.json"), "utf8")).version;

if (!config.token || config.token.length < 16) {
  console.error("RENDER_TOKEN is required (at least 16 characters). Set it in /opt/render-v2/.env.");
  process.exit(1);
}
const tokenHash = crypto.createHash("sha256").update(config.token).digest();

function authorized(req) {
  const m = /^Bearer\s+(.+)$/i.exec(req.headers.authorization || "");
  if (!m) return false;
  return crypto.timingSafeEqual(crypto.createHash("sha256").update(m[1].trim()).digest(), tokenHash);
}

function send(res, status, body) {
  const data = JSON.stringify(body, null, 2);
  res.writeHead(status, { "content-type": "application/json; charset=utf-8", "content-length": Buffer.byteLength(data) });
  res.end(data);
}

async function readJson(req, limit = 256 * 1024) {
  let size = 0;
  const chunks = [];
  for await (const c of req) {
    size += c.length;
    if (size > limit) throw new UserError("request body too large");
    chunks.push(c);
  }
  try {
    return JSON.parse(Buffer.concat(chunks).toString("utf8") || "{}");
  } catch {
    throw new UserError("body is not valid JSON");
  }
}

async function sendFile(res, file, type, downloadName) {
  let st;
  try {
    st = await fsp.stat(file);
  } catch {
    return send(res, 404, { error: "file not found (job not done, or already cleaned up)" });
  }
  const headers = { "content-type": type, "content-length": st.size };
  if (downloadName) headers["content-disposition"] = `attachment; filename="${downloadName}"`;
  res.writeHead(200, headers);
  fs.createReadStream(file).pipe(res);
}

async function postCallback(job) {
  const url = job.request.callbackUrl;
  if (!url) return;
  const body = JSON.stringify(autoView(job));
  const delays = [0, 2000, 10000, 30000];
  let last = "";
  for (let i = 0; i < delays.length; i++) {
    if (delays[i]) await new Promise((r) => setTimeout(r, delays[i]));
    try {
      const r = await fetch(url, { method: "POST", headers: { "content-type": "application/json" }, body, signal: AbortSignal.timeout(15000) });
      if (r.ok) {
        await updateJob(job, { callback: { ok: true, status: r.status, attempts: i + 1 } });
        return appendLog(job.id, `callback POST ok (${r.status})`);
      }
      last = `HTTP ${r.status}`;
    } catch (e) {
      last = e.message;
    }
  }
  await updateJob(job, { callback: { ok: false, error: last, attempts: delays.length } });
  await appendLog(job.id, `callback POST failed: ${last}`);
}

let versions = null;

async function handle(req, res) {
  const url = new URL(req.url, "http://render-v2");
  const parts = url.pathname.split("/").filter(Boolean);

  if (req.method === "GET" && url.pathname === "/health") {
    versions ??= await toolVersions();
    let freeGb = null;
    try {
      const s = await fsp.statfs(config.dataDir);
      freeGb = +((s.bavail * s.bsize) / 1e9).toFixed(1);
    } catch {
      /* statfs unsupported */
    }
    const chrome = process.env.PRODUCER_HEADLESS_SHELL_PATH || process.env.HYPERFRAMES_BROWSER_PATH || null;
    return send(res, 200, {
      ok: true,
      service: "render",
      version: VERSION,
      hyperframes: HF_VERSION,
      ffmpeg: versions.ffmpeg,
      chrome: chrome ? { path: chrome, exists: fs.existsSync(chrome) } : "hyperframes-managed",
      queue: queueState(),
      spend: spendSummary(),
      cutout: { model: path.basename(config.cutoutModel), ready: modelReady() },
      diskFreeGb: freeGb,
      uptimeSeconds: Math.round(process.uptime()),
    });
  }

  if (!authorized(req)) return send(res, 401, { error: "missing or wrong bearer token" });

  if (req.method === "GET" && url.pathname === "/spend") return send(res, 200, spendSummary());
  if (await handleAuto(req, res, parts, { send, readJson, sendFile, query: url.searchParams })) return;
  if (await handleDesign(req, res, parts, { send, readJson, sendFile })) return;
  if (await handleProfiles(req, res, parts, { send, readJson, sendFile })) return;
  if (await handlePosts(req, res, parts, { send, readJson, sendFile, query: url.searchParams })) return;
  if (handleSkills(req, res, parts, { send })) return;
  return send(res, 404, { error: "not found" });
}

const server = http.createServer((req, res) => {
  handle(req, res).catch((e) => {
    if (res.headersSent) return res.destroy();
    if (e.userError) return send(res, 400, { error: e.message, ...(e.ar ? { ar: e.ar } : {}) });
    console.error(e);
    send(res, 500, { error: "internal error" });
  });
});
server.requestTimeout = 60_000;

for (const d of [config.jobsDir, config.cacheDir, config.genCacheDir, config.spendDir, config.inboxDir, config.photosetsDir, config.designsDir, config.profilesDir, config.sessionsDir]) fs.mkdirSync(d, { recursive: true });
listSkills(); // a malformed skill file stops the service here, not when the agent asks for it
const restored = await initJobs({ run: runAutoReel, finished: postCallback });
await cleanup();
setInterval(() => cleanup().catch((e) => console.error("cleanup failed:", e.message)), 6 * 3600 * 1000).unref();
setInterval(() => cleanupSets().catch((e) => console.error("photo set cleanup failed:", e.message)), 3600 * 1000).unref();

server.listen(config.port, config.host, () => {
  console.log(`render service ${VERSION} (hyperframes ${HF_VERSION}) on ${config.host}:${config.port}; data ${config.dataDir}; ${restored.total} job(s) on disk, ${restored.requeued} re-queued`);
});

for (const sig of ["SIGTERM", "SIGINT"]) {
  process.on(sig, () => {
    console.log(`${sig}: shutting down (an unfinished job is re-queued on next start)`);
    server.close();
    process.exit(0);
  });
}
