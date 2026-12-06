// Detector checks D1-D7 (Stage 2.5). Needs test/fixtures/scenes from make-scene-fixtures.mjs.
//   D1 F1 four cuts @24   D2 F1 @30   D3 F2 no cut   D4 F3 soft/fast   (gated)
//   D5 F3 jump cut probe   D7 limits sweep                                (reported)
//   D6 the real raw MiniMax reel                                          (gated)
// usage: node test/scenes-check.mjs [--only D1,D4]     results: test/out/scenes/
import fs from "node:fs";
import fsp from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { probe } from "../src/media.js";
import { detectShots, readSignals } from "../src/scenes.js";
import { splitClip } from "../src/shotfiles.js";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, "..", "..");
const FIX = path.join(HERE, "fixtures", "scenes");
const OUT = path.join(HERE, "out", "scenes");
const only = (process.argv.find((a) => a.startsWith("--only=")) || "").slice(7).split(",").filter(Boolean);
const want = (id) => !only.length || only.includes(id);
if (!fs.existsSync(path.join(FIX, "expected.json"))) {
  console.error("run node test/make-scene-fixtures.mjs first");
  process.exit(2);
}
const expected = JSON.parse(fs.readFileSync(path.join(FIX, "expected.json"), "utf8"));
await fsp.rm(OUT, { recursive: true, force: true });
await fsp.mkdir(OUT, { recursive: true });

const fails = [];
const rows = [];
const check = (id, cond, what) => {
  if (!cond) fails.push(`${id}: ${what}`);
  return cond;
};
const near = (a, b, tol = 1) => Math.abs(a - b) <= tol;
const covers = (b, from, to, over = 3) => b.dropStart <= from && b.dropEnd - 1 >= to && b.dropStart >= from - over && b.dropEnd - 1 <= to + over;
const brief = (det) => det.boundaries.map((b) => `${b.type === "flash" ? b.kind : b.type}@${b.frame}${b.endFrame ? `-${b.endFrame - 1}` : ""}`).join(" ") || "none";
const meanAbs = (a, b) => {
  let s = 0;
  for (let i = 0; i < a.length; i++) s += Math.abs(a[i] - b[i]);
  return s / a.length;
};

/** Every written shot re-checks clean, and its first/last frame are the fixture frames it claims to be. */
async function verifyShotFiles(id, file, det, split, segments) {
  // shot files are written with the watermark band already cropped off: compare like with like
  const sig = await readSignals(file, await probe(file, { count: true }), { cropHeight: det.watermark.cropHeight });
  for (const w of split.files.shots) {
    const s = det.shots.find((x) => x.index === w.index);
    const again = await detectShots(w.file);
    check(id, again.boundaries.length === 0, `${w.name} re-check found ${brief(again)}`);
    const own = await readSignals(w.file, await probe(w.file, { count: true }));
    const first = meanAbs(own.thumbs[0], sig.thumbs[s.startFrame]);
    const last = meanAbs(own.thumbs.at(-1), sig.thumbs[s.endFrame - 1]);
    check(id, first < 3 && last < 3, `${w.name} first/last frame differ from source frames ${s.startFrame}/${s.endFrame - 1} (${first.toFixed(1)}/${last.toFixed(1)})`);
    if (segments) {
      const seg = segments.find((g) => s.startFrame >= g.start && s.startFrame < g.end);
      check(id, seg && s.endFrame <= seg.end, `${w.name} [${s.startFrame},${s.endFrame}) is not inside one source segment`);
    }
  }
}

async function run(id, name, file, fn, opts = {}) {
  const t0 = Date.now();
  const split = await splitClip(file, path.join(OUT, id), opts);
  const det = split.det;
  const res = await fn(det, split);
  rows.push({ test: id, input: name, boundaries: brief(det), shots: `${det.usable} usable / ${det.shots.length}`, secs: +((Date.now() - t0) / 1000).toFixed(1), ...res });
  return det;
}

