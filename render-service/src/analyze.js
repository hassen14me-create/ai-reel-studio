// Clip analysis: watermark detection, hidden-cut detection, motion profile.
import { ffmpeg } from "./media.js";

/** Decode `count` frames spread over the clip as 8-bit gray, optionally cropped to a band. */
async function grayFrames(file, { frames: total, count, width, cropY = 0, cropH, srcW, srcH }) {
  const step = Math.max(1, Math.floor(total / count));
  const h0 = cropH ?? srcH;
  const height = Math.max(2, Math.round((h0 * width) / srcW / 2) * 2);
  const vf = [
    `select='not(mod(n\\,${step}))'`,
    `crop=${srcW}:${h0}:0:${cropY}`,
    `scale=${width}:${height}:flags=area`,
    "format=gray",
  ].join(",");
  const { stdout } = await ffmpeg(["-i", file, "-vf", vf, "-fps_mode", "passthrough", "-frames:v", String(count), "-f", "rawvideo", "-"], {
    binary: true,
  });
  const size = width * height;
  const n = Math.floor(stdout.length / size);
  return { width, height, list: Array.from({ length: n }, (_, i) => stdout.subarray(i * size, (i + 1) * size)) };
}

function sobel(px, w, h) {
  const out = new Float32Array(w * h);
  for (let y = 1; y < h - 1; y++) {
    for (let x = 1; x < w - 1; x++) {
      const i = y * w + x;
      const gx = px[i - w + 1] + 2 * px[i + 1] + px[i + w + 1] - px[i - w - 1] - 2 * px[i - 1] - px[i + w - 1];
      const gy = px[i + w - 1] + 2 * px[i + w] + px[i + w + 1] - px[i - w - 1] - 2 * px[i - w] - px[i - w + 1];
      out[i] = Math.hypot(gx, gy);
    }
  }
  return out;
}

/**
 * MiniMax web-app downloads burn a semi-transparent logo into the bottom band. A logo is a
 * compact cluster of edges at the same pixels in every frame, while the footage behind it
 * moves (its brightness follows the background, so only edge position is reliable).
 * We sample frames across the WHOLE clip and only report a watermark when the static-edge
 * cluster is present in every sample, the same in both halves of the clip, and shaped like
 * a logo (a short, wide strip low in the frame). Returns { found, cropHeight, stats }.
 */
export async function detectWatermark(file, info) {
  const { width: srcW, height: srcH, frames } = info.video;
  const bandH = Math.round((srcH * 0.14) / 2) * 2; // bottom 14 %: the 768x1344 logo sits in the last ~5 %
  const cropY = srcH - bandH;
  const count = Math.min(24, Math.max(8, Math.floor(frames / 4)));
  const g = await grayFrames(file, { frames, count, width: 384, cropY, cropH: bandH, srcW, srcH });
  const { width: w, height: h, list } = g;
  if (list.length < 6) return { found: false, cropHeight: srcH, stats: { samples: list.length, reason: "too few frames" } };

  const edges = list.map((f) => sobel(f, w, h));
  const EDGE = 50; // Sobel magnitude on 0-255 gray; the logo's weakest strokes on bright purple are ~70
  const staticMask = (idx) => {
    const m = new Uint8Array(w * h);
    for (let i = 0; i < w * h; i++) {
      let minE = Infinity;
      for (const k of idx) if (edges[k][i] < minE) minE = edges[k][i];
      m[i] = minE > EDGE ? 1 : 0;
    }
    return m;
  };
  const all = [...list.keys()];
  const half = Math.floor(list.length / 2);
  const mAll = staticMask(all);
  const mA = staticMask(all.slice(0, half));
  const mB = staticMask(all.slice(half));
  let nAll = 0;
  let inter = 0;
  let union = 0;
  let x0 = w;
  let x1 = -1;
  let y0 = h;
  let y1 = -1;
  for (let i = 0; i < w * h; i++) {
    inter += mA[i] & mB[i];
    union += mA[i] | mB[i];
    if (!mAll[i]) continue;
    nAll++;
    const x = i % w;
    const y = Math.floor(i / w);
    if (x < x0) x0 = x;
    if (x > x1) x1 = x;
    if (y < y0) y0 = y;
    if (y > y1) y1 = y;
  }
  const iou = union ? inter / union : 0;
  const toSrc = srcW / w;
  const box = nAll ? { x: Math.round(x0 * toSrc), y: Math.round(cropY + y0 * toSrc), w: Math.round((x1 - x0 + 1) * toSrc), h: Math.round((y1 - y0 + 1) * toSrc) } : null;
  const stats = { samples: list.length, staticEdgePx: nAll, iou: +iou.toFixed(2), box };
  // Logo-shaped: enough edge pixels, same cluster in both halves, a wide strip (>= 15 % of the
  // width, <= 6 % of the height) in the bottom 10 % of the frame. Footage gives ~0 static pixels.
  const found =
    nAll >= 100 && iou >= 0.6 && box.w >= srcW * 0.15 && box.h <= srcH * 0.06 && box.y >= srcH * 0.9;
  // Spec: crop=768:1184:0:0 for 768x1344 -> keep the same proportion for other sizes.
  const cropHeight = found ? Math.floor((srcH * 1184) / 1344 / 2) * 2 : srcH;
  return { found, cropHeight, stats };
}

