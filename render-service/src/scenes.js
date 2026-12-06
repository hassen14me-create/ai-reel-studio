// Shot detector (Stage 2.5 reel mode): one multi-shot clip -> separate shots.
// Works from the video's pixels only; it never uses the prompt or provider metadata, and assumes no
// cut times or shot count. Signals (one decode each):
//   - ffmpeg scdet score per frame (0-100), the scene-change score the brief asks for
//   - small grey thumbnails per frame, for the checks scdet can't make
// Boundaries:
//   cut      scdet score AND a thumbnail step far above the steps around it. Sustained fast motion
//            (crash zoom, whip) has big steps on both sides, so it is not a cut.
//   flash    a jump where the frames before and after match (a light flash, or an insert of <= 4
//            frames): not a scene change; those frames are dropped and the two sides become shots.
//   dissolve the frames s before and s after differ like different shots, no single step does, the
//            change is monotonic and the middle frame is a blend of the two ends; blend frames dropped.
// Shots are the spans between boundaries minus `safetyFrames` at each side; shorter than
// minShotSeconds -> listed, not usable. No boundaries -> the whole clip is one shot.
import { ffmpeg, probe } from "./media.js";
import { detectWatermark } from "./analyze.js";

export const SCENES_VERSION = 1;

// Tuned on test/fixtures/scenes (built from real MiniMax footage) and the raw MiniMax reel; see
// test/scenes-check.mjs. Frame counts are for 24 fps and scale with the clip's fps.
export const DEFAULTS = {
  thumbWidth: 64,
  // cut: scdet >= cutScore (scdet ~ 39x select's scene score: 0.15 there ~ 5.9 here), and the thumbnail
  // step (mean abs grey difference, 0-255) >= cutStep and >= cutRatio x the median step around it
  cutScore: 4,
  cutStep: 12,
  cutRatio: 3.5,
  neighbourFrames: 6,
  peakFactor: 2, // a cut is one step at least 2x the steps right before and after it
  peakShare: 0.35, // ...unless the next step carries >= 35 % too and continues the change (a 2-frame cut)
  // flash / insert: frames before and after match within flashMatch x the jump itself
  flashMaxFrames: 4,
  flashMatch: 0.35,
  flashLuma: 15, // mean brightness change that makes it a "flash" rather than an "insert" (report only)
  // dissolve
  dissolveSpans: [3, 6, 12], // half-window in frames: dissolves of ~2-24 frames
  dissolveMinChange: 25, // ends differ at least this much (thumbnail units)
  dissolveMonotonic: 0.55, // end-to-end change / sum of steps (1 = every pixel moves one way)
  dissolveMaxNcc: 0.35, // the two ends are different pictures (normalised correlation)
  dissolveMaxStepShare: 0.4, // no single step carries the change (that would be a cut)
  dissolveMaxResidual: 0.25, // middle frame vs the best blend of the ends, relative to the change
  blendAlpha: 0.08, // frames with a blend weight in (a, 1-a) count as transition frames
  // shots
  safetyFrames: 1,
  minShotSeconds: 0.5,
  fastMotion: 12, // mean thumbnail step above this = fast motion (prep must not interpolate it)
};

const median = (arr) => {
  if (!arr.length) return 0;
  const s = [...arr].sort((a, b) => a - b);
  return s[Math.floor(s.length / 2)];
};

function meanAbsDiff(a, b) {
  let s = 0;
  for (let i = 0; i < a.length; i++) s += Math.abs(a[i] - b[i]);
  return s / a.length;
}

function meanLuma(a) {
  let s = 0;
  for (let i = 0; i < a.length; i++) s += a[i];
  return s / a.length;
}

function ncc(a, b) {
  const n = a.length;
  const ma = meanLuma(a);
  const mb = meanLuma(b);
  let sab = 0;
  let saa = 0;
  let sbb = 0;
  for (let i = 0; i < n; i++) {
    const x = a[i] - ma;
    const y = b[i] - mb;
    sab += x * y;
    saa += x * x;
    sbb += y * y;
  }
  return saa && sbb ? sab / Math.sqrt(saa * sbb) : 1;
}

/** Blend weight of m between a (0) and b (1), and how far m is from that blend (mean abs). */
function blendFit(a, b, m) {
  let num = 0;
  let den = 0;
  for (let i = 0; i < a.length; i++) {
    const d = b[i] - a[i];
    num += (m[i] - a[i]) * d;
    den += d * d;
  }
  const alpha = den ? num / den : 0;
  let r = 0;
  for (let i = 0; i < a.length; i++) r += Math.abs(m[i] - (a[i] + alpha * (b[i] - a[i])));
  return { alpha, residual: r / a.length };
}

