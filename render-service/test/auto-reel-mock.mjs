// /auto-reel end to end against the mock fal (no money): photo set (album, > 3 photos), director JSON (the
// example from director/director-prompt.md), generation, split, edit, render, callback.
// Needs test/fixtures/mock (make-mock-clips.mjs) and test/fixtures/scenes (make-scene-fixtures.mjs).
// usage: node test/auto-reel-mock.mjs [--only=A1,A3]      output: test/out/auto/
import { spawn } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import fsp from "node:fs/promises";
import http from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { ffmpeg, probe } from "../src/media.js";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "..");
const OUT = path.join(HERE, "out", "auto");
const DATA = path.join(OUT, "data");
const MOCK = "http://127.0.0.1:9399";
const SVC = "http://127.0.0.1:8092";
const CB = "http://127.0.0.1:9397";
const TOKEN = crypto.randomBytes(20).toString("hex");
const FAKE_BOT = "888000111:AAF-FAKE_bot_TOKEN-do-not-store";
const only = (process.argv.find((x) => x.startsWith("--only=")) || "").slice(7).split(",").filter(Boolean);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const H = { authorization: `Bearer ${TOKEN}`, "content-type": "application/json" };
const PROMPT = fs.readFileSync(path.join(ROOT, "director", "director-prompt.md"), "utf8");
const director = () => JSON.parse(PROMPT.match(/```json\n([\s\S]*?)\n```/)[1]);

await fsp.rm(OUT, { recursive: true, force: true });
await fsp.mkdir(path.join(OUT, "photos"), { recursive: true });
// three different test photos (+ the first again as a 4th) from the mock fixtures
const P = [path.join(HERE, "fixtures", "mock", "photo.jpg"), path.join(HERE, "fixtures", "mock", "still.jpg"), path.join(OUT, "photos", "third.jpg")];
await ffmpeg(["-i", P[1], "-vf", "crop=600:900:60:200", "-q:v", "3", P[2]], { low: false });
const b64 = (f) => fs.readFileSync(f).toString("base64");

// callback receiver + a Telegram-like file server (URLs carry a fake bot token)
const callbacks = [];
const rawCallbacks = [];
http
  .createServer((req, res) => {
    const m = req.url.match(/\/file\/bot[^/]+\/photos\/(\d)\.jpg$/);
    if (req.method === "GET" && m) {
      res.writeHead(200, { "content-type": "image/jpeg" });
      return res.end(fs.readFileSync(P[Number(m[1]) - 1]));
    }
    let b = "";
    req.on("data", (d) => (b += d)).on("end", () => {
      rawCallbacks.push(b);
      callbacks.push(JSON.parse(b));
      res.end("ok");
    });
  })
  .listen(9397, "127.0.0.1");

const procs = [];
function start(args, env, logName) {
  const p = spawn(process.execPath, args, { cwd: ROOT, env: { ...process.env, ...env }, stdio: ["ignore", "pipe", "pipe"] });
  const log = fs.createWriteStream(path.join(OUT, logName), { flags: "a" });
  p.stdout.pipe(log);
  p.stderr.pipe(log);
  procs.push(p);
  return p;
}
async function waitUp(url) {
  for (let i = 0; i < 60; i++) {
    try {
      if ((await fetch(url)).ok) return;
    } catch {}
    await sleep(250);
  }
  throw new Error(`${url} did not come up`);
}
let svc = null;
async function startService(extra = {}) {
  if (svc) {
    svc.kill();
    await sleep(800);
  }
  svc = start(["src/server.js"], {
    PORT: "8092", HOST: "127.0.0.1", DATA_DIR: DATA, RENDER_TOKEN: TOKEN, INTERNAL_BASE_URL: SVC,
    FAL_KEY: "mock-fal-key", FAL_BASE_URL: `${MOCK}/fal`, FAL_POLL_S: "1", FAL_TASK_TIMEOUT_S: "8", MAX_DAILY_SPEND_USD: "1000",
    ...extra,
  }, "service.log");
  await waitUp(`${SVC}/health`);
}
const api = async (p, body) => (await fetch(MOCK + p, { method: body ? "POST" : "GET", body: body ? JSON.stringify(body) : undefined })).json();
const svcJson = async (method, p, body) => {
  const r = await fetch(SVC + p, { method, headers: H, body: body ? JSON.stringify(body) : undefined });
  return { status: r.status, body: r.headers.get("content-type")?.includes("json") ? await r.json() : await r.text() };
};
async function waitReel(id) {
  for (;;) {
    await sleep(1500);
    const v = (await svcJson("GET", `/auto-reel/${id}`)).body;
    if (v.status === "done" || v.status === "failed") {
      for (let i = 0; i < 20 && !callbacks.find((c) => c.autoReelId === id); i++) await sleep(250);
      return { v, cb: callbacks.find((c) => c.autoReelId === id) };
    }
  }
}

