// The Telegram webhook guard (n8n/service/webhook-guard.mjs) against a fake Telegram and a fake n8n API: nothing here touches the network, n8n or the real bot.
//   node --test n8n/test/webhook-guard.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { check, problemsOf, readToken, MESSAGES } from "../service/webhook-guard.mjs";

const TOKEN = "123456:SECRET_TEST_TOKEN_do_not_leak";
const HOOK = "wh-abc-123";
const PUBLIC = "https://rs.example.net";

function world({ info, afterReset, workflows } = {}) {
  const w = { calls: [], infos: [info], sent: [], active: true };
  const fetchFn = async (url, opts = {}) => {
    const u = String(url);
    const body = opts.body ? JSON.parse(opts.body) : undefined;
    w.calls.push(`${opts.method || "GET"} ${u.replace(TOKEN, "[token]")}`);
    const reply = (obj, status = 200) => ({ ok: status < 400, status, text: async () => JSON.stringify(obj) });
    if (u.includes("/getWebhookInfo")) return reply({ ok: true, result: w.infos.length > 1 ? w.infos.shift() : w.infos[0] });
    if (u.includes("/deleteWebhook")) { w.deleted = true; w.infos = [{ url: "", pending_update_count: 2 }]; return reply({ ok: true, result: true }); }
    if (u.includes("/sendMessage")) { w.sent.push(body); return reply({ ok: true, result: { message_id: 1 } }); }
    if (u.endsWith("/workflows?limit=250")) return reply({ data: workflows ?? [{ id: "wf1", name: "RS Inbound" }, { id: "wf2", name: "RS Send" }] });
    if (u.endsWith("/workflows/wf1")) return reply({ id: "wf1", nodes: [{ type: "n8n-nodes-base.telegramTrigger", webhookId: HOOK }] });
    if (u.endsWith("/workflows/wf1/deactivate")) { w.active = false; return reply({}); }
    if (u.endsWith("/workflows/wf1/activate")) { w.active = true; if (afterReset) w.infos = [afterReset]; return reply({}); }
    return reply({}, 404);
  };
  return { w, fetchFn };
}
const good = { url: `${PUBLIC}/webhook/${HOOK}/webhook`, pending_update_count: 0 };
const run = (env, extra = {}) => {
  const logs = [];
  const statePath = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "guard-")), "state.json");
  const p = check({ n8nUrl: "http://n8n.test", n8nKey: "KEY_TEST", token: TOKEN, tgBase: "http://tg.test", publicUrl: PUBLIC, statePath, resetWaitMs: 0, log: (m) => logs.push(m),
    fetchFn: env.fetchFn, ...extra });
  return p.then((r) => ({ r, logs, statePath }));
};

test("a webhook that points at RS Inbound with no recent error is left alone", async () => {
  const e = world({ info: good });
  const { r } = await run(e);
  assert.equal(r.status, "ok");
  assert.equal(e.w.sent.length, 0);
  assert.ok(!e.w.calls.some((c) => c.includes("deactivate")));
});

test("a wrong webhook is reset through RS Inbound, checked again, and Hassan is told once, in Arabic", async () => {
  const e = world({ info: { url: "https://old.example.net/webhook/zzz/webhook", pending_update_count: 4 }, afterReset: good });
  const { r, logs, statePath } = await run(e);
  assert.equal(r.status, "healed");
  assert.deepEqual(e.w.calls.filter((c) => c.includes("deactivate") || c.includes("/activate")).map((c) => c.split(" ")[1].split("/").pop()), ["deactivate", "activate"]);
  assert.equal(e.w.sent.length, 1);
  assert.equal(e.w.sent[0].text, MESSAGES.healed);
  assert.equal(e.w.sent[0].chat_id, "<TELEGRAM_CHAT_ID>");
  assert.ok(/[؀-ۿ]/.test(e.w.sent[0].text) && !/[A-Za-z]/.test(e.w.sent[0].text));          // Arabic only
  assert.ok(!logs.join("\n").includes(TOKEN) && !e.w.calls.join("\n").includes("SECRET_TEST"));         // the token never reaches a log
  const again = await run(world({ info: { url: "", pending_update_count: 0 }, afterReset: good }), { statePath });      // the same kind of problem within the gap: not told again
  assert.equal(again.r.status, "healed");
  assert.equal(again.r.alerted, false);
});

