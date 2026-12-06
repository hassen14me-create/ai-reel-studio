// Layered posts end to end (post builder, checkpoint 2) on the real service: real Chrome, ffmpeg and the real cut-out
// model, offline, no provider, no paid call.
//   node test/posts-mock.mjs
// Needs test/fixtures/mock/jacket.jpg (a wide jacket with sleeves) and background.jpg (git-ignored fixtures).
import { spawn } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { ffmpeg } from "../src/media.js";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "..");
const OUT = path.join(HERE, "out", "posts");
const DATA = path.join(OUT, "data");
const SVC = "http://127.0.0.1:8096";
const TOKEN = crypto.randomBytes(20).toString("hex");
const H = { authorization: `Bearer ${TOKEN}`, "content-type": "application/json" };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const j = (v) => JSON.stringify(v);
const JACKET = path.join(HERE, "fixtures", "mock", "jacket.jpg");
const BACKGROUND = path.join(HERE, "fixtures", "mock", "background.jpg");
for (const f of [JACKET, BACKGROUND]) {
  if (!fs.existsSync(f)) {
    console.log(`missing fixture ${f}`);
    process.exit(2);
  }
}
fs.rmSync(OUT, { recursive: true, force: true });
fs.mkdirSync(DATA, { recursive: true });

const svc = spawn(process.execPath, ["src/server.js"], { cwd: ROOT, env: { ...process.env, PORT: "8096", HOST: "127.0.0.1", DATA_DIR: DATA, RENDER_TOKEN: TOKEN, INTERNAL_BASE_URL: SVC }, stdio: ["ignore", "pipe", "pipe"] });
const log = fs.createWriteStream(path.join(OUT, "service.log"));
svc.stdout.pipe(log);
svc.stderr.pipe(log);
const call = async (method, p, body) => {
  const r = await fetch(SVC + p, { method, headers: H, body: body === undefined ? undefined : JSON.stringify(body) });
  const type = r.headers.get("content-type") ?? "";
  return { status: r.status, type, body: type.includes("json") ? await r.json() : Buffer.from(await r.arrayBuffer()) };
};
const rows = [];
const fails = [];
const check = (id, cond, what) => {
  rows.push(`${cond ? "PASS" : "FAIL"}  ${id}  ${what}`);
  if (!cond) fails.push(id);
};
const sha = (b) => crypto.createHash("sha256").update(b).digest("hex").slice(0, 12);
/** RGBA pixels of a PNG */
async function rgba(png, name) {
  const f = path.join(OUT, `${name}.png`);
  fs.writeFileSync(f, png);
  const raw = path.join(OUT, `${name}.rgba`);
  await ffmpeg(["-i", f, "-f", "rawvideo", "-pix_fmt", "rgba", raw], { low: false });
  const px = fs.readFileSync(raw);
  fs.rmSync(raw);
  return { w: png.readUInt32BE(16), h: png.readUInt32BE(20), px };
}
/** The box of the jacket's red-orange pixels in a rendered post (gold, navy and silver are not orange); skip: rectangles to leave out (the red logo). */
function orangeBox(img, skip = []) {
  let x0 = img.w, y0 = img.h, x1 = -1, y1 = -1;
  for (let y = 0; y < img.h; y++) {
    for (let x = 0; x < img.w; x++) {
      const i = (y * img.w + x) * 4;
      const [r, g, b] = [img.px[i], img.px[i + 1], img.px[i + 2]];
      if (r > 190 && g < 110 && b < 80 && r - g > 110 && !skip.some((k) => x >= k.x - 2 && x <= k.x + k.w + 2 && y >= k.y - 2 && y <= k.y + k.h + 2)) {
        if (x < x0) x0 = x;
        if (x > x1) x1 = x;
        if (y < y0) y0 = y;
        if (y > y1) y1 = y;
      }
    }
  }
  return x1 < 0 ? null : { x: x0, y: y0, w: x1 - x0 + 1, h: y1 - y0 + 1 };
}
const same = (a, b) => j(a) === j(b);
/** The parts of a layer an edit may not change unless it is that layer */
const core = (l) => ({ id: l.id, piece: l.piece, spot: l.spot, size: l.size, style: l.style, value: l.value, label: l.label, text: l.text, rect: l.rect });
const others = (v, L) => v.layers.filter((l) => l.id !== L).map(core);
const CONTENT = (w, h, frame) => {
  const m = frame ? { "frame.thin": 64, "frame.double": 58, "frame.corners": 64 }[frame] : 48;
  return { x: m, y: m, w: w - 2 * m, h: h - 2 * m };
};
const CANVAS = { post: [1080, 1350], square: [1080, 1080], story: [1080, 1920] };
const inside = (b, C) => b.x >= C.x && b.y >= C.y && b.x + b.w <= C.x + C.w && b.y + b.h <= C.y + C.h;

