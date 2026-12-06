"""
Original music bed for the shoe reel — synthesized from scratch (no samples,
no third-party audio), so there are no licensing questions.

Dark luxury trap, D minor, 120 BPM, 18.0 s = 9 bars of 2 s.
Bar map (seconds):
  1  0-2    intro: Dm(add9) pad, sub swell
  2  2-4    intro: Bbmaj7 pad, hats enter, reverse swell into bar 3
  3  4-6    groove: kick/808/clap/hats, Dm9
  4  6-8    groove -> build (7-8: snare roll, riser, filter sweep, cut at 7.97)
  5  8-10   DROP: Dm, full beat + bell motif
  6  10-12  drop: Bbmaj7
  7  12-14  drop: Gm9
  8  14-16  end card: A (dominant), drums out, soft hats
  9  16-18  resolve: Dm, ring out to silence
"""
import sys
import numpy as np
import soundfile as sf
from scipy import signal
from pedalboard import Pedalboard, Reverb, Compressor, Limiter, HighpassFilter, Delay, PeakFilter, HighShelfFilter

SR = 48000
BEAT = 0.5
BAR = 2.0
DUR = 18.0
N = int(DUR * SR)
rng = np.random.default_rng(20261013)  # deterministic


def tarr(n):
    return np.arange(n) / SR


def fade_tail(n, sec):
    k = max(1, int(sec * SR))
    e = np.ones(n)
    k = min(k, n)
    e[-k:] = np.cos(np.linspace(0, np.pi / 2, k)) ** 2
    return e


def fade_head(n, sec):
    k = max(1, int(sec * SR))
    e = np.ones(n)
    k = min(k, n)
    e[:k] = np.sin(np.linspace(0, np.pi / 2, k)) ** 2
    return e


def bfilt(x, kind, f, order=2):
    nyq = SR / 2
    if kind == "band":
        sos = signal.butter(order, [f[0] / nyq, min(f[1], nyq * 0.95) / nyq], "band", output="sos")
    else:
        sos = signal.butter(order, min(f, nyq * 0.95) / nyq, kind, output="sos")
    return signal.sosfilt(sos, x, axis=0)


def tv_lowpass(x, fc_of_t, block=256):
    """Time-varying 2nd-order lowpass, block-wise with carried state."""
    y = np.zeros_like(x)
    zi = None
    for s in range(0, len(x), block):
        e = min(len(x), s + block)
        fc = float(np.clip(fc_of_t((s + e) / 2 / SR), 40, SR * 0.45))
        sos = signal.butter(2, fc / (SR / 2), "low", output="sos")
        if zi is None:
            zi = np.zeros((sos.shape[0], 2) + x.shape[1:])
        y[s:e], zi = signal.sosfilt(sos, x[s:e], axis=0, zi=zi)
    return y


def place(bus, sig, t0, gain=1.0, pan=0.0):
    """Add mono (n,) or stereo (n,2) signal into stereo bus at t0 seconds."""
    i0 = int(round(t0 * SR))
    if sig.ndim == 1:
        l = np.cos((pan + 1) * np.pi / 4)
        r = np.sin((pan + 1) * np.pi / 4)
        sig = np.stack([sig * l * np.sqrt(2), sig * r * np.sqrt(2)], 1)
    s0 = max(0, i0)
    off = s0 - i0
    e = min(N, i0 + len(sig))
    if e > s0:
        bus[s0:e] += gain * sig[off : off + (e - s0)]


def interp_curve(points):
    ts = np.array([p[0] for p in points])
    vs = np.array([p[1] for p in points])
    return lambda t: float(np.interp(t, ts, vs))


def db(x):
    return 10 ** (x / 20)


# ----------------------------------------------------------------- notes
def hz(name):
    names = {"C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4, "F": 5, "F#": 6,
             "Gb": 6, "G": 7, "G#": 8, "Ab": 8, "A": 9, "A#": 10, "Bb": 10, "B": 11}
    pitch, octave = name[:-1], int(name[-1])
    midi = 12 * (octave + 1) + names[pitch]
    return 440.0 * 2 ** ((midi - 69) / 12)


# ----------------------------------------------------------------- voices
def kick(dur=0.42, f0=155.0, f1=47.0):
    n = int(dur * SR)
    t = tarr(n)
    f = f1 + (f0 - f1) * np.exp(-t / 0.032)
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.16)
    click = bfilt(rng.standard_normal(n), "high", 2500) * np.exp(-t / 0.0025)
    out = body + 0.25 * click
    out = np.tanh(1.6 * out) / np.tanh(1.6)
    return out * fade_head(n, 0.0008) * fade_tail(n, 0.02)


