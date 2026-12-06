// Template slots: placement words -> exact boxes (never touching an element or another slot), text sized to fit,
// numbers kept in reading order, and every number exactly as Hassan typed it.
import { test } from "node:test";
import assert from "node:assert/strict";
import { checkDigitsTyped, fitText, parsePlace, parseSlotValues, placeSlots, slotHtml, templatePage } from "../../src/slots.js";

// a 1080 square: a logo top-left, an empty price tag bottom-right (a frame), a text bottom-left
const canvas = { width: 1080, height: 1080 };
const elements = [
  { n: 1, kind: "element", box: { x: 55, y: 30, w: 236, h: 248 }, color: "#d6bd98" },
  { n: 2, kind: "frame", box: { x: 700, y: 869, w: 340, h: 170 }, inside: { x: 738, y: 899, w: 211, h: 105 }, color: "#b3a793" },
  { n: 3, kind: "element", box: { x: 110, y: 900, w: 220, h: 70 }, color: "#cab58d" },
];
const inside = (a, b) => a.x >= b.x && a.y >= b.y && a.x + a.w <= b.x + b.w && a.y + a.h <= b.y + b.h;
const touches = (a, b, gap) => a.x < b.x + b.w + gap && b.x < a.x + a.w + gap && a.y < b.y + b.h + gap && b.y < a.y + a.h + gap;

test("places are words, never pixels", () => {
  assert.deepEqual(parsePlace("inside 2"), { kind: "inside", ref: 2, size: null });
  assert.deepEqual(parsePlace(" Above element 2 large"), { kind: "above", ref: 2, size: "large" });
  assert.deepEqual(parsePlace("left of 3"), { kind: "left", ref: 3, size: null });
  assert.deepEqual(parsePlace("corner bottom-left small"), { kind: "corner", corner: "bottom-left", size: "small" });
  assert.throws(() => parsePlace("x 700 y 900"), /inside N, above N/);
  assert.throws(() => parsePlace("فوك التاگ"), /Left and right are as Hassan sees/);
});

test("slots get exact boxes: inside the tag's empty inside, above the tag, in a corner; clear of everything", () => {
  const s = placeSlots(elements, canvas, [
    { name: "السعر", place: "inside 2", sample: "7000 د.ع" },
    { name: "العمر", place: "above 2" },
    { name: "الخصم", place: "corner top-right", color: "#FFFFFF", font: "Amiri" },
  ]);
  assert.deepEqual(s.map((x) => x.name), ["السعر", "العمر", "الخصم"]);
  assert.ok(inside(s[0].box, elements[1].inside), `price inside the tag's empty inside: ${JSON.stringify(s[0].box)}`);
  assert.ok(s[1].box.y + s[1].box.h <= elements[1].box.y - 24 && s[1].box.x === elements[1].box.x, `age above the tag with the gap: ${JSON.stringify(s[1].box)}`);
  assert.ok(s[2].box.x + s[2].box.w === 1040 && s[2].box.y === 40, `corner top-right inside the margins: ${JSON.stringify(s[2].box)}`);
  for (const a of s.slice(1)) for (const e of elements) assert.ok(!touches(a.box, e.box, 24), `${a.name} clear of element ${e.n}`);
  assert.deepEqual(s[0].style, { font: "Readex Pro", weight: 600, color: "#b3a793", align: "center", lines: 1, maxSize: null }, "a slot takes the colour of its element");
  assert.deepEqual([s[2].style.color, s[2].style.font, s[2].style.weight], ["#ffffff", "Amiri", 700]);
  assert.equal(s[0].sample, "7000 د.ع");
  assert.equal(s[1].sample, "العمر", "no sample: the preview shows the name");
});

test("left and right are physical sides of the picture", () => {
  const [l] = placeSlots(elements, canvas, [{ name: "يسار", place: "left of 2" }]);
  const [r] = placeSlots([elements[0], { ...elements[1], box: { x: 400, y: 869, w: 200, h: 170 } }], canvas, [{ name: "يمين", place: "right of 2" }]);
  assert.ok(l.box.x + l.box.w <= 700 - 24, `left of the tag ends before it: ${JSON.stringify(l.box)}`);
  assert.ok(r.box.x >= 600 + 24, `right of the tag starts after it: ${JSON.stringify(r.box)}`);
});