const r2 = (x) => Math.round(x * 100) / 100;

/**
 * Decode the two signals. cropHeight drops a bottom watermark band first (both signals see the same
 * picture). Returns { scores, thumbs[], width, height, fps, frames }.
 */
export async function readSignals(file, info, { cropHeight, thumbWidth = DEFAULTS.thumbWidth } = {}) {
  const { width, height, fps } = info.video;
  const ch = cropHeight && cropHeight < height ? cropHeight : height;
  const crop = ch < height ? `crop=${width}:${ch}:0:0,` : "";
  const { stdout: meta } = await ffmpeg(["-i", file, "-an", "-vf", `${crop}scdet=threshold=100,metadata=print:file=-`, "-f", "null", "-"]);
  const scores = [...meta.matchAll(/lavfi\.scd\.score=([\d.]+)/g)].map((m) => Number(m[1]));
  const tw = thumbWidth;
  const th = Math.max(2, Math.round((tw * ch) / width / 2) * 2);
  const { stdout } = await ffmpeg(["-i", file, "-an", "-vf", `${crop}scale=${tw}:${th}:flags=area,format=gray`, "-f", "rawvideo", "-"], { binary: true });
  const size = tw * th;
  const n = Math.floor(stdout.length / size);
  const thumbs = Array.from({ length: n }, (_, i) => stdout.subarray(i * size, (i + 1) * size));
  if (scores.length !== n) throw new Error(`scene signals disagree: ${scores.length} scores vs ${n} frames`);
  return { scores, thumbs, width: tw, height: th, fps, frames: n };
}

/**
 * Boundaries from the signals (pure: no ffmpeg, unit-testable).
 * signals: { scores[], thumbs[] (equal-length typed arrays), fps }.
 * Returns { boundaries[], rejected[], steps[] }. Each boundary drops frames [dropStart, dropEnd).
 */