/** Hidden cuts via ffmpeg scene score (spec: gt(scene,0.15)). Returns frame indices and times. */
export async function detectCuts(file, info, { cropHeight, threshold = 0.15 } = {}) {
  const { width, height, fps } = info.video;
  const crop = cropHeight && cropHeight < height ? `crop=${width}:${cropHeight}:0:0,` : "";
  const { stderr } = await ffmpeg(["-i", file, "-an", "-vf", `${crop}select='gt(scene\\,${threshold})',showinfo`, "-f", "null", "-"]);
  const cuts = [];
  for (const m of stderr.matchAll(/n:\s*\d+\s+pts:\s*\d+\s+pts_time:([\d.]+)/g)) {
    const t = Number(m[1]);
    cuts.push({ time: +t.toFixed(3), frame: Math.round(t * fps) });
  }
  return cuts;
}

/** Mean absolute frame difference per frame (0-255), at low resolution. Index i = change from frame i-1 to i. */
export async function motionProfile(file, info, { cropHeight } = {}) {
  const { width, height } = info.video;
  const crop = cropHeight && cropHeight < height ? `crop=${width}:${cropHeight}:0:0,` : "";
  const { stdout } = await ffmpeg([
    "-i", file, "-an",
    "-vf", `${crop}scale=96:-2,format=gray,tblend=all_mode=difference,signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=-`,
    "-f", "null", "-",
  ]);
  const vals = [...stdout.matchAll(/YAVG=([\d.]+)/g)].map((m) => Number(m[1]));
  return [0, ...vals]; // tblend drops the first frame
}

/**
 * Start frame of the `len`-frame window with the most motion that doesn't cross a cut and
 * doesn't overlap any `avoid` range ([startSec, endSec] in source time, 24 fps frames).
 * If every window overlaps an avoid range, the rule is dropped and `relaxed` is set.
 */
export function fastestWindow(profile, len, cuts = [], { avoid = [], fps = 24 } = {}) {
  const cutFrames = new Set(cuts.map((c) => c.frame));
  const maxStart = profile.length - len;
  const pick = (respectAvoid) => {
    let best = -1;
    let bestScore = -1;
    for (let s = 0; s <= maxStart; s++) {
      let crosses = false;
      let score = 0;
      for (let k = s; k < s + len; k++) {
        if (k > s && cutFrames.has(k)) crosses = true;
        if (k > s) score += profile[k] || 0;
      }
      if (crosses) continue;
      if (respectAvoid && avoid.some(([a, b]) => s / fps < b && (s + len) / fps > a)) continue;
      if (score > bestScore) {
        best = s;
        bestScore = score;
      }
    }
    return best < 0 ? null : { start: best, score: +bestScore.toFixed(2) };
  };
  return pick(true) ?? { ...(pick(false) ?? { start: 0, score: 0 }), relaxed: avoid.length > 0 };
}