const cutsCase = (id, key) =>
  run(id, `${key}.mp4 (cuts ${expected[key].asked.join(" / ")} s)`, path.join(FIX, `${key}.mp4`), async (det, split) => {
    const e = expected[key];
    check(id, det.boundaries.length === e.cuts.length && det.boundaries.every((b) => b.type === "cut"), `boundaries ${brief(det)}, expected cuts at ${e.cuts.join(", ")}`);
    e.cuts.forEach((c) => check(id, det.boundaries.some((b) => b.type === "cut" && near(b.frame, c)), `no cut within 1 frame of ${c}`));
    const counts = e.segments.map((g, i) => g.end - g.start - (i > 0) - (i < e.segments.length - 1));
    check(id, JSON.stringify(det.shots.map((s) => s.frames)) === JSON.stringify(counts) && det.shots.every((s) => s.usable), `shots ${det.shots.map((s) => s.frames).join("/")} frames, expected ${counts.join("/")}`);
    await verifyShotFiles(id, path.join(FIX, `${key}.mp4`), det, split, e.segments);
    return { found: det.boundaries.map((b) => `${b.frame} (${(b.frame / det.fps).toFixed(3)} s)`).join(", ") };
  });

if (want("D1")) await cutsCase("D1", "cuts4");
if (want("D2")) await cutsCase("D2", "cuts4-30");

if (want("D3")) {
  await run("D3", "nocut.mp4 (continuous, reversals, light change)", path.join(FIX, "nocut.mp4"), async (det, split) => {
    check("D3", det.boundaries.length === 0, `boundaries ${brief(det)}`);
    check("D3", det.shots.length === 1 && det.shots[0].frames === expected.nocut.frames && det.shots[0].usable, `shots ${JSON.stringify(det.shots.map((s) => s.frames))}`);
    await verifyShotFiles("D3", path.join(FIX, "nocut.mp4"), det, split);
    return {};
  });
}

let softDet = null;
if (want("D4") || want("D5")) {
  const e = expected.softfast;
  softDet = await run("D4", "softfast.mp4", path.join(FIX, "softfast.mp4"), async (det, split) => {
    const [d1, d2] = e.dissolves;
    check("D4", det.boundaries.some((b) => b.type === "dissolve" && covers(b, d1.from, d1.to)), `12-frame dissolve ${d1.from}-${d1.to} not found/dropped (${brief(det)})`);
    check("D4", det.boundaries.some((b) => b.type === "dissolve" && covers(b, d2.from, d2.to)), `6-frame dissolve ${d2.from}-${d2.to} not found/dropped (${brief(det)})`);
    const z = e.fastMotion[0];
    check("D4", !det.boundaries.some((b) => b.dropEnd > z.from - 3 && b.dropStart < z.to + 3), `a boundary inside the crash zoom ${z.from}-${z.to}`);
    e.cuts.forEach((c) => check("D4", det.boundaries.some((b) => b.type === "cut" && near(b.frame, c)), `no cut within 1 frame of ${c}`));
    const short = det.shots.find((s) => s.startFrame >= e.shortShot.from && s.endFrame <= e.shortShot.to + 1);
    check("D4", short && !short.usable, `the 6-frame shot ${e.shortShot.from}-${e.shortShot.to} should be listed as not usable`);
    check("D4", !split.files.shots.some((w) => w.index === short?.index), "the 6-frame shot was written as a file");
    const f = e.flashes[0];
    check("D4", det.boundaries.some((b) => b.type === "flash" && covers(b, f.from, f.to, 2)), `flash ${f.from}-${f.to} not handled as a flash (${brief(det)})`);
    const allowed = (b) =>
      e.cuts.some((c) => near(b.frame, c)) || e.dissolves.some((d) => covers(b, d.from, d.to)) || e.flashes.some((x) => covers(b, x.from, x.to, 2)) || e.probes.some((p) => near(b.frame, p.frame));
    det.boundaries.filter((b) => !allowed(b)).forEach((b) => check("D4", false, `unexpected ${b.type} at ${b.frame}`));
    await verifyShotFiles("D4", path.join(FIX, "softfast.mp4"), det, split);
    return {};
  });
  const p = e.probes[0];
  const hit = softDet.boundaries.find((b) => near(b.frame, p.frame));
  const miss = softDet.rejected.find((r) => near(r.frame, p.frame));
  rows.push({ test: "D5", input: `softfast.mp4 frame ${p.frame}: ${p.what}`, boundaries: hit ? `FOUND (scdet ${hit.score}, step ${hit.step}, ${hit.ratio}x)` : `missed${miss ? ` (${miss.why})` : ""}`, shots: "probe, not gated" });
}

