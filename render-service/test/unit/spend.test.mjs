import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

// isolated data dir + caps, set before the modules read their config
const DATA = fs.mkdtempSync(path.join(os.tmpdir(), "spend-test-"));
process.env.DATA_DIR = DATA;
process.env.MAX_JOB_SPEND_USD = "2";
process.env.MAX_DAILY_SPEND_USD = "4";
const spend = await import("../../src/spend.js");
const { urlFileName } = await import("../../src/inputs.js");

test("ledger: estimate counts until settled; failures stay at the estimate; refused requests cost 0", () => {
  const a = spend.reserve({ reelId: "r1", slot: "shotA", kind: "video", model: "MiniMax-H3", estUsd: 0.48 });
  assert.equal(spend.reelSpend("r1"), 0.48);
  spend.settle(a, { status: "succeeded", usd: 0.4 });
  assert.equal(spend.reelSpend("r1"), 0.4);
  const b = spend.reserve({ reelId: "r1", slot: "shotB", kind: "video", model: "MiniMax-H3", estUsd: 0.48 });
  spend.settle(b, { status: "failed" }); // failure billing unconfirmed -> estimate
  const c = spend.reserve({ reelId: "r1", slot: "shotC", kind: "video", model: "MiniMax-H3", estUsd: 0.48 });
  spend.settle(c, { status: "timeout" });
  const d = spend.reserve({ reelId: "r1", slot: "shotC", kind: "video", model: "MiniMax-H3", estUsd: 0.48 });
  spend.settle(d, { status: "not-created", usd: 0 }); // HTTP error on create: no task exists
  assert.equal(spend.reelSpend("r1"), 1.36);
});

test("job cap refuses the generation that would exceed it", () => {
  spend.reserve({ reelId: "r2", slot: "shotA", kind: "video", model: "MiniMax-H3", estUsd: 0.96 });
  spend.reserve({ reelId: "r2", slot: "shotB", kind: "video", model: "MiniMax-H3", estUsd: 0.96 });
  assert.throws(
    () => spend.reserve({ reelId: "r2", slot: "shotC", kind: "video", model: "MiniMax-H3", estUsd: 0.48 }),
    (e) => e.spendCap && /this reel has used \$1\.92 of its \$2\.00 limit/.test(e.message),
  );
});

test("daily cap counts every reel today, and survives a restart (ledger re-read)", () => {
  // today so far: r1 1.36 + r2 1.92 = 3.28; another $0.80 would pass r3's job cap but break the $4 day
  assert.throws(() => spend.reserve({ reelId: "r3", slot: "shotA", kind: "video", model: "MiniMax-H3", estUsd: 0.8 }), (e) => e.spendCap && /\$3\.28 of today's \$4\.00 limit/.test(e.message));
  spend._resetForTests();
  assert.equal(spend.daySpend(), 3.28);
  // another process appending to the ledger is picked up
  fs.appendFileSync(path.join(DATA, "spend", "ledger.jsonl"), JSON.stringify({ op: "reserve", id: "x", ts: Date.now(), day: spend.dayOf(), reelId: "other", estUsd: 0.5 }) + "\n");
  assert.equal(spend.daySpend(), 3.78);
});

test("only a safe file name is kept from a URL (Telegram links carry the bot token)", () => {
  assert.equal(urlFileName("https://api.telegram.org/file/bot123456:AAH-secret_TOKEN/photos/file_12.jpg?x=1"), "file_12.jpg");
  assert.equal(urlFileName("https://cdn.example.com/a/b/"), "b");
  assert.equal(urlFileName("https://cdn.example.com/"), "file");
});

test("the day boundary is Baghdad midnight (UTC+3)", () => {
  assert.equal(spend.dayOf(Date.parse("2026-10-14T20:59:00Z")), "2026-10-14");
  assert.equal(spend.dayOf(Date.parse("2026-10-14T21:00:00Z")), "2026-10-15");
});

