// bin/reel-shots.mjs against the mock fal queue API: no money.
// Needs test/fixtures/mock (make-mock-clips.mjs) and test/fixtures/scenes (make-scene-fixtures.mjs).
// usage: node test/reel-shots-mock.mjs [--only=M2,M5]      output: test/out/reel-shots/
import { spawn } from "node:child_process";
import fs from "node:fs";
import fsp from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "..");
const OUT = path.join(HERE, "out", "reel-shots");
const DATA = path.join(OUT, "data");
const PORT = 9299;
const MOCK = `http://127.0.0.1:${PORT}`;
const only = (process.argv.find((x) => x.startsWith("--only=")) || "").slice(7).split(",").filter(Boolean);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const FAL_MODEL = "test-owner/test-model/image-to-video";

await fsp.rm(OUT, { recursive: true, force: true });
await fsp.mkdir(DATA, { recursive: true });
// neutral test prompts (no shot wording): only the placeholders matter here
const P = (name, text) => {
  const f = path.join(OUT, name);
  fs.writeFileSync(f, text);
  return f;
};
const prompt1 = P("prompt-a.txt", "TEST PROMPT A for {product}, {seconds} s.\n");
const prompt2 = P("prompt-b.txt", "TEST PROMPT B for {product}.\n");
const prompt3 = P("prompt-c.txt", "TEST PROMPT C, {seconds} s.\n");
const promptBad = P("prompt-bad.txt", "TEST PROMPT with {colour}.\n");
const photo = path.join(HERE, "fixtures", "mock", "photo.jpg");

const mockLog = fs.createWriteStream(path.join(OUT, "mock.log"));
const mock = spawn(process.execPath, ["test/mock-minimax.mjs", path.join(HERE, "fixtures", "mock"), String(PORT)], { cwd: ROOT, stdio: ["ignore", "pipe", "pipe"] });
mock.stdout.pipe(mockLog);
mock.stderr.pipe(mockLog);
for (let i = 0; i < 50; i++) {
  try {
    if ((await fetch(`${MOCK}/__mock/stats`)).ok) break;
  } catch {}
  await sleep(200);
}
const api = async (p, body) => (await fetch(MOCK + p, { method: body ? "POST" : "GET", body: body ? JSON.stringify(body) : undefined })).json();

const ENV = {
  DATA_DIR: DATA,
  FAL_KEY: "mock-fal-key",
  FAL_BASE_URL: `${MOCK}/fal`,
  FAL_POLL_S: "1",
  FAL_TASK_TIMEOUT_S: "8",
  MAX_DAILY_SPEND_USD: "1000",
};
function cli(args, env = {}) {
  return new Promise((resolve) => {
    const p = spawn(process.execPath, ["bin/reel-shots.mjs", ...args], { cwd: ROOT, env: { ...process.env, ...ENV, ...env } });
    let out = "";
    p.stdout.on("data", (d) => (out += d));
    p.stderr.on("data", (d) => (out += d));
    p.on("close", (code) => resolve({ code, out }));
  });
}
const task = (run, name) => JSON.parse(fs.readFileSync(path.join(DATA, "shots-test", run, name, "task.json"), "utf8"));
const calls = (s) => s.falCreate + s.falRejected;

const rows = [];
const fails = [];
const check = (id, cond, what) => {
  if (!cond) fails.push(`${id}: ${what}`);
};
async function scenario(id, what, fn) {
  if (only.length && !only.includes(id)) return;
  await api("/__mock/reset");
  const t0 = Date.now();
  const before = await api("/__mock/stats");
  let note = "";
  try {
    note = (await fn()) ?? "";
  } catch (e) {
    fails.push(`${id}: threw ${e.stack}`);
  }
  const after = await api("/__mock/stats");
  rows.push({ test: id, what, calls: calls(after) - calls(before), secs: Math.round((Date.now() - t0) / 1000), note: String(note).slice(0, 140) });
}

