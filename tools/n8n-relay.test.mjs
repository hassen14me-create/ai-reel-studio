// The relay's rules against a fake n8n (no real n8n, a dummy key):  node --test tools/n8n-relay.test.mjs
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { startRelay } from "./n8n-relay.mjs";

const KEY = "dummy.key-for-the-relay-test-0123456789";
const names = { live1: "whapi whatsapp bot", reel1: "Reel v2 bot 1: Telegram -> agent -> reel" };
const seen = [];
const logs = [];
let fake, relay, url;

before(async () => {
  fake = http.createServer((req, res) => {
    let raw = "";
    req.on("data", (c) => (raw += c)).on("end", () => {
      seen.push({ method: req.method, url: req.url, key: req.headers["x-n8n-api-key"], raw });
      const m = /^\/workflows\/([\w-]+)$/.exec(req.url);
      if (req.method === "GET" && m) {
        if (!names[m[1]]) return res.writeHead(404).end("{}");
        return res.writeHead(200, { "content-type": "application/json" }).end(JSON.stringify({ id: m[1], name: names[m[1]] }));
      }
      res.writeHead(200, { "content-type": "application/json" }).end(JSON.stringify({ ok: true, method: req.method, url: req.url }));
    });
  });
  await new Promise((r) => fake.listen(0, "127.0.0.1", r));
  const keyFile = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "relay-")), "key");
  fs.writeFileSync(keyFile, `﻿${KEY}\r\n`);
  relay = await startRelay({ base: `http://127.0.0.1:${fake.address().port}`, port: 0, keyFile, log: (l) => logs.push(l) });
  url = `http://127.0.0.1:${relay.address().port}`;
});
after(() => {
  relay.close();
  fake.close();
});

const call = async (method, p, body) => {
  const before = seen.length;
  const r = await fetch(url + p, { method, headers: body ? { "content-type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
  const text = await r.text();
  const writes = seen.slice(before).filter((s) => s.method !== "GET");
  return { status: r.status, text, forwarded: writes.length > 0, upstream: writes };
};

test("reads go through with the key from the file; the key never comes back", async () => {
  const r = await call("GET", "/workflows?limit=5");
  assert.equal(r.status, 200);
  assert.equal(seen.at(-1).key, KEY);
  assert.equal(seen.at(-1).url, "/workflows?limit=5");
  for (const p of ["/credentials", "/executions?limit=1", "/workflows/live1"]) assert.equal((await call("GET", p)).status, 200);
});

test("Reel v2 bot workflows: create, update, activate, deactivate", async () => {
  assert.equal((await call("POST", "/workflows", { name: "Reel v2 bot 3: test", nodes: [] })).status, 200);
  assert.equal((await call("PUT", "/workflows/reel1", { name: "Reel v2 bot 1: renamed" })).status, 200);
  for (const a of ["activate", "deactivate", "archive", "unarchive"]) assert.equal((await call("POST", `/workflows/reel1/${a}`)).status, 200, a);
});

test("delete: Reel v2 bot only, and only with ?confirm=<id> (which n8n never sees)", async () => {
  const no = await call("DELETE", "/workflows/reel1");
  assert.equal(no.status, 403);
  assert.equal(no.forwarded, false);
  assert.equal((await call("DELETE", "/workflows/reel1?confirm=live1")).status, 403);
  const yes = await call("DELETE", "/workflows/reel1?confirm=reel1");
  assert.equal(yes.status, 200);
  assert.equal(yes.upstream[0].url, "/workflows/reel1");
});

test("every other workflow and every credential is refused before reaching n8n", async () => {
  const refused = [
    ["POST", "/workflows", { name: "My new bot" }],
    ["POST", "/workflows", { nodes: [] }],
    ["PUT", "/workflows/live1", { name: "Reel v2 bot sneaky" }],
    ["PUT", "/workflows/reel1", { name: "whapi whatsapp bot" }],
    ["POST", "/workflows/live1/activate"],
    ["POST", "/workflows/live1/deactivate"],
    ["POST", "/workflows/live1/archive"],
    ["DELETE", "/workflows/live1?confirm=live1"],
    ["DELETE", "/workflows/unknown?confirm=unknown"],
    ["PATCH", "/workflows/reel1", { name: "Reel v2 bot 1" }],
    ["PUT", "/workflows/reel1/tags", [{ id: "x" }]],
    ["PUT", "/workflows/reel1/transfer", { destinationProjectId: "x" }],
    ["POST", "/credentials", { name: "x", type: "httpHeaderAuth", data: {} }],
    ["PATCH", "/credentials/abc", { name: "x" }],
    ["DELETE", "/credentials/abc"],
    ["DELETE", "/executions/1"],
    ["POST", "/executions/1/retry"],
    ["POST", "/variables", { key: "a", value: "b" }],
  ];
  for (const [m, p, b] of refused) {
    const r = await call(m, p, b);
    assert.equal(r.status, 403, `${m} ${p}`);
    assert.equal(r.forwarded, false, `${m} ${p} reached n8n`);
  }
});

test("a body that is not JSON is refused; the key is in no log line or reply", async () => {
  const r = await fetch(`${url}/workflows`, { method: "POST", body: "{nope" });
  assert.equal(r.status, 400);
  assert.ok(logs.length > 10);
  assert.ok(logs.every((l) => !l.includes(KEY)));
  assert.ok(!(await call("GET", "/workflows")).text.includes(KEY));
});

test("no key file -> the relay does not start", async () => {
  await assert.rejects(startRelay({ base: "http://127.0.0.1:1", port: 0, keyFile: path.join(os.tmpdir(), "no-such-key-file") }), /no API key file/);
});
