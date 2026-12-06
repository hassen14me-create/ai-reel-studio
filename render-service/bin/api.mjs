// One call to the render service from inside its container (no public port, no curl in the image), with the service's own
// token, for the deploy steps that change a profile:
//   docker exec render-v2 node bin/api.mjs GET /profiles/s1
//   docker exec render-v2 node bin/api.mjs PUT /profiles/s1/brand @brand.json     (@file: relative to /data/inbox)
//   docker exec render-v2 node bin/api.mjs POST /profiles/save '{"shop":"s1","fields":{"type":"ملابس رجالية"},"sourceText":"..."}'
// Prints "HTTP <status>" and the answer. The token never leaves the container and is never printed.
import fs from "node:fs";
import path from "node:path";

const [method, route, bodyArg] = process.argv.slice(2);
if (!/^(GET|POST|PUT|PATCH|DELETE)$/.test(method ?? "") || !route?.startsWith("/")) {
  console.error("usage: node bin/api.mjs GET|POST|PUT|PATCH|DELETE /path [json | @file-in-inbox]");
  process.exit(2);
}
const token = process.env.RENDER_TOKEN;
if (!token) {
  console.error("RENDER_TOKEN is not set in this container");
  process.exit(2);
}
const inbox = process.env.INBOX_DIR ?? "/data/inbox";
let body;
if (bodyArg) {
  body = bodyArg.startsWith("@") ? fs.readFileSync(path.resolve(inbox, bodyArg.slice(1)), "utf8") : bodyArg;
  JSON.parse(body); // refuse anything that is not JSON before it is sent
}
const r = await fetch(`http://127.0.0.1:${process.env.PORT ?? 8080}${route}`, { method, headers: { authorization: `Bearer ${token}`, "content-type": "application/json" }, body });
const type = r.headers.get("content-type") ?? "";
console.log(`HTTP ${r.status}`);
console.log(type.includes("json") ? JSON.stringify(await r.json(), null, 2) : `(${type || "no content type"}, ${(await r.arrayBuffer()).byteLength} bytes)`);
process.exit(r.ok ? 0 : 1);
