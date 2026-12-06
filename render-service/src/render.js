// HyperFrames render, output size guard and the QA contact sheet.
import fsp from "node:fs/promises";
import { config } from "./config.js";
import { run, ffmpeg, probe } from "./media.js";

/**
 * Render a project with the pinned HyperFrames CLI at low priority.
 * Returns {ms, summary} where summary is HyperFrames' own stage timings line.
 */
export async function renderProject(projectDir, out, { varsFile, fps = 24, log = () => {} }) {
  const args = [
    config.hyperframesBin, "render", projectDir,
    "--output", out,
    "--fps", String(fps),
    "--variables-file", varsFile,
    "--strict-variables",
    "--strict",
    "--no-best-effort",
    "--frames-cache-dir", "off",
  ];
  if (config.renderWorkers !== "auto") args.push("--workers", String(config.renderWorkers));
  if (config.renderLowMemory === "on") args.push("--low-memory-mode");
  if (config.renderLowMemory === "off") args.push("--no-low-memory-mode");
  const lines = [];
  const { ms, stdout, stderr } = await run(process.execPath, args, {
    timeoutMs: config.renderTimeoutMs,
    // no telemetry, no interactive feedback prompt
    env: { DO_NOT_TRACK: "1", CI: "1", NO_COLOR: "1", FORCE_COLOR: "0" },
    onLine: (l) => {
      const s = l.replace(/\x1b\[[0-9;]*m/g, "").trim();
      if (s && !/^\s*[▕█░▏|]/.test(s)) lines.push(s);
    },
  });
  const text = (stdout + "\n" + stderr).replace(/\x1b\[[0-9;]*m/g, "");
  const summary = text.match(/[^\n]*capture ·[^\n]*/)?.[0]?.trim() || null;
  log(`hyperframes: ${summary || "(no summary line)"}`);
  return { ms, summary, output: text.split("\n").map((s) => s.trim()).filter(Boolean).slice(-40) };
}

/**
 * Delivery encode: two-pass x264 at a capped bitrate (12 Mbps -> ~26 MB for 18 s; Instagram
 * re-encodes anyway). -tune grain keeps ~90 % of the baked grain; HyperFrames' own one-pass
 * --video-bitrate kept ~70 % and showed banding. Audio is copied.
 */
export async function deliveryEncode(input, out, { kbps = config.deliveryKbps, workDir } = {}) {
  const passlog = `${workDir}/x264-2pass`;
  const v = [
    "-c:v", "libx264", "-preset", "medium", "-tune", "grain",
    "-b:v", `${kbps}k`, "-maxrate", `${Math.round(kbps * 1.25)}k`, "-bufsize", `${kbps * 2}k`,
    "-pix_fmt", "yuv420p", "-g", "48",
    "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
    "-passlogfile", passlog,
  ];
  await ffmpeg(["-i", input, "-map", "0:v:0", ...v, "-pass", "1", "-an", "-f", "null", "-"]);
  await ffmpeg(["-i", input, "-map", "0:v:0", "-map", "0:a:0", ...v, "-pass", "2", "-c:a", "copy", "-movflags", "+faststart", out]);
  for (const f of [`${passlog}-0.log`, `${passlog}-0.log.mbtree`]) await fsp.rm(f, { force: true });
  const before = await probe(input);
  const after = await probe(out);
  return { kbps, bytesBefore: before.size, bytes: after.size };
}

/** Telegram bots can upload at most 50 MB: re-encode with a bitrate cap if the reel is over the limit. */
export async function sizeGuard(file, out, { maxBytes = config.maxOutputBytes } = {}) {
  const info = await probe(file);
  if (info.size <= maxBytes) return { reencoded: false, bytes: info.size };
  const kbps = Math.floor(((maxBytes * 8 * 0.94) / info.duration - 200_000) / 1000);
  await ffmpeg([
    "-i", file, "-map", "0:v:0", "-map", "0:a:0",
    "-c:v", "libx264", "-preset", "medium", "-b:v", `${kbps}k`, "-maxrate", `${Math.floor(kbps * 1.25)}k`, "-bufsize", `${kbps * 2}k`,
    "-pix_fmt", "yuv420p", "-g", "48", "-c:a", "copy", "-movflags", "+faststart", out,
  ]);
  const after = await probe(out);
  return { reencoded: true, bytesBefore: info.size, bytes: after.size, videoKbps: kbps };
}

/** About 6 frames tiled 3x2 (360x640 each) for the Stage 4 QA check. */
export async function contactSheet(video, out, times, fps = 24) {
  const frames = times.map((t) => Math.round(t * fps));
  const select = frames.map((n) => `eq(n\\,${n})`).join("+");
  const cols = 3;
  const rows = Math.ceil(frames.length / cols);
  await ffmpeg(["-i", video, "-vf", `select='${select}',scale=360:640,tile=${cols}x${rows}:padding=4:color=black`, "-fps_mode", "passthrough", "-frames:v", "1", "-q:v", "3", out]);
  const st = await fsp.stat(out);
  return { times, bytes: st.size };
}
