// Free: split any local video into shots with the Stage 2.5 detector. No provider calls, no spend.
//   node bin/split-shots.mjs <video> [--out dir] [--skip-seconds 1] [--watermark auto|crop|none] [--no-files] [--json]
// Writes <out>/shots/sNN.mp4, sheet.jpg, cuts.jpg, check.mp4, detect.json (default out: <video name>-shots/ next to it).
// Inside the container:  docker exec render-v2 node bin/split-shots.mjs /data/inbox/fixtures/cuts4.mp4
import path from "node:path";
import { parseArgs } from "node:util";
import { splitClip } from "../src/shotfiles.js";

const { values: a, positionals } = parseArgs({
  allowPositionals: true,
  options: {
    out: { type: "string" },
    "skip-seconds": { type: "string", default: "0" },
    watermark: { type: "string", default: "auto" },
    "no-files": { type: "boolean", default: false },
    json: { type: "boolean", default: false },
  },
});
const file = positionals[0];
if (!file || !["auto", "crop", "none"].includes(a.watermark)) {
  console.error("usage: node bin/split-shots.mjs <video> [--out dir] [--skip-seconds 1] [--watermark auto|crop|none] [--no-files] [--json]");
  process.exit(2);
}
const abs = path.resolve(file);
const out = path.resolve(a.out ?? path.join(path.dirname(abs), `${path.basename(abs, path.extname(abs))}-shots`));
const { det, files, seconds } = await splitClip(abs, out, { watermark: a.watermark, skipSeconds: Number(a["skip-seconds"]), files: !a["no-files"] });

if (a.json) {
  console.log(JSON.stringify(det, null, 2));
  process.exit(0);
}
console.log(`${path.basename(abs)}: ${det.width}x${det.height} ${det.fps} fps, ${det.frames} frames (${det.duration} s), watermark ${det.watermark.found ? "cropped" : "none"}, detector v${det.version}`);
console.log(det.boundaries.length ? "boundaries:" : "boundaries: none (the whole clip is one shot)");
for (const b of det.boundaries) {
  const what = b.type === "flash" ? b.kind : b.soft ? "cut (2-frame)" : b.type;
  const facts = b.score !== undefined ? `scdet ${b.score}, step ${b.step} (${b.ratio}x the motion around it)` : `change ${b.change}, monotonic ${b.monotonic}, blend fit ${b.residual}`;
  console.log(`  ${what.padEnd(13)} at ${String(b.time).padEnd(6)} s  frame ${b.frame}${b.endFrame ? `-${b.endFrame - 1}` : ""}  dropped ${b.dropStart}-${b.dropEnd - 1}  ${facts}`);
}
console.table(det.shots.map((s) => ({ shot: `s${String(s.index).padStart(2, "0")}`, from: s.start, to: s.end, frames: s.frames, seconds: s.duration, used: s.usable ? "yes" : `no: ${s.reason}`, motion: `${s.speed} (${s.motion})`, before: s.before, after: s.after })));
console.log(`${det.usable} usable shot(s); detect ${seconds.detect} s, total ${seconds.total} s`);
console.log(`-> ${out} (${[files.shots.length ? "shots/" : null, "sheet.jpg", files.cuts && "cuts.jpg", files.check && "check.mp4", "detect.json"].filter(Boolean).join(", ")})`);
