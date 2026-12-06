// The deploy helper: the build filled from a live export keeps what is live (ids, credentials, chat id) and adds what is
// new with the right credential; a backup becomes the body that restores it. Offline, on a stand-in export made from the build.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { bodyOf, fill, restore } from "../../director/n8n/fill.mjs";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const build = JSON.parse(fs.readFileSync(path.join(ROOT, "director", "n8n", "1-telegram-to-reel.json"), "utf8"));
const NEW = ["post_new", "post_edit", "save_background", "Switch builder", "Reply switch", "Document?", "Send outbox document"];
const CRED = { telegramApi: { id: "tgcred0000000001", name: "Reel Studio Bot" }, httpHeaderAuth: { id: "rndcred000000001", name: "Render" }, groqApi: { id: "groqcred00000001", name: "Groq" } };
const credOf = (n) => (/telegram/i.test(n.type) ? { telegramApi: CRED.telegramApi } : /lmChat/i.test(n.type) ? { groqApi: CRED.groqApi } : n.parameters?.authentication === "genericCredentialType" ? { httpHeaderAuth: CRED.httpHeaderAuth } : undefined);
// a live export as n8n gives it: the old nodes with n8n's own ids and credentials, the chat id and Reel v2 bot 3's id filled
const live = {
  id: "<reel-v2-bot-1-id>",
  name: build.name,
  active: true,
  versionId: "v-live",
  settings: { executionOrder: "v1", timezone: "Asia/Baghdad" },
  staticData: null,
  connections: {},
  nodes: build.nodes
    .filter((n) => !NEW.includes(n.name))
    .map((n, i) => {
      const filled = JSON.parse(JSON.stringify(n).replaceAll("CHAT_ID_HERE", "123456789").replaceAll("REEL_BOT_3_ID", "<reel-v2-bot-3-id>"));
      const c = credOf(n);
      // the live Route and agent are the old ones: no «/classic» «/builder» rules, no post builder instructions
      if (n.name === "Route") filled.parameters.rules.values = filled.parameters.rules.values.filter((r) => !["classic", "builder"].includes(r.outputKey));
      if (n.name === "AI Agent") filled.parameters.options.systemMessage = filled.parameters.options.systemMessage.replace(/بوستات القطع[\s\S]*?\n\nالأدوات:/, "الأدوات:");
      return { ...filled, id: `live-id-${i}`, ...(n.webhookId !== undefined ? { webhookId: `live-hook-${i}` } : {}), ...(c ? { credentials: c } : {}) };
    }),
};

test("an update body: old nodes keep their live ids, webhook ids and credentials; new ones get the right credential", () => {
  const { body, report } = fill(build, live);
  assert.deepEqual(Object.keys(body), ["name", "nodes", "connections", "settings"]);
  assert.deepEqual(body.settings, live.settings, "the live settings stay");
  assert.equal(body.nodes.length, build.nodes.length);
  assert.deepEqual(report.added.sort(), [...NEW].sort());
  assert.deepEqual(report.removed, []);
  assert.equal(report.kept, build.nodes.length - NEW.length);
  const liveBy = new Map(live.nodes.map((n) => [n.name, n]));
  for (const n of body.nodes) {
    const old = liveBy.get(n.name);
    if (old) {
      assert.equal(n.id, old.id, `${n.name} keeps its live id`);
      assert.equal(n.webhookId, old.webhookId);
      assert.deepEqual(n.credentials, old.credentials);
    }
  }
  const by = (name) => body.nodes.find((n) => n.name === name);
  for (const name of ["post_new", "post_edit", "save_background", "Switch builder"]) assert.deepEqual(by(name).credentials, { httpHeaderAuth: CRED.httpHeaderAuth }, name);
  assert.deepEqual(by("Send outbox document").credentials, { telegramApi: CRED.telegramApi });
  assert.equal(by("Reply switch").credentials?.telegramApi?.name, "Reel Studio Bot");
  assert.equal(by("Document?").credentials, undefined, "an IF node needs none");
  assert.equal(by("Telegram Trigger").parameters.additionalFields.chatIds, "123456789", "Hassan's chat id from the live trigger");
  assert.equal(by("design_post").parameters.workflowId.value, "<reel-v2-bot-3-id>");
  assert.doesNotMatch(JSON.stringify(body), /CHAT_ID_HERE|REEL_BOT_3_ID/);
  assert.deepEqual(report.changed.sort(), ["AI Agent", "Route"], "only the nodes whose build changed are reported");
});

test("a live export that can't be filled is refused, not guessed", () => {
  assert.throws(() => fill(build, { ...live, nodes: live.nodes.filter((n) => n.name !== "Telegram Trigger") }), /chat id/);
  assert.throws(() => fill(build, { ...live, nodes: live.nodes.map((n) => (n.name === "design_post" ? { ...n, parameters: { ...n.parameters, workflowId: { value: "REEL_BOT_3_ID" } } } : n)) }), /Reel v2 bot 3 id/);
  const noRender = { ...live, nodes: live.nodes.map(({ credentials, ...n }) => (credentials?.httpHeaderAuth ? n : { ...n, credentials })) };
  assert.throws(() => fill(build, noRender), /no credential for/);
});

test("a restore body puts a backup back as it was", () => {
  const backup = { ...live, connections: build.connections };
  const body = restore(backup);
  assert.deepEqual(Object.keys(body), ["name", "nodes", "connections", "settings"]);
  assert.deepEqual(body, bodyOf(backup));
  assert.equal(body.nodes.length, live.nodes.length);
  assert.deepEqual(body.nodes[0].credentials, live.nodes[0].credentials, "credentials come back");
  assert.throws(() => restore({ name: "x" }), /not a workflow export/);
});
