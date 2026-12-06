// Storyboard videos (src/storyboard/render.js -> python/render_storyboard.py): how the Node side runs the engine and reads
// its answers, and, when the engine's Python is set up (STORYBOARD_PYTHON), a real check of the example storyboards.
// The engine's own tests: cd python && <venv python> -m unittest discover -s tests
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import fsp from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { checkStoryboardDigits, ENGINE_DIR, engineArgs, enginePython, runEngine, storyboardTexts } from "../../src/storyboard/render.js";
import { ffmpeg } from "../../src/media.js";

const tmp = () => fsp.mkdtemp(path.join(os.tmpdir(), "storyboard-"));
// a stand-in for the engine: prints what it is told to, then exits with the given code
async function fakeEngine(dir, { stdout = "", stderr = "", code = 0 }) {
  const f = path.join(dir, "fake-engine.mjs");
  await fsp.writeFile(f, `process.stdout.write(${JSON.stringify(stdout)}); process.stderr.write(${JSON.stringify(stderr)}); process.exit(${code});`);
  return { python: process.execPath, script: f };
}

test("the engine's Python: STORYBOARD_PYTHON, else python3", () => {
  assert.equal(enginePython({}), "python3");
  assert.equal(enginePython({ STORYBOARD_PYTHON: "/opt/storyboard/bin/python" }), "/opt/storyboard/bin/python");
});

test("runEngine: the summary is the last stdout line; progress lines go to the log", async () => {
  const d = await tmp();
  const lines = [];
  const r = await runEngine(["render"], { ...(await fakeEngine(d, { stdout: 'frame 0 / 540\nframe 60 / 540\n{"length": 18.0, "frames": 540}\n' })), log: (m) => lines.push(m) });
  assert.deepEqual(r, { length: 18.0, frames: 540 });
  assert.deepEqual(lines, ["engine: frame 0 / 540", "engine: frame 60 / 540"]);
});

test("runEngine: a storyboard that breaks a rule becomes a UserError with every problem", async () => {
  const d = await tmp();
  const problems = ["total length 41.0 s, allowed 8-40 s", "scenes[1].zoom: 1.0-1.80 for this photo"];
  const fake = await fakeEngine(d, { stderr: `${JSON.stringify({ error: "storyboard: ...", problems })}\n`, code: 2 });
  await assert.rejects(runEngine(["check"], fake), (e) => {
    assert.equal(e.userError, true);
    assert.deepEqual(e.problems, problems);
    assert.match(e.message, /total length 41/);
    return true;
  });
});

test("runEngine: a crash is an ordinary error with the end of stderr; a missing Python says what to set", async () => {
  const d = await tmp();
  await assert.rejects(runEngine(["render"], await fakeEngine(d, { stderr: "Traceback ...\nRuntimeError: boom", code: 1 })), (e) => !e.userError && /exited with 1: Traceback/.test(e.message) && /boom/.test(e.message));
  await assert.rejects(runEngine(["render"], { python: path.join(d, "no-such-python"), script: "x.py" }), /could not start the storyboard engine .*STORYBOARD_PYTHON/);
});