export function findBoundaries(signals, options = {}) {
  const o = { ...DEFAULTS, ...options };
  const { scores, thumbs, fps = 24 } = signals;
  const n = thumbs.length;
  const k = (frames) => Math.max(1, Math.round((frames * fps) / 24));
  const nb = k(o.neighbourFrames);
  const steps = thumbs.map((t, i) => (i ? meanAbsDiff(thumbs[i - 1], t) : 0));
  const localMedian = (i) => {
    const vals = [];
    for (let j = i - nb; j <= i + nb; j++) if (j >= 1 && j < n && Math.abs(j - i) >= 2) vals.push(steps[j]);
    return median(vals);
  };
  const boundaries = [];
  const rejected = [];
  const safety = o.safetyFrames;

  // 1. cuts and flashes, from scdet candidates
  const candidates = [];
  for (let i = 1; i < n; i++) if (scores[i] >= Math.min(o.cutScore, 2) || steps[i] >= o.cutStep) candidates.push(i);
  let skipUntil = 0;
  for (const i of candidates) {
    if (i < skipUntil) continue;
    const med = localMedian(i);
    const ratio = steps[i] / Math.max(med, 0.5);
    const info = { frame: i, time: +(i / fps).toFixed(3), score: r2(scores[i]), step: r2(steps[i]), median: r2(med), ratio: r2(ratio) };
    const prev = steps[i - 1] ?? 0;
    const next = steps[i + 1] ?? 0;
    // a cut smeared over 2 frames (one half-blended frame): both steps big, the change continues
    const pair = i + 1 < n && next >= o.peakShare * steps[i] && next >= o.cutStep / 2 ? meanAbsDiff(thumbs[i - 1], thumbs[i + 1]) : 0;
    const soft = pair >= Math.max(steps[i], next) * 1.1;
    const peak = steps[i] >= o.peakFactor * Math.max(prev, next);
    const jump = steps[i] >= o.cutStep && ratio >= o.cutRatio && scores[i] >= o.cutScore;
    // flash / insert: within flashMaxFrames the picture returns to what it was before the jump
    // (checked before the single-peak rule: a 1-frame flash has two equal steps, in and out)
    let flash = null;
    for (let len = 1; jump && len <= k(o.flashMaxFrames) && i + len < n; len++) {
      const back = meanAbsDiff(thumbs[i - 1], thumbs[i + len]);
      if (back <= o.flashMatch * steps[i] && back <= Math.max(3 * med, o.cutStep)) {
        flash = { len, back };
        break;
      }
    }
    if (!jump || (!flash && !peak && !soft)) {
      if (scores[i] >= 2 || ratio >= 2) {
        const why =
          scores[i] < o.cutScore ? `scdet ${r2(scores[i])} < ${o.cutScore}`
          : steps[i] < o.cutStep ? `step ${r2(steps[i])} < ${o.cutStep}`
          : ratio < o.cutRatio ? `step only ${r2(ratio)}x the motion around it (needs ${o.cutRatio}x): motion, not a cut`
          : `not a single peak (steps around it ${r2(prev)} / ${r2(next)}): motion or the frame after a cut`;
        rejected.push({ ...info, why });
      }
      continue;
    }
    if (flash) {
      const end = i + flash.len;
      let luma = 0;
      for (let j = i; j < end; j++) luma += meanLuma(thumbs[j]);
      const around = (meanLuma(thumbs[i - 1]) + meanLuma(thumbs[end])) / 2;
      const kind = Math.abs(luma / flash.len - around) >= o.flashLuma ? "flash" : "insert";
      boundaries.push({ type: "flash", kind, ...info, endFrame: end, frames: flash.len, back: r2(flash.back), dropStart: Math.max(0, i - safety), dropEnd: Math.min(n, end + safety) });
      skipUntil = end + 1;
      continue;
    }
    if (soft) {
      // the half-blended frame i is dropped too; the new shot starts at i + 1
      boundaries.push({ type: "cut", soft: true, ...info, step: r2(pair), dropStart: Math.max(0, i - safety), dropEnd: Math.min(n, i + 1 + safety) });
      skipUntil = i + 2;
      continue;
    }
    boundaries.push({ type: "cut", ...info, dropStart: Math.max(0, i - safety), dropEnd: Math.min(n, i + safety) });
    skipUntil = i + 1;
  }

  // 2. dissolves: windows clear of the cuts/flashes found above
  const blocked = (a, b) => boundaries.some((x) => x.dropStart <= b && x.dropEnd - 1 >= a);
  const found = [];
  for (const span of o.dissolveSpans.map(k)) {
    for (let c = span; c + span < n; c++) {
      const A = c - span;
      const B = c + span;
      if (blocked(A, B)) continue;
      const E = meanAbsDiff(thumbs[A], thumbs[B]);
      if (E < o.dissolveMinChange) continue;
      let tv = 0;
      let maxStep = 0;
      for (let j = A + 1; j <= B; j++) {
        tv += steps[j];
        if (steps[j] > maxStep) maxStep = steps[j];
      }
      const mono = tv ? E / tv : 0;
      if (mono < o.dissolveMonotonic || maxStep > o.dissolveMaxStepShare * E) continue;
      const corr = ncc(thumbs[A], thumbs[B]);
      if (corr > o.dissolveMaxNcc) continue;
      const fit = blendFit(thumbs[A], thumbs[B], thumbs[c]);
      const rel = fit.residual / E;
      if (rel > o.dissolveMaxResidual || fit.alpha < 0.2 || fit.alpha > 0.8) continue;
      found.push({ c, A, B, span, E, mono, corr, rel, alpha: fit.alpha, score: E * mono * (1 - rel) });
    }
  }
  found.sort((a, b) => b.score - a.score);
  const accepted = [];
  for (const w of found) {
    if (accepted.some((x) => x.A <= w.B && w.A <= x.B)) continue;
    // transition frames: blend weight strictly between the ends, contiguous around the centre.
    // The best-scoring window can end on frames that are still part of the blend, so re-fit with
    // ends 2 frames outside the run until it stops growing (never across another boundary).
    const lo = Math.max(0, ...boundaries.filter((x) => x.dropEnd - 1 < w.A).map((x) => x.dropEnd));
    const hi = Math.min(n - 1, ...boundaries.filter((x) => x.dropStart > w.B).map((x) => x.dropStart - 1));
    let [a, b] = [w.A, w.B];
    let first = w.c;
    let last = w.c;
    for (let iter = 0; iter < 4; iter++) {
      const alphaOf = (m) => blendFit(thumbs[a], thumbs[b], thumbs[m]).alpha;
      first = Math.min(first, last);
      while (first - 1 > a && alphaOf(first - 1) > o.blendAlpha) first--;
      while (last + 1 < b && alphaOf(last + 1) < 1 - o.blendAlpha) last++;
      const [na, nb] = [Math.max(lo, first - 2), Math.min(hi, last + 2)];
      if (na >= a && nb <= b) break;
      [a, b] = [Math.min(a, na), Math.max(b, nb)];
    }
    accepted.push({ ...w, A: Math.min(w.A, first - 1), B: Math.max(w.B, last + 1) });
    boundaries.push({
      type: "dissolve",
      frame: first,
      time: +(first / fps).toFixed(3),
      endFrame: last + 1,
      frames: last + 1 - first,
      change: r2(w.E),
      monotonic: r2(w.mono),
      ncc: r2(w.corr),
      residual: r2(w.rel),
      dropStart: Math.max(0, first - safety),
      dropEnd: Math.min(n, last + 1 + safety),
    });
  }
  boundaries.sort((a, b) => a.dropStart - b.dropStart);
  return { boundaries, rejected, steps };
}

