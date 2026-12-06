// Client profiles end to end on the real service (real Chrome, ffmpeg), offline: no provider, no paid call.
//   node test/profiles-mock.mjs
// A synthetic template (a "logo" top-left, a text bottom-left, a price tag bottom-right) and a logo on white are drawn
// by the design renderer itself, so no client material sits in the repo.
import { spawn } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { ffmpeg } from "../src/media.js";
import { drawPng } from "./lib/draw-png.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "..");
const OUT = path.join(HERE, "out", "profiles");
const DATA = path.join(OUT, "data");
const SVC = "http://127.0.0.1:8095";
const TOKEN = crypto.randomBytes(20).toString("hex");
const H = { authorization: `Bearer ${TOKEN}`, "content-type": "application/json" };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const j = (v) => JSON.stringify(v);
fs.rmSync(OUT, { recursive: true, force: true });
fs.mkdirSync(DATA, { recursive: true });

const svc = spawn(process.execPath, ["src/server.js"], { cwd: ROOT, env: { ...process.env, PORT: "8095", HOST: "127.0.0.1", DATA_DIR: DATA, RENDER_TOKEN: TOKEN, INTERNAL_BASE_URL: SVC }, stdio: ["ignore", "pipe", "pipe"] });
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
/** RGBA pixels of a PNG */
async function rgba(png, name) {
  const f = path.join(OUT, `${name}.png`);
  fs.writeFileSync(f, png);
  const raw = path.join(OUT, `${name}.rgba`);
  await ffmpeg(["-i", f, "-f", "rawvideo", "-pix_fmt", "rgba", raw], { low: false });
  const px = fs.readFileSync(raw);
  const w = png.readUInt32BE(16);
  return { w, h: png.readUInt32BE(20), at: (x, y) => [...px.subarray((y * w + x) * 4, (y * w + x) * 4 + 4)] };
}
const design = (body) => call("POST", "/design", body);
const image = async (id) => (await call("GET", `/design/${id}/image`)).body;

