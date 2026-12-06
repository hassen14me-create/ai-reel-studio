// Test videos for the shot detector (D1-D7), built from the real footage in raw-inputs/ and the
// reference clips, so neighbouring shots show the same product like real multi-shot output.
// Writes <out>/<name>.mp4 + <out>/expected.json (ground truth: cut frames, dissolve/flash frames,
// which source frames each segment holds).
//   F1  cuts4.mp4      10 s, hard cuts at 2.04 / 3.58 / 5.04 / 6.54 s (frames 49 / 86 / 121 / 157)
//   F1b cuts4-30.mp4   the same cuts at 30 fps (frames 61 / 107 / 151 / 196)
//   F2  nocut.mp4      10 s continuous shot: slow push, two direction reversals, a light change
//   F3  softfast.mp4   0.5 s dissolve, crash zoom inside a shot, a 6-frame shot between hard cuts,
//                      a jump cut inside one scene, a 2-frame white flash, a 0.25 s dissolve
//   sweep/*.mp4        limits: dissolves of 4/8/12/24 frames, jump cuts 0.5/1/2 s apart, flashes of 1/2/4 frames
// usage: node test/make-scene-fixtures.mjs [outDir]
import fs from "node:fs";
import fsp from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { ffmpeg, probe } from "../src/media.js";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, "..", "..");
const RAW = path.join(REPO, "raw-inputs", "hailuo-reel-raw-with-watermark.mp4");
const HERO = path.join(REPO, "raw-inputs", "hailuo-hero-cropped.mp4");
const REF = path.join(REPO, "reference-reel", "assets", "src");
const out = path.resolve(process.argv[2] || path.join(HERE, "fixtures", "scenes"));
const srcDir = path.join(out, "src");
const sweepDir = path.join(out, "sweep");
for (const f of [RAW, HERO, path.join(REF, "a2.mp4"), path.join(REF, "h.mp4")]) {
  if (!fs.existsSync(f)) throw new Error(`missing ${f}`);
}
await fsp.mkdir(srcDir, { recursive: true });
await fsp.mkdir(sweepDir, { recursive: true });

const SIZE = "720:1280";
const NEAR_LOSSLESS = ["-c:v", "libx264", "-crf", "6", "-preset", "fast", "-pix_fmt", "yuv420p", "-an"];
const DELIVER = ["-c:v", "libx264", "-crf", "16", "-preset", "fast", "-pix_fmt", "yuv420p", "-an", "-movflags", "+faststart"];
const NORM = "settb=AVTB,format=yuv420p,setsar=1";

// --- 1. sources, all 720x1280 @24 fps
// raw reel (768x1344): drop the watermark band, centre-crop 9:16. Segments: 0-68 close-up dolly,
// 69-142 orbit, 143-191 wide shot that crash-zooms (143-152) into a side close-up.
const TO916 = `crop=768:1184:0:0,crop=666:1184:51:0,scale=${SIZE}:flags=lanczos`;
// reference clips are 48 fps interpolated: played at 24 fps they are smooth 2x slow motion
const REF916 = (w) => `crop=1080:1920:${Math.round((w - 1080) / 2)}:0,scale=${SIZE}:flags=lanczos`;
const sources = {
  seg1: [RAW, `trim=start_frame=0:end_frame=63,setpts=PTS-STARTPTS,${TO916}`],
  seg2: [RAW, `trim=start_frame=70:end_frame=133,setpts=PTS-STARTPTS,${TO916}`],
  side: [RAW, `trim=start_frame=155:end_frame=192,setpts=PTS-STARTPTS,${TO916}`],
  hero: [HERO, `crop=703:1250:32:0,scale=${SIZE}:flags=lanczos`],
  a2s: [path.join(REF, "a2.mp4"), `setpts=N/24/TB,${REF916(1246)}`],
  hs: [path.join(REF, "h.mp4"), `setpts=N/24/TB,${REF916(1180)}`],
};
for (const [name, [file, vf]] of Object.entries(sources)) {
  await ffmpeg(["-i", file, "-vf", `${vf},${NORM}`, "-r", "24", ...NEAR_LOSSLESS, path.join(srcDir, `${name}.mp4`)]);
}
// derived sources: a ping-pong close-up (87 frames) and a long continuous hero (240 frames, reversals at 116 and 232)
const S = (n) => path.join(srcDir, `${n}.mp4`);
await ffmpeg(["-i", S("seg1"), "-filter_complex", `[0:v]trim=start_frame=20:end_frame=63,setpts=PTS-STARTPTS,split[f][r];[r]trim=start_frame=0:end_frame=43,reverse,trim=start_frame=1,setpts=PTS-STARTPTS[rv];[f][rv]concat=n=2:v=1:a=0,${NORM}[v]`, "-map", "[v]", "-r", "24", ...NEAR_LOSSLESS, S("seg1pp")]);
await ffmpeg(["-i", S("hs"), "-filter_complex", `[0:v]split=3[a][b][c];[b]reverse,trim=start_frame=1,setpts=PTS-STARTPTS[rb];[c]trim=start_frame=1:end_frame=8,setpts=PTS-STARTPTS[tc];[a][rb][tc]concat=n=3:v=1:a=0,${NORM}[v]`, "-map", "[v]", "-r", "24", ...NEAR_LOSSLESS, S("hspp")]);

