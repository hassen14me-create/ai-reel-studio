// Part B editor: a reel spec (shots with roles, photos, texts, music, length) -> a finished reel.
//   node bin/make-reel.mjs <spec.json> [--footage <dir>] [--out <dir>] [--keep]
// Shot files are relative to --footage (default $DATA_DIR/shots-test); photos and music to the spec file or
// the inbox. Output: <out>/<name>/ video.mp4, preview.jpg, safezone.jpg, timeline.json, summary.json, log.txt
// (default out: $DATA_DIR/reels-test). No provider calls, no spend.
// Inside the container:  docker exec render-v2 node bin/make-reel.mjs /data/inbox/test-inputs/reels/shoe-reel.json
import fs from "node:fs";
import fsp from "node:fs/promises";
import path from "node:path";
import { parseArgs } from "node:util";
import { config } from "../src/config.js";
import { DEFAULT_MUSIC } from "../src/edit/project.js";
import { renderReel } from "../src/edit/render-reel.js";

const { values: a, positionals } = parseArgs({
  allowPositionals: true,
  options: { footage: { type: "string" }, out: { type: "string" }, keep: { type: "boolean", default: false } },
});
const fail = (m) => {
  console.error(`error: ${m}`);
  process.exit(2);
};
if (!positionals[0]) fail("usage: node bin/make-reel.mjs <spec.json> [--footage <dir>] [--out <dir>] [--keep]");
const specFile = [path.resolve(positionals[0]), path.resolve(config.inboxDir, positionals[0])].find((f) => fs.existsSync(f));
if (!specFile) fail(`spec not found: ${positionals[0]}`);
const spec = JSON.parse(fs.readFileSync(specFile, "utf8"));
const footage = path.resolve(a.footage ?? path.join(config.dataDir, "shots-test"));
const near = (p, what) => {
  const c = [path.resolve(path.dirname(specFile), p), path.resolve(config.inboxDir, p)].find((f) => fs.existsSync(f));
  if (!c) fail(`${what} not found: ${p}`);
  return c;
};
for (const s of spec.shots ?? []) {
  s.path = path.resolve(footage, s.file);
  if (!fs.existsSync(s.path)) fail(`shot ${s.id}: ${s.file} not found under ${footage}`);
}
for (const p of spec.photos ?? []) p.path = near(p.file, `photo ${p.id}`);
spec.music = { ...(spec.music ?? {}) };
spec.music.path = !spec.music.src || spec.music.src === "default" ? DEFAULT_MUSIC : near(spec.music.src, "music");

const outDir = path.resolve(a.out ?? path.join(config.dataDir, "reels-test"), spec.name ?? "reel");
await fsp.rm(outDir, { recursive: true, force: true });
await fsp.mkdir(outDir, { recursive: true });
const logFile = path.join(outDir, "log.txt");
const log = (m) => {
  fs.appendFileSync(logFile, `${new Date().toISOString()} ${m}\n`);
  console.log(m);
};
try {
  await renderReel(spec, outDir, { log, keep: a.keep });
  log(`-> ${outDir} (video.mp4, preview.jpg, safezone.jpg, timeline.json, summary.json)`);
} catch (e) {
  log(`FAILED: ${e.userError ? e.message : e.stack || e.message}`);
  process.exitCode = 1;
}
