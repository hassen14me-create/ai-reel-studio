// Fonts for post pieces. Readex Pro and Amiri come with the service (templates/blocks-v1); Tajawal and Cinzel are
// bundled in templates/pieces-v1/assets/fonts (OFL, licences next to them). PIECE_FONT_DIRS (a ;-separated list) adds
// folders to look in on a dev machine. A family that isn't known or found falls back to Readex Pro.
import fs from "node:fs";
import path from "node:path";
import { ROOT } from "../config.js";

const BLOCKS = path.join(ROOT, "templates", "blocks-v1", "assets", "fonts");
const PIECES = path.join(ROOT, "templates", "pieces-v1", "assets", "fonts");

// family -> files: one variable file ({file, weights: [lo, hi]}) or static files per weight
export const FAMILIES = {
  "Readex Pro": { file: "ReadexPro-VF.ttf", weights: [200, 700] },
  Amiri: { byWeight: { 400: "Amiri-Regular.ttf", 700: "Amiri-Bold.ttf" } },
  Tajawal: { byWeight: { 700: "Tajawal-Bold.ttf", 800: "Tajawal-ExtraBold.ttf" } },
  Cinzel: { file: "Cinzel-VF.ttf", weights: [400, 900] },
};

const dirs = () => [BLOCKS, PIECES, ...String(process.env.PIECE_FONT_DIRS ?? "").split(";").filter(Boolean)];
const find = (file) => dirs().map((d) => path.join(d, file)).find((p) => fs.existsSync(p)) ?? null;

/** The file of a family at a weight (the nearest static weight), or null when the family isn't installed. */
export function fontFile(family, weight = 700) {
  const f = FAMILIES[family];
  if (!f) return null;
  if (f.file) return find(f.file);
  const ws = Object.keys(f.byWeight).map(Number);
  const w = ws.reduce((a, b) => (Math.abs(b - weight) < Math.abs(a - weight) ? b : a));
  return find(f.byWeight[w]);
}
export const hasFamily = (family) => Boolean(fontFile(family));
/** family, or Readex Pro when it isn't installed */
export const usable = (family) => (hasFamily(family) ? family : "Readex Pro");

/** The faces a page needs for these families (not the service's own two): [{family, path, file, weight}]. */
export function fontFaces(families) {
  const out = [];
  for (const family of new Set(families)) {
    if (family === "Readex Pro" || family === "Amiri" || !hasFamily(family)) continue;
    const f = FAMILIES[family];
    const safe = family.replace(/\W+/g, "");
    if (f.file) out.push({ family, path: find(f.file), file: `${safe}-VF.ttf`, weight: `${f.weights[0]} ${f.weights[1]}` });
    else for (const [w, file] of Object.entries(f.byWeight)) if (find(file)) out.push({ family, path: find(file), file: `${safe}-${w}.ttf`, weight: w });
  }
  return out;
}
