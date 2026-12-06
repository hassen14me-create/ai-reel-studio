// Process runner and ffprobe helpers shared by prep, audio and render.
import { spawn, spawnSync } from "node:child_process";
import os from "node:os";
import { config } from "./config.js";

const IS_LINUX = process.platform === "linux";

// `ionice -c3` (idle IO class) is optional: fall back to plain `nice` if it isn't allowed here.
let lowPriorityPrefix = null;
function lowPrefix() {
  if (lowPriorityPrefix) return lowPriorityPrefix;
  if (!IS_LINUX) return (lowPriorityPrefix = []);
  const ok = spawnSync("nice", ["-n", "19", "ionice", "-c", "3", "true"]).status === 0;
  lowPriorityPrefix = ok ? ["nice", "-n", "19", "ionice", "-c", "3"] : ["nice", "-n", "19"];
  return lowPriorityPrefix;
}

export const tail = (s, n = 1500) => (s.length > n ? "…" + s.slice(-n) : s).trim();

/**
 * Run a command, by default at the lowest CPU/IO priority so the live bots on the
 * VPS stay responsive. Resolves {stdout, stderr, ms}; rejects with the stderr tail.
 * stdout is collected as a Buffer when `binary` is set (raw frames).
 */
export function run(cmd, args, { low = true, cwd, env, timeoutMs, binary = false, onLine } = {}) {
  const prefix = low ? lowPrefix() : [];
  const [file, ...argv] = prefix.length ? [...prefix, cmd, ...args] : [cmd, ...args];
  return new Promise((resolve, reject) => {
    const t0 = Date.now();
    const child = spawn(file, argv, { cwd, env: { ...process.env, ...env }, windowsHide: true });
    if (low && !IS_LINUX && child.pid) {
      try {
        os.setPriority(child.pid, os.constants.priority.PRIORITY_LOW);
      } catch {
        /* best effort on non-Linux dev machines */
      }
    }
    const out = [];
    let stderr = "";
    let lineBuf = "";
    child.stdout.on("data", (d) => out.push(d));
    child.stderr.on("data", (d) => {
      const s = d.toString();
      stderr += s;
      if (stderr.length > 4e6) stderr = stderr.slice(-2e6);
      if (onLine) {
        lineBuf += s;
        const lines = lineBuf.split(/\r?\n|\r/);
        lineBuf = lines.pop();
        lines.forEach(onLine);
      }
    });
    let killed = false;
    const timer = timeoutMs
      ? setTimeout(() => {
          killed = true;
          child.kill("SIGKILL");
        }, timeoutMs)
      : null;
    child.on("error", (err) => {
      clearTimeout(timer);
      reject(err);
    });
    child.on("close", (code, signal) => {
      clearTimeout(timer);
      const ms = Date.now() - t0;
      const buf = Buffer.concat(out);
      const stdout = binary ? buf : buf.toString();
      if (code === 0) return resolve({ stdout, stderr, ms });
      const why = killed ? `timed out after ${Math.round(timeoutMs / 1000)} s` : `exited ${code ?? signal}`;
      const err = new Error(`${cmd} ${why}: ${tail(stderr || buf.toString())}`);
      err.stderr = stderr;
      reject(err);
    });
  });
}

export const ffmpeg = (args, opts) => run(config.ffmpeg, ["-hide_banner", "-nostdin", "-y", ...args], opts);

const parseRate = (r) => {
  if (!r || r === "0/0") return 0;
  const [a, b] = r.split("/").map(Number);
  return b ? a / b : a;
};

/** Video + audio facts for a file. `frames` is exact (decoded count) when `count` is set. */
export async function probe(file, { count = false } = {}) {
  const args = ["-v", "error", "-show_entries", "stream=codec_type,codec_name,width,height,r_frame_rate,nb_frames,nb_read_frames,duration,sample_rate,channels:format=duration,size", "-of", "json"];
  if (count) args.push("-count_frames", "-select_streams", "v:0");
  const { stdout } = await run(config.ffprobe, [...args, file], { low: false });
  const j = JSON.parse(stdout);
  const v = j.streams.find((s) => s.codec_type === "video");
  const a = j.streams.find((s) => s.codec_type === "audio");
  const fps = v ? parseRate(v.r_frame_rate) : 0;
  const frames = v ? Number(v.nb_read_frames || v.nb_frames || 0) : 0;
  return {
    size: Number(j.format?.size || 0),
    duration: Number(j.format?.duration || 0),
    video: v
      ? {
          codec: v.codec_name,
          width: v.width,
          height: v.height,
          fps,
          frames,
          // frame-exact duration (what the template's media ranges are checked against)
          duration: frames && fps ? frames / fps : Number(v.duration || j.format?.duration || 0),
        }
      : null,
    audio: a ? { codec: a.codec_name, sampleRate: Number(a.sample_rate), channels: a.channels, duration: Number(a.duration || 0) } : null,
  };
}

export async function toolVersions() {
  const first = async (cmd, args) => {
    try {
      return (await run(cmd, args, { low: false })).stdout.split("\n")[0].trim();
    } catch (e) {
      return `unavailable (${e.code || e.message})`;
    }
  };
  return {
    ffmpeg: await first(config.ffmpeg, ["-hide_banner", "-version"]),
    ffprobe: await first(config.ffprobe, ["-hide_banner", "-version"]),
  };
}
