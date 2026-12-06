# Version 1's soundtrack (the reference's; version 2 plays the pack's band, sound/arrange.py, and only borrows the effects
# below), synthesized in code from the resolved timeline: the pack's rhythm on a drum kit, its melody and drone,
# and the pack's sound effects on the picture events. The home pack is audio_dish2.py's (darbuka in maqsum, plucked
# oud-style melody in maqam Hijaz, the same instruments and mastering); the grill pack adds a deep tabl, claps and a
# reed, the sweets pack riq jingles and santur-like hammered strings. The times come from the timeline (music_plan and
# sound_events in timeline.py), so the music follows the length and every effect lands on its event.
import wave

import numpy as np

SR = 44100


class Mix:
    def __init__(self, length, seed):
        self.length = length
        self.N = int(SR * length)
        self.mix = np.zeros(self.N)
        self.rng = np.random.default_rng(seed)

    def add(self, sig, t, gain=1.0):
        i = int(t * SR)
        if i >= self.N: return
        j = min(self.N, i + len(sig))
        self.mix[i:j] += sig[:j - i] * gain

    # ---- instruments (the reference's, drawing their noise from one generator in the reference's order) ----
    @staticmethod
    def env(n, attack=.002, decay=.2):
        t = np.arange(n) / SR
        a = np.clip(t / attack, 0, 1)
        return a * np.exp(-t / decay)

    def doum(self):
        n = int(.5 * SR); t = np.arange(n) / SR
        f = 55 + 70 * np.exp(-t * 30)
        ph = 2 * np.pi * np.cumsum(f) / SR
        return np.sin(ph) * self.env(n, .001, .16)

    def tek(self):
        n = int(.12 * SR); t = np.arange(n) / SR
        noise = self.rng.standard_normal(n)
        noise = np.convolve(noise, [1, -1], 'same')  # crude high-pass
        ring = np.sin(2 * np.pi * 1850 * t) * .4 + np.sin(2 * np.pi * 620 * t) * .5
        return (noise * .35 + ring) * self.env(n, .0005, .03)

    def pluck(self, freq, dur=1.1, bright=.5):
        n = int(dur * SR); p = int(SR / freq)
        buf = self.rng.uniform(-1, 1, p)
        buf = np.convolve(buf, [bright, 1 - bright], 'same')
        out = np.zeros(n); k = 0
        for i in range(n):
            out[i] = buf[k]
            nxt = (k + 1) % p
            buf[k] = .996 * .5 * (buf[k] + buf[nxt])
            k = nxt
        return out * self.env(n, .002, .55)

    def whoosh(self, dur=.55, up=True):
        n = int(dur * SR); t = np.linspace(0, 1, n)
        noise = self.rng.standard_normal(n)
        cut = (.02 + .25 * t) if up else (.27 - .25 * t)      # sweeping one-pole low-pass
        out = np.zeros(n); y = 0.0
        for i in range(n):
            y += cut[i] * (noise[i] - y); out[i] = y
        shape = np.sin(np.pi * t) ** 2
        return out * shape * 2.2

    def pop(self, f0=900, f1=240, dur=.14):
        n = int(dur * SR); t = np.arange(n) / SR
        f = f1 + (f0 - f1) * np.exp(-t * 40)
        return np.sin(2 * np.pi * np.cumsum(f) / SR) * self.env(n, .001, .045)

    def bell(self, freqs, dur=2.2):
        n = int(dur * SR); t = np.arange(n) / SR; s = np.zeros(n)
        for f in freqs:
            s += np.sin(2 * np.pi * f * t) + .3 * np.sin(2 * np.pi * f * 2.76 * t) * np.exp(-t * 3)
        return s / len(freqs) * self.env(n, .003, .7)

    # ---- the other packs' instruments ----
    def tabl(self):
        """A deep tabl: a lower, longer doum with a skin slap."""
        n = int(.6 * SR); t = np.arange(n) / SR
        f = 42 + 58 * np.exp(-t * 22)
        body = np.sin(2 * np.pi * np.cumsum(f) / SR) * self.env(n, .001, .24)
        return body + self.rng.standard_normal(n) * self.env(n, .0005, .012) * .5

    def clap(self):
        n = int(.25 * SR)
        noise = np.convolve(self.rng.standard_normal(n), [1, 0, -1], 'same')
        env = np.zeros(n)
        for k, d in enumerate((0, .011, .022)):
            i = int(d * SR)
            env[i:] += self.env(n - i, .0005, .006 if k < 2 else .06)
        return noise * env * .5

    def riq(self):
        """Frame-drum jingles: a few high partials and a hiss, short."""
        n = int(.22 * SR); t = np.arange(n) / SR
        ring = sum(np.sin(2 * np.pi * f * t + self.rng.uniform(0, 6.28)) for f in (5600, 7100, 8300, 9700, 11200)) / 5
        noise = np.convolve(self.rng.standard_normal(n), [1, -1], 'same') * .4
        return (ring + noise) * self.env(n, .001, .07)

    def ks(self, freq, dur, bright, decay=.996):
        """Karplus-Strong a period at a time (fast; the reference's pluck goes sample by sample)."""
        n = int(dur * SR); p = int(SR / freq)
        buf = np.convolve(self.rng.uniform(-1, 1, p), [bright, 1 - bright], 'same')
        out = np.empty(n)
        for s in range(0, n, p):
            seg = buf[:min(p, n - s)]
            out[s:s + len(seg)] = seg
            buf = decay * .5 * (buf + np.roll(buf, -1))
        return out * self.env(n, .002, .55)

    def santur(self, freq, dur, bright):
        """Hammered strings: two courses a hair apart, a bright hammer ping, a long ring."""
        a, b = self.ks(freq, dur, bright, .9975), self.ks(freq * 1.0016, dur, bright, .9975)
        n = len(a); t = np.arange(n) / SR
        return (a + b) * .55 + np.sin(2 * np.pi * freq * 2 * t) * self.env(n, .001, .08) * .25

    def reed(self, freq, dur, bright):
        """A double reed pipe (mijwiz-like): two slightly detuned pipes, odd harmonics, vibrato after the attack."""
        n = int(dur * SR); t = np.arange(n) / SR
        vib = 1 + .004 * np.sin(2 * np.pi * 5.5 * t) * np.clip((t - .06) / .1, 0, 1)
        out = np.zeros(n)
        for det in (-.0035, .0035):
            ph = 2 * np.pi * np.cumsum(freq * (1 + det) * vib) / SR
            for k in range(1, 9):
                out += (1 / k) * (1 if k % 2 else bright * .6) * np.sin(k * ph)
        att, rel = np.clip(t / .025, 0, 1), np.clip((dur - t) / .05, 0, 1)
        breath = np.convolve(self.rng.standard_normal(n), [1, -1], 'same') * .02
        return (out * .35 + breath) * att * rel

    def hit(self, f0=110, f1=45, dur=.35, noise=.4):
        n = int(dur * SR); t = np.arange(n) / SR
        f = f1 + (f0 - f1) * np.exp(-t * 18)
        body = np.sin(2 * np.pi * np.cumsum(f) / SR) * self.env(n, .001, dur * .4)
        return body + np.convolve(self.rng.standard_normal(n), [1, -1], 'same') * self.env(n, .0003, .015) * noise

    def sizzle(self, dur=.6):
        """Hiss with sparse crackles, swelling and fading: a grill's sizzle."""
        n = int(dur * SR); tt = np.linspace(0, 1, n)
        hiss = np.convolve(self.rng.standard_normal(n), [1, -1], 'same')
        crack = (self.rng.random(n) < 60 / SR) * self.rng.uniform(.5, 1.5, n)
        crack = np.convolve(crack, np.exp(-np.arange(int(.004 * SR)) / (.0008 * SR)), 'same')
        return (hiss * .35 + crack * 1.2) * np.sin(np.pi * tt) ** 1.5

    def sparkle(self, freqs, every=.06):
        n = int((len(freqs) * every + .6) * SR); out = np.zeros(n)
        for k, f in enumerate(freqs):
            i = int(k * every * SR); t = np.arange(n - i) / SR
            out[i:] += np.sin(2 * np.pi * f * t) * self.env(n - i, .002, .18) * .6
        return out

    # ---- unpitched stand-ins for the tonal effects, over a track with no clear key note ----
    def shimmer(self, dur=1.2):
        """A bell without a pitch: bright noise with a bell's attack and ring."""
        n = int(dur * SR)
        noise = np.convolve(self.rng.standard_normal(n), [1, -2, 1], 'same') * .35
        return noise * self.env(n, .002, .25)

    def ticks(self, count, every=.06):
        n = int((count * every + .2) * SR); out = np.zeros(n)
        for k in range(count):
            i = int(k * every * SR); m = int(.03 * SR)
            out[i:i + m] += np.convolve(self.rng.standard_normal(m), [1, -2, 1], 'same') * self.env(m, .0005, .006) * .5
        return out

    def drum(self, sound):
        return {"doum": self.doum, "tek": self.tek, "tabl": self.tabl, "clap": self.clap, "riq": self.riq}[sound]()

    def note(self, instrument, freq, dur, bright):
        if instrument == "pluck": return self.pluck(freq, dur, bright)
        if instrument == "string": return self.ks(freq, dur, bright)
        if instrument == "santur": return self.santur(freq, dur, bright)
        if instrument == "reed": return self.reed(freq, dur, bright)
        raise ValueError(f"unknown instrument {instrument}")

    def sfx(self, e):
        if e["sound"] == "pop": return self.pop(e["f0"], e["f1"])
        if e["sound"] == "whoosh": return self.whoosh(e["len"], e.get("up", True))
        if e["sound"] == "bell": return self.bell(e["freqs"])
        if e["sound"] == "hit": return self.hit(e["f0"], e["f1"], e["len"], e["noise"])
        if e["sound"] == "sizzle": return self.sizzle(e["len"])
        if e["sound"] == "sparkle": return self.sparkle(e["freqs"], e["every"])
        if e["sound"] == "shimmer": return self.shimmer(e["len"])
        if e["sound"] == "ticks": return self.ticks(e["n"], e["every"])
        raise ValueError(f"unknown sound {e['sound']}")


