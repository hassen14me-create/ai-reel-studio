# The arranger: a pack's music (sound/packs/<name>.py, plain data) played over a video's sections. The engine knows
# nothing about any instrument or pack: it reads the pack's instruments, chords, drum patterns, bass and arpeggio
# patterns, melodic lines and mix, and plays them on the video's beat grid.
#
# Sections (plan()): intro (the hook), main (until the build), build (the bar or two before the drop: drum roll,
# riser, a filter opening), drop (on the showpiece: the storyboard's "drop" scene, else its first split, list, price,
# punch-in or spotlight, else the cut after the hook; the band's full sound), ending (the end card: the cadence lands on
# the button with the last hit, then the chord rings out). Bars count from the drop, so the drop is a downbeat.
# Harmony: the intro sits on the tonic, the main and the drop walk the pack's 2-4 chords (one a bar, the drop starting
# on the first), the build and the ending sit on the last (the dominant), the button resolves to the tonic.
# Groove: patterns of 16th-note ticks (16 a bar in 4/4, 12 in 6/8), accents on the beats, ghost notes, a fill on every
# 4th bar, human timing (about +-10 ms) and loudness; a crescendo through the build.
import importlib
import math

import numpy as np

from . import effects as FX
from .core import SR, hz, make, pan

METERS = {"4/4": (4, 4), "6/8": (2, 6)}           # beats a bar, 16th ticks a beat
DROP_BLOCKS = ("split", "list", "price", "punch", "spotlight")
LEVEL = -16.5                                      # the music's level before the effects and master (the old synth's)
SECTIONS = ("intro", "main", "build", "drop", "ending")


def r6(v):
    return round(float(v), 6)


def load_pack(name):
    try:
        mod = importlib.import_module(f"{__package__}.packs.{name}")
    except ModuleNotFoundError:
        raise ValueError(f"no music pack {name!r} (a module in storyboard/sound/packs/)")
    P = mod.PACK
    for k in ("name", "bpm", "meter", "scale", "instruments", "chords", "tonic", "sections", "mix", "space", "master"):
        if k not in P: raise ValueError(f"music pack {name}: missing {k!r}")
    if P["meter"] not in METERS: raise ValueError(f"music pack {name}: meter {P['meter']!r} (known: {', '.join(METERS)})")
    return P


def plan(pack, length, beat, grid0, starts, blocks, end_t0, button, drop_scene=None):
    """Where the sections fall in this video (all times in s)."""
    per, tpb = METERS[pack["meter"]]
    bar = per * beat
    if drop_scene is None:
        drop_scene = next((i for i, b in enumerate(blocks) if 0 < i < len(blocks) - 1 and b in DROP_BLOCKS), 1)
    drop = starts[drop_scene]
    hook_end = starts[1] if len(starts) > 1 else drop
    before = drop - grid0
    build = drop - min(2 * bar if bar < 1.8 and before >= 3 * bar - 1e-6 else bar, before)       # one bar, two short ones
    secs = []
    for name, a, b in (("intro", 0.0, min(hook_end, build)), ("main", min(hook_end, build), build), ("build", build, drop),
                       ("drop", drop, end_t0), ("ending", end_t0, length)):
        if b - a > 1e-6: secs.append({"name": name, "t0": r6(a), "t1": r6(b)})
    return {"pack": pack["name"], "bpm": pack["bpm"], "meter": pack["meter"], "beat": r6(beat), "bar": r6(bar),
            "tick": r6(beat / tpb), "anchor": r6(drop), "grid0": r6(grid0), "length": r6(length), "drop": r6(drop),
            "drop_scene": drop_scene, "end": r6(end_t0), "button": r6(button), "sections": secs}


