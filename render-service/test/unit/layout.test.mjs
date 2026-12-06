// Placement: pieces in their spots never touch the product's shape or each other; the product stays big; crowded
// posts shrink pieces in priority order; impossible ones get an Arabic line with a spot that works; edits keep the
// product where it is.
import { test } from "node:test";
import assert from "node:assert/strict";
import { brandOf } from "../../src/pieces/brand.js";
import { checkPieceLayer, SPOTS } from "../../src/pieces/catalog.js";
import { contentBox, fitProduct, layout, MIN_PRODUCT, overlaps, productTouches, sideOf } from "../../src/pieces/layout.js";
import { drawPiece } from "../../src/pieces/render.js";

const brand = brandOf({ brand: { currency: "د.ع", thousands: true } });
let n = 0;
const draw = (l) => drawPiece(l, brand, { uid: (p) => `${p}${++n}`, side: sideOf(l.spot), logo: { w: 553, h: 607 } });
const CANVAS = { post: { w: 1080, h: 1350 }, square: { w: 1080, h: 1080 }, story: { w: 1080, h: 1920 } };

/** a product shape on a grid: fn(x, y) in 0..1 -> opaque? */
function mask(aspect, fn, cols = 64) {
  const rows = Math.round(cols / aspect);
  const cells = new Uint8Array(cols * rows);
  for (let y = 0; y < rows; y++) for (let x = 0; x < cols; x++) cells[y * cols + x] = fn((x + 0.5) / cols, (y + 0.5) / rows) ? 1 : 0;
  return { cols, rows, cells, aspect };
}
const SHAPES = {
  coat: mask(0.75, (x, y) => (y < 0.18 ? Math.abs(x - 0.5) < 0.14 : Math.abs(x - 0.5) < (y < 0.6 ? 0.48 : 0.3))),
  shoes: mask(1.8, (x, y) => (x - 0.5) ** 2 / 0.22 + (y - 0.55) ** 2 / 0.15 < 1),
  round: mask(1, (x, y) => (x - 0.5) ** 2 + (y - 0.5) ** 2 < 0.24),
  // an L: the top-right quarter of its box is empty
  ell: mask(1, (x, y) => !(x > 0.55 && y < 0.45)),
};

function check(res, layers, canvas, frame, m) {
  const C = contentBox(canvas, frame);
  const p = res.product;
  // never cropped (Hassan, 2026-10-26): the whole product is inside the content box, so inside the canvas, in every size
  assert.ok(p.y >= C.y - 1 && p.y + p.h <= C.y + C.h + 1, `the product stays in the content box's height ${JSON.stringify(p)}`);
  assert.ok(p.x >= C.x - 1 && p.x + p.w <= C.x + C.w + 1, `the product stays in the content box's width ${JSON.stringify(p)}`);
  for (const l of layers) assert.equal(productTouches(p, m, [res.placed[l.id]]), false, `${l.id} at ${l.spot} touches the product`);
  for (let i = 0; i < layers.length; i++) for (let j = i + 1; j < layers.length; j++) assert.equal(overlaps(res.placed[layers[i].id], res.placed[layers[j].id]), false, `${layers[i].id} and ${layers[j].id} overlap`);
  assert.ok(res.scale >= MIN_PRODUCT, `product scale ${res.scale}`);
}

test("every spot, every canvas, every shape: no piece on the product, no two pieces on each other", () => {
  for (const [cname, canvas] of Object.entries(CANVAS)) {
    for (const [sname, m] of Object.entries(SHAPES)) {
      for (const spot of SPOTS) {
        const layers = [checkPieceLayer({ id: "price", piece: "price.tag", spot, value: "12500" })];
        let res;
        try {
          res = layout({ canvas, frame: "frame.thin", layers, draw, mask: m });
        } catch (e) {
          // a price is never smaller than m: beside the product's widest part (a middle spot) a wide tag may not fit;
          // then the refusal names a spot on the same side that does
          assert.ok(spot.startsWith("middle") && e.ar, `${cname} ${sname} ${spot}: ${e.message}`);
          assert.match(e.ar, new RegExp(`يصير أحطه ب«(جوه|فوك) ${spot.endsWith("right") ? "يمين" : "يسار"}»`), e.ar);
          continue;
        }
        check(res, layers, canvas, "frame.thin", m);
      }
      // a full post: logo, badge, price and size around the product
      const layers = [
        checkPieceLayer({ id: "logo", piece: "logo", spot: "top-right" }),
        checkPieceLayer({ id: "badge", piece: "badge.new", spot: "top-left" }),
        checkPieceLayer({ id: "price", piece: "price.tag", spot: "bottom-right", size: "l", value: "7000" }),
        checkPieceLayer({ id: "size", piece: "size.box", spot: "bottom-left", label: "العمر", value: "1-3 سنة" }),
      ];
      const res = layout({ canvas, frame: null, layers, draw, mask: m });
      check(res, layers, canvas, null, m);
      // keeping room for «كبر» costs the product 0-13% here (2026-10-24 measure: a crowded square post 0.725 -> 0.65)
      assert.ok(res.scale >= 0.6, `${cname} ${sname}: the product keeps most of its size (${res.scale})`);
    }
  }
});

