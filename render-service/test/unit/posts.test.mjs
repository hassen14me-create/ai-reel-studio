// Layered posts: the pure parts. Spot steps, the product kept inside the content box, numbers as Hassan typed them
// (٧٥٠٠ = 7500 = 7,500, whole numbers only), the shop's default size box, the catalogue the agent reads.
import { test, before } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { brandOf, sizeDefaults } from "../../src/pieces/brand.js";
import { checkPieceLayer } from "../../src/pieces/catalog.js";
import { contentBox } from "../../src/pieces/layout.js";
import { checkDigitsTyped, sameNumberForm } from "../../src/slots.js";

process.env.DATA_DIR = fs.mkdtempSync(path.join(os.tmpdir(), "posts-"));
let P;
before(async () => {
  P = await import("../../src/posts.js");
});

test("one step along the 3 x 3 grid of spots, skipping spots a piece can't use, null past the edge", () => {
  assert.equal(P.stepSpot("top-left", "right"), "top-center");
  assert.equal(P.stepSpot("top-center", "right"), "top-right");
  assert.equal(P.stepSpot("top-right", "right"), null);
  assert.equal(P.stepSpot("top-left", "down"), "middle-left");
  assert.equal(P.stepSpot("middle-left", "down"), "bottom-left");
  assert.equal(P.stepSpot("bottom-left", "down"), null);
  assert.equal(P.stepSpot("top-center", "down"), "bottom-center", "there is no middle-center: skipped");
  assert.equal(P.stepSpot("top-left", "down", ["top-left", "bottom-left"]), "bottom-left", "a piece with fewer spots skips the others");
  assert.throws(() => P.stepSpot("top-left", "sideways"), /up, down, left or right/);
});

test("fitInside: the product box shrinks about its centre until the whole of it is inside the content box (stories too)", () => {
  for (const [w, h] of [[1080, 1350], [1080, 1080], [1080, 1920]]) {
    const C = contentBox({ w, h }, null);
    const fits = { x: C.x + 10, y: C.y + 10, w: 400, h: 500 };
    assert.equal(P.fitInside(fits, C), fits, "a box that fits is returned as it is");
    const wide = { x: -80, y: C.y + 100, w: w + 160, h: 600 }; // past both edges: a sleeve would be cut off
    const f = P.fitInside(wide, C);
    assert.ok(f.x >= C.x && f.x + f.w <= C.x + C.w && f.y >= C.y && f.y + f.h <= C.y + C.h, `${w}x${h}: ${JSON.stringify(f)} is inside ${JSON.stringify(C)}`);
    assert.ok(Math.abs(f.w / f.h - wide.w / wide.h) < 0.01, "same proportions");
  }
});

test("numbers as Hassan typed them: ٧٥٠٠, 7500 and 7,500 are one number; a whole number, never a part of one", () => {
  assert.equal(sameNumberForm("٧٥٠٠"), "7500");
  assert.equal(sameNumberForm("7,500"), "7500");
  assert.equal(sameNumberForm("۷٬۵۰۰"), "7500");
  const typed = "السعر ٧٥٠٠ د.ع والعمر 1-3 سنة وخصم 20";
  const ok = (v) => checkDigitsTyped(v, typed, [], "price", { sameNumber: true });
  for (const v of ["7500", "7,500", "٧٥٠٠", "20", "1-3", "1", "3"]) ok(v);
  for (const v of ["9000", "500", "750", "2", "13"]) assert.throws(() => ok(v), /is not a number Hassan typed/, v);
  // without sameNumber (designs on templates) the digits stay exactly as typed
  assert.throws(() => checkDigitsTyped("7500", typed, [], "slot"), /"7500"/);
});

test("the shop's size box defaults: label and sizes from the brand, checked", () => {
  const b = brandOf({ brand: { sizeLabel: "المقاس", sizes: ["S", "M", "L", "XL"] } });
  assert.deepEqual(sizeDefaults(b), { label: "المقاس", value: "S/M/L/XL" });
  assert.deepEqual(sizeDefaults(brandOf({})), { label: null, value: null });
  assert.throws(() => brandOf({ brand: { sizeLabel: "الحجم" } }), /sizeLabel/);
  assert.throws(() => brandOf({ brand: { sizes: ["S", "M", 4] } }), /sizes/);
  assert.throws(() => brandOf({ brand: { sizes: ["S", "M", "L", "XL", "XXL", "3XL", "4XL"] } }), /at most 16 characters/);
  // the piece check still wants a label and a value: the post fills them from the brand
  assert.throws(() => checkPieceLayer({ piece: "size.box", spot: "bottom-left" }), /label/);
  assert.equal(checkPieceLayer({ piece: "size.box", spot: "bottom-left", label: "المقاس", value: "S/M/L/XL" }).value, "S/M/L/XL");
});

test("the catalogue for the agent: pieces with Arabic names, spots in Hassan's words, layers and actions", () => {
  const c = P.catalogView();
  assert.ok(c.pieces["price.tag"].ar && c.pieces["price.tag"].sizes.join() === "m,l,xl", "a price is never smaller than m");
  assert.equal(c.spots["top-right"], "فوك يمين");
  assert.ok(c.layers.includes("product") && c.actions.includes("undo"));
  assert.ok(P.BACKGROUNDS.length === 4 && P.FRAMES.length === 3);
});

test("post ids and summaries", () => {
  const id = P.newPostId();
  assert.match(id, P.POST_ID);
  assert.throws(() => P.postDir("../x"), /a post id like/);
  const s = P.summaryOf({ size: "story", layers: [{ id: "price", piece: "price.tag", spot: "bottom-right", size: "l", value: "7500" }], background: { id: "bg.navy" }, frame: null });
  assert.equal(s, "story; price price.tag bottom-right l (7500); background bg.navy; frame none");
});

test("«ستوري» in Hassan's message makes a story; other words don't", () => {
  for (const t of ["سوي ستوري", "ستوري للجاكيت", "make a story of it", "STORY please", "سوي ستورى"]) assert.equal(P.wantsStory(t), true, t);
  for (const t of ["سوي بوست", "history of the jacket", "storyboard", "", undefined]) assert.equal(P.wantsStory(t), false, String(t));
});

test("the default background: the shop's newest saved one, navy when it has none", () => {
  assert.deepEqual(P.defaultBackground({}), { id: "bg.navy" });
  assert.deepEqual(P.defaultBackground({ backgrounds: [] }), { id: "bg.navy" });
  assert.deepEqual(P.defaultBackground({ backgrounds: [{ name: "قديمة", addedAt: "2026-10-01T00:00:00Z" }, { name: "جديدة", addedAt: "2026-10-20T00:00:00Z" }, { name: "وسط", addedAt: "2026-10-10T00:00:00Z" }] }), { saved: "جديدة" });
});

test("what n8n sends is cleaned: empty and null fields dropped, also inside the pieces", async () => {
  const { clean } = await import("../../src/post-routes.js");
  assert.deepEqual(clean({ chat: "tg-1", background: "", frame: null, pieces: [{ piece: "price.tag", spot: "bottom-right", style: "", value: "7500", label: "" }], caption: "x" }), { chat: "tg-1", pieces: [{ piece: "price.tag", spot: "bottom-right", value: "7500" }], caption: "x" });
  assert.deepEqual(clean({ action: "undo", layer: "", canvas: "" }), { action: "undo" });
});
