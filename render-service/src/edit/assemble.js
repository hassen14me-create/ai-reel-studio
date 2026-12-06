// Assembler: shots (with roles) + photos + texts + length + BPM -> a timeline the renderer turns into a reel.
// Pure and deterministic (same input, same timeline). Follows the reel-editing skill:
//   hook (bar 1) -> build (varied cuts on the beat, whip in, crash zoom into the drop) -> hero (on a bar,
//   flash, held) -> montage (quick cuts) -> offer (the client's real photo + offer card, whip in) -> end card (2 bars).
// Nothing here knows what the product is: roles, texts and colours are inputs.
import { UserError } from "../template.js";

export const SPEEDS = { hook: 0.75, build: 0.8, buildFast: 1.0, hero: 0.9, montage: 1.0, end: 0.6, min: 0.6 };
const BUILD_BEATS = [2, 2, 1, 1, 2, 1, 1, 2, 1, 1];
const WHIP = 0.3; // seconds; the outgoing clip runs WHIP/2 past the cut, the incoming one starts WHIP/2 before it
const REUSE_GAP = 4; // a second use of a shot starts at least this long after the first

const r3 = (x) => Math.round(x * 1000) / 1000;

/**
 * spec: { length, bpm, shots: [{ id, roles[], range: [a, b], speed: "slow"|"fast" }], photos: [{ id, move }],
 *         words: [..], offer, endcard: { title, cta, contact } }
 * avail: { [shotId]: seconds of prepared footage available (forward) } — clamps ranges to the real files.
 * Returns { length, bpm, beat, bar, sections, cuts[], transitions[], texts[], endcard, sfx[], warnings[] }.
 */
