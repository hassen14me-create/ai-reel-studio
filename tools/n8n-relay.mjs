// Local relay to the n8n public API, so local tools can manage the Reel Studio workflows without ever seeing the key.
//   node tools/n8n-relay.mjs        -> http://127.0.0.1:18679/<API path>, e.g. GET /workflows
// The key is read once from %USERPROFILE%\.n8n-api-key (N8N_API_KEY_FILE overrides), kept in memory, never printed.
// Rules, checked here before anything reaches n8n (a workflow's name is looked up in n8n itself, not taken from the request):
//   - GET: anything.
//   - Workflows named "Reel v2 bot...": create, update (the name must keep the prefix), activate, deactivate, archive,
//     unarchive. Delete needs ?confirm=<the same id>; Claude asks Hassan in chat before every delete.
//   - Every other workflow, every credential, and every other write: refused.
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";

export const PREFIX = "Reel v2 bot";
const isReel = (name) => typeof name === "string" && name.startsWith(PREFIX);

/** Decide one request. lookupName(id) returns the workflow's current name in n8n (null if none). null = allowed. */
export async function decide(method, pathname, query, body, lookupName) {
  if (method === "GET") return null;
  if (method === "POST" && pathname === "/workflows") return isReel(body?.name) ? null : `only workflows named "${PREFIX}..." can be created`;
  const one = /^\/workflows\/([\w-]+)$/.exec(pathname);
  const action = /^\/workflows\/([\w-]+)\/(activate|deactivate|archive|unarchive)$/.exec(pathname);
  const id = (one ?? action)?.[1];
  if (!id || !((one && ["PUT", "DELETE"].includes(method)) || (action && method === "POST"))) return "not allowed by the relay";
  if (!isReel(await lookupName(id))) return "not a Reel Studio workflow";
  if (method === "PUT" && !isReel(body?.name)) return `the name must keep starting with "${PREFIX}"`;
  if (method === "DELETE" && query.get("confirm") !== id) return "delete needs ?confirm=<id>, after Hassan approved it in chat";
  return null;
}

function readKey(file) {
  let key;
  try {
    key = fs.readFileSync(file, "utf8").trim();
  } catch {
    throw new Error(`no API key file at ${file}`);
  }
  if (!/^[\w.-]{20,}$/.test(key)) throw new Error(`${file} does not hold an n8n API key`);
  return key;
}

export async function startRelay({ base, port, keyFile, log = console.log }) {
  const key = readKey(keyFile);
  const n8n = (method, p, body) =>
    fetch(base + p, {
      method,
      headers: { "X-N8N-API-KEY": key, accept: "application/json", ...(body ? { "content-type": "application/json" } : {}) },
      body,
    });
  const lookupName = async (id) => {
    const r = await n8n("GET", `/workflows/${id}`);
    return r.ok ? (await r.json()).name : null;
  };
  const server = http.createServer(async (req, res) => {
    const url = new URL(req.url, "http://relay");
    const chunks = [];
    for await (const c of req) chunks.push(c);
    const raw = Buffer.concat(chunks).toString("utf8");
    let status;
    try {
      let body = null;
      if (raw) {
        try {
          body = JSON.parse(raw);
        } catch {
          throw Object.assign(new Error("the body must be JSON"), { status: 400 });
        }
      }
      const refused = await decide(req.method, url.pathname, url.searchParams, body, lookupName);
      if (refused) throw Object.assign(new Error(`refused by the relay: ${refused}`), { status: 403 });
      url.searchParams.delete("confirm");
      const r = await n8n(req.method, url.pathname + (url.search || ""), raw || undefined);
      status = r.status;
      res.writeHead(r.status, { "content-type": r.headers.get("content-type") ?? "application/json" });
      res.end(await r.text());
    } catch (e) {
      status = e.status ?? 502;
      res.writeHead(status, { "content-type": "text/plain" });
      res.end(`${e.message}\n`);
    }
    log(`${new Date().toISOString()} ${req.method} ${url.pathname} -> ${status}`);
  });
  return await new Promise((resolve) => server.listen(port, "127.0.0.1", () => resolve(server)));
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) {
  const port = Number(process.env.N8N_RELAY_PORT ?? 18679);
  try {
    await startRelay({
      base: process.env.N8N_API_BASE ?? "https://<vps-host>/api/v1",
      port,
      keyFile: process.env.N8N_API_KEY_FILE ?? path.join(os.homedir(), ".n8n-api-key"),
    });
    console.log(`n8n relay on 127.0.0.1:${port} (key in memory; only "${PREFIX}..." workflows can change)`);
  } catch (e) {
    console.error(e.message);
    process.exit(1);
  }
}
