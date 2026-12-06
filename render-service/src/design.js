// Designs: a self-contained HTML page written by the agent -> one PNG (an Instagram post, story or square).
// The HTML comes from an AI, so it renders in a sandbox:
//   - JavaScript is off;
//   - only files inside the design's own working folder load (the HTML, the bundled fonts, the chosen photos): every
//     other request (http/https, IP addresses, other files, iframes, navigations) is aborted, and Chrome starts with a
//     dead proxy and no name resolution as a second wall;
//   - Chrome gets a clean environment (none of the service's keys), a throwaway profile, a time limit and low priority;
//   - limits on the HTML size and the PNG size; one design at a time.
// Photos are chosen by number (of the chat's photo set) and appear in the folder as photo-N.jpg; a photo's cut-out
// (background removed, see src/cutout.js) as cutout-N.png; the active shop's logo and templates (src/profiles.js) as
// logo.png and template-N.jpg.
import crypto from "node:crypto";
import fs from "node:fs";
import fsp from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";
import puppeteer from "puppeteer-core";
import { config, ROOT } from "./config.js";
import { UserError } from "./template.js";
import { MAX_SET } from "./auto/photosets.js";

export const SIZES = { post: [1080, 1350], story: [1080, 1920], square: [1080, 1080] };
export const DESIGN_LIMITS = { htmlBytes: 200 * 1024, pngBytes: 8 * 1024 * 1024 }; // render time: config.designRenderMs
const FONT_DIR = path.join(ROOT, "templates", "blocks-v1", "assets", "fonts");
export const FONTS = [
  { family: "Readex Pro", file: "ReadexPro-VF.ttf", weight: "200 700" },
  { family: "Amiri", file: "Amiri-Regular.ttf", weight: "400" },
  { family: "Amiri", file: "Amiri-Bold.ttf", weight: "700" },
];

export const designDir = (id) => path.join(config.designsDir, id);

/** The Chrome to use: the container's pinned chrome-headless-shell, else HyperFrames' local copy (dev machines). */
export function chromePath() {
  const env = process.env.PRODUCER_HEADLESS_SHELL_PATH || process.env.HYPERFRAMES_BROWSER_PATH;
  if (env) return env;
  const base = path.join(os.homedir(), ".cache", "hyperframes", "chrome", "chrome-headless-shell");
  for (const v of fs.existsSync(base) ? fs.readdirSync(base).sort().reverse() : []) {
    for (const sub of fs.readdirSync(path.join(base, v))) {
      const exe = path.join(base, v, sub, process.platform === "win32" ? "chrome-headless-shell.exe" : "chrome-headless-shell");
      if (fs.existsSync(exe)) return exe;
    }
  }
  throw new Error("chrome-headless-shell not found (set PRODUCER_HEADLESS_SHELL_PATH)");
}

/**
 * Check a POST /design body. Two kinds: a free page ({html, size}) or a design on a saved template ({template, slots,
 * cutouts: at most one product}: no html, the page is built from the template's slots). Returns { set, photos, cutouts,
 * size, html, colorMatch, shop, caption, template, slots, sourceText }.
 */