def bass808(freq, dur, drive=2.4, decay=None):
    n = int(dur * SR)
    t = tarr(n)
    f = freq * (1 + 0.9 * np.exp(-t / 0.018))
    s = np.sin(2 * np.pi * np.cumsum(f) / SR)
    tau = decay if decay else max(0.25, dur * 0.55)
    e = np.minimum(1, t / 0.003) * np.exp(-t / tau)
    s = s * e * fade_tail(n, 0.04)
    return np.tanh(drive * s) / np.tanh(drive)


def clap(dur=0.4):
    n = int(dur * SR)
    t = tarr(n)
    e = np.zeros(n)
    for k, off in enumerate([0.0, 0.010, 0.021]):
        i = int(off * SR)
        e[i:] += (0.85 if k < 2 else 1.0) * np.exp(-t[: n - i] / 0.006)
    i = int(0.021 * SR)
    e[i:] += 0.55 * np.exp(-t[: n - i] / 0.085)
    s = bfilt(rng.standard_normal(n) * e, "band", (900, 7000))
    return s * fade_tail(n, 0.02)


def hat(dur=0.07, tau=0.016):
    n = int(dur * SR)
    t = tarr(n)
    s = bfilt(rng.standard_normal(n), "high", 7500)
    return s * np.exp(-t / tau) * fade_head(n, 0.0005) * fade_tail(n, 0.005)


def snare(dur=0.16, tone=185.0):
    n = int(dur * SR)
    t = tarr(n)
    body = np.sin(2 * np.pi * tone * t) * np.exp(-t / 0.045)
    nz = bfilt(rng.standard_normal(n), "band", (1500, 9000)) * np.exp(-t / 0.06)
    return (0.45 * body + nz) * fade_head(n, 0.0005) * fade_tail(n, 0.01)


def saw(freq, n):
    t = tarr(n)
    ph = (freq * t + rng.random()) % 1.0
    return 2 * ph - 1


def pad_chord(notes, dur, attack=0.35, release=0.9):
    n = int((dur + release) * SR)
    L = np.zeros(n)
    R = np.zeros(n)
    detunes = [(-0.12, 1.0, 0.35), (-0.04, 0.75, 0.75), (0.05, 0.75, 0.75), (0.13, 0.35, 1.0)]
    for f in notes:
        for det, gl, gr in detunes:
            s = saw(f * 2 ** (det / 12), n)
            L += gl * s
            R += gr * s
    t = tarr(n)
    env = np.clip(t / attack, 0, 1) ** 2
    rel_start = dur
    rel = np.clip((t - rel_start) / release, 0, 1)
    env *= np.cos(rel * np.pi / 2) ** 2
    norm = 1.0 / (len(notes) * 2.8)
    return np.stack([L * env * norm, R * env * norm], 1)


def bell(freq, dur=1.8):
    n = int(dur * SR)
    t = tarr(n)
    idx = 2.0 * np.exp(-t / 0.22)
    car = np.sin(2 * np.pi * freq * t + idx * np.sin(2 * np.pi * freq * 3.5 * t))
    body = 0.35 * np.sin(2 * np.pi * freq * 0.5 * t) * np.exp(-t / 0.4)
    e = np.minimum(1, t / 0.002) * np.exp(-t / 0.6)
    return (car * e + body) * fade_tail(n, 0.05)


def noise_riser(dur, f_from=350, f_to=9000):
    n = int(dur * SR)
    x = rng.standard_normal(n)
    y = np.zeros(n)
    zi = None
    block = 256
    for s in range(0, n, block):
        e = min(n, s + block)
        p = (s + e) / 2 / n
        fc = f_from * (f_to / f_from) ** p
        lo, hi = fc * 0.7, min(fc * 1.4, SR * 0.45)
        sos = signal.butter(2, [lo / (SR / 2), hi / (SR / 2)], "band", output="sos")
        if zi is None:
            zi = np.zeros((sos.shape[0], 2))
        y[s:e], zi = signal.sosfilt(sos, x[s:e], zi=zi)
    amp = np.linspace(0, 1, n) ** 2.2
    return y * amp * fade_head(n, 0.05)


