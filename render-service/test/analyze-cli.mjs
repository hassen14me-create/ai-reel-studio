// Dev helper: print watermark / cut / motion analysis for clips.
// usage: node test/analyze-cli.mjs <clip.mp4> [...]
import path from "node:path";
import { probe } from "../src/media.js";
import { detectWatermark, detectCuts, motionProfile, fastestWindow } from "../src/analyze.js";

for (const file of process.argv.slice(2)) {
  const info = await probe(file, { count: true });
  const t0 = Date.now();
  const wm = await detectWatermark(file, info);
  const cuts = await detectCuts(file, info, { cropHeight: wm.cropHeight });
  const prof = await motionProfile(file, info, { cropHeight: wm.cropHeight });
  const fast = fastestWindow(prof, 9, cuts);
  const v = info.video;
  console.log(`${path.basename(file)}: ${v.width}x${v.height} ${v.fps}fps ${v.frames}f ${v.duration.toFixed(3)}s`);
  console.log(`  watermark: ${wm.found} crop->${wm.cropHeight}  ${JSON.stringify(wm.stats)}`);
  console.log(`  cuts: ${JSON.stringify(cuts)}`);
  console.log(`  fastest 9-frame window: start f${fast.start} (${(fast.start / v.fps).toFixed(3)}s) score ${fast.score}   [${Date.now() - t0} ms]`);
}