export function validateDesign(body) {
  if (!body || typeof body !== "object" || Array.isArray(body)) throw new UserError("body must be a JSON object");
  for (const k of Object.keys(body)) if (!["photoSet", "photos", "cutouts", "size", "html", "colorMatch", "shop", "caption", "template", "slots", "sourceText"].includes(k)) throw new UserError(`unknown field "${k}"`);
  if (body.sourceText !== undefined && typeof body.sourceText !== "string") throw new UserError("sourceText: Hassan's message (filled by n8n)");
  const onTemplate = body.template !== undefined && body.template !== null && body.template !== "" && body.template !== 0;
  if (onTemplate) {
    if (!Number.isInteger(body.template) || body.template < 1) throw new UserError("template: the number of the shop's saved template, e.g. 1");
    if (typeof body.html === "string" && body.html.trim()) throw new UserError("a design on a saved template has no html: its texts go in the template's slots");
    if ((body.photos ?? []).length) throw new UserError("a design on a saved template uses no photos, only the product's cut-out (cutouts: [N])");
    if ((body.cutouts ?? []).length > 1) throw new UserError("a design on a saved template has one product: cutouts [N]");
  } else {
    if (body.slots !== undefined && body.slots !== "" && !(typeof body.slots === "object" && body.slots && !Object.keys(body.slots).length)) throw new UserError("slots belong to a design on a saved template (template: N)");
    if (!SIZES[body.size]) throw new UserError(`size: ${Object.keys(SIZES).map((s) => `"${s}" (${SIZES[s].join("x")})`).join(", ")}`);
    if (typeof body.html !== "string" || !body.html.trim()) throw new UserError("html: the design as one self-contained HTML page");
    if (Buffer.byteLength(body.html) > DESIGN_LIMITS.htmlBytes) throw new UserError(`html: at most ${DESIGN_LIMITS.htmlBytes / 1024} KB`);
  }
  const numbers = (field, example) => {
    const v = body[field] ?? [];
    if (!Array.isArray(v) || v.some((n) => !(Number.isInteger(n) && n >= 1 && n <= MAX_SET)) || new Set(v).size !== v.length) {
      throw new UserError(`${field}: photo numbers from the chat's photo set, e.g. ${example} (1-${MAX_SET}, no repeats)`);
    }
    return v;
  };
  if (body.colorMatch !== undefined && typeof body.colorMatch !== "boolean") throw new UserError("colorMatch: true (the default: cut-outs gently matched to the one background photo) or false (their colours exactly as cut)");
  if (body.shop !== undefined && (typeof body.shop !== "string" || !/^(|none|s\d{1,4})$/.test(body.shop))) throw new UserError(`shop: the active shop's id (s1 ...), "none" (بدون محل) or "" (no shop chosen)`);
  if (body.caption !== undefined && typeof body.caption !== "string") throw new UserError("caption: the Instagram caption text");
  const photos = numbers("photos", "[1] or [1, 3]");
  const cutouts = numbers("cutouts", "[2]");
  if ((photos.length || cutouts.length) && (typeof body.photoSet !== "string" || !/^[\w-]{1,64}$/.test(body.photoSet))) throw new UserError("photoSet: the chat's photo set, e.g. tg-123");
  if (!onTemplate) {
    for (const [re, list, field, file] of [
      [/photo-(\d+)\.jpg/g, photos, "photos", (n) => `photo-${n}.jpg`],
      [/cutout-(\d+)\.png/g, cutouts, "cutouts", (n) => `cutout-${n}.png`],
    ]) {
      const missing = [...new Set([...body.html.matchAll(re)].map((m) => Number(m[1])))].filter((n) => !list.includes(n));
      if (missing.length) throw new UserError(`the html uses ${missing.map(file).join(", ")} but ${field} lists ${list.length ? list.join(", ") : "none"}`);
    }
  }
  return { set: body.photoSet ?? null, photos, cutouts, size: onTemplate ? null : body.size, html: onTemplate ? null : body.html, colorMatch: body.colorMatch ?? true, shop: body.shop, caption: body.caption, template: onTemplate ? body.template : null, slots: onTemplate ? (body.slots ?? {}) : null, sourceText: body.sourceText };
}

/**
 * The agent's HTML + our font faces and base styles; Arabic right-to-left unless the page says otherwise. fonts: more
 * faces ({family, file (its name in fonts/), weight}) for pages the service builds itself (post pieces).
 */