if (want("D6")) {
  const raw = path.join(REPO, "raw-inputs", "hailuo-reel-raw-with-watermark.mp4");
  await run("D6", "raw MiniMax reel (watermarked, cuts known at 2.875 / 5.958 s)", raw, async (det, split) => {
    check("D6", det.watermark.found, "watermark band not detected");
    for (const f of [69, 143]) check("D6", det.boundaries.some((b) => (b.type === "cut" && near(b.frame, f)) || (b.dropStart <= f + 1 && b.dropEnd - 1 >= f - 1)), `nothing at frame ${f}`);
    check("D6", det.usable === 3, `${det.usable} usable shots, expected 3`);
    const segs = [{ start: 0, end: 69 }, { start: 69, end: 143 }, { start: 143, end: 192 }];
    await verifyShotFiles("D6", raw, det, split, segs);
    return {};
  });
}

if (want("D7")) {
  for (const [name, e] of Object.entries(expected.sweep)) {
    const det = await detectShots(path.join(FIX, "sweep", `${name}.mp4`));
    let ok;
    let detail;
    if (e.kind === "dissolve") {
      const b = det.boundaries.find((x) => x.type === "dissolve");
      ok = Boolean(b && covers(b, e.from, e.to, 3));
      const left = b ? Math.max(0, b.dropStart - e.from) + Math.max(0, e.to - (b.dropEnd - 1)) : null;
      detail = b ? `blend ${e.from}-${e.to}, dropped ${b.dropStart}-${b.dropEnd - 1}${left ? ` (${left} faint blend frame(s) kept)` : ""}` : "missed";
      ok = Boolean(b) && b.dropStart <= e.from + 1 && b.dropEnd - 1 >= e.to - 1;
    } else if (e.kind === "jump") {
      const b = det.boundaries.find((x) => near(x.frame, e.cut));
      const r = det.rejected.find((x) => near(x.frame, e.cut));
      ok = Boolean(b);
      detail = b ? `cut: scdet ${b.score}, step ${b.step} (${b.ratio}x)` : `missed${r ? `: ${r.why}` : ""}`;
    } else {
      const b = det.boundaries.find((x) => x.type === "flash");
      ok = Boolean(b && covers(b, e.from, e.to, 2));
      detail = b ? `${b.kind} ${b.frame}-${b.endFrame - 1}, dropped ${b.dropStart}-${b.dropEnd - 1}` : `missed (${brief(det)})`;
    }
    rows.push({ test: "D7", input: name, boundaries: `${ok ? "found" : "MISSED"}: ${detail}`, shots: `${det.usable} usable / ${det.shots.length}` });
  }
}

await fsp.writeFile(path.join(OUT, "results.json"), JSON.stringify({ rows, fails }, null, 2));
for (const r of rows) console.log(`${r.test.padEnd(3)} ${r.input}\n    ${r.boundaries}${r.found ? `\n    cuts at frames ${r.found}` : ""}  [${r.shots}${r.secs ? `, ${r.secs} s` : ""}]`);
console.log(fails.length ? `\nFAILED CHECKS:\n  ${fails.join("\n  ")}` : "\nALL GATED CHECKS PASSED (D1-D4, D6)");
process.exitCode = fails.length ? 1 : 0;