try {
  for (let i = 0; i < 80; i++) {
    try {
      if ((await fetch(`${SVC}/health`)).ok) break;
    } catch {}
    await sleep(250);
  }
  const CHAT = `tg-${Date.now() % 1e9}`;

  // the synthetic template and logo, rendered by the service itself
  // (a failed render throws with the real HTTP status and message: it is reported as "crashed", not carried on as an image)
  const draw = async (html, size) => (await drawPng(call, { size, html })).toString("base64");
  const template = await draw(`<html><body style="margin:0;width:1080px;height:1080px;background:radial-gradient(circle at 70% 20%,#3a4150,#1b1f27);position:relative;font-family:'Readex Pro'">
    <div style="position:absolute;left:60px;top:40px;width:220px;height:220px;border-radius:50%;border:10px solid #c9a35b"></div>
    <div style="position:absolute;left:40px;top:270px;color:#c9a35b;font-size:44px">محل تجربة</div>
    <div style="position:absolute;left:110px;top:900px;color:#c9a35b;font-size:70px">1-3 سنة</div>
    <div style="position:absolute;left:700px;top:880px;width:300px;height:130px;border:4px solid #c9a35b"></div></body></html>`, "square");
  const logo = await draw(`<html><body style="margin:0;width:1080px;height:1080px;background:#ffffff;display:flex;align-items:center;justify-content:center">
    <div style="width:520px;height:520px;border-radius:50%;background:#c0392b;color:#fff;font:700 120px 'Readex Pro';display:flex;align-items:center;justify-content:center">لوكو</div></body></html>`, "square");

  // P1 a profile, only with what Hassan wrote
  const msg = "سوي ملف لمحل أحذية التجربة، نسميه محل الأحذية، رقمه 0780 123 4567 وانستغرام @test.shoes";
  const bad = await call("POST", "/profiles/save", { shop: "new", fields: { name: "احذية التجربة" }, sourceText: msg, chat: CHAT });
  const made = await call("POST", "/profiles/save", { shop: "new", fields: { name: "أحذية التجربة", aliases: ["محل الأحذية"], type: "shoes", contact: { phone: "0780 123 4567", instagram: "@test.shoes", whatsapp: null, address: "" }, hashtags: ["#أحذية_التجربة"] }, sourceText: msg, chat: CHAT });
  check("P1-guard", bad.status === 400 && /not written like that/.test(bad.body.error), `a name not spelled as in Hassan's message -> 400 (${bad.body.error?.slice(0, 80)}...)`);
  check("P1-create", made.status === 201 && made.body.shop.id === "s1" && made.body.profile.contact.phone === "0780 123 4567", `created ${j(made.body.shop)}`);
  const other = await call("POST", "/profiles/save", { shop: "new", fields: { name: "مخبز التجربة", type: "food" }, sourceText: "ملف ثاني: مخبز التجربة", chat: CHAT });
  check("P1-second", other.status === 201 && other.body.shop.id === "s2", `a second shop ${j(other.body.shop)}`);

  // P2 sessions: no shop -> designs refused; the shop's own photo set
  let s = (await call("GET", `/sessions/${CHAT}`)).body;
  const noShop = await design({ shop: s.designShop, size: "square", html: "<p>x</p>" });
  check("P2-noshop", s.designShop === "" && noShop.status === 400 && /no shop is active/.test(noShop.body.error), `no shop chosen: designShop "", a design -> 400 (${noShop.body.error})`);
  const put = await call("PUT", `/sessions/${CHAT}`, { shop: "s1" });
  s = (await call("GET", `/sessions/${CHAT}`)).body;
  check("P2-active", put.status === 200 && s.shop?.id === "s1" && s.photoSet === `${CHAT}-s1` && s.memoryKey === `${CHAT}-s1` && /Active shop: «أحذية التجربة»/.test(s.brief), `active s1: photo set ${s.photoSet}; brief starts ${j(s.brief.slice(0, 60))}`);
  const add = async (set, b64, order, caption) => (await call("POST", "/auto-reel/photos", { set, order, base64: b64, name: "x.png", caption })).body;
  const t = await add(s.photoSet, template, 1, "قالب العروض");
  const l = await add(s.photoSet, logo, 2, "شعار محل الأحذية");
  const shoe = await add(s.photoSet, fs.readFileSync(path.join(HERE, "fixtures", "mock", "photo.jpg")).toString("base64"), 3, "");
  check("P2-photos", t.number === 1 && l.number === 2 && shoe.number === 3, `template, logo and a product saved in the shop's set as photos ${t.number}, ${l.number}, ${shoe.number}`);

  // P3 template: elements found (the empty tag as a frame), preview queued; slots named by place words; not usable until
  // confirmed; then a design fills the slots by name (numbers exactly as Hassan typed them) and the product goes in its box
  const tp = await call("POST", "/profiles/s1/templates", { photoSet: s.photoSet, photo: 1, caption: "قالب العروض", chat: CHAT });
  const els = tp.body.template?.elements ?? [];
  const frame = els.find((e) => e.kind === "frame");
  check("P3-elements", tp.status === 201 && els.length >= 3 && frame && frame.where === "bottom-right" && frame.emptyInside && tp.body.template.productBox, `elements ${els.map((e) => `${e.n} ${e.kind} ${e.where}`).join(", ")}; the empty tag is element ${frame?.n} (empty inside ${j(frame?.emptyInside)}); product box ${j(tp.body.template?.productBox)}`);
  const pv = await call("GET", "/profiles/s1/templates/1/preview");
  check("P3-preview", pv.status === 200 && pv.type === "image/png" && pv.body.readUInt32BE(16) === 1080, `elements preview PNG ${pv.body.length} bytes`);
  if (pv.status === 200) fs.writeFileSync(path.join(OUT, "preview-elements.png"), pv.body);
  const hassan = "سويلي بوست بـ 7000 د.ع للعمر 1-3 سنة";
  const tdesign = (extra = {}) => design({ shop: "s1", photoSet: s.photoSet, template: 1, cutouts: [3], slots: "السعر=7000 د.ع\nالعمر=1-3 سنة", sourceText: hassan, caption: "وصلنا جديد بـ 7000 د.ع\nللطلب: 0780 123 4567 @test.shoes\n#البصرة #أحذية_التجربة", ...extra });
  const early = await tdesign();
  check("P3-unconfirmed", early.status === 400 && /not confirmed yet/.test(early.body.error), `before Hassan confirms -> 400 (${early.body.error})`);
  const badSlot = await call("PUT", "/profiles/s1/templates/1/slots", { slots: [{ name: "الاسم", place: "corner top-left" }], chat: CHAT });
  const sl = await call("PUT", "/profiles/s1/templates/1/slots", { slots: [{ name: "السعر", place: `inside ${frame?.n}`, sample: "7000 د.ع" }, { name: "العمر", place: `above ${frame?.n}`, sample: "1-3 سنة" }], chat: CHAT });
  const slots = sl.body.template?.slots ?? [];
  const inBox = (a, b) => a && b && a.x >= b.x && a.y >= b.y && a.x + a.w <= b.x + b.w && a.y + a.h <= b.y + b.h;
  check("P3-slots", badSlot.status === 400 && /would touch element 1/.test(badSlot.body.error) && sl.status === 200 && slots.length === 2 && inBox(slots[0].box, frame?.emptyInside) && slots[1].box.y + slots[1].box.h <= frame.box.y && sl.body.template.confirmed === false, `a slot over the logo -> 400 (${badSlot.body.error?.slice(0, 60)}...); السعر ${j(slots[0]?.box)} inside the tag, العمر ${j(slots[1]?.box)} above it; product box now ${j(sl.body.template?.productBox)}`);
  const pv2 = await call("GET", "/profiles/s1/templates/1/preview");
  if (pv2.status === 200) fs.writeFileSync(path.join(OUT, "preview-slots.png"), pv2.body);
  const conf = await call("PATCH", "/profiles/s1/templates/1", { confirmed: true, chat: CHAT });
  const onTpl = await tdesign();
  const tpx = onTpl.status === 201 ? await rgba(await image(onTpl.body.designId), "on-template") : null;
  // text pixels (light gold on the dark template) inside each slot's box
  const lit = (b) => {
    let n = 0;
    for (let y = b.y; y < b.y + b.h; y++) for (let x = b.x; x < b.x + b.w; x++) if (tpx.at(x, y)[0] > 120) n++;
    return n;
  };
  check("P3-design", conf.status === 200 && conf.body.template.confirmed === true && onTpl.status === 201 && onTpl.body.template?.n === 1 && onTpl.body.shop?.name === "أحذية التجربة" && /colour-matched to template 1/.test(onTpl.body.colorMatch) && lit(slots[0].box) > 200 && lit(slots[1].box) > 200, `design on template 1 -> HTTP ${onTpl.status}, slots ${j(onTpl.body.template?.slots)}, ${onTpl.body.colorMatch}; text pixels in السعر ${tpx ? lit(slots[0].box) : "?"}, in العمر ${tpx ? lit(slots[1].box) : "?"}`);
  const typed = await tdesign({ slots: "السعر=7,000 د.ع", caption: "جديد" });
  const arabic = await tdesign({ slots: "السعر=٧٠٠٠ د.ع", caption: "جديد" });
  const capNum = await tdesign({ caption: "بـ 9000 فقط" });
  check("P3-digits", typed.status === 400 && /"7,000" is not a number Hassan typed for this product/.test(typed.body.error) && arabic.status === 400 && /"٧٠٠٠"/.test(arabic.body.error) && capNum.status === 400 && /caption: "9000"/.test(capNum.body.error), `7,000 when Hassan typed 7000 -> ${typed.status}; ٧٠٠٠ -> ${arabic.status}; a caption number he didn't write -> ${capNum.status}`);
  const freePage = await design({ shop: "s1", size: "square", html: '<img src="template-1.jpg"><p>خصم</p>' });
  const unknown = await tdesign({ slots: "الخصم=10%", sourceText: "خصم 10%", caption: "جديد" });
  check("P3-slots-only", freePage.status === 400 && /design_template/.test(freePage.body.error) && unknown.status === 400 && /slot "الخصم" doesn't exist on this template/.test(unknown.body.error), `a free page on the saved template -> ${freePage.status}; a text outside the slots -> ${unknown.status} (${unknown.body.error?.slice(0, 70)}...)`);
  const sv = (await call("GET", `/sessions/${CHAT}`)).body;
  check("P3-agent-image", sv.template?.n === 1 && /^data:image\/jpeg;base64,/.test(sv.template.image) && j(sv.template.slots) === j(["السعر", "العمر"]) && /slots «السعر» \(inside \d\), «العمر» \(above \d\); confirmed: design on it with design_template/.test(sv.brief), `the agent gets template ${sv.template?.n} as an image (${sv.template?.image?.length} chars), slots ${j(sv.template?.slots)}`);
  const moved = await call("PATCH", "/profiles/s1/templates/1", { freeArea: { x: 100, y: 340, w: 880, h: 360 }, chat: CHAT });
  check("P3-move", moved.status === 200 && moved.body.template.confirmed === false && moved.body.canvas.freeArea.y === 340, `moving the product's area ("نزلها شوي") -> not confirmed again until Hassan says so: ${j(moved.body.canvas?.freeArea)}`);
  await call("PATCH", "/profiles/s1/templates/1", { confirmed: true });

  // P4 logo on white -> transparent; usable as logo.png
  const lg = await call("POST", "/profiles/s1/logo", { photoSet: s.photoSet, photo: 2, chat: CHAT });
  const lpng = (await call("GET", "/profiles/s1/logo")).body;
  const lp = lg.status === 200 ? await rgba(lpng, "logo") : null;
  // the white letters inside the red circle: opaque white pixels in the middle of the logo
  const whiteInside = (img) => {
    let n = 0;
    for (let y = Math.round(img.h * 0.3); y < img.h * 0.7; y++) for (let x = Math.round(img.w * 0.2); x < img.w * 0.8; x++) {
      const [r, g, b, a] = img.at(x, y);
      if (a === 255 && r > 235 && g > 235 && b > 235) n++;
    }
    return n;
  };
  check("P4-logo", lg.status === 200 && lg.body.logo.method === "keyed" && lp.at(1, 1)[3] === 0 && whiteInside(lp) > 1000 && lp.w < 700, `white background around the logo keyed out (corner alpha ${lp?.at(1, 1)[3]}), the white letters inside it kept (${lp ? whiteInside(lp) : 0} opaque white px), cropped to ${lp?.w}x${lp?.h}`);
  const lgAll = await call("POST", "/profiles/s1/logo", { photoSet: s.photoSet, photo: 2, inside: "remove" });
  const lpAll = lgAll.status === 200 ? await rgba((await call("GET", "/profiles/s1/logo")).body, "logo-all") : null;
  check("P4-inside", lgAll.status === 200 && lgAll.body.logo.method === "keyed-all" && whiteInside(lpAll) < 50, `inside "remove": the white goes inside the logo too (${lpAll ? whiteInside(lpAll) : "?"} opaque white px left)`);
  await call("POST", "/profiles/s1/logo", { photoSet: s.photoSet, photo: 2 });
  const withLogo = await design({ shop: "s1", size: "square", html: '<html><body style="margin:0;background:#1d1612"><img src="logo.png" style="width:300px"></body></html>' });
  check("P4-design", withLogo.status === 201, `a design with logo.png -> HTTP ${withLogo.status}`);

  // P5 captions are checked against the profile
  const wrongPhone = await design({ shop: "s1", size: "square", html: "<p>x</p>", caption: "للطلب 0770 999 8888" });
  const wrongHandle = await design({ shop: "s1", size: "square", html: "<p>x</p>", caption: "تابعونا @other.shop" });
  const noProfile = await design({ shop: "none", size: "square", html: "<p>x</p>", caption: "للطلب 0780 123 4567" });
  check("P5-caption", wrongPhone.status === 400 && /not in «أحذية التجربة»'s profile/.test(wrongPhone.body.error) && wrongHandle.status === 400 && noProfile.status === 400, `another phone -> ${wrongPhone.status}; another handle -> ${wrongHandle.status}; «بدون محل» with a phone -> ${noProfile.status}`);

  // P6 switching shops never mixes photos; the outbox holds Hassan's cards and previews in order
  await call("PUT", `/sessions/${CHAT}`, { shop: "s2" });
  const s2 = (await call("GET", `/sessions/${CHAT}`)).body;
  const set2 = (await call("GET", `/auto-reel/photos/${s2.photoSet}`)).body;
  const set1 = (await call("GET", `/auto-reel/photos/${CHAT}-s1`)).body;
  const noLogo = await design({ shop: "s2", size: "square", html: '<img src="logo.png">' });
  check("P6-separate", s2.photoSet === `${CHAT}-s2` && set2.count === 0 && set1.count === 3 && noLogo.status === 400 && /has no logo yet/.test(noLogo.body.error), `s2's photo set is empty (${set2.count}), s1's still has ${set1.count}; s1's logo is not available to s2 (${noLogo.body.error})`);
  const out = (await call("POST", `/sessions/${CHAT}/outbox/take`)).body.items;
  const kinds = out.map((i) => (i.type === "text" ? i.text.split("\n")[0].slice(0, 30) : `image ${i.path}`));
  check("P6-outbox", out.length === 7 && out[0].text.startsWith("✅ سويت ملف جديد: «أحذية التجربة»") && out[2].path === "/profiles/s1/templates/1/preview" && /العناصر/.test(out[2].caption) && out[3].path === "/profiles/s1/templates/1/preview" && /أماكن النصوص \(السعر، العمر\)/.test(out[3].caption) && out[4].text.startsWith("✅ ثبتت قالب 1") && out[6].path === "/profiles/s1/logo/preview" && (await call("POST", `/sessions/${CHAT}/outbox/take`)).body.items.length === 0, `queued for Hassan: ${kinds.join(" | ")}`);

  // P7 a photo sent without a shop just before Hassan picks one moves along (another shop's photos never move: P6)
  await call("PUT", `/sessions/${CHAT}`, { shop: null });
  const late = await add(CHAT, fs.readFileSync(path.join(HERE, "fixtures", "mock", "still.jpg")).toString("base64"), 50, "for s1");
  const back = await call("PUT", `/sessions/${CHAT}`, { shop: "s1" });
  const set1b = (await call("GET", `/auto-reel/photos/${CHAT}-s1`)).body;
  const noShopSet = (await call("GET", `/auto-reel/photos/${CHAT}`)).body;
  check("P7-move", late.number === 1 && back.body.movedPhotos === 1 && set1b.count === 4 && set1b.photos.at(-1).caption === "for s1" && noShopSet.count === 0 && /moved along/.test(back.body.note), `the photo sent before picking a shop moved to s1 (${back.body.movedPhotos}); s1 now has ${set1b.count}, the no-shop set ${noShopSet.count}`);

  // P8 numbers from any of Hassan's messages since the product photo (message 3, the shoe) count; earlier ones don't
  const note = (id, text) => call("POST", `/sessions/${CHAT}/messages`, { id, text });
  const logged = await note(2, "القديم كان بـ 9000");
  await note(5, "السعر 7000 د.ع");
  await note(6, "والعمر 1-3 سنة");
  const later = await tdesign({ sourceText: "سوي التصميم هسة", caption: "وصلنا جديد بـ 7000 د.ع\n#البصرة" });
  const old = await tdesign({ slots: "السعر=9000", sourceText: "سوي التصميم هسة", caption: "جديد" });
  // P9 a full shop set drops its oldest product photo, never the saved template (photo 1) or logo (photo 2)
  const still = fs.readFileSync(path.join(HERE, "fixtures", "mock", "still.jpg")).toString("base64");
  const s1set = `${CHAT}-s1`;
  for (let o = 60; (await call("GET", `/auto-reel/photos/${s1set}`)).body.count < 10; o++) await add(s1set, still, o, `fill ${o}`);
  const before9 = (await call("GET", `/auto-reel/photos/${s1set}`)).body.photos.map((p) => p.caption);
  const r9 = (await call("POST", "/auto-reel/photos", { set: s1set, order: 90, base64: still, caption: "the new one" })).body;
  const after9 = (await call("GET", `/auto-reel/photos/${s1set}`)).body.photos.map((p) => p.caption);
  check("P9-full", r9.count === 10 && r9.dropped?.number === 3 && /صورة 3/.test(r9.notice) && after9[0] === "قالب العروض" && after9[1] === "شعار محل الأحذية" && after9.at(-1) === "the new one" && !/[A-Za-z]/.test(r9.notice), `set full (${before9.length}): photo ${r9.dropped?.number} dropped (the shoe), the template and the logo kept; «${r9.notice}»`);
  check("P8-earlier-messages", logged.status === 200 && logged.body.photoSet === `${CHAT}-s1` && later.status === 201 && j(later.body.template?.slots) === j({ السعر: "7000 د.ع", العمر: "1-3 سنة" }) && old.status === 400 && /"9000" is not a number Hassan typed for this product/.test(old.body.error) && /no example numbers/.test(old.body.error), `price and age typed in earlier messages (after the product photo) -> HTTP ${later.status}; a number from before the photo -> ${old.status}`);
} catch (e) {
  rows.push(`FAIL  crashed  ${e.stack}`);
  fails.push("crashed");
} finally {
  svc.kill();
}
console.log(rows.join("\n"));
console.log(fails.length ? `\n${fails.length} FAILED: ${fails.join(", ")}` : `\nall ${rows.length} passed`);
process.exit(fails.length ? 1 : 0);
