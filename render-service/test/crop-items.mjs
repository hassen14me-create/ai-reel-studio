// Is a real product ever cropped, or too small? Builds posts of real product photos in all three sizes (bare, and with
// a logo, badge, price and size box around it) on the real service and cut-out model, and checks from the cut-out's own
// shape that every opaque pixel lands inside the canvas, away from its edges. Reports how much of the room the product uses.
//   node test/crop-items.mjs [name=<photo> ...]       default: the wide and the long item below
// scale = the product's size against the biggest it could be in the content box (1 = as big as the box allows).
import { spawn } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { ffmpeg } from "../src/media.js";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "..");
const REPO = path.resolve(ROOT, "..");
const OUT = path.join(HERE, "out", "crop");
const DATA = path.join(OUT, "data");
const SVC = "http://127.0.0.1:8098";
const TOKEN = crypto.randomBytes(20).toString("hex");
const H = { authorization: `Bearer ${TOKEN}`, "content-type": "application/json" };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const items = Object.fromEntries(
  (process.argv.slice(2).length ? process.argv.slice(2) : [`wide=${path.join(REPO, "test-inputs/hilali/products/0000000000000333-476da6.png")}`, `long=${path.join(REPO, "test-inputs/photo_2026-10-14_15-08-41.jpg")}`]).map((a) => a.split(/=(.*)/s).slice(0, 2)),
);
const LOGO = path.join(REPO, "test-inputs/hilali/logo-source.png");
for (const f of [...Object.values(items), LOGO]) {
  if (!fs.existsSync(f)) {
    console.log(`missing ${f}`);
    process.exit(2);
  }
}
fs.rmSync(OUT, { recursive: true, force: true });
fs.mkdirSync(DATA, { recursive: true });

