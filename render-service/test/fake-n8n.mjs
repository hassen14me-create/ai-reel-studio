// Stand-in for n8n in local tests: serves files from a folder (to test URL downloads) and
// prints whatever is POSTed to /callback.  usage: node test/fake-n8n.mjs <folder> [port=9099]
import fs from "node:fs";
import http from "node:http";
import path from "node:path";

const dir = path.resolve(process.argv[2] || ".");
const port = Number(process.argv[3] || 9099);
http
  .createServer((req, res) => {
    if (req.method === "POST" && req.url === "/callback") {
      let body = "";
      req.on("data", (d) => (body += d)).on("end", () => {
        const j = JSON.parse(body);
        console.log(`CALLBACK ${new Date().toISOString()} job=${j.jobId} status=${j.status} bytes=${j.result?.bytes ?? "-"} error=${j.error ?? "-"}`);
        res.writeHead(200).end("ok");
      });
      return;
    }
    const file = path.join(dir, path.basename(decodeURIComponent(req.url.split("?")[0])));
    if (req.method !== "GET" || !fs.existsSync(file)) return res.writeHead(404).end();
    res.writeHead(200, { "content-type": "video/mp4", "content-length": fs.statSync(file).size });
    fs.createReadStream(file).pipe(res);
  })
  .listen(port, "127.0.0.1", () => console.log(`fake n8n on 127.0.0.1:${port}, serving ${dir}`));
