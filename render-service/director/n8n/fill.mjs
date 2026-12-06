// Turns a build (1-telegram-to-reel.json) into the body of an n8n update, or a backup export back into one.
//   node director/n8n/fill.mjs --live <export.json> --out <body.json>        update body for Reel v2 bot 1: the build, with the
//        credentials, node ids, webhook ids, Hassan's chat id and Reel v2 bot 3's id taken from the live export
//   node director/n8n/fill.mjs --restore <backup.json> --out <body.json>     the body that puts a backup export back
// The body holds exactly what n8n's PUT /workflows/:id takes: name, nodes, connections, settings. The export is read from
// n8n through the relay first (GET /workflows/<id> -> a file in director/n8n/local/backups/), so it is always the live
// state; nothing here talks to n8n and nothing secret is printed (credential ids stay in the files).
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const read = (f) => JSON.parse(fs.readFileSync(f, "utf8"));

/** What n8n's update takes from an export or a build. */
export const bodyOf = (wf) => ({ name: wf.name, nodes: wf.nodes, connections: wf.connections, settings: wf.settings ?? { executionOrder: "v1" } });

const needsAuth = (n) => n.parameters?.authentication === "genericCredentialType" || /telegram|lmChat/i.test(n.type);

/**
 * The build filled from the live export. Existing nodes keep the live ids, webhook ids and credentials; new nodes get the
 * credential their kind of node uses in the live workflow (Render's header auth for the HTTP nodes, the Telegram bot for
 * the Telegram ones, Groq for the model). Returns { body, report } or throws when something would be left unfilled.
 */
export function fill(build, live) {
  const liveByName = new Map(live.nodes.map((n) => [n.name, n]));
  // credential per node type, from the live workflow
  const byType = new Map();
  for (const n of live.nodes) if (n.credentials && !byType.has(n.type)) byType.set(n.type, n.credentials);
  const chatId = liveByName.get("Telegram Trigger")?.parameters?.additionalFields?.chatIds;
  const bot3 = liveByName.get("design_post")?.parameters?.workflowId?.value;
  if (!chatId || !/^-?\d+$/.test(String(chatId))) throw new Error("the live export has no Telegram chat id on its Telegram Trigger");
  if (!bot3 || /REEL_BOT_3_ID/.test(bot3)) throw new Error("the live export has no Reel v2 bot 3 id on design_post");
  const report = { kept: 0, added: [], removed: [], changed: [] };
  const nodes = build.nodes.map((b) => {
    const old = liveByName.get(b.name);
    const n = JSON.parse(JSON.stringify(b).replaceAll("CHAT_ID_HERE", String(chatId)).replaceAll("REEL_BOT_3_ID", bot3));
    if (old) {
      n.id = old.id;
      if (old.webhookId) n.webhookId = old.webhookId;
      if (old.credentials) n.credentials = old.credentials;
      report.kept++;
      // n8n's export orders keys its own way: compare the content, not the text
      const strip = ({ id, webhookId, credentials, position, ...rest }) => JSON.stringify(rest, (k, v) => (v && typeof v === "object" && !Array.isArray(v) ? Object.fromEntries(Object.entries(v).sort(([x], [y]) => (x < y ? -1 : 1))) : v));
      if (strip(old) !== strip(n)) report.changed.push(n.name);
    } else {
      const cred = byType.get(b.type);
      if (cred) n.credentials = cred;
      report.added.push(n.name);
    }
    return n;
  });
  report.removed = live.nodes.filter((o) => !build.nodes.some((b) => b.name === o.name)).map((o) => o.name);
  const names = nodes.map((n) => n.name);
  if (new Set(names).size !== names.length) throw new Error("two nodes with one name");
  if (new Set(nodes.map((n) => n.id)).size !== nodes.length || nodes.some((n) => !n.id)) throw new Error("a node without a unique id");
  const lacking = nodes.filter((n) => needsAuth(n) && !n.credentials).map((n) => n.name);
  if (lacking.length) throw new Error(`no credential for: ${lacking.join(", ")}`);
  const body = bodyOf({ ...build, nodes, settings: live.settings ?? build.settings });
  const text = JSON.stringify(body);
  if (/CHAT_ID_HERE|REEL_BOT_3_ID/.test(text)) throw new Error("a placeholder is still in the body");
  for (const [from, outs] of Object.entries(body.connections)) {
    if (!names.includes(from)) throw new Error(`a connection starts at a node that does not exist: ${from}`);
    for (const t of Object.values(outs).flat(2)) if (!names.includes(t.node)) throw new Error(`a connection ends at a node that does not exist: ${t.node}`);
  }
  return { body, report };
}

/** The body that puts an export back as it was (what a restore sends). */
export function restore(backup) {
  if (!backup?.nodes?.length || !backup.connections) throw new Error("not a workflow export");
  return bodyOf(backup);
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const arg = (k) => {
    const i = process.argv.indexOf(`--${k}`);
    return i > 0 ? process.argv[i + 1] : null;
  };
  const out = arg("out");
  if (!out) throw new Error("--out <file> is required");
  if (arg("restore")) {
    const body = restore(read(arg("restore")));
    fs.writeFileSync(out, JSON.stringify(body, null, 2));
    console.log(`restore body: "${body.name}", ${body.nodes.length} nodes -> ${out}`);
  } else if (arg("live")) {
    const { body, report } = fill(read(path.join(HERE, "1-telegram-to-reel.json")), read(arg("live")));
    fs.writeFileSync(out, JSON.stringify(body, null, 2));
    console.log(`update body: "${body.name}", ${body.nodes.length} nodes -> ${out}`);
    console.log(`  kept ${report.kept} (ids and credentials from the live workflow), changed: ${report.changed.length ? report.changed.join(", ") : "none"}`);
    console.log(`  added ${report.added.length}: ${report.added.join(", ") || "none"}`);
    console.log(`  removed ${report.removed.length}: ${report.removed.join(", ") || "none"}`);
  } else throw new Error("--live <export.json> or --restore <backup.json>");
}