for (const n of Object.keys(sources).concat(["seg1pp", "hspp"])) {
  const p = await probe(S(n), { count: true });
  console.log(`src ${n}: ${p.video.frames} frames @${p.video.fps}`);
}

// --- 2. assembly helpers
// piece = { src, start, n, fps?, vf? }: n frames from source frame `start`, optionally resampled to `fps`
function pieceGraph(i, p, label) {
  const fps = p.fps ?? 24;
  const base =
    fps === 24
      ? `[${i}:v]trim=start_frame=${p.start}:end_frame=${p.start + p.n},setpts=PTS-STARTPTS`
      : `[${i}:v]trim=start=${p.start / 24}:duration=${p.n / fps + 0.25},setpts=PTS-STARTPTS,fps=${fps},trim=end_frame=${p.n},setpts=PTS-STARTPTS`;
  return `${base}${p.vf ? `,${p.vf}` : ""},${NORM}[${label}]`;
}

/** items: pieces joined by hard cuts; an item can also be { xfade: [pieceA, pieceB], frames } (a dissolve of `frames`). */
async function assemble(file, items, { fps = 24, post } = {}) {
  const inputs = [];
  const graph = [];
  const labels = [];
  let k = 0;
  for (const [j, item] of items.entries()) {
    if (item.xfade) {
      const [a, b] = item.xfade;
      inputs.push(S(a.src), S(b.src));
      graph.push(pieceGraph(k, { fps, ...a }, `xa${j}`), pieceGraph(k + 1, { fps, ...b }, `xb${j}`));
      graph.push(`[xa${j}][xb${j}]xfade=transition=fade:duration=${item.frames / fps}:offset=${(a.n - item.frames) / fps}[p${j}]`);
      k += 2;
    } else {
      inputs.push(S(item.src));
      graph.push(pieceGraph(k, { fps, ...item }, `p${j}`));
      k += 1;
    }
    labels.push(`[p${j}]`);
  }
  graph.push(`${labels.join("")}concat=n=${labels.length}:v=1:a=0${post ? `,${post}` : ""}[v]`);
  await ffmpeg([...inputs.flatMap((f) => ["-i", f]), "-filter_complex", graph.join(";"), "-map", "[v]", "-r", String(fps), ...DELIVER, file]);
  const p = await probe(file, { count: true });
  return p.video.frames;
}

const expected = {};
const flashBox = (a, b) => `drawbox=x=0:y=0:w=iw:h=ih:color=white@0.85:t=fill:enable='between(n,${a},${b})'`;

// --- F1: hard cuts at 2.04 / 3.58 / 5.04 / 6.54 s
const F1 = [
  { src: "seg1", start: 0 }, // close-up dolly
  { src: "seg2", start: 0 }, // orbit
  { src: "side", start: 0 }, // side close-up
  { src: "hero", start: 0 }, // hero, light beam
  { src: "seg1pp", start: 0 }, // close-up again (ping-pong: one direction reversal, not a cut)
];
for (const [name, fps, counts] of [["cuts4", 24, [49, 37, 35, 36, 83]], ["cuts4-30", 30, [61, 46, 44, 45, 104]]]) {
  const items = F1.map((p, i) => ({ ...p, n: counts[i] }));
  const frames = await assemble(path.join(out, `${name}.mp4`), items, { fps });
  let at = 0;
  const segments = items.map((p) => {
    const s = { src: p.src, srcStart: p.start, start: at, end: at + p.n };
    at += p.n;
    return s;
  });
  expected[name] = {
    fps,
    frames,
    cuts: segments.slice(1).map((s) => s.start),
    asked: [2.04, 3.58, 5.04, 6.54],
    segments,
  };
}

