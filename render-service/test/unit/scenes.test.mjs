import { test } from "node:test";
import assert from "node:assert/strict";
import { findBoundaries, planShots } from "../../src/scenes.js";

// Synthetic 32x32 grey "frames": a picture is a seeded random pattern; small noise stands in for motion.
const N = 32 * 32;
function rng(seed) {
  let s = seed >>> 0;
  return () => ((s = (s * 1664525 + 1013904223) >>> 0) / 2 ** 32);
}
const picture = (seed) => {
  const r = rng(seed);
  return Float32Array.from({ length: N }, () => 40 + r() * 170);
};
const frame = (pic, seed, noise = 1.5) => {
  const r = rng(seed);
  return Uint8Array.from(pic, (v) => Math.max(0, Math.min(255, Math.round(v + (r() - 0.5) * 2 * noise))));
};
const shift = (pic, dx) => Float32Array.from({ length: N }, (_, i) => pic[(Math.floor(i / 32) * 32 + ((i % 32) + dx + 320) % 32)]);

/** Signals for a list of frames; scdet-like scores are high where the step jumps, like ffmpeg's. */
function signals(thumbs, { fps = 24, scores } = {}) {
  const steps = thumbs.map((t, i) => (i ? t.reduce((s, v, k) => s + Math.abs(v - thumbs[i - 1][k]), 0) / N : 0));
  const sc = scores ?? steps.map((s, i) => (i ? Math.max(0, Math.min(s, Math.abs(s - steps[i - 1])) / 2.55) : 0));
  return { thumbs, scores: sc, fps };
}
const run = (sig, opts) => {
  const r = findBoundaries(sig, opts);
  return { ...r, shots: planShots({ ...r, thumbs: sig.thumbs, fps: sig.fps, frames: sig.thumbs.length }, opts) };
};
const A = picture(1);
const B = picture(2);
const C = picture(3);

test("one hard cut: both sides become shots, one safety frame dropped each side", () => {
  const thumbs = Array.from({ length: 48 }, (_, i) => frame(i < 24 ? A : B, i));
  const r = run(signals(thumbs));
  assert.equal(r.boundaries.length, 1);
  assert.equal(r.boundaries[0].type, "cut");
  assert.equal(r.boundaries[0].frame, 24);
  assert.deepEqual(r.shots.map((s) => [s.startFrame, s.endFrame]), [[0, 23], [25, 48]]);
});

test("no boundaries: the whole clip is one shot", () => {
  const thumbs = Array.from({ length: 60 }, (_, i) => frame(A, i));
  const r = run(signals(thumbs));
  assert.equal(r.boundaries.length, 0);
  assert.deepEqual(r.shots.map((s) => [s.startFrame, s.endFrame, s.usable]), [[0, 60, true]]);
});

test("sustained fast motion with a scdet spike is not a cut", () => {
  // every frame moves 3 px: big steps everywhere, so no step stands out
  const thumbs = Array.from({ length: 48 }, (_, i) => frame(shift(A, i * 3), i, 0));
  const sig = signals(thumbs);
  sig.scores[24] = 30;
  const r = run(sig);
  assert.equal(r.boundaries.length, 0);
  assert.ok(r.rejected.some((x) => x.frame === 24 && /motion/.test(x.why)));
});

test("a 2-frame flash returning to the same picture is a flash, its frames dropped", () => {
  const white = new Float32Array(N).fill(250);
  const thumbs = Array.from({ length: 48 }, (_, i) => frame(i === 20 || i === 21 ? white : A, i));
  const r = run(signals(thumbs));
  assert.equal(r.boundaries.length, 1);
  assert.equal(r.boundaries[0].type, "flash");
  assert.equal(r.boundaries[0].kind, "flash");
  assert.deepEqual([r.boundaries[0].dropStart, r.boundaries[0].dropEnd], [19, 23]);
  assert.deepEqual(r.shots.map((s) => [s.startFrame, s.endFrame]), [[0, 19], [23, 48]]);
});

test("a linear 8-frame dissolve is found and every blend frame dropped", () => {
  const thumbs = Array.from({ length: 60 }, (_, i) => {
    const t = Math.min(1, Math.max(0, (i - 25) / 9)); // blends at frames 26-33
    return frame(Float32Array.from(A, (v, k) => v * (1 - t) + B[k] * t), i);
  });
  const r = run(signals(thumbs, { scores: new Array(60).fill(0.2) }));
  assert.equal(r.boundaries.length, 1);
  const d = r.boundaries[0];
  assert.equal(d.type, "dissolve");
  assert.ok(d.dropStart <= 26 && d.dropEnd - 1 >= 33, `dropped ${d.dropStart}-${d.dropEnd - 1}`);
  assert.ok(d.dropStart >= 23 && d.dropEnd - 1 <= 36, `dropped too much: ${d.dropStart}-${d.dropEnd - 1}`);
});

test("a shot under 0.5 s is listed but not usable", () => {
  const thumbs = Array.from({ length: 60 }, (_, i) => frame(i < 24 ? A : i < 30 ? B : C, i));
  const r = run(signals(thumbs));
  assert.deepEqual(r.boundaries.map((b) => b.frame), [24, 30]);
  assert.deepEqual(r.shots.map((s) => s.usable), [true, false, true]);
  assert.match(r.shots[1].reason, /too short/);
});

test("the frame right after a cut is not a second cut (single-peak rule)", () => {
  // the frame after the cut moves on a lot (30 % of the way to another picture): far above the
  // motion around it, but far below the cut itself
  const after = Float32Array.from(B, (v, k) => v * 0.7 + C[k] * 0.3);
  const thumbs = Array.from({ length: 48 }, (_, i) => frame(i < 24 ? A : i === 24 ? B : after, i));
  const sig = signals(thumbs);
  sig.scores[25] = 6; // ffmpeg often scores the frame after a cut a little too
  const r = run(sig);
  assert.deepEqual(r.boundaries.map((b) => b.frame), [24]);
  assert.ok(r.rejected.some((x) => x.frame === 25 && /not a single peak/.test(x.why)), JSON.stringify(r.rejected));
});

test("skipFrames: nothing before it is used (first-frame mode)", () => {
  const thumbs = Array.from({ length: 72 }, (_, i) => frame(i < 48 ? A : B, i));
  const r = run(signals(thumbs), { skipFrames: 24 });
  assert.deepEqual(r.shots.map((s) => [s.startFrame, s.endFrame]), [[24, 47], [49, 72]]);
});

test("frame windows scale with fps: the same cut is found at 30 fps", () => {
  const thumbs = Array.from({ length: 60 }, (_, i) => frame(i < 30 ? A : B, i));
  const r = run(signals(thumbs, { fps: 30 }));
  assert.equal(r.boundaries.length, 1);
  assert.equal(r.boundaries[0].frame, 30);
  assert.equal(r.boundaries[0].time, 1);
});