const rows = [];
const fails = [];
const check = (id, cond, what) => {
  if (!cond) fails.push(`${id}: ${what}`);
};
async function scenario(id, what, fn) {
  if (only.length && !only.includes(id)) return;
  await api("/__mock/reset");
  const t0 = Date.now();
  let note = "";
  try {
    note = (await fn()) ?? "";
  } catch (e) {
    fails.push(`${id}: threw ${e.stack}`);
  }
  const s = await api("/__mock/stats");
  rows.push({ test: id, what, falCalls: s.falCreate + s.falRejected, secs: Math.round((Date.now() - t0) / 1000), note: String(note).slice(0, 110) });
}

try {
  start(["test/mock-minimax.mjs", path.join(HERE, "fixtures", "mock"), "9399"], {}, "mock.log");
  await waitUp(`${MOCK}/__mock/stats`);
  await startService();

  await scenario("A0", "director prompt served; bad requests -> 400", async () => {
    const p = await svcJson("GET", "/auto-reel/director-prompt");
    check("A0", p.status === 200 && p.body.includes("# Example") && p.body.includes("`image_order`"), "director prompt not served");
    const empty = await svcJson("POST", "/auto-reel", { photoSet: "tg-none", director: director(), callbackUrl: `${CB}/cb` });
    check("A0", empty.status === 400 && /empty/.test(empty.body.error), `empty set: ${JSON.stringify(empty.body)}`);
    const bad = await svcJson("POST", "/auto-reel", { photos: [`${CB}/file/bot${FAKE_BOT}/photos/1.jpg`], director: { ...director(), mode: "cinematic" }, callbackUrl: `${CB}/cb` });
    check("A0", bad.status === 400 && /mode/.test(bad.body.error) && /image_order/.test(bad.body.error), `bad director: ${JSON.stringify(bad.body)}`);
    const heic = await svcJson("POST", "/auto-reel/photos", { set: "tg-heic", base64: Buffer.from("\0\0\0\x18ftypheic\0\0\0\0mif1heic").toString("base64") });
    check("A0", heic.status === 400 && /HEIC/.test(heic.body.error), `heic: ${JSON.stringify(heic.body)}`);
    return `${empty.body.error.slice(0, 50)} | ${bad.body.error.slice(0, 50)}`;
  });

  let first = null;
  await scenario("A1", "album of 4 photos (sent at once) -> first 3 used; 4-cut clip -> reel + callback", async () => {
    const set = "tg-555";
    // Telegram delivers album photos as separate messages, nearly at once and out of order
    const adds = await Promise.all([3, 1, 4, 2].map((n) => svcJson("POST", "/auto-reel/photos", { set, order: 1000 + n, base64: b64(P[(n - 1) % 3]), name: `p${n}.jpg` })));
    check("A1", adds.every((a) => a.status === 200), `adds: ${JSON.stringify(adds.map((a) => a.body))}`);
    const ls = await svcJson("GET", `/auto-reel/photos/${set}`);
    // every photo is listed (numbered); previews of photos 1-3, the ones the reel uses
    const withPreview = ls.body.photos.filter((p) => /^data:image\/jpeg;base64,/.test(p.preview ?? "")).map((p) => p.number);
    check("A1", ls.body.count === 4 && ls.body.used === 3 && ls.body.ignored === 1 && ls.body.photos.length === 4 && withPreview.join(",") === "1,2,3", `list: ${JSON.stringify({ ...ls.body, photos: ls.body.photos?.map((p) => p.width) })}`);
    check("A1", ls.body.photos[0].width === 768 && ls.body.photos[1].width === 720, "photos not in message order");
    await api("/__mock/script", { any: ["reel:cuts4"] });
    const r = await svcJson("POST", "/auto-reel", { photoSet: set, director: director(), callbackUrl: `${CB}/cb`, meta: { chatId: 555 } });
    check("A1", r.status === 202 && r.body.reelSeconds === 16, `submit: ${JSON.stringify(r.body)}`);
    const after = await svcJson("GET", `/auto-reel/photos/${set}`);
    check("A1", after.body.count === 0, "the set was not emptied when the reel started");
    const { v, cb } = await waitReel(r.body.autoReelId);
    first = v;
    check("A1", v.status === "done", `status ${v.status} ${v.error}`);
    check("A1", cb?.status === "done" && cb.meta?.chatId === 555 && cb.result?.videoUrl === `${SVC}/auto-reel/${v.autoReelId}/video`, `callback ${JSON.stringify(cb)?.slice(0, 300)}`);
    check("A1", Math.abs(v.cost.usd - 0.8) < 1e-9 && v.photos.ignored === 1, `cost ${v.cost.usd}, photos ${JSON.stringify(v.photos)}`);
    check("A1", v.shots?.usable.length === 5 && v.result?.durationSeconds === 16, `shots ${JSON.stringify(v.shots?.usable)} result ${JSON.stringify(v.result)}`);
    const [mt] = await api("/__mock/tasks");
    check("A1", mt?.refHashes?.length === 2 && mt.expansion === "disabled" && mt.duration === 10 && mt.ratio === "9:16", `fal request ${JSON.stringify(mt)}`);
    const vid = await fetch(`${SVC}/auto-reel/${v.autoReelId}/video`, { headers: H });
    const file = path.join(OUT, "A1-reel.mp4");
    await fsp.writeFile(file, Buffer.from(await vid.arrayBuffer()));
    const p = await probe(file);
    check("A1", vid.status === 200 && Math.abs(p.duration - 16) < 0.1 && p.audio, `video ${vid.status} ${p.duration} audio ${!!p.audio}`);
    return `${v.shots.usable.length} shots -> ${v.result.durationSeconds} s, ${(v.result.sizeBytes / 1048576).toFixed(1)} MB, $${v.cost.usd}, ${v.timings.total} s`;
  });

  await scenario("A2", "photos as Telegram-style URLs (bot token); one-take clip -> pieces -> reel; token stored nowhere", async () => {
    await api("/__mock/script", { any: ["reel:nocut"] });
    const d = { ...director(), product: "men's suede loafer (A2)" };
    const r = await svcJson("POST", "/auto-reel", { photos: [`${CB}/file/bot${FAKE_BOT}/photos/2.jpg`, `${CB}/file/bot${FAKE_BOT}/photos/1.jpg`], director: d, callbackUrl: `${CB}/cb`, meta: { chatId: 777 } });
    check("A2", r.status === 202, `submit ${JSON.stringify(r.body)}`);
    const { v } = await waitReel(r.body.autoReelId);
    check("A2", v.status === "done" && v.shots?.usable.length === 1 && v.shots.roles.length >= 3, `status ${v.status} ${v.error} shots ${JSON.stringify(v.shots)}`);
    const dir = path.join(DATA, "jobs", v.autoReelId);
    const places = { "job.json": fs.readFileSync(path.join(dir, "job.json"), "utf8"), "log.txt": fs.readFileSync(path.join(dir, "log.txt"), "utf8"), "service.log": fs.readFileSync(path.join(OUT, "service.log"), "utf8"), callback: rawCallbacks.find((b) => b.includes(v.autoReelId)) ?? "" };
    for (const [w, t] of Object.entries(places)) check("A2", !t.includes("AAF-FAKE") && !t.includes("/file/bot"), `bot token or URL leaked into ${w}`);
    return `1 shot -> ${v.shots.roles.map((s) => `${s.id}:${s.roles.join("+")}`).join(" ")}; ${v.result?.durationSeconds} s`;
  });

  await scenario("A3", "fal generation fails -> failed callback, counted at the estimate", async () => {
    await api("/__mock/script", { any: ["fail"] });
    const r = await svcJson("POST", "/auto-reel", { photos: [{ base64: b64(P[2]), name: "x.jpg" }], director: { ...director(), image_order: [1], images: [{ image: 1, shows: "the loafer" }], prompt: director().prompt.replace(/ Image 2 shows the same \{product\} from above, looking down at the toe\. Both images/, " Both images") }, callbackUrl: `${CB}/cb`, meta: { chatId: 3 } });
    check("A3", r.status === 202, `submit ${JSON.stringify(r.body)}`);
    const { v, cb } = await waitReel(r.body.autoReelId);
    check("A3", v.status === "failed" && /generation failed/.test(v.error) && Math.abs(v.cost.usd - 0.8) < 1e-9, `status ${v.status} ${v.error} cost ${v.cost.usd}`);
    check("A3", cb?.status === "failed" && cb.error === v.error && cb.meta?.chatId === 3, "no failed callback with the error");
    return v.error;
  });

  await scenario("A4", "the same request again (photos as base64) -> generation reused, $0", async () => {
    const set = "tg-556";
    for (const [k, n] of [1, 2, 3].entries()) await svcJson("POST", "/auto-reel/photos", { set, order: k, base64: b64(P[n - 1]) });
    const r = await svcJson("POST", "/auto-reel", { photoSet: set, director: director(), callbackUrl: `${CB}/cb` });
    const { v } = await waitReel(r.body.autoReelId);
    check("A4", v.status === "done" && v.generation?.cached === true && v.cost.usd === 0, `status ${v.status} ${v.error} generation ${JSON.stringify(v.generation)} cost ${v.cost.usd}`);
    return `cached ${v.generation?.cached}, $${v.cost.usd}, ${v.timings.total} s`;
  });

  await scenario("A5", "reel spend cap below one generation -> failed before any fal call", async () => {
    await startService({ MAX_JOB_SPEND_USD: "0.5" });
    const r = await svcJson("POST", "/auto-reel", { photos: [{ base64: b64(P[1]) }, { base64: b64(P[0]) }], director: { ...director(), product: "men's suede loafer (A5)" }, callbackUrl: `${CB}/cb` });
    const { v, cb } = await waitReel(r.body.autoReelId);
    check("A5", v.status === "failed" && /spend cap/.test(v.error) && cb?.status === "failed", `status ${v.status} ${v.error}`);
    await startService();
    return v.error;
  });
} finally {
  for (const p of procs) p.kill();
}
console.table(rows);
console.log(fails.length ? `FAILED CHECKS:\n  ${fails.join("\n  ")}` : "ALL CHECKS PASSED");
process.exitCode = fails.length ? 1 : 0;
setTimeout(() => process.exit(), 300);
