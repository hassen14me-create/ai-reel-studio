// Mock of fal's queue API (the minimax/h3-max model) for local tests: create, status and result under /fal/<model id>, the
// clip download, and the control endpoints. (The file keeps its name; the mock of the direct MiniMax API went with it.)
// Outcomes are scripted with POST /__mock/script, e.g. {"any": ["cut", "ok"]}: the first task gets "cut", the next "ok".
// Outcomes: ok | fail (generation failed) | fail1027 (blocked output) | fail1008 (balance ran out mid-task)
//           | cut (hidden cuts mid-clip) | edgehead / edgetail (glitch in the first 0.21 s / flash in the last 0.25 s)
//           | hang (never finishes) | short (3 s clip) | landscape (16:9 clip)
//           | create errors: err429 | err500 | err401 | err402 (exhausted balance) | err422 (content policy)
//           | reel:<name> (serves test/fixtures/scenes/<name>.mp4, looped/cut to the requested length)
// A request with a key other than "mock-fal-key" gets 401. GET /__mock/stats counts calls; POST /__mock/reset clears tasks,
// script and counters.
// usage: node test/mock-minimax.mjs <fixturesDir> [port=9199]
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import crypto from "node:crypto";
import { ffmpeg } from "../src/media.js";

const dir = path.resolve(process.argv[2] || "test/fixtures/mock");
const port = Number(process.argv[3] || 9199);
const FAL_KEY = "mock-fal-key";
const SCENES = path.resolve(dir, "..", "scenes");
const base = `http://127.0.0.1:${port}`;
let tasks = new Map();
let script = {};
const zero = () => ({ unauthorized: 0, download: 0, falCreate: 0, falRejected: 0, falStatus: 0, falResult: 0 });
let stats = zero();

const errBody = (status, type, message, code) => ({ type: "error", error: { type, message, http_code: status, code }, request_id: crypto.randomUUID() });

function send(res, status, body, type = "application/json") {
  const data = type === "application/json" ? JSON.stringify(body) : body;
  res.writeHead(status, { "content-type": type, "content-length": Buffer.byteLength(data) });
  res.end(data);
}

/** The clip for a task: the slot's (or the cut/landscape/short) fixture cut to the requested length. */
async function clipFor(task) {
  if (task.outcome.startsWith("reel:")) {
    const name = task.outcome.slice(5);
    const out = path.join(dir, `.served-reel-${name}-${task.duration}.mp4`);
    if (!fs.existsSync(out)) await ffmpeg(["-stream_loop", "-1", "-i", path.join(SCENES, `${name}.mp4`), "-t", String(task.duration), "-c:v", "libx264", "-crf", "12", "-preset", "fast", "-pix_fmt", "yuv420p", "-an", out], { low: false });
    return out;
  }
  const src = task.outcome === "cut" ? "cut.mp4" : fs.existsSync(path.join(dir, `${task.slot}.mp4`)) ? `${task.slot}.mp4` : "shotC.mp4";
  const seconds = task.outcome === "short" ? 3 : task.duration;
  const out = path.join(dir, `.served-${task.outcome}-${task.slot}-${seconds}.mp4`);
  const enc = ["-c:v", "libx264", "-crf", "16", "-preset", "fast", "-pix_fmt", "yuv420p", "-an", "-r", "24", out];
  if (fs.existsSync(out)) return out;
  if (task.outcome === "edgetail" || task.outcome === "edgehead") {
    // a white flash in the last 0.25 s, or a different-looking block in the first 0.21 s
    const graph =
      task.outcome === "edgetail"
        ? `[0:v]trim=duration=${seconds - 0.25},setpts=PTS-STARTPTS[a];color=c=white:s=720x1280:r=24:d=0.25,format=yuv420p,setsar=1[b];[a][b]concat=n=2:v=1:a=0[v]`
        : `color=c=0x203040:s=720x1280:r=24:d=0.21,format=yuv420p,setsar=1[a];[0:v]trim=start=0.21:duration=${seconds - 0.21},setpts=PTS-STARTPTS[b];[a][b]concat=n=2:v=1:a=0[v]`;
    await ffmpeg(["-i", path.join(dir, src), "-filter_complex", graph, "-map", "[v]", ...enc], { low: false });
    return out;
  }
  const vf = task.outcome === "landscape" ? "crop=720:405:0:400,scale=1280:720" : "null";
  await ffmpeg(["-i", path.join(dir, src), "-t", String(seconds), "-vf", vf, ...enc], { low: false });
  return out;
}

async function readBody(req) {
  let b = "";
  for await (const c of req) b += c;
  return b ? JSON.parse(b) : {};
}

