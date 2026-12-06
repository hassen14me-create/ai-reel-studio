// Keeps the Telegram webhook of the RS bot honest. On every start of n8n and every hour after it asks Telegram (getWebhookInfo) where it sends the bot's updates and whether it
// can deliver them; when that is wrong (no webhook, another URL than RS Inbound's, or Telegram reporting delivery errors) it re-registers it by deactivating and activating
// RS Inbound through the n8n API (n8n deletes the webhook when a workflow is deactivated and sets it again when it is activated), checks again, and tells Hassan in Telegram,
// in Arabic: "fixed" or "could not fix". The same problem is told once per `alert_gap_h` hours, not every hour. Nothing here ever prints or logs the bot token or the n8n key.
//   node webhook-guard.mjs --once            one check, then exit (0: fine or healed, 1: wrong and not healed, 2: cannot check)
//   node webhook-guard.mjs --loop [minutes]  wait for n8n, check, then check every `minutes` (default 60) until stopped (the launcher runs this one)
//   node webhook-guard.mjs --test-heal       one-off live proof: deletes the webhook on Telegram first, then the normal check-and-heal; no alert is sent (same exit codes as --once)
// The bot token is not in n8n's reach (it is stored encrypted in an n8n credential), so it is read from the file ~/.rs-telegram-token (or ~/.rs-telegram-token.txt; Hassan's own file, one line) or the
// environment variable RS_TELEGRAM_TOKEN. Without it the guard says so in its log and cannot check; it looks again at the next round, so creating the file is enough.
// Also read: N8N_URL and N8N_API_KEY (the n8n API, Claude's variables), WEBHOOK_URL (n8n's public address, the one Telegram is given), RS_ALERT_CHAT (default Hassan's chat),
// TELEGRAM_API_BASE (tests only).
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

export const ALERT_CHAT = "<TELEGRAM_CHAT_ID>";
export const MESSAGES = {
  healed: "ربط تلجرام كان خربان، وصلحته هسه بنفسي. البوت يشتغل مثل أول.",
  broken: "ربط تلجرام خربان وما قدرت أصلحه بنفسي. البوت ممكن ما يوصله شي لحد ما ينصلح.",
};

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const jsonOf = async (r) => { const t = await r.text(); try { return JSON.parse(t); } catch { return {}; } };

// (Windows Notepad saves the file as ".rs-telegram-token.txt" when the name has no extension of its own, so that name is read too.)
export const TOKEN_FILES = [".rs-telegram-token", ".rs-telegram-token.txt"];
export function readToken(env = process.env, home = os.homedir()) {
  if (env.RS_TELEGRAM_TOKEN && env.RS_TELEGRAM_TOKEN.trim()) return env.RS_TELEGRAM_TOKEN.trim();
  for (const name of TOKEN_FILES) {
    try { const t = fs.readFileSync(path.join(home, name), "utf8").replace(/^﻿/, "").split(/\r?\n/)[0].trim(); if (t) return t; } catch { /* try the next name */ }
  }
  return null;
}

/** A one-line, secret-free description of Telegram's webhook state (host only: the path carries n8n's webhook id). */
export function describeInfo(info) {
  let host = "none";
  try { host = info.url ? new URL(info.url).origin : "none"; } catch { host = "unparsable"; }
  const err = info.last_error_date
    ? `last_error "${String(info.last_error_message || "").slice(0, 80)}" at ${new Date(info.last_error_date * 1000).toISOString().replace("T", " ").slice(0, 19)}Z`
    : "no last_error";
  return `${host}, pending ${info.pending_update_count ?? "?"}, ${err}`;
}

/** What is wrong with Telegram's side, from getWebhookInfo's answer: a list of short reasons (empty when it is fine). */
export function problemsOf(info, expected, now = Date.now(), recentMin = 30) {
  const out = [];
  if (!info.url) out.push("no webhook is registered");
  else {
    if (!info.url.endsWith(expected.path)) out.push("the webhook points at another address than RS Inbound's");
    else if (expected.base && !info.url.startsWith(expected.base)) out.push("the webhook uses another public address than n8n's");
  }
  if (info.last_error_date && now - info.last_error_date * 1000 < recentMin * 60000) out.push("Telegram reports a recent delivery error");
  return out;
}

