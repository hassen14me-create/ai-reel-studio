// Finishing a cut-out (plain pixel maths on RGBA buffers; the files go in and out through ffmpeg):
//   cleanEdges    always, when the cut-out is made (src/cutout-worker.mjs): the semi-transparent edge pixels still carry
//                 the photo's old background (C = aF + (1 - a)B), so their true colour F is recovered, and the alpha is
//                 choked a little so the faint outer halo goes. The light sharpen after it runs in ffmpeg (SHARPEN).
//   matchColours  by default, when a design puts cut-outs on one background photo (POST /design): a gentle colour match
//                 in Lab. The scene's brightness and contrast pull the product partway, its tint shifts it a little,
//                 saturation follows it a little. It is the client's product: its colour must stay recognisable (the
//                 stronger match tried first, light 0.3 and a saturation floor of 0.75, muted it too much).
import fs from "node:fs";
import { ffmpeg, probe } from "./media.js";

export const EDGE = { lo: 0.03, hi: 0.97, under: 8, choke: 18 };
// luma-only unsharp mask; the alpha is split off first so it stays exactly as cleanEdges left it
export const SHARPEN = "[0:v]format=rgba,split[c][a];[a]alphaextract[al];[c]format=yuv444p,unsharp=5:5:0.8:5:5:0,format=rgba[s];[s][al]alphamerge,format=rgba";
export const GENTLE = { light: 0.18, contrast: 0.25, tint: 0.15, sat: 0.1, satMin: 0.92, satMax: 1.15, contrastMin: 0.8, contrastMax: 1.25 };

const clamp8 = (v) => (v < 0 ? 0 : v > 255 ? 255 : Math.round(v));

/**
 * The cut-out with clean edges: { rgba, background: [r, g, b] (the old background, the median colour of the pixels
 * that are almost fully transparent) or null (too few of them: colours left as they are), recovered (pixels fixed) }.
 */
export function cleanEdges(src, w, h) {
  const n = w * h;
  const out = Buffer.from(src);
  const hist = [new Uint32Array(256), new Uint32Array(256), new Uint32Array(256)];
  let under = 0;
  for (let i = 0; i < n; i++) {
    if (src[i * 4 + 3] >= EDGE.under) continue;
    under++;
    for (let k = 0; k < 3; k++) hist[k][src[i * 4 + k]]++;
  }
  const median = (hk) => {
    let c = 0;
    for (let v = 0; v < 256; v++) if ((c += hk[v]) > under >> 1) return v;
    return 255;
  };
  const bg = under >= Math.max(200, n * 0.005) ? hist.map(median) : null;
  let recovered = 0;
  for (let i = 0; i < n; i++) {
    const a8 = src[i * 4 + 3];
    const a = a8 / 255;
    if (bg && a > EDGE.lo && a < EDGE.hi) {
      for (let k = 0; k < 3; k++) out[i * 4 + k] = clamp8((src[i * 4 + k] - (1 - a) * bg[k]) / a);
      recovered++;
    }
    out[i * 4 + 3] = clamp8(((a8 - EDGE.choke) * 255) / (255 - EDGE.choke));
  }
  return { rgba: out, background: bg, recovered };
}

// ---- sRGB <-> CIE Lab (D65)
const LIN = Float64Array.from({ length: 256 }, (_, i) => {
  const c = i / 255;
  return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
});
const toSrgb = (c) => 255 * (c <= 0.0031308 ? 12.92 * c : 1.055 * c ** (1 / 2.4) - 0.055);
const f = (t) => (t > 216 / 24389 ? Math.cbrt(t) : ((24389 / 27) * t + 16) / 116);
const fi = (t) => (t ** 3 > 216 / 24389 ? t ** 3 : (116 * t - 16) / (24389 / 27));
export function toLab(r, g, b) {
  const R = LIN[r];
  const G = LIN[g];
  const B = LIN[b];
  const fx = f((0.4124 * R + 0.3576 * G + 0.1805 * B) / 0.95047);
  const fy = f(0.2126 * R + 0.7152 * G + 0.0722 * B);
  const fz = f((0.0193 * R + 0.1192 * G + 0.9505 * B) / 1.08883);
  return [116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)];
}
export function fromLab(L, a, b) {
  const fy = (L + 16) / 116;
  const X = fi(fy + a / 500) * 0.95047;
  const Y = fi(fy);
  const Z = fi(fy - b / 200) * 1.08883;
  return [3.2406 * X - 1.5372 * Y - 0.4986 * Z, -0.9689 * X + 1.8758 * Y + 0.0415 * Z, 0.0557 * X - 0.204 * Y + 1.057 * Z].map((c) => clamp8(toSrgb(Math.max(0, c))));
}

