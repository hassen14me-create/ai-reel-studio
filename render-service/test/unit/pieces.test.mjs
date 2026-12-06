// Post pieces: the catalogue's checks, the brand, prices as shown, and every piece drawn at every size.
import { test } from "node:test";
import assert from "node:assert/strict";
import { brandOf, DEFAULT_BRAND, showDigits, showPrice } from "../../src/pieces/brand.js";
import { CATALOG, checkPieceLayer, sizesOf } from "../../src/pieces/catalog.js";
import { drawPiece, METAL_ROOM } from "../../src/pieces/render.js";
import { frameSvg } from "../../src/pieces/page.js";

const brand = brandOf({ brand: { currency: "د.ع", thousands: true } });
let n = 0;
const ctx = (side = "right") => ({ uid: (p) => `${p}${++n}`, side, logo: { w: 553, h: 607 } });
const values = { "price.tag": { value: "7000" }, "price.plaque": { value: "12500" }, "price.seal": { value: "٧٥٠٠" }, "size.box": { label: "العمر", value: "1-3 سنة" }, "badge.discount": { value: "20" }, "badge.custom": { text: "تشكيلة الشتاء" } };

test("prices as shown: thousands separators and the currency are display only", () => {
  assert.deepEqual(showPrice("7000", brand), { number: "7,000", currency: "د.ع" });
  assert.equal(showPrice("1500000", brand).number, "1,500,000");
  assert.equal(showPrice("٧٥٠٠", brand).number, "٧٬٥٠٠", "Arabic-Indic digits keep their own separator");
  assert.equal(showPrice("7,000", brand).number, "7,000", "already grouped: as typed");
  assert.equal(showPrice("750", brand).number, "750");
  assert.equal(showPrice("7.5", brand).number, "7.5");
  assert.deepEqual(showPrice("7000", brandOf({})), { number: "7000", currency: "" }, "a shop without these settings: exactly as typed");
});

test("the brand: saved values over the defaults, checked; an unknown font falls back to Readex Pro", () => {
  assert.equal(brandOf({}).navy, DEFAULT_BRAND.navy);
  assert.equal(brandOf({ brand: { navy: "#101010" } }).navy, "#101010");
  assert.equal(brandOf({ brand: { fonts: { arabic: "No Such Font" } } }).fonts.arabic, "Readex Pro");
  assert.throws(() => brandOf({ brand: { navy: "navy" } }), /brand navy/);
  assert.throws(() => brandOf({ brand: { metal: ["#000000"] } }), /5 colours/);
  assert.throws(() => brandOf({ brand: { currency: "a very long label" } }), /currency/);
});

test("a piece layer is checked: catalogue ids, spots, sizes, styles and fields", () => {
  assert.deepEqual(checkPieceLayer({ piece: "price.tag", value: " 7000 " }), { id: "price", piece: "price.tag", spot: "top-right", size: "m", value: "7000" });
  assert.deepEqual(checkPieceLayer({ piece: "badge.new", spot: "top-left", style: "ribbon" }), { id: "badge", piece: "badge.new", spot: "top-left", size: "m", style: "ribbon" });
  assert.throws(() => checkPieceLayer({ piece: "price.diamond", value: "1" }), /piece "price.diamond"/);
  assert.throws(() => checkPieceLayer({ piece: "bg.navy" }), /piece "bg.navy"/, "backgrounds are not piece layers");
  assert.throws(() => checkPieceLayer({ piece: "price.tag" }), /value is missing/);
  assert.throws(() => checkPieceLayer({ piece: "price.tag", value: "1", size: "xxl" }), /size m, l, xl/);
  assert.throws(() => checkPieceLayer({ piece: "price.seal", value: "1", size: "s" }), /size m, l, xl/, "a price is never smaller than m");
  assert.equal(checkPieceLayer({ piece: "badge.new", size: "s" }).size, "s");
  assert.throws(() => checkPieceLayer({ piece: "price.tag", value: "1", spot: "center" }), /spot/);
  assert.throws(() => checkPieceLayer({ piece: "badge.new", spot: "bottom-left", style: "ribbon" }), /ribbon\): spot top-right, top-left/);
  assert.throws(() => checkPieceLayer({ piece: "logo", spot: "middle-right" }), /spot/, "the logo goes in a corner or top/bottom centre");
  assert.throws(() => checkPieceLayer({ piece: "size.box", label: "اللون", value: "x" }), /label العمر/);
  assert.throws(() => checkPieceLayer({ piece: "badge.custom", text: "نص طويل جدا أكثر من ثمانية عشر حرف" }), /18 characters/);
});

