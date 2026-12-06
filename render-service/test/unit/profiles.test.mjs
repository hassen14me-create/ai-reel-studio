// Client profiles: field checks, the "as Hassan wrote it" guard, sessions (active shop, photo sets per shop), the
// outbox, templates on the canvas, the caption check, and the free-area search.
import { test, before } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "profiles-"));
process.env.DATA_DIR = tmp;
let P;
let FA;
before(async () => {
  P = await import("../../src/profiles.js");
  FA = await import("../../src/freearea.js");
});

test("fields are checked: a new shop needs a name; contact null = unknown, empty = none", () => {
  assert.throws(() => P.validateFields({ type: "shoes" }, { create: true }), /new shop needs its name/);
  assert.throws(() => P.validateFields({ price: "7000" }), /unknown "price"/);
  assert.throws(() => P.validateFields({ contact: { email: "x" } }), /unknown "email"/);
  assert.throws(() => P.validateFields({ colors: ["gold"] }), /#rrggbb/);
  assert.throws(() => P.validateFields({ reelSeconds: 15 }), /12, 16 or 20/);
  assert.throws(() => P.validateFields({ hashtags: ["البصرة"] }), /one hashtag like/);
  assert.throws(() => P.validateFields({ notes: "never show price" }), /a list/);
  const f = P.validateFields({ name: "  أحذية   الهلالي ", contact: { phone: null, instagram: "" }, colors: ["#C9A35B"], reelSeconds: 16 }, { create: true });
  assert.deepEqual(f, { name: "أحذية الهلالي", contact: { phone: null, instagram: "" }, colors: ["#c9a35b"], reelSeconds: 16 });
});

test("names, phones, handles and addresses are saved only as Hassan wrote them", () => {
  const msg = "سوي ملف لمحل أحذية الهلالي، رقمه ٠٧٨٠ ١٢٣ ٤٥٦٧ وانستغرام @Hilali.Shoes والعنوان العشار - شارع الكويت";
  P.checkAgainstSource({ name: "أحذية الهلالي", contact: { phone: "07801234567", instagram: "hilali.shoes", address: "العشار - شارع الكويت" } }, msg);
  P.checkAgainstSource({ contact: { instagram: "https://instagram.com/Hilali.Shoes/" } }, msg);
  assert.throws(() => P.checkAgainstSource({ name: "احذية الهلالي" }, msg), /name «احذية الهلالي»/, "a changed hamza is not his spelling");
  assert.throws(() => P.checkAgainstSource({ name: "أزياء الهلال" }, msg), /Nothing was saved/);
  assert.throws(() => P.checkAgainstSource({ contact: { phone: "+9647801234567" } }, msg), /phone/, "a reformatted number is not what he wrote");
  assert.throws(() => P.checkAgainstSource({ contact: { whatsapp: "07709999999" } }, msg), /whatsapp/);
  assert.throws(() => P.checkAgainstSource({ contact: { instagram: "@hilali_shoes" } }, msg), /instagram/);
  P.checkAgainstSource({ contact: { phone: "", whatsapp: null }, type: "shoes", notes: ["never show price"] }, "اي شي");
});

test("profiles are created and updated; every save keeps history and queues a card for Hassan", async () => {
  const msg = "محل جديد اسمه أحذية الهلالي، نسميه محل الأحذية، رقمه 0780 123 4567";
  const a = await P.saveProfile({ shop: "new", fields: { name: "أحذية الهلالي", aliases: ["محل الأحذية"], type: "shoes", contact: { phone: "0780 123 4567" } }, sourceText: msg, chat: "tg-1" });
  assert.equal(a.profile.id, "s1");
  assert.equal(a.created, true);
  assert.deepEqual(a.profile.contact, { phone: "0780 123 4567", whatsapp: null, instagram: null, address: null });
  const b = await P.saveProfile({ shop: "s1", fields: { contact: { instagram: "" }, notes: ["never show price"] }, sourceText: "ماكو انستغرام، ولا تحط السعر", chat: "tg-1" });
  assert.equal(b.profile.contact.phone, "0780 123 4567", "contact fields are merged");
  assert.equal(b.profile.contact.instagram, "");
  assert.deepEqual(b.changed, ["contact", "notes"]);
  await assert.rejects(P.saveProfile({ shop: "s1", fields: { name: "أحذية الهلال" }, sourceText: "غير الاسم" }), /not written like that/);
  assert.equal((await P.getProfile("s1")).name, "أحذية الهلالي", "a refused save changes nothing");
  assert.equal(fs.readdirSync(path.join(tmp, "profiles", "s1", "history")).length, 1);
  const c = await P.saveProfile({ shop: "new", fields: { name: "مخبز السلام", type: "food" }, sourceText: "مخبز السلام", chat: "tg-1" });
  assert.equal(c.profile.id, "s2");
  const out = await P.takeOutbox("tg-1");
  assert.equal(out.length, 3);
  assert.match(out[0].text, /^✅ سويت ملف جديد: «أحذية الهلالي» \(s1\)/);
  assert.match(out[1].text, /انستغرام: ماكو/);
  assert.match(out[1].text, /واتساب: ؟/);
  assert.deepEqual(await P.takeOutbox("tg-1"), [], "taking empties the outbox");
  assert.deepEqual((await P.listProfiles()).map((x) => x.id), ["s1", "s2"]);
});

test("the active shop gives the photo set and the memory key; no shop -> designs refused", async () => {
  let v = await P.sessionView("tg-7");
  assert.deepEqual([v.shop, v.designShop, v.photoSet, v.memoryKey], [null, "", "tg-7", "tg-7"]);
  assert.match(v.brief, /No shop is active\. Shops: s1 «أحذية الهلالي» \(shoes\), s2 «مخبز السلام» \(food\)/);
  v = await P.setShop("tg-7", "s1");
  assert.deepEqual([v.shop.id, v.designShop, v.photoSet, v.memoryKey], ["s1", "s1", "tg-7-s1", "tg-7-s1"]);
  assert.match(v.brief, /Active shop: «أحذية الهلالي» \(s1, shoes\)/);
  assert.match(v.brief, /phone 0780 123 4567 · WhatsApp \? \(not given yet: ask once, then save it\) · Instagram none \(don't show it, don't ask\)/);
  assert.match(v.brief, /Notes \(always follow them\): never show price/);
  assert.match(v.brief, /Other shops: s2 «مخبز السلام» \(food\)/);
  v = await P.setShop("tg-7", "s2");
  assert.equal(v.photoSet, "tg-7-s2", "another shop, another photo set");
  v = await P.setShop("tg-7", "none");
  assert.deepEqual([v.shop, v.noShop, v.designShop, v.photoSet], [null, true, "none", "tg-7"]);
  assert.match(v.brief, /Working without a shop/);
  await assert.rejects(P.setShop("tg-7", "s9"), /has no profile/);
  await assert.rejects(P.designShopFiles("", "<p>x</p>"), /no shop is active/);
  await assert.rejects(P.designShopFiles("none", '<img src="logo.png">'), /needs an active shop/);
  await assert.rejects(P.designShopFiles("s1", '<img src="logo.png">'), /has no logo yet/);
  await assert.rejects(P.designShopFiles("s1", '<img src="template-1.jpg">'), /saved template: design on it with design_template/, "no free page on a saved template");
  assert.deepEqual((await P.designShopFiles("s1", "<p>x</p>")).files, {});
});

test("a template's free area on the canvas of its shape, and the product box inside it", () => {
  const sq = P.templateCanvas({ width: 1024, height: 1024, freeArea: { x: 36, y: 264, w: 952, h: 556 } });
  assert.equal(sq.size, "square");
  assert.equal(sq.exact, true);
  assert.deepEqual(sq.freeArea, { x: 38, y: 278, w: 1004, h: 587 });
  assert.deepEqual(sq.box, { x: 62, y: 302, w: 956, h: 515 });
  const post = P.templateCanvas({ width: 864, height: 1080, freeArea: { x: 0, y: 0, w: 864, h: 1080 } });
  assert.deepEqual([post.size, post.exact, post.freeArea], ["post", true, { x: 0, y: 0, w: 1080, h: 1350 }]);
  const odd = P.templateCanvas({ width: 1200, height: 900, freeArea: null });
  assert.deepEqual([odd.size, odd.exact, odd.box], ["square", false, null]);
});

test("captions: phone numbers and handles exactly as in the profile; prices are not phone numbers", async () => {
  const p = await P.getProfile("s1");
  const ok = "وصلنا جديد 👟 بـ 25,000 دينار\nللطلب: 0780 123 4567\n#البصرة #أحذية";
  assert.equal(P.checkCaption(`  ${ok} `, p), ok);
  P.checkCaption("موديلات 1,250,000 قطعة 1-3 سنة", p);
  assert.throws(() => P.checkCaption("للطلب 0770 999 8888", p), /phone 07709998888 not in «أحذية الهلالي»'s profile/);
  assert.throws(() => P.checkCaption("تابعونا @hilali_shoes", p), /@hilali_shoes not in/);
  assert.throws(() => P.checkCaption("للطلب 0780 123 4567", null), /without a shop profile/);
  assert.throws(() => P.checkCaption(Array.from({ length: 11 }, (_, i) => `#t${i}`).join(" "), p), /at most 10 hashtags/);
  assert.throws(() => P.checkCaption("x".repeat(2201), p), /2200/);
  assert.throws(() => P.checkCaption("  ", p), /caption/);
  // with Hassan's message: every other number exactly as he typed it (the profile's phone and the slot values allowed)
  const msg = "بوست للقندرة بـ 25000 للعمر 1-3";
  P.checkCaption("وصلنا جديد بـ 25000\nللطلب: 0780 123 4567\n#البصرة", p, { sourceText: msg });
  P.checkCaption("بـ 25000 د.ع", p, { sourceText: "سوي بوست", allowed: ["25000 د.ع"] });
  assert.throws(() => P.checkCaption("بـ 25,000", p, { sourceText: msg }), /caption: "25,000" is not a number Hassan typed/);
  assert.throws(() => P.checkCaption("بـ ٢٥٠٠٠", p, { sourceText: msg }), /"٢٥٠٠٠"/);
});

test("numbers Hassan typed in any message since the product photo count; earlier ones and other shops' don't", async () => {
  await P.setShop("tg-5", "s1");
  await P.logMessage("tg-5", { id: 10, text: "الجاكيت القديم بـ 9000" });
  await P.logMessage("tg-5", { id: 21, text: "السعر ٧٠٠٠" });
  await P.logMessage("tg-5", { id: 22, text: "  " }); // an album photo without a caption: nothing to note
  await P.logMessage("tg-5", { id: 23, text: "والعمر ١-٢ سنة" });
  const typed = await P.typedSince("tg-5-s1", 20, "سوي التصميم");
  assert.match(typed, /٧٠٠٠/);
  assert.match(typed, /١-٢/);
  assert.doesNotMatch(typed, /9000/, "a number from before the product photo (an old product) is not his for this one");
  assert.match(typed, /سوي التصميم$/);
  assert.equal(await P.typedSince("tg-5-s2", 20, "x"), "x", "another shop's log is separate");
  assert.equal(await P.typedSince("tg-5", 20, "x"), "x");
  await P.logMessage("tg-5", { id: 21, text: "السعر ٧٥٠٠" });
  assert.doesNotMatch(await P.typedSince("tg-5-s1", 20), /٧٠٠٠/, "an edited message replaces the old text");
  const v = await P.logMessage("tg-5", { id: 24, text: "x" });
  assert.equal(v.photoSet, "tg-5-s1", "logging returns the session");
});

test("photos sent without a shop in the 2 minutes before Hassan picks one move to its set; older ones stay", async () => {
  const S = await import("../../src/auto/photosets.js");
  const { execFileSync } = await import("node:child_process");
  const f = path.join(tmp, "p.jpg");
  execFileSync(process.env.FFMPEG || "ffmpeg", ["-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=400x300", "-frames:v", "1", f]);
  const b64 = fs.readFileSync(f).toString("base64");
  await S.addPhoto("tg-9", { order: 1, base64: b64, caption: "old" });
  await S.addPhoto("tg-9", { order: 2, base64: b64, caption: "new" });
  const [old] = await S.setPhotoFiles("tg-9");
  fs.writeFileSync(`${old}.json`, JSON.stringify({ caption: "old", addedAt: new Date(Date.now() - 10 * 60 * 1000).toISOString() }));
  await P.logMessage("tg-9", { id: 1, text: "old 5000" });
  await P.logMessage("tg-9", { id: 2, text: "new 7000" });
  const v = await P.setShop("tg-9", "s1");
  assert.equal(v.movedPhotos, 1);
  assert.equal(await P.typedSince("tg-9-s1", 2), "new 7000\n", "what he wrote with the moved photo moved too");
  assert.equal(await P.typedSince("tg-9", 1), "old 5000\n");
  assert.deepEqual((await S.listSet("tg-9-s1", { previews: false })).photos.map((x) => x.caption), ["new"]);
  assert.deepEqual((await S.listSet("tg-9", { previews: false })).photos.map((x) => x.caption), ["old"]);
  assert.equal((await P.setShop("tg-9", "s1")).movedPhotos, 0, "the same shop again: nothing moves");
  // from one shop to another: never (that would mix the shops' photos)
  await S.addPhoto("tg-9-s1", { order: 3, base64: b64, caption: "s1's own" });
  assert.equal((await P.setShop("tg-9", "s2")).movedPhotos, 0);
  assert.equal((await S.listSet("tg-9-s1", { previews: false })).count, 2);
});

test("free area: the band between the top elements and the bottom row; an off-centre area when the free side is one side", () => {
  const W = 100;
  const H = 100;
  const grid = (fill) => {
    const m = new Uint8Array(W * H);
    for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) m[y * W + x] = fill(x, y) ? 1 : 0;
    return m;
  };
  // logo top-left (x 5-25, y 3-20), text bottom-left and a price tag bottom-right (y 82-95)
  const r = FA.bestRectangle(grid((x, y) => (x >= 5 && x <= 25 && y >= 3 && y <= 20) || (y >= 82 && y <= 95 && (x <= 30 || x >= 65))), W, H);
  assert.deepEqual(r, { x: 3, y: 21, w: 94, h: 61, centred: true }, "the full-width band, not a narrow box that is a little taller");
  // a text column over the whole left half: the free area is the right half
  const side = FA.bestRectangle(grid((x) => x < 50), W, H);
  assert.equal(side.centred, false);
  assert.ok(side.x >= 50 && side.w >= 40 && side.h >= 90, JSON.stringify(side));
  assert.equal(FA.bestRectangle(grid(() => true), W, H), null, "nothing free");
});

test("the post builder's switch: off for every shop until set, on and off per shop, from a chat; the brief follows", async () => {
  const off = await P.sessionView("tg-9");
  assert.equal(off.postBuilder, false);
  await assert.rejects(P.setChatPostBuilder("tg-91", true), (e) => /اختار المحل/.test(e.ar), "no active shop: an Arabic line");
  await P.setShop("tg-9", "s1");
  let v = await P.sessionView("tg-9");
  assert.deepEqual([v.postBuilder, /Post builder: off\. Design with design_post and design_template as before\./.test(v.brief), /post_new|Last post/.test(v.brief)], [false, true, false]);
  const on = await P.setChatPostBuilder("tg-9", true);
  assert.deepEqual([on.on, on.shop.id], [true, "s1"]);
  assert.match(on.ar, /^✅ «أحذية الهلالي» هسه يشتغل بالطريقة الجديدة/);
  v = await P.sessionView("tg-9");
  assert.equal(v.postBuilder, true);
  assert.match(v.brief, /Post builder: ON\. Build a product post with post_new and change it with post_edit/);
  assert.equal(P.builderOn(await P.getProfile("s2")), false, "another shop stays as it was");
  await P.setShop("tg-9", "s2");
  assert.equal((await P.sessionView("tg-9")).postBuilder, false);
  await P.setShop("tg-9", "s1");
  await P.setPostBuilder("s1", false).then(() => {});
  assert.match((await P.setChatPostBuilder("tg-9", false)).ar, /^✅ رجعت «أحذية الهلالي» للطريقة القديمة/);
  // «ابدأ من جديد»: the chat's last post is forgotten
  await P.setLastPost("tg-9", "tg-9-s1", { id: "p20261025-120000-abc123", version: 1, summary: "x" });
  assert.equal((await P.sessionView("tg-9")).lastPost.id, "p20261025-120000-abc123");
  await P.clearLastPost("tg-9-s1");
  assert.equal((await P.sessionView("tg-9")).lastPost, null);
});
