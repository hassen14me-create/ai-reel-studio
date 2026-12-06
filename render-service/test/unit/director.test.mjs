import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { validateDirector } from "../../src/auto/director.js";
import { shotRoles } from "../../src/auto/pipeline.js";
import { assemble } from "../../src/edit/assemble.js";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PROMPT = fs.readFileSync(path.resolve(HERE, "..", "..", "director", "director-prompt.md"), "utf8");
const example = () => JSON.parse(PROMPT.match(/```json\n([\s\S]*?)\n```/)[1]);

test("the director prompt's own example passes the server's validator", () => {
  const d = validateDirector(example(), 3);
  assert.equal(d.mode, "reference");
  assert.deepEqual(d.imageOrder, [0, 1]);
  assert.equal(d.reelSeconds, 16);
  assert.match(d.filledPrompt, /Image 1 shows the men's suede loafer/);
  assert.doesNotMatch(d.filledPrompt, /\{product\}|\{seconds\}/);
  assert.equal(d.offer, "بـ 35 ألف");
});

test("the prompt documents every field the validator accepts", () => {
  for (const f of ["product", "styles", "mode", "image_order", "images", "seconds", "prompt", "expected_shots", "reel_seconds", "words", "offer", "endcard", "accent", "risks"]) {
    assert.ok(PROMPT.includes(`\`${f}\``), `director-prompt.md does not document ${f}`);
  }
});

test("typical director mistakes are refused with a clear message", () => {
  const bad = (patch, count = 3) => () => validateDirector({ ...example(), ...patch }, count);
  assert.throws(bad({ mode: "cinematic" }), /mode/);
  assert.throws(bad({ image_order: [1, 4] }), /image_order/);
  assert.throws(bad({ image_order: [1, 1] }), /image_order/);
  assert.throws(bad({ image_order: [1, 2] }, 1), /image_order/);
  assert.throws(bad({ mode: "first-frame" }), /exactly one photo/);
  assert.throws(bad({ prompt: example().prompt.replace("{seconds}", "{length}") }), /unknown placeholder/);
  assert.throws(bad({ image_order: [1] }), /mentions Image 2/);
  assert.throws(bad({ words: ["كلمة طويلة جداً جداً جداً جداً"] }), /words/);
  assert.throws(bad({ reel_seconds: 30 }), /reel_seconds/);
  assert.throws(bad({ styles: ["cinematic"] }), /styles/);
  assert.throws(bad({ endcard: { title: "واحد اثنين ثلاثة أربعة", cta: "اطلب" } }), /endcard.title/);
  assert.throws(bad({ extra: 1 }), /unknown field "extra"/);
  assert.throws(() => validateDirector("not json", 1), /JSON object/);
});

test("shot roles by order: first = hook, the longest later piece = hero + end; long shots cut into pieces", () => {
  const four = shotRoles([
    { name: "s01", file: "a", duration: 3.0, speed: "slow" },
    { name: "s02", file: "b", duration: 2.0, speed: "slow" },
    { name: "s03", file: "c", duration: 1.4, speed: "slow" },
    { name: "s04", file: "d", duration: 3.3, speed: "slow" },
  ]);
  assert.deepEqual(four.map((s) => [s.id, s.roles.join("+")]), [["s01", "hook+build"], ["s02", "build"], ["s03", "build"], ["s04", "hero+end"]]);
  const take = shotRoles([{ name: "s01", file: "t", duration: 8.0, speed: "slow" }]);
  assert.deepEqual(take.map((s) => s.id), ["s01a", "s01b", "s01c"]);
  assert.ok(take.every((s) => s.range[1] - s.range[0] >= 2.5));
  assert.deepEqual(take[0].roles, ["hook", "build"]);
  assert.equal(shotRoles([{ name: "s01", file: "x", duration: 2.2 }])[0].roles.length, 4);
});

test("a one-take generation still edits into a 16 s reel; the end card falls back to the photo when footage runs out", () => {
  const take = shotRoles([{ name: "s01", file: "t", duration: 8.0, speed: "slow" }]);
  const tl = assemble({ length: 16, bpm: 120, shots: take, photos: [{ id: "photo", move: "push" }], words: ["أ"], offer: null, endcard: { title: "عنوان", cta: "اطلب" } });
  assert.equal(tl.cuts.at(-1).role, "end");
  const short = shotRoles([{ name: "s01", file: "x", duration: 2.0 }, { name: "s02", file: "y", duration: 1.9 }]);
  const tl2 = assemble({ length: 12, bpm: 120, shots: short, photos: [{ id: "photo", move: "push" }], words: ["أ"], endcard: { title: "عنوان", cta: "اطلب" } });
  const end = tl2.cuts.find((c) => c.role === "end");
  assert.equal(end.kind, "photo");
  assert.ok(tl2.warnings.some((w) => /end card over the photo/.test(w)));
});
