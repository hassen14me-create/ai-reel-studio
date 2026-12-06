// Provider: fal (queue API). fal.ai/docs/model-apis/model-endpoints/queue + /errors (checked 2026-10-14):
//   POST {base}/{model}                      -> { request_id, status_url, response_url, cancel_url }
//   GET  status_url                          -> { status: IN_QUEUE | IN_PROGRESS | COMPLETED, error?, error_type? }
//   GET  response_url                        -> the model's output, e.g. { video: { url } }
//   Errors: { detail: string | [{ loc, msg, type }] }, error_type; 422 = validation / content_policy_violation.
// Auth header: "Authorization: Key <FAL_KEY>". The key is never logged and is scrubbed from errors.
// Input fields differ per fal model: falInput() follows minimax/h3-max/reference-to-video's API page
// (checked 2026-10-14); `extra` adds or overrides fields for other models.
import fsp from "node:fs/promises";
import { config } from "../config.js";
import { ffmpeg, probe } from "../media.js";
import { UserError } from "../template.js";
import { PRICES, referenceTokens } from "../pricing.js";

export const name = "fal";
export const label = "fal";

export class FalError extends UserError {
  constructor(msg, { status, code, retryable = false, kind = "other" } = {}) {
    super(scrub(msg));
    this.status = status;
    this.code = code;
    this.retryable = retryable;
    this.kind = kind;
    this.fatal = kind === "auth" || kind === "balance";
  }
}

function scrub(s) {
  const key = config.fal.apiKey;
  let out = String(s ?? "");
  if (key) out = out.split(key).join("***");
  return out.replace(/Key\s+[A-Za-z0-9:_\-.]{8,}/g, "Key ***").slice(0, 600);
}

export const isConfigured = () => Boolean(config.fal.apiKey);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** fal error -> { kind, retryable, plain }. code = error_type / detail type, text = the message. */
export function classify(code, httpStatus, text = "") {
  const t = `${code ?? ""} ${text}`.toLowerCase();
  if (/balance|locked|exhausted|insufficient|payment|billing/.test(t) || httpStatus === 402) return { kind: "balance", retryable: false, plain: "fal balance is empty, top up" };
  if (httpStatus === 401 || httpStatus === 403 || /invalid (api )?key|unauthori[sz]ed|authentication/.test(t)) return { kind: "auth", retryable: false, plain: "fal key is invalid" };
  if (/content_policy|policy|nsfw|safety/.test(t)) return { kind: "blocked", retryable: false, plain: "fal blocked the content (content policy)" };
  if (httpStatus === 429 || /rate.?limit/.test(t)) return { kind: "rate", retryable: true, plain: "fal rate limit" };
  if (httpStatus === 422 || httpStatus === 400) return { kind: "bad-request", retryable: false, plain: "fal rejected the request parameters" };
  if (httpStatus >= 500 || /timeout|runner_|internal|downstream/.test(t)) return { kind: "server", retryable: true, plain: "fal server error" };
  return { kind: "other", retryable: false, plain: `fal error${code ? ` ${code}` : httpStatus ? ` HTTP ${httpStatus}` : ""}` };
}

const HINT = { auth: " (check FAL_KEY)" };
const RAW_LIMIT = 4000;
const detailText = (d) => (Array.isArray(d) ? d.map((x) => `${(x.loc ?? []).join(".")}: ${x.msg ?? x.type}`).join("; ") : String(d ?? ""));

async function call(method, url, body, trace) {
  if (!isConfigured()) throw new FalError("FAL_KEY is not set");
  const short = url.replace(config.fal.baseUrl, "");
  let res;
  try {
    res = await fetch(url, {
      method,
      headers: { authorization: `Key ${config.fal.apiKey}`, "content-type": "application/json" },
      body: body ? JSON.stringify(body) : undefined,
      signal: AbortSignal.timeout(config.fal.requestTimeoutMs),
    });
  } catch (e) {
    trace?.(`${method} ${short} -> no response (${e.name === "TimeoutError" ? "timed out" : scrub(e.message)})`);
    throw new FalError(`fal request failed: ${e.name === "TimeoutError" ? "timed out" : e.message}`, { retryable: true, kind: "network" });
  }
  const text = await res.text();
  trace?.(`${method} ${short} -> HTTP ${res.status} ${scrub(text.length > RAW_LIMIT ? text.slice(0, RAW_LIMIT) + "…" : text).replace(/\s*\n\s*/g, " ")}`);
  let json = null;
  try {
    json = JSON.parse(text);
  } catch {
    /* non-JSON error page */
  }
  if (!res.ok) {
    const type = json?.error_type ?? (Array.isArray(json?.detail) ? json.detail[0]?.type : undefined) ?? res.headers.get("x-fal-error-type") ?? undefined;
    const msg = detailText(json?.detail) || text.slice(0, 200) || res.statusText;
    const c = classify(type, res.status, msg);
    throw new FalError(`${c.plain}${HINT[c.kind] ?? ""} (HTTP ${res.status}${type ? ` ${type}` : ""}: ${msg})`, { status: res.status, code: type, retryable: c.retryable, kind: c.kind });
  }
  return json;
}

