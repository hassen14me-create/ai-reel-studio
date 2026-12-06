// Cut-outs: a set photo with its background removed (a transparent PNG), for designs that put the product on another
// background. Made by src/cutout-worker.mjs (ISNet on the CPU) in a child process, one at a time, at low priority,
// and cached next to the photo (<photo>.cutout.png + .cutout.json), so a photo is cut out once. The edges are cleaned
// and lightly sharpened when it is made (src/adjust.js).
import fs from "node:fs";
import fsp from "node:fs/promises";
import path from "node:path";
import { config, ROOT } from "./config.js";
import { run, tail } from "./media.js";

let chain = Promise.resolve();
const serialized = (fn) => {
  const r = chain.then(fn, fn);
  chain = r.catch(() => {});
  return r;
};

export const cutoutFile = (photo) => `${photo}.cutout.png`;
// 2: clean edges + sharpen. A cached cut-out of an older version is made again.
export const CUTOUT_VERSION = 2;

// above this share of partly-opaque product pixels a cut-out is see-through (measured: a jacket on white 0.04, dark shoes
// on dark backgrounds 0.67-0.73); the agent must tell Hassan
export const SEE_THROUGH_WARN = 0.2;
export const seeThroughWarning = (c, n) =>
  c.seeThrough > SEE_THROUGH_WARN
    ? `the cut-out of photo ${n} is partly see-through (${Math.round(c.seeThrough * 100)}% of the product is only partly opaque): the product is probably close in colour to its background (e.g. dark on dark). Tell Hassan; a photo on a light, plain background cuts out cleanly.`
    : null;
export const modelReady = () => fs.existsSync(config.cutoutModel);

/** The cut-out of one photo file: { file, width, height, box, coverage, seeThrough, edges, cached, ms }. */
export function cutout(photo) {
  const png = cutoutFile(photo);
  const meta = `${photo}.cutout.json`;
  const read = async (cached) => ({ file: png, ...JSON.parse(await fsp.readFile(meta, "utf8")), cached });
  const current = () => {
    try {
      return fs.existsSync(png) && JSON.parse(fs.readFileSync(meta, "utf8")).version >= CUTOUT_VERSION;
    } catch {
      return false;
    }
  };
  if (current()) return read(true);
  return serialized(async () => {
    if (current()) return read(true);
    if (!modelReady()) throw new Error(`background-removal model not found at ${config.cutoutModel}`);
    const tmpPng = `${png}.tmp-${process.pid}.png`;
    const tmpMeta = `${meta}.tmp-${process.pid}`;
    try {
      await run(process.execPath, [path.join(ROOT, "src", "cutout-worker.mjs"), photo, tmpPng, tmpMeta], { timeoutMs: config.cutoutTimeoutMs });
    } catch (e) {
      await Promise.all([tmpPng, tmpMeta].map((f) => fsp.rm(f, { force: true })));
      throw new Error(`background removal failed: ${tail(e.message, 300)}`);
    }
    await fsp.rename(tmpPng, png);
    await fsp.rename(tmpMeta, meta);
    return read(false);
  });
}
