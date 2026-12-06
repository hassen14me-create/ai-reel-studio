// Coded video, first version (src/coded, bin/coded-video.mjs): the checks, the layout inside the safe zone, the timeline on
// the beat grid, the page, and a real `hyperframes check` of a generated project.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import fsp from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { CODED, LAYOUT, STAGE, buildCodedTimeline, checkCodedInput, layoutCoded } from "../../src/coded/timeline.js";
import { alphaBounds, buildCodedIndexHtml, buildCodedProject, prepareImage } from "../../src/coded/project.js";
import { keyMoments } from "../../src/coded/render.js";
import { BLOCKS_DIR, hyperframesCheck } from "../../src/edit/project.js";
import { SAFE, checkSafeZone } from "../../src/edit/text.js";
import { ffmpeg, probe } from "../../src/media.js";

const GOOD = { lines: ["أناقة تمشي معك", "تشكيلة الشتاء وصلت", "اطلب هسه"], shop: "محل التجربة", whatsapp: "0780 123 4567", length: 15 };
const WIDE = { product: { width: 1400, height: 800 } };
const TALL = { product: { width: 520, height: 1180 } };
const LOGO = { width: 600, height: 400 };
// The Pixabay sound effects are not in the repository (see templates/blocks-v1/assets/sfx/CREDITS-pixabay.md).
const SFX = ["whoosh-short.mp3", "impact-bass-1.mp3", "impact-bass-2.mp3"];
const SFX_MISSING = SFX.filter((f) => !fs.existsSync(path.join(BLOCKS_DIR, "assets", "sfx", f)));
const NEEDS_SFX = SFX_MISSING.length ? `the Pixabay sound effects are not here (${SFX_MISSING.join(", ")}); download them as CREDITS-pixabay.md says` : false;

const build = (patch = {}, dims = WIDE, logo = null) => {
  const input = checkCodedInput({ ...GOOD, ...patch });
  const laid = layoutCoded(BLOCKS_DIR, input, { ...dims, logo });
  return { input, laid, tl: buildCodedTimeline(input, laid) };
};

