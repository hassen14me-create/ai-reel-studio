// Spend ledger and caps. Append-only JSONL on the data volume; one line per reserve/settle.
// Rules (approved): every generation reserves its estimate before it is created; success settles
// at the reported seconds x price; a failed, timed-out or cancelled task stays at the estimate
// (failure billing is unconfirmed), so the caps never under-count.
import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { config } from "./config.js";
import { UserError } from "./template.js";

const entries = new Map(); // id -> { id, ts, day, reelId, slot, kind, model, estUsd, usd, status, taskId }
let loadedSize = -1;
const ledgerFile = () => path.join(config.spendDir, "ledger.jsonl");

export class SpendCapError extends UserError {
  constructor(msg) {
    super(msg);
    this.spendCap = true;
  }
}

/** Calendar day in the spend time zone (Baghdad: the daily cap resets at local midnight). */
export function dayOf(ts = Date.now()) {
  return new Intl.DateTimeFormat("en-CA", { timeZone: config.spend.timeZone, year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date(ts));
}

// Re-read whenever the file changed: another process (the bake-off CLI) may append to the same ledger.
function load() {
  fs.mkdirSync(config.spendDir, { recursive: true });
  const size = fs.existsSync(ledgerFile()) ? fs.statSync(ledgerFile()).size : 0;
  if (size === loadedSize) return;
  loadedSize = size;
  entries.clear();
  if (!size) return;
  for (const line of fs.readFileSync(ledgerFile(), "utf8").split("\n")) {
    if (!line.trim()) continue;
    try {
      const r = JSON.parse(line);
      if (r.op === "reserve") entries.set(r.id, { ...r, usd: null, status: "reserved" });
      else if (r.op === "settle" && entries.has(r.id)) Object.assign(entries.get(r.id), { usd: r.usd, status: r.status, taskId: r.taskId ?? entries.get(r.id).taskId });
    } catch {
      /* skip a torn line */
    }
  }
}

const append = (rec) => {
  load(); // pick up other writers first, so marking our write as seen can't hide theirs
  fs.appendFileSync(ledgerFile(), JSON.stringify({ ...rec, at: new Date().toISOString() }) + "\n");
  loadedSize = fs.statSync(ledgerFile()).size; // our own write is already in memory
};
// what an entry counts as: the settled amount once known, the estimate until then
const counted = (e) => (e.usd === null || e.usd === undefined ? e.estUsd : e.usd);
const sum = (list) => Math.round(list.reduce((s, e) => s + counted(e), 0) * 10000) / 10000;

export function reelSpend(reelId) {
  load();
  return sum([...entries.values()].filter((e) => e.reelId === reelId));
}

export function daySpend(day = dayOf()) {
  load();
  return sum([...entries.values()].filter((e) => e.day === day));
}

/** Check both caps and reserve the estimate. Throws SpendCapError (a clear, user-facing message). */
export function reserve({ reelId, slot, kind, model, estUsd, detail }) {
  load();
  const reel = reelSpend(reelId);
  const today = daySpend();
  const { maxJobUsd, maxDailyUsd } = config.spend;
  const usd = (n) => `$${n.toFixed(2)}`;
  if (reel + estUsd > maxJobUsd + 1e-9) {
    throw new SpendCapError(`spend cap: this reel has used ${usd(reel)} of its ${usd(maxJobUsd)} limit (MAX_JOB_SPEND_USD); the next ${slot} generation (${usd(estUsd)}) would exceed it`);
  }
  if (today + estUsd > maxDailyUsd + 1e-9) {
    throw new SpendCapError(`spend cap: ${usd(today)} of today's ${usd(maxDailyUsd)} limit is used (MAX_DAILY_SPEND_USD, resets at midnight ${config.spend.timeZone}); the next ${slot} generation (${usd(estUsd)}) would exceed it`);
  }
  const e = { op: "reserve", id: crypto.randomUUID(), ts: Date.now(), day: dayOf(), reelId, slot, kind, model, estUsd, detail };
  append(e);
  entries.set(e.id, { ...e, usd: null, status: "reserved" });
  return e.id;
}

/** Settle a reservation. status: "succeeded" (usd = reported cost) or "failed"/"timeout"/"cancelled" (stays at the estimate). */
export function settle(id, { status, usd, taskId }) {
  load();
  const before = entries.get(id);
  if (!before) return;
  // "not-created": the API refused the request, so no task exists and nothing can be billed
  const amount = (status === "succeeded" || status === "not-created") && Number.isFinite(usd) ? usd : before.estUsd;
  append({ op: "settle", id, status, usd: amount, taskId });
  const e = entries.get(id); // append() may have re-read the ledger
  if (e) Object.assign(e, { usd: amount, status, taskId: taskId ?? e.taskId });
}

export function spendSummary() {
  load();
  const today = dayOf();
  const todays = [...entries.values()].filter((e) => e.day === today);
  return {
    day: today,
    timeZone: config.spend.timeZone,
    todayUsd: daySpend(today),
    generationsToday: todays.length,
    unsettledToday: todays.filter((e) => e.status === "reserved").length,
    caps: { maxJobUsd: config.spend.maxJobUsd, maxDailyUsd: config.spend.maxDailyUsd },
  };
}

/** Test hook: forget in-memory state so a changed DATA_DIR is re-read. */
export function _resetForTests() {
  entries.clear();
  loadedSize = -1;
}