// --- F2: one continuous shot (slow push, reversals at frames 116 and 232) with a light change at 6.0-7.5 s
{
  const ramp = "min(max((t-6)/1.5\\,0)\\,1)";
  const frames = await assemble(path.join(out, "nocut.mp4"), [{ src: "hspp", start: 0, n: 240, vf: `eq=eval=frame:brightness='0.10*${ramp}':contrast='1+0.15*${ramp}'` }]);
  expected.nocut = { fps: 24, frames, cuts: [], segments: [{ src: "hspp", srcStart: 0, start: 0, end: 240 }] };
}

// --- F3: soft and fast
{
  // synthetic crash zoom on the orbit: 1.0 -> 1.6 over 9 frames (power3, like the template's fake zoom), then held
  const zoom = "zoompan=z='if(lt(on\\,36)\\,1\\,1+0.6*pow(min((on-36)/9\\,1)\\,3))':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s=720x1280:fps=24";
  const items = [
    { xfade: [{ src: "seg1", start: 0, n: 60 }, { src: "seg2", start: 0, n: 60, vf: zoom }], frames: 12 }, // 0-107: dissolve 49-59, zoom 84-92
    { src: "side", start: 0, n: 6 }, // 108-113: a 6-frame shot
    { src: "a2s", start: 0, n: 42 }, // 114-155: slow orbit
    { xfade: [{ src: "a2s", start: 78, n: 60 }, { src: "side", start: 7, n: 30 }], frames: 6 }, // 156-239: jump cut at 156 (same orbit, 36 frames later), dissolve 211-215
  ];
  const frames = await assemble(path.join(out, "softfast.mp4"), items, { post: flashBox(186, 187) });
  expected.softfast = {
    fps: 24,
    frames,
    cuts: [108, 114],
    // blend frames: xfade's first frame is still 100 % the outgoing shot
    dissolves: [{ from: 49, to: 59 }, { from: 211, to: 215 }],
    flashes: [{ from: 186, to: 187 }],
    fastMotion: [{ from: 84, to: 92, what: "crash zoom 1.0->1.6 inside the orbit shot" }],
    probes: [{ frame: 156, what: "jump cut inside one scene (same orbit, 1.5 s later)" }],
    shortShot: { from: 108, to: 113 },
  };
}

// --- sweep: where the limits are
expected.sweep = {};
for (const L of [4, 8, 12, 24]) {
  const name = `dissolve-${L}f`;
  const frames = await assemble(path.join(sweepDir, `${name}.mp4`), [{ xfade: [{ src: "seg1", start: 0, n: 36 + L }, { src: "seg2", start: 0, n: 36 + L }], frames: L }]);
  expected.sweep[name] = { kind: "dissolve", fps: 24, frames, from: 37, to: 36 + L - 1 };
}
for (const off of [12, 24, 48]) {
  const name = `jump-${off / 24}s`;
  const frames = await assemble(path.join(sweepDir, `${name}.mp4`), [{ src: "a2s", start: 0, n: 36 }, { src: "a2s", start: 36 + off, n: 36 }]);
  expected.sweep[name] = { kind: "jump", fps: 24, frames, cut: 36, gapSeconds: off / 24 };
}
for (const k of [1, 2, 4]) {
  const name = `flash-${k}f`;
  const frames = await assemble(path.join(sweepDir, `${name}.mp4`), [{ src: "hs", start: 0, n: 72 }], { post: flashBox(36, 36 + k - 1) });
  expected.sweep[name] = { kind: "flash", fps: 24, frames, from: 36, to: 36 + k - 1 };
}

await fsp.writeFile(path.join(out, "expected.json"), JSON.stringify(expected, null, 2));
for (const [name, e] of Object.entries(expected)) if (e.frames) console.log(`${name}: ${e.frames} frames @${e.fps}`);
console.log(`sweep: ${Object.keys(expected.sweep).join(", ")}`);
console.log(`-> ${out}`);
