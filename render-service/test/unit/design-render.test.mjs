// The render's robustness: stage timings, the failure log, the CPU priority of Chrome, and the one retry of a first render
// that hit its time limit (the flaky run of 2026-10-27: the very first Chrome start stalled for the whole 20 s).
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import { describeStages, designFailureLine, makePriorityLowerer, retryFirstTimeout } from "../../src/design.js";
import { handleDesign } from "../../src/design-routes.js";
import { UserError } from "../../src/template.js";

const SRC = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..", "src");

const timeoutError = (stages) => Object.assign(new UserError("the design took longer than 20 s to render; make it simpler"), { renderTimeout: true, stages });

test("stage timings read as one line; a stage that did not finish shows '-' and where it stopped", () => {
  assert.equal(describeStages({ launchMs: 640, renderMs: 91, writeMs: 3 }), "launch 640 ms, render 91 ms, write 3 ms");
  assert.equal(describeStages({ launchMs: null, renderMs: null, writeMs: null, failedIn: "launch" }), "launch -, render -, write -; stopped in launch");
  assert.equal(describeStages({ launchMs: 700, renderMs: null, writeMs: null, failedIn: "render" }), "launch 700 ms, render -, write -; stopped in render");
  assert.equal(describeStages(), "launch -, render -, write -");
});

test("a failed /design call is one log line: status, message, and the stage a render stopped in", () => {
  const stages = { launchMs: null, renderMs: null, writeMs: null, totalMs: 20004, failedIn: "launch" };
  assert.equal(
    designFailureLine({ method: "POST", route: "/design", status: 400, message: "the design took longer than 20 s to render; make it simpler", stages, retried: true }),
    "design failed: POST /design -> HTTP 400: the design took longer than 20 s to render; make it simpler [launch -, render -, write -; stopped in launch; 20004 ms; after a retry]",
  );
  assert.equal(designFailureLine({ method: "GET", route: "/design/x/image", status: 404, message: "design not found (or already cleaned up)" }), "design failed: GET /design/x/image -> HTTP 404: design not found (or already cleaned up)");
});

test("the route logs every failed /design call and nothing else", async () => {
  const lines = [];
  const warn = console.warn;
  console.warn = (m) => lines.push(String(m));
  try {
    const sent = [];
    const helpers = (body) => ({ send: (res, status, b) => sent.push([status, b]), readJson: async () => body, sendFile: async () => {} });
    // a rejected request (a UserError): 400 in the log, then thrown for the server to answer
    await assert.rejects(handleDesign({ method: "POST" }, {}, ["design"], helpers({ size: "a4", html: "<p>x</p>" })), /size: "post"/);
    // an unexpected error is a 500
    await assert.rejects(handleDesign({ method: "POST" }, {}, ["design"], { ...helpers({}), readJson: async () => { throw new Error("boom"); } }), /boom/);
    // an answer the route sends itself (an unknown design)
    assert.equal(await handleDesign({ method: "GET" }, {}, ["design", "20261027-nosuch"], helpers({})), true);
    assert.equal(sent.at(-1)[0], 404, "the caller still gets its 404");
    // /cutout is not a /design call
    await assert.rejects(handleDesign({ method: "POST" }, {}, ["cutout"], helpers({ photoSet: "../x" })), /photoSet/);
  } finally {
    console.warn = warn;
  }
  assert.equal(lines.length, 3, lines.join("\n"));
  assert.match(lines[0], /^design failed: POST \/design -> HTTP 400: size: "post" \(1080x1350\)/);
  assert.match(lines[1], /^design failed: POST \/design -> HTTP 500: boom$/);
  assert.match(lines[2], /^design failed: GET \/design\/20261027-nosuch -> HTTP 404: design not found/);
});

