// Coded video, first version: one product, a shop name and three Arabic lines -> a 15-20 s vertical promo built only from
// code (HyperFrames / GSAP; no generated footage, no provider call, no spend). A local tool: no n8n, no agent, no API.
//   node bin/coded-video.mjs (--photo <product photo> | --cutout <png with alpha>)
//        --shop "<shop name>" --line "<hook>" --line "<middle>" --line "<call to action>"
//        (--whatsapp "<number>" | --profile <profile.json>) [--logo <png>] [--accent #rrggbb] [--seconds 15..20]
//        [--music <file>] [--name coded-video] [--out <dir>] [--keep]
// --photo is cut out with the service's own ISNet cut-out (cached in the output folder); --profile takes the shop name, the
// WhatsApp number, the first colour and the logo (logo.png next to it) from a shop profile unless a flag says otherwise.
// Output: <out>/<name>/ video.mp4, keyframes.jpg, safezone.jpg, timeline.json, summary.json, log.txt (default out: $DATA_DIR/coded-test)
import fs from "node:fs";
import fsp from "node:fs/promises";
import path from "node:path";
import { parseArgs } from "node:util";
import { config } from "../src/config.js";
import { cutout, seeThroughWarning } from "../src/cutout.js";
import { uprightPhoto } from "../src/photo.js";
import { renderCoded } from "../src/coded/render.js";

const { values: a } = parseArgs({
  options: {
    photo: { type: "string" }, cutout: { type: "string" }, shop: { type: "string" }, line: { type: "string", multiple: true }, whatsapp: { type: "string" },
    profile: { type: "string" }, logo: { type: "string" }, accent: { type: "string" }, seconds: { type: "string" }, music: { type: "string" },
    name: { type: "string", default: "coded-video" }, out: { type: "string" }, keep: { type: "boolean", default: false },
  },
});
const fail = (m) => {
  console.error(`error: ${m}`);
  process.exit(2);
};
// a path as given, or relative to the inbox (inside the container)
const near = (p, what) => {
  const c = [path.resolve(p), path.resolve(config.inboxDir, p)].find((f) => fs.existsSync(f));
  if (!c) fail(`${what} not found: ${p}`);
  return c;
};
if (!a.photo === !a.cutout) fail("give the product as --photo <file> or --cutout <png with alpha> (exactly one)");
if (!/^[\w.-]{1,64}$/.test(a.name)) fail("--name: letters, digits, . _ - only");

let shop = a.shop;
let whatsapp = a.whatsapp;
let accent = a.accent;
let logo = a.logo ? near(a.logo, "logo") : undefined;
if (a.profile) {
  const pf = near(a.profile, "profile");
  const p = JSON.parse(fs.readFileSync(pf, "utf8"));
  shop ??= p.name;
  whatsapp ??= p.contact?.whatsapp ?? undefined;
  accent ??= p.colors?.[0];
  const pl = path.join(path.dirname(pf), "logo.png");
  if (!logo && p.logo && fs.existsSync(pl)) logo = pl;
  if (!whatsapp) fail(`the profile ${a.profile} has no WhatsApp number: pass --whatsapp`);
}

const out = path.join(path.resolve(a.out ?? path.join(config.dataDir, "coded-test")), a.name);
await fsp.rm(out, { recursive: true, force: true });
await fsp.mkdir(out, { recursive: true });
const logFile = path.join(out, "log.txt");
const log = (m) => {
  console.log(m);
  fs.appendFileSync(logFile, `${m}\n`);
};

try {
  let product;
  if (a.cutout) product = near(a.cutout, "cut-out");
  else {
    // work on a copy so nothing is written next to the original photo
    const inputDir = path.join(out, "input");
    await fsp.mkdir(inputDir, { recursive: true });
    const copy = path.join(inputDir, `photo${path.extname(near(a.photo, "photo")).toLowerCase()}`);
    await fsp.copyFile(near(a.photo, "photo"), copy);
    const up = await uprightPhoto(copy);
    if (up.rotated) log(`photo turned upright (EXIF orientation ${up.orientation})`);
    const c = await cutout(copy);
    log(`cut-out: ${c.width}x${c.height}, ${c.cached ? "cached" : `${c.ms} ms`}, coverage ${c.coverage}`);
    const w = seeThroughWarning(c, 1);
    if (w) log(`warning: ${w}`);
    product = c.file;
  }
  const input = { lines: a.line ?? [], shop, whatsapp, length: a.seconds === undefined ? 15 : Number(a.seconds), accent };
  const summary = await renderCoded(input, { product, logo, music: a.music ? near(a.music, "music") : undefined }, out, { name: a.name, log, keep: a.keep });
  console.log(`\nvideo: ${path.join(out, "video.mp4")}\nkey frames: ${path.join(out, "keyframes.jpg")}\nsafe zone: ${path.join(out, "safezone.jpg")}\nsummary: ${path.join(out, "summary.json")}`);
  process.exit(summary.result.audio ? 0 : 1);
} catch (e) {
  log(`FAILED: ${e.userError ? e.message : (e.stack ?? e.message)}`);
  process.exit(e.userError ? 2 : 1);
}