async function withRetry(fn, attempts = 4) {
  const waits = [2000, 5000, 15000];
  for (let i = 0; ; i++) {
    try {
      return await fn();
    } catch (e) {
      if (!e.retryable || i >= attempts - 1) throw e;
      await sleep(waits[Math.min(i, waits.length - 1)]);
    }
  }
}

/**
 * fal suggests small data URIs: a JPEG whose long side is at most 1280 px is sent as it is (no second
 * compression of an already-compressed photo); anything else is re-encoded to a 1280 px JPEG.
 */
export async function imageData(file) {
  const p = await probe(file).catch(() => null);
  const v = p?.video;
  let data;
  if (v?.codec === "mjpeg" && Math.max(v.width, v.height) <= 1280) data = await fsp.readFile(file);
  else {
    const out = `${file}.fal.jpg`;
    await ffmpeg(["-i", file, "-vf", "scale='min(1280,iw)':'min(1280,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2,format=yuvj420p", "-frames:v", "1", "-q:v", "2", out], { low: false });
    data = await fsp.readFile(out);
  }
  return `data:image/jpeg;base64,${data.toString("base64")}`;
}

/**
 * The model input fal gets (fal.ai/models/minimax/h3-max/reference-to-video/api, checked 2026-10-14):
 *   reference images -> reference_image_urls (in order: "Image 1", "Image 2" ... in the prompt)
 *   a first-frame image -> image_url
 *   duration as a number, resolution ("768P"), aspect_ratio (reference mode only)
 * `extra` keys are added as they are (e.g. prompt_expansion_mode); extra.imageField renames the
 * first-frame field for other models.
 */
export function falInput({ model, prompt, image, images, seconds, resolution, ratio, extra = {} }) {
  if (!model) throw new UserError("fal needs a model id (--model <owner>/<model>/<endpoint>)");
  const { imageField, ...rest } = extra ?? {};
  const list = images ?? (image ? [image] : []);
  const input = { prompt, duration: Number(seconds) };
  const refs = list.filter((im) => im.role !== "first_frame");
  const first = list.find((im) => im.role === "first_frame");
  if (refs.length) input.reference_image_urls = refs.map((im) => im.url);
  if (first) input[imageField ?? "image_url"] = first.url;
  if (resolution) input.resolution = resolution;
  if (ratio && !first) input.aspect_ratio = ratio;
  return Object.assign(input, rest);
}

export function requestBody(params) {
  return { endpoint: `POST ${config.fal.baseUrl}/${params.model}`, body: falInput(params) };
}

/** Returns a handle { id, model, statusUrl, responseUrl }. */
export async function create({ model, prompt, image, images, seconds, resolution, ratio, extra = {}, trace }) {
  const input = falInput({ model, prompt, image, images, seconds, resolution, ratio, extra });
  const r = await withRetry(() => call("POST", `${config.fal.baseUrl}/${model}`, input, trace));
  if (!r?.request_id) throw new FalError("fal returned no request_id");
  // the status/result URLs fal returns are the ones to use (model ids with subpaths differ)
  const app = model.split("/").slice(0, 2).join("/");
  return {
    id: String(r.request_id),
    model,
    statusUrl: r.status_url ?? `${config.fal.baseUrl}/${app}/requests/${r.request_id}/status`,
    responseUrl: r.response_url ?? `${config.fal.baseUrl}/${app}/requests/${r.request_id}`,
  };
}

