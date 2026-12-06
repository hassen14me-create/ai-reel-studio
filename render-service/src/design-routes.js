// Design routes (the agent's post / story / square images):
//   POST /cutout             {photoSet, photo: N} -> the photo's cut-out (background removed): {cutout: "cutout-N.png", box, ...}
//   POST /design             {photoSet?, photos?: [N], cutouts?: [N], size: "post"|"story"|"square", html, colorMatch?} -> 201 {designId, imageUrl, ...}
//                            cut-outs on exactly one photo (the background) are gently colour-matched to it unless colorMatch is false
//   GET  /design/:id         what was rendered (size, photos, bytes, blocked requests)
//   GET  /design/:id/image   the PNG
import fs from "node:fs";
import fsp from "node:fs/promises";
import path from "node:path";
import { config } from "./config.js";
import { UserError } from "./template.js";
import { photoOrder, setPhotoFiles } from "./auto/photosets.js";
import { cutout, seeThroughWarning } from "./cutout.js";
import { matchCutoutFile } from "./adjust.js";
import { checkCaption, designShopFiles, noteTemplateUsed, templateDesign, typedSince } from "./profiles.js";
import { DESIGN_LIMITS, describeStages, designDir, designFailureLine, newDesignId, renderDesign, validateDesign } from "./design.js";

/** The set's files for these photo numbers, or a clear 400. */
async function photoFiles(set, numbers) {
  const out = {};
  if (!numbers.length) return out;
  const files = await setPhotoFiles(set);
  for (const n of numbers) {
    if (!files[n - 1]) throw new UserError(`photo ${n} is not in photo set "${set}" (it has ${files.length}${files.length ? "" : "; it expired or no photo was sent"})`);
    out[n] = files[n - 1];
  }
  return out;
}

/**
 * Returns true when the request was handled. Every failed /design call is logged with the status and message the caller
 * got (a rejected request, a render that hit its time limit, an unexpected error), a render's failure with the stage it
 * stopped in; without this a 400 left no trace in the service log.
 */
export async function handleDesign(req, res, parts, helpers) {
  if (parts[0] !== "design") return routeDesign(req, res, parts, helpers);
  const route = `/${parts.join("/")}`;
  const fail = (status, message, e) => console.warn(designFailureLine({ method: req.method, route, status, message, stages: e?.stages, retried: e?.retried }));
  const send = (r, status, body, ...rest) => {
    if (status >= 400) fail(status, body?.error ?? "");
    return helpers.send(r, status, body, ...rest);
  };
  try {
    return await routeDesign(req, res, parts, { ...helpers, send });
  } catch (e) {
    fail(e.userError ? 400 : 500, e.message, e);
    throw e;
  }
}

