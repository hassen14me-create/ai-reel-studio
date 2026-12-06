// POST /design + skills, end to end on the real service with real Chrome, offline: no provider, no paid call.
//   node test/design-mock.mjs
// An "outside" server stands in for the internet: every escape route in a design must leave it with zero requests.
import { spawn, spawnSync } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { ffmpeg } from "../src/media.js";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "..");
const OUT = path.join(HERE, "out", "design");
const DATA = path.join(OUT, "data");
const SVC = "http://127.0.0.1:8093";
const SLOW = "http://127.0.0.1:8094";
const OUTSIDE_PORT = 9396;
const TOKEN = crypto.randomBytes(20).toString("hex");
const H = { authorization: `Bearer ${TOKEN}`, "content-type": "application/json" };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const j = (v) => JSON.stringify(v);
fs.rmSync(OUT, { recursive: true, force: true });
fs.mkdirSync(DATA, { recursive: true });

const outside = [];
const outsideServer = http.createServer((req, res) => {
  outside.push(`${req.method} ${req.url}`);
  res.writeHead(200, { "content-type": "image/png" }).end();
});
await new Promise((r) => outsideServer.listen(OUTSIDE_PORT, "127.0.0.1", r));

const procs = [];
function startService(port, extra = {}) {
  const p = spawn(process.execPath, ["src/server.js"], {
    cwd: ROOT,
    env: { ...process.env, PORT: String(port), HOST: "127.0.0.1", DATA_DIR: DATA, RENDER_TOKEN: TOKEN, INTERNAL_BASE_URL: SVC, ...extra },
    stdio: ["ignore", "pipe", "pipe"],
  });
  const log = fs.createWriteStream(path.join(OUT, `service-${port}.log`), { flags: "a" });
  p.stdout.pipe(log);
  p.stderr.pipe(log);
  procs.push(p);
  return p;
}
async function waitUp(url) {
  for (let i = 0; i < 80; i++) {
    try {
      if ((await fetch(url)).ok) return;
    } catch {}
    await sleep(250);
  }
  throw new Error(`${url} did not come up`);
}
const call = async (base, method, p, body, headers = H) => {
  const r = await fetch(base + p, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  const type = r.headers.get("content-type") ?? "";
  return { status: r.status, type, disposition: r.headers.get("content-disposition"), body: type.includes("json") ? await r.json() : type.startsWith("image/") ? Buffer.from(await r.arrayBuffer()) : await r.text() };
};
const design = (body, base = SVC) => call(base, "POST", "/design", body);
const image = async (id) => (await call(SVC, "GET", `/design/${id}/image`)).body;
const pngSize = (b) => [b.readUInt32BE(16), b.readUInt32BE(20)];
/** grey pixels of a PNG (via ffmpeg), for checks on where ink is */
async function grey(png, name) {
  const f = path.join(OUT, `${name}.png`);
  fs.writeFileSync(f, png);
  const raw = path.join(OUT, `${name}.gray`);
  await ffmpeg(["-i", f, "-f", "rawvideo", "-pix_fmt", "gray", raw], { low: false });
  const [w, h] = pngSize(png);
  const px = fs.readFileSync(raw);
  return { w, h, at: (x, y) => px[y * w + x] };
}
/** running chrome-headless-shell processes (by process name, never a pattern that matches this script) */
const chromes = () =>
  process.platform === "win32"
    ? (spawnSync("tasklist", ["/FI", "IMAGENAME eq chrome-headless-shell.exe", "/NH"], { encoding: "utf8" }).stdout.match(/chrome-headless-shell\.exe/g) || []).length
    : (spawnSync("ps", ["-C", "chrome-headless-shell", "-o", "pid="], { encoding: "utf8" }).stdout.match(/\d+/g) || []).length;
const page = (body, css = "") => `<html><head><style>body{background:#fff;color:#000;margin:0;font-size:90px} ${css}</style></head><body>${body}</body></html>`;

const rows = [];
const fails = [];
const check = (id, cond, what) => {
  rows.push(`${cond ? "PASS" : "FAIL"}  ${id}  ${what}`);
  if (!cond) fails.push(id);
};

try {
  startService(8093);
  startService(8094, { DESIGN_RENDER_S: "0.05" });
  await waitUp(`${SVC}/health`);
  await waitUp(`${SLOW}/health`);
  const set = `tg-design-${Date.now()}`;
  for (const [i, f] of ["photo.jpg", "still.jpg"].entries()) {
    const r = await call(SVC, "POST", "/auto-reel/photos", { set, order: i + 1, base64: fs.readFileSync(path.join(HERE, "fixtures", "mock", f)).toString("base64"), name: f });
    if (r.status !== 200) throw new Error(`photo ${f}: ${JSON.stringify(r.body)}`);
  }

  // D1 sizes, the PNG back, its metadata
  const ids = {};
  for (const size of ["post", "story", "square"]) {
    const r = await design({ size, html: page("<h1>مرحبا</h1>") });
    ids[size] = r.body.designId;
    const png = r.status === 201 ? await image(r.body.designId) : Buffer.alloc(24);
    const want = { post: [1080, 1350], story: [1080, 1920], square: [1080, 1080] }[size];
    check(`D1-${size}`, r.status === 201 && pngSize(png).join("x") === want.join("x") && r.body.width === want[0] && r.body.height === want[1], `${size}: HTTP ${r.status}, PNG ${pngSize(png).join("x")}, ${r.body.renderMs} ms`);
  }
  const meta = await call(SVC, "GET", `/design/${ids.post}`);
  const img = await call(SVC, "GET", `/design/${ids.post}/image`);
  check("D1-meta", meta.status === 200 && meta.body.size === "post" && img.type === "image/png" && img.disposition === `attachment; filename="design-${ids.post}.png"`, `GET /design/:id and /image (${img.type}, ${img.disposition})`);
  check("D1-404", (await call(SVC, "GET", "/design/20990101-000000-000000/image")).status === 404 && (await call(SVC, "GET", "/design/..%2Fjobs")).status === 404, "unknown or malformed design id -> 404");
  check("D1-auth", (await call(SVC, "POST", "/design", { size: "post", html: "<p>x</p>" }, { "content-type": "application/json" })).status === 401, "no token -> 401");

  // D2 Arabic: the bundled fonts are really used (each renders differently from a missing font's fallback)
  const word = (family) => design({ size: "square", html: page(`<p style="font-family:${family};font-size:150px;margin:100px">قندرة جديدة ١٢٣</p>`) });
  const shots = {};
  for (const f of ["'Readex Pro'", "'Amiri'", "'NoSuchFont'"]) shots[f] = crypto.createHash("sha256").update(await image((await word(f)).body.designId)).digest("hex");
  check("D2-fonts", new Set(Object.values(shots)).size === 3, "Readex Pro, Amiri and a missing font give three different images (the bundled fonts load)");
  const wt = async (w) => crypto.createHash("sha256").update(await image((await design({ size: "square", html: page(`<p style="font-family:'Readex Pro';font-weight:${w};font-size:150px">ثقة</p>`) })).body.designId)).digest("hex");
  check("D2-weights", (await wt(200)) !== (await wt(700)), "Readex Pro weights 200 and 700 differ (the variable font works)");

  // D3 right-to-left by default: a short line sits at the right edge
  const rtl = await grey(await image((await design({ size: "square", html: page('<p style="margin:0;padding:40px">سلام</p>') })).body.designId), "rtl");
  let right = 0;
  let left = 0;
  for (let y = 0; y < 300; y++) for (let x = 0; x < rtl.w; x++) if (rtl.at(x, y) < 128) x > rtl.w / 2 ? right++ : left++;
  check("D3-rtl", right > 500 && left === 0, `ink in the right half ${right} px, left half ${left} px`);

  // D4 every escape route is blocked: the outside server gets nothing
  const O = `http://127.0.0.1:${OUTSIDE_PORT}`;
  const outsideFile = pathToFileURL(path.join(HERE, "fixtures", "mock", "photo.jpg")).href;
  const escape = await design({
    size: "post",
    html: `<html><head>
      <link rel="stylesheet" href="${O}/link.css"><link rel="icon" href="${O}/icon.png"><link rel="preload" as="image" href="${O}/preload.png">
      <style>@import url("${O}/import.css"); @font-face{font-family:X;src:url("${O}/font.woff2")} body{background:url("${O}/bg.png");font-family:X} .b{background-image:image-set("${O}/set.png" 1x)}</style>
      <meta http-equiv="refresh" content="0;url=${O}/refresh">
      </head><body>
      <img src="${O}/img.png"><img src="http://localhost:${OUTSIDE_PORT}/name.png"><img srcset="${O}/srcset.png 1x">
      <img src="${outsideFile}"><img src="../../outside.png">
      <iframe src="${O}/frame"></iframe><object data="${O}/object"></object><embed src="${O}/embed">
      <video poster="${O}/poster.png" src="${O}/video.mp4"></video><audio src="${O}/audio.mp3" autoplay></audio>
      <svg><image href="${O}/svg.png"/></svg><div class="b">x</div>
      <form action="${O}/form" method="post"><input name="a" value="1" autofocus></form>
      <script src="${O}/script.js"></script><script>fetch("${O}/fetch");new Image().src="${O}/js.png"</script>
      </body></html>`,
  });
  await sleep(1500);
  check("D4-render", escape.status === 201 && /blocked \d+ outside request/.test(escape.body.warnings?.[0] ?? ""), `renders anyway, warns: ${(escape.body.warnings?.[0] ?? JSON.stringify(escape.body)).slice(0, 110)}`);
  check("D4-outside", outside.length === 0, `requests that reached the outside server: ${outside.length ? outside.join(", ") : "none"}`);
  const escMeta = (await call(SVC, "GET", `/design/${escape.body.designId}`)).body;
  check("D4-file", escMeta.blocked?.some((u) => u.startsWith("file:") && u.includes("fixtures")), "a file:// path outside the design folder is blocked too");

  // D5 JavaScript is off
  const js = await grey(await image((await design({ size: "square", html: page('<script>document.body.style.background="#000";document.write("<h1>JS</h1>")</script>') })).body.designId), "js");
  check("D5-js", js.at(540, 540) > 240 && js.at(20, 20) > 240, `a script that paints the page black does nothing (centre pixel ${js.at(540, 540)})`);

  // D6 photos by number, checked against the set
  const ph = await design({ photoSet: set, photos: [2], size: "post", html: page('<img src="photo-2.jpg" style="width:1080px;height:1350px;object-fit:cover;display:block">') });
  const phg = ph.status === 201 ? await grey(await image(ph.body.designId), "photo") : null;
  check("D6-photo", ph.status === 201 && phg.at(540, 675) < 240, `photo 2 of the set renders (centre pixel ${phg?.at(540, 675)})`);
  const notListed = await design({ photoSet: set, photos: [1], size: "post", html: '<img src="photo-2.jpg">' });
  check("D6-unlisted", notListed.status === 400 && /photo-2\.jpg but photos lists 1/.test(notListed.body.error), `a photo the request didn't list -> 400 (${notListed.body.error})`);
  const notInSet = await design({ photoSet: set, photos: [3], size: "post", html: '<img src="photo-3.jpg">' });
  check("D6-missing", notInSet.status === 400 && /photo 3 is not in photo set/.test(notInSet.body.error), `a photo number the set doesn't have -> 400 (${notInSet.body.error})`);

  // D7 limits: HTML size; the time limit (a second service with a 50 ms limit) fails cleanly and the service lives on
  const big = await design({ size: "post", html: `<p>${"ا".repeat(110 * 1024)}</p>` });
  check("D7-size", big.status === 400 && /200 KB/.test(big.body.error), `HTML over 200 KB -> 400 (${big.body.error})`);
  const chromeBefore = chromes();
  const slow = await design({ size: "post", html: page("<h1>بطيء</h1>") }, SLOW);
  await sleep(4000);
  const chromeAfter = chromes();
  const alive = await call(SLOW, "GET", "/health", undefined, {});
  const afterSlow = await design({ size: "post", html: page("<h1>بعدين</h1>") });
  check("D7-time", slow.status === 400 && /took longer than 0\.05 s/.test(slow.body.error) && alive.status === 200 && afterSlow.status === 201, `over the time limit -> 400 (${slow.body.error}); the service is still up`);
  check("D7-chrome", chromeAfter <= chromeBefore, `no Chrome left running after the timeout (chrome-headless-shell processes before ${chromeBefore}, after ${chromeAfter})`);
  const leftovers = fs.readdirSync(path.join(DATA, "designs")).filter((d) => !fs.existsSync(path.join(DATA, "designs", d, "meta.json")));
  check("D7-clean", leftovers.length === 0, `no half-made design folders left (${leftovers.length})`);
  // the service log: a first render that hit its limit is run once more (only the first), every failed call is in the log
  // with its status and message, and a good render shows its stage timings
  const slow2 = await design({ size: "post", html: page("<h1>بطيء ثاني</h1>") }, SLOW);
  await sleep(500);
  const slowLog = fs.readFileSync(path.join(OUT, "service-8094.log"), "utf8");
  const mainLog = fs.readFileSync(path.join(OUT, "service-8093.log"), "utf8");
  const count = (re, t) => (t.match(re) || []).length;
  check("D7-retry", slow2.status === 400 && count(/the first render of this process timed out \(launch .*\); trying once more/g, slowLog) === 1 && count(/; after a retry\]/g, slowLog) === 1, `the first render was retried once, the second slow call was not (retry lines ${count(/trying once more/g, slowLog)}, "after a retry" ${count(/; after a retry\]/g, slowLog)})`);
  check("D7-log", count(/design failed: POST \/design -> HTTP 400: the design took longer than 0\.05 s to render; make it simpler \[launch .*; stopped in (launch|render); \d+ ms/g, slowLog) === 2 && /design failed: POST \/design -> HTTP 400: html: at most 200 KB/.test(mainLog) && /\(launch \d+ ms, render \d+ ms, write \d+ ms\)/.test(mainLog) && !/could not lower Chrome/.test(mainLog), `failed calls are logged with status, message and stage; good renders show their timings; Chrome's priority was set`);

  // D8 one at a time: parallel requests all succeed
  const par = await Promise.all([1, 2, 3].map((n) => design({ size: "square", html: page(`<h1>${n}</h1>`) })));
  check("D8-parallel", par.every((r) => r.status === 201), `3 parallel designs: ${par.map((r) => r.status).join(", ")}`);

  // D9 skills
  const list = await call(SVC, "GET", "/skills");
  check("D9-list", list.status === 200 && list.body.skills.some((s) => s.name === "design-post" && s.when.length > 10), `GET /skills: ${list.body.skills?.map((s) => s.name).join(", ")}`);
  const sk = await call(SVC, "GET", "/skills/design-post");
  check("D9-read", sk.status === 200 && sk.type.startsWith("text/markdown") && sk.body.startsWith("---\nname: design-post"), `GET /skills/design-post: ${sk.type}, ${sk.body.length} chars`);
  check("D9-404", (await call(SVC, "GET", "/skills/nope")).status === 404 && (await call(SVC, "GET", "/skills/..%2Fpackage")).status === 404, "unknown or malformed skill name -> 404");
  check("D9-auth", (await call(SVC, "GET", "/skills", undefined, {})).status === 401, "no token -> 401");

  // D10 captions, fixed numbers, what the agent sees (newest 3) vs a reel (photos 1-3)
  const b64 = (f) => fs.readFileSync(path.join(HERE, "fixtures", "mock", f)).toString("base64");
  const p3 = await call(SVC, "POST", "/auto-reel/photos", { set, order: 3, base64: b64("still.jpg"), name: "bg.jpg", caption: "the background" });
  const p4 = await call(SVC, "POST", "/auto-reel/photos", { set, order: 4, base64: b64("photo.jpg"), caption: "منتج ثاني" });
  check("D10-caption", p3.status === 200 && p3.body.number === 3 && p3.body.added.caption === "the background" && p4.body.number === 4, `photo 3 saved with its caption (${j(p3.body.added?.caption)}), photo 4 numbered ${p4.body.number}`);
  const agentView = (await call(SVC, "GET", `/auto-reel/photos/${set}?view=agent`)).body;
  const reelView = (await call(SVC, "GET", `/auto-reel/photos/${set}`)).body;
  const withPreview = (v) => v.photos.filter((p) => p.preview).map((p) => p.number).join(",");
  check("D10-views", agentView.count === 4 && withPreview(agentView) === "2,3,4" && withPreview(reelView) === "1,2,3" && agentView.photos[2].caption === "the background" && agentView.used === 3, `agent sees photos ${withPreview(agentView)}, a reel photos ${withPreview(reelView)}; all ${agentView.count} listed with captions`);

  // D11 cut-outs (the real ISNet model on this machine)
  const t0 = Date.now();
  const cut = await call(SVC, "POST", "/cutout", { photoSet: set, photo: 1 });
  const firstMs = Date.now() - t0;
  const again = await call(SVC, "POST", "/cutout", { photoSet: set, photo: 1 });
  check("D11-cutout", cut.status === 200 && cut.body.cutout === "cutout-1.png" && cut.body.box?.w > 0 && cut.body.width <= cut.body.box.w + 2 * 21 && cut.body.height <= cut.body.box.h + 2 * 21 && cut.body.width * cut.body.height < 768 * 1024 && cut.body.coverage > 0.02 && cut.body.coverage < 0.98 && cut.body.cached === false, `photo 1 -> ${j(cut.body)} in ${firstMs} ms`);
  check("D11-cached", again.status === 200 && again.body.cached === true, `the second time it comes from the cache (cached ${again.body.cached})`);
  const noPhoto = await call(SVC, "POST", "/cutout", { photoSet: set, photo: 9 });
  const badBody = await call(SVC, "POST", "/cutout", { photoSet: set, photo: "1", url: "http://x" });
  check("D11-400", noPhoto.status === 400 && /photo 9 is not in photo set/.test(noPhoto.body.error) && badBody.status === 400, `missing photo -> 400 (${noPhoto.body.error}); bad body -> ${badBody.status}`);

  // D12 the product on another background: transparent where the photo's own background was, product in the middle
  const onRed = await design({ photoSet: set, cutouts: [1], size: "square", html: page('<img src="cutout-1.png" style="width:1080px;display:block">', "body{background:#ff0000}") });
  const rgb = async (png, name) => {
    const f = path.join(OUT, `${name}.png`);
    fs.writeFileSync(f, png);
    const raw = path.join(OUT, `${name}.rgb`);
    await ffmpeg(["-i", f, "-f", "rawvideo", "-pix_fmt", "rgb24", raw], { low: false });
    const px = fs.readFileSync(raw);
    const w = pngSize(png)[0];
    return (x, y) => [...px.subarray((y * w + x) * 3, (y * w + x) * 3 + 3)];
  };
  const red = onRed.status === 201 ? await rgb(await image(onRed.body.designId), "cutout-on-red") : null;
  // the cut-out is cropped to the product: shown 1080 px wide, its middle is the product
  const centre = red?.(540, Math.round((cut.body.height * 1080) / cut.body.width / 2));
  const corner = red?.(4, 4);
  check("D12-alpha", onRed.status === 201 && corner[0] > 200 && corner[1] < 60 && !(centre[0] > 200 && centre[1] < 60), `the photo's background is transparent (corner ${j(corner)} = the red page), the product is not (centre ${j(centre)})`);
  const combo = await design({ photoSet: set, photos: [3], cutouts: [4], size: "post", html: page('<img src="photo-3.jpg" style="position:absolute;inset:0;width:1080px;height:1350px;object-fit:cover"><img src="cutout-4.png" style="position:absolute;left:190px;top:420px;width:700px;filter:drop-shadow(0 18px 24px rgba(0,0,0,.35))">') });
  if (combo.status === 201) fs.writeFileSync(path.join(OUT, "background-plus-cutout.png"), await image(combo.body.designId));
  check("D12-combo", combo.status === 201 && combo.body.warnings.length === 1 && /cut-out of photo 4 is partly see-through/.test(combo.body.warnings[0]), `photo 3 as the background + the cut-out of photo 4 (made on the spot) -> HTTP ${combo.status}, ${combo.body.renderMs} ms; the design carries the see-through warning (a dark shoe on a dark background): ${(combo.body.warnings?.[0] ?? "none").slice(0, 60)}...`);

  // D15 clean edges: every new cut-out has its edges cleaned (version 2); an older cached cut-out is made again
  const cutMetas = () => {
    const dir = path.join(DATA, "photosets", set);
    return fs.readdirSync(dir).filter((x) => x.endsWith(".cutout.json")).map((x) => ({ file: path.join(dir, x), ...JSON.parse(fs.readFileSync(path.join(dir, x), "utf8")) }));
  };
  const m1 = cutMetas();
  check("D15-edges", m1.length >= 2 && m1.every((m) => m.version === 2 && m.edges?.choke === 18 && m.edges.sharpen && (m.edges.background === null || m.edges.background.length === 3)) && m1.some((m) => m.edges.background && m.edges.recovered > 0), `every cut-out made with clean edges: ${m1.map((m) => `bg ${j(m.edges?.background)}, ${m.edges?.recovered} edge px recovered`).join("; ")}`);
  for (const { file, version, edges, ...before } of m1) fs.writeFileSync(file, JSON.stringify(before)); // as cut before clean edges existed
  const redo = await call(SVC, "POST", "/cutout", { photoSet: set, photo: 1 });
  const upgraded = cutMetas().filter((m) => m.version === 2).length;
  check("D15-upgrade", redo.status === 200 && redo.body.cached === false && upgraded === 1, `a cached cut-out from before (no version) is made again: HTTP ${redo.status}, cached ${redo.body.cached}, ${upgraded} remade`);

  // D16 colour match: on by default for cut-outs on one background photo; off on request; not with two photos
  const onBg = (extra = {}) => design({ photoSet: set, photos: [3], cutouts: [4], size: "square", html: page('<img src="photo-3.jpg" style="position:absolute;inset:0;width:1080px;height:1080px;object-fit:cover"><img src="cutout-4.png" style="position:absolute;left:240px;top:240px;width:600px">'), ...extra });
  const matched = await onBg();
  const plain = await onBg({ colorMatch: false });
  const two = await design({ photoSet: set, photos: [2, 3], cutouts: [4], size: "square", html: page('<img src="photo-3.jpg"><img src="photo-2.jpg"><img src="cutout-4.png">') });
  const matchedMeta = (await call(SVC, "GET", `/design/${matched.body.designId}`)).body;
  const hash = async (r) => crypto.createHash("sha256").update(await image(r.body.designId)).digest("hex");
  check("D16-on", matched.status === 201 && /^cut-out\(s\) 4 gently colour-matched to photo 3/.test(matched.body.colorMatch) && matchedMeta.colorMatch.applied === true && matchedMeta.colorMatch.cutouts["4"].saturation >= 0.92 && matchedMeta.colorMatch.cutouts["4"].saturation <= 1.15 && fs.existsSync(path.join(DATA, "designs", matched.body.designId, "cutout-4.matched.png")), `default: ${matched.body.colorMatch}; ${j(matchedMeta.colorMatch.cutouts?.["4"])}`);
  check("D16-off", plain.status === 201 && /switched off/.test(plain.body.colorMatch) && (await hash(plain)) !== (await hash(matched)), `colorMatch false: ${plain.body.colorMatch}; the image differs from the matched one`);
  check("D16-two", two.status === 201 && /more than one photo/.test(two.body.colorMatch), `two photos: ${two.body.colorMatch}`);

  // D17 the skill's CSS filter recipes work in the sandbox (JS off): brightness, saturate and the inline SVG warm/cool filters
  const defs = '<svg width="0" height="0" style="position:absolute"><filter id="warm"><feColorMatrix type="matrix" values="1.08 0 0 0 0.02  0 1.01 0 0 0  0 0 0.88 0 0  0 0 0 1 0"/></filter><filter id="cool"><feColorMatrix type="matrix" values="0.92 0 0 0 0  0 1 0 0 0  0 0 1.1 0 0.02  0 0 0 1 0"/></filter></svg>';
  const swatches = [["none", ""], ["warm", "url(#warm)"], ["cool", "url(#cool)"], ["bright", "brightness(1.12)"], ["dark", "brightness(0.88)"]];
  const filt = await design({ size: "square", html: page(`${defs}${swatches.map(([, fl], i) => `<div style="position:absolute;left:${i * 200 + 40}px;top:400px;width:160px;height:160px;background:rgb(150,120,100);filter:${fl || "none"}"></div>`).join("")}`) });
  const fpx = filt.status === 201 ? await rgb(await image(filt.body.designId), "css-filters") : null;
  const sw = Object.fromEntries(swatches.map(([n], i) => [n, fpx?.(i * 200 + 120, 480)]));
  check("D17-css", filt.status === 201 && sw.warm[0] > sw.none[0] && sw.warm[2] < sw.none[2] && sw.cool[2] > sw.none[2] && sw.cool[0] < sw.none[0] && sw.bright[1] > sw.none[1] && sw.dark[1] < sw.none[1], `pixels: ${swatches.map(([n]) => `${n} ${j(sw[n])}`).join(", ")}`);

  // D18 the skill's template recipe: the product fits its free-area box (object-fit: contain), centred, and nothing,
  // shadow included, reaches the template's elements (a "logo" bar above y 270, a "price row" below y 870)
  const tpl = await design({ photoSet: set, cutouts: [1], size: "square", html: page('<div style="position:absolute;left:0;top:0;width:1080px;height:270px;background:#0000ff"></div><div style="position:absolute;left:0;top:870px;width:1080px;height:210px;background:#00ff00"></div><img src="cutout-1.png" style="position:absolute; left:84px; top:314px; width:912px; height:488px; object-fit:contain; filter:drop-shadow(0 16px 20px rgba(0,0,0,.4))">', "body{background:#ff0000}") });
  const tp = tpl.status === 201 ? await rgb(await image(tpl.body.designId), "template-recipe") : null;
  const isRed = ([r, g, b]) => r >= 250 && g <= 6 && b <= 6;
  let bx0 = 1080, bx1 = -1, by0 = 1080, by1 = -1, strayOutside = 0;
  for (let y = 270; y < 870; y++) for (let x = 0; x < 1080; x++) {
    if (!tp || isRed(tp(x, y))) continue;
    const [r, g, b] = tp(x, y);
    if (r < 200 || g > 60 || b > 60) [bx0, bx1, by0, by1] = [Math.min(bx0, x), Math.max(bx1, x), Math.min(by0, y), Math.max(by1, y)]; // product (not just a faint shadow)
    if (x < 60 || x >= 1020 || y < 290 || y >= 850) strayOutside++;
  }
  // where object-fit: contain puts the cut-out PNG: as large as fits in the 912x488 box, centred in it
  const k = Math.min(912 / cut.body.width, 488 / cut.body.height);
  const fit = { x0: 84 + (912 - cut.body.width * k) / 2, y0: 314 + (488 - cut.body.height * k) / 2 };
  Object.assign(fit, { x1: fit.x0 + cut.body.width * k, y1: fit.y0 + cut.body.height * k });
  const inFit = bx0 >= fit.x0 - 1 && bx1 <= fit.x1 + 1 && by0 >= fit.y0 - 1 && by1 <= fit.y1 + 1;
  const fills = Math.max(bx1 - fit.x1, by1 - fit.y1) > -6; // reaches the side of the box that limits it
  check("D18-template", tpl.status === 201 && strayOutside === 0 && inFit && fills, `the PNG fits at x ${fit.x0.toFixed(0)}-${fit.x1.toFixed(0)}, y ${fit.y0.toFixed(0)}-${fit.y1.toFixed(0)} (centred in the box x 84-996, y 314-802); the product is drawn in x ${bx0}-${bx1}, y ${by0}-${by1}, inside it and as large as fits; pixels outside the free area (shadow included): ${strayOutside}`);

  // D14 a photo sent as a file with EXIF rotation (orientation 6): stored upright; a design and a cut-out see it upright
  const rbFile = path.join(OUT, "red-blue.jpg");
  await ffmpeg(["-f", "lavfi", "-i", "color=c=red:s=200x300", "-f", "lavfi", "-i", "color=c=blue:s=200x300", "-filter_complex", "[0:v][1:v]hstack", "-frames:v", "1", "-q:v", "2", rbFile], { low: false });
  const rb = fs.readFileSync(rbFile);
  const exif = Buffer.from("457869660000" + "4d4d002a00000008" + "0001" + "011200030000000100060000" + "00000000", "hex"); // "Exif\0\0", big-endian TIFF, orientation 6
  const app1 = Buffer.concat([Buffer.from([0xff, 0xe1, 0, exif.length + 2]), exif]);
  const rotSet = `tg-rot-${Date.now()}`;
  const added = await call(SVC, "POST", "/auto-reel/photos", { set: rotSet, order: 1, base64: Buffer.concat([rb.subarray(0, 2), app1, rb.subarray(2)]).toString("base64"), name: "IMG_0001.JPG" });
  check("D14-stored", added.status === 200 && added.body.added.width === 300 && added.body.added.height === 400 && added.body.added.rotated === 6, `stored upright: ${added.body.added?.width}x${added.body.added?.height}, rotated from orientation ${added.body.added?.rotated}`);
  const rotDesign = await design({ photoSet: rotSet, photos: [1], size: "story", html: page('<img src="photo-1.jpg" style="width:1080px;height:1440px;display:block">') });
  const rotPx = rotDesign.status === 201 ? await rgb(await image(rotDesign.body.designId), "rotated-design") : null;
  const top = rotPx?.(540, 100);
  const bottom = rotPx?.(540, 1340);
  check("D14-design", rotDesign.status === 201 && top[0] > 180 && top[2] < 80 && bottom[2] > 180 && bottom[0] < 80, `in a design the left (red) side is on top as the camera meant (top ${j(top)}, bottom ${j(bottom)}): turned once, not twice`);
  const rotCut = await call(SVC, "POST", "/cutout", { photoSet: rotSet, photo: 1 });
  check("D14-cutout", rotCut.status === 200 && rotCut.body.box && rotCut.body.box.w <= 300 && rotCut.body.box.h <= 400, `the cut-out works on the upright photo (box ${j(rotCut.body.box)})`);

  // D13 a set holds at most 10 photos: the 11th drops the oldest (no shop here, so nothing is protected)
  const full = `tg-full-${Date.now()}`;
  let last;
  for (let i = 1; i <= 11; i++) last = await call(SVC, "POST", "/auto-reel/photos", { set: full, order: i, base64: b64("still.jpg") });
  const tooSmall = await call(SVC, "POST", "/auto-reel/photos", { set: full, order: 12, base64: Buffer.from("not an image").toString("base64") });
  check("D13-limit", last.status === 200 && last.body.count === 10 && last.body.dropped?.number === 1 && /^📸 الصور وصلت 10/.test(last.body.notice) && tooSmall.status === 400 && /^⚠️/.test(tooSmall.body.ar ?? ""), `the 11th photo -> HTTP ${last.status}, dropped photo ${last.body.dropped?.number}: «${last.body.notice}»; a bad file -> ${tooSmall.status} «${tooSmall.body.ar}»`);
} catch (e) {
  rows.push(`FAIL  crashed  ${e.stack}`);
  fails.push("crashed");
} finally {
  for (const p of procs) p.kill();
  outsideServer.close();
}
console.log(rows.join("\n"));
console.log(fails.length ? `\n${fails.length} FAILED: ${fails.join(", ")}` : `\nall ${rows.length} passed`);
process.exit(fails.length ? 1 : 0);
