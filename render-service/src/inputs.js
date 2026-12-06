// Job inputs: http(s) URLs (size cap + timeout) or files in the inbox volume.
// URLs are downloaded when the request is accepted and never stored or logged: Telegram file links
// carry the bot token. A job keeps only { stored, name, sha256, bytes } for them.
import crypto from "node:crypto";
import fs from "node:fs";
import fsp from "node:fs/promises";
import path from "node:path";
import { Readable, Transform } from "node:stream";
import { pipeline } from "node:stream/promises";
import { config } from "./config.js";
import { UserError } from "./template.js";

export const isUrl = (s) => /^https?:\/\//i.test(s);

/** Validate an input reference without fetching it. Returns {kind, value}. */
export function checkInputRef(ref, what) {
  if (typeof ref !== "string" || !ref.trim()) throw new UserError(`${what} must be an http(s) URL or an inbox path`);
  const s = ref.trim();
  if (isUrl(s)) {
    let u;
    try {
      u = new URL(s);
    } catch {
      throw new UserError(`${what}: invalid URL`);
    }
    if (u.username || u.password) throw new UserError(`${what}: credentials in URLs are not allowed`);
    return { kind: "url", value: u.href };
  }
  if (/^[a-z][a-z0-9+.-]*:/i.test(s) && !/^[a-z]:[\\/]/i.test(s)) throw new UserError(`${what}: only http(s) URLs or inbox paths are accepted`);
  if (path.isAbsolute(s) || s.split(/[\\/]/).includes("..")) throw new UserError(`${what}: inbox paths must be relative to the inbox`);
  const abs = path.resolve(config.inboxDir, s);
  if (!abs.startsWith(path.resolve(config.inboxDir) + path.sep)) throw new UserError(`${what}: path escapes the inbox`);
  if (!fs.existsSync(abs) || !fs.statSync(abs).isFile()) throw new UserError(`${what}: inbox file not found: ${s}`);
  return { kind: "inbox", value: abs };
}

/** Download a URL to `dest` with a byte cap and an overall timeout. */
export async function download(url, dest, { maxBytes = config.maxDownloadBytes, timeoutMs = config.downloadTimeoutMs } = {}) {
  const t0 = Date.now();
  let res;
  try {
    res = await fetch(url, { redirect: "follow", signal: AbortSignal.timeout(timeoutMs) });
  } catch (e) {
    throw new UserError(`download failed: ${e.name === "TimeoutError" ? `timed out after ${timeoutMs / 1000} s` : e.message}`);
  }
  if (!isUrl(res.url)) throw new UserError("download redirected to a non-http(s) URL");
  if (!res.ok || !res.body) throw new UserError(`download failed: HTTP ${res.status}`);
  const declared = Number(res.headers.get("content-length") || 0);
  if (declared > maxBytes) throw new UserError(`download too large: ${(declared / 1048576).toFixed(1)} MB (max ${maxBytes / 1048576} MB)`);
  let bytes = 0;
  const cap = new Transform({
    transform(chunk, _enc, cb) {
      bytes += chunk.length;
      if (bytes > maxBytes) cb(new UserError(`download too large: over ${maxBytes / 1048576} MB`));
      else cb(null, chunk);
    },
  });
  await fsp.mkdir(path.dirname(dest), { recursive: true });
  try {
    await pipeline(Readable.fromWeb(res.body), cap, fs.createWriteStream(dest));
  } catch (e) {
    await fsp.rm(dest, { force: true });
    if (e.userError) throw e;
    throw new UserError(`download failed: ${e.name === "TimeoutError" || e.name === "AbortError" ? `timed out after ${timeoutMs / 1000} s` : e.message}`);
  }
  return { bytes, ms: Date.now() - t0 };
}

/** The last path segment of a URL, made safe (no host, no query, no token-bearing path parts). */
export function urlFileName(url) {
  const base = path.basename(new URL(url).pathname) || "file";
  return base.replace(/[^\w.-]/g, "_").slice(-80);
}

async function sha256(file) {
  const h = crypto.createHash("sha256");
  for await (const chunk of fs.createReadStream(file)) h.update(chunk);
  return h.digest("hex");
}

/**
 * At submit time: download a URL input into the job (jobs/<id>/inputs/<field><ext>) and return the
 * reference that replaces it in the stored request. Inbox paths are kept as they are.
 */
export async function materializeInput(ref, jobId, field) {
  const c = checkInputRef(ref, field);
  if (c.kind === "inbox") return ref;
  const name = urlFileName(c.value);
  const ext = (path.extname(name) || ".bin").slice(0, 8);
  const rel = path.posix.join(jobId, "inputs", `${field}${ext}`);
  const dest = path.join(config.jobsDir, rel);
  const r = await download(c.value, dest);
  return { stored: rel, name, sha256: (await sha256(dest)).slice(0, 16), bytes: r.bytes, downloadMs: r.ms };
}

/** Make an input available as a local file: a submit-time download, an inbox path, or (old jobs) a URL. */
export async function fetchInput(ref, dir, name) {
  if (ref && typeof ref === "object" && ref.stored) {
    const file = path.join(config.jobsDir, ref.stored);
    if (!fs.existsSync(file)) throw new UserError(`${name}: the file downloaded at submit time is gone (${ref.name})`);
    return { file, source: "url", name: ref.name, sha256: ref.sha256, bytes: ref.bytes, ms: 0 };
  }
  const c = checkInputRef(ref, name);
  if (c.kind === "inbox") return { file: c.value, source: "inbox", bytes: fs.statSync(c.value).size, ms: 0 };
  const ext = (path.extname(new URL(c.value).pathname) || ".bin").slice(0, 8);
  const dest = path.join(dir, `${name}${ext}`);
  const r = await download(c.value, dest);
  return { file: dest, source: "url", ...r };
}