test("two pieces in one spot stack: top spots downwards, bottom spots upwards", () => {
  const layers = [checkPieceLayer({ id: "price", piece: "price.plaque", spot: "bottom-left", value: "7000" }), checkPieceLayer({ id: "size", piece: "size.box", spot: "bottom-left", label: "العمر", value: "1-3 سنة" })];
  const res = layout({ canvas: CANVAS.post, layers, draw, mask: SHAPES.coat });
  check(res, layers, CANVAS.post, null, SHAPES.coat);
  const [p, s] = [res.placed.price, res.placed.size];
  assert.ok(p.y + p.h <= s.y, "the first listed sits nearest the edge... upwards: price below size");
  assert.equal(p.x, s.x, "both on the left edge");
  const top = layout({ canvas: CANVAS.post, layers: layers.map((l) => ({ ...l, spot: "top-left" })), draw, mask: SHAPES.coat });
  assert.ok(top.placed.price.y + top.placed.price.h <= top.placed.size.y, "downwards from the top: price above size");
});

test("the product's real shape counts, not its box: a badge can sit in the L's empty corner at full size", () => {
  const layers = [checkPieceLayer({ id: "badge", piece: "badge.new", spot: "top-right" })];
  const res = layout({ canvas: CANVAS.square, layers, draw, mask: SHAPES.ell });
  assert.equal(res.scale, 1);
  assert.ok(overlaps(res.product, res.placed.badge), "the badge is inside the product's box ...");
  assert.equal(productTouches(res.product, SHAPES.ell, [res.placed.badge]), false, "... but not on the product");
});

test("a crowded post shrinks pieces, badge first, and stays valid", () => {
  const layers = [
    checkPieceLayer({ id: "badge", piece: "badge.custom", spot: "middle-left", size: "xl", text: "تشكيلة الشتاء" }),
    checkPieceLayer({ id: "size", piece: "size.box", spot: "middle-right", size: "xl", label: "المقاسات", value: "S - XL" }),
    checkPieceLayer({ id: "price", piece: "price.seal", spot: "bottom-center", size: "xl", value: "12500" }),
  ];
  const res = layout({ canvas: CANVAS.square, layers, draw, mask: SHAPES.round });
  check(res, layers, CANVAS.square, null, SHAPES.round);
  assert.ok(res.shrunk.length > 0, "something was shrunk");
  assert.equal(res.shrunk[0].id, "badge", `the badge gives way first (${JSON.stringify(res.shrunk)})`);
});

test("impossible: an Arabic line naming the piece and a spot where it fits", () => {
  // a product that fills its whole box: nothing may sit in its way, and the middle of a story's edge is in its way
  const full = mask(0.9, () => true);
  const layers = [checkPieceLayer({ id: "price", piece: "price.plaque", spot: "middle-left", value: "12500" }), checkPieceLayer({ id: "size", piece: "size.box", spot: "middle-right", label: "العمر", value: "1-3 سنة" })];
  const err = (() => {
    try {
      layout({ canvas: CANVAS.square, layers, draw, mask: full });
    } catch (e) {
      return e;
    }
    return null;
  })();
  assert.ok(err?.ar, "refused");
  assert.match(err.ar, /^⚠️ .+ ب«بالنص (يمين|يسار)» يغطي المنتج حتى بأصغر حجم\. يصير أحطه ب«.+»\.$/);
  assert.doesNotMatch(err.ar, /[A-Za-z]/, "Arabic only");
});