class Band:
    def __init__(self, pack, plan, seed):
        self.P, self.pl = pack, plan
        self.rng = np.random.default_rng(seed)
        self.N = int(SR * plan["length"])                 # as the version-1 mixer counts it: the sample count the tests and the mux expect
        self.inst = {k: make(v[0], **v[1]) for k, v in pack["instruments"].items()}
        per, self.tpb = METERS[pack["meter"]]
        self.tpbar = per * self.tpb
        self.tick, self.bar, self.anchor = plan["tick"], plan["bar"], plan["anchor"]
        self.button = plan["button"]
        self.secs = plan["sections"]
        self.scale = sorted(hz(n) for n in pack["scale"])
        hum = pack.get("humanize", {})
        self.hum_s, self.hum_vel = hum.get("ms", 10) / 1000, hum.get("vel", .08)
        self.parts, self.events = {}, []

    # ---------- where and what ----------
    def section(self, t):
        for s in self.secs:
            if s["t0"] - 1e-9 <= t < s["t1"] - 1e-9: return s["name"]
        return None

    def spec(self, name):
        return self.P["sections"].get(name) or {}

    def sec(self, name):
        return next((s for s in self.secs if s["name"] == name), None)

    def chord(self, t):
        s = self.section(t)
        prog = self.P["chords"]
        if t >= self.button - 1e-9 or s in (None, "intro"): return self.P["tonic"]
        if s in ("build", "ending"): return prog[-1]
        return prog[math.floor((t - self.anchor) / self.bar + 1e-6) % len(prog)]

    def upper(self, f):
        return next((g for g in self.scale if g > f * 1.01), f * 2 ** (2 / 12))

    def lower(self, f):
        return next((g for g in reversed(self.scale) if g < f / 1.01), f / 2 ** (2 / 12))

    def human(self, t):
        return t + float(np.clip(self.rng.normal(0, self.hum_s / 2.5), -self.hum_s, self.hum_s))

    def vel(self, v):
        return float(np.clip(v * (1 + self.rng.normal(0, self.hum_vel)), .05, 1.0))

    def put(self, layer, x, t):
        buf = self.parts.setdefault(layer, np.zeros((self.N, 2)))
        st = x if x.ndim == 2 else pan(x, self.P["mix"].get(layer, {}).get("pan", 0.0))
        i = int(round(t * SR))
        if i >= self.N: return
        if i < 0: st, i = st[-i:], 0
        j = min(self.N, i + len(st))
        buf[i:j] += st[:j - i]

    def bars(self):
        """Every bar line from before the start to the button."""
        b0 = math.floor((0 - self.anchor) / self.bar)
        b1 = math.floor((self.button - self.anchor) / self.bar)
        return [self.anchor + b * self.bar for b in range(b0, b1 + 1)]

    # ---------- the parts ----------
    def drums(self):
        P = self.P
        build = self.sec("build")
        every = P.get("fill_every", 4)
        k0 = math.ceil((0 - self.anchor) / self.tick - 1e-9)
        k1 = math.floor((self.button - self.anchor) / self.tick - 1e-9)
        for layer, pats in P.get("drums", {}).items():
            inst = self.inst[layer]
            ghost = P.get("ghosts", {}).get(layer)
            for k in range(k0, k1 + 1):
                t = self.anchor + k * self.tick
                if t < 0 or t >= self.button - 1e-6: continue
                s = self.section(t)
                sp = self.spec(s).get("drums", {}).get(layer)
                if not sp: continue
                name, scale = (sp, 1.0) if isinstance(sp, str) else sp
                pos, bar_i = k % self.tpbar, k // self.tpbar
                pat = pats[name]
                ch = pat[pos % len(pat)]
                fill = pats.get("fill")
                if fill and s in ("main", "drop") and (bar_i + 1) % every == 0 and pos >= self.tpbar - len(fill):
                    ch = fill[pos - (self.tpbar - len(fill))]
                v = scale
                if s == "build" and build: v *= .5 + .5 * (t - build["t0"]) / max(1e-6, build["t1"] - build["t0"])
                if ch == ".":
                    if not (ghost and s in ghost.get("in", ("main", "drop")) and self.rng.random() < ghost["prob"]): continue
                    stroke, v = ghost["stroke"], v * ghost["vel"]
                elif ch in inst.strokes: stroke = ch
                elif ch.upper() in inst.strokes: stroke, v = ch.upper(), v * .5
                else: raise ValueError(f"{P['name']} drums {layer}.{name}: {ch!r} is not a stroke of {inst.name} ({inst.strokes})")
                accent = 1.0 if pos == 0 else .88 if pos % self.tpb == 0 else .72
                v = self.vel(v * accent)
                self.put(layer, inst.hit(stroke, v, self.rng), self.human(t))
                self.events.append(("drum", layer, t, stroke, 0, v))
        for layer, stroke, v in P.get("ending", {}).get("hit", ()):
            self.put(layer, self.inst[layer].hit(stroke, v, self.rng), self.button)
            self.events.append(("drum", layer, self.button, stroke, 0, v))

    def pattern_notes(self, table, key, tones_of):
        """Bass or arpeggio notes: for every bar and every entry of the pattern its section names, the chord's tone."""
        for layer, pats in table.items():
            inst = self.inst[layer]
            for bt in self.bars():
                for name, entries in pats.items():
                    for tick, idx, ln, v in entries:
                        t = bt + tick * self.tick
                        if t < 0 or t >= self.button - 1e-6: continue
                        sp = self.spec(self.section(t)).get(key, {})
                        want = sp.get(layer) if isinstance(sp, dict) else sp
                        if (want[0] if isinstance(want, tuple) else want) != name: continue
                        scale = want[1] if isinstance(want, tuple) else 1.0
                        tones = tones_of(self.chord(t))
                        f = hz(tones[idx % len(tones)]) * 2 ** (idx // len(tones))
                        dur = min(ln * self.tick * .95, self.button - t)
                        vv = self.vel(v * scale)
                        self.put(layer, inst.note(f, dur, vv, self.rng), self.human(t))
                        self.events.append((key, layer, t, f, dur, vv))

    def pads(self):
        for layer in [k for k, (n, _) in self.P["instruments"].items() if n == "pad"]:
            inst = self.inst[layer]
            for bt in self.bars():
                t0 = max(0.0, bt)
                t1 = min(bt + self.bar, self.button)
                if t1 - t0 < .05: continue
                v = self.spec(self.section(t0)).get("pad")
                if not v: continue
                ch = self.chord(t0)
                self.put(layer, inst.chord([hz(n) for n in ch["pad"]], t1 - t0, v, self.rng), t0)
            end = self.P.get("ending", {}).get("pad")
            if end: self.put(layer, inst.chord([hz(n) for n in self.P["tonic"]["pad"]], max(.5, self.pl["length"] - self.button - .4), end, self.rng), self.button)

    def lines(self):
        for layer, by_sec in self.P.get("lines", {}).items():
            inst = self.inst[layer]
            for s in self.secs:
                phrases = by_sec.get(s["name"])
                if not phrases: continue
                k = math.ceil((s["t0"] - self.anchor) / self.bar - 1e-6)
                t = self.anchor + k * self.bar if s["name"] not in ("intro", "build") else s["t0"]
                idx = 0
                while t < s["t1"] - 1e-6:
                    ph = phrases[idx % len(phrases)]
                    idx += 1
                    notes = []
                    for tick, note, ln, *orn in ph["notes"]:
                        nt = t + tick * self.tick
                        if nt >= s["t1"] - .05: break
                        f = hz(note)
                        notes.append({"t": nt, "f": f, "dur": min(ln * self.tick, s["t1"] - nt), "vel": ph.get("vel", .85),
                                      "orn": orn[0] if orn else None, "to": self.upper(f)})
                    self.play(layer, inst, notes)
                    t += ph["bars"] * self.bar
            cad = self.P.get("cadence", {}).get(layer)
            if cad:
                notes = [{"t": self.button + tick * self.tick, "f": hz(note), "dur": ln * self.tick, "vel": .9,
                          "orn": orn[0] if orn else None, "to": self.upper(hz(note))} for tick, note, ln, *orn in cad]
                self.play(layer, inst, [n for n in notes if n["t"] >= 0])

    def play(self, layer, inst, notes):
        if not notes: return
        for n in notes: n["t"], n["vel"] = self.human(n["t"]), self.vel(n["vel"])
        for n in notes: self.events.append(("line", layer, n["t"], n["f"], n["dur"], n["vel"]))
        if inst.kind == "legato":
            t0 = notes[0]["t"]
            self.put(layer, inst.phrase([{**n, "t": n["t"] - t0} for n in notes], self.rng), t0)
            return
        for n in notes:
            f, d, v, orn = n["f"], n["dur"], n["vel"], n["orn"]
            if orn == "gr": self.put(layer, inst.note(n["to"], .06, v * .6, self.rng), n["t"] - .06)
            if orn == "sl": self.put(layer, inst.note(self.lower(f), .07, v * .55, self.rng), n["t"] - .07)
            if orn in ("tr", "trem"):
                step = 1 / 12 if orn == "tr" else 1 / 14
                for j in range(max(1, int(d / step))):
                    g = n["to"] if orn == "tr" and j % 2 else f
                    self.put(layer, inst.note(g, step * 1.6, v * (.8 if j else 1) * (1 - .3 * j / max(1, d / step)), self.rng), n["t"] + j * step)
                continue
            self.put(layer, inst.note(f, d, v, self.rng), n["t"])

    def structure_fx(self):
        if "fx" not in self.inst: return
        fx = self.inst["fx"]
        e = self.P.get("fx", {})
        b = self.sec("build")
        if b and e.get("riser"): self.put("fx", fx.fx("riser", b["t1"] - b["t0"], e["riser"], self.rng), b["t0"])
        if self.sec("drop") and e.get("impact"): self.put("fx", fx.fx("impact", 2.5, e["impact"], self.rng), self.pl["drop"])
        for kind, v in self.P.get("ending", {}).get("fx", ()): self.put("fx", fx.fx(kind, 2.5, v, self.rng), self.button)

    # ---------- the mix ----------
    def mix(self):
        P, N = self.P, self.N
        dry = np.zeros((N, 2)); rsend = np.zeros((N, 2)); dsend = np.zeros((N, 2))
        pump = P.get("pump")
        env = FX.duck(N, [t for kind, layer, t, st, *_ in self.events if kind == "drum" and layer == pump["source"] and st in pump["strokes"]],
                      pump["depth"], hold=.03, release=pump.get("release", .14)) if pump else None
        energy = {}
        for layer, buf in self.parts.items():
            m = P["mix"].get(layer, {})
            x = buf * 10 ** (m.get("gain", 0) / 20)
            if m.get("eq"): x = FX.eq(x, **m["eq"])
            if m.get("width") is not None: x = FX.width(x, m["width"])
            if pump and layer in pump["targets"]: x = x * env[:, None]
            energy[layer] = FX.k_power(x, SR)
            dry += x
            rsend += x * m.get("reverb", 0)
            dsend += x * m.get("delay", 0)
        sp = P["space"]
        out = dry
        if np.any(rsend): out = out + FX.reverb(rsend, **sp["reverb"]) * 10 ** (sp.get("reverb_return", 0) / 20)
        if sp.get("delay") and np.any(dsend):
            d = sp["delay"]
            out = out + FX.delay(dsend, d["beats"] * self.pl["beat"], d.get("feedback", .3), d.get("repeats", 4), d.get("tone", 3500)) * 10 ** (d.get("return", -12) / 20)
        b = self.sec("build")
        sw = P["master"].get("build_sweep")
        if b and sw:                                                    # the filter opens through the build into the drop
            a0, a1 = int(b["t0"] * SR), min(N, int((b["t1"] + .05) * SR))
            seg = FX.sweep(out[a0:a1], 0, b["t1"] - b["t0"], sw, 16000)
            x = min(len(seg), int(.04 * SR))
            seg[:x] = out[a0:a0 + x] * (1 - np.linspace(0, 1, x))[:, None] + seg[:x] * np.linspace(0, 1, x)[:, None]
            out[a0:a1] = seg
        ms = P["master"]
        if ms.get("eq"): out = FX.eq(out, **ms["eq"])
        if ms.get("drive"): out = FX.saturate(out / (np.max(np.abs(out)) + 1e-9), ms["drive"])
        if ms.get("width") is not None: out = FX.width(out, ms["width"])
        n = min(N, int(.01 * SR)); out[:n] *= np.linspace(0, 1, n)[:, None]
        n = min(N, int(.3 * SR)); out[N - n:] *= np.linspace(1, 0, n)[:, None]
        lv = FX.lufs(out, SR)
        if math.isfinite(lv): out *= 10 ** ((LEVEL - lv) / 20)
        return out, energy


def render(pack, plan, seed):
    """The music for a plan: stereo float at SR, at LEVEL LUFS, and what was played (for reports and tests)."""
    B = Band(pack, plan, seed)
    B.drums()
    B.pattern_notes(pack.get("bass", {}), "bass", lambda c: c["bass"])
    B.pattern_notes(pack.get("arps", {}), "arps", lambda c: c["arp"])
    B.pads()
    B.lines()
    B.structure_fx()
    out, energy = B.mix()
    tot = sum(energy.values()) or 1.0
    roles = {}
    for kind, layer, *_ in B.events: roles.setdefault(layer, kind)
    info = {"events": len(B.events), "energy_share": {k: round(v / tot, 3) for k, v in sorted(energy.items())},
            "melody_share": round(sum(v for k, v in energy.items() if roles.get(k) in ("line", "arps")) / tot, 3),
            "per_layer": {k: sum(1 for e in B.events if e[1] == k) for k in sorted({e[1] for e in B.events})},
            "lines": [(e[1], e[2], e[3], e[4]) for e in B.events if e[0] == "line"]}
    return out, info


def band_soundtrack(tl, style):
    """A version-2 video's soundtrack: the pack's band over the video's sections, the picture's effects on top (the music
    dipping under the big hits), mastered to -14 LUFS with a -2 dBTP true-peak limit. Stereo float."""
    from ..audio import Mix
    pl = tl["music"]
    music, info = render(load_pack(pl["pack"]), pl, tl["seed"])
    N = len(music)
    music = music * FX.duck(N, [e["t"] for e in tl["sfx"] if e["sound"] == "hit" and e["gain"] >= .45], 3.0)[:, None]
    m = Mix(tl["length"], tl["seed"])
    for e in tl["sfx"]: m.add(m.sfx(e), e["t"], e["gain"])
    sfx = np.zeros(N)
    sfx[:min(N, len(m.mix))] = m.mix[:N]
    out, tl["master"] = FX.master(music + sfx[:, None], SR, -14.0, -2.0)
    tl["master"]["band"] = {k: info[k] for k in ("melody_share", "per_layer")}
    return out


def clip_plan(pack, seconds=12.0):
    """A short clip's sections, for listening: the hook for a bar, the build for the next, the drop until the end card
    (the last 2.6 s, its button 1.1 s in)."""
    beat = 60 / pack["bpm"]
    grid0 = pack.get("start", 0.0)
    bar = METERS[pack["meter"]][0] * beat
    x0 = grid0 + math.floor((seconds - 2.6 - grid0) / beat) * beat
    starts = [0.0, grid0 + bar, grid0 + 2 * bar, x0]
    return plan(pack, seconds, beat, grid0, starts, ["hook", "closeup", "split", "end_card"], x0, x0 + 1.1)
