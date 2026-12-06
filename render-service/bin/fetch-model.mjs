// Download a model file once, at image build time, and refuse it unless its sha256 matches.
//   node bin/fetch-model.mjs <url> <sha256> <out>
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";

const [url, want, out] = process.argv.slice(2);
if (!url || !/^[0-9a-f]{64}$/.test(want ?? "") || !out) {
  console.error("usage: node bin/fetch-model.mjs <url> <sha256> <out>");
  process.exit(2);
}
const r = await fetch(url, { redirect: "follow" });
if (!r.ok) throw new Error(`${url} -> HTTP ${r.status}`);
const buf = Buffer.from(await r.arrayBuffer());
const got = crypto.createHash("sha256").update(buf).digest("hex");
if (got !== want) throw new Error(`${path.basename(out)}: sha256 ${got}, expected ${want}; not saved`);
fs.mkdirSync(path.dirname(out), { recursive: true });
fs.writeFileSync(out, buf);
console.log(`${out}: ${buf.length} bytes, sha256 ok`);
