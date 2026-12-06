// Music prep and final loudness (approved change 5):
//  - music: trim [offset, offset + reel length], loudness-normalize to the placeholder's level
//    (-15.5 LUFS integrated) so the SFX balance holds for any track, fade out the last 1.5 s.
//  - final video: normalize the mix to -14 LUFS integrated, -1 dBTP ceiling (video stream copied).
import { ffmpeg, probe } from "./media.js";
import { UserError } from "./template.js";

const LRA = 20; // wide enough that loudnorm can use plain linear gain

function parseLoudnorm(stderr) {
  const m = stderr.match(/\{\s*"input_i"[\s\S]*?\}/);
  if (!m) throw new Error("loudnorm measurement missing from ffmpeg output");
  return JSON.parse(m[0]);
}

/** Integrated loudness / true peak / LRA of a file's audio (EBU R128). */
export async function measureLoudness(file, preFilter = "") {
  const af = `${preFilter ? preFilter + "," : ""}loudnorm=I=-14:TP=-1:LRA=${LRA}:print_format=json`;
  const { stderr } = await ffmpeg(["-i", file, "-vn", "-af", af, "-f", "null", "-"]);
  const j = parseLoudnorm(stderr);
  return { integratedLufs: Number(j.input_i), truePeakDbtp: Number(j.input_tp), lra: Number(j.input_lra), raw: j };
}

const secondPass = (target, tp, m) =>
  `loudnorm=I=${target}:TP=${tp}:LRA=${LRA}:measured_I=${m.input_i}:measured_TP=${m.input_tp}` +
  `:measured_LRA=${m.input_lra}:measured_thresh=${m.input_thresh}:offset=${m.target_offset}:linear=true:print_format=json`;

/** Trim, normalize and fade a music track into an 18 s 48 kHz stereo WAV. */
export async function prepareMusic(src, out, { offset = 0, duration = 18, targetLufs = -15.5, fadeOut = 1.5 } = {}) {
  const info = await probe(src);
  if (!info.audio) throw new UserError("music file has no audio stream");
  const len = info.audio.duration || info.duration;
  if (!(offset >= 0)) throw new UserError("music.offset must be >= 0");
  if (offset + duration > len + 0.01) {
    throw new UserError(`music is ${len.toFixed(2)} s long; offset ${offset} s + ${duration} s reel needs ${(offset + duration).toFixed(2)} s`);
  }
  const trim = `atrim=start=${offset}:duration=${duration},asetpts=PTS-STARTPTS`;
  const before = await measureLoudness(src, trim);
  const af = `${trim},${secondPass(targetLufs, -1, before.raw)},afade=t=out:st=${duration - fadeOut}:d=${fadeOut},aresample=48000`;
  const { stderr } = await ffmpeg(["-i", src, "-vn", "-af", af, "-ac", "2", "-c:a", "pcm_s16le", out]);
  const pass2 = parseLoudnorm(stderr);
  return {
    offset,
    sourceSeconds: +len.toFixed(2),
    before: { integratedLufs: before.integratedLufs, truePeakDbtp: before.truePeakDbtp },
    target: targetLufs,
    // loudnorm falls back to dynamic mode when linear gain would break the peak ceiling
    mode: pass2.normalization_type,
  };
}

/**
 * Normalize the rendered reel's audio to -14 LUFS with a -1 dBTP ceiling; copies the video stream.
 * The SFX hits already peak near the ceiling, so reaching -14 needs limiting. loudnorm's dynamic
 * mode pumps, so this uses plain gain + a 4x-oversampled limiter. ffmpeg's AAC encoder overshoots
 * by ~0.7 dB (and once produced a one-sample spike at a -1.5 dB ceiling), so the limiter sits
 * 1 dB under the ceiling and the result is measured: loudness is corrected once, and if the
 * peak still overshoots the ceiling drops 0.5 dB and AAC goes to 256 kb/s.
 */
export async function normalizeFinal(input, out, { targetLufs = -14, truePeak = -1 } = {}) {
  const before = await measureLoudness(input);
  let gain = targetLufs - before.integratedLufs;
  let ceilingDb = truePeak - 1;
  let bitrate = "192k";
  let gainFixed = false;
  let after;
  for (let attempt = 1; attempt <= 4; attempt++) {
    await ffmpeg([
      "-i", input, "-map", "0:v:0", "-map", "0:a:0", "-c:v", "copy",
      "-af", `aresample=192000,volume=${gain.toFixed(2)}dB,alimiter=limit=${Math.pow(10, ceilingDb / 20).toFixed(4)}:attack=1:release=60:level=false,aresample=48000`,
      "-c:a", "aac", "-b:a", bitrate, "-movflags", "+faststart", out,
    ]);
    after = await measureLoudness(out);
    if (!gainFixed && Math.abs(after.integratedLufs - targetLufs) > 0.3) {
      // limiting eats a little loudness: make it up once
      gain += targetLufs - after.integratedLufs;
      gainFixed = true;
    } else if (after.truePeakDbtp > truePeak) {
      ceilingDb -= 0.5;
      bitrate = "256k";
    } else break;
  }
  return {
    before: { integratedLufs: before.integratedLufs, truePeakDbtp: before.truePeakDbtp },
    after: { integratedLufs: after.integratedLufs, truePeakDbtp: after.truePeakDbtp, lra: after.lra },
    gainDb: +gain.toFixed(2),
    limiterCeilingDb: ceilingDb,
    aacBitrate: bitrate,
  };
}