test("the digit guard: a number on screen is one Hassan typed, or the shop's phone", () => {
  const sb = (typed, over = {}) => ({ typed, scenes: [{ block: "hook", words: ["غدا"] }, { block: "price", price: "25,000", unit: "دينار" }, { block: "end_card", cta: "اتصل", ...over }] });
  const profile = { contact: { phone: "0780 123 4567" } };
  assert.doesNotThrow(() => checkStoryboardDigits(sb("الصينية بس 25,000 دينار"), profile));
  assert.throws(() => checkStoryboardDigits(sb("الصينية بس 25000 دينار"), profile), (e) => e.userError && /scenes\[1\]\.price: "25,000"/.test(e.message));
  assert.throws(() => checkStoryboardDigits(sb(undefined), profile), /"25,000" is not a number Hassan typed/);
  assert.doesNotThrow(() => checkStoryboardDigits(sb("25,000", { cta: "اتصل 0780 123 4567" }), profile));
  assert.deepEqual(storyboardTexts({ scenes: [{ info: [{ slot: "hours", text: "من 10 الى 12" }] }] }), [["scenes[0].info[0].text", "من 10 الى 12"]]);
  const lines = (typed) => ({ typed, scenes: [{ block: "end_card", cta: "اطلب", info: [{ slot: "hours", text: "من 10 الى 12" }] }] });
  assert.doesNotThrow(() => checkStoryboardDigits(lines("من 10 الى 12"), profile));
  assert.throws(() => checkStoryboardDigits(lines("اطلب"), profile), /"10" is not a number Hassan typed/);
  assert.deepEqual(storyboardTexts({ scenes: [{ lines: ["تمن", "لحم"] }], overlays: [{ type: "ribbon", text: "اليوم فقط" }] }),
    [["scenes[0].lines[0]", "تمن"], ["scenes[0].lines[1]", "لحم"], ["overlays[0].text", "اليوم فقط"]]);
});

test("track mode: the engine gets --track only when a track is given", () => {
  const inputs = { storyboard: "sb.json", analysis: "a.json", photo: "p.jpg", profile: "pf.json" };
  assert.deepEqual(engineArgs(inputs, "out", { workers: 2 }), ["render", "--storyboard", "sb.json", "--analysis", "a.json", "--photo", "p.jpg", "--profile", "pf.json", "--out", "out", "--workers", "2"]);
  const withTrack = engineArgs({ ...inputs, track: "music/grill/x/track.json" }, "out");
  assert.deepEqual(withTrack.slice(-2), ["--track", "music/grill/x/track.json"]);
});

test("a multi-photo storyboard: the engine gets --sources only when the other photos are given", () => {
  const inputs = { storyboard: "sb.json", analysis: "a.json", photo: "p.jpg", profile: "pf.json" };
  assert.ok(!engineArgs(inputs, "out").includes("--sources"));
  const multi = engineArgs({ ...inputs, sources: "dir/sources.json" }, "out");
  assert.deepEqual(multi.slice(multi.indexOf("--sources"), multi.indexOf("--sources") + 2), ["--sources", "dir/sources.json"]);
});

const py = process.env.STORYBOARD_PYTHON;
test("the example storyboards pass the engine's check (needs STORYBOARD_PYTHON)", { skip: py ? false : "STORYBOARD_PYTHON is not set" }, async () => {
  const d = await tmp();
  const photo = path.join(d, "dish.png");
  await ffmpeg(["-f", "lavfi", "-i", "color=c=0x5c3c26:s=1375x1376", "-frames:v", "1", photo]);
  const profile = path.join(d, "profile.json");
  await fsp.writeFile(profile, JSON.stringify({ name: "مطعم التجربة", contact: { phone: "0780 123 4567", address: "البصرة - العشار" }, logo: null }));
  const ex = (f) => path.join(ENGINE_DIR, "examples", f);
  const args = (sb) => ["check", "--storyboard", ex(sb), "--analysis", ex("dish2.analysis.json"), "--photo", photo, "--profile", profile];
  const ref = await runEngine(args("dish2-reference.json"));
  assert.deepEqual([ref.length, ref.frames, ref.layout, ref.sound_events], [18, 540, "reference", 20]);
  assert.ok(ref.outside.includes("watermark") && ref.outside.includes("button"), "the reference layout is outside the safe zone where the reference was");
  const two = await runEngine(args("dish2-overview.json"));
  assert.deepEqual([two.length, two.layout, two.outside_safe_zone], [24, "safe", 0]);
  assert.ok(two.labels.length === 6 && two.labels.every((l) => l.placed === "auto"));
  assert.ok(fs.existsSync(photo));
});