def reverse_swell(dur=0.9, f_lo=500, f_hi=6000):
    n = int(dur * SR)
    t = tarr(n)
    x = bfilt(rng.standard_normal(n), "band", (f_lo, f_hi)) * np.exp(-t / (dur * 0.35))
    x = x[::-1] * fade_head(n, 0.05)
    return x


def sub_boom(dur=1.8, f0=72, f1=33):
    n = int(dur * SR)
    t = tarr(n)
    f = f1 + (f0 - f1) * np.exp(-t / 0.18)
    s = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.55)
    s = np.tanh(1.8 * s) / np.tanh(1.8)
    return s * fade_head(n, 0.001) * fade_tail(n, 0.1)


# ----------------------------------------------------------------- buses
drums = np.zeros((N, 2))
bass = np.zeros((N, 2))
pad = np.zeros((N, 2))
bells = np.zeros((N, 2))
fx = np.zeros((N, 2))
verb_send = np.zeros((N, 2))

# ---- chords
chords = [
    (0.0, ["D3", "F3", "A3", "E4"]),            # Dm(add9)
    (2.0, ["Bb2", "D3", "F3", "A3"]),           # Bbmaj7
    (4.0, ["D3", "F3", "A3", "C4", "E4"]),      # Dm9
    (6.0, ["Bb2", "D3", "F3", "A3"]),           # Bbmaj7
    (8.0, ["D3", "F3", "A3", "C4"]),            # Dm7
    (10.0, ["Bb2", "D3", "F3", "A3"]),          # Bbmaj7
    (12.0, ["G2", "Bb2", "D3", "F3", "A3"]),    # Gm9
    (14.0, ["A2", "C#3", "E3", "G3"]),          # A7
    (16.0, ["D3", "F3", "A3", "E4"]),           # Dm(add9) resolve
]
for i, (t0, names) in enumerate(chords):
    dur = 2.0 if i < len(chords) - 1 else 1.9
    attack = 0.12 if i in (0, 4) else 0.3
    release = 0.6 if i < len(chords) - 1 else 0.05
    place(pad, pad_chord([hz(x) for x in names], dur, attack=attack, release=release), t0)

pad_fc = interp_curve([
    (0.0, 650), (2.0, 950), (4.0, 1500), (6.5, 1700), (7.0, 2200), (7.95, 7000),
    (8.0, 3200), (13.9, 3000), (14.0, 2200), (16.0, 1800), (18.0, 900),
])
pad = tv_lowpass(pad, pad_fc)
place(verb_send, pad, 0.0, 0.18)

# ---- sub drone in the intro (D1 + A1 fifth, swells in)
n_int = int(4.0 * SR)
ti = tarr(n_int)
drone = (np.sin(2 * np.pi * hz("D2") * ti) + 0.35 * np.sin(2 * np.pi * hz("A2") * ti))
drone *= np.clip(ti / 0.25, 0, 1) * (0.75 + 0.25 * np.cos(2 * np.pi * ti / 4.0)) * fade_tail(n_int, 0.3)
place(bass, np.tanh(1.5 * drone) * 0.32, 0.0)

# hook boom at 0 (music side; the recorded impact SFX sits on top in the edit)
place(bass, sub_boom(), 0.0, 0.4)

# ---- intro bar 2: soft hats (8ths) + 808 Bb long
for k in range(4):
    for half in (0.0, 0.25):
        place(drums, hat(), 2.0 + k * BEAT + half, 0.16 if half else 0.24, pan=0.2)
place(bass, bass808(hz("Bb1"), 1.9, drive=1.8), 2.0, 0.55)
place(fx, reverse_swell(0.8, 400, 5000), 3.2, 0.35)  # into the whip/drums at 4.0

