// Clips for the mock MiniMax server: clean 720x1280 (9:16) 24 fps, 8 s each, built from raw-inputs.
//   shotA.mp4  raw seg 1 (close-up dolly) slowed, then ping-ponged (no scene cut)
//   shotB.mp4  raw seg 2 (orbit) ping-ponged
//   shotC.mp4  hero ping-ponged
//   cut.mp4    the raw reel itself: hidden cuts at 2.875 s and 5.958 s
//   still.jpg  a 9:16 frame (image-01 mock output)
// usage: node test/make-mock-clips.mjs [outDir]
import fsp from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { ffmpeg, probe } from "../src/media.js";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, "..", "..");
const RAW = path.join(REPO, "raw-inputs", "hailuo-reel-raw-with-watermark.mp4");
const HERO = path.join(REPO, "raw-inputs", "hailuo-hero-cropped.mp4");
const out = path.resolve(process.argv[2] || path.join(HERE, "fixtures", "mock"));
const ENC = ["-c:v", "libx264", "-crf", "16", "-preset", "fast", "-pix_fmt", "yuv420p", "-an", "-r", "24"];
// drop the watermark band, centre-crop to 9:16, scale to 720x1280
const TO916 = "crop=768:1184:0:0,crop=666:1184:51:0,scale=720:1280:flags=lanczos,setsar=1";
const pingpong = (n) => `split[f][r];[r]reverse[rv];[f][rv]concat=n=2:v=1:a=0,loop=loop=${n}:size=999:start=0`;

await fsp.mkdir(out, { recursive: true });
const jobs = [
  // segment edges are trimmed: seg 1 ends in a lighting flash, seg 2 in a cross-fade into seg 3
  ["shotA.mp4", RAW, `[0:v]trim=start_frame=0:end_frame=64,setpts=2.2*(PTS-STARTPTS),fps=24,${TO916},${pingpong(2)},trim=duration=8[v]`],
  ["shotB.mp4", RAW, `[0:v]trim=start_frame=70:end_frame=139,setpts=PTS-STARTPTS,${TO916},${pingpong(2)},trim=duration=8[v]`],
  ["shotC.mp4", HERO, `[0:v]crop=703:1250:32:0,scale=720:1280:flags=lanczos,setsar=1,${pingpong(2)},trim=duration=8[v]`],
  ["cut.mp4", RAW, `[0:v]${TO916}[v]`],
];
for (const [name, src, graph] of jobs) {
  await ffmpeg(["-i", src, "-filter_complex", graph, "-map", "[v]", ...ENC, path.join(out, name)]);
  const p = await probe(path.join(out, name), { count: true });
  console.log(`${name}: ${p.video.width}x${p.video.height} ${p.video.fps} fps ${p.video.duration.toFixed(2)} s`);
}
await ffmpeg(["-ss", "1", "-i", path.join(out, "shotC.mp4"), "-frames:v", "1", "-q:v", "2", path.join(out, "still.jpg")]);
// a product photo for the tests: a 3:4 frame of the hero, like a phone photo
await ffmpeg(["-ss", "1", "-i", HERO, "-vf", "crop=768:1024:0:120", "-frames:v", "1", "-q:v", "2", path.join(out, "photo.jpg")]);
console.log(`still.jpg, photo.jpg -> ${out}`);