test("the input is checked: three plain lines, a shop name, a real WhatsApp number, 15-20 s in whole beats", () => {
  const ok = checkCodedInput(GOOD);
  assert.deepEqual([ok.lines, ok.shop, ok.whatsapp, ok.length, ok.accent], [GOOD.lines, GOOD.shop, GOOD.whatsapp, 15, "#c9a35b"]);
  assert.equal(checkCodedInput({ ...GOOD, whatsapp: "٠٧٨٠ ١٢٣ ٤٥٦٧" }).whatsapp, "٠٧٨٠ ١٢٣ ٤٥٦٧", "the number is kept exactly as written");
  assert.equal(checkCodedInput({ ...GOOD, accent: "#AA3355" }).accent, "#aa3355");
  assert.equal(checkCodedInput({ ...GOOD, lines: ["  أناقة   تمشي  ", "ب", "ج"] }).lines[0], "أناقة تمشي", "spaces are tidied");
  const bad = (patch, re) => assert.throws(() => checkCodedInput({ ...GOOD, ...patch }), re);
  bad({ lines: GOOD.lines.slice(0, 2) }, /exactly three/);
  bad({ lines: undefined }, /exactly three/);
  bad({ lines: ["أ", "", "ج"] }, /line 2 \(middle\): empty/);
  bad({ lines: ["أ", "<b>ب</b>", "ج"] }, /plain text only/);
  bad({ lines: ["أ", "ب", "ج".repeat(41)] }, /at most 40/);
  bad({ shop: "" }, /shop name: empty/);
  bad({ whatsapp: "abc" }, /WhatsApp number/);
  bad({ whatsapp: "123" }, /WhatsApp number/);
  bad({ length: 14.5 }, /15 to 20/);
  bad({ length: 21 }, /15 to 20/);
  bad({ length: 15.25 }, /whole beats/);
  bad({ accent: "gold" }, /#rrggbb/);
});

test("every text and the pulsing button sit inside the safe zone, for a wide and a tall product, with and without a logo", () => {
  for (const [dims, logo] of [[WIDE, null], [WIDE, LOGO], [TALL, null], [TALL, LOGO]]) {
    const { laid } = build({}, dims, logo);
    assert.deepEqual(checkSafeZone(laid.boxes), [], JSON.stringify(laid.boxes));
    assert.ok(laid.boxes.every((b) => b.x0 >= SAFE.x0 && b.x1 <= SAFE.x1 && b.y0 >= SAFE.y0 && b.y1 <= SAFE.y1));
    const names = laid.boxes.map((b) => b.what.split(" ")[0]);
    assert.deepEqual(names, logo ? ["hook", "middle", "shop", "end", "end", "end"] : ["hook", "middle", "shop", "end", "end"], "a box for every text on screen");
    // the product stays on its stage, above line 2
    assert.ok(laid.product.w <= STAGE.maxW && laid.product.h <= STAGE.maxH);
    assert.ok(laid.product.base < laid.middle.top, `the product (bottom ${laid.product.base}) ends above line 2 (top ${laid.middle.top})`);
    assert.ok(laid.product.top >= laid.shopLabel.top, "and below the shop label");
    assert.ok(Math.abs(laid.product.left + laid.product.w / 2 - STAGE.cx) <= 1, "centred (an odd width rounds by 1 px)");
    // the end card reads top to bottom without overlap
    const e = laid.end;
    assert.ok((e.logo ? e.logo.top + e.logo.h : 0) <= e.name.top && e.name.top + e.name.height <= e.rule.top + 8 && e.rule.top < e.button.top);
    assert.ok(e.button.top + e.button.height * LAYOUT.button.pulse <= SAFE.y1, "the button at its largest ends inside the safe zone");
  }
});

test("a line that cannot fit even at its smallest size is refused, a long one is shrunk", () => {
  const long = "كلمة ".repeat(8).trim();
  assert.throws(() => build({ lines: [long, "ب", "ج"] }), /too long to fit/);
  const { laid } = build({ lines: ["جزمة شتوية مريحة جدا", "ب", "ج"] });
  assert.ok(laid.hook.size < LAYOUT.hook.size && laid.hook.size >= LAYOUT.hook.min, `hook shrunk to ${laid.hook.size}`);
  // a very small cut-out is shown at most 1.6x larger than its pixels, and the user is told
  const small = build({}, { product: { width: 200, height: 150 } });
  assert.ok(small.tl.warnings.some((w) => /cut-out is small/.test(w)));
});

test("the timeline sits on the 120 BPM beat grid, in order, inside the video, with the sound effects on their events", { skip: NEEDS_SFX }, () => {
  for (const length of [15, 17.5, 20]) {
    for (const logo of [null, LOGO]) {
      const { tl } = build({ length }, WIDE, logo);
      const t = tl.t;
      for (const [k, v] of Object.entries(t)) assert.ok(Math.abs(v * 2 - Math.round(v * 2)) < 1e-9, `${k} = ${v} is on a beat`);
      const order = ["hookIn", "hookOut", "drop", "land", "middleIn", "middleOut", "punch", "productOut", "end", "nameIn", "btnIn", "pulseIn"];
      for (let i = 1; i < order.length; i++) assert.ok(t[order[i]] >= t[order[i - 1]], `${order[i - 1]} (${t[order[i - 1]]}) before ${order[i]} (${t[order[i]]})`);
      assert.equal(t.punch, 8, "the music's drop is the punch");
      assert.equal(t.end, length - CODED.endSeconds);
      assert.equal(t.nameIn, t.end + (logo ? 0.5 : 0));
      assert.ok(tl.pulses >= 1 && t.pulseIn + tl.pulses * CODED.beat <= length - 0.5 + 1e-9, "the pulses end 0.5 s before the end");
      // sound: files exist, nothing runs past the end, the impact's peak (0.076 s in) is the landing
      assert.equal(tl.sfx.length, 4);
      for (const s of tl.sfx) {
        assert.ok(fs.existsSync(path.join(BLOCKS_DIR, "assets", "sfx", s.file)), s.file);
        assert.ok(s.t >= 0 && s.dur > 0 && s.t + s.dur <= length + 1e-6, `${s.why}: ${s.t} + ${s.dur} <= ${length}`);
      }
      assert.ok(Math.abs(tl.sfx[1].t + 0.076 - t.land) < 1e-6, "impact peak on the landing");
      assert.ok(Math.abs(tl.sfx[0].t + 0.165 - (t.drop + 0.2)) < 1e-6, "whoosh peak mid-fall");
    }
  }
  // the moments worth looking at are all inside the video
  const { tl } = build();
  assert.equal(keyMoments(tl).length, 6);
  assert.ok(keyMoments(tl).every((m) => m.t > 0 && m.t < tl.length));
});

test("the page carries the three lines, the shop name and the number escaped, and needs no network", () => {
  const { tl } = build({ shop: 'محل "الأمل" & أولاده' });
  const html = buildCodedIndexHtml(tl, { hasLogo: false });
  for (const line of GOOD.lines) assert.ok(html.includes(line), line);
  assert.ok(html.includes("0780 123 4567") && html.includes("واتساب"));
  assert.ok(html.includes("محل &quot;الأمل&quot; &amp; أولاده"), "the shop name is HTML-escaped");
  assert.ok(!html.includes('محل "الأمل"'), "no raw quote from the shop name");
  assert.ok(!/https?:\/\//.test(html), "no URL: a render never touches the network");
  assert.equal((html.match(/<audio /g) || []).length, 5, "music + 4 sound effects");
  assert.ok(html.includes('data-fps="24"') && html.includes('window.__timelines["main"] = tl'));
  assert.ok(!html.includes('id="logo"'), "no logo block without a logo");
  assert.ok(buildCodedIndexHtml(build({}, WIDE, LOGO).tl, { hasLogo: true }).includes('id="logosheen"'));
  // every number in the page is a finite number (a NaN or undefined would silently break a tween)
  assert.ok(!/NaN|undefined|Infinity/.test(html), "no NaN / undefined in the page");
});

test("a cut-out's empty margin is trimmed away, so the product stands on its shadow", { timeout: 60000 }, async () => {
  const tmp = await fsp.mkdtemp(path.join(os.tmpdir(), "coded-trim-"));
  try {
    // a 100x50 product inside a 300x200 transparent file (like the real cut-out: 220 px of nothing under the sole)
    const padded = path.join(tmp, "padded.png");
    await ffmpeg(["-f", "lavfi", "-i", "color=c=0xc0392b:s=100x50,format=rgba,pad=300:200:110:70:color=black@0", "-frames:v", "1", padded]);
    const b = await alphaBounds(padded);
    assert.deepEqual([b.x, b.y, b.w, b.h, b.fullWidth, b.fullHeight], [110, 70, 100, 50, 300, 200]);
    const out = path.join(tmp, "out.png");
    assert.deepEqual(await prepareImage(padded, out, 1400), { width: 100, height: 50 }, "the file that goes into the video is the product alone");
    // the layout then sizes the product, not the margin: its box has the product's own 2:1 shape
    const laid = layoutCoded(BLOCKS_DIR, checkCodedInput(GOOD), { product: { width: 100, height: 50 } });
    assert.ok(Math.abs(laid.product.w / laid.product.h - 2) < 0.02);
    // an image with no transparency is kept whole; an empty one is refused
    const solid = path.join(tmp, "solid.png");
    await ffmpeg(["-f", "lavfi", "-i", "color=c=0x336699:s=80x60,format=rgba", "-frames:v", "1", solid]);
    assert.deepEqual(await prepareImage(solid, path.join(tmp, "solid-out.png"), 1400), { width: 80, height: 60 });
    const empty = path.join(tmp, "empty.png");
    await ffmpeg(["-f", "lavfi", "-i", "color=c=black@0:s=50x50,format=rgba", "-frames:v", "1", empty]);
    await assert.rejects(alphaBounds(empty), /empty/);
    // a big image is scaled down to the limit
    const big = path.join(tmp, "big.png");
    await ffmpeg(["-f", "lavfi", "-i", "color=c=0x336699:s=2000x1000,format=rgba", "-frames:v", "1", big]);
    const sized = await prepareImage(big, path.join(tmp, "big-out.png"), 1400);
    assert.deepEqual([sized.width, sized.height], [1400, 700]);
    assert.equal((await probe(path.join(tmp, "big-out.png"))).video.width, 1400);
  } finally {
    await fsp.rm(tmp, { recursive: true, force: true });
  }
});

test("a generated project has every file it needs and passes `hyperframes check`", { timeout: 120000, skip: NEEDS_SFX }, async () => {
  const tmp = await fsp.mkdtemp(path.join(os.tmpdir(), "coded-test-"));
  try {
    const product = path.join(tmp, "product.png");
    const logo = path.join(tmp, "logo.png");
    await ffmpeg(["-f", "lavfi", "-i", "color=c=0x8a5a2b:s=500x300,format=rgba", "-frames:v", "1", product]);
    await ffmpeg(["-f", "lavfi", "-i", "color=c=0xc0392b:s=300x200,format=rgba", "-frames:v", "1", logo]);
    const b = await buildCodedProject(GOOD, { product, logo }, path.join(tmp, "work"), { name: "coded-test" });
    for (const f of ["index.html", "hyperframes.json", "assets/product.png", "assets/logo.png", "assets/audio/music.wav", "assets/sfx/whoosh-short.mp3", "assets/sfx/impact-bass-1.mp3", "assets/fonts/Amiri-Bold.ttf", "assets/fonts/ReadexPro-VF.ttf", "assets/gsap.min.js"]) {
      assert.ok(fs.existsSync(path.join(b.projectDir, f)), f);
    }
    assert.deepEqual(JSON.parse(fs.readFileSync(b.varsFile, "utf8")), { accent: "#c9a35b" });
    const check = await hyperframesCheck(b.projectDir);
    assert.ok(check.ok, check.output);
    // the input is refused before anything is written when a text cannot fit
    await assert.rejects(buildCodedProject({ ...GOOD, lines: ["كلمة ".repeat(8).trim(), "ب", "ج"] }, { product }, path.join(tmp, "work2")), /too long to fit/);
  } finally {
    await fsp.rm(tmp, { recursive: true, force: true });
  }
});