/**
 * Shots between the boundaries. skipFrames: frames at the start that are never used (first-frame mode).
 * Each shot: index, startFrame, endFrame (exclusive), times, frames, usable/reason, before/after, motion, brightness.
 */
export function planShots({ boundaries, steps, thumbs, fps = 24, frames }, options = {}) {
  const o = { ...DEFAULTS, ...options };
  const skip = Math.max(0, Math.round(o.skipFrames ?? 0));
  const minFrames = Math.ceil(o.minShotSeconds * fps - 1e-6);
  const spans = [];
  let start = 0;
  let before = { type: "clip-start" };
  for (const b of boundaries) {
    spans.push({ startFrame: start, endFrame: b.dropStart, before, after: b });
    start = b.dropEnd;
    before = b;
  }
  spans.push({ startFrame: start, endFrame: frames, before, after: { type: "clip-end" } });
  const shots = [];
  for (const s of spans) {
    const startFrame = Math.max(s.startFrame, skip);
    const endFrame = s.endFrame;
    if (endFrame <= startFrame) continue;
    const count = endFrame - startFrame;
    let motion = 0;
    let luma = 0;
    for (let j = startFrame; j < endFrame; j++) {
      if (j > startFrame) motion += steps[j];
      luma += meanLuma(thumbs[j]);
    }
    motion = count > 1 ? motion / (count - 1) : 0;
    const label = (b) => (b.type === "flash" ? `${b.kind} @${b.time}s` : b.type === "cut" || b.type === "dissolve" ? `${b.type} @${b.time}s` : b.type);
    shots.push({
      index: shots.length + 1,
      startFrame,
      endFrame,
      start: +(startFrame / fps).toFixed(3),
      end: +(endFrame / fps).toFixed(3),
      frames: count,
      duration: +(count / fps).toFixed(3),
      usable: count >= minFrames,
      reason: count >= minFrames ? null : `too short (${(count / fps).toFixed(2)} s < ${o.minShotSeconds} s)`,
      before: label(s.before),
      after: label(s.after),
      motion: r2(motion),
      speed: motion > o.fastMotion ? "fast" : "slow",
      brightness: Math.round(luma / count),
    });
  }
  return shots;
}

/**
 * Detect the shots in a clip. options: { watermark: "auto" | "crop" | "none", skipSeconds, ...DEFAULTS overrides }.
 * Returns { version, file facts, watermark, boundaries, shots, rejected, params }.
 */
export async function detectShots(file, options = {}) {
  const info = await probe(file, { count: true });
  if (!info.video) throw new Error("not a readable video");
  const { width, height, fps } = info.video;
  let wm = { found: false, cropHeight: height };
  const mode = options.watermark ?? "auto";
  if (mode === "auto") wm = await detectWatermark(file, info);
  else if (mode === "crop") wm = { found: true, forced: true, cropHeight: Math.floor((height * 1184) / 1344 / 2) * 2 };
  const sig = await readSignals(file, info, { cropHeight: wm.cropHeight, thumbWidth: options.thumbWidth });
  const params = { ...DEFAULTS, ...options, skipFrames: Math.round((options.skipSeconds ?? 0) * fps) };
  const { boundaries, rejected, steps } = findBoundaries({ ...sig, fps }, params);
  const shots = planShots({ boundaries, steps, thumbs: sig.thumbs, fps, frames: sig.frames }, params);
  return {
    version: SCENES_VERSION,
    width,
    height,
    fps: +fps.toFixed(3),
    frames: sig.frames,
    duration: +(sig.frames / fps).toFixed(3),
    watermark: { mode, found: wm.found, cropHeight: wm.cropHeight },
    skipFrames: params.skipFrames,
    boundaries,
    shots,
    usable: shots.filter((s) => s.usable).length,
    rejected,
    params: Object.fromEntries(Object.keys(DEFAULTS).map((key) => [key, params[key]])),
  };
}