export function assemble(spec, avail = {}) {
  const L = Number(spec.length);
  const bpm = Number(spec.bpm ?? 120);
  const beat = 60 / bpm;
  const bar = 4 * beat;
  if (!(L >= 12 && L <= 45)) throw new UserError(`reel length must be 12-45 s (got ${spec.length})`);
  if (Math.abs(L / beat - Math.round(L / beat)) > 1e-6) throw new UserError(`reel length ${L} s is not a whole number of beats at ${bpm} BPM (${r3(beat)} s)`);
  const warnings = [];

  // ---- sections (seconds), snapped to bars
  const snapBar = (t) => Math.round(t / bar) * bar;
  const end = { start: L - 2 * bar, end: L };
  const offerOn = Boolean(spec.photos?.length);
  const offer = offerOn ? { start: end.start - bar, end: end.start } : null;
  const bodyEnd = offer ? offer.start : end.start;
  const hook = { start: 0, end: bar };
  const heroStart = Math.max(2 * bar, snapBar(end.start * 0.5));
  const hero = { start: heroStart, end: Math.min(heroStart + 1.5 * bar, bodyEnd) };
  const build = { start: bar, end: hero.start };
  const montage = hero.end < bodyEnd ? { start: hero.end, end: bodyEnd } : null;
  if (build.end - build.start < bar) throw new UserError(`reel too short for a build section (${L} s)`);

  // ---- pieces and their state
  const pieces = spec.shots.map((s) => {
    const maxEnd = avail[s.id] !== undefined ? Math.min(s.range[1], avail[s.id]) : s.range[1];
    return { ...s, a: s.range[0], b: maxEnd, cursor: s.range[0], uses: 0, lastStart: -Infinity };
  });
  const byRole = (role) => pieces.filter((p) => p.roles.includes(role));
  const hookP = byRole("hook")[0] ?? byRole("build")[0];
  const heroP = byRole("hero")[0] ?? [...pieces].sort((x, y) => y.b - y.a - (x.b - x.a))[0];
  const endP = byRole("end")[0] ?? heroP;
  const buildPool = byRole("build");
  if (!hookP || !heroP || !buildPool.length) throw new UserError("shots need at least one hook or build shot and one hero shot");

  const cuts = [];
  const speedFor = (p, role) => (role === "build" && p.speed === "fast" ? SPEEDS.buildFast : SPEEDS[role]);
  /** Take `dur` seconds on screen (+ ext seconds of overlap) from piece p at a preferred speed. */
  // A shot is shown in at most 2 passes: the first pass moves forward through fresh footage (several
  // cuts can come from it); the second pass starts again from the beginning, mirrored.
  const take = (p, t, dur, ext, speed, role) => {
    const span = dur + ext;
    let sp = speed;
    let start = p.cursor;
    let mirror = false;
    if (p.passes === undefined) p.passes = 0;
    if (p.passes === 0 || start + span * sp > p.b + 1e-9) {
      if (p.passes > 0) {
        if (p.passes >= 2) return null;
        mirror = true; // second pass
      }
      if (p.passes > 0 || start + span * sp > p.b + 1e-9) start = p.a;
      if (start + span * sp > p.b + 1e-9) sp = (p.b - start) / span;
      p.passes += 1;
    }
    if (sp < SPEEDS.min - 1e-9) {
      p.passes -= 1;
      return null;
    }
    if (p.passes >= 2) mirror = true; // every cut of the second pass stays mirrored
    const c = { id: `c${cuts.length + 1}`, kind: "shot", role, t: r3(t), dur: r3(dur), shot: p.id, srcStart: r3(start), speed: r3(sp), mirror, ext: r3(ext) };
    p.cursor = start + span * sp;
    p.uses += 1;
    p.lastStart = t;
    cuts.push(c);
    return c;
  };
  /** Next build shot: not the one just shown, preferring shots not shown in the last REUSE_GAP seconds. */
  const pick = (pool, t, dur, ext, role) => {
    const prev = cuts.at(-1)?.shot;
    const order = pool.filter((p) => p.id !== prev).sort((x, y) => x.lastStart - y.lastStart);
    for (const p of order) {
      if (p.uses > 0 && t - p.lastStart < REUSE_GAP && order.some((q) => q.uses === 0)) continue;
      const c = take(p, t, dur, ext, speedFor(p, role), role);
      if (c) return c;
    }
    const any = pool.find((p) => p.id !== prev) ?? pool[0];
    const c = take(any, t, dur, ext, SPEEDS.min, role);
    if (!c) throw new UserError(`not enough footage to fill the ${role} section; add shots or shorten the reel`);
    warnings.push(`${role} at ${r3(t)} s reuses ${any.id} sooner than ${REUSE_GAP} s`);
    return c;
  };


  // ---- hook
  const hookCut = take(hookP, hook.start, hook.end - hook.start, WHIP / 2, speedFor(hookP, "hook"), "hook");
  if (!hookCut) throw new UserError(`hook shot ${hookP.id} is too short`);
  hookCut.motion = { from: 1.42, to: 1.06, dur: 0.95, ease: "expo.out" };

  // ---- build: varied cut lengths on the beat; the last cut is one beat with a crash zoom into the drop
  const beats = Math.round((build.end - build.start) / beat);
  const pattern = [];
  for (let left = beats - 1, i = 0; left > 0; i++) {
    const n = Math.min(BUILD_BEATS[i % BUILD_BEATS.length], left);
    pattern.push(n);
    left -= n;
  }
  pattern.push(1);
  let t = build.start;
  pattern.forEach((n, i) => {
    const dur = n * beat;
    const first = i === 0;
    const pool = buildPool.length > 1 ? buildPool : pieces;
    const c = pick(pool, t, dur, first ? WHIP / 2 : 0, "build");
    c.motion = n >= 2 ? { from: 1.0, to: 1.07, dur, ease: "none" } : { from: 1.16, to: 1.04, dur: Math.min(dur, 0.5), ease: "power2.out" };
    if (i === pattern.length - 1) {
      c.crash = true;
      c.motion = { from: 1.0, to: 1.5, dur, ease: "power2.in" };
    }
    t += dur;
  });

  // ---- hero: on the bar, entered with a flash; settle, shake, slow push
  const heroDur = hero.end - hero.start;
  const heroCut = take(heroP, hero.start, heroDur, montage ? 0 : offer ? WHIP / 2 : 0, speedFor(heroP, "hero"), "hero");
  if (!heroCut) throw new UserError(`hero shot ${heroP.id} is too short for ${r3(heroDur)} s`);
  heroCut.motion = { from: 1.18, to: 1.05, dur: 0.5, ease: "power3.out", then: { to: 1.08, dur: heroDur - 0.5, ease: "none" } };
  heroCut.shake = 14;

  // ---- montage: quick one-beat punch cuts
  if (montage) {
    const n = Math.round((montage.end - montage.start) / beat);
    for (let k = 0; k < n; k++) {
      const last = k === n - 1;
      const c = pick(buildPool, montage.start + k * beat, beat, last && offer ? WHIP / 2 : 0, "montage");
      c.motion = { from: 1.2, to: 1.06, dur: beat, ease: "power2.out" };
    }
  }

  // ---- offer: the client's real photo (slow push) + the offer card
  const texts = [];
  if (offer) {
    const ph = spec.photos[0];
    cuts.push({ id: `c${cuts.length + 1}`, kind: "photo", role: "offer", t: r3(offer.start), dur: r3(offer.end - offer.start), photo: ph.id, ext: 0, motion: ph.move === "pan" ? { from: 1.08, to: 1.08, x: [-30, 30], dur: offer.end - offer.start, ease: "none" } : { from: 1.0, to: 1.08, dur: offer.end - offer.start, ease: "none" } });
    if (spec.offer) texts.push({ t: r3(offer.start + 0.2), dur: r3(offer.end - offer.start - 0.3), text: spec.offer, style: "card" });
  }

  // ---- end card over the end shot (mirrored when it repeats the hero), slowed, small shake
  const endDur = end.end - end.start;
  let endCut = take(endP, end.start, endDur, 0, SPEEDS.end, "end");
  if (endCut) {
    if (endP === heroP) endCut.mirror = true;
    endCut.motion = { from: 1.1, to: 1.02, dur: 1.0, ease: "power3.out", then: { to: 1.07, dur: endDur - 1.0, ease: "none" } };
    endCut.shake = 7;
  } else if (spec.photos?.length) {
    // no shot long enough under the end card: the client's real photo, slowly pushed
    endCut = { id: `c${cuts.length + 1}`, kind: "photo", role: "end", t: r3(end.start), dur: r3(endDur), photo: spec.photos[0].id, ext: 0, motion: { from: 1.0, to: 1.06, dur: endDur, ease: "none" } };
    cuts.push(endCut);
    warnings.push(`end card over the photo: no shot has ${r3(endDur * SPEEDS.min)} s of footage left`);
  } else throw new UserError(`end shot ${endP.id} is too short for the ${r3(endDur)} s end card at ${SPEEDS.min}x`);

  // ---- word hits: hook, then spread over the build, all clear of the hero
  const words = (spec.words ?? []).filter(Boolean);
  const wordSlots = [
    { t: 0.1, dur: Math.min(1.5, bar - 0.4), style: "rise" },
    { t: build.start + beat, dur: 1.3, style: "wipe" },
    { t: build.start + Math.ceil((build.end - build.start) / 2 / beat) * beat + beat, dur: 1.0, style: "slam" },
  ];
  words.slice(0, 3).forEach((w, i) => {
    const s = wordSlots[i];
    const dur = Math.min(s.dur, hero.start - 0.25 - s.t);
    if (dur < 0.8) warnings.push(`word "${w}" dropped: no room before the hero`);
    else texts.push({ t: r3(s.t), dur: r3(dur), text: w, style: s.style });
  });
  if (words.length > 3) warnings.push(`only 3 word hits are used (got ${words.length})`);

  // ---- transitions and their sound effects (peaks: whoosh 0.165 s into the file, impacts 0.076 / 2.066 s)
  const transitions = [];
  const sfx = [{ file: "impact-bass-1.mp3", t: 0, mediaStart: 0.03, dur: 2, volume: 0.3, why: "hook" }];
  const firstBuild = cuts.find((c) => c.role === "build");
  transitions.push({ kind: "whip", at: build.start, dur: WHIP, out: hookCut.id, in: firstBuild.id, dir: 1 });
  sfx.push({ file: "whoosh-short.mp3", t: r3(build.start - WHIP / 2 - 0.015), dur: 0.57, volume: 0.5, why: "whip into the build" });
  const crashCut = cuts.find((c) => c.crash);
  if (crashCut) {
    transitions.push({ kind: "crash", cut: crashCut.id, at: crashCut.t, dur: crashCut.dur });
    sfx.push({ file: "whoosh-short.mp3", t: r3(crashCut.t + 0.035), dur: r3(Math.min(0.57, crashCut.dur - 0.035)), volume: 0.42, why: "crash zoom" });
  }
  transitions.push({ kind: "flash", at: hero.start });
  sfx.push({ file: "impact-bass-1.mp3", t: r3(hero.start - 0.076), dur: 2.12, volume: 0.38, why: "drop" });
  if (offer) {
    const before = [...cuts].filter((c) => c.kind === "shot" && c.t < offer.start).sort((x, y) => x.t - y.t).at(-1);
    const photoCut = cuts.find((c) => c.kind === "photo");
    transitions.push({ kind: "whip", at: offer.start, dur: WHIP, out: before.id, in: photoCut.id, dir: -1 });
    sfx.push({ file: "whoosh-short.mp3", t: r3(offer.start - WHIP / 2 - 0.015), dur: 0.57, volume: 0.5, why: "whip into the offer" });
  }
  sfx.push({ file: "impact-bass-2.mp3", t: r3(end.start - 0.866), mediaStart: 1.2, dur: 1.39, volume: 0.28, why: "end card" });

  cuts.sort((x, y) => x.t - y.t || (x.kind === "photo" ? 1 : -1));
  cuts.forEach((c, i) => (c.track = i % 2));
  const sections = { hook, build, hero, ...(montage ? { montage } : {}), ...(offer ? { offer } : {}), end };
  for (const k of Object.keys(sections)) sections[k] = [r3(sections[k].start), r3(sections[k].end)];
  return {
    length: L,
    bpm,
    beat: r3(beat),
    bar: r3(bar),
    sections,
    cuts,
    transitions,
    texts,
    endcard: { t: r3(end.start), dur: r3(endDur), ...spec.endcard },
    sfx,
    warnings,
  };
}