try {
  for (let i = 0; i < 80; i++) {
    try {
      if ((await fetch(`${SVC}/health`)).ok) break;
    } catch {}
    await sleep(250);
  }
  const CHAT = `tg-${Date.now() % 1e9}`;
  const add = async (set, file, order, caption) => (await call("POST", "/auto-reel/photos", { set, order, base64: fs.readFileSync(file).toString("base64"), name: path.basename(file), caption })).body;
  const note = (id, text) => call("POST", `/sessions/${CHAT}/messages`, { id, text });

  // setup: a clothes shop with a brand (western digits, د.ع, default size label and sizes), a logo, the jacket photo
  const msg = "سوي ملف لمحل أزياء التجربة";
  const made = await call("POST", "/profiles/save", { shop: "new", fields: { name: "أزياء التجربة", type: "ملابس رجالية" }, sourceText: msg, chat: CHAT });
  const brand = await call("PUT", "/profiles/s1/brand", { brand: { currency: "د.ع", thousands: true, digits: "western", sizeLabel: "المقاس", sizes: ["S", "M", "L", "XL"] } });
  const badBrand = await call("PUT", "/profiles/s1/brand", { brand: { sizeLabel: "الحجم" } });
  check("S0-brand", made.status === 201 && made.body.profile.type === "ملابس رجالية" && brand.status === 200 && brand.body.brand.sizeLabel === "المقاس" && j(brand.body.brand.sizes) === j(["S", "M", "L", "XL"]) && badBrand.status === 400, `shop type «${made.body.profile?.type}», brand size label «${brand.body.brand?.sizeLabel}» sizes ${j(brand.body.brand?.sizes)}; an unknown label -> ${badBrand.status}`);
  // the shop's own switch is off until set: posts are refused before it (S7), then on for everything below
  const refusedOff = await call("POST", "/posts", { chat: CHAT, photoSet: `${CHAT}-s1`, shop: "s1", photo: 1, size: "square", sourceText: "x", pieces: [] });
  const switched = await call("PUT", "/profiles/s1/post-builder", { on: true });
  check("S0-switch-default", refusedOff.status === 400 && /مطفية لهذا المحل/.test(refusedOff.body.ar ?? "") && switched.status === 200 && switched.body.postBuilder === true, `a shop never switched on -> ${refusedOff.status} «${refusedOff.body.ar}»; switched on -> ${switched.body.postBuilder}`);
  await call("PUT", `/sessions/${CHAT}`, { shop: "s1" });
  const set = `${CHAT}-s1`;
  const draw = async (html) => {
    const r = await call("POST", "/design", { size: "square", html });
    return (await call("GET", `/design/${r.body.designId}/image`)).body;
  };
  const logoFile = path.join(OUT, "logo.png");
  fs.writeFileSync(logoFile, await draw(`<html><body style="margin:0;width:1080px;height:1080px;background:#fff;display:flex;align-items:center;justify-content:center"><div style="width:520px;height:520px;border-radius:50%;background:#c0392b;color:#fff;font:700 120px 'Readex Pro';display:flex;align-items:center;justify-content:center">لوكو</div></body></html>`));
  await add(set, logoFile, 1, "الشعار");
  const jacket = await add(set, JACKET, 3, "");
  const bg = await add(set, BACKGROUND, 6, "");
  await call("POST", "/profiles/s1/logo", { photoSet: set, photo: 1 });
  await note(4, "السعر ٧٥٠٠ د.ع وخصم 20 بالمية");
  const base = { chat: CHAT, photoSet: set, shop: "s1" };
  const ask = (o) => ({ ...base, sourceText: "سوي البوست", ...o });
  const create = (o) => call("POST", "/posts", { ...base, photo: jacket.number, sourceText: "سوي بوست للجاكيت", ...o });
  const edit = (id, o) => call("POST", `/posts/${id}/edits`, ask(o));
  const img = async (id, v) => (await call("GET", `/posts/${id}/image?v=${v}`)).body;

  // S1 never crop: the whole jacket, sleeves included, inside every canvas, as big as that allows
  const pieces = [
    { piece: "logo", spot: "top-right", size: "m" },
    { piece: "badge.new", spot: "top-left" },
    { piece: "price.tag", spot: "bottom-right", size: "m", value: "7500" },
    { piece: "size.box", spot: "bottom-left" },
  ];
  let story;
  for (const [size, frame] of [["story", null], ["story", "frame.double"], ["square", "frame.thin"], ["post", null]]) {
    const r = await create({ size, frame, pieces, background: "bg.navy", caption: "جاكيت رجالي ٧٥٠٠ د.ع #البصرة" });
    const v = r.body;
    const [W, Hh] = CANVAS[size];
    const C = CONTENT(W, Hh, frame);
    const b = v.product?.box;
    const cut = fs.readFileSync(path.join(DATA, "posts", v.postId ?? "x", "photo.jpg.cutout.png"));
    const aspect = cut.readUInt32BE(16) / cut.readUInt32BE(20);
    const im = r.status === 201 ? await rgba(await img(v.postId, 1), `s1-${size}-${frame ?? "none"}`) : null;
    const o = im && orangeBox(im, v.layers.filter((l) => l.id === "logo").map((l) => l.rect));
    // the orange pixels are the jacket's body and sleeves: all inside the canvas with room, and about as wide as the box
    const ok = r.status === 201 && b && inside(b, C) && Math.abs(b.w / b.h - aspect) < 0.02 && o && o.x >= 24 && o.y >= 24 && o.x + o.w <= W - 24 && o.y + o.h <= Hh - 24 && o.w >= b.w * 0.85 && o.w <= b.w * 1.02 && o.x >= b.x - 2 && o.x + o.w <= b.x + b.w + 2 && o.y >= b.y - 2 && o.y + o.h <= b.y + b.h + 2 && (b.w >= C.w - 2 || b.h >= C.h - 2 || v.product.scale < 1);
    check(`S1-whole-${size}${frame ? "-" + frame : ""}`, ok, `${size}${frame ? " + " + frame : ""}: product box ${j(b)} in content box ${j(C)}, cut-out aspect ${aspect.toFixed(3)} vs box ${(b?.w / b?.h).toFixed(3)}, scale ${v.product?.scale}; rendered jacket (orange) pixels ${j(o)} of ${W}x${Hh}`);
    if (size === "story" && !frame) story = v;
  }
  const sz = story.layers.find((l) => l.id === "size");
  check("S1-size-defaults", sz?.label === "المقاس" && sz?.value === "S/M/L/XL", `a size box with no label or sizes got the shop's: «${sz?.label}» ${sz?.value} (no number typed for it, none needed)`);

  // S2 one layer per edit: «كبر السعر», «حرك البادج» change that layer only; the product and the rest stay put
  const id = story.postId;
  const views = { 1: story };
  let cur = story;
  const step = async (label, o, L) => {
    const r = await edit(id, o);
    const v = r.body;
    if (v.changed) {
      views[v.version] = v;
      check(label, r.status === 200 && v.version === cur.version + 1 && same(others(v, L), others(cur, L)) && same(v.product.box, cur.product.box) && v.background === cur.background && v.frame === cur.frame, `${v.change}: only the ${L} changed (version ${cur.version} -> ${v.version}); others, product box and background identical`);
      cur = v;
    } else {
      check(label, r.status === 200 && v.version === cur.version && /^⚠️/.test(v.ar) && !/[A-Za-z]/.test(v.ar), `refused, the post stays at version ${v.version}: «${v.ar}»`);
    }
    return v;
  };
  await step("S2-bigger-price", { layer: "price", action: "bigger" }, "price");
  await step("S2-move-badge-refused", { layer: "badge", action: "move", direction: "down" }, "badge");
  await step("S2-move-badge", { layer: "badge", action: "move", direction: "right" }, "badge");
  const sizeBefore = cur.layers.find((l) => l.id === "size");
  await step("S2-value-size", { layer: "size", action: "value", value: "S/M/L" }, "size");
  check("S2-value-applied", cur.layers.find((l) => l.id === "size").value === "S/M/L" && sizeBefore.value === "S/M/L/XL", `the size box now shows ${cur.layers.find((l) => l.id === "size").value}`);
  // push the price up until it can't grow without touching the product or another piece: each step is one layer or a refusal
  let refused = false;
  for (let k = 0; k < 3 && !refused; k++) refused = !(await step(`S2-grow-${k}`, { layer: "price", action: "bigger" }, "price")).changed;
  const first = (await call("GET", `/posts/${id}`)).body;
  check("S2-versions", first.version === cur.version && first.history.length === cur.version && first.history[0].change === "new post", `GET /posts/${id}: version ${first.version}, history ${first.history.map((h) => h.change).join(" | ")}`);
  const unknownLayer = await edit(id, { layer: "sleeves", action: "bigger" });
  const wrongChat = await call("POST", `/posts/${id}/edits`, { ...ask({ layer: "price", action: "bigger" }), shop: "s2" });
  check("S2-bad-input", unknownLayer.status === 400 && wrongChat.status === 400, `an unknown layer -> ${unknownLayer.status}; another shop's chat -> ${wrongChat.status}`);

  // S3 undo walks back along the edits, with the same picture each time, and stops at the first version
  const trail = Object.keys(views).map(Number).sort((a, b) => a - b);
  const hashes = {};
  for (const v of trail) hashes[v] = sha(await img(id, v));
  const want = trail.slice(0, -1).reverse(); // versions to come back to: the one before the last, then earlier ones
  let undone = 0;
  let okUndo = true;
  const log3 = [];
  for (const t of want) {
    const r = await edit(id, { action: "undo" });
    const v = r.body;
    const layersBack = same(v.layers.map(core), views[t].layers.map(core)) && same(v.product.box, views[t].product.box) && v.background === views[t].background;
    const picBack = sha(await img(id, v.version)) === hashes[t];
    log3.push(`-> v${v.version} = v${t} ${layersBack && picBack ? "ok" : "DIFFERENT"}`);
    if (!(r.status === 200 && v.changed && layersBack && picBack)) okUndo = false;
    undone++;
  }
  const nothing = await edit(id, { action: "undo" });
  check("S3-undo", okUndo && undone >= 3 && nothing.body.changed === false && /ماكو قبله/.test(nothing.body.ar), `${undone} undos ${log3.join(" ")}; at the first version: «${nothing.body.ar}»`);
  cur = (await call("GET", `/posts/${id}`)).body;

  // S4 the product's own edit and a frame: the product changes, the pieces don't; a frame keeps the whole product inside
  const prodBefore = cur.product.box;
  const tooBig = await edit(id, { layer: "product", action: "bigger" });
  const smallP = await edit(id, { layer: "product", action: "smaller" });
  const sb = smallP.body.product?.box;
  check("S4-product", tooBig.body.changed === false && /^⚠️/.test(tooBig.body.ar) && smallP.body.changed && sb.w < prodBefore.w && Math.abs(sb.w / prodBefore.w - 0.9) < 0.01 && same(others(smallP.body, "product"), others(cur, "product")), `«كبر المنتج» at the full width -> refused («${tooBig.body.ar}»); «صغر المنتج»: ${prodBefore.w}x${prodBefore.h} -> ${sb?.w}x${sb?.h}, pieces untouched`);
  if (smallP.body.changed) cur = smallP.body;
  const backUp = await edit(id, { layer: "product", action: "bigger" });
  check("S4-product-back", backUp.body.changed && backUp.body.product.box.w >= sb.w && inside(backUp.body.product.box, CONTENT(1080, 1920, null)), `«كبر المنتج» again: ${sb?.w} -> ${backUp.body.product?.box?.w}, still whole inside the canvas`);
  if (backUp.body.changed) cur = backUp.body;
  const withFrame = await edit(id, { layer: "frame", action: "add", piece: "frame.double" });
  const Cf = CONTENT(1080, 1920, "frame.double");
  check("S4-frame", withFrame.status === 200 && (withFrame.body.changed ? withFrame.body.frame === "frame.double" && inside(withFrame.body.product.box, Cf) : /^⚠️/.test(withFrame.body.ar)), withFrame.body.changed ? `frame added; the whole product still inside the frame's box ${j(withFrame.body.product.box)}` : `refused: «${withFrame.body.ar}»`);
  if (withFrame.body.changed) cur = withFrame.body;

  // S5 saved backgrounds: a set photo saved by Hassan's name; used, replaced into a post, removed
  const name = "خلفية الشتاء";
  const badName = await call("POST", "/profiles/s1/backgrounds", { photoSet: set, photo: bg.number, name, sourceText: "احفظها خلفية", chat: CHAT });
  const saved = await call("POST", "/profiles/s1/backgrounds", { photoSet: set, photo: bg.number, name, sourceText: `احفظها خلفية باسم ${name}`, chat: CHAT });
  const jpg = await call("GET", `/profiles/s1/backgrounds/${encodeURIComponent(name)}`);
  check("S5-save", badName.status === 400 && saved.status === 201 && saved.body.background.name === name && jpg.status === 200 && jpg.type === "image/jpeg", `a name Hassan didn't write -> ${badName.status}; saved «${saved.body.background?.name}» ${saved.body.background?.width}x${saved.body.background?.height}, ${saved.body.background?.elements?.length} drawn element(s), served as ${jpg.type}`);
  const unknownBg = await edit(id, { layer: "background", action: "replace", background: "saved:ما موجودة" });
  check("S5-unknown", unknownBg.status === 400 && /ماكو خلفية محفوظة/.test(unknownBg.body.ar ?? ""), `an unknown saved background -> ${unknownBg.status} «${unknownBg.body.ar}»`);
  // a background with a small logo printed in its corner (drawn by the service): a post of its own with one piece clear of
  // the print; replacing the background changes only it
  const printFile = path.join(OUT, "print.png");
  fs.writeFileSync(printFile, await draw(`<html><body style="margin:0;width:1080px;height:1080px;background:radial-gradient(circle at 60% 40%,#3a4150,#1b1f27);position:relative"><div style="position:absolute;left:50px;top:40px;width:150px;height:150px;border-radius:50%;border:8px solid #c9a35b"></div></body></html>`));
  const printPhoto = await add(set, printFile, 7, "");
  const name2 = "خلفية المحل";
  const saved2 = await call("POST", "/profiles/s1/backgrounds", { photoSet: set, photo: printPhoto.number, name: name2, sourceText: `احفظها خلفية باسم ${name2}`, chat: CHAT });
  const small = await create({ size: "square", background: "bg.navy", pieces: [{ piece: "price.plaque", spot: "bottom-right", value: "7500" }] });
  const beforeBg = small.body;
  const toBg = await edit(small.body.postId, { layer: "background", action: "replace", background: `saved:${name2}` });
  check("S5-use", saved2.status === 201 && saved2.body.background.elements.length >= 1 && toBg.status === 200 && toBg.body.changed === true && toBg.body.background === `saved:${name2}` && same(others(toBg.body, "background"), others(beforeBg, "background")) && same(toBg.body.product.box, beforeBg.product.box) && sha(await img(small.body.postId, 2)) !== sha(await img(small.body.postId, 1)), `printed logo found (${saved2.body.background?.elements?.length} element); background navy -> saved:${name2}: the price and the product unchanged, a new picture (version ${toBg.body.version})`);
  // a post on a saved background keeps the pieces off the print: the price asked for the print's corner is moved by refusal or shrunk, never over it
  const onPrint = await create({ size: "square", background: `saved:${name2}`, pieces: [{ piece: "price.plaque", spot: "top-left", value: "7500" }] });
  const el = saved2.body.background.elements[0].box;
  const pr = onPrint.body.layers?.[0]?.rect;
  check("S5-new-on-saved", (onPrint.status === 201 && pr && !(pr.x < el.x + el.w && el.x < pr.x + pr.w && pr.y < el.y + el.h && el.y < pr.y + pr.h)) || (onPrint.status === 400 && /^⚠️/.test(onPrint.body.ar ?? "")), onPrint.status === 201 ? `a price asked for the print's corner: placed at ${j(pr)}, off the printed logo ${j(el)}` : `a price asked for the print's corner -> refused «${onPrint.body.ar}»`);
  const bgJacket = await create({ size: "square", background: `saved:${name}`, pieces: [{ piece: "price.plaque", spot: "bottom-right", value: "7500" }] });
  check("S5-real-photo", bgJacket.status === 201 || (bgJacket.status === 400 && /^⚠️/.test(bgJacket.body.ar ?? "")), `a post on the saved photo background -> HTTP ${bgJacket.status}${bgJacket.status === 400 ? ` «${bgJacket.body.ar}»` : ""}`);
  const gone = await call("DELETE", `/profiles/s1/backgrounds/${encodeURIComponent(name2)}`);
  const after = await edit(small.body.postId, { layer: "price", action: "bigger" });
  check("S5-removed", gone.status === 200 && after.status === 200 && after.body.changed === false && /انمسحت/.test(after.body.ar), `background removed (${gone.status}); an edit of a post that used it -> not changed: «${after.body.ar}»`);

  // S6 the digit guard: numbers as Hassan typed them (٧٥٠٠ = 7500 = 7,500), whole numbers only, in pieces and captions
  const guarded = async (pieceList, o = {}) => create({ size: "square", background: "bg.navy", pieces: pieceList, ...o });
  const price = (value) => [{ piece: "price.tag", spot: "bottom-right", value }];
  const g1 = await guarded(price("7,500"));
  const g2 = await guarded(price("٧٥٠٠"));
  const g3 = await guarded(price("9000"));
  const g4 = await guarded(price("500"));
  const g5 = await guarded([{ piece: "badge.discount", spot: "top-left", value: "20" }]);
  const g6 = await guarded([{ piece: "badge.discount", spot: "top-left", value: "25" }]);
  const g7 = await guarded([{ piece: "size.box", spot: "bottom-left", label: "المقاس", value: "42" }]);
  const g8 = await guarded([{ piece: "badge.custom", spot: "top-left", text: "تشكيلة الشتاء" }]);
  const g9 = await guarded([{ piece: "badge.custom", spot: "top-left", text: "تشكيلة الشتاء" }], { sourceText: "سوي بادج تشكيلة الشتاء" });
  const c1 = await guarded(price("7500"), { caption: "جاكيت رجالي بـ ٧٥٠٠ د.ع #البصرة" });
  const c2 = await guarded(price("7500"), { caption: "جاكيت رجالي بـ 9000 د.ع" });
  const c3 = await guarded(price("7500"), { caption: "للطلب 0780 123 4567" });
  check("S6-same-number", g1.status === 201 && g2.status === 201 && g1.body.layers[0].value === "7,500", `7,500 and ٧٥٠٠ after he typed ٧٥٠٠ -> ${g1.status}, ${g2.status}`);
  check("S6-not-typed", g3.status === 400 && /"9000" is not a number Hassan typed/.test(g3.body.error) && g4.status === 400 && g6.status === 400 && g7.status === 400, `9000 -> ${g3.status}; 500 (inside 7500) -> ${g4.status}; discount 25 -> ${g6.status}; size 42 -> ${g7.status}`);
  check("S6-typed", g5.status === 201, `discount 20, typed in his message -> ${g5.status}`);
  check("S6-custom-badge", g8.status === 400 && /^⚠️/.test(g8.body.ar ?? "") && g9.status === 201, `a custom badge text not in his message -> ${g8.status} «${g8.body.ar}»; in it -> ${g9.status}`);
  check("S6-caption", c1.status === 201 && c1.body.caption && c2.status === 400 && c3.status === 400, `caption with ٧٥٠٠ -> ${c1.status}; with 9000 -> ${c2.status}; with a phone not in the profile -> ${c3.status}`);
  const cap = await edit(g1.body.postId, { action: "caption", caption: "جديد عندنا #البصرة" });
  check("S6-caption-edit", cap.status === 200 && cap.body.changed && cap.body.version === 2 && cap.body.caption === "جديد عندنا #البصرة" && sha(await img(g1.body.postId, 2)) === sha(await img(g1.body.postId, 1)), `a caption edit: version ${cap.body.version}, same picture`);
  const noLogo = await call("POST", "/posts", { ...base, photo: jacket.number, sourceText: "x", size: "square", pieces: [{ piece: "logo", spot: "top-right" }, { piece: "logo", spot: "top-left" }] });
  check("S6-one-per-kind", noLogo.status === 400 && /^⚠️/.test(noLogo.body.ar ?? ""), `two logos -> ${noLogo.status} «${noLogo.body.ar}»`);
  // S7 the shop's switch: «/classic» turns the builder off for the active shop (the agent designs as before), «/builder»
  // on again; both are answered by the service without the agent
  const session = async () => (await call("GET", `/sessions/${CHAT}`)).body;
  const post0 = (await create({ size: "square", background: "bg.navy", pieces: price("7500") })).body;
  const sOn = await session();
  const classic = await call("POST", `/sessions/${CHAT}/post-builder`, { on: false });
  const sOff = await session();
  const newOff = await create({ size: "square", background: "bg.navy", pieces: [] });
  const editOff = await edit(post0.postId, { layer: "price", action: "bigger" });
  const designOff = await call("POST", "/design", { shop: "s1", size: "square", html: "<p>x</p>" });
  const builder = await call("POST", `/sessions/${CHAT}/post-builder`, { on: true });
  const sBack = await session();
  const editBack = await edit(post0.postId, { layer: "price", action: "bigger" });
  const noShop = await call("POST", `/sessions/tg-noshop-${Date.now() % 1e6}/post-builder`, { on: true });
  const badOn = await call("POST", `/sessions/${CHAT}/post-builder`, { on: "yes" });
  check("S7-classic", sOn.postBuilder === true && /Post builder: ON/.test(sOn.brief) && /Last post p\d{8}/.test(sOn.brief) && classic.status === 200 && classic.body.on === false && /^✅ رجعت «أزياء التجربة» للطريقة القديمة/.test(classic.body.ar) && !/[A-Za-z]/.test(classic.body.ar) && sOff.postBuilder === false && /Post builder: off\. Design with design_post/.test(sOff.brief) && !/post_new|Last post/.test(sOff.brief), `«/classic»: brief ON -> off («${classic.body.ar}»); the off brief names no post tool`);
  check("S7-off-refuses", newOff.status === 400 && /مطفية لهذا المحل/.test(newOff.body.ar) && editOff.status === 400 && /مطفية لهذا المحل/.test(editOff.body.ar) && designOff.status === 201, `builder off: a new post -> ${newOff.status}, an edit -> ${editOff.status} («${newOff.body.ar}»); a classic design still works -> ${designOff.status}`);
  check("S7-builder", builder.status === 200 && builder.body.on === true && /الطريقة الجديدة/.test(builder.body.ar) && sBack.postBuilder === true && /Post builder: ON/.test(sBack.brief) && editBack.status === 200 && editBack.body.changed === true, `«/builder»: back on («${builder.body.ar}»), the same post can be edited again -> ${editBack.status} changed ${editBack.body.changed}`);
  check("S7-bad", noShop.status === 400 && /اختار المحل/.test(noShop.body.ar) && badOn.status === 400, `no active shop -> ${noShop.status} «${noShop.body.ar}»; on: "yes" -> ${badOn.status}`);

  // S8 backgrounds: his own photo for this post, else the shop's saved one (the newest), navy only when there is none
  const saved3 = await call("POST", "/profiles/s1/backgrounds", { photoSet: set, photo: printPhoto.number, name: name2, sourceText: `احفظها خلفية باسم ${name2}`, chat: CHAT });
  const d1 = await create({ size: "square", pieces: [] });
  const rm2 = await call("DELETE", `/profiles/s1/backgrounds/${encodeURIComponent(name2)}`);
  const d2 = await create({ size: "square", pieces: [] });
  const rm1 = await call("DELETE", `/profiles/s1/backgrounds/${encodeURIComponent(name)}`);
  const d3 = await create({ size: "square", pieces: [] });
  check("S8-default", saved3.status === 201 && d1.body.background === `saved:${name2}` && d2.body.background === `saved:${name}` && rm2.status === 200 && rm1.status === 200 && d3.body.background === "bg.navy", `no background given: two saved -> ${d1.body.background}; after removing it -> ${d2.body.background}; none saved -> ${d3.body.background}`);
  const ph = await create({ size: "square", background: `photo:${printPhoto.number}`, pieces: [{ piece: "price.tag", spot: "bottom-right", value: "7500" }] });
  const shopNow = (await call("GET", "/profiles/s1")).body;
  const phUp = await edit(ph.body.postId, { layer: "price", action: "bigger" });
  const phNavy = await edit(ph.body.postId, { layer: "background", action: "replace", background: "bg.navy" });
  const phUndo = await edit(ph.body.postId, { action: "undo" });
  const phStory = await edit(ph.body.postId, { action: "resize", canvas: "story" });
  const phStoryImg = phStory.status === 200 ? await rgba(await img(phStory.body.postId, 1), "s8-photo-story") : null;
  check("S8-photo", ph.status === 201 && ph.body.background === "photo" && (shopNow.backgrounds ?? []).length === 0 && phUp.body.changed && phUp.body.background === "photo" && phNavy.body.changed && phNavy.body.background === "bg.navy" && same(others(phNavy.body, "background"), others(phUp.body, "background")) && phUndo.body.changed && phUndo.body.background === "photo", `photo:N for this post only (the shop still has ${(shopNow.backgrounds ?? []).length} saved); an edit keeps it, a background edit changes only it, undo brings it back`);
  check("S8-resize", phStory.status === 200 && phStory.body.newPost === true && phStory.body.postId !== ph.body.postId && phStory.body.size === "story" && phStory.body.background === "photo" && phStoryImg.w === 1080 && phStoryImg.h === 1920 && inside(phStory.body.product.box, CONTENT(1080, 1920, null)) && (await call("GET", `/posts/${ph.body.postId}`)).body.size === "square", `«حولها ستوري»: a new post ${phStory.body.postId} (story ${phStoryImg?.w}x${phStoryImg?.h}, same layers and background, product whole inside); the square post stays`);
  const sameSize = await edit(ph.body.postId, { action: "resize", canvas: "square" });
  check("S8-resize-same", sameSize.status === 200 && sameSize.body.changed === false && /^⚠️/.test(sameSize.body.ar), `resize to the size it has -> not changed «${sameSize.body.ar}»`);

  // S9 «ستوري» in his message makes a story, whatever size was asked; other words don't
  const st = await create({ size: "post", background: "bg.navy", pieces: [], sourceText: "سوي ستوري للجاكيت" });
  const st2 = await create({ size: "square", background: "bg.navy", pieces: [], sourceText: "make a story of it" });
  const hist = await create({ size: "post", background: "bg.navy", pieces: [], sourceText: "history of the jacket" });
  const plain = await create({ size: "square", background: "bg.navy", pieces: [], sourceText: "سوي بوست" });
  check("S9-story", st.body.size === "story" && st.body.note && inside(st.body.product.box, CONTENT(1080, 1920, null)) && st2.body.size === "story" && hist.body.size === "post" && plain.body.size === "square", `«ستوري» -> ${st.body.size}; "a story" -> ${st2.body.size}; "history" stays ${hist.body.size}; a square stays ${plain.body.size}`);

  // S10 delivery: the picture (as a file) and the caption are queued for n8n to send after the agent's reply
  const take = async () => (await call("POST", `/sessions/${CHAT}/outbox/take`)).body.items;
  await take();
  const o1 = (await create({ size: "square", background: "bg.navy", pieces: price("7500"), caption: "جاكيت رجالي ٧٥٠٠ د.ع #البصرة" })).body;
  const t1 = await take();
  const pngDoc = t1[0] ? await call("GET", t1[0].path) : null;
  check("S10-new", t1.length === 2 && t1[0].type === "document" && t1[0].path === `/posts/${o1.postId}/image?v=1` && t1[0].caption === "🏪 أزياء التجربة · بوست جديد (مربع)" && t1[1].type === "text" && t1[1].text === "جاكيت رجالي ٧٥٠٠ د.ع #البصرة" && pngDoc.status === 200 && pngDoc.type === "image/png" && pngDoc.body.readUInt32BE(16) === 1080, `a new post queues the file «${t1[0]?.caption}» and then its caption; the path serves the PNG`);
  await edit(o1.postId, { layer: "price", action: "bigger" });
  const t2 = await take();
  await edit(o1.postId, { layer: "price", action: "smaller" });
  await take();
  const noop = await edit(o1.postId, { layer: "price", action: "smaller" });
  const t4 = await take();
  await edit(o1.postId, { action: "caption", caption: "جديد عندنا #البصرة" });
  const t5 = await take();
  await edit(o1.postId, { action: "undo" });
  const t6 = await take();
  check("S10-edits", t2.length === 1 && t2[0].caption === "🏪 أزياء التجربة · كبرت السعر · نسخة 2" && noop.body.changed === false && t4.length === 0 && t5.length === 1 && t5[0].type === "text" && t5[0].text === "جديد عندنا #البصرة" && t6.length === 1 && /^🏪 أزياء التجربة · رجعتها للشكل اللي قبله · نسخة \d+$/.test(t6[0].caption) && [...t1, ...t2, ...t5, ...t6].every((i) => !/[A-Za-z]/.test(i.caption ?? "")), `an edit queues its file («${t2[0]?.caption}»); a refused edit queues nothing; a caption edit only the text; undo the file («${t6[0]?.caption}»); captions Arabic only`);

  // S11 requests as n8n sends them: every tool field present, empty when the agent left it out
  const n8nNew = await call("POST", "/posts", { chat: CHAT, photoSet: set, shop: "s1", photo: jacket.number, size: "post", background: "", frame: "", pieces: [{ piece: "price.tag", spot: "bottom-right", size: "", style: "", value: "7500", label: "", text: "" }, { piece: "size.box", spot: "bottom-left", size: "", style: "", value: "", label: "", text: "" }], caption: "جاكيت ٧٥٠٠ د.ع #البصرة", sourceText: "سوي بوست" });
  const empties = { direction: "", spot: "", piece: "", size: "", value: "", label: "", text: "", style: "", background: "", caption: "", canvas: "" };
  const n8nEdit = await call("POST", `/posts/${n8nNew.body.postId}/edits`, { chat: CHAT, photoSet: set, shop: "s1", sourceText: "كبر السعر", layer: "price", action: "bigger", ...empties });
  const n8nUndo = await call("POST", `/posts/${n8nNew.body.postId}/edits`, { chat: CHAT, photoSet: set, shop: "s1", sourceText: "رجعها", layer: "", action: "undo", ...empties });
  // «the chat's last post» is looked up by the service: the post just made, also in the same turn
  const viaLast = await call("POST", "/posts/last/edits", { chat: CHAT, photoSet: set, shop: "s1", sourceText: "كبر السعر", layer: "price", action: "bigger", ...empties });
  const lastNow = await session();
  check("S11-n8n-shape", n8nNew.status === 201 && n8nNew.body.layers.find((l) => l.id === "size").label === "المقاس" && n8nEdit.status === 200 && n8nEdit.body.changed && n8nUndo.status === 200 && n8nUndo.body.changed && viaLast.status === 200 && viaLast.body.postId === n8nNew.body.postId && lastNow.lastPost.id === n8nNew.body.postId, `empty fields are dropped: new post ${n8nNew.status}, edit ${n8nEdit.status}, undo (empty layer) ${n8nUndo.status}; /posts/last/edits reached the newest post (${viaLast.status}, same id ${viaLast.body.postId === n8nNew.body.postId})`);

  // S12 POST_BUILDER=off on the server: nothing of the builder works, even for a shop whose own switch is on, and the
  // classic designs are untouched
  const svc2 = spawn(process.execPath, ["src/server.js"], { cwd: ROOT, env: { ...process.env, PORT: "8097", HOST: "127.0.0.1", DATA_DIR: DATA, RENDER_TOKEN: TOKEN, INTERNAL_BASE_URL: "http://127.0.0.1:8097", POST_BUILDER: "off" }, stdio: "ignore" });
  try {
    const call2 = async (method, p, body) => {
      const r = await fetch(`http://127.0.0.1:8097${p}`, { method, headers: H, body: body === undefined ? undefined : JSON.stringify(body) });
      return { status: r.status, body: (r.headers.get("content-type") ?? "").includes("json") ? await r.json() : null };
    };
    for (let i = 0; i < 80; i++) {
      try {
        if ((await fetch("http://127.0.0.1:8097/health")).ok) break;
      } catch {}
      await sleep(250);
    }
    const k = [
      await call2("GET", "/pieces"),
      await call2("POST", "/posts", { chat: CHAT, photoSet: set, shop: "s1", photo: 1, size: "post", sourceText: "x", pieces: [] }),
      await call2("POST", `/posts/${o1.postId}/edits`, { chat: CHAT, photoSet: set, shop: "s1", sourceText: "x", layer: "price", action: "bigger" }),
      await call2("GET", `/posts/${o1.postId}`),
      await call2("POST", `/sessions/${CHAT}/post-builder`, { on: true }),
      await call2("PUT", "/profiles/s1/post-builder", { on: true }),
    ];
    const ks = (await call2("GET", `/sessions/${CHAT}`)).body;
    const kd = await call2("POST", "/design", { shop: "s1", size: "square", html: "<p>x</p>" });
    check("S12-kill-switch", k[0].status === 503 && k[1].status === 503 && k[2].status === 503 && k[3].status === 503 && k.slice(0, 4).every((x) => /مطفية من السيرفر/.test(x.body.ar)) && k[4].status === 400 && /مطفية من السيرفر/.test(k[4].body.ar) && k[5].status === 400 && ks.postBuilder === false && /Post builder: off/.test(ks.brief) && !/post_new/.test(ks.brief) && kd.status === 201, `POST_BUILDER=off: /pieces ${k[0].status}, /posts ${k[1].status}, edits ${k[2].status}, a post ${k[3].status} («${k[0].body.ar}»); «/builder» ${k[4].status}, the shop's switch ${k[5].status}; the brief says off though the shop's switch is on; a classic design -> ${kd.status}`);
  } finally {
    svc2.kill();
  }

  // S13 «ابدأ من جديد» (photos cleared): the next edit must not reach a post of the old product
  const beforeClear = await session();
  await call("DELETE", `/auto-reel/photos/${set}`);
  const afterClear = await session();
  const noLast = await call("POST", "/posts/last/edits", { chat: CHAT, photoSet: set, shop: "s1", sourceText: "كبر السعر", layer: "price", action: "bigger" });
  check("S13-start-over", beforeClear.lastPost?.id && afterClear.lastPost === null && !/Last post/.test(afterClear.brief) && noLast.status === 400 && /ماكو بوست سابق/.test(noLast.body.ar), `last post ${beforeClear.lastPost?.id} before clearing the photos, ${j(afterClear.lastPost)} after; an edit then -> ${noLast.status} «${noLast.body.ar}»`);
} catch (e) {
  rows.push(`FAIL  crashed  ${e.stack}`);
  fails.push("crashed");
} finally {
  svc.kill();
}
console.log(rows.join("\n"));
console.log(fails.length ? `\n${fails.length} FAILED: ${fails.join(", ")}` : `\nall ${rows.length} passed`);