test("a slot that would touch something, or doesn't fit, is refused with the reason", () => {
  assert.throws(() => placeSlots(elements, canvas, [{ name: "اسم", place: "corner top-left" }]), /would touch element 1/);
  assert.throws(() => placeSlots(elements, canvas, [{ name: "السعر", place: "inside 1" }]), /element 1 is not empty inside/);
  assert.throws(() => placeSlots(elements, canvas, [{ name: "السعر", place: "inside 9" }]), /there is no element 9/);
  assert.throws(() => placeSlots(elements, canvas, [{ name: "أ", place: "inside 2" }, { name: "ب", place: "inside 2" }]), /slot "ب" \(inside 2\) would touch slot "أ"/);
  assert.throws(() => placeSlots(elements, canvas, [{ name: "السعر", place: "inside 2" }, { name: "السعر", place: "above 2" }]), /named twice/);
  assert.throws(() => placeSlots(elements, canvas, Array.from({ length: 7 }, (_, i) => ({ name: `s${i}`, place: "corner top-right" }))), /at most 6/);
  assert.throws(() => placeSlots(elements, canvas, [{ name: "x", place: "inside 2", color: "gold" }]), /#rrggbb/);
  // "below 2": the tag is at the bottom, there is no room under it
  assert.throws(() => placeSlots(elements, canvas, [{ name: "تحت", place: "below 2" }]), /no room there/);
});

test("text is sized to fit its box; a longer text gets smaller; two lines when allowed", () => {
  const box = { x: 0, y: 0, w: 300, h: 90 };
  const st = { font: "Readex Pro", weight: 600, color: "#fff", align: "center", lines: 1, maxSize: null };
  const short = fitText("7000", box, st);
  const long = fitText("7000 دينار عراقي فقط", box, st);
  assert.ok(short.size > long.size, `${short.size} > ${long.size}`);
  assert.ok(short.size <= 90 / 1.25 + 1);
  assert.equal(fitText("7000", box, { ...st, maxSize: 30 }).size, 30);
  const two = fitText("عرض خاص لفترة محدودة جداً", { x: 0, y: 0, w: 300, h: 160 }, { ...st, lines: 2 });
  assert.equal(two.lines.length, 2);
  assert.throws(() => fitText("ن".repeat(400), { x: 0, y: 0, w: 80, h: 40 }, st), /too long for its slot/);
});

test("numbers keep their reading order inside Arabic; text is escaped", () => {
  const slot = { box: { x: 10, y: 20, w: 300, h: 80 }, style: { font: "Readex Pro", weight: 600, color: "#b3a793", align: "center", lines: 1, maxSize: null } };
  const h = slotHtml(slot, "1-3 سنة <b>");
  assert.match(h, /<bdi dir="ltr">1-3<\/bdi> سنة &lt;b&gt;/);
  assert.match(slotHtml(slot, "اتصل 0780 123 4567"), /<bdi dir="ltr">0780 123 4567<\/bdi>/, "a phone number stays in one piece");
  assert.match(h, /left:10px;top:20px;width:300px;height:80px/);
});

test("the template page: product in its box, each filled slot; unknown slots refused, empty ones left out", () => {
  const slots = placeSlots(elements, canvas, [{ name: "السعر", place: "inside 2" }, { name: "العمر", place: "above 2" }]);
  const box = { x: 62, y: 307, w: 956, h: 388 };
  const page = templatePage({ canvas, box, hasProduct: true, slots, values: { السعر: "7000 د.ع", العمر: "" } });
  assert.match(page, /src="template\.jpg"/);
  assert.match(page, /src="cutout-1\.png" style="position:absolute;left:62px;top:307px;width:956px;height:388px;object-fit:contain/);
  assert.equal((page.match(/<bdi/g) || []).length, 1, "only the price is written");
  assert.doesNotMatch(templatePage({ canvas, box, hasProduct: false, slots, values: {} }), /cutout-1/);
  assert.throws(() => templatePage({ canvas, box, hasProduct: true, slots, values: { الخصم: "10%" } }), /slot "الخصم" doesn't exist on this template \(its slots: السعر, العمر\)/);
});

test("every number exactly as Hassan typed it in his current message", () => {
  const msg = "سويلي بوست للجاكيت بـ 7000 د.ع للعمر 1-3 سنة";
  checkDigitsTyped("7000 د.ع", msg);
  checkDigitsTyped("1-3 سنة", msg);
  checkDigitsTyped("بـ 7000 للعمر 1-3", msg, [], "caption");
  assert.throws(() => checkDigitsTyped("7,000 د.ع", msg), /"7,000" is not a number Hassan typed for this product/);
  assert.throws(() => checkDigitsTyped("٧٠٠٠ د.ع", msg), /"٧٠٠٠"/);
  assert.throws(() => checkDigitsTyped("9000", msg), /"9000"/);
  assert.throws(() => checkDigitsTyped("1-3 سنة", "سوي بوست"), /one short line, like «شكد السعر؟» — no explanation, no example numbers/);
  checkDigitsTyped("للطلب 0780 123 4567", "سوي بوست", ["0780 123 4567"], "caption");
  checkDigitsTyped("بدون أرقام", "");
});

test("slot values come as name=text lines or an object", () => {
  assert.deepEqual(parseSlotValues("السعر=7000 د.ع\nالعمر = 1-3 سنة\n"), { السعر: "7000 د.ع", العمر: "1-3 سنة" });
  assert.deepEqual(parseSlotValues({ السعر: "7000" }), { السعر: "7000" });
  assert.deepEqual(parseSlotValues(""), {});
  assert.deepEqual(parseSlotValues("ملاحظة=a=b"), { ملاحظة: "a=b" });
  assert.throws(() => parseSlotValues("السعر 7000"), /not name=text/);
});
