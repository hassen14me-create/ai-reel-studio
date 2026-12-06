import { test } from "node:test";
import assert from "node:assert/strict";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { assemble, checkTimeline } from "../../src/edit/assemble.js";
import { loopSection, repeatsNeeded } from "../../src/edit/music.js";
import { layoutText, layoutEndcard, checkSafeZone, SAFE } from "../../src/edit/text.js";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const BLOCKS = path.resolve(HERE, "..", "..", "templates", "blocks-v1");

const shoe = (length = 16) => ({
  length,
  bpm: 120,
  shots: [
    { id: "s01", roles: ["hook", "build"], range: [0, 3.04], speed: "slow" },
    { id: "s02", roles: ["build"], range: [0, 2.08], speed: "slow" },
    { id: "s03", roles: ["build"], range: [0, 1.46], speed: "slow" },
    { id: "s04", roles: ["hero", "end"], range: [0, 3.29], speed: "slow" },
  ],
  photos: [{ id: "photo", move: "push" }],
  words: ["كلمة", "ثانية", "ثالثة"],
  offer: "عرض",
  endcard: { title: "عنوان قصير", cta: "اطلب", contact: null },
});

test("sections follow the skill: hook, build, hero on a bar, montage, offer, 2-bar end card", () => {
  const tl = assemble(shoe(16));
  assert.deepEqual(tl.sections, { hook: [0, 2], build: [2, 6], hero: [6, 9], montage: [9, 10], offer: [10, 12], end: [12, 16] });
  const tl20 = assemble(shoe(20));
  assert.deepEqual(tl20.sections, { hook: [0, 2], build: [2, 8], hero: [8, 11], montage: [11, 14], offer: [14, 16], end: [16, 20] });
});

test("cuts tile the reel exactly, all on the beat, with no problems", () => {
  for (const L of [12, 16, 20]) {
    const tl = assemble(shoe(L));
    const c = checkTimeline(tl);
    assert.deepEqual(c.problems, [], `${L} s: ${c.problems}`);
    assert.ok(!c.warnings.some((w) => /off the beat/.test(w)), `${L} s: ${c.warnings}`);
  }
  // ~10 s of footage can't fill a 30 s reel without heavy repeats: a clear error, not a bad edit
  assert.throws(() => assemble(shoe(30)), /not enough footage to fill the build section/);
});

test("transitions: whip into the build, crash zoom into the drop, flash on the hero, whip into the offer", () => {
  const tl = assemble(shoe(16));
  assert.deepEqual(tl.transitions.map((x) => [x.kind, x.at]), [["whip", 2], ["crash", 5.5], ["flash", 6], ["whip", 10]]);
  assert.equal(tl.sfx.length, 6);
  const whips = tl.transitions.filter((x) => x.kind === "whip");
  for (const w of whips) {
    const out = tl.cuts.find((c) => c.id === w.out);
    const inc = tl.cuts.find((c) => c.id === w.in);
    assert.ok(out.ext >= 0.15 || out.kind === "photo", "outgoing cut has footage for the overlap");
    assert.ok(inc.kind === "photo" || inc.ext >= 0.15, "incoming cut has footage for the overlap");
  }
});

test("no shot follows itself; every cut stays inside its shot's range; a second pass is mirrored throughout", () => {
  const spec = shoe(20);
  const tl = assemble(spec);
  const shots = tl.cuts.filter((c) => c.kind === "shot").sort((a, b) => a.t - b.t);
  for (let i = 1; i < shots.length; i++) assert.notEqual(shots[i].shot, shots[i - 1].shot, `${shots[i].id} repeats ${shots[i].shot}`);
  for (const c of shots) {
    const r = spec.shots.find((s) => s.id === c.shot).range;
    assert.ok(c.srcStart >= r[0] - 1e-9 && c.srcStart + (c.dur + c.ext) * c.speed <= r[1] + 1e-6, `${c.id} outside ${c.shot} ${r}`);
    assert.ok(c.speed >= 0.6 - 1e-9, `${c.id} speed ${c.speed}`);
  }
  const end = tl.cuts.find((c) => c.role === "end");
  assert.equal(end.mirror, true, "the end card repeats the hero shot mirrored");
});

test("texts: up to 3 word hits clear of the hero, an offer card in the offer section", () => {
  const tl = assemble(shoe(16));
  const words = tl.texts.filter((x) => x.style !== "card");
  assert.equal(words.length, 3);
  for (const w of words) assert.ok(w.t + w.dur <= tl.sections.hero[0] - 0.25 + 1e-9);
  const card = tl.texts.find((x) => x.style === "card");
  assert.ok(card.t >= tl.sections.offer[0] && card.t + card.dur <= tl.sections.offer[1]);
});

test("bad input: lengths off the beat or out of range, missing hero material", () => {
  assert.throws(() => assemble(shoe(15.3)), /whole number of beats/);
  assert.throws(() => assemble(shoe(8)), /12-45 s/);
  assert.throws(() => assemble({ ...shoe(16), shots: [{ id: "x", roles: ["build"], range: [0, 0.4] }] }), /too short|not enough footage/);
});

test("music: an 18 s track covers 16 s; 20 s needs one repeat of a bar-aligned middle section", () => {
  const section = loopSection({ trackLength: 18, bpm: 120, beatOffset: 0 });
  assert.deepEqual(section, { start: 6, end: 12 });
  assert.equal(repeatsNeeded({ trackLength: 18, length: 16, section }), 0);
  assert.equal(repeatsNeeded({ trackLength: 18, length: 20, section }), 1);
  assert.equal(repeatsNeeded({ trackLength: 18, length: 45, section }), 5);
  assert.deepEqual(loopSection({ trackLength: 18, bpm: 120, loop: { start: 4, end: 8 } }), { start: 4, end: 8 });
  assert.throws(() => loopSection({ trackLength: 3, bpm: 120 }), /too short to loop/);
});

test("safe zone: word hits, offer card and end card all inside; overlong text is refused", () => {
  const w = layoutText(BLOCKS, "تفاصيل", "rise");
  assert.equal(w.size, 150);
  assert.ok(w.box.y0 >= SAFE.y0 && w.box.y1 <= SAFE.y1, JSON.stringify(w.box));
  const long = layoutText(BLOCKS, "كلمة طويلة جداً جداً", "slam");
  assert.ok(long.size < 150 && long.box.x0 >= SAFE.x0 && long.box.x1 <= SAFE.x1);
  const card = layoutText(BLOCKS, "اطلبها هسه", "card");
  assert.deepEqual(checkSafeZone([{ what: "card", ...card.box }]), []);
  const end = layoutEndcard(BLOCKS, { title: "امشِ بثقة", cta: "اطلب الآن", contact: "0770 000 0000" });
  assert.deepEqual(checkSafeZone(end.boxes), []);
  assert.equal(end.boxes.length, 3);
  assert.throws(() => layoutText(BLOCKS, "كلمة ".repeat(20), "rise"), /too long to fit/);
  // the old product-reel-v1 word band (y 1210-1510) would be refused
  assert.equal(checkSafeZone([{ what: "old word band", x0: 300, x1: 780, y0: 1250, y1: 1470 }]).length, 1);
});
