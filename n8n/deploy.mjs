// Builds the RS workflows and puts them on the n8n at N8N_URL (key: N8N_API_KEY; neither is printed or stored). Only workflows named "RS ..." are ever touched.
//   node n8n/deploy.mjs --check     build only, and say what would be missing (no writes)
//   node n8n/deploy.mjs --save      create or update, without activating; a missing credential is left for later (nothing can run yet)
//   node n8n/deploy.mjs             create or update, activate, and export to n8n/workflows/
//   node n8n/deploy.mjs --export    only export what is on n8n to n8n/workflows/
// Credentials are named in the flows (RS Telegram, RS Supabase, RS Groq, RS fal, RS Render) and looked up here by name. A plain deploy stops if one is missing.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { FLOWS } from "./flows.mjs";
import { CRED } from "./lib.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const OUT = path.join(HERE, "workflows");
const { N8N_URL, N8N_API_KEY } = process.env;
if (!N8N_URL || !N8N_API_KEY) throw new Error("set N8N_URL and N8N_API_KEY");

async function api(method, route, body) {
  const r = await fetch(`${N8N_URL}/api/v1${route}`, { method, headers: { "X-N8N-API-KEY": N8N_API_KEY, "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
  const text = await r.text();
  if (!r.ok) throw new Error(`${method} ${route}: ${r.status} ${text.slice(0, 800)}`);
  return text ? JSON.parse(text) : null;
}

async function listAll(route) {
  const out = [];
  let cursor = "";
  do {
    const page = await api("GET", `${route}?limit=100${cursor ? `&cursor=${cursor}` : ""}`);
    out.push(...page.data);
    cursor = page.nextCursor ?? "";
  } while (cursor);
  return out;
}

const slug = (name) => name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");

async function exportAll(existing) {
  fs.mkdirSync(OUT, { recursive: true });
  for (const w of existing.filter((x) => x.name.startsWith("RS "))) {
    const { id, name, nodes, connections, settings } = await api("GET", `/workflows/${w.id}`);
    fs.writeFileSync(path.join(OUT, `${slug(name)}.json`), `${JSON.stringify({ id, name, nodes, connections, settings }, null, 2)}\n`);
    console.log("exported", name);
  }
}

// @@name@@ -> the workflow's id, and each credential name -> {id, name}
function resolve(flow, ids, creds, { allowMissing }) {
  const text = JSON.stringify(flow).replace(/@@(RS [^@]+)@@/g, (_, n) => {
    if (!ids[n]) throw new Error(`${flow.name} names a workflow that does not exist: ${n}`);
    return ids[n];
  });
  const out = JSON.parse(text);
  for (const node of out.nodes) {
    for (const c of Object.values(node.credentials ?? {})) {
      if (creds[c.name]) c.id = creds[c.name];
      else if (!allowMissing) throw new Error(`${flow.name}/${node.name}: credential ${c.name} is missing`);
    }
  }
  return out;
}

async function main(mode) {
  const onN8n = await listAll("/workflows");
  if (mode === "--export") return exportAll(onN8n);

  const creds = Object.fromEntries((await listAll("/credentials")).map((c) => [c.name, c.id]));
  const missing = Object.values(CRED).filter((n) => !creds[n]);
  const built = FLOWS().map((f) => f.json());
  console.log(`built ${built.length} workflows, ${built.reduce((a, w) => a + w.nodes.length, 0)} nodes`);
  console.log(missing.length ? `MISSING credentials: ${missing.join(", ")}` : "all five credentials are there");
  if (mode === "--check") return undefined;
  if (missing.length && mode !== "--save") {
    process.exitCode = 1;
    return undefined;
  }

  // Every workflow gets its id first, since they name each other
  const ids = Object.fromEntries(onN8n.filter((w) => w.name.startsWith("RS ")).map((w) => [w.name, w.id]));
  for (const w of built) {
    if (ids[w.name]) continue;
    const made = await api("POST", "/workflows", { name: w.name, nodes: [], connections: {}, settings: { executionOrder: "v1" } });
    ids[w.name] = made.id;
    console.log("created", w.name, made.id);
  }
  for (const w of built) {
    const body = resolve(w, ids, creds, { allowMissing: mode === "--save" });
    if (w.name !== "RS Error") body.settings.errorWorkflow = ids["RS Error"];
    await api("PUT", `/workflows/${ids[w.name]}`, body);
    console.log("saved", w.name);
  }
  if (mode === "--save") return undefined;

  // In this order sub-workflows go first, so every workflow a parent names is already published when the parent goes live. One loop has no such order:
  // RS Agent -> RS Tools -> RS Images -> RS Agent. So the first time, RS Images goes live without its last step, and gets it once RS Agent is live.
  const agentLive = onN8n.some((w) => w.name === "RS Agent" && w.active);
  const images = resolve(built.find((w) => w.name === "RS Images"), ids, creds, { allowMissing: false });
  images.settings.errorWorkflow = ids["RS Error"];
  if (!agentLive) {
    const cut = structuredClone(images);
    cut.nodes = cut.nodes.filter((n) => n.name !== "Run Agent");
    delete cut.connections["Tell Agent"];
    await api("PUT", `/workflows/${ids["RS Images"]}`, cut);
  }
  for (const w of built) {
    await api("POST", `/workflows/${ids[w.name]}/activate`);
    console.log("active", w.name);
  }
  if (!agentLive) {
    await api("PUT", `/workflows/${ids["RS Images"]}`, images);
    await api("POST", `/workflows/${ids["RS Images"]}/activate`);
    console.log("active RS Images, with its last step");
  }
  return exportAll(await listAll("/workflows"));
}

await main(process.argv[2]);
