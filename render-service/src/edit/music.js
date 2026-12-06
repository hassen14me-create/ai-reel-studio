// The music bed for a reel of any length. Up to the track's length: trimmed (the existing prepareMusic:
// loudness-normalised, faded out). Longer: the track's start and ending are kept and a bar-aligned middle
// section is repeated in between (20 ms crossfades at the joins), then the same trim/normalise/fade.
import fsp from "node:fs/promises";
import path from "node:path";
import { ffmpeg, probe } from "../media.js";
import { prepareMusic } from "../audio.js";
import { UserError } from "../template.js";

const XFADE = 0.02;

/**
 * The repeat section [start, end) in track seconds. loop: { start, end } from the input when the track has
 * loop points; otherwise whole bars from the middle half of the track, counted from beatOffset.
 */
export function loopSection({ trackLength, bpm, beatOffset = 0, loop }) {
  const bar = (4 * 60) / bpm;
  if (loop?.start !== undefined && loop?.end !== undefined) {
    if (!(loop.end - loop.start >= bar - 1e-6)) throw new UserError("music loop must be at least one bar long");
    return { start: loop.start, end: loop.end };
  }
  const start = beatOffset + bar * Math.ceil((trackLength * 0.25 - beatOffset) / bar - 1e-9);
  const end = beatOffset + bar * Math.floor((trackLength * 0.75 - beatOffset) / bar + 1e-9);
  if (end - start < bar - 1e-6) throw new UserError(`music track (${trackLength.toFixed(2)} s) is too short to loop; give it loop points or use a longer track`);
  return { start, end };
}

/** How many extra repeats are needed so that offset + reel length fits. */
export function repeatsNeeded({ trackLength, offset = 0, length, section }) {
  const missing = offset + length - trackLength;
  if (missing <= 0) return 0;
  return Math.ceil((missing + 0.5) / (section.end - section.start - XFADE));
}

/** Writes the bed to `out`. Returns prepareMusic's facts + { extended: { repeats, section } | null }. */
export async function buildMusic(src, out, { length, bpm, beatOffset = 0, offset = 0, loop, targetLufs = -15.5, fadeOut = 1.5 }) {
  const info = await probe(src);
  const trackLength = info.audio?.duration || info.duration;
  if (!trackLength) throw new UserError("music has no audio stream");
  const section = loopSection({ trackLength, bpm, beatOffset, loop });
  const repeats = repeatsNeeded({ trackLength, offset, length, section });
  if (!repeats) return { ...(await prepareMusic(src, out, { offset, duration: length, targetLufs, fadeOut })), extended: null };

  // head [0, end) + repeats x [start, end) + tail [end, trackLength), joined with short crossfades
  const parts = [[0, section.end], ...Array.from({ length: repeats }, () => [section.start, section.end]), [section.end, trackLength]];
  const graph = [];
  parts.forEach(([a, b], i) => graph.push(`[0:a]atrim=start=${a}:end=${b},asetpts=PTS-STARTPTS[p${i}]`));
  let last = "p0";
  for (let i = 1; i < parts.length; i++) {
    graph.push(`[${last}][p${i}]acrossfade=d=${XFADE}:c1=tri:c2=tri[x${i}]`);
    last = `x${i}`;
  }
  const longer = path.join(path.dirname(out), "music-extended.wav");
  await ffmpeg(["-i", src, "-filter_complex", graph.join(";"), "-map", `[${last}]`, "-c:a", "pcm_s16le", longer]);
  const facts = await prepareMusic(longer, out, { offset, duration: length, targetLufs, fadeOut });
  await fsp.rm(longer, { force: true });
  return { ...facts, extended: { repeats, section: { start: +section.start.toFixed(3), end: +section.end.toFixed(3) } } };
}