// healTest: a one-off live proof that healing works. It deletes the webhook on Telegram's side first (pending updates are kept), then runs the normal check-and-heal; it sends
// no alert and writes no alert memory (Hassan should not get a false alarm, and a test must not silence a real alert for the next hours).
export async function check({ n8nUrl, n8nKey, token, tgBase = "https://api.telegram.org", publicUrl = "", alertChat = ALERT_CHAT, statePath, alertGapH = 6, now = Date.now,
  resetWaitMs = 6000, log = () => {}, fetchFn = fetch, healTest = false }) {
  if (!token) { log("no bot token (file ~/.rs-telegram-token or RS_TELEGRAM_TOKEN): cannot check Telegram"); return { status: "cannot_check", problems: ["no token"] }; }
  if (!n8nUrl || !n8nKey) { log("N8N_URL or N8N_API_KEY is not set: cannot check"); return { status: "cannot_check", problems: ["no n8n api"] }; }
  const tg = async (method, body) => jsonOf(await fetchFn(`${tgBase}/bot${token}/${method}`, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {}));
  const api = async (method, p) => { const r = await fetchFn(`${n8nUrl}/api/v1${p}`, { method, headers: { "X-N8N-API-KEY": n8nKey, "Content-Type": "application/json" }, body: method === "POST" ? "{}" : undefined }); if (!r.ok) throw new Error(`n8n ${method} ${p} -> ${r.status}`); return jsonOf(r); };

  const list = (await api("GET", "/workflows?limit=250")).data || [];
  const inbound = list.find((w) => w.name === "RS Inbound");
  if (!inbound) { log("RS Inbound is not in n8n: nothing to guard"); return { status: "cannot_check", problems: ["no RS Inbound"] }; }
  const wf = await api("GET", `/workflows/${inbound.id}`);
  const trig = (wf.nodes || []).find((n) => n.type === "n8n-nodes-base.telegramTrigger");
  if (!trig || !trig.webhookId) { log("RS Inbound has no Telegram trigger with a webhook id"); return { status: "cannot_check", problems: ["no trigger"] }; }
  const expected = { path: `/webhook/${trig.webhookId}/webhook`, base: publicUrl.replace(/\/+$/, "") };

  if (healTest) {
    const del = await tg("deleteWebhook");
    log(`TEST: webhook deleted on purpose (telegram ok=${Boolean(del.ok)})`);
    if (!del.ok) return { status: "error", problems: ["deleteWebhook failed"] };
  }
  const first = (await tg("getWebhookInfo")).result || {};
  let problems = problemsOf(first, expected, now());
  if (!problems.length) { log(`webhook ok: ${describeInfo(first)}; path matches RS Inbound`); return { status: "ok", problems: [], info: describeInfo(first) }; }
  log(`webhook wrong: ${problems.join("; ")} (${describeInfo(first)}); resetting RS Inbound`);

  let healed = false, afterInfo = "";
  try {
    await api("POST", `/workflows/${inbound.id}/deactivate`);
    await sleep(resetWaitMs / 2);
    await api("POST", `/workflows/${inbound.id}/activate`);
    await sleep(resetWaitMs);
    const again = (await tg("getWebhookInfo")).result || {};
    afterInfo = describeInfo(again);
    healed = !problemsOf({ ...again, last_error_date: 0 }, expected, now()).length;      // (an old error message stays on Telegram's side until the next failure: only the URL counts now)
  } catch (e) {
    log(`reset failed: ${e.message}`);
  }
  log(healed ? `webhook healed: ${afterInfo}; path matches RS Inbound` : "webhook still wrong after the reset");
  if (healTest) return { status: healed ? "healed" : "broken", problems, alerted: false, info: afterInfo };

  const key = healed ? "healed" : "broken";
  let state = {};
  try { state = JSON.parse(fs.readFileSync(statePath, "utf8")); } catch { /* first time */ }
  const last = state[key];
  let alerted = false;
  if (!last || now() - last > alertGapH * 3600000) {
    try {
      const r = await tg("sendMessage", { chat_id: alertChat, text: MESSAGES[key] });
      alerted = Boolean(r.ok);
    } catch (e) { log(`alert not sent: ${e.message}`); }
    if (alerted && statePath) { try { fs.mkdirSync(path.dirname(statePath), { recursive: true }); fs.writeFileSync(statePath, JSON.stringify({ ...state, [key]: now() })); } catch { /* the alert went out; only its memory failed */ } }
  }
  return { status: healed ? "healed" : "broken", problems, alerted };
}

async function main() {
  const argv = process.argv.slice(2);
  const loop = argv.includes("--loop");
  const minutes = Number(argv[argv.indexOf("--loop") + 1]) || 60;
  const { N8N_URL, N8N_API_KEY, WEBHOOK_URL, RS_ALERT_CHAT, TELEGRAM_API_BASE } = process.env;
  const stamp = () => new Date().toISOString().replace("T", " ").slice(0, 19);
  const log = (m) => console.log(`${stamp()} ${m}`);
  const statePath = path.join(os.homedir(), ".n8n", "webhook-guard-state.json");
  const healTest = argv.includes("--test-heal");        // one-off live proof of healing; never combined with --loop
  if (healTest && loop) { console.error("--test-heal is a one-off: do not combine it with --loop"); process.exit(2); }
  const once = async () => {
    try {
      return await check({ n8nUrl: N8N_URL, n8nKey: N8N_API_KEY, token: readToken(), tgBase: TELEGRAM_API_BASE || "https://api.telegram.org", publicUrl: WEBHOOK_URL || "",
        alertChat: RS_ALERT_CHAT || ALERT_CHAT, statePath, log, healTest });
    } catch (e) { log(`check failed: ${e.message}`); return { status: "error", problems: [e.message] }; }
  };
  if (!loop) {
    const r = await once();
    process.exit(r.status === "ok" || r.status === "healed" ? 0 : r.status === "cannot_check" ? 2 : 1);
  }
  for (let i = 0; i < 60; i++) {                       // n8n has just started: wait up to 5 minutes for its API
    try { const r = await fetch(`${N8N_URL}/healthz`); if (r.ok) break; } catch { /* not up yet */ }
    await sleep(5000);
  }
  await sleep(10000);                                  // (and a moment for the Telegram trigger to register its webhook)
  for (;;) { await once(); await sleep(minutes * 60000); }
}

if (import.meta.url === new URL(process.argv[1] ? `file:///${process.argv[1].replace(/\\/g, "/")}` : "file:///").href) main();