export function prepareHtml(html, [w, h], fonts = []) {
  const faces = [...FONTS, ...fonts].map((f) => `@font-face{font-family:"${f.family}";src:url("fonts/${f.file}");font-weight:${f.weight};font-style:normal;font-display:block}`).join("");
  const style = `<style data-service>${faces}html,body{margin:0;padding:0;width:${w}px;height:${h}px;overflow:hidden}*{box-sizing:border-box}</style>`;
  let out = html.trim();
  if (!/<html[\s>]/i.test(out)) out = `<html><head></head><body>${out}</body></html>`;
  out = out.replace(/<html(\s[^>]*)?>/i, (tag, attrs = "") => {
    let a = attrs;
    if (!/\sdir\s*=/i.test(a)) a += ' dir="rtl"';
    if (!/\slang\s*=/i.test(a)) a += ' lang="ar"';
    return `<html${a}>`;
  });
  if (!/<head[\s>]/i.test(out)) out = out.replace(/<html[^>]*>/i, (t) => `${t}<head></head>`);
  out = out.replace(/<head(\s[^>]*)?>/i, (t) => `${t}<meta charset="utf-8">${style}`);
  return `<!doctype html>\n${out.replace(/^<!doctype[^>]*>/i, "")}`;
}

let chain = Promise.resolve();
/** One design at a time; the next waits. */
function serialized(fn) {
  const run = chain.then(fn, fn);
  chain = run.catch(() => {});
  return run;
}

/**
 * Makes the function that lowers a Chrome process's CPU priority, so the bots on the same machine stay responsive (Windows:
 * the idle class, Linux: nice 19; the renderers start later and inherit it). If the priority can't be set it is logged
 * once and Chrome runs at normal priority; never swallowed silently.
 */
export function makePriorityLowerer({ set = os.setPriority, warn = (m) => console.warn(m) } = {}) {
  let warned = false;
  return (pid) => {
    try {
      set(pid, os.constants.priority.PRIORITY_LOW);
      return true;
    } catch (e) {
      if (!warned) {
        warned = true;
        warn(`design: could not lower Chrome's CPU priority (pid ${pid}): ${e.message}; Chrome runs at normal priority`);
      }
      return false;
    }
  };
}
const lowerPriority = makePriorityLowerer();

/** "launch 640 ms, render 91 ms, write 3 ms"; a stage that did not finish shows "-", and a failed run says where it stopped. */
export function describeStages(s = {}) {
  const part = (name, ms) => `${name} ${Number.isFinite(ms) ? `${ms} ms` : "-"}`;
  return `${[part("launch", s.launchMs), part("render", s.renderMs), part("write", s.writeMs)].join(", ")}${s.failedIn ? `; stopped in ${s.failedIn}` : ""}`;
}

/** The log line of a failed /design call: the status and message the caller got, and where a render stopped. */
export function designFailureLine({ method, route, status, message, stages, retried }) {
  const where = stages ? ` [${describeStages(stages)}${Number.isFinite(stages.totalMs) ? `; ${stages.totalMs} ms` : ""}${retried ? "; after a retry" : ""}]` : "";
  return `design failed: ${method} ${route} -> HTTP ${status}: ${message}${where}`;
}

/**
 * Runs a render; when it is the first one of this process and hit its time limit (error.renderTimeout), runs it once more.
 * The first Chrome start after the service boots can stall (once, 20 s, on a laptop); the next one is normal. A second
 * timeout, or any other error, is thrown as it is (the second marked .retried).
 */
export async function retryFirstTimeout(run, { first, log = (m) => console.log(m) } = {}) {
  try {
    return await run();
  } catch (e) {
    if (!first || !e?.renderTimeout) throw e;
    log(`design: the first render of this process timed out (${describeStages(e.stages)}); trying once more`);
    try {
      return await run();
    } catch (e2) {
      if (e2 && typeof e2 === "object") e2.retried = true;
      throw e2;
    }
  }
}

let firstRender = true; // only the first render of this process may be retried (retryFirstTimeout)

