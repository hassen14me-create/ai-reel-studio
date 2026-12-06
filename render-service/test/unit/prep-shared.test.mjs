// Shared clip-prep, analysis, input and accent code that the live reel path still uses (it used to be tested together with the
// removed product-reel-v1 template).
import { test } from "node:test";
import assert from "node:assert/strict";
import { deriveAccent } from "../../src/template.js";
import { coverSize, finishGraph } from "../../src/prep.js";
import { fastestWindow } from "../../src/analyze.js";
import { checkInputRef } from "../../src/inputs.js";

test("accent shades", () => {
  assert.deepEqual(deriveAccent("#C9A35B"), { accent: "#c9a35b", accentHi: "#f1dca4", accentLo: "#8a652a", accentText: "#e3c27a" });
  const s = deriveAccent("#b9c2cf");
  for (const v of Object.values(s)) assert.match(v, /^#[0-9a-f]{6}$/);
});

test("cover size matches the spec", () => {
  assert.deepEqual(coverSize(768, 1184), [1246, 1920]);
  assert.deepEqual(coverSize(768, 1250), [1180, 1920]);
  assert.deepEqual(coverSize(1080, 1920), [1080, 1920]);
  assert.deepEqual(coverSize(720, 1600), [1080, 2400]);
});

test("the grain pass is the tested command", () => {
  const g = finishGraph("s", { w: 768, h: 1184, fps: 48, grain: 0.14 });
  assert.equal(
    g,
    "[s]scale=1246:1920:flags=lanczos,unsharp=5:5:0.45:3:3:0.0,format=yuv420p[b];color=c=0x808080:s=624x960:r=48,format=yuv420p,noise=c0s=60:c0f=t,scale=1246:1920:flags=bicubic[g];[b][g]blend=all_mode=overlay:all_opacity=0.14:shortest=1,format=yuv420p[out]",
  );
  assert.doesNotMatch(finishGraph("s", { w: 768, h: 1184, fps: 48, grain: 0 }), /noise/);
});

test("fastest window never crosses a hidden cut", () => {
  // prof[i] = change from frame i-1 to i; a window of frames s..s+2 scores prof[s+1] + prof[s+2]
  const prof = [0, 1, 1, 1, 9, 9, 9, 9, 1, 1];
  assert.equal(fastestWindow(prof, 3).start, 3);
  // a cut at frame 5 rules out windows 3 and 4 (they span it); 5..7 is still fast
  assert.equal(fastestWindow(prof, 3, [{ frame: 5 }]).start, 5);
});

test("inputs: http(s) or inbox only, no traversal", () => {
  assert.equal(checkInputRef("https://example.com/a.mp4", "x").kind, "url");
  assert.throws(() => checkInputRef("file:///etc/passwd", "x"), /only http/);
  assert.throws(() => checkInputRef("ftp://h/a.mp4", "x"), /only http/);
  assert.throws(() => checkInputRef("../secret.mp4", "x"), /relative to the inbox/);
  assert.throws(() => checkInputRef("/etc/passwd", "x"), /relative to the inbox/);
  assert.throws(() => checkInputRef("https://u:p@example.com/a.mp4", "x"), /credentials/);
  assert.throws(() => checkInputRef("nope/missing.mp4", "x"), /not found/);
});