test("room to grow (Hassan, 2026-10-24): after the first layout, «كبر» works one size up without moving the product", () => {
  let grew = 0;
  let cases = 0;
  for (const [cname, canvas] of Object.entries(CANVAS)) {
    for (const [sname, m] of Object.entries(SHAPES)) {
      for (const spot of ["bottom-right", "bottom-left", "top-right", "bottom-center"]) {
        const layers = [checkPieceLayer({ id: "price", piece: "price.tag", spot, size: "m", value: "7000" }), checkPieceLayer({ id: "badge", piece: "badge.new", spot: "top-left" })];
        const first = layout({ canvas, layers, draw, mask: m });
        const up = layout({ canvas, layers: [{ ...layers[0], size: "l" }, layers[1]], draw, mask: m, locked: first.product });
        assert.deepEqual(up.product, first.product, "the product didn't move");
        assert.equal(productTouches(first.product, m, [up.placed.price]), false);
        cases++;
        if (up.sizes.price === "l") grew++;
        else assert.equal(first.room, "none", `${cname} ${sname} ${spot}: no room was kept, so it can't grow`);
      }
    }
  }
  assert.ok(grew / cases >= 0.9, `«كبر السعر» worked in ${grew} of ${cases} layouts`);
});

test("edits keep the product where it is: a bigger price grows only as far as it fits", () => {
  const layers = [checkPieceLayer({ id: "price", piece: "price.tag", spot: "bottom-right", size: "m", value: "7000" })];
  const first = layout({ canvas: CANVAS.post, layers, draw, mask: SHAPES.coat });
  assert.ok(["all", "price"].includes(first.room), `room kept: ${first.room}`);
  const up = layout({ canvas: CANVAS.post, layers: [{ ...layers[0], size: "l" }], draw, mask: SHAPES.coat, locked: first.product });
  assert.deepEqual(up.product, first.product, "the product didn't move");
  assert.equal(up.sizes.price, "l", "one size up fits in the room kept");
  assert.equal(productTouches(first.product, SHAPES.coat, [up.placed.price]), false);
  // a smaller product (e.g. after «صغر المنتج») leaves more room: the price can grow further, still clear of it
  const p = first.product;
  const roomy = { x: p.x + Math.round(p.w * 0.1), y: p.y, w: Math.round(p.w * 0.8), h: Math.round(p.h * 0.8) };
  const bigger = layout({ canvas: CANVAS.post, layers: [{ ...layers[0], size: "xl" }], draw, mask: SHAPES.coat, locked: roomy });
  assert.deepEqual(bigger.product, roomy);
  assert.ok(["l", "xl"].includes(bigger.sizes.price), `grew (${bigger.sizes.price})`);
  assert.equal(productTouches(roomy, SHAPES.coat, [bigger.placed.price]), false);
  // a piece moved right into the product's way, with the product locked: refused (or shrunk to fit)
  const box = { ...first.product, y: first.product.y + 200 };
  const err = (() => {
    try {
      return layout({ canvas: CANVAS.post, layers: [{ ...layers[0], spot: "bottom-center", size: "xl" }], draw, mask: mask(0.75, () => true), locked: box });
    } catch (e) {
      return e;
    }
  })();
  assert.ok(err.ar ? /يغطي المنتج/.test(err.ar) : !productTouches(box, mask(0.75, () => true), [err.placed.price]));
});

test("fitProduct: the largest box of the product's aspect, centred when nothing is in the way", () => {
  const C = contentBox(CANVAS.post, null);
  const f = fitProduct(C, SHAPES.shoes, []);
  assert.equal(f.scale, 1);
  assert.equal(f.box.w, C.w);
  assert.ok(Math.abs(f.box.y + f.box.h / 2 - (C.y + C.h / 2)) <= 1);
  assert.deepEqual(["top-right", "middle-left", "bottom-center"].map(sideOf), ["right", "left", "center"]);
});

test("never crop the product (Hassan, 2026-10-26): wide, tall and sleeved shapes stay whole inside every canvas, stories too, as big as that allows", () => {
  // a jacket with sleeves out to the very edge of its cut-out: any cropping would cut a sleeve tip
  const sleeves = mask(1.5, (x, y) => (y < 0.2 ? Math.abs(x - 0.5) < 0.18 : y < 0.6 ? true : Math.abs(x - 0.5) < 0.3));
  for (const [cname, canvas] of Object.entries(CANVAS)) {
    for (const frame of [null, "frame.thin", "frame.double"]) {
      for (const [sname, m] of [...Object.entries(SHAPES), ["sleeves", sleeves], ["flat", mask(3, () => true)], ["tall", mask(0.3, () => true)]]) {
        const C = contentBox(canvas, frame);
        const bare = layout({ canvas, frame, layers: [], draw, mask: m });
        const p = bare.product;
        assert.ok(p.x >= C.x && p.x + p.w <= C.x + C.w && p.y >= C.y && p.y + p.h <= C.y + C.h, `${cname} ${sname} ${frame}: the whole product is inside ${JSON.stringify(p)}`);
        assert.ok(p.x >= 0 && p.y >= 0 && p.x + p.w <= canvas.w && p.y + p.h <= canvas.h, "and inside the canvas");
        assert.ok(Math.abs(p.w / p.h - m.aspect) < 0.02, `${cname} ${sname}: the shape's proportions are kept (${p.w / p.h} vs ${m.aspect})`);
        // as big as that allows: it touches the content box on width or on height
        assert.ok(p.w >= C.w - 2 || p.h >= C.h - 2, `${cname} ${sname} ${frame}: scaled up as far as the box allows (${p.w}x${p.h} in ${C.w}x${C.h})`);
        assert.equal(bare.scale, 1);
      }
    }
  }
});