/**
 * Render { html, size } with photos { n: file } into outDir (design.html, design.png).
 * For pages the service builds itself (post pieces, sample sheets), not the agent's: fonts [{family, path, file (its
 * name in fonts/), weight}], assets {name: path} (copied next to the page under these names) and canvas [w, h] (a
 * size other than the post / story / square ones).
 * Returns { width, height, bytes, ms, blocked: [urls], stages: { launchMs, renderMs, writeMs } }. A failure carries
 * .stages ({ launchMs, renderMs, writeMs, totalMs, failedIn }), and .renderTimeout when the time limit was hit.
 */
export function renderDesign(args, outDir, opts = {}) {
  return serialized(() => {
    const first = firstRender;
    firstRender = false;
    return retryFirstTimeout(() => renderOnce(args, outDir, opts), { first });
  });
}

async function renderOnce({ html, size, photos = {}, cutouts = {}, files = {}, fonts = [], assets = {}, canvas = null }, outDir, { renderMs = config.designRenderMs, log = () => {} } = {}) {
  const [w, h] = canvas ?? SIZES[size];
  const work = await fsp.mkdtemp(path.join(os.tmpdir(), "design-"));
  const profile = await fsp.mkdtemp(path.join(os.tmpdir(), "design-profile-"));
  const stages = { launchMs: null, renderMs: null, writeMs: null, totalMs: null, failedIn: null };
  let stage = "prepare";
  let browser;
  let timer;
  let t0 = Date.now();
  try {
    await fsp.mkdir(path.join(work, "fonts"));
    for (const f of FONTS) await fsp.copyFile(path.join(FONT_DIR, f.file), path.join(work, "fonts", f.file));
    for (const f of fonts) {
      if (!/^[\w-]+\.(ttf|otf)$/.test(f.file)) throw new Error(`not a font file name: ${f.file}`);
      await fsp.copyFile(f.path, path.join(work, "fonts", f.file));
    }
    for (const [n, file] of Object.entries(photos)) await fsp.copyFile(file, path.join(work, `photo-${n}.jpg`));
    for (const [n, file] of Object.entries(cutouts)) await fsp.copyFile(file, path.join(work, `cutout-${n}.png`));
    for (const [name, file] of Object.entries(files)) {
      if (!/^(logo\.png|template\.jpg)$/.test(name)) throw new Error(`not a shop file name: ${name}`);
      await fsp.copyFile(file, path.join(work, name));
    }
    for (const [name, file] of Object.entries(assets)) {
      if (!/^a-[\w-]{1,60}\.(png|jpg)$/.test(name)) throw new Error(`not an asset name: ${name}`);
      await fsp.copyFile(file, path.join(work, name));
    }
    const page_ = prepareHtml(html, [w, h], fonts);
    await fsp.writeFile(path.join(work, "index.html"), page_);
    await fsp.mkdir(outDir, { recursive: true });
    await fsp.writeFile(path.join(outDir, "design.html"), html);

    t0 = Date.now();
    const root = pathToFileURL(work).href.replace(/\/?$/, "/");
    const blocked = [];
    let timedOut = false;
    const timeout = new Promise((_, reject) => {
      timer = setTimeout(() => {
        timedOut = true;
        const e = new UserError(`the design took longer than ${renderMs / 1000} s to render; make it simpler`);
        e.renderTimeout = true;
        reject(e);
      }, renderMs);
    });
    const render = async () => {
      stage = "launch";
      const launched = await puppeteer.launch({
        executablePath: chromePath(),
        headless: "shell",
        userDataDir: profile,
        env: { PATH: process.env.PATH ?? "", HOME: profile, TMPDIR: os.tmpdir(), LANG: "C.UTF-8", ...(process.platform === "win32" ? { SystemRoot: process.env.SystemRoot, TEMP: os.tmpdir(), TMP: os.tmpdir() } : {}) },
        args: [
          "--no-sandbox",
          "--disable-setuid-sandbox",
          "--no-zygote",
          "--disable-dev-shm-usage",
          "--disable-gpu",
          "--font-render-hinting=none",
          "--host-resolver-rules=MAP * ~NOTFOUND",
          "--proxy-server=http://127.0.0.1:9",
          "--proxy-bypass-list=<-loopback>",
          "--disable-background-networking",
          "--disable-component-update",
          "--disable-sync",
          "--disable-extensions",
          "--no-first-run",
          "--mute-audio",
        ],
      });
      stages.launchMs = Date.now() - t0;
      if (timedOut) {
        // the time limit passed while Chrome was starting: the cleanup below has already run without it
        launched.process()?.kill("SIGKILL");
        throw new Error("timed out while Chrome was starting");
      }
      browser = launched;
      log(`chrome started (${stages.launchMs} ms)`);
      const pid = browser.process()?.pid;
      if (pid) lowerPriority(pid); // renderers start later and inherit it (no zygote)
      stage = "render";
      const tRender = Date.now();
      const page = await browser.newPage();
      await page.setJavaScriptEnabled(false);
      await page.setViewport({ width: w, height: h, deviceScaleFactor: 1 });
      await page.setRequestInterception(true);
      page.on("request", (r) => {
        const u = r.url();
        let inside = false;
        try {
          inside = new URL(u).href.startsWith(root) || u.startsWith("data:");
        } catch {
          /* not a URL */
        }
        if (inside) return r.continue();
        if (blocked.length < 20) blocked.push(u.slice(0, 200));
        return r.abort("blockedbyclient");
      });
      await page.goto(root + "index.html", { waitUntil: "load", timeout: renderMs });
      log(`loaded (${Date.now() - t0} ms)`);
      await page.waitForNetworkIdle({ idleTime: 150, timeout: renderMs }).catch(() => {});
      log(`network idle (${Date.now() - t0} ms)`);
      await page.evaluate(() => document.fonts.ready.then(() => document.fonts.size)).catch(() => {});
      log(`fonts ready (${Date.now() - t0} ms)`);
      const png = await page.screenshot({ type: "png", clip: { x: 0, y: 0, width: w, height: h }, captureBeyondViewport: false });
      if (png.length > DESIGN_LIMITS.pngBytes) throw new UserError(`the PNG is ${(png.length / 1048576).toFixed(1)} MB (limit ${DESIGN_LIMITS.pngBytes / 1048576} MB); use fewer or smaller photos`);
      stages.renderMs = Date.now() - tRender;
      stage = "write";
      const tWrite = Date.now();
      await fsp.writeFile(path.join(outDir, "design.png"), png);
      stages.writeMs = Date.now() - tWrite;
      return { width: w, height: h, bytes: png.length, ms: Date.now() - t0, blocked, stages: { launchMs: stages.launchMs, renderMs: stages.renderMs, writeMs: stages.writeMs } };
    };
    const rendering = render();
    rendering.catch(() => {}); // after a timeout it fails when Chrome is killed below; never an unhandled rejection
    return await Promise.race([rendering, timeout]);
  } catch (e) {
    if (e && typeof e === "object") e.stages = { ...stages, totalMs: Date.now() - t0, failedIn: stage };
    throw e;
  } finally {
    clearTimeout(timer);
    if (browser) {
      const proc = browser.process();
      await Promise.race([browser.close().catch(() => {}), new Promise((r) => setTimeout(r, 3000))]);
      if (proc && proc.exitCode === null) proc.kill("SIGKILL");
    }
    await fsp.rm(work, { recursive: true, force: true });
    await fsp.rm(profile, { recursive: true, force: true, maxRetries: 3 }).catch(() => {});
  }
}

export const newDesignId = () => {
  const d = new Date().toISOString().replace(/[-:T]/g, "").slice(0, 14);
  return `${d.slice(0, 8)}-${d.slice(8)}-${crypto.randomBytes(3).toString("hex")}`;
};
