// Small helpers that write n8n workflow JSON (n8n 2.40.7), so the flows in flows.mjs read as a list of steps. Credentials are named here and resolved to
// ids by deploy.mjs; other workflows are named as WF(name) and resolved the same way. Node ids come from the names, so a rebuild keeps them (the Telegram
// webhook's secret is made from the workflow id and the trigger's node id).
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));

export const MEDIA = "<PROJECT_ROOT>/render-service/data/media";
export const RENDER = "http://127.0.0.1:8765";
export const CRED = { telegram: "RS Telegram", postgres: "RS Supabase", groq: "RS Groq", fal: "RS fal", render: "RS Render" };

const uuid = (s) => crypto.createHash("sha1").update(s).digest("hex").replace(/^(.{8})(.{4})(.{4})(.{4})(.{12}).*/, "$1-$2-$3-$4-$5");

// The body of a Code node from n8n/code: "//#include lib/x.js" lines are replaced by that file (a Code node cannot import).
export function codeBody(file) {
  const read = (f) => fs.readFileSync(path.join(HERE, "code", f), "utf8").replace(/\r\n/g, "\n");
  return read(file)
    .replace(/^\/\/#include (.+)$/gm, (_, f) => read(f.trim()).trimEnd())
    .replace(/__MEDIA__/g, MEDIA);
}

export const WF = (name) => ({ __rl: true, mode: "id", value: `@@${name}@@`, cachedResultName: name });
const pgCred = { postgres: { name: CRED.postgres } };
const tgCred = { telegramApi: { name: CRED.telegram } };

export class Flow {
  constructor(name, settings = {}) {
    this.name = name;
    this.settings = { executionOrder: "v1", ...settings };
    this.nodes = [];
    this.connections = {};
  }

  add(name, type, typeVersion, parameters, extra = {}) {
    if (this.nodes.some((n) => n.name === name)) throw new Error(`${this.name}: two nodes named ${name}`);
    this.nodes.push({ id: uuid(`${this.name}/${name}`), name, type, typeVersion, position: [0, 0], parameters, ...extra });
    return name;
  }

  // ---------- plain nodes ----------
  code(name, file, extra = {}) {
    return this.add(name, "n8n-nodes-base.code", 2, { language: "javaScript", mode: "runOnceForAllItems", jsCode: codeBody(file) }, extra);
  }

  // params: a JS expression giving the array of query values ("[$json.a, null]"); never holds a closing double brace
  pg(name, query, params, extra = {}) {
    if (params && params.includes("}}")) throw new Error(`${name}: a double closing brace ends the expression early`);
    return this.add(name, "n8n-nodes-base.postgres", 2.6, { operation: "executeQuery", query: query.trim(), options: params ? { queryReplacement: `={{ ${params} }}` } : {} },
      { credentials: pgCred, alwaysOutputData: true, ...extra });
  }

  iff(name, expr, extra = {}) {
    return this.add(name, "n8n-nodes-base.if", 2.2, {
      conditions: { options: { caseSensitive: true, leftValue: "", typeValidation: "loose", version: 2 }, combinator: "and",
        conditions: [{ id: uuid(`${this.name}/${name}/c`), leftValue: `={{ !!(${expr}) }}`, rightValue: "", operator: { type: "boolean", operation: "true", singleValue: true } }] },
      options: {},
    }, extra);
  }

  // outputs in the order of keys; other: one more output for anything else
  sw(name, expr, keys, { other = false } = {}) {
    return this.add(name, "n8n-nodes-base.switch", 3.2, {
      mode: "rules",
      rules: { values: keys.map((k) => ({ renameOutput: true, outputKey: k, conditions: {
        options: { caseSensitive: true, leftValue: "", typeValidation: "loose", version: 2 }, combinator: "and",
        conditions: [{ id: uuid(`${this.name}/${name}/${k}`), leftValue: `={{ ${expr} }}`, rightValue: k, operator: { type: "string", operation: "equals" } }] } })) },
      options: other ? { fallbackOutput: "extra" } : {},
    });
  }

  wait(name, seconds) {
    return this.add(name, "n8n-nodes-base.wait", 1.1, { resume: "timeInterval", amount: seconds, unit: "seconds" }, { webhookId: uuid(`${this.name}/${name}/w`) });
  }

  stop(name, messageExpr) {
    return this.add(name, "n8n-nodes-base.stopAndError", 1, { errorType: "errorMessage", errorMessage: messageExpr });
  }

  readFile(name, pathExpr, extra = {}) {
    return this.add(name, "n8n-nodes-base.readWriteFile", 1, { operation: "read", fileSelector: pathExpr, options: { dataPropertyName: "data" } }, extra);
  }

  writeFile(name, pathExpr, extra = {}) {
    return this.add(name, "n8n-nodes-base.readWriteFile", 1, { operation: "write", fileName: pathExpr, dataPropertyName: "data", options: {} }, extra);
  }

  toBase64(name) {
    return this.add(name, "n8n-nodes-base.extractFromFile", 1, { operation: "binaryToPropery", binaryPropertyName: "data", destinationKey: "b64", options: {} });
  }

  // ---------- HTTP ----------
  // The render service, with its secret in the RS Render credential
  svc(name, method, urlPath, bodyExpr, extra = {}, timeout = 60000) {
    return this.add(name, "n8n-nodes-base.httpRequest", 4.2, {
      method, url: urlPath.startsWith("=") ? `=${RENDER}${urlPath.slice(1)}` : `${RENDER}${urlPath}`,
      authentication: "genericCredentialType", genericAuthType: "httpHeaderAuth",
      ...(bodyExpr ? { sendBody: true, contentType: "json", specifyBody: "json", jsonBody: bodyExpr } : {}),
      options: { timeout },
    }, { credentials: { httpHeaderAuth: { name: CRED.render } }, ...extra });
  }

  fal(name, method, url, bodyExpr, extra = {}) {
    return this.add(name, "n8n-nodes-base.httpRequest", 4.2, {
      method, url, authentication: "genericCredentialType", genericAuthType: "httpHeaderAuth",
      ...(bodyExpr ? { sendBody: true, contentType: "json", specifyBody: "json", jsonBody: bodyExpr } : {}),
      options: { timeout: 60000 },
    }, { credentials: { httpHeaderAuth: { name: CRED.fal } }, ...extra });
  }

  // ---------- Telegram (RS Inbound, RS Send and RS Error only) ----------
  tg(name, parameters, extra = {}) {
    // (a fixed webhookId, or n8n makes a new one on every save and every export differs from the last for nothing)
    return this.add(name, "n8n-nodes-base.telegram", 1.2, parameters, { credentials: tgCred, webhookId: uuid(`${this.name}/${name}/tg`), ...extra });
  }

  // ---------- sub-workflows ----------
  // wait false: start it and go on, and its failure stays its own
  run(name, workflow, { wait = true, each = false, ...extra } = {}) {
    return this.add(name, "n8n-nodes-base.executeWorkflow", 1.2, {
      source: "database", workflowId: WF(workflow), mode: each ? "each" : "once",
      workflowInputs: { mappingMode: "defineBelow", value: {}, matchingColumns: [], schema: [], attemptToConvertTypes: false, convertFieldsToString: false },
      options: { waitForSubWorkflow: wait },
    }, extra);
  }

  subIn(name = "In") {
    return this.add(name, "n8n-nodes-base.executeWorkflowTrigger", 1.1, { inputSource: "passthrough" });
  }

  // Which shop and order this execution works for, so RS Error can tell the right shop
  ctx(shopExpr, orderExpr, name = "Ctx") {
    return this.pg(name, `INSERT INTO exec_context (execution_id, workflow, shop_id, order_id) VALUES ($1, $2, $3::uuid, $4::uuid)
ON CONFLICT (execution_id) DO UPDATE SET shop_id = COALESCE(EXCLUDED.shop_id, exec_context.shop_id), order_id = COALESCE(EXCLUDED.order_id, exec_context.order_id)`,
    `[$execution.id, $workflow.name, ${shopExpr}, ${orderExpr}]`);
  }

  // ---------- wiring ----------
  link(from, to, output = 0) {
    const c = (this.connections[from] ??= {});
    const main = (c.main ??= []);
    while (main.length <= output) main.push([]);
    main[output].push({ node: to, type: "main", index: 0 });
    return to;
  }

  chain(...names) {
    for (let i = 1; i < names.length; i++) this.link(names[i - 1], names[i]);
    return names[names.length - 1];
  }

  sub(from, to, type) {
    const c = (this.connections[from] ??= {});
    (c[type] ??= [[]])[0].push({ node: to, type, index: 0 });
  }

  // ---------- result ----------
  layout() {
    const byName = new Map(this.nodes.map((n) => [n.name, n]));
    const subs = new Set(Object.entries(this.connections).filter(([, c]) => !c.main).map(([n]) => n));
    const targets = new Set(Object.values(this.connections).flatMap((c) => (c.main ?? []).flat().map((t) => t.node)));
    const depth = new Map();
    const queue = this.nodes.filter((n) => !targets.has(n.name) && !subs.has(n.name)).map((n) => [n.name, 0]);
    while (queue.length) {
      const [name, d] = queue.shift();
      if (depth.has(name)) continue;                     // a loop back keeps the first place
      depth.set(name, d);
      for (const out of this.connections[name]?.main ?? []) for (const t of out) queue.push([t.node, d + 1]);
    }
    const rows = {};
    for (const n of this.nodes) {
      if (subs.has(n.name) || !depth.has(n.name)) continue;
      const d = depth.get(n.name);
      rows[d] = (rows[d] ?? 0) + 1;
      n.position = [d * 260, (rows[d] - 1) * 170];
    }
    let i = 0;
    for (const name of subs) {
      const root = byName.get(Object.values(this.connections[name]).flat(2)[0].node);
      n8nPlace(byName.get(name), root, i++);
    }
  }

  json() {
    this.layout();
    return { name: this.name, nodes: this.nodes, connections: this.connections, settings: this.settings };
  }
}

function n8nPlace(node, root, i) {
  node.position = [root.position[0] - 200 + (i % 5) * 180, root.position[1] + 240 + Math.floor(i / 5) * 170];
}