def soundtrack(tl, style):
    """The mixed, mastered signal for a resolved timeline: version 1, the reference's synthesized music (mono, peak at
    the style's level); version 2, the pack's band (sound/arrange.py; stereo, -14 LUFS, -2 dBTP)."""
    if tl.get("storyboard", 1) > 1 and "sections" in tl.get("music", {}):
        from .sound.arrange import band_soundtrack
        return band_soundtrack(tl, style)
    M, mp = style["music"], tl["music"]
    m = Mix(tl["length"], tl["seed"])
    NOTE = M["notes"]
    E8 = mp["eighth"]

    # rhythm: the pack's pattern on its kit (the reference: maqsum, D doum and T tek), light ghost notes after the hook
    pattern, kit = M["pattern"], M.get("kit")
    t = mp["drums"][0]; step = 0
    while t < mp["drums"][1]:
        hit = pattern[step % len(pattern)]
        if kit is None:
            if hit == 'D': m.add(m.doum(), t, M["doum_gain"])
            elif hit == 'T': m.add(m.tek(), t, M["tek_gain"])
        else:
            for ch in hit or "": m.add(m.drum(kit[ch]["sound"]), t, kit[ch]["gain"])
        if t > mp["ghost_after"] and hit is None and M.get("ghost_gain"): m.add(m.tek(), t, M["ghost_gain"])
        t += E8; step += 1
    m.add(m.drum(M.get("button_drum", "doum")), mp["button"], M["button_doum"])      # button hit

    # melody: the phrases in turn from the first bar after the hook until the end card; drone on the bar downbeats
    seq = [n for ph in M["phrases"] for n in ph]
    md = M["melody"]
    t0 = mp["melody"][0]
    i = 0
    while True:
        tt = t0 + i * E8
        if tt > mp["melody"][1]: break
        nname = seq[i % len(seq)]
        if nname: m.add(m.note(md.get("instrument", "pluck"), NOTE[nname], md["len"], md["bright"]), tt, md["gain"])
        i += 1
    dr = M["drone"]
    for tt in np.arange(t0, mp["melody"][1], dr["every"]):
        m.add(m.note(dr.get("instrument", "pluck"), NOTE[dr["note"]], dr["len"], dr["bright"]), tt, dr["gain"])
    # ending phrase on the name reveal, last notes on the button
    en = M["ending"]
    for i, nname in enumerate(en["notes"]):
        m.add(m.note(en.get("instrument", "pluck"), NOTE[nname], en["len"], en["bright"]), mp["ending"] + i * en["every"], en["gain"])
    for f in M["final"]:
        m.add(m.note(f.get("instrument", "pluck"), NOTE[f["note"]], f["len"], f["bright"]), round(mp["button"] - f["before_button"], 6), f["gain"])

    # sound effects on the picture events
    for e in tl["sfx"]:
        m.add(m.sfx(e), e["t"], e["gain"])

    # master: gentle limiter, fades, normalize
    ms = M["master"]
    mix = np.tanh(m.mix * ms["drive"])
    n = np.arange(m.N)
    fade_in = np.clip(n / (SR * ms["fade_in"]), 0, 1)
    fade_out = np.clip((tl["length"] - n / SR) / ms["fade_out"], 0, 1)
    mix *= fade_in * fade_out
    mix *= ms["peak"] / np.max(np.abs(mix))
    return mix


def write_wav(mix, path):
    """16-bit stereo: a mono mix on both channels, a stereo one (a track's) as it is."""
    stereo = mix if mix.ndim == 2 else np.stack([mix, mix], 1)
    pcm = (stereo * 32767).astype(np.int16)
    with wave.open(path, 'wb') as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes(pcm.tobytes())
    rms = np.sqrt(np.mean(mix ** 2))
    return {"peak": round(float(np.max(np.abs(mix))), 4), "rms_dbfs": round(float(20 * np.log10(rms)), 2), "samples": int(len(mix))}