# ---- groove (bars 3-4) + drop (bars 5-7) patterns
roots = {4.0: "D1", 6.0: "Bb0", 8.0: "D1", 10.0: "Bb0", 12.0: "G0"}
# within a 2 s bar: kick/808 hits (offset, length)
kick_pat = [(0.0, 0.70), (0.75, 0.45), (1.25, 0.25), (1.5, 0.45)]
for bar_t in [4.0, 6.0, 8.0, 10.0, 12.0]:
    is_drop = bar_t >= 8.0
    for off, ln in kick_pat:
        t = bar_t + off
        if bar_t == 6.0 and off >= 1.0:
            continue  # build half-bar: no kick/808
        place(drums, kick(), t, 0.85 if is_drop else 0.7)
        root = roots[bar_t]
        fr = hz(root.replace("0", "1")) if root.endswith("0") else hz(root)
        if root.endswith("0"):
            fr = fr / 2
        place(bass, bass808(fr * 2, ln + 0.1, drive=2.6 if is_drop else 2.0), t, 0.62 if is_drop else 0.5)
    # clap on beat 3
    if not (bar_t == 6.0):
        place(drums, clap(), bar_t + 1.0, 0.55 if is_drop else 0.45)
        place(verb_send, np.stack([clap(), clap()], 1), bar_t + 1.0, 0.25)
    # hats: 16ths with accents; rolls on the last beat of odd bars
    for k in range(16):
        tt = bar_t + k * 0.125
        if bar_t == 6.0 and tt >= 7.0:
            break
        vel = 0.30 if k % 2 else 0.42
        if k % 4 == 2:
            vel = 0.5
        place(drums, hat(), tt, vel * (1.15 if is_drop else 1.0), pan=0.25)
    if bar_t in (4.0, 8.0, 12.0):
        # 1/32 roll across beat 4 second half
        for k in range(8):
            place(drums, hat(0.05, 0.010), bar_t + 1.75 + k * 0.03125, 0.15 + 0.03 * k, pan=0.25)
    if bar_t == 10.0:
        # triplet hats on beat 4
        for k in range(6):
            place(drums, hat(0.05, 0.012), bar_t + 1.5 + k * (0.5 / 6), 0.25, pan=0.25)

# ---- build 7.0 -> 8.0
roll_times = []
t = 7.0
while t < 7.5:
    roll_times.append(t); t += 0.125
while t < 7.75:
    roll_times.append(t); t += 0.0625
while t < 7.95:
    roll_times.append(t); t += 0.03125
for i, tt in enumerate(roll_times):
    g = 0.18 + 0.5 * (i / len(roll_times)) ** 1.4
    tone = 170 + 140 * (tt - 7.0)
    place(drums, snare(0.14, tone), tt, g, pan=-0.1)
    place(verb_send, np.stack([snare(0.14, tone)] * 2, 1), tt, g * 0.3)
place(fx, noise_riser(1.0, 300, 9000), 6.97, 0.55)
place(bass, bass808(hz("Bb1"), 0.5, drive=2.0), 7.0, 0.45)

# hard cut of everything (except fx tails cleared below) right before the drop
cut0, cut1 = int(7.965 * SR), int(8.0 * SR)
for bus in (drums, bass, fx, verb_send):
    bus[cut0:cut1] = 0
# also fade the last 10 ms before the cut to avoid clicks
k = int(0.01 * SR)
ramp = np.cos(np.linspace(0, np.pi / 2, k))[:, None] ** 2
for bus in (drums, bass, fx, verb_send):
    bus[cut0 - k:cut0] *= ramp
# pad dips through the gap so the drop lands on near-silence
gap_env = np.ones(N)
g0, g1 = int(7.90 * SR), int(8.0 * SR)
gap_env[g0:g1] = np.linspace(1.0, 0.15, g1 - g0)
pad *= gap_env[:, None]

# ---- drop impact at 8.0 (music side, moderate: recorded impact layered in the edit)
place(bass, sub_boom(2.0, 80, 31), 8.0, 0.42)
place(fx, bfilt(rng.standard_normal(int(0.5 * SR)), "low", 4000) * np.exp(-tarr(int(0.5 * SR)) / 0.12), 8.0, 0.35)
place(verb_send, np.stack([bfilt(rng.standard_normal(int(0.4 * SR)), "band", (300, 5000))
                           * np.exp(-tarr(int(0.4 * SR)) / 0.1)] * 2, 1), 8.0, 0.3)

# ---- bell motif in the drop + end
motif = [
    (8.0, "A4"), (8.5, "D5"), (9.0, "C5"), (9.5, "A4"),
    (10.0, "F4"), (10.5, "A4"), (11.0, "Bb4"), (11.5, "A4"),
    (12.0, "G4"), (12.5, "Bb4"), (13.0, "D5"), (13.5, "A4"),
    (14.0, "A4"), (14.75, "E5"), (15.25, "C#5"),
    (16.0, "D5"), (16.5, "A4"),
]
for t0, nm in motif:
    g = 0.30 if t0 < 14.0 else 0.26
    place(bells, bell(hz(nm), 1.8), t0, g, pan=0.15 if nm.endswith("5") else -0.15)