const STATUS = { IN_QUEUE: "queued", IN_PROGRESS: "running", COMPLETED: "completed" };

async function result(handle, trace) {
  try {
    const out = await withRetry(() => call("GET", handle.responseUrl, undefined, trace));
    const url = out?.video?.url ?? out?.videos?.[0]?.url ?? null;
    if (!url) return { id: handle.id, status: "failed", error: { code: "no_video", message: "fal result has no video url" }, url: null, raw: out };
    // fal bills the requested duration (the clip itself can run ~0.7 s longer): billedSeconds stays null
    return { id: handle.id, status: "succeeded", error: null, url, billedSeconds: null, imageCount: null, meta: { expandedPrompt: out?.expanded_prompt ?? null, seed: out?.seed ?? null }, raw: out };
  } catch (e) {
    if (e.fatal) throw e;
    return { id: handle.id, status: "failed", error: { code: e.code ?? `HTTP ${e.status}`, message: e.message, httpStatus: e.status }, url: null };
  }
}

/** Poll until done or the deadline: { status: succeeded | failed | timeout, ... }. */
export async function wait(handle, { onStatus, trace, timeoutMs = config.fal.taskTimeoutMs, pollMs = config.fal.pollMs } = {}) {
  const deadline = Date.now() + timeoutMs;
  let last = null;
  let lastLine = null;
  let repeats = 0;
  const flush = () => {
    if (repeats) trace?.(`(the response above came ${repeats} more time${repeats > 1 ? "s" : ""})`);
    repeats = 0;
  };
  const dedupe = trace
    ? (line) => {
        // queue_position changes make every line different; compare without it
        const key = line.replace(/"queue_position":\d+,?/, "");
        if (key === lastLine) return repeats++;
        flush();
        lastLine = key;
        trace(line);
      }
    : undefined;
  try {
    for (;;) {
      let st = null;
      try {
        st = await withRetry(() => call("GET", handle.statusUrl, undefined, dedupe));
      } catch (e) {
        if (e.fatal) throw e;
        if (!e.retryable && e.status !== 404) return { id: handle.id, status: "failed", error: { code: e.code ?? `HTTP ${e.status}`, message: e.message, httpStatus: e.status }, url: null };
      }
      if (st) {
        const s = STATUS[st.status] ?? String(st.status).toLowerCase();
        if (s !== last && onStatus) onStatus({ status: s, raw: st });
        last = s;
        if (st.status === "COMPLETED") {
          if (st.error) return { id: handle.id, status: "failed", error: { code: st.error_type ?? "error", message: String(st.error) }, url: null, raw: st };
          flush();
          return result(handle, trace);
        }
      }
      if (Date.now() + pollMs > deadline) return { id: handle.id, status: "timeout", lastStatus: last };
      await sleep(pollMs);
    }
  } finally {
    flush();
  }
}

export async function refresh(handle, { trace } = {}) {
  return result(handle, trace);
}

export function fatalFromTask(err) {
  const c = classify(err?.code, err?.httpStatus, err?.message);
  if (c.kind !== "auth" && c.kind !== "balance") return null;
  return new FalError(`${c.plain} (${err.code}: ${err.message})`, { code: err.code, kind: c.kind });
}

/**
 * fal bills per model. Known models (pricing.js "fal:<model>"): requested seconds x the resolution's price,
 * plus reference tokens above the included allowance (imageInfo: [{ width, height }] of the reference images).
 * Otherwise usdPerSecond is required.
 */
export function cost({ model, resolution, seconds, usdPerSecond, imageInfo = [] }) {
  const p = PRICES[`fal:${model}`];
  const perSecond = usdPerSecond ?? p?.perSecond?.[resolution];
  if (perSecond === undefined || perSecond === null) throw new UserError(`no price known for fal model ${model}${p ? ` at ${resolution}` : ""}; pass its per-second price (--usd-per-second) so the budget can't under-count`);
  let usd = seconds * perSecond;
  if (p?.refTokensIncluded) {
    const tokens = imageInfo.reduce((sum, im) => sum + referenceTokens(im.width, im.height), 0);
    usd += (Math.max(0, tokens - p.refTokensIncluded) / 1000) * p.perThousandRefTokens;
  }
  return Math.round(usd * 10000) / 10000;
}

export const timeoutMs = () => config.fal.taskTimeoutMs;