/** fal queue API: POST /fal/<model> -> request; GET .../requests/<id>/status; GET .../requests/<id> -> result. */
async function fal(req, res, url) {
  const falErr = (status, detail, type) => send(res, status, { detail, ...(type ? { error_type: type } : {}) });
  if (req.headers.authorization !== `Key ${FAL_KEY}`) {
    stats.unauthorized++;
    return falErr(401, "Invalid API key or key not provided");
  }
  const rest = url.pathname.slice(5);
  const m = rest.match(/^(.+?)\/requests\/(\w+)(\/status)?$/);
  if (req.method === "GET" && m) {
    const t = tasks.get(m[2]);
    if (!t) return falErr(404, "Request not found");
    if (m[3]) {
      stats.falStatus++;
      t.polls++;
      if (t.outcome === "hang" || t.polls < 3) return send(res, 202, { status: t.polls < 2 ? "IN_QUEUE" : "IN_PROGRESS", request_id: t.id, ...(t.polls < 2 ? { queue_position: 0 } : {}), response_url: `${base}/fal/${t.app}/requests/${t.id}` });
      if (t.outcome === "fail") return send(res, 200, { status: "COMPLETED", request_id: t.id, error: "Generation failed: internal model error", error_type: "internal_server_error" });
      if (t.outcome === "fail1008") return send(res, 200, { status: "COMPLETED", request_id: t.id, error: "User is locked. Reason: Exhausted balance", error_type: "bad_request" });
      return send(res, 200, { status: "COMPLETED", request_id: t.id, response_url: `${base}/fal/${t.app}/requests/${t.id}`, metrics: { inference_time: 42.0 } });
    }
    stats.falResult++;
    if (t.outcome === "fail1027") return falErr(422, [{ loc: ["body", "video"], msg: "Output flagged by the content checker", type: "content_policy_violation" }]);
    // like H3 Max: expanded_prompt is null when prompt_expansion_mode is "disabled"
    const expanded = t.expansion === "disabled" ? null : `EXPANDED (${t.expansion}): ${t.prompt}`;
    return send(res, 200, { video: { url: `${base}/files/${t.id}.mp4`, content_type: "video/mp4", file_name: `${t.id}.mp4` }, seed: 4242, expanded_prompt: expanded });
  }
  if (req.method === "POST") {
    const body = await readBody(req);
    const outcome = script.any?.shift() ?? "ok";
    const errs = { err401: [401, "Invalid API key"], err402: [403, "User is locked. Reason: Exhausted balance. Top up your balance at fal.ai/dashboard/billing."], err422: [422, [{ loc: ["body", "prompt"], msg: "Prompt flagged by the content checker", type: "content_policy_violation" }]], err429: [429, "Rate limit exceeded"], err500: [500, "Internal error", "internal_error"] };
    if (errs[outcome]) {
      stats.falRejected++;
      return falErr(...errs[outcome]);
    }
    if (!body.prompt) return falErr(422, [{ loc: ["body", "prompt"], msg: "Field required", type: "missing" }]);
    stats.falCreate++;
    const id = crypto.randomUUID().replace(/-/g, "");
    const app = rest.split("/").slice(0, 2).join("/");
    // reference images arrive as data URIs: keep a hash of each, in order, so tests can check the order
    const refs = Array.isArray(body.reference_image_urls) ? body.reference_image_urls : [];
    const hashOf = (uri) => crypto.createHash("sha256").update(Buffer.from(String(uri).replace(/^data:[^,]*,/, ""), "base64")).digest("hex").slice(0, 16);
    const first = body.image_url ? ["image_url"] : [];
    tasks.set(id, {
      id, slot: "fal", app, model: rest, outcome, polls: 0, prompt: body.prompt,
      duration: body.duration, durationType: typeof body.duration, resolution: body.resolution, ratio: body.aspect_ratio ?? "adaptive",
      expansion: body.prompt_expansion_mode ?? "balanced", images: refs.length + first.length,
      roles: [...refs.map(() => "reference_image"), ...first], refHashes: refs.map(hashOf), input: Object.keys(body).sort(),
    });
    return send(res, 200, { request_id: id, response_url: `${base}/fal/${app}/requests/${id}`, status_url: `${base}/fal/${app}/requests/${id}/status`, cancel_url: `${base}/fal/${app}/requests/${id}/cancel`, queue_position: 0 });
  }
  return falErr(404, "not found");
}

http
  .createServer(async (req, res) => {
    try {
      const url = new URL(req.url, base);
      if (url.pathname === "/__mock/stats") return send(res, 200, stats);
      if (url.pathname === "/__mock/tasks") return send(res, 200, [...tasks.values()].map(({ id, slot, outcome, duration, durationType, ratio, roles, model, resolution, input, expansion, refHashes }) => ({ id, slot, outcome, duration, durationType, ratio, roles, model, resolution, input, expansion, refHashes })));
      if (url.pathname === "/__mock/reset") {
        tasks = new Map();
        script = {};
        stats = zero();
        return send(res, 200, { ok: true });
      }
      if (url.pathname === "/__mock/script") {
        script = await readBody(req);
        return send(res, 200, { ok: true, script });
      }
      if (url.pathname.startsWith("/files/")) {
        stats.download++;
        const name = path.basename(url.pathname);
        if (name === "still.jpg") return send(res, 200, fs.readFileSync(path.join(dir, "still.jpg")), "image/jpeg");
        const task = tasks.get(name.replace(/\.mp4$/, ""));
        if (!task) return send(res, 404, "not found", "text/plain");
        return send(res, 200, fs.readFileSync(await clipFor(task)), "video/mp4");
      }
      if (url.pathname.startsWith("/fal/")) return fal(req, res, url);
      send(res, 404, errBody(404, "not_found", "no such endpoint"));
    } catch (e) {
      send(res, 500, errBody(500, "server_error", e.message, "1000"));
    }
  })
  .listen(port, "127.0.0.1", () => console.log(`mock fal on ${base}, fixtures ${dir}`));