test("the first render that hit its time limit is run once more; only the first, only a timeout, only once", async () => {
  const logs = [];
  const log = (m) => logs.push(m);
  // first + timeout -> the second run's result
  let calls = 0;
  const stalls = async () => {
    calls++;
    if (calls === 1) throw timeoutError({ launchMs: null, renderMs: null, writeMs: null, failedIn: "launch" });
    return { bytes: 1 };
  };
  assert.deepEqual(await retryFirstTimeout(stalls, { first: true, log }), { bytes: 1 });
  assert.equal(calls, 2);
  assert.match(logs[0], /the first render of this process timed out \(launch -, render -, write -; stopped in launch\); trying once more/);
  // first + timeout twice -> the second error, marked as retried; never a third run
  calls = 0;
  const stuck = async () => {
    calls++;
    throw timeoutError({ failedIn: "render" });
  };
  const err = await retryFirstTimeout(stuck, { first: true, log }).catch((e) => e);
  assert.equal(calls, 2);
  assert.equal(err.retried, true);
  assert.equal(err.renderTimeout, true);
  // not the first render -> no retry
  calls = 0;
  await assert.rejects(retryFirstTimeout(stuck, { first: false, log }), (e) => e.renderTimeout && !e.retried);
  assert.equal(calls, 1);
  // another kind of error -> no retry, even for the first render
  calls = 0;
  const bad = async () => {
    calls++;
    throw new UserError("the PNG is 9.0 MB");
  };
  await assert.rejects(retryFirstTimeout(bad, { first: true, log }), /9\.0 MB/);
  assert.equal(calls, 1);
  // a render that works is run once
  calls = 0;
  assert.deepEqual(await retryFirstTimeout(async () => (calls++, { ok: true }), { first: true, log }), { ok: true });
  assert.equal(calls, 1);
  assert.equal(logs.length, 2, "one retry line per retried render (the stalled one and the stuck one)");
});

test("Chrome's priority: the real constant, a failure logged once, and a process that really gets lowered", async () => {
  // the constant is the lowest that exists (PRIORITY_LOWEST does not: it made every call throw, unseen)
  assert.equal(os.constants.priority.PRIORITY_LOWEST, undefined);
  assert.equal(typeof os.constants.priority.PRIORITY_LOW, "number");
  const used = [];
  assert.equal(makePriorityLowerer({ set: (pid, p) => used.push([pid, p]), warn: () => assert.fail("no warning when it works") })(4242), true);
  assert.deepEqual(used, [[4242, os.constants.priority.PRIORITY_LOW]]);
  // a refusal is logged once, however often it happens, and says why
  const warned = [];
  const lower = makePriorityLowerer({ set: () => { throw new Error("access denied"); }, warn: (m) => warned.push(m) });
  assert.deepEqual([lower(1), lower(2), lower(3)], [false, false, false]);
  assert.equal(warned.length, 1);
  assert.match(warned[0], /could not lower Chrome's CPU priority \(pid 1\): access denied; Chrome runs at normal priority/);
  // no code in src asks for the constant that does not exist
  const offenders = [];
  const walk = (d) => {
    for (const f of fs.readdirSync(d, { withFileTypes: true })) {
      const p = path.join(d, f.name);
      if (f.isDirectory()) walk(p);
      else if (/\.m?js$/.test(f.name) && fs.readFileSync(p, "utf8").includes("PRIORITY_LOWEST")) offenders.push(p);
    }
  };
  walk(SRC);
  assert.deepEqual(offenders, []);
  // a real process: after lowering, the OS reports the lowest priority (Windows: the idle class, Linux: nice 19)
  const child = spawn(process.execPath, ["-e", "setTimeout(() => {}, 15000)"], { stdio: "ignore" });
  try {
    await new Promise((r) => setTimeout(r, 300));
    assert.equal(os.getPriority(child.pid) < os.constants.priority.PRIORITY_LOW, true, "it starts at a normal priority");
    assert.equal(makePriorityLowerer()(child.pid), true);
    assert.equal(os.getPriority(child.pid), os.constants.priority.PRIORITY_LOW);
  } finally {
    child.kill();
  }
});
