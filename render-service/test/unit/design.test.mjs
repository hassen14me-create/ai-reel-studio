import { test } from "node:test";
import assert from "node:assert/strict";
import { prepareHtml, validateDesign, SIZES } from "../../src/design.js";

const ok = { photoSet: "tg-1", photos: [1], size: "post", html: '<html><body><img src="photo-1.jpg"></body></html>' };

test("a design request is checked before anything renders", () => {
  assert.deepEqual(validateDesign(ok), { set: "tg-1", photos: [1], cutouts: [], size: "post", html: ok.html, colorMatch: true, shop: undefined, caption: undefined, template: null, slots: null, sourceText: undefined });
  // a design on a saved template: no html, no photos, at most one product; its size comes from the template
  const tpl = validateDesign({ shop: "s1", photoSet: "tg-1-s1", template: 2, cutouts: [3], slots: "السعر=7000", sourceText: "7000" });
  assert.deepEqual([tpl.template, tpl.slots, tpl.cutouts, tpl.html, tpl.size, tpl.sourceText], [2, "السعر=7000", [3], null, null, "7000"]);
  assert.throws(() => validateDesign({ shop: "s1", template: 2, html: "<p>x</p>" }), /has no html: its texts go in the template's slots/);
  assert.throws(() => validateDesign({ shop: "s1", photoSet: "tg-1", template: 2, photos: [1] }), /uses no photos/);
  assert.throws(() => validateDesign({ shop: "s1", photoSet: "tg-1", template: 2, cutouts: [1, 2] }), /one product/);
  assert.throws(() => validateDesign({ shop: "s1", template: "2" }), /template: the number/);
  assert.throws(() => validateDesign({ ...ok, slots: "السعر=1" }), /slots belong to a design on a saved template/);
  assert.equal(validateDesign({ ...ok, template: 0, slots: "" }).template, null, "template 0 = a free page");
  // the active shop (from the session) and the caption
  assert.deepEqual([validateDesign({ ...ok, shop: "s12", caption: "x" }).shop, validateDesign({ ...ok, shop: "none" }).shop, validateDesign({ ...ok, shop: "" }).shop], ["s12", "none", ""]);
  assert.throws(() => validateDesign({ ...ok, shop: "../s1" }), /shop: the active shop/);
  assert.throws(() => validateDesign({ ...ok, caption: 5 }), /caption/);
  assert.deepEqual(validateDesign({ size: "square", html: "<p>نص فقط</p>" }).photos, []);
  const bad = (patch) => () => validateDesign({ ...ok, ...patch });
  assert.throws(bad({ size: "a4" }), /size: "post" \(1080x1350\)/);
  assert.throws(bad({ html: "  " }), /html/);
  assert.throws(bad({ html: "x".repeat(200 * 1024 + 1) }), /200 KB/);
  assert.deepEqual(validateDesign({ ...ok, photos: [4, 10], html: '<img src="photo-10.jpg">' }).photos, [4, 10], "any photo number of the set (1-10)");
  assert.throws(bad({ photos: [11] }), /photos: .*1-10/);
  assert.throws(bad({ photos: [0] }), /photos/);
  assert.throws(bad({ photos: [1, 1] }), /photos/);
  assert.throws(bad({ photos: ["1"] }), /photos/);
  // cut-outs: listed in cutouts, used as cutout-N.png
  const cut = validateDesign({ photoSet: "tg-1", photos: [4], cutouts: [2], size: "post", html: '<img src="photo-4.jpg"><img src="cutout-2.png">' });
  assert.deepEqual([cut.photos, cut.cutouts], [[4], [2]]);
  assert.throws(bad({ html: '<img src="photo-1.jpg"><img src="cutout-2.png">' }), /uses cutout-2\.png but cutouts lists none/);
  assert.throws(bad({ cutouts: [2], html: '<img src="cutout-3.png">' }), /uses cutout-3\.png but cutouts lists 2/);
  assert.throws(() => validateDesign({ cutouts: [1], size: "post", html: '<img src="cutout-1.png">' }), /photoSet/);
  assert.throws(bad({ cutouts: [1, 1] }), /cutouts/);
  assert.throws(bad({ photoSet: "../x" }), /photoSet/);
  assert.throws(bad({ html: '<img src="photo-2.jpg">' }), /uses photo-2\.jpg but photos lists 1/);
  assert.throws(() => validateDesign({ size: "post", html: '<div style="background:url(photo-1.jpg)"></div>' }), /photos lists none/);
  assert.throws(bad({ url: "http://x" }), /unknown field "url"/);
  // the colour match is on unless switched off
  assert.equal(validateDesign({ ...ok, colorMatch: false }).colorMatch, false);
  assert.throws(bad({ colorMatch: "false" }), /colorMatch: true/);
  assert.deepEqual(SIZES, { post: [1080, 1350], story: [1080, 1920], square: [1080, 1080] });
});

test("the page gets the bundled font faces, the canvas size and right-to-left by default", () => {
  const p = prepareHtml("<html><head><title>x</title></head><body><h1>سلام</h1></body></html>", [1080, 1350]);
  assert.match(p, /^<!doctype html>\n<html dir="rtl" lang="ar"><head><meta charset="utf-8"><style data-service>/);
  assert.match(p, /@font-face\{font-family:"Readex Pro";src:url\("fonts\/ReadexPro-VF\.ttf"\);font-weight:200 700/);
  assert.match(p, /font-family:"Amiri";src:url\("fonts\/Amiri-Bold\.ttf"\);font-weight:700/);
  assert.match(p, /width:1080px;height:1350px;overflow:hidden/);
  // the page's own direction and language are kept
  assert.match(prepareHtml('<html dir="ltr" lang="en"><body>Hi</body></html>', [1080, 1080]), /<html dir="ltr" lang="en"><head>/);
  // a fragment is wrapped into a page
  assert.match(prepareHtml("<h1>عنوان</h1>", [1080, 1920]), /<html dir="rtl" lang="ar"><head><meta charset="utf-8"><style data-service>.*<\/style><\/head><body><h1>عنوان<\/h1><\/body><\/html>$/s);
  // a doctype is not doubled
  assert.equal((prepareHtml("<!DOCTYPE html><html><body>x</body></html>", [1080, 1080]).match(/<!doctype/gi) || []).length, 1);
});
