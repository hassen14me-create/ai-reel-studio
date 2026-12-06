import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

export const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

const num = (name, fallback) => {
  const v = process.env[name];
  return v === undefined || v === "" ? fallback : Number(v);
};

const dataDir = path.resolve(process.env.DATA_DIR || path.join(ROOT, "data"));

export const config = {
  port: num("PORT", 8080),
  host: process.env.HOST || "0.0.0.0",
  token: process.env.RENDER_TOKEN || "",
  dataDir,
  jobsDir: path.join(dataDir, "jobs"),
  cacheDir: path.join(dataDir, "cache", "prep"),
  genCacheDir: path.join(dataDir, "cache", "gen"),
  spendDir: path.join(dataDir, "spend"),
  inboxDir: path.join(dataDir, "inbox"),
  genCacheTtlDays: num("GEN_CACHE_TTL_DAYS", 30), // generated shots cost money: keep them longer than jobs
  fal: {
    apiKey: process.env.FAL_KEY || "",
    baseUrl: (process.env.FAL_BASE_URL || "https://queue.fal.run").replace(/\/+$/, ""),
    pollMs: num("FAL_POLL_S", 10) * 1000,
    taskTimeoutMs: num("FAL_TASK_TIMEOUT_S", 900) * 1000,
    requestTimeoutMs: num("FAL_REQUEST_TIMEOUT_S", 60) * 1000,
  },
  // Stage 2.5 reel mode: technical defaults only. The shot prompt is always an input.
  video: {
    provider: process.env.VIDEO_PROVIDER || "fal",
    models: { fal: process.env.REEL_MODEL_FAL || "" },
    resolution: process.env.REEL_RESOLUTION || "768P",
    ratio: process.env.REEL_RATIO || "9:16",
    seconds: num("REEL_SECONDS", 10),
    mode: process.env.REEL_MODE || "reference",
    // reference: the photo as a reference image, the provider builds a new 9:16 scene;
    // first-frame: the photo on a 9:16 canvas as the first frame, its first second is never used
    modes: {
      reference: { image: "photo", role: "reference_image", skipStartSeconds: 0, sendRatio: true },
      "first-frame": { image: "canvas", role: "first_frame", skipStartSeconds: 1, sendRatio: false },
    },
  },
  // /auto-reel: photos collected per conversation, then fal H3 Max -> split -> editor
  photosetsDir: path.join(dataDir, "photosets"),
  photosetTtlHours: num("PHOTOSET_TTL_HOURS", 24),
  // POST /design: the agent's HTML designs rendered to PNG (kept JOB_TTL_DAYS)
  designsDir: path.join(dataDir, "designs"),
  // the post builder: one folder per layered post (its versions and their PNGs), kept POSTS_TTL_DAYS after its last edit
  postsDir: path.join(dataDir, "posts"),
  postsTtlDays: num("POSTS_TTL_DAYS", 30),
  // POST_BUILDER=off switches the whole post builder off on this server (a shop's own switch can't turn it on)
  postBuilder: (process.env.POST_BUILDER ?? "on").toLowerCase() !== "off",
  designRenderMs: num("DESIGN_RENDER_S", 20) * 1000, // then Chrome is killed and the request fails
  // client profiles (one folder per shop: profile.json, logo, templates, history) and the chat sessions (active shop,
  // outbox); kept, never cleaned up
  profilesDir: path.join(dataDir, "profiles"),
  sessionsDir: path.join(dataDir, "sessions"),
  // cut-outs (background removal): ISNet "general use" ONNX model; the container bakes it in at /opt/models (CUTOUT_MODEL),
  // a dev machine uses rembg's download folder
  cutoutModel: process.env.CUTOUT_MODEL || path.join(os.homedir(), ".rembg", "models", "isnet-general-use", "isnet-general-use.onnx"),
  cutoutThreads: num("CUTOUT_THREADS", 3),
  cutoutTimeoutMs: num("CUTOUT_TIMEOUT_S", 90) * 1000,
  maxPhotoBytes: num("MAX_PHOTO_MB", 20) * 1024 * 1024,
  auto: {
    provider: process.env.AUTO_PROVIDER || "fal",
    model: process.env.AUTO_MODEL || "minimax/h3-max/reference-to-video",
    resolution: process.env.AUTO_RESOLUTION || "768P",
    ratio: "9:16",
    extra: { prompt_expansion_mode: "disabled" },
    // how n8n (on the same Docker network) reaches this service; used for the video/preview URLs in callbacks
    baseUrl: (process.env.INTERNAL_BASE_URL || "http://render-v2:8080").replace(/\/+$/, ""),
  },
  spend: {
    maxJobUsd: num("MAX_JOB_SPEND_USD", 2),
    maxDailyUsd: num("MAX_DAILY_SPEND_USD", 10),
    timeZone: process.env.SPEND_TIME_ZONE || "Asia/Baghdad", // the daily cap resets at local midnight
  },
  templatesDir: path.join(ROOT, "templates"),
  jobTtlDays: num("JOB_TTL_DAYS", 7),
  maxDownloadBytes: num("MAX_DOWNLOAD_MB", 200) * 1024 * 1024,
  downloadTimeoutMs: num("DOWNLOAD_TIMEOUT_S", 180) * 1000,
  maxOutputBytes: num("MAX_OUTPUT_MB", 45) * 1024 * 1024,
  // delivery encode: two-pass x264 at this bitrate (kbit/s); 0 keeps HyperFrames' CRF 16 output
  deliveryKbps: num("DELIVERY_KBPS", 12000),
  // HyperFrames capture: "auto" or a number of workers; low-memory "auto" | "on" | "off"
  renderWorkers: process.env.RENDER_WORKERS || "auto",
  renderLowMemory: process.env.RENDER_LOW_MEMORY || "auto",
  prepConcurrency: num("PREP_CONCURRENCY", 3),
  renderTimeoutMs: num("RENDER_TIMEOUT_MIN", 30) * 60 * 1000,
  maxAttempts: 2,
  ffmpeg: process.env.FFMPEG_PATH || "ffmpeg",
  ffprobe: process.env.FFPROBE_PATH || "ffprobe",
  hyperframesBin: path.join(ROOT, "node_modules", "hyperframes", "bin", "hyperframes.mjs"),
};