/** Timeline checks that don't need the files: cuts tile the reel, cuts on beats, reuse limits. */
export function checkTimeline(tl) {
  const problems = [];
  const warnings = [];
  const onScreen = [...tl.cuts].sort((a, b) => a.t - b.t);
  let at = 0;
  for (const c of onScreen) {
    if (Math.abs(c.t - at) > 1e-3) problems.push(`gap or overlap at ${at} s (next cut ${c.id} starts at ${c.t} s)`);
    at = r3(c.t + c.dur);
    const k = c.t / tl.beat;
    if (Math.abs(k - Math.round(k)) > 1e-3) warnings.push(`${c.id} starts off the beat (${c.t} s)`);
  }
  if (Math.abs(at - tl.length) > 1e-3) problems.push(`cuts end at ${at} s, reel is ${tl.length} s`);
  const uses = {};
  for (const c of onScreen.filter((x) => x.kind === "shot")) uses[c.shot] = (uses[c.shot] ?? 0) + 1;
  for (const [id, n] of Object.entries(uses)) if (n > 3) warnings.push(`${id} is cut in ${n} times`);
  for (let i = 1; i < onScreen.length; i++) if (onScreen[i].shot && onScreen[i].shot === onScreen[i - 1].shot) warnings.push(`${onScreen[i].id} repeats ${onScreen[i].shot} right after itself`);
  return { problems, warnings };
}