test("a reset that does not help is reported as broken", async () => {
  const bad = { url: "", pending_update_count: 9 };
  const e = world({ info: bad, afterReset: bad });
  const { r } = await run(e);
  assert.equal(r.status, "broken");
  assert.equal(e.w.sent[0].text, MESSAGES.broken);
});

test("a recent delivery error counts, an old one does not", () => {
  const now = Date.now();
  const exp = { path: `/webhook/${HOOK}/webhook`, base: PUBLIC };
  assert.deepEqual(problemsOf({ ...good, last_error_date: Math.floor((now - 5 * 60000) / 1000), last_error_message: "Connection timed out" }, exp, now).length, 1);
  assert.deepEqual(problemsOf({ ...good, last_error_date: Math.floor((now - 120 * 60000) / 1000) }, exp, now), []);
  assert.equal(problemsOf({ url: "" }, exp, now).length, 1);
  assert.equal(problemsOf({ url: `https://other.example/webhook/${HOOK}/webhook` }, exp, now).length, 1);
});

test("without a token or without RS Inbound nothing is changed and nothing is sent", async () => {
  const e = world({ info: good });
  const none = await check({ n8nUrl: "http://n8n.test", n8nKey: "K", token: null, fetchFn: e.fetchFn, log: () => {} });
  assert.equal(none.status, "cannot_check");
  assert.equal(e.w.calls.length, 0);
  const e2 = world({ info: good, workflows: [{ id: "x", name: "something else" }] });
  const r2 = await run(e2);
  assert.equal(r2.r.status, "cannot_check");
  assert.equal(e2.w.sent.length, 0);
});

test("the token comes from the environment or from the file in the home folder, never from anywhere else", () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), "home-"));
  assert.equal(readToken({}, home), null);
  fs.writeFileSync(path.join(home, ".rs-telegram-token"), "  abc:def  \nignored\n");
  assert.equal(readToken({}, home), "abc:def");
  assert.equal(readToken({ RS_TELEGRAM_TOKEN: "env:tok" }, home), "env:tok");
});

test("Notepad's '.rs-telegram-token.txt' (with or without a BOM) is read too; the name without .txt wins", () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), "home-"));
  fs.writeFileSync(path.join(home, ".rs-telegram-token.txt"), "﻿txt:tok\r\n");
  assert.equal(readToken({}, home), "txt:tok");
  fs.writeFileSync(path.join(home, ".rs-telegram-token"), "plain:tok\n");
  assert.equal(readToken({}, home), "plain:tok");
});

test("--test-heal: deletes the webhook, heals through RS Inbound, sends no alert, writes no alert memory, never logs the token", async () => {
  const e = world({ info: good, afterReset: good });
  const { r, logs, statePath } = await run(e, { healTest: true });
  assert.equal(e.w.deleted, true);
  assert.equal(r.status, "healed");
  assert.deepEqual(e.w.calls.filter((c) => c.includes("deactivate") || c.includes("/activate")).map((c) => c.split(" ")[1].split("/").pop()), ["deactivate", "activate"]);
  assert.equal(e.w.sent.length, 0);
  assert.equal(fs.existsSync(statePath), false);
  assert.ok(logs.some((l) => l.startsWith("TEST:")) && logs.some((l) => l.includes("webhook healed") && l.includes("no last_error")));
  assert.ok(!logs.join("\n").includes(TOKEN) && !logs.join("\n").includes(HOOK));         // neither the token nor n8n's webhook id reach the log
});

test("--test-heal that cannot heal reports broken, still without an alert", async () => {
  const e = world({ info: good, afterReset: { url: "", pending_update_count: 2 } });
  const { r } = await run(e, { healTest: true });
  assert.equal(r.status, "broken");
  assert.equal(e.w.sent.length, 0);
});

test("the normal 'ok' log line says where the webhook points, the pending count and the last error, without the webhook id", async () => {
  const e = world({ info: { ...good, pending_update_count: 3 } });
  const { logs } = await run(e);
  const line = logs.find((l) => l.startsWith("webhook ok"));
  assert.ok(line.includes(PUBLIC) && line.includes("pending 3") && line.includes("no last_error") && !line.includes(HOOK));
});