test("a story: a wide product is centred between the top and bottom pieces, whole inside the content box", () => {
  const wide = mask(1.36, (x, y) => (x - 0.5) ** 2 / 0.25 + (y - 0.5) ** 2 / 0.25 < 1);
  const canvas = CANVAS.story;
  const layers = [
    checkPieceLayer({ id: "logo", piece: "logo", spot: "top-center", size: "l" }),
    checkPieceLayer({ id: "price", piece: "price.seal", spot: "bottom-right", size: "l", value: "9500" }),
    checkPieceLayer({ id: "size", piece: "size.box", spot: "bottom-left", size: "l", label: "العمر", value: "4-6 سنوات" }),
  ];
  const res = layout({ canvas, frame: "frame.double", layers, draw, mask: wide });
  check(res, layers, canvas, "frame.double", wide);
  const C = contentBox(canvas, "frame.double");
  assert.ok(res.product.w <= C.w, "never wider than the content box: no sleeve is cut off");
  const gapTop = res.product.y - (res.placed.logo.y + res.placed.logo.h);
  const gapBottom = Math.min(res.placed.price.y, res.placed.size.y) - (res.product.y + res.product.h);
  assert.ok(Math.abs(gapTop - gapBottom) < C.h * 0.1, `centred between the logo and the bottom pieces (gaps ${gapTop} and ${gapBottom})`);
  // in a post (not a story) the same product stays inside the content box
  const post = layout({ canvas: CANVAS.post, layers: [layers[1]], draw, mask: wide });
  check(post, [layers[1]], CANVAS.post, null, wide);
});

test("a price never shrinks below m, even in a crowded post", () => {
  const layers = [
    checkPieceLayer({ id: "price", piece: "price.seal", spot: "middle-right", size: "m", value: "125000" }),
    checkPieceLayer({ id: "badge", piece: "badge.custom", spot: "middle-left", size: "xl", text: "تشكيلة الشتاء" }),
  ];
  let res;
  try {
    res = layout({ canvas: CANVAS.square, layers, draw, mask: SHAPES.round });
  } catch (e) {
    res = e;
  }
  if (res.ar) assert.match(res.ar, /يغطي المنتج/);
  else {
    assert.ok(["m", "l", "xl"].includes(res.sizes.price), `price ${res.sizes.price}`);
    assert.ok(!res.shrunk.some((s) => s.id === "price" && s.to === "s"));
  }
});

test("a piece never covers what is printed on an uploaded background; a kept product can't move onto it", () => {
  const print = [{ x: 640, y: 880, w: 392, h: 152 }]; // a printed tag at the square's bottom right
  const price = checkPieceLayer({ id: "price", piece: "price.tag", spot: "bottom-right", size: "m", value: "7000" });
  const res = (() => {
    try {
      return layout({ canvas: CANVAS.square, layers: [price], draw, mask: SHAPES.shoes, obstacles: print });
    } catch (e) {
      return e;
    }
  })();
  if (res.ar) assert.match(res.ar, /يغطي (المنتج|شي مرسوم بالخلفية)/);
  else {
    assert.equal(overlaps(res.placed.price, print[0], 12), false, "the price stays off the print");
    assert.equal(productTouches(res.product, SHAPES.shoes, print), false, "so does the product");
  }
  // a spot clear of the print works as before
  const ok = layout({ canvas: CANVAS.square, layers: [{ ...price, spot: "top-left" }], draw, mask: SHAPES.shoes, obstacles: print });
  assert.equal(overlaps(ok.placed.price, print[0], 12), false);
  // edits: the product stays where it was; a print behind it refuses the edit with an Arabic line
  const kept = layout({ canvas: CANVAS.square, layers: [], draw, mask: SHAPES.round }).product;
  const err = (() => {
    try {
      return layout({ canvas: CANVAS.square, layers: [], draw, mask: SHAPES.round, locked: kept, obstacles: [{ x: kept.x + 100, y: kept.y + 100, w: 200, h: 200 }] });
    } catch (e) {
      return e;
    }
  })();
  assert.match(err.ar ?? "", /^⚠️ هذي الخلفية بيها شي مرسوم ورا المنتج/);
});