const svc = spawn(process.execPath, ["src/server.js"], { cwd: ROOT, env: { ...process.env, PORT: "8098", HOST: "127.0.0.1", DATA_DIR: DATA, RENDER_TOKEN: TOKEN, INTERNAL_BASE_URL: SVC }, stdio: "ignore" });
const call = async (method, p, body) => {
  const r = await fetch(SVC + p, { method, headers: H, body: body === undefined ? undefined : JSON.stringify(body) });
  const type = r.headers.get("content-type") ?? "";
  return { status: r.status, body: type.includes("json") ? await r.json() : Buffer.from(await r.arrayBuffer()) };
};
const SIZES = { post: [1080, 1350], square: [1080, 1080], story: [1080, 1920] };
const CHAT = `tg-${Date.now() % 1e9}`;
const rows = [];
const fails = [];
const sheet = [];
try {
  for (let i = 0; i < 80; i++) {
    try {
      if ((await fetch(`${SVC}/health`)).ok) break;
    } catch {}
    await sleep(250);
  }
  const brandFile = path.join(REPO, "test-inputs/hilali/brand.json");
  const brand = fs.existsSync(brandFile) ? JSON.parse(fs.readFileSync(brandFile, "utf8")) : { currency: "د.ع", thousands: true, digits: "western" };
  await call("POST", "/profiles/save", { shop: "new", fields: { name: "محل التجربة", type: "ملابس رجالية" }, sourceText: "محل التجربة" });
  await call("PUT", "/profiles/s1/brand", { brand: { ...brand, sizeLabel: "المقاس", sizes: ["S", "M", "L", "XL"] } });
  await call("PUT", "/profiles/s1/post-builder", { on: true });
  await call("PUT", `/sessions/${CHAT}`, { shop: "s1" });
  const set = `${CHAT}-s1`;
  const add = async (file, order) => (await call("POST", "/auto-reel/photos", { set, order, base64: fs.readFileSync(file).toString("base64"), name: path.basename(file), caption: "" })).body;
  await add(LOGO, 1);
  await call("POST", "/profiles/s1/logo", { photoSet: set, photo: 1 });
  let order = 10;
  for (const [name, file] of Object.entries(items)) {
    const photo = await add(file, order);
    await call("POST", `/sessions/${CHAT}/messages`, { id: order + 1, text: "السعر 7500" });
    order += 10;
    for (const typical of [false, true]) {
      for (const [size, [W, Hh]] of Object.entries(SIZES)) {
        const pieces = typical
          ? [{ piece: "logo", spot: "top-right", size: "m" }, { piece: "badge.new", spot: "top-left" }, { piece: "price.tag", spot: "bottom-right", size: "m", value: "7500" }, { piece: "size.box", spot: "bottom-left" }]
          : [];
        const r = await call("POST", "/posts", { chat: CHAT, photoSet: set, shop: "s1", photo: photo.number, size, background: "bg.navy", pieces, sourceText: "سوي بوست" });
        const v = r.body;
        const tag = `${name} ${size}${typical ? " + pieces" : ""}`;
        if (r.status !== 201) {
          rows.push(`FAIL  ${tag}: HTTP ${r.status} ${v.error ?? ""} ${v.ar ?? ""}`);
          fails.push(tag);
          continue;
        }
        // the cut-out's real shape: the opaque pixels' box inside its own image, mapped through the product box
        const dir = path.join(DATA, "posts", v.postId);
        const cutFile = fs.readdirSync(dir).find((f) => /\.cutout\.png$/.test(f));
        const raw = path.join(OUT, "cut.rgba");
        const png = fs.readFileSync(path.join(dir, cutFile));
        const [cw, ch] = [png.readUInt32BE(16), png.readUInt32BE(20)];
        await ffmpeg(["-y", "-i", path.join(dir, cutFile), "-f", "rawvideo", "-pix_fmt", "rgba", raw], { low: false });
        const px = fs.readFileSync(raw);
        let [x0, y0, x1, y1] = [cw, ch, -1, -1];
        for (let y = 0; y < ch; y++) for (let x = 0; x < cw; x++) if (px[(y * cw + x) * 4 + 3] > 60) [x0, y0, x1, y1] = [Math.min(x0, x), Math.min(y0, y), Math.max(x1, x), Math.max(y1, y)];
        const b = v.product.box;
        const k = b.w / cw;
        const opaque = { x: b.x + x0 * k, y: b.y + y0 * (b.h / ch), r: b.x + (x1 + 1) * k, b: b.y + (y1 + 1) * (b.h / ch) };
        const margin = Math.min(opaque.x, opaque.y, W - opaque.r, Hh - opaque.b);
        const C = { w: W - 96, h: Hh - 96 };
        const limit = Math.max(b.w / C.w, b.h / C.h);
        const share = (b.w * b.h) / (W * Hh);
        const whole = margin >= 40 && Math.abs(b.w / b.h - cw / ch) < 0.02;
        const small = v.product.scale < 0.75;
        rows.push(`${whole ? "PASS" : "FAIL"}  ${tag.padEnd(22)} whole inside, ${Math.round(margin)} px to the nearest edge; product ${b.w}x${b.h} (cut-out ${cw}x${ch}, aspect ${(cw / ch).toFixed(2)}); scale ${v.product.scale}; uses ${Math.round(limit * 100)}% of the room on its limiting side, ${Math.round(share * 100)}% of the canvas area${small ? "  <-- SMALL" : ""}`);
        if (!whole) fails.push(tag);
        if (typical) {
          const img = path.join(OUT, `${name}-${size}.png`);
          fs.writeFileSync(img, (await call("GET", `/posts/${v.postId}/image`)).body);
          sheet.push(img);
        }
      }
    }
  }
  if (sheet.length) {
    const inputs = sheet.flatMap((f) => ["-i", f]);
    const scaled = sheet.map((_, i) => `[${i}]scale=-2:640[s${i}]`).join(";");
    await ffmpeg(["-y", ...inputs, "-filter_complex", `${scaled};${sheet.map((_, i) => `[s${i}]`).join("")}hstack=${sheet.length}`, "-frames:v", "1", path.join(OUT, "sheet.jpg")], { low: false });
  }
} catch (e) {
  rows.push(`FAIL  crashed  ${e.stack}`);
  fails.push("crashed");
} finally {
  svc.kill();
}
console.log(rows.join("\n"));
console.log(fails.length ? `\n${fails.length} FAILED: ${fails.join(", ")}` : `\nall ${rows.length} whole inside the canvas`);
if (sheet.length) console.log(`sheet: ${path.join(OUT, "sheet.jpg")}`);