# ---- end card bars 8-9: drums out, soft hats, long 808s, impact at 14 is the SFX
for k in range(8):
    place(drums, hat(), 14.0 + k * 0.25, 0.14 if k % 2 else 0.2, pan=0.2)
for k in range(4):
    place(drums, hat(), 16.0 + k * 0.25, 0.12 if k % 2 else 0.16, pan=0.2)
place(bass, bass808(hz("A1"), 1.9, drive=1.8, decay=0.9), 14.0, 0.55)
place(bass, bass808(hz("D2") / 2 * 2, 1.95, drive=1.6, decay=1.0), 16.0, 0.5)
place(bass, sub_boom(1.6, 70, 35), 14.0, 0.35)

# ---- sidechain-style duck of pad by kicks (groove + drop)
duck = np.ones(N)
for bar_t in [4.0, 6.0, 8.0, 10.0, 12.0]:
    for off, _ in kick_pat:
        t0 = bar_t + off
        if bar_t == 6.0 and off >= 1.0:
            continue
        i0 = int(t0 * SR)
        n = int(0.22 * SR)
        tt = tarr(n)
        e = 1 - 0.35 * np.exp(-tt / 0.07) * np.clip(tt / 0.006, 0, 1)
        duck[i0:i0 + n] = np.minimum(duck[i0:i0 + n], e[: max(0, min(n, N - i0))])
pad *= duck[:, None]

# ---- effects processing
bell_chain = Pedalboard([HighpassFilter(250), Delay(delay_seconds=0.375, feedback=0.32, mix=0.28)])
bells = bell_chain(bells.T.astype(np.float32), SR).T
place(verb_send, bells, 0.0, 0.35)

verb = Pedalboard([HighpassFilter(200), Reverb(room_size=0.82, damping=0.45, wet_level=1.0, dry_level=0.0, width=1.0)])
verb_ret = verb(verb_send.T.astype(np.float32), SR).T

drums_p = Pedalboard([Compressor(threshold_db=-14, ratio=3.0, attack_ms=3, release_ms=80)])(drums.T.astype(np.float32), SR).T
# bass: add a highpassed saturated copy so the 808 is audible on phone speakers
bass_harm = np.tanh(3.0 * bfilt(bass, "high", 90)) * 0.35
bass_full = bfilt(bass, "low", 900) + bfilt(bass_harm, "low", 2500)

mix = (
    db(-2.0) * drums_p
    + db(-6.5) * bass_full
    + db(-4.5) * pad
    + db(-2.5) * bells
    + db(-6.0) * fx
    + db(-9.0) * verb_ret
)

# ---- ending: fade to silence by 17.95
ti = tarr(N)
end_fade = np.clip((17.95 - ti) / 1.3, 0, 1) ** 1.5
mix *= end_fade[:, None]
mix[:int(0.002 * SR)] *= np.linspace(0, 1, int(0.002 * SR))[:, None]

master = Pedalboard([
    HighpassFilter(30),
    PeakFilter(cutoff_frequency_hz=3200, gain_db=2.0, q=0.8),
    HighShelfFilter(cutoff_frequency_hz=8000, gain_db=2.5, q=0.7),
    Compressor(threshold_db=-16, ratio=2.2, attack_ms=12, release_ms=160),
    Limiter(threshold_db=-1.5, release_ms=120),
])
out = master(mix.T.astype(np.float32), SR).T
# section dynamics after the glue: quiet intro, rising build, loud drop, settling end
sec_db = interp_curve([
    (0.0, -6.0), (1.9, -6.0), (2.0, -5.0), (3.9, -4.5), (4.0, -2.0), (6.9, -2.0),
    (7.0, -2.5), (7.95, 0.0), (8.0, 0.0), (13.95, 0.0), (14.0, -1.5), (16.0, -3.0), (18.0, -4.0),
])
gain_curve = np.array([db(sec_db(x)) for x in np.arange(0, N, 64) / SR])
gain_curve = np.interp(np.arange(N), np.arange(0, N, 64), gain_curve)
out = out * gain_curve[:, None]
# true-peak safe normalize: measure inter-sample peaks with 4x oversampling
over = signal.resample_poly(out, 4, 1, axis=0)
tpk = np.abs(over).max()
out = out / max(tpk, 1e-9) * db(-1.5)  # -1.5 dBTP ceiling
sf.write(sys.argv[1], out.astype(np.float32), SR, subtype="PCM_24")
print("written", sys.argv[1], "peak", 20 * np.log10(np.abs(out).max()))
