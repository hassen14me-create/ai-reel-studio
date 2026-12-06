// Storyboard video: one full food photo + a storyboard (JSON list of scenes) -> a vertical promo built only from code
// (python/storyboard: virtual camera, Arabic text and callouts drawn with skia, a soundtrack in the shop's pack (rhythm,
// maqam) synthesized to the same timeline). No generated footage, no provider call, no spend. A local tool: no n8n, no
// agent, no API. The look (pack, accent colour, end card) comes from the profile's videoLook.
//   node bin/storyboard-video.mjs --storyboard <sb.json> --analysis <photo.analysis.json> --photo <photo>
//        --profile <profile.json> [--track <track.json>] [--sources <sources.json>] [--name storyboard-video] [--out <dir>] [--workers N] [--keep]
// --analysis stands in for the vision step: the photo's items (id, Arabic name, point, focus), the plate, the steam point
// and the plain bands used to extend it to 9:16. The profile gives the shop name, phone, address and logo (logo.png next to it).
// --track cuts the video to a checked track (track mode: python/storyboard/track.py) instead of the pack's own music.
// Needs the engine's Python (STORYBOARD_PYTHON; the image has it, local setup in python/requirements.txt).
// Output: <out>/<name>/ video.mp4, keyframes.jpg, timeline.json, events.json, summary.json, log.txt (default out: $DATA_DIR/storyboard-test)
import fs from "node:fs";
import fsp from "node:fs/promises";
import path from "node:path";
import { parseArgs } from "node:util";
import { config } from "../src/config.js";
import { renderStoryboard } from "../src/storyboard/render.js";

const { values: a } = parseArgs({
  options: {
    storyboard: { type: "string" }, analysis: { type: "string" }, photo: { type: "string" }, profile: { type: "string" }, track: { type: "string" }, sources: { type: "string" },
    name: { type: "string", default: "storyboard-video" }, out: { type: "string" }, workers: { type: "string" }, keep: { type: "boolean", default: false },
  },
});
const fail = (m) => {
  console.error(`error: ${m}`);
  process.exit(2);
};
// a path as given, or relative to the inbox (inside the container)
const near = (p, what) => {
  if (!p) fail(`--${what} is required`);
  const c = [path.resolve(p), path.resolve(config.inboxDir, p)].find((f) => fs.existsSync(f));
  if (!c) fail(`${what} not found: ${p}`);
  return c;
};
if (!/^[\w.-]{1,64}$/.test(a.name)) fail("--name: letters, digits, . _ - only");
if (a.workers !== undefined && !/^[1-8]$/.test(a.workers)) fail("--workers: 1-8");
const inputs = { storyboard: near(a.storyboard, "storyboard"), analysis: near(a.analysis, "analysis"), photo: near(a.photo, "photo"), profile: near(a.profile, "profile") };
if (a.track) inputs.track = near(a.track, "track");
if (a.sources) inputs.sources = near(a.sources, "sources");

const out = path.join(path.resolve(a.out ?? path.join(config.dataDir, "storyboard-test")), a.name);
await fsp.rm(out, { recursive: true, force: true });
await fsp.mkdir(out, { recursive: true });
const logFile = path.join(out, "log.txt");
const log = (m) => {
  console.log(m);
  fs.appendFileSync(logFile, `${m}\n`);
};

try {
  const summary = await renderStoryboard(inputs, out, { name: a.name, log, keep: a.keep, workers: a.workers && Number(a.workers) });
  console.log(`\nvideo: ${path.join(out, "video.mp4")}\nkey frames: ${path.join(out, "keyframes.jpg")}\nsummary: ${path.join(out, "summary.json")}`);
  process.exit(summary.result.audio ? 0 : 1);
} catch (e) {
  log(`FAILED: ${e.userError ? e.message : (e.stack ?? e.message)}`);
  process.exit(e.userError ? 2 : 1);
}