async function routeDesign(req, res, parts, { send, readJson, sendFile }) {
  if (parts[0] === "cutout" && parts.length === 1 && req.method === "POST") {
    const b = await readJson(req);
    if (!b || typeof b !== "object" || Array.isArray(b)) throw new UserError("body must be a JSON object");
    for (const k of Object.keys(b)) if (!["photoSet", "photo"].includes(k)) throw new UserError(`unknown field "${k}"`);
    if (typeof b.photoSet !== "string" || !/^[\w-]{1,64}$/.test(b.photoSet)) throw new UserError("photoSet: the chat's photo set, e.g. tg-123");
    if (!Number.isInteger(b.photo) || b.photo < 1) throw new UserError("photo: the number of the photo to cut the product out of, e.g. 2");
    const file = (await photoFiles(b.photoSet, [b.photo]))[b.photo];
    const c = await cutout(file);
    console.log(`cutout ${b.photoSet} photo ${b.photo}: ${c.cached ? "cached" : `${c.ms} ms, peak ${c.peakMb} MB`}, coverage ${c.coverage}`);
    const warning = seeThroughWarning(c, b.photo);
    return send(res, 200, { photo: b.photo, cutout: `cutout-${b.photo}.png`, width: c.width, height: c.height, box: c.box, coverage: c.coverage, seeThrough: c.seeThrough, ...(warning ? { warning } : {}), cached: c.cached, ms: c.cached ? 0 : c.ms, note: "the PNG is cropped to the product and its edges are cleaned: place and size it directly" }), true;
  }
  if (parts[0] !== "design") return false;
  const m = req.method;
  if (parts.length === 1 && m === "POST") {
    const v = validateDesign(await readJson(req, DESIGN_LIMITS.htmlBytes * 2 + 4096));
    // what Hassan typed for this product: his messages (this shop's) from the earliest photo the design uses on, and
    // the message being answered; with no photo, only that message
    const used = Object.values(await photoFiles(v.set, [...v.photos, ...v.cutouts])).map(photoOrder).filter(Number.isFinite);
    const typed = v.sourceText === undefined ? undefined : used.length ? await typedSince(v.set, Math.min(...used), v.sourceText) : v.sourceText;
    // a saved template: the page is built from its slots (every number as Hassan typed it); otherwise the agent's page
    // with the active shop's logo (refused when no shop is chosen). The caption is checked against the profile.
    const onTemplate = v.template ? await templateDesign({ shop: v.shop, template: v.template, values: v.slots, sourceText: typed }) : null;
    const shop = onTemplate ? { profile: onTemplate.profile, files: { "template.jpg": onTemplate.file } } : await designShopFiles(v.shop, v.html);
    const caption = v.caption === undefined ? null : checkCaption(v.caption, shop.profile, { sourceText: typed, allowed: onTemplate ? Object.values(onTemplate.values) : [] });
    const size = onTemplate ? onTemplate.size : v.size;
    const photos = await photoFiles(v.set, v.photos);
    const cutouts = {};
    const cutWarnings = [];
    for (const [n, file] of Object.entries(await photoFiles(v.set, v.cutouts))) {
      const c = await cutout(file); // made now if not made before
      cutouts[onTemplate ? 1 : n] = c.file; // on a template the product is always cutout-1.png
      const w = seeThroughWarning(c, n);
      if (w) cutWarnings.push(w);
    }
    const html = onTemplate ? onTemplate.html(Object.keys(cutouts).length > 0) : v.html;
    const id = newDesignId();
    const dir = designDir(id);
    let r;
    const colorMatch = { applied: false };
    try {
      await fsp.mkdir(dir, { recursive: true });
      // the background to match to: the one photo, or the saved template, the design uses
      const backgrounds = onTemplate ? [[`template ${onTemplate.template.n}`, onTemplate.file]] : v.photos.map((n) => [`photo ${n}`, photos[n]]);
      if (!v.cutouts.length) colorMatch.reason = "no cut-outs";
      else if (!v.colorMatch) colorMatch.reason = "switched off (colorMatch: false)";
      else if (backgrounds.length !== 1) colorMatch.reason = backgrounds.length ? "more than one photo: no single background to match to" : "no background photo or template";
      else {
        colorMatch.background = backgrounds[0][0];
        colorMatch.cutouts = {};
        for (const n of Object.keys(cutouts)) {
          const out = path.join(dir, `cutout-${n}.matched.png`);
          try {
            const m = await matchCutoutFile(cutouts[n], backgrounds[0][1], out);
            if (m.applied) cutouts[n] = out;
            colorMatch.cutouts[n] = m;
          } catch (e) {
            colorMatch.cutouts[n] = { applied: false, reason: `failed: ${e.message.slice(0, 200)}` };
            cutWarnings.push(`the colour match of cut-out ${n} failed, so it is shown with its own colours: ${e.message.slice(0, 200)}`);
          }
        }
        colorMatch.applied = Object.values(colorMatch.cutouts).some((m) => m.applied);
      }
      r = await renderDesign({ html, size, photos, cutouts, files: shop.files }, dir);
    } catch (e) {
      await fsp.rm(dir, { recursive: true, force: true });
      throw e;
    }
    const warnings = [...cutWarnings, ...(r.blocked.length ? [`blocked ${r.blocked.length} outside request(s) (only the bundled fonts, photo-N.jpg, cutout-N.png and logo.png can load): ${r.blocked.slice(0, 5).join(", ")}`] : [])];
    const shopInfo = shop.profile ? { id: shop.profile.id, name: shop.profile.name } : v.shop === "none" ? { id: "none", name: null } : null;
    const tplInfo = onTemplate ? { n: onTemplate.template.n, slots: onTemplate.values, empty: (onTemplate.template.slots ?? []).map((s) => s.name).filter((nm) => !onTemplate.values[nm]?.trim()) } : null;
    const meta = { designId: id, size, width: r.width, height: r.height, bytes: r.bytes, shop: shopInfo, template: tplInfo, photoSet: v.set, photos: v.photos, cutouts: v.cutouts, shopFiles: Object.keys(shop.files), colorMatch, caption, renderMs: r.ms, blocked: r.blocked, warnings, createdAt: new Date().toISOString() };
    await fsp.writeFile(path.join(dir, "meta.json"), JSON.stringify(meta, null, 2));
    if (onTemplate) await noteTemplateUsed(v.shop, onTemplate.template.n, v.set);
    console.log(`design ${id}: ${size} ${r.width}x${r.height}, ${r.bytes} bytes, ${r.ms} ms${onTemplate ? `, template ${onTemplate.template.n}` : ""}${colorMatch.applied ? ", colour-matched" : ""}${r.blocked.length ? `, ${r.blocked.length} request(s) blocked` : ""} (${describeStages(r.stages)})`);
    const matchNote = colorMatch.applied
      ? `cut-out(s) ${Object.keys(colorMatch.cutouts).filter((n) => colorMatch.cutouts[n].applied).join(", ")} gently colour-matched to ${colorMatch.background} (send colorMatch: false for their exact colours)`
      : `no colour match: ${colorMatch.reason ?? Object.values(colorMatch.cutouts ?? {}).map((m) => m.reason).join("; ")}`;
    return send(res, 201, { designId: id, imageUrl: `${config.auto.baseUrl}/design/${id}/image`, size, width: r.width, height: r.height, bytes: r.bytes, renderMs: r.ms, shop: shopInfo, ...(tplInfo ? { template: tplInfo } : {}), colorMatch: matchNote, caption, warnings }), true;
  }
  const id = parts[1] && /^[\w-]+$/.test(parts[1]) ? parts[1] : null;
  const metaFile = id && path.join(designDir(id), "meta.json");
  if (!metaFile || !fs.existsSync(metaFile)) return send(res, 404, { error: "design not found (or already cleaned up)" }), true;
  if (m !== "GET") return send(res, 405, { error: "method not allowed" }), true;
  if (parts.length === 2) return send(res, 200, JSON.parse(await fsp.readFile(metaFile, "utf8"))), true;
  if (parts.length === 3 && parts[2] === "image") {
    await sendFile(res, path.join(designDir(id), "design.png"), "image/png", `design-${id}.png`);
    return true;
  }
  return send(res, 404, { error: "not found" }), true;
}