test("every piece draws at every size: exact boxes that grow with the size, gold text with room for dots and maddas", () => {
  for (const [piece, c] of Object.entries(CATALOG)) {
    if (["frame", "background"].includes(c.kind)) continue;
    for (const style of c.styles ?? [undefined]) {
      let last = 0;
      for (const size of sizesOf(piece)) {
        const spot = style === "ribbon" ? "top-right" : "bottom-left";
        const layer = checkPieceLayer({ piece, size, spot, ...(style ? { style } : {}), ...(values[piece] ?? {}) });
        const d = drawPiece(layer, brand, ctx(spot.endsWith("right") ? "right" : "left"));
        assert.ok(d.w > 20 && d.h > 20 && Number.isInteger(d.w) && Number.isInteger(d.h), `${piece} ${style} ${size}: ${d.w}x${d.h}`);
        assert.doesNotMatch(d.html, /undefined|NaN/, `${piece} ${style} ${size}`);
        assert.ok(d.w * d.h > last, `${piece} ${style}: ${size} is bigger than the size before`);
        last = d.w * d.h;
        if (/background-clip:text/.test(d.html)) assert.ok(d.html.includes(METAL_ROOM), `${piece}: gold text paints past the line`);
      }
    }
  }
});

test("texts stay one run (a flex box would drop the space between a number and a word) with digits isolated", () => {
  const size = drawPiece(checkPieceLayer({ piece: "size.box", label: "العمر", value: "1-3 سنة" }), brand, ctx()).html;
  assert.match(size, /<span[^>]*><bdi dir="ltr">1-3<\/bdi> سنة<\/span>/);
  const ribbon = drawPiece(checkPieceLayer({ piece: "badge.discount", value: "20", style: "ribbon", spot: "top-right" }), brand, ctx()).html;
  assert.match(ribbon, /<span[^>]*>خصم <bdi dir="ltr">20<\/bdi>٪<\/span>/);
  const tag = drawPiece(checkPieceLayer({ piece: "price.tag", value: "7000" }), brand, ctx()).html;
  assert.match(tag, /<bdi dir="ltr">7,000<\/bdi><\/span><span[^>]*>د\.ع<\/span>/, "the number first (right), the currency after it (left)");
  const box = /<svg width="([\d.]+)" height="([\d.]+)" viewBox="0 0 ([\d.]+) ([\d.]+)"/.exec(tag);
  assert.ok(box && box[1] === box[3] && box[2] === box[4], "the cord is drawn inside the tag's own box (so inside the frame and the canvas)");
  assert.match(drawPiece(checkPieceLayer({ piece: "price.tag", value: "7000", spot: "bottom-left" }), brand, ctx("left")).html, /transform:scaleX\(-1\)/, "on the left the tag hangs the other way");
  assert.throws(() => drawPiece(checkPieceLayer({ piece: "logo" }), brand, { uid: (p) => p, side: "right", logo: null }), /no logo/);
});

test("western digits (Hassan, 2026-10-24): every number in 0-9 and prices with commas, whatever digits he typed", () => {
  const w = brandOf({ brand: { currency: "د.ع", thousands: true, digits: "western" } });
  for (const typed of ["7500", "٧٥٠٠", "٧٬٥٠٠", "7,500", "۷۵۰۰"]) assert.equal(showPrice(typed, w).number, "7,500", typed);
  assert.equal(showPrice("١٢٥٠٠٠٠", w).number, "1,250,000");
  assert.equal(showPrice("750", w).number, "750");
  assert.equal(showDigits("١-٣ سنة", w), "1-3 سنة");
  assert.equal(showDigits("١-٣ سنة", brandOf({})), "١-٣ سنة", "as typed for a brand without it");
  assert.match(drawPiece(checkPieceLayer({ piece: "badge.discount", value: "٣٠" }), w, ctx()).html, /خصم <bdi dir="ltr">30<\/bdi>٪/);
  assert.match(drawPiece(checkPieceLayer({ piece: "size.box", label: "العمر", value: "٤-٦ سنوات" }), w, ctx()).html, /<bdi dir="ltr">4-6<\/bdi> سنوات/);
  assert.match(drawPiece(checkPieceLayer({ piece: "price.tag", value: "٧٥٠٠" }), w, ctx()).html, /<bdi dir="ltr">7,500<\/bdi>/);
  assert.throws(() => brandOf({ brand: { digits: "roman" } }), /brand digits/);
});

test("frame corners come in diagonal pairs: a pair any piece touches is left out whole, never one bracket alone", () => {
  const canvas = { w: 1080, h: 1080 };
  const count = (svg) => (svg.match(/<path /g) || []).length;
  assert.equal(count(frameSvg("frame.corners", brand, canvas, [])), 4);
  const tag = { x: 700, y: 900, w: 340, h: 150 }; // touches the bottom-right bracket
  const one = frameSvg("frame.corners", brand, canvas, [tag]);
  assert.equal(count(one), 2, "its pair (top-left) goes too");
  assert.match(one, /M930,30 H1050 V150/, "top-right stays");
  assert.match(one, /M150,1050 H30 V930/, "bottom-left stays");
  assert.equal(count(frameSvg("frame.corners", brand, canvas, [tag, { x: 860, y: 0, w: 220, h: 220 }])), 0, "both pairs touched: none");
  assert.match(frameSvg("frame.thin", brand, canvas, [tag]), /<rect x="30"/, "other frames are whole lines");
});