const fal = ["--provider", "fal", "--model", FAL_MODEL, "--usd-per-second", "0.08"]; // the test model has no known price
const base = ["--photo", photo, "--product", "test product", "--prompt-file", prompt1, ...fal];
try {
  await scenario("M1", "dry run: prints the request, sends nothing", async () => {
    const r = await cli([...base, "--dry-run", "--run", "m1"]);
    check("M1", r.code === 0 && /DRY RUN/.test(r.out) && /"prompt": "TEST PROMPT A for test product, 10 s\."/.test(r.out) && /reference_image_urls/.test(r.out), `exit ${r.code}: ${r.out.slice(-400)}`);
    check("M1", !fs.existsSync(path.join(DATA, "shots-test", "m1")), "a dry run wrote task output");
    return "estimate $0.80 shown";
  });

  await scenario("M2", "fal, reference mode, clip with 4 cuts", async () => {
    await api("/__mock/script", { any: ["reel:cuts4"] });
    const r = await cli([...base, "--budget", "3", "--run", "m2", "--name", "ref"]);
    const t = task("m2", "ref");
    const [mt] = await api("/__mock/tasks");
    check("M2", r.code === 0 && t.status === "done", `exit ${r.code} ${t.status} ${t.error ?? ""}`);
    check("M2", mt && mt.duration === 10 && mt.roles[0] === "reference_image" && mt.ratio === "9:16" && mt.model === FAL_MODEL, `request ${JSON.stringify(mt)}`);
    check("M2", Math.abs(t.usd - 0.8) < 1e-9, `usd ${t.usd}`);
    check("M2", t.detection.boundaries.length === 4 && t.detection.boundaries.every((b) => b.type === "cut") && t.detection.usable === 5, `detection ${JSON.stringify(t.detection.boundaries)}`);
    const dir = path.join(DATA, "shots-test", "m2", "ref");
    for (const f of ["raw.mp4", "sheet.jpg", "cuts.jpg", "check.mp4", "detect.json", "shots/s01.mp4", "shots/s05.mp4"]) check("M2", fs.existsSync(path.join(dir, f)), `missing ${f}`);
    const log = fs.readFileSync(path.join(dir, "log.txt"), "utf8");
    check("M2", /fal POST \/test-owner\/test-model\/image-to-video -> HTTP 200/.test(log), "raw create response not in the task log");
    check("M2", !log.includes("mock-fal-key") && !log.includes("base64") && !r.out.includes("mock-fal-key"), "key or photo data leaked");
    return `cuts at ${t.detection.boundaries.map((b) => b.time).join(", ")} s; ${t.detection.usable} shots`;
  });

  await scenario("M3", "same task again -> reused at $0", async () => {
    const r = await cli([...base, "--budget", "3", "--run", "m3", "--name", "ref"]);
    const t = task("m3", "ref");
    check("M3", r.code === 0 && t.status === "done (cached clip)" && t.usd === 0, `exit ${r.code} ${t.status} usd ${t.usd}`);
    return t.status;
  });

  await scenario("M4", "fal, first-frame mode (first second unused), soft/fast clip", async () => {
    await api("/__mock/script", { any: ["reel:softfast"] });
    const r = await cli([...base, "--mode", "first-frame", "--budget", "3", "--run", "m4", "--name", "ff"]);
    const t = task("m4", "ff");
    const [mt] = await api("/__mock/tasks");
    check("M4", r.code === 0 && t.status === "done", `exit ${r.code} ${t.status} ${t.error ?? ""}`);
    check("M4", mt?.roles[0] === "image_url" && mt.ratio === "adaptive", `request ${JSON.stringify(mt)}`);
    check("M4", t.detection.shots.every((s) => s.start >= 1), `a shot starts inside the skipped first second: ${JSON.stringify(t.detection.shots)}`);
    return `${t.detection.boundaries.map((b) => `${b.type}@${b.time}`).join(" ")}`;
  });

  await scenario("M5", "fal, reference mode, clip without cuts", async () => {
    await api("/__mock/script", { any: ["reel:nocut"] });
    const r = await cli([...base, "--fresh", "--budget", "3", "--run", "m5", "--name", "fal"]); // --fresh: M2 made the same request
    const t = task("m5", "fal");
    const [mt] = await api("/__mock/tasks");
    check("M5", r.code === 0 && t.status === "done", `exit ${r.code} ${t.status} ${t.error ?? ""} ${r.out.slice(-300)}`);
    check("M5", mt?.model === FAL_MODEL && JSON.stringify(mt.input) === JSON.stringify(["aspect_ratio", "duration", "prompt", "reference_image_urls", "resolution"]) && mt.durationType === "number" && mt.duration === 10, `fal input ${JSON.stringify(mt)}`);
    check("M5", /^EXPANDED \(balanced\): TEST PROMPT A/.test(t.expandedPrompt ?? "") && t.seed === 4242, `expanded prompt / seed not saved: ${t.expandedPrompt} ${t.seed}`);
    check("M5", Math.abs(t.usd - 0.8) < 1e-9 && t.detection.boundaries.length === 0 && t.detection.usable === 1 && t.detection.shots[0].seconds === 10, `usd ${t.usd} detection ${JSON.stringify(t.detection)}`);
    const log = fs.readFileSync(path.join(DATA, "shots-test", "m5", "fal", "log.txt"), "utf8");
    check("M5", /fal POST \/test-owner\/test-model\/image-to-video -> HTTP 200/.test(log) && !log.includes("mock-fal-key"), "fal raw response missing or key leaked");
    return `1 shot of ${t.detection.shots[0].seconds} s`;
  });

  await scenario("M6", "fal model without a price -> refused before any call", async () => {
    const r = await cli(["--photo", photo, "--product", "test product", "--prompt-file", prompt1, "--provider", "fal", "--model", FAL_MODEL, "--budget", "3", "--run", "m6"]);
    check("M6", r.code === 2 && /no price known for fal model/.test(r.out), `exit ${r.code}: ${r.out.slice(-300)}`);
    return r.out.trim().split("\n").at(-1);
  });

  await scenario("M7", "budget below the estimate -> nothing sent", async () => {
    const r = await cli([...base, "--fresh", "--budget", "0.5", "--run", "m7"]); // --fresh: M2 already made this clip (it would be reused at $0)
    check("M7", r.code === 2 && /exceed --budget \$0\.50; nothing was sent/.test(r.out), `exit ${r.code}: ${r.out.slice(-300)}`);
    return r.out.trim().split("\n").at(-1);
  });

  await scenario("M8", "budget spans invocations of the same --run", async () => {
    await api("/__mock/script", { any: ["reel:cuts4", "reel:cuts4", "reel:cuts4"] });
    const r1 = await cli(["--photo", photo, "--product", "p", "--prompt-file", prompt2, ...fal, "--budget", "2", "--run", "m8", "--name", "one"]);
    const tasksFile = path.join(OUT, "m8-tasks.json");
    fs.writeFileSync(tasksFile, JSON.stringify({ tasks: [{ name: "two", provider: "fal", model: FAL_MODEL, usdPerSecond: 0.08, photo, product: "p", promptFile: prompt3 }, { name: "three", provider: "fal", model: FAL_MODEL, usdPerSecond: 0.08, photo, product: "q", promptFile: prompt2 }] }));
    const r2 = await cli(["--tasks", tasksFile, "--budget", "2", "--run", "m8"]);
    check("M8", r1.code === 0 && r2.code === 2 && /\(\$1\.60\) plus what this run already spent \(\$0\.80\) exceed --budget \$2\.00/.test(r2.out), `exit ${r1.code}/${r2.code}: ${r2.out.slice(-300)}`);
    return r2.out.trim().split("\n").at(-1);
  });

  await scenario("M9", "tasks file: 2 tasks (reference + first-frame) in parallel, one run", async () => {
    await api("/__mock/script", { any: ["reel:cuts4", "reel:cuts4"] });
    const tasksFile = path.join(OUT, "m9-tasks.json");
    fs.writeFileSync(tasksFile, JSON.stringify({ tasks: [{ name: "mm", provider: "fal", model: FAL_MODEL, usdPerSecond: 0.08, photo, product: "p9", promptFile: prompt1 }, { name: "fl", provider: "fal", model: FAL_MODEL, usdPerSecond: 0.08, mode: "first-frame", photo, product: "p9", promptFile: prompt1 }] }));
    const r = await cli(["--tasks", tasksFile, "--budget", "2", "--run", "m9"]);
    const s = JSON.parse(fs.readFileSync(path.join(DATA, "shots-test", "m9", "summary.json"), "utf8"));
    check("M9", r.code === 0 && s.tasks.every((t) => t.status === "done") && Math.abs(s.spentUsd - 1.6) < 1e-9, `exit ${r.code} ${JSON.stringify(s.tasks.map((t) => [t.name, t.status, t.error]))} spent ${s.spentUsd}`);
    return `spent $${s.spentUsd}`;
  });

  await scenario("M10", "task fails -> reported, counted at the estimate, not retried", async () => {
    await api("/__mock/script", { any: ["fail"] });
    const r = await cli(["--photo", photo, "--product", "m10", "--prompt-file", prompt1, ...fal, "--budget", "3", "--run", "m10", "--name", "x"]);
    const t = task("m10", "x");
    check("M10", r.code === 1 && t.status === "failed" && /generation failed \(internal_server_error/.test(t.error) && Math.abs(t.usd - 0.8) < 1e-9, `exit ${r.code} ${t.status} ${t.error} usd ${t.usd}`);
    return t.error;
  });

  await scenario("M11", "bad keys / empty balance: clear stop, key never printed", async () => {
    const b = await cli(["--photo", photo, "--product", "m11b", "--prompt-file", prompt1, "--provider", "fal", "--model", FAL_MODEL, "--usd-per-second", "0.08", "--budget", "3", "--run", "m11b", "--name", "x"], { FAL_KEY: "wrong-fal-key-123456" });
    const tb = task("m11b", "x");
    check("M11", b.code === 1 && /^fal key is invalid/.test(tb.error) && tb.usd === 0, `fal bad key: ${tb.error}`);
    await api("/__mock/script", { any: ["err402"] });
    const c = await cli(["--photo", photo, "--product", "m11c", "--prompt-file", prompt1, "--provider", "fal", "--model", FAL_MODEL, "--usd-per-second", "0.08", "--budget", "3", "--run", "m11c", "--name", "x"]);
    const tc = task("m11c", "x");
    check("M11", c.code === 1 && /^fal balance is empty, top up/.test(tc.error), `fal balance: ${tc.error}`);
    const all = [b.out, c.out, ...["m11b", "m11c"].map((r) => fs.readFileSync(path.join(DATA, "shots-test", r, "x", "log.txt"), "utf8"))].join("\n");
    check("M11", !all.includes("wrong-fal-key-123456") && !all.includes("mock-fal-key"), "a key appeared in the output or a log");
    return `${tb.error.slice(0, 30)} | ${tc.error.slice(0, 30)}`;
  });

  await scenario("M12", "unknown placeholder in the prompt -> refused before any call", async () => {
    const r = await cli(["--photo", photo, "--product", "p", "--prompt-file", promptBad, ...fal, "--budget", "3", "--run", "m12"]);
    check("M12", r.code === 2 && /unknown placeholder\(s\) \{colour\}/.test(r.out), `exit ${r.code}: ${r.out.slice(-200)}`);
    return r.out.trim().split("\n").at(-1);
  });

  await scenario("M13", "fal task never finishes -> timeout, counted at the estimate", async () => {
    await api("/__mock/script", { any: ["hang"] });
    const r = await cli(["--photo", photo, "--product", "m13", "--prompt-file", prompt1, "--provider", "fal", "--model", FAL_MODEL, "--usd-per-second", "0.08", "--budget", "3", "--run", "m13", "--name", "x"]);
    const t = task("m13", "x");
    check("M13", r.code === 1 && /fal task \w+ did not finish within 8 s .*counted at the estimate/.test(t.error) && Math.abs(t.usd - 0.8) < 1e-9, `exit ${r.code} ${t.error} usd ${t.usd}`);
    return t.error;
  });
  // the real paid-test tasks file (test-inputs/, photos git-ignored: skipped if they aren't here)
  const PAID = path.resolve(ROOT, "..", "test-inputs", "tasks-paidtest1.json");
  if (fs.existsSync(PAID)) {
    await scenario("M14", "the paid-test tasks file (H3 Max on fal, 2 videos) against the mock", async () => {
      await api("/__mock/script", { any: ["reel:cuts4", "reel:softfast"] });
      const dryRun = await cli(["--tasks", PAID, "--budget", "2", "--run", "m14", "--dry-run"]);
      check("M14", dryRun.code === 0 && /to spend: up to \$1\.60/.test(dryRun.out), `dry run: ${dryRun.out.slice(-300)}`);
      const r = await cli(["--tasks", PAID, "--budget", "2", "--run", "m14"], { FAL_BASE_URL: `${MOCK}/fal` });
      const spec = JSON.parse(fs.readFileSync(PAID, "utf8")).tasks;
      const sent = await api("/__mock/tasks");
      const crypto = await import("node:crypto");
      for (const want of spec) {
        const t = task("m14", want.name);
        const hashes = want.photos.map((f) => crypto.createHash("sha256").update(fs.readFileSync(path.join(path.dirname(PAID), f))).digest("hex").slice(0, 16));
        const mt = sent.find((x) => JSON.stringify(x.refHashes) === JSON.stringify(hashes));
        check("M14", t.status === "done", `${want.name}: ${t.status} ${t.error ?? ""}`);
        check("M14", mt && mt.model === "minimax/h3-max/reference-to-video" && mt.duration === 10 && mt.durationType === "number" && mt.resolution === "768P" && mt.ratio === "9:16" && mt.expansion === "disabled", `${want.name}: request ${JSON.stringify(mt)}`);
        check("M14", t.expandedPrompt === null && t.seed === 4242, `${want.name}: expandedPrompt ${t.expandedPrompt} seed ${t.seed}`);
        check("M14", !/\{product\}|\{seconds\}/.test(t.prompt.text) && t.prompt.text.includes(want.product) && t.prompt.text.includes("10-second"), `${want.name}: prompt not filled`);
      }
      const s = JSON.parse(fs.readFileSync(path.join(DATA, "shots-test", "m14", "summary.json"), "utf8"));
      check("M14", r.code === 0 && Math.abs(s.spentUsd - 1.6006) < 1e-9, `exit ${r.code}, spent ${s.spentUsd} (expected 1.6006: shoe 0.80 + 32 extra reference tokens, food 0.80)`);
      return `photos sent in order; spent $${s.spentUsd}`;
    });
  }
} finally {
  mock.kill();
}
console.table(rows);
console.log(fails.length ? `FAILED CHECKS:\n  ${fails.join("\n  ")}` : "ALL CHECKS PASSED");
process.exitCode = fails.length ? 1 : 0;
setTimeout(() => process.exit(), 300);