/** Mean L, a, b, the spread of L and the mean chroma of the pixels `take(i)` picks out of a buffer with `step` bytes per pixel. */
function labStats(buf, step, take) {
  let n = 0;
  let sL = 0;
  let sL2 = 0;
  let sa = 0;
  let sb = 0;
  let sc = 0;
  const count = buf.length / step;
  for (let i = 0; i < count; i++) {
    if (!take(i)) continue;
    const [L, a, b] = toLab(buf[i * step], buf[i * step + 1], buf[i * step + 2]);
    n++;
    sL += L;
    sL2 += L * L;
    sa += a;
    sb += b;
    sc += Math.hypot(a, b);
  }
  if (!n) return null;
  return { n, L: sL / n, a: sa / n, b: sb / n, sdL: Math.sqrt(Math.max(0, sL2 / n - (sL / n) ** 2)), chroma: sc / n };
}

const round = (v, d = 2) => +v.toFixed(d);

/**
 * The gentle match of a cut-out (RGBA) to a background (RGB pixels, any size). Returns { rgba, applied, ... }:
 * applied false (with a reason) when there is nothing solid to match.
 */
export function matchColours(src, bgRgb, k = GENTLE) {
  const P = labStats(src, 4, (i) => src[i * 4 + 3] > 230);
  const S = labStats(bgRgb, 3, () => true);
  if (!P || P.n < 100 || !S) return { rgba: src, applied: false, reason: "the cut-out has (almost) no solid product pixels" };
  const contrast = P.sdL < 1 ? 1 : Math.min(k.contrastMax, Math.max(k.contrastMin, (S.sdL / P.sdL) ** k.contrast));
  const sat = P.chroma < 1 ? 1 : Math.min(k.satMax, Math.max(k.satMin, (S.chroma / P.chroma) ** k.sat));
  const lightShift = (S.L - P.L) * k.light;
  const ta = S.a * k.tint;
  const tb = S.b * k.tint;
  const out = Buffer.from(src);
  const memo = new Map(); // product photos repeat colours a lot
  for (let i = 0; i < src.length; i += 4) {
    if (src[i + 3] === 0) continue;
    const key = (src[i] << 16) | (src[i + 1] << 8) | src[i + 2];
    let v = memo.get(key);
    if (v === undefined) {
      const [L, a, b] = toLab(src[i], src[i + 1], src[i + 2]);
      const [r, g, bb] = fromLab(P.L + (L - P.L) * contrast + lightShift, a * sat + ta, b * sat + tb);
      v = (r << 16) | (g << 8) | bb;
      memo.set(key, v);
    }
    out[i] = v >> 16;
    out[i + 1] = (v >> 8) & 255;
    out[i + 2] = v & 255;
  }
  return { rgba: out, applied: true, lightness: round(lightShift, 1), contrast: round(contrast), saturation: round(sat), tint: [round(ta, 1), round(tb, 1)] };
}

// ---- files
export async function readRgba(file) {
  const { video } = await probe(file);
  const { stdout } = await ffmpeg(["-i", file, "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgba", "pipe:1"], { binary: true });
  if (stdout.length !== video.width * video.height * 4) throw new Error(`decoded ${stdout.length} bytes of ${file}, expected ${video.width * video.height * 4}`);
  return { data: stdout, width: video.width, height: video.height };
}

/** Write RGBA pixels as a PNG, optionally through an ffmpeg filter graph (e.g. SHARPEN). */
export async function writeRgbaPng(data, w, h, out, { filter, low = true } = {}) {
  const raw = `${out}.rgba-${process.pid}`;
  fs.writeFileSync(raw, data);
  try {
    await ffmpeg(["-f", "rawvideo", "-pix_fmt", "rgba", "-s", `${w}x${h}`, "-i", raw, ...(filter ? ["-filter_complex", filter] : []), "-frames:v", "1", out], { low });
  } finally {
    fs.rmSync(raw, { force: true });
  }
}

/** The cut-out PNG matched to a background photo, written to outPng. Returns matchColours' report (without pixels). */
export async function matchCutoutFile(cutPng, bgPhoto, outPng) {
  const cut = await readRgba(cutPng);
  // the background's statistics only: a point-sampled 512x512 grid of it is plenty
  const bg = (await ffmpeg(["-i", bgPhoto, "-vf", "scale=512:512:flags=neighbor,format=rgb24", "-frames:v", "1", "-f", "rawvideo", "pipe:1"], { binary: true })).stdout;
  const t0 = Date.now();
  const { rgba, ...report } = matchColours(cut.data, bg);
  report.ms = Date.now() - t0;
  if (report.applied) await writeRgbaPng(rgba, cut.width, cut.height, outPng);
  return report;
}
